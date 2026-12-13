"""15m.v10.1 — isolated, public data only. Candles define setups, prints fill them."""

import os
from math import isfinite
from pathlib import Path

from app.services.trendline_structure import atr_series, body_edge, projected

BOOK = Path(os.getenv("DATA_DIR", "data")) / "trendline-15m" / "paper.json"
VERSION = "15m.v10.1"
STEP = 900_000
AWAY = 3
WINDOW = 720
MAX_GAP = 7 * 24 * 4 * STEP


def swings(bars, kind, atr, wick=True):
    sign = 1 if kind == "HIGH" else -1
    edge = [
        sign * ((c.high if sign > 0 else c.low) if wick else body_edge(c, kind))
        for c in bars
    ]
    opposite = [sign * (c.low if sign > 0 else c.high) for c in bars]
    for i in range(4, len(bars) - 4):
        level = edge[i]
        if level != max(edge[i - 4 : i + 5]) or level in edge[i - 4 : i]:
            continue
        if (
            level - max(min(opposite[i - 4 : i]), min(opposite[i + 1 : i + 5]))
            >= atr[i]
        ):
            yield i, sign * level


def detect(bars):
    """Fit descending highs and ascending lows, ranking distinct reactions."""
    atr = atr_series(bars)
    if not atr or atr[-1] <= 0:
        return []
    found = []
    for kind, sign in (("HIGH", 1), ("LOW", -1)):
        candidates = []
        for wick in (True, False):
            points = list(swings(bars, kind, atr, wick))[-24:]
            for j, (b, q) in enumerate(points):
                for a, p in points[:j]:
                    dt = bars[b].time_ms - bars[a].time_ms
                    if b - a < 45 or dt > MAX_GAP or sign * (p - q) < atr[b]:
                        continue
                    line = [[bars[a].time_ms, p], [bars[b].time_ms, q]]
                    if any(
                        sign * (c.close - projected(line, c.time_ms)) > 0.2 * atr[i]
                        for i, c in enumerate(bars[a:], a)
                    ):
                        continue
                    touches = [a]
                    for i, price in points:
                        if (
                            i >= touches[-1] + 4
                            and abs(price - projected(line, bars[i].time_ms))
                            <= 0.25 * atr[i]
                        ):
                            touches.append(i)
                    if any(
                        bars[y].time_ms - bars[x].time_ms > MAX_GAP
                        for x, y in zip(touches, touches[1:])
                    ):
                        continue
                    candidates.append(
                        dict(
                            line=line,
                            side="LONG" if sign == 1 else "SHORT",
                            touches=len(touches),
                            wick=wick,
                            recent=touches[-1],
                        )
                    )
        chosen = []
        for z in sorted(
            candidates, key=lambda x: (x["touches"], x["recent"]), reverse=True
        ):
            if all(
                abs(
                    projected(z["line"], bars[-1].time_ms)
                    - projected(old["line"], bars[-1].time_ms)
                )
                > 0.5 * atr[-1]
                for old in chosen
            ):
                chosen.append(z)
            if len(chosen) == 2:
                break
        found.extend(chosen)
    return found


def levels(bars, entry, side):
    """Nearest confirmed, unbroken low/high; leave a buffer only beyond the stop."""
    atr = atr_series(bars)
    support, resistance = [], []
    for kind in ("LOW", "HIGH"):
        for i, price in swings(bars, kind, atr):
            if (
                kind == "LOW"
                and price < entry
                and all(c.close >= price for c in bars[i + 1 :])
            ):
                support.append(price)
            if (
                kind == "HIGH"
                and price > entry
                and all(c.close <= price for c in bars[i + 1 :])
            ):
                resistance.append(price)
    if not support or not resistance:
        return None
    low, high = max(support), min(resistance)
    pad = 0.15 * atr[-1]
    stop, target = (low - pad, high) if side == "LONG" else (high + pad, low)
    if stop <= 0:
        return None
    return dict(
        stop=stop,
        target=target,
        support=low,
        resistance=high,
        rr=abs(target - entry) / abs(stop - entry),
    )


def direction(z):
    return 1 if z["side"] == "LONG" else -1


def close_bar(state, bars):
    c = bars[-1]
    if c.time_ms <= state.get("cursor", -1):
        return
    setup = state.get("setup")
    if setup:
        t = projected(setup["line"], c.time_ms)
        away = c.low > t if setup["side"] == "LONG" else c.high < t
        if not away or c.time_ms - setup["broken"] > MAX_GAP:
            state["setup"] = None
        else:
            setup["away"] += 1
    if not state.get("position") and not state.get("setup") and len(bars) >= 2:
        for z in state.get("lines", []):
            prior = bars[-2]
            if (
                direction(z) * (prior.close - projected(z["line"], prior.time_ms)) <= 0
                and direction(z) * (c.close - projected(z["line"], c.time_ms)) > 0
            ):
                state["setup"] = dict(z, broken=c.time_ms, away=0)
                break
    state.update(cursor=c.time_ms, lines=detect(bars))


def print_trade(state, bars, ts, price):
    """A resting simulated limit is fixed at the projected value for each 15m bar."""
    if not isfinite(price) or price <= 0 or ts < state.get("tick", 0):
        return False
    state.update(mark=price, tick=ts)
    start = ts // STEP * STEP
    live = state.get("live")
    if not live or live[0] != start:
        state["live"] = [start, price, price, price, price]
    else:
        live[2], live[3], live[4] = max(live[2], price), min(live[3], price), price
    pos = state.get("position")
    if pos:
        d = direction(pos)
        if d * (price - pos["stop"]) <= 0 or d * (price - pos["target"]) >= 0:
            reason = "SL" if d * (price - pos["stop"]) <= 0 else "TP"
            fill = price if reason == "SL" else pos["target"]
            state["last"] = dict(
                pos,
                closed=ts,
                exit=fill,
                reason=reason,
                gross_pct=100 * d * (fill / pos["entry"] - 1),
            )
            state["position"] = None
            return True
        return False
    s = state.get("setup")
    if not s or s["away"] < AWAY or start != state["cursor"] + STEP:
        return False
    entry = projected(s["line"], start)
    if direction(s) * (price - entry) > 0:
        return False
    state["setup"] = None
    limits = levels(bars, entry, s["side"]) if entry > 0 else None
    if not limits:
        state["skip"] = ts
        return True
    state["position"] = dict(s, opened=ts, entry=entry, **limits)
    if direction(s) * (price - limits["stop"]) <= 0:
        print_trade(state, bars, ts, price)
    return True
