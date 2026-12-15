"""Multi-symbol trendline paper journal. Prices and outcomes are per unit, gross."""
import asyncio
from app.services.trendline_structure import distinct_breaks, V14_MIN_BARS, V14_CONTACT_GAP
from app.services.trendline_structure import STRUCTURAL_WINDOW, structural_backfill, V14_MIN_SPAN, V14_MAX_SPAN, V14_MIN_ANGLE, V14_MAX_ANGLE, accepted_angle
from app.services import trendline_v14 as entry14, trendline_entry as entry8, trendline_v11 as entry11
import json
import logging
from copy import deepcopy

import httpx
import os
from pathlib import Path
from time import time

from app.domain.candle_quality import acceptable_prices
from app.services.trendline_structure import (best_zones, outside, projected,
                                              LOOKBACK, DISPLAY_BARS, MIN_SPAN, DETECTOR_VERSION, within_touch_limit)
from app.services.market_data import MarketDataService

HOUR = 3_600_000
ENTRY_ENGINE = int(os.getenv("TRENDLINE_ENTRY_ENGINE","8"))
V14_LIVE = ENTRY_ENGINE == 14
SCAN_STEP = entry8.STEP if V14_LIVE else HOUR
INTERVAL = "15m" if V14_LIVE else "1h"
COMPACT = "v14" if ENTRY_ENGINE==14 else ENTRY_ENGINE == 12
V14_FILTERS = "all"
REPORT = Path(os.getenv("DATA_DIR", "data")) / "trendline-paper.json"


def candidate(bars, kind):
    """Compatibility helper: return the ranked structural center line."""
    zone = best_zones(bars).get(kind)
    return zone["line"] if zone else None


def observe_structure(state, bars):
    """Freeze first closes independently from paper positions, eligibility and setup state."""
    if len(bars)<2:
        return
    prev, bar = bars[-2:]
    if state.get("observed_at", -1)>=bar.time_ms:
        return
    state["observed_at"] = bar.time_ms
    events = [e for e in state.get("structural_breaks",[]) if e["time"]>=bar.time_ms-STRUCTURAL_WINDOW]
    for e in events:
        z = e["zone"]
        center = projected(z["line"],bar.time_ms)
        if "retest" not in e and bar.low<=center+z["half_width"] and bar.high>=center-z["half_width"]:
            e["retest"] = bar.time_ms
    confirmed = []
    for pending in state.get("structural_probes",[]):
        z = pending["zone"]
        if pending["first_close"]==prev.time_ms and outside(z,bar,z["kind"]):
            confirmed.append(dict(pending,time=bar.time_ms,side="LONG" if z["kind"]=="HIGH" else "SHORT"))
    if COMPACT == "v14":
        broken = state.setdefault("v14_broken_at", {})
        # A first-close trading setup may already have locked this exact
        # crossing. Still journal it on the second close.
        earlier = {k:t for k,t in broken.items() if t != prev.time_ms}
        confirmed = distinct_breaks(confirmed, earlier)
        for event in confirmed:
            broken[event["zone"]["kind"]] = event["time"]
    events.extend(confirmed)
    state["structural_breaks"] = events
    probes = []
    for z in state.get("structural_watch",[]):
        if not outside(z,prev,z["kind"]) and outside(z,bar,z["kind"]):
            probes.append(dict(first_close=bar.time_ms,zone=z))
    state["structural_probes"] = probes


def refresh_zones(state, bars):
    observe_structure(state,bars)
    monitor = []
    options = {"compact": COMPACT} if COMPACT else {}
    if COMPACT == "v14":
        setup = state.get("setup") or {}
        options.update(broken=state.get("v14_broken_at"),
                       waiting=(setup.get("zone") or {}).get("kind"))
    zones = best_zones(bars, state.get("zones"), monitor, **options)
    for primary in zones.values():
        if primary and primary["confirmed"]:
            monitor.extend([primary,*primary.get("alternatives",[])])
    unique = {(z["kind"],tuple(map(tuple,z["line"]))):z for z in monitor if "kind" in z}
    state["structural_watch"] = [{k:v for k,v in z.items() if k!="alternatives"} for z in unique.values()]
    state["zones"] = zones
    state["lines"] = {kind: zone["line"] if zone else None for kind,zone in zones.items()}
    state["history_bars"] = min(len(bars), LOOKBACK)


def migrate_detector(state, history):
    if state.get("detector_version") == DETECTOR_VERSION and state.get("compact",False)==COMPACT and (
        COMPACT != "v14" or (state.get("structure_policy") == "14.1" and state.get("pivot_cap_ms") == V14_MAX_SPAN
                             and state.get("min_angle") == V14_MIN_ANGLE
                             and state.get("max_angle") == V14_MAX_ANGLE)
    ):
        return
    previous_version = state.get("detector_version")
    # Preserve open trades and journal. Revalidate pending anchors under
    # the shorter window, using candle timestamps (also for equity sessions).
    setup = state.get("setup") or {}
    zone = setup.get("zone") or {}
    anchors = zone.get("line") or []
    if COMPACT == "v14":
        # Legacy clusters lack the excursion history needed to revalidate their spacing.
        if state.get("pivot_cap_ms") == 72*HOUR:
            state["setup"] = None
            state.pop("chart_breakouts", None)
        state["structure_policy"] = "14.1"
        state["pivot_min_ms"] = V14_MIN_SPAN
        state["pivot_cap_ms"] = V14_MAX_SPAN
        state["min_angle"] = V14_MIN_ANGLE
        state["max_angle"] = V14_MAX_ANGLE
        for key in ("v14_pending", "v14_breaks", "breakout_probe"):
            state.pop(key, None)
        if not state.get("position") and setup and (
            not accepted_angle(abs(zone.get("angle", 0)), COMPACT)
            or len(anchors) != 2 or not V14_MIN_SPAN <= anchors[1][0] - anchors[0][0] <= V14_MAX_SPAN
            or zone.get("span", 0) < V14_MIN_BARS
            or any(not V14_CONTACT_GAP <= b["first"]-a["last"] <= V14_MAX_SPAN for a,b in
                   zip(zone.get("clusters", []), zone.get("clusters", [])[1:]))
            or (setup.get("engine") == 14 and "swing" not in setup)
        ):
            state["setup"] = None
    available = {bar.time_ms for bar in history[-LOOKBACK:]}
    valid = (zone.get("span", 0) >= MIN_SPAN and len(anchors) == 2
             and all(anchor[0] in available for anchor in anchors))
    # Old pending signals belong to the previous ranking policy. Existing
    # open positions and closed history are preserved exactly.
    if not state.get("position") and (previous_version in (4, 5)
            or not within_touch_limit(anchors, zone.get("clusters", []))
            or (not valid and setup.get("engine") not in (8,11,12,14))):
        state["setup"] = None
    if previous_version not in (7,9):
        state.pop("breakout_probe", None)
    state["compact"] = COMPACT
    state["structural_breaks"] = structural_backfill(history,compact=COMPACT) if COMPACT else structural_backfill(history)
    if COMPACT == "v14":
        broken = state.setdefault("v14_broken_at", {})
        for event in state["structural_breaks"]:
            kind = event["zone"]["kind"]
            broken[kind] = max(broken.get(kind, -1), event["time"])
        current = state.get("setup") or {}
        kind = (current.get("zone") or {}).get("kind")
        if kind and "broken" in current:
            broken[kind] = max(broken.get(kind, -1), current["broken"])
    state["observed_at"] = history[-1].time_ms if history else -1
    state.pop("structural_probes",None)
    state.pop("structural_watch",None)
    refresh_zones(state, history)
    state["detector_version"] = DETECTOR_VERSION


def strongest(matches):
    """Stable order favors primary on same-side ties. Skip opposing ties."""
    if not matches:
        return []
    score = max(p["zone"].get("score", 0) for p in matches)
    best = [p for p in matches if p["zone"].get("score", 0) == score]
    return best if len({p.get("kind", "HIGH") for p in best}) == 1 else []


def advance(state, history, bar, allow_entry=True, scan=True):
    pos = state["position"]
    if pos:
        long = pos["side"] == "LONG"
        stop, target = pos["stop"], pos["target"]
        hit_stop = bar.low <= stop if long else bar.high >= stop
        hit_target = bar.high >= target if long else bar.low <= target
        if hit_stop or hit_target:
            price = (min(bar.open, stop) if long else max(bar.open, stop)) if hit_stop else target
            state["closed"].append(dict(pos, exit=price, ended=bar.time_ms + HOUR,
                                        reason="SL" if hit_stop else "TP"))
            state["position"] = None
    setup = state.get("setup")
    if setup and allow_entry and not state["position"]:
        side = setup.get("side", "LONG")  # Legacy pending setups were LONG.
        long = side == "LONG"
        trigger_key, swing_key = ("peak", "low") if long else ("trough", "high")
        if setup.get(trigger_key) is None:
            pivot = history[-3] if len(history) >= 5 else None
            if pivot and pivot.time_ms >= setup["broken"]:
                if long and pivot.high == max(c.high for c in history[-5:]):
                    setup["peak"] = pivot.high
                    setup["low"] = min(c.low for c in history[-2:])
                elif not long and pivot.low == min(c.low for c in history[-5:]):
                    setup["trough"] = pivot.low
                    setup["high"] = max(c.high for c in history[-2:])
        trigger = setup.get(trigger_key)
        if trigger is not None:
            crossed = bar.high > trigger if long else bar.low < trigger
            if crossed:
                entry = max(bar.open, trigger) if long else min(bar.open, trigger)
                stop = setup[swing_key] * (0.9999 if long else 1.0001)
                target = entry + 2 * (entry - stop)
                # Reject impossible prices or inverted risk, including extreme gaps.
                if min(entry, stop, target) > 0 and (stop < entry if long else stop > entry):
                    trade = dict(side=side, entry=entry, stop=stop, target=target,
                                 opened=bar.time_ms, line=setup["line"], zone=setup.get("zone"))
                    hit_stop = bar.low <= stop if long else bar.high >= stop
                    hit_target = bar.high >= target if long else bar.low <= target
                    if hit_stop or hit_target:
                        state["closed"].append(dict(trade, exit=stop if hit_stop else target,
                                                    ended=bar.time_ms + HOUR,
                                                    reason="SL" if hit_stop else "TP"))
                    else:
                        state["position"] = trade
                state["setup"] = None
            else:
                setup[swing_key] = (min(setup[swing_key], bar.low) if long
                                    else max(setup[swing_key], bar.high))
    elif not allow_entry:
        state["setup"] = None
    if scan:
        previous = state.get("zones")
        if previous is None:
            previous = best_zones(history, compact=COMPACT) if COMPACT else best_zones(history)
        if not state.get("setup") and not state["position"] and not setup and allow_entry:
            probe = state.pop("breakout_probe", None)
            if probe and history and history[-1].time_ms == probe["first_close"]:
                pending = [probe, *probe.get("others", [])]
                matches = [p for p in pending if outside(p["zone"], bar, p.get("kind", "HIGH"))]
                winners = strongest(matches)
                if winners:
                    zone = winners[0]["zone"]
                    kind = winners[0].get("kind", "HIGH")
                    side = "LONG" if kind == "HIGH" else "SHORT"
                    state["setup"] = dict(broken=bar.time_ms, line=zone["line"],
                                          zone=zone, side=side)
                    # Observational journal only: record the actual confirmed probe.
                    # Never read this history in execution or scoring decisions.
                    event = dict(time=bar.time_ms, first_close=probe["first_close"],
                                 side=side, zone=zone)
                    history_events = state.get("chart_breakouts", [])
                    state["chart_breakouts"] = [e for e in history_events
                        if (e["time"], e["side"]) != (event["time"], side)] + [event]
            if not state.get("setup"):
                candidates = []
                for kind in ("HIGH", "LOW"):
                    primary = previous.get(kind)
                    if not primary:
                        continue
                    for zone in (primary, *primary.get("alternatives", [])[:1]):
                        if (zone["confirmed"] and history
                                and not outside(zone, history[-1], kind)
                                and outside(zone, bar, kind)):
                            candidates.append(dict(first_close=bar.time_ms, zone=zone, kind=kind))
                if candidates:
                    state["breakout_probe"] = dict(candidates[0], others=candidates[1:])
        else:
            state.pop("breakout_probe", None)
        if "chart_breakouts" in state:
            state["chart_breakouts"] = [e for e in state["chart_breakouts"]
                if e["time"] >= bar.time_ms - 48*HOUR][-48:]
        refresh_zones(state, history+[bar])
    state["cursor"] = bar.time_ms


BOOK = REPORT.parent / "trendline-live" / ("paper-v14-72h.json" if V14_LIVE else "paper-v1.json")
MARGIN = 50.0 if V14_LIVE else 25.0
LEVERAGE = 5
NOTIONAL = MARGIN * LEVERAGE
COST = 0.0011  # Same per-side fee plus slippage assumption as the replay.
STOCKS = "NVDA AAPL GOOGL MSFT AMZN AVGO META TSLA TSM WMT LLY JPM V ORCL XOM JNJ ASML MU COST AMD NFLX PLTR INTC CSCO IBM AMAT QCOM CRM LRCX GS BA DIS DELL HOOD COIN MSTR".split()
logger = logging.getLogger(__name__)
_HISTORY_CACHE = {}
HISTORY_CAP = LOOKBACK + STRUCTURAL_WINDOW//HOUR + 2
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
    floating = sum(NOTIONAL * s["position"].get("remaining",1) * (s["mark"]/s["position"]["entry"]-1)
                   * (-1 if s["position"].get("side") == "SHORT" else 1)
                   for s in positions)
    equity = book["balance"] + floating
    reserved = MARGIN*sum(s["position"].get("remaining",1) for s in positions)
    return dict(balance=book["balance"], equity=equity, reserved=reserved,
                free=equity-reserved, floating=floating, positions=len(positions))


def settle(book, trade):
    ratio = trade["exit"]/trade["entry"]
    direction = -1 if trade.get("side") == "SHORT" else 1
    trade["net"] = trade.get("realized",0) + NOTIONAL * (trade.get("remaining",1)*(direction*(ratio-1)-COST*ratio)-COST)
    # Entry cost was booked on opening.
    book["balance"] += trade["net"] + NOTIONAL*COST - trade.get("realized",0)


def process(book, symbol, bars, i, enabled, partial=False):
    state = book["states"][symbol]
    bar = bars[i]
    state["mark"] = bar.close
    consumed = state.get("live_bar") == bar.time_ms
    if consumed and not state["position"]:
        if not partial:
            refresh_zones(state, bars[max(0,i+1-LOOKBACK):i+1])
            state.pop("breakout_probe", None)
            state["cursor"] = bar.time_ms
        return
    if partial and not state.get("setup") and not state["position"]:
        return
    original_cursor = state["cursor"]
    before = len(state["closed"])
    old = state["position"]
    # Run the identical strategy first. Admit a new fill only with available margin.
    # Partial OHLC is cumulative. Commit setup changes only after the hour
    # closes, or immediately on a fill. A fill consumes this symbol/bar.
    working = dict(state, setup=deepcopy(state.get("setup")), lines=dict(state["lines"]),
                   closed=list(state["closed"])) if partial else state
    advance(working, bars[max(0,i-LOOKBACK):i], bar, enabled and not consumed, scan=not partial)
    if partial:
        if working["position"] is old and len(working["closed"]) == before:
            return
        state.update(working, cursor=original_cursor, live_bar=bar.time_ms)
    added = state["closed"][before:]
    if old and added:
        settle(book, added.pop(0))
    new = state["position"] if state["position"] is not old else None
    if new or added:
        state["position"] = None
        if account(book)["free"] >= MARGIN + NOTIONAL*COST:
            book["balance"] -= NOTIONAL*COST
            state["position"] = new
            for trade in added:
                settle(book, trade)
        elif added:
            del state["closed"][-len(added):]


def quarter_active(state):
    return (state.get("position") or state.get("setup") or {}).get("engine") in (8,11,12,14)


def hourly(book,symbol,bars,i,enabled):
    state = book["states"][symbol]
    previous_zones = state.get("zones") or {}
    if ENTRY_ENGINE==14:
        entry14.observe(state,bars[i-1] if i else None,bars[i],SCAN_STEP)
    if quarter_active(state):
        state.update(cursor=bars[i].time_ms,mark=bars[i].close)
        refresh_zones(state,bars[max(0,i+1-LOOKBACK):i+1])
        return
    if ENTRY_ENGINE in (11,12,14):
        state.pop("breakout_probe",None)
    process(book,symbol,bars,i,enabled)
    if ENTRY_ENGINE in (11,12,14) and state.get("breakout_probe"):
        probe = state.pop("breakout_probe")
        options = [probe,*probe.get("others",[])]
        if ENTRY_ENGINE==14 and V14_FILTERS in ("break","all"):
            locks = state.get("v14_broken_at", {})
            options = [p for p in options
                       if p["zone"]["line"][1][0] > locks.get(p["kind"], -1)
                       and entry14.valid_break(p,bars[i],previous_zones.get(p["kind"]))]
        winners = strongest(options)
        if winners:
            context = entry14.complete_hours(bars[:i+1]) if V14_LIVE else bars[:i+1]
            state["setup"] = entry11.arm(winners[0],context,SCAN_STEP)
            state["setup"]["engine"] = ENTRY_ENGINE
            if ENTRY_ENGINE == 14:
                # process() already refreshed zones on this candle. Retire that
                # direction immediately, without changing the frozen setup.
                kind = winners[0]["kind"]
                state.setdefault("v14_broken_at", {})[kind] = bars[i].time_ms
                state["structural_probes"] = [p for p in state.get("structural_probes", [])
                                              if p["zone"]["kind"] != kind]
                state["structural_probes"].append(dict(first_close=bars[i].time_ms,
                                                       zone=winners[0]["zone"]))
                state["zones"][kind] = None
                state["lines"][kind] = None
                state["structural_watch"] = [z for z in state.get("structural_watch", [])
                                             if z["kind"] != kind]
                state["setup"]["swing"] = entry14.breakout_swing(
                    context, state["setup"]["side"]
                )
            state.pop("entry_cancel",None)
        return
    if state.get("setup"):
        entry8.arm(state["setup"],bars[max(0,i-14):i+1])
        state.pop("entry_cancel",None)


def quarter(book,symbol,rows,i,enabled,mode="AB",partial=False):
    state = book["states"][symbol]
    p = state.get("position")
    current = p or state.get("setup")
    bar = rows[i]
    if not quarter_active(state) or bar.time_ms<current["next_bar"]:
        return
    if partial and not p:
        return
    state["mark"] = bar.close
    if not partial:
        current["next_bar"] = bar.time_ms+entry8.STEP
    if p:
        trade = entry8.exit_trade(p,bar)
        # Commit TP1 only on closed bars. Stop wins ambiguous bars.
        if p.get("engine")==11 and "tp1_at" not in p:
            hit = bar.high>=p["tp1"] if p["side"]=="LONG" else bar.low<=p["tp1"]
            if hit and (not trade or trade["reason"]!="SL"):
                if partial:
                    return
                ratio = p["tp1"]/p["entry"]
                sign = 1 if p["side"]=="LONG" else -1
                gain = .5*NOTIONAL*(sign*(ratio-1)-COST*ratio)
                book["balance"] += gain
                p.update(realized=gain,remaining=.5,stop=p["entry"],tp1_at=bar.time_ms+entry8.STEP)
                if trade:
                    trade.update(p)
        if trade:
            if partial:
                trade["ended"] = int(time()*1000)
            settle(book,trade)
            state["closed"].append(trade)
            state["position"] = None
        return
    if i<14:
        raise ValueError("Insufficient ATR history")
    history = rows[max(0,i-24):i+1]
    if current.get("engine") in (11,12,14):
        trade,reason = entry11.decision(current,history)
    else:
        trade,reason = entry8.decision(current,history,mode)
    if trade and current.get("engine")==14 and V14_FILTERS=="all" and entry14.blocked(state,trade["side"]):
        trade,reason = None,"opposing_break"
    if trade:
        if not enabled:
            reason = "missed_close"
        elif account(book)["free"] < MARGIN+NOTIONAL*COST:
            reason = "margin"
        else:
            book["balance"] -= NOTIONAL*COST
            state["position"] = trade
    if reason:
        state["entry_cancel"] = dict(reason=reason,time=bar.time_ms+entry8.STEP)
    if reason or trade:
        state["setup"] = None


async def execution_feed(service,symbol,start,now,crypto):
    rows = {}
    cursor = now
    for _ in range(12):
        page = await service._fetch_klines_window(symbol,"15m",200,end_time_ms=cursor)
        earlier = [b for b in page if b.time_ms<cursor]
        if not earlier:
            break
        rows.update({b.time_ms:b for b in earlier})
        cursor = min(rows)
        if cursor<=start and (len(earlier)<200 or sum(t<start for t in rows)>=15):
            break
    ordered = [rows[t] for t in sorted(rows)]
    entry8.validate(ordered,start,now,crypto)
    return ordered


def backup_v14_before_migration(path, book):
    if book.get("pivot_cap_ms") == V14_MAX_SPAN or not path.exists():
        return
    # save() atomically replaces the live file. Keep an independent byte copy.
    backup = path.with_name("paper-v14-before-60h.json")
    if backup.exists():
        json.loads(backup.read_bytes())
        return
    tmp = backup.with_suffix(".tmp")
    raw = path.read_bytes()
    if json.loads(raw) != book:
        raise RuntimeError("Paper journal changed during backup")
    with tmp.open("wb") as target:
        target.write(raw)
        target.flush()
        os.fsync(target.fileno())
    if tmp.read_bytes() != raw:
        raise IOError("Paper journal backup verification failed")
    tmp.replace(backup)


async def tick():
    service = MarketDataService()
    book = json.loads(BOOK.read_text()) if BOOK.exists() else dict(balance=1000., states={}, updated=0)
    allow_entries = True
    if V14_LIVE:
        backup_v14_before_migration(BOOK, book)
        book.update(pivot_cap_ms=V14_MAX_SPAN,
                    interval=INTERVAL, margin=MARGIN, leverage=LEVERAGE, initial_balance=1000.)
    if os.getenv("MARKET_HUB") == "1":
        try:
            async with httpx.AsyncClient(timeout=10) as client:
                response = await client.get("http://market-hub:8010/universe")
                response.raise_for_status()
                snapshot = response.json()
            groups = {key:[m["symbol"] for m in snapshot["markets"] if m["group"]==group]
                      for key,group in (("crypto","other"),("stocks","stocks"))}
            if V14_LIVE and (any(len(g) != 30 for g in groups.values())
                             or len(set(groups["crypto"] + groups["stocks"])) != 60):
                raise ValueError("Incomplete Market Hub universe for V14")
            book.update(groups=groups,updated=snapshot["stamp"])
        except Exception:
            if "groups" not in book:
                raise
            allow_entries = False
            logger.exception("Ranking unavailable, managing existing positions only")
    elif V14_LIVE:
        book.update(groups=dict(crypto=entry14.SYMBOLS, stocks=[]), updated=int(time()))
    elif time()-book["updated"] >= 7*86400:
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
            recent = await service._fetch_klines_window(symbol,INTERVAL,175,end_time_ms=now)
            if not recent:
                raise ValueError("No recent candles")
            merged = {b.time_ms:b for b in _HISTORY_CACHE.get(symbol, [])}
            if merged and recent[0].time_ms > max(merged)+SCAN_STEP and symbol in groups["crypto"]:
                merged.clear()
            merged.update({b.time_ms:b for b in recent})
            for _ in range(MAX_HISTORY_PAGES):
                if len(merged) >= HISTORY_CAP:
                    break
                oldest = min(merged)
                older = await service._fetch_klines_window(symbol,INTERVAL,200,end_time_ms=oldest)
                added = {b.time_ms:b for b in older if b.time_ms < oldest}
                if not added:
                    break
                merged.update(added)
                if len(older) < 200:
                    break
        raw = sorted(merged.values(),key=lambda b:b.time_ms)[-HISTORY_CAP-1:]
        if any(not acceptable_prices(b,raw[i-1],SCAN_STEP) for i,b in enumerate(raw) if i):
            _HISTORY_CACHE.pop(symbol,None)
            raise ValueError("Invalid candle history")
        bars = raw[1:]  # Prior candle retained for carried-open validation.
        if bars and bars[-1].time_ms == now//SCAN_STEP*SCAN_STEP:
            forming[symbol] = bars[-1]
        bars = [b for b in bars if b.time_ms+SCAN_STEP <= now]
        if len(bars)<(LOOKBACK+1 if V14_LIVE else 90):
            raise ValueError("Insufficient candle history")
        if symbol in groups["crypto"] and any(b.time_ms-a.time_ms!=SCAN_STEP for a,b in zip(bars,bars[1:])):
            _HISTORY_CACHE.pop(symbol,None)
            raise ValueError("Missing crypto candle")
        _HISTORY_CACHE[symbol] = [b for b in raw if b.time_ms+SCAN_STEP <= now]
        return bars
    results = await asyncio.gather(*(load(s) for s in tracked),return_exceptions=True)
    events = []
    book["errors"] = {}
    for symbol,bars in zip(tracked,results):
        if isinstance(bars, BaseException):
            book["errors"][symbol] = str(bars)[:160]
            continue
        st = book["states"].setdefault(symbol,dict(cursor=bars[-1 if V14_LIVE else -2].time_ms,position=None,
                                                    lines={},closed=[],mark=bars[-1].close))
        idx = next((i for i,b in enumerate(bars) if b.time_ms==st["cursor"]),None)
        if idx is None or any(b.time_ms<=a.time_ms for a,b in zip(bars,bars[1:])):
            book["errors"][symbol] = "History gap"
            continue
        if symbol in groups["crypto"] and any(b.time_ms-a.time_ms!=SCAN_STEP for a,b in zip(bars,bars[1:])):
            book["errors"][symbol] = "Missing crypto candle"
            continue
        # Keep V7 positions intact. Never reinterpret legacy pending pivots.
        if st.get("setup") and not quarter_active(st):
            st["setup"] = None
        if st.get("setup") and (not allow_entries or symbol not in active or now>st["setup"]["expires"]+180000):
            st["entry_cancel"] = dict(reason="expired" if now>st["setup"]["expires"] else "missed_close",time=now)
            st["setup"] = None
        migrate_detector(st, bars[:idx+1])
        for i in range(idx+1,len(bars)):
            events.append((bars[i].time_ms,symbol,i))
        st["candles"] = [[b.time_ms, b.open, b.high, b.low, b.close] for b in bars[-DISPLAY_BARS:]]
        st["prices"] = [[b.time_ms,b.close] for b in bars[-DISPLAY_BARS:]]
    histories = dict(zip(tracked,results))
    if V14_LIVE:
        # Match replay ordering. Historical bars can settle positions but never fill late.
        for t,symbol,i in sorted(events):
            enabled = allow_entries and symbol in active and 0 <= int(time()*1000)-(t+SCAN_STEP) <= 180000
            quarter(book,symbol,histories[symbol],i,enabled)
            hourly(book,symbol,histories[symbol],i,enabled)
        for symbol,bar in forming.items():
            if symbol not in book["errors"]:
                book["states"][symbol]["mark"] = bar.close
        book.update(entry_engine=ENTRY_ENGINE, checked=int(time()))
        save(BOOK,book)
        return
    for _,symbol,i in sorted(events):
        hourly(book,symbol,histories[symbol],i,allow_entries and symbol in active)
    async def load_quarters(symbol):
        state = book["states"][symbol]
        current = state.get("position") or state["setup"]
        async with limit:
            return await execution_feed(service,symbol,current["next_bar"],now,symbol in groups["crypto"])
    executing = [s for s in tracked if quarter_active(book["states"].get(s,{}))]
    feeds = dict(zip(executing,await asyncio.gather(*(load_quarters(s) for s in executing),return_exceptions=True)))
    quarters = []
    for symbol,rows in feeds.items():
        if isinstance(rows,BaseException):
            book["errors"][symbol] = str(rows)[:160]
            continue
        st = book["states"][symbol]
        start = (st.get("position") or st["setup"])["next_bar"]
        if not st.get("position") and sum(b.time_ms<start for b in rows)<14:
            book["errors"][symbol] = "Insufficient 15m warmup"
            continue
        quarters.extend((b.time_ms,symbol,i) for i,b in enumerate(rows) if b.time_ms>=start)
    for t,symbol,i in sorted(quarters):
        enabled = (allow_entries and symbol in active and symbol not in book["errors"]
                   and 0 <= now-(t+entry8.STEP) <= 180000)
        quarter(book,symbol,feeds[symbol],i,enabled,partial=t+entry8.STEP>now)
    for symbol in sorted(forming):
        if symbol in book["errors"]:
            continue
        if symbol in feeds:
            book["states"][symbol]["mark"] = forming[symbol].close
            continue
        bars = histories[symbol] + [forming[symbol]]
        process(book,symbol,bars,len(bars)-1,allow_entries and symbol in active,partial=True)
    book["entry_engine"] = ENTRY_ENGINE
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
