"""Multi-symbol hourly trendline paper journal. Prices and outcomes are per unit, gross."""
import asyncio
import json
import logging

import httpx
import os
from pathlib import Path
from time import time

from app.domain.candle_quality import acceptable_prices
from app.services.trendline_structure import (best_zones, projected,
                                              LOOKBACK, DISPLAY_BARS, MIN_SPAN)
from app.services.market_data import MarketDataService

HOUR = 3_600_000
REPORT = Path(os.getenv("DATA_DIR", "data")) / "trendline-paper.json"


def candidate(bars, kind):
    """Compatibility helper: return the ranked structural center line."""
    zone = best_zones(bars).get(kind)
    return zone["line"] if zone else None


def refresh_zones(state, bars):
    zones = best_zones(bars)
    state["zones"] = zones
    state["lines"] = {kind: zone["line"] if zone else None for kind,zone in zones.items()}
    state["history_bars"] = min(len(bars), LOOKBACK)


def migrate_detector(state, history):
    if state.get("detector_version") == 4:
        return
    # Preserve open trades and journal. Revalidate pending anchors under
    # the shorter window, using candle timestamps (also for equity sessions).
    setup = state.get("setup") or {}
    zone = setup.get("zone") or {}
    anchors = zone.get("line") or []
    available = {bar.time_ms for bar in history[-LOOKBACK:]}
    valid = (zone.get("span", 0) >= MIN_SPAN and len(anchors) == 2
             and all(anchor[0] in available for anchor in anchors))
    if not state.get("position") and not valid:
        state["setup"] = None
    state.pop("breakout_probe", None)
    refresh_zones(state, history)
    state["detector_version"] = 4


def migrate_execution(state):
    if state.get("execution_version") == 24:
        return
    state["setup"] = None
    state.pop("breakout_probe", None)
    state["execution_version"] = 24


def body_breakout(zone, bar, kind):
    """Directional close with >= 2/3 of the real body beyond the outer edge."""
    sign = 1 if kind == "HIGH" else -1
    body = sign*(bar.close-bar.open)
    if body <= 0:
        return False
    boundary = projected(zone["line"], bar.time_ms) + sign*zone["half_width"]
    return 3*sign*(bar.close-boundary) >= 2*body


def last_swing_stop(history, bar, long):
    """Most recent confirmed five-candle swing, not breached since its formation."""
    candles = history[-LOOKBACK:] + [bar]
    for i in range(len(candles)-3, 1, -1):
        window = candles[i-2:i+3]
        p = candles[i].low if long else candles[i].high
        extreme = min(c.low for c in window) if long else max(c.high for c in window)
        if p != extreme:
            continue
        if long and min(c.low for c in candles[i+1:]) >= p and p < bar.close:
            return p*.9999
        if not long and max(c.high for c in candles[i+1:]) <= p and p > bar.close:
            return p*1.0001
    return None


def position_notional(pos):
    return pos.get("notional", NOTIONAL)


def risk_valid(entry, stop, target, long):
    return min(entry, stop, target) > 0 and (stop < entry < target if long else target < entry < stop)


def cancel_limit(pos):
    return dict(pos, pending_margin=0.0, limit_price=None)


def advance(state, history, bar, allow_entry=True, scan=True):
    # scan=True only for closed hourly candles. A new position starts at the
    # confirmation close; no earlier wick on that candle can fill or exit it.
    pos = state.get("position")
    had_position = bool(pos)
    if pos and bar.time_ms >= pos.get("opened",0):
        long = pos["side"] == "LONG"
        stop, target = pos["stop"], pos["target"]
        def finish(p, price, reason):
            state["closed"].append(dict(cancel_limit(p), exit=price,
                                        ended=bar.time_ms+HOUR, reason=reason))
            state["position"] = None

        # A gap beyond the stop/target takes precedence over a resting add.
        same_add_bar = pos.get("added_bar") == bar.time_ms
        gap_stop = bar.open <= stop if long else bar.open >= stop
        gap_target = bar.open >= target if long else bar.open <= target
        if not same_add_bar and gap_stop:
            finish(pos, bar.open, "SL")
        elif not same_add_bar and gap_target:
            finish(pos, target, "TP")
        else:
            if pos.get("pending_margin", 0):
                limit = projected(pos["line"], bar.time_ms)
                # Reprice at each new hourly candle, never switch to a new line.
                first = pos["first_entry"]
                eligible = stop < limit < first if long else first < limit < stop
                if not eligible:
                    pos = cancel_limit(pos)
                else:
                    pos = dict(pos, limit_price=limit)
                    touched = bar.low <= limit if long else bar.high >= limit
                    if touched:
                        # Conservative fill at the limit, no assumed gap improvement.
                        extra = pos["pending_margin"]*LEVERAGE
                        n = position_notional(pos)+extra
                        qty = position_notional(pos)/pos["entry"]+extra/limit
                        avg = n/qty
                        new_target = avg+2*(avg-stop)
                        if risk_valid(avg,stop,new_target,long):
                            pos = dict(cancel_limit(pos), entry=avg, target=new_target,
                                       notional=n, second_entry=limit, added_bar=bar.time_ms)
                            same_add_bar = True
                        else:
                            pos = cancel_limit(pos)
            stop_hit = bar.low <= stop if long else bar.high >= stop
            # Cumulative hourly OHLC cannot prove a favorable extreme happened
            # AFTER the add. On that hour only accept a favorable observed close.
            target_hit = ((bar.close >= pos["target"] if long else bar.close <= pos["target"])
                          if same_add_bar else
                          (bar.high >= pos["target"] if long else bar.low <= pos["target"]))
            if stop_hit:
                finish(pos, stop, "SL")
            elif target_hit:
                finish(pos, pos["target"], "TP")
            else:
                state["position"] = pos
    if scan:
        previous = state.get("zones")
        if previous is None:
            previous = best_zones(history)
        # Discard obsolete V2.3 pending triggers; preserve open legacy trades.
        state["setup"] = None
        state.pop("breakout_probe", None)
        if not had_position and not state.get("position") and allow_entry and history:
            candidates = [(kind, zone) for kind in ("HIGH", "LOW")
                          if (zone := previous.get(kind)) and zone["confirmed"]
                          and body_breakout(zone,bar,kind)
                          and not body_breakout(zone,history[-1],kind)]
            candidates.sort(key=lambda item:item[1].get("score",0),reverse=True)
            if candidates and (len(candidates)==1 or
                    candidates[0][1].get("score",0)>candidates[1][1].get("score",0)):
                kind, zone = candidates[0]
                long = kind == "HIGH"
                entry = bar.close
                stop = last_swing_stop(history,bar,long)
                if stop is not None:
                    target = entry+2*(entry-stop)
                    if risk_valid(entry,stop,target,long):
                        limit = projected(zone["line"],bar.time_ms+HOUR)
                        eligible = stop < limit < entry if long else entry < limit < stop
                        state["position"] = dict(side="LONG" if long else "SHORT",
                            entry=entry, first_entry=entry, stop=stop,target=target,
                            opened=bar.time_ms+HOUR,line=zone["line"],zone=zone,
                            notional=FIRST_MARGIN*LEVERAGE,
                            pending_margin=LIMIT_MARGIN if eligible else 0.0,
                            limit_price=limit if eligible else None)
        refresh_zones(state, history+[bar])
        state["cursor"] = bar.time_ms


BOOK = REPORT.parent / "trendline-live" / "paper-v1.json"
MARGIN = 25.0
FIRST_MARGIN = 10.0
LIMIT_MARGIN = 15.0
LEVERAGE = 5
NOTIONAL = MARGIN * LEVERAGE
COST = 0.0011  # Same per-side fee plus slippage assumption as the replay.
STOCKS = "NVDA AAPL GOOGL MSFT AMZN AVGO META TSLA TSM WMT LLY JPM V ORCL XOM JNJ ASML MU COST AMD NFLX PLTR INTC CSCO IBM AMAT QCOM CRM LRCX GS BA DIS DELL HOOD COIN MSTR".split()
logger = logging.getLogger(__name__)
_HISTORY_CACHE = {}
HISTORY_CAP = LOOKBACK + 176
# 175 recent candles plus enough 200-candle pages for the scan and replay buffer.
MAX_HISTORY_PAGES = (HISTORY_CAP + 199) // 200 + 1


def select_symbols(markets, stable_ids, contracts):
    result = []
    for coin in markets:
        contract = coin["symbol"].upper() + "USDT"
        if coin["id"] not in stable_ids and contract in contracts and contract not in result:
            result.append(contract)
        if len(result) == 30:
            return result
    raise ValueError("Insufficient ranked Bitunix contracts")


def save(path, data):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, allow_nan=False))
    tmp.replace(path)


async def rankings(service):
    base = "https://api.coingecko.com/api/v3/coins/markets"
    async with httpx.AsyncClient(timeout=20) as client:
        async def markets(**params):
            response = await client.get(base, params=dict(vs_currency="usd", order="market_cap_desc",
                                                          per_page=100, page=1, **params))
            response.raise_for_status()
            return response.json()

        ranked, stables, response = await asyncio.gather(
            markets(), markets(category="stablecoins"),
            client.get(service.settings.bitunix_futures_base + "/api/v1/futures/market/trading_pairs"))
        response.raise_for_status()
        pairs = response.json()
        if pairs["code"] != 0:
            raise ValueError("Bitunix contracts unavailable")
        contracts = {p["symbol"] for p in pairs["data"] if p.get("symbolStatus") == "OPEN" and int(p["maxLeverage"]) >= LEVERAGE}
        stocks = [s+"USDT" for s in STOCKS if s+"USDT" in contracts][:30]
        if len(stocks) < 30:
            raise ValueError(f"Only {len(stocks)} approved equity contracts available")
        return {"crypto": select_symbols(ranked, {p["id"] for p in stables}, contracts - {s+"USDT" for s in STOCKS}), "stocks": stocks}


def account(book):
    positions = [s for s in book["states"].values() if s["position"]]
    floating = sum(position_notional(s["position"]) * (s["mark"]/s["position"]["entry"]-1)
                   * (-1 if s["position"].get("side") == "SHORT" else 1)
                   for s in positions)
    used = sum(position_notional(s["position"])/LEVERAGE for s in positions)
    pending = sum(s["position"].get("pending_margin",0) for s in positions)
    equity = book["balance"] + floating
    return dict(balance=book["balance"],equity=equity,reserved=used+pending,
                used_margin=used,pending_margin=pending,
                free=equity-used-pending-pending*LEVERAGE*COST,
                floating=floating,positions=len(positions))


def settle(book, trade):
    n = position_notional(trade)
    ratio = trade["exit"]/trade["entry"]
    direction = -1 if trade.get("side") == "SHORT" else 1
    trade["net"] = n*(direction*(ratio-1)-COST*(1+ratio))
    # All actual entry fees have already been booked.
    book["balance"] += trade["net"]+n*COST


def process(book, symbol, bars, i, enabled, partial=False):
    state = book["states"][symbol]
    bar = bars[i]
    state["mark"] = bar.close
    consumed = state.get("live_bar") == bar.time_ms
    old = state.get("position")
    if partial and not old:
        return
    if old and not enabled and old.get("pending_margin",0):
        old = state["position"] = cancel_limit(old)
    before = len(state["closed"])
    old_n = position_notional(old) if old else 0
    allow = enabled and not consumed and account(book)["free"] >= MARGIN+NOTIONAL*COST
    advance(state,bars[max(0,i-LOOKBACK):i],bar,allow,scan=not partial)
    if len(state["closed"]) > before:
        trade = state["closed"][-1]
        # An add and a stop may occur on one bar; debit its entry fee too.
        book["balance"] -= max(0,position_notional(trade)-old_n)*COST
        settle(book,trade)
        state["live_bar"] = bar.time_ms
    elif state.get("position"):
        book["balance"] -= max(0,position_notional(state["position"])-old_n)*COST


async def tick():
    service = MarketDataService()
    book = json.loads(BOOK.read_text()) if BOOK.exists() else dict(balance=1000., states={}, updated=0)
    if time()-book["updated"] >= 86400:
        try:
            groups = await rankings(service)
        except Exception:
            if "groups" not in book:
                raise
            logger.exception("Using cached market list")
        else:
            book.update(groups=groups, updated=int(time()))
    groups = book["groups"]
    active = groups["crypto"] + groups["stocks"]
    tracked = active + [s for s,v in book["states"].items() if s not in active and v["position"]]
    now = int(time()*1000)
    limit = asyncio.Semaphore(4)
    forming = {}
    async def load(symbol):
        async with limit:
            recent = await service._fetch_klines_window(symbol,"1h",175,end_time_ms=now)
            if not recent:
                raise ValueError("No recent candles")
            merged = {b.time_ms:b for b in _HISTORY_CACHE.get(symbol, [])}
            if merged and recent[0].time_ms > max(merged)+HOUR and symbol in groups["crypto"]:
                merged.clear()
            merged.update({b.time_ms:b for b in recent})
            for _ in range(MAX_HISTORY_PAGES):
                if len(merged) >= HISTORY_CAP:
                    break
                oldest = min(merged)
                older = await service._fetch_klines_window(symbol,"1h",200,end_time_ms=oldest)
                added = {b.time_ms:b for b in older if b.time_ms < oldest}
                if not added:
                    break
                merged.update(added)
                if len(older) < 200:
                    break
        raw = sorted(merged.values(),key=lambda b:b.time_ms)[-HISTORY_CAP-1:]
        if any(not acceptable_prices(b,raw[i-1],HOUR) for i,b in enumerate(raw) if i):
            _HISTORY_CACHE.pop(symbol,None)
            raise ValueError("Invalid hourly history")
        bars = raw[1:]  # Prior candle retained for carried-open validation.
        if bars and bars[-1].time_ms == now//HOUR*HOUR:
            forming[symbol] = bars[-1]
        bars = [b for b in bars if b.time_ms+HOUR <= now]
        if len(bars)<90:
            raise ValueError("Insufficient hourly history")
        if symbol in groups["crypto"] and any(b.time_ms-a.time_ms!=HOUR for a,b in zip(bars,bars[1:])):
            _HISTORY_CACHE.pop(symbol,None)
            raise ValueError("Missing crypto candle")
        _HISTORY_CACHE[symbol] = [b for b in raw if b.time_ms+HOUR <= now]
        return bars
    results = await asyncio.gather(*(load(s) for s in tracked),return_exceptions=True)
    events = []
    book["errors"] = {}
    for symbol,bars in zip(tracked,results):
        if isinstance(bars, BaseException):
            book["errors"][symbol] = str(bars)[:160]
            continue
        st = book["states"].setdefault(symbol,dict(cursor=bars[-2].time_ms,position=None,
                                                    lines={},closed=[],mark=bars[-1].close))
        idx = next((i for i,b in enumerate(bars) if b.time_ms==st["cursor"]),None)
        if idx is None or any(b.time_ms<=a.time_ms for a,b in zip(bars,bars[1:])):
            book["errors"][symbol] = "History gap"
            continue
        if symbol in groups["crypto"] and any(b.time_ms-a.time_ms!=HOUR for a,b in zip(bars,bars[1:])):
            book["errors"][symbol] = "Missing crypto candle"
            continue
        migrate_detector(st, bars[max(0,idx+1-LOOKBACK):idx+1])
        migrate_execution(st)
        for i in range(idx+1,len(bars)):
            events.append((bars[i].time_ms,symbol,i))
        st["candles"] = [[b.time_ms, b.open, b.high, b.low, b.close] for b in bars[-DISPLAY_BARS:]]
        st["prices"] = [[b.time_ms,b.close] for b in bars[-DISPLAY_BARS:]]
    histories = dict(zip(tracked,results))
    for _,symbol,i in sorted(events):
        process(book,symbol,histories[symbol],i,symbol in active)
    for symbol in sorted(forming):
        if symbol in book["errors"]:
            continue
        bars = histories[symbol] + [forming[symbol]]
        process(book,symbol,bars,len(bars)-1,symbol in active,partial=True)
    book["checked"] = int(time())
    save(BOOK,book)


async def run_worker():
    BOOK.parent.mkdir(parents=True, exist_ok=True)
    while True:
        started = time()
        try:
            await tick()
        except Exception:
            logger.exception("Trendline paper tick failed")
        await asyncio.sleep(max(5, 60 - (time() - started)))


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    asyncio.run(run_worker())
