"""Independent, public-data-only paper simulation of the audited A/B baseline."""
from __future__ import annotations

import fcntl
from decimal import Decimal, InvalidOperation
import http.client
import json
import math
import os
import sqlite3
import ssl
import re
import tempfile
import time
from pathlib import Path
from urllib.parse import urlencode

SYMBOLS = tuple(s + "USDT" for s in ("BTC", "ETH", "BNB", "XRP", "SOL", "TRX", "HYPE", "ZEC", "DOGE", "LINK"))
SHARED = os.getenv("MARKET_HUB") == "1"
EQUITIES = set()
ACTIVE = None
FRAMES = (60, 120, 240)
DIRECTIONS = {"both": (1, -1), "long": (1,), "short": (-1,)}
MINUTE = 60_000
FEE = 0.0006
SLIP = 0.0002
NOTIONAL = 500.0
MARGIN = 50.0
INITIAL = 10_000.0
SCHEMA = 2
SOURCE = "Bitunix Futures public klines (baseVol)"
PAGE_LIMIT = 200
REQUEST_INTERVAL = 0.25
STATE_DIR = Path("/state")
REPORT_DIR = Path("/report")
PORTFOLIOS = tuple((f"{mode}-{tf}-{direction}", mode, tf, direction)
                   for mode in ("A", "B") for tf in FRAMES for direction in DIRECTIONS)


EMA_TRIAL = os.environ.get("RANGEBREAK_EMA_TRIAL") == "1"
if EMA_TRIAL:
    PORTFOLIOS = tuple(p for p in PORTFOLIOS if p[2:] == (60, "both"))


class CandleError(ValueError):
    """Safe diagnostic containing only validation context."""


class RateLimited(Exception):
    pass


def public_json(path, params=None):
    """Private hub or verified Bitunix TLS. GET only, no redirects or credentials."""
    if SHARED and path == "/universe":
        pass
    elif path != "/api/v1/futures/market/kline":
        raise ValueError("unapproved endpoint")
    if SHARED:
        path = "/"+path.rsplit("/",1)[1]
        conn = http.client.HTTPConnection("market-hub",8010,timeout=15)
    else:
        conn = http.client.HTTPSConnection("fapi.bitunix.com", timeout=15, context=ssl.create_default_context())
    try:
        conn.request("GET", path + ("?" + urlencode(params) if params else ""),
                     headers={"Accept": "application/json", "User-Agent": "TradeOnBU-RangeBreak-Paper/2"})
        response = conn.getresponse()
        if response.status in (418, 429):
            raise RateLimited()
        if response.status != 200:
            raise OSError("market data unavailable")
        raw = response.read(2_000_001)
        if len(raw) > 2_000_000:
            raise ValueError("oversized market data")
        return json.loads(raw, parse_constant=lambda _: (_ for _ in ()).throw(ValueError("nonfinite JSON")))
    finally:
        conn.close()


def volume(value):
    """Preserve base-coin volume exactly across aggregation and restarts."""
    if isinstance(value, bool) or len(str(value)) > 64:
        raise ValueError("invalid base volume")
    try:
        v = Decimal(str(value))
    except InvalidOperation as exc:
        raise ValueError("invalid base volume") from exc
    if not v.is_finite() or v < 0 or v > Decimal("1e20") or v.as_tuple().exponent < -18:
        raise ValueError("invalid base volume")
    return v


def minute_rows(symbol, start, stop):
    """Inclusive start, exclusive stop. Reject gaps, duplicates and unexpected bars."""
    if symbol not in SYMBOLS or start % MINUTE or stop % MINUTE or not 0 < (stop-start)//MINUTE < PAGE_LIMIT:
        raise ValueError("invalid market range")
    obj = public_json("/api/v1/futures/market/kline", dict(symbol=symbol, interval="1m",
                      endTime=stop, limit=1+(stop-start)//MINUTE, type="LAST_PRICE"))
    if not isinstance(obj, dict) or obj.get("code") != 0:
        msg = str(obj.get("msg", "")) if isinstance(obj, dict) else ""
        if any(s in msg.lower() for s in ("rate limit", "too many", "frequency")):
            raise RateLimited()
        raise ValueError("Bitunix API error")
    raw = obj.get("data")
    expected = 1 + (stop-start)//MINUTE
    equity = symbol in EQUITIES
    if not isinstance(raw, list) or len(raw) != expected:
        raise CandleError(f"incomplete page start={start} expected={expected}")
    indexed = {}
    for row in raw:
        stamp = row.get("time") if isinstance(row, dict) else None
        if not str(stamp).isascii() or not str(stamp).isdigit() or len(str(stamp)) > 16:
            raise CandleError(f"invalid timestamp on page start={start}")
        t = int(stamp)
        if t in indexed or t >= stop or (not equity and t < start-MINUTE) or t % MINUTE:
            raise CandleError(f"duplicate or unexpected timestamp={t} page start={start}")
        indexed[t] = row
    result = []
    previous = None
    previous_time = None
    for t in sorted(indexed) if equity else range(start-MINUTE, stop, MINUTE):
        if equity and t < start-MINUTE:
            continue
        row = indexed[t]
        try:
            o,h,l,c = (Decimal(str(row[k])) for k in ("open","high","low","close"))
            if not all(x.is_finite() and 0 < float(x) < math.inf for x in (o,h,l,c)):
                raise ValueError
            if not l <= c <= h:
                raise ValueError
        except (KeyError, InvalidOperation, ValueError, OverflowError):
            raise CandleError(f"invalid OHLC at time={t}") from None
        try:
            v = volume(row.get("baseVol"))
        except ValueError:
            raise CandleError(f"invalid baseVol at time={t}") from None
        if t >= start:
            if not l <= o <= h:
                if o != previous or previous_time != t-MINUTE:
                    raise CandleError(f"open outside range differs from previous close at time={t}")
                o = min(h, max(l, o))
            result.append((t,float(o),float(h),float(l),float(c),str(v)))
        previous_time = t
        previous = c
    return result


def signal(bars):
    """24 completed bars; the first 22 determine range and mean base-coin volume (Bitunix baseVol)."""
    if len(bars) != 24:
        return None
    prior, last = bars[:-2], bars[-1]
    support = min(b[3] for b in prior)
    resistance = max(b[2] for b in prior)
    if volume(last[5])*22 <= sum(volume(b[5]) for b in prior):
        return None
    if last[4] > resistance:
        return 1, support, resistance
    if last[4] < support:
        return -1, support, resistance
    return None


def new_state(now):
    # Warm up from an aligned 4H boundary, without creating historical trades.
    boundary = now // (240*MINUTE) * (240*MINUTE)
    return dict(schema=SCHEMA, cursor=boundary-(50 if EMA_TRIAL else 25)*240*MINUTE,
                trade_after=(now//MINUTE+1)*MINUTE,
                frames={str(tf): {"bars": [], "partial": None} for tf in FRAMES},
                positions={key: [] for key, *_ in PORTFOLIOS}, price=None)


def append_bar(frame, tf, row):
    t,o,h,l,c,n = row
    width = tf*MINUTE
    bucket = t//width*width
    p = frame["partial"]
    if p is None:
        if t != bucket:
            raise ValueError("partial bar started out of alignment")
        p = [bucket,o,h,l,c,str(volume(n))]
    else:
        if p[0] != bucket:
            raise ValueError("unexpected bar boundary")
        p = [bucket,p[1],max(p[2],h),min(p[3],l),c,str(volume(p[5])+volume(n))]
    if t+MINUTE == bucket+width:
        frame["bars"] = (frame["bars"]+[p])[-24:]
        frame["partial"] = None
    else:
        frame["partial"] = p


def step(state, row, enabled=True, equity=False):
    """One minute; signal/entry before exits, as in the historical A/B simulator."""
    t,o,h,l,c,n = row
    if equity and t > state["cursor"]:
        # Drop incomplete buckets across a break. Never insert synthetic minutes.
        for frame in state["frames"].values():
            frame["partial"] = None
        state["cursor"] = t
    if t != state["cursor"]:
        raise ValueError("unexpected minute")
    candidates = {}
    if enabled and t >= state["trade_after"]:
        for tf in FRAMES:
            if t % (tf*MINUTE) == 0:
                bars = state["frames"][str(tf)]["bars"]
                if bars and bars[-1][0] == t-tf*MINUTE:
                    candidate = signal(bars)
                    if EMA_TRIAL:
                        ema = state.get("ema50")
                        completed = state["frames"]["240"]["bars"]
                        if tf != 60 or ema is None or not completed or not candidate:
                            continue
                        if candidate[0] * (completed[-1][4] - ema) <= 0:
                            continue
                    candidates[tf] = candidate
    closed = []
    for key, mode, tf, direction in PORTFOLIOS:
        positions = state["positions"][key]
        sig = candidates.get(tf)
        if sig:
            side,support,resistance = sig
            if side in DIRECTIONS[direction] and not any(mode == "B" or p["side"] == side for p in positions):
                entry = o*(1+side*SLIP)
                sl = support if side == 1 else resistance
                risk = (entry-sl)*side
                if risk > 0:
                    positions.append(dict(side=side, entry_time=t, entry=entry, sl=sl,
                                          tp=entry+side*2*risk, qty=NOTIONAL/entry))
        remaining = []
        for p in positions:
            side, sl, tp = p["side"], p["sl"], p["tp"]
            hs = l <= sl if side == 1 else h >= sl
            ht = h >= tp if side == 1 else l <= tp
            if not (hs or ht):
                remaining.append(p)
                continue
            # Adverse-first if both levels hit in one minute; SL gaps at open.
            price = (min(o,sl) if side == 1 else max(o,sl)) if hs else tp
            ex = price*(1-side*SLIP)
            net = p["qty"]*side*(ex-p["entry"])-NOTIONAL*FEE-p["qty"]*ex*FEE
            closed.append((key, dict(p, exit_time=t, exit=ex, net=net, reason="SL" if hs else "TP")))
        state["positions"][key] = remaining
    for tf in FRAMES:
        frame = state["frames"][str(tf)]
        if equity and frame["partial"] is None and t % (tf*MINUTE):
            continue
        append_bar(frame,tf,row)
    if (EMA_TRIAL and (t + MINUTE) % (240 * MINUTE) == 0
            and state["frames"]["240"]["bars"]
            and state["frames"]["240"]["bars"][-1][0] == t+MINUTE-240*MINUTE):
        ema = state.get("ema50")
        if ema is None:
            seed = state.setdefault("ema_seed", [])
            seed.append(c)
            if len(seed) == 50:
                state["ema50"] = sum(seed) / 50
                del state["ema_seed"]
        else:
            state["ema50"] = ema + (2 / 51) * (c - ema)
    state["price"] = c
    state["cursor"] = t+MINUTE
    return closed


def open_db(path):
    db = sqlite3.connect(path, timeout=10)
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("PRAGMA synchronous=FULL")
    db.executescript("""
      CREATE TABLE IF NOT EXISTS state(symbol TEXT PRIMARY KEY, payload TEXT NOT NULL);
      CREATE TABLE IF NOT EXISTS deals(id INTEGER PRIMARY KEY, symbol TEXT NOT NULL,
        portfolio TEXT NOT NULL, entry_time INTEGER NOT NULL, exit_time INTEGER NOT NULL,
        side INTEGER NOT NULL, net REAL NOT NULL, payload TEXT NOT NULL,
        UNIQUE(symbol, portfolio, entry_time, side));
      CREATE INDEX IF NOT EXISTS deals_portfolio_exit ON deals(portfolio, exit_time DESC, id DESC);
    """)
    return db


def encode(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",",":"))


def read_state(db, symbol):
    result = db.execute("SELECT payload FROM state WHERE symbol=?", (symbol,)).fetchone()
    if not result:
        return None
    state = json.loads(result[0])
    if state.get("schema") != SCHEMA:
        raise ValueError("unsupported state schema")
    return state


def save_state(db, symbol, state, deals):
    # Cursor and trade history commit together; restart cannot duplicate a fill.
    with db:
        for key,p in deals:
            db.execute("INSERT INTO deals(symbol,portfolio,entry_time,exit_time,side,net,payload) VALUES(?,?,?,?,?,?,?)",
                       (symbol,key,p["entry_time"],p["exit_time"],p["side"],p["net"],encode(p)))
        db.execute("INSERT INTO state(symbol,payload) VALUES(?,?) ON CONFLICT(symbol) DO UPDATE SET payload=excluded.payload",
                   (symbol,encode(state)))


def view(symbol,p,mark=None):
    result = {k:p[k] for k in ("entry_time","entry","sl","tp")}
    result.update(symbol=symbol,side="LONG" if p["side"] == 1 else "SHORT")
    if mark is not None:
        result.update(mark=mark,net=p["qty"]*p["side"]*(mark-p["entry"])-NOTIONAL*FEE-p["qty"]*mark*FEE)
    else:
        result.update({k:p[k] for k in ("exit_time","exit","net","reason")})
    return result


def report(db, now):
    states = {s:read_state(db,s) for s in SYMBOLS}
    symbols = [{"symbol":s,"cursor":p["cursor"] if p else None,
                "ready":bool(p and (not EMA_TRIAL or p.get("ema50") is not None) and p["cursor"] >= p["trade_after"] and 0 <= now-p.get("observed",p["cursor"]) <= 180_000)}
               for s,p in states.items()]
    portfolios = []
    for key,mode,tf,direction in PORTFOLIOS:
        n,w,booked,profits,losses = db.execute(
            "SELECT count(*), coalesce(sum(net>0),0), coalesce(sum(net),0), "
            "coalesce(sum(CASE WHEN net>0 THEN net ELSE 0 END),0), "
            "coalesce(sum(CASE WHEN net<0 THEN -net ELSE 0 END),0) FROM deals WHERE portfolio=?", (key,)).fetchone()
        positions = [view(s,p,state["price"]) for s,state in states.items() if state
                     for p in state["positions"][key]]
        history = [view(s,json.loads(raw)) for s,raw in db.execute(
            "SELECT symbol,payload FROM deals WHERE portfolio=? ORDER BY exit_time DESC,id DESC LIMIT 30",(key,))]
        floating = sum(p["net"] for p in positions)
        portfolios.append(dict(id=key,mode=mode,tf=tf,direction=direction,initial=INITIAL,
            booked=booked,floating=floating,equity=INITIAL+booked+floating,margin=len(positions)*MARGIN,
            trades=n,wins=w,win_rate=100*w/n if n else None,pf=profits/losses if losses else None,
            positions=positions,history=history))
    return dict(schema=SCHEMA,state="ok" if (not SHARED or ACTIVE) and all(s["ready"] for s in symbols) else "degraded",
                timestamp=now//1000,source=SOURCE,paper_only=True,
                symbols=symbols,portfolios=portfolios)


def publish(snapshot):
    temp = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=REPORT_DIR, delete=False) as f:
            temp = Path(f.name)
            f.write(encode(snapshot))
            f.flush()
            os.fsync(f.fileno())
        temp.chmod(0o644)
        os.replace(temp, REPORT_DIR/"status.json")
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)


def run():
    # The only writable mounts are this module's private state and public report.
    os.umask(0o077)
    with (STATE_DIR/"worker.lock").open("a") as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        run_loop()


def load_symbols(db, now):
    global SYMBOLS, ACTIVE, EQUITIES
    rows = public_json("/universe")["markets"]
    ranked = [m["symbol"] for m in rows]
    if (len(ranked)!=60 or len(set(ranked))!=60
            or sum(m["group"]=="stocks" for m in rows)!=30
            or not all(re.fullmatch(r"[A-Z0-9]{1,24}USDT",s) for s in ranked)):
        raise ValueError("Invalid shared universe")
    active = set(ranked)
    equities = {m["symbol"] for m in rows if m["group"]=="stocks"}
    for (s,) in db.execute("SELECT symbol FROM state").fetchall():
        state = read_state(db,s)
        if s not in active and any(state["positions"].values()):
            ranked.append(s)
            if state.get("equity"):
                equities.add(s)
        retired = s not in active
        if retired != state.get("retired",False):
            state["retired"] = retired
            if not retired:
                state["trade_after"] = (now//MINUTE+1)*MINUTE
            save_state(db,s,state,[])
    SYMBOLS, ACTIVE, EQUITIES = tuple(ranked),active,equities


def run_loop():
    db = open_db(STATE_DIR/"rangebreak-bitunix.sqlite3")
    while True:
        delay = 20
        try:
            # Bitunix Kline uses exclusive UTC endTime. Host clock must be NTP-synced.
            now = int(time.time()*1000)
            stop = (now-5000)//MINUTE*MINUTE
            if SHARED:
                try:
                    load_symbols(db,now)
                except (OSError,ValueError,TypeError,KeyError,http.client.HTTPException):
                    # An expired universe must not strand existing positions.
                    global SYMBOLS, ACTIVE, EQUITIES
                    saved = {s:read_state(db,s) for (s,) in db.execute("SELECT symbol FROM state")}
                    if not saved:
                        raise
                    SYMBOLS = tuple(s for s,p in saved.items() if not p.get("retired") or any(p["positions"].values()))
                    ACTIVE = set()
                    EQUITIES = {s for s,p in saved.items() if p.get("equity")}
                    print("Rank unavailable; exits only",flush=True)
            catching_up = False
            for symbol in SYMBOLS:
                try:
                    state = read_state(db,symbol)
                    if state is None:
                        state = new_state(now)
                        save_state(db,symbol,state,[])
                    state["equity"] = symbol in EQUITIES
                    start = state["cursor"]
                    end = min(stop,start+(PAGE_LIMIT-1)*MINUTE)
                    if end <= start:
                        continue
                    # Stay below the documented 10 requests/sec/IP limit.
                    time.sleep(REQUEST_INTERVAL)
                    deals = []
                    for row in minute_rows(symbol,start,end):
                        deals.extend(step(state,row,ACTIVE is None or symbol in ACTIVE,symbol in EQUITIES))
                        state["observed"] = state["cursor"]
                    if symbol in EQUITIES and state["cursor"] < end:
                        # Keep the last minute retryable for exchange publication lag.
                        bound = end-MINUTE if end==stop else end
                        if bound > state["cursor"]:
                            state["cursor"] = bound
                            for frame in state["frames"].values():
                                frame["partial"] = None
                    save_state(db,symbol,state,deals)
                    catching_up |= end < stop
                except CandleError as exc:
                    print(f"{symbol}: {exc}; cursor unchanged", flush=True)
                except RateLimited:
                    raise
                except (OSError,ValueError,TypeError,KeyError,http.client.HTTPException,sqlite3.Error) as exc:
                    print(f"{symbol}: {type(exc).__name__}; cursor unchanged on failure",flush=True)
            publish(report(db,int(time.time()*1000)))
            if catching_up:
                delay = 5
        except RateLimited:
            print("Public market data rate limited; pausing",flush=True)
            delay = 300
        except (OSError,ValueError,TypeError,KeyError,http.client.HTTPException,sqlite3.Error) as exc:
            print(f"RangeBreak degraded: {type(exc).__name__}",flush=True)
            delay = 60
        time.sleep(delay)


if __name__ == "__main__":
    run()
