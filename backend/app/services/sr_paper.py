"""Hourly closed-candle simulation. No exchange/account access. Results in gross R."""
from copy import deepcopy
from statistics import median

from app.services.sr_active import lifecycle, local_ranges

HOUR = 3600000


def watch(bars, zones, old):
    """Freeze known zones before the next bar. Keep lost/consumed levels for breaks."""
    index = {b[0]: i for i, b in enumerate(bars)}
    tr = local_ranges(bars)
    tracked = []
    for z in old:
        i = index.get(z["first"])
        if i is None or bars[-1][0] - z["seen"] > 72*HOUR:
            continue
        life = lifecycle(bars, dict(z, origin=i))
        if life["state"] == "Invalidated":
            continue
        tracked.append(dict(z, state=life["state"], tests=len(life["retests"])))
    for row in zones:
        if row.get("display_scope") == "context":
            continue
        i = index.get(row["first"])
        if i is None or i < 24:
            continue
        sign = 1 if row["kind"] == "support" else -1
        atr = max(median(tr[i-24:i]), row["low"]*1e-10)
        tracked = [z for z in tracked if not (z["sign"] == sign and z["first"] == row["first"])]
        tracked.append(dict(first=row["first"], sign=sign, low=row["low"], high=row["high"],
                            seen=bars[-1][0], atr=atr, state=row["state"], tests=row["retests"]))
    return tracked


def signal(z, prev, bar, mode):
    t, o, h, l, c = bar
    lo, hi, s = z["low"], z["high"], z["sign"]
    near, far = (hi, lo) if s == 1 else (lo, hi)
    direction = s if mode == "bounce" else -s
    edge = near if mode == "bounce" else far
    if mode == "bounce":
        if z["state"] not in ("Fresh", "Tested") or z["tests"] >= 2:
            return
        if s*(prev[4]-near) <= 0:
            return
    if l > hi or h < lo or direction*(c-o) <= 0 or direction*(c-edge) <= 0:
        return
    stop = min(lo, l)-.1*z["atr"] if direction == 1 else max(hi, h)+.1*z["atr"]
    target = c+2*(c-stop)
    if min(stop,target) <= 0:
        return
    return dict(mode=mode, side="LONG" if direction == 1 else "SHORT",
                time=t+HOUR, entry=c, stop=stop, target=target, zone=z)


def settle(state, bar):
    p = state.get("position")
    if not p:
        return
    t, o, h, l, _ = bar
    long = p["side"] == "LONG"
    loss = l <= p["stop"] if long else h >= p["stop"]
    win = h >= p["target"] if long else l <= p["target"]
    if loss or win:
        # Conservative ordering when OHLC cannot identify the first fill.
        price = (min(o,p["stop"]) if long else max(o,p["stop"])) if loss else p["target"]
        trade = dict(p, ended=t+HOUR, exit=price, reason="SL" if loss else "TP",
                     result=round((price-p["entry"])/(p["entry"]-p["stop"]), 3))
        state["closed"] = (state.get("closed", [])+[trade])[-50:]
        state["position"] = None


def update(previous, bars, zones):
    """Bootstrap without historical fills. Scan only pre-existing levels on the next bar."""
    last = bars[-1][0]
    cursor = previous.get("cursor")
    if cursor is not None and last <= cursor:
        return previous
    state = deepcopy(previous)
    if cursor is not None:
        if state.get("position") and cursor < bars[0][0]:
            raise ValueError("S/R paper history gap; position needs reconciliation")
        for b in bars:
            if b[0] > cursor:
                settle(state, b)
    waiting = []
    signals = []
    if cursor is not None and bars[-2][0] == cursor and not state.get("position"):
        prev, bar = bars[-2:]
        for item in state.get("waiting", []):
            z = item["zone"]
            s = z["sign"]
            far = z["low"] if s == 1 else z["high"]
            if last > item["expires"] or s*(bar[4]-far) >= 0:
                continue
            choice = signal(z, prev, bar, "retest")
            if choice:
                signals.append(choice)
            else:
                waiting.append(item)
        for z in state.get("watch", []):
            s = z["sign"]
            far = z["low"] if s == 1 else z["high"]
            beyond = -s*(bar[4]-far)
            if beyond > .35*z["atr"] or (beyond > 0 and s*(prev[4]-far) < 0):
                waiting.append(dict(zone=z, expires=last+6*HOUR))
            else:
                choice = signal(z, prev, bar, "bounce")
                if choice:
                    signals.append(choice)
    if signals and len({p["side"] for p in signals}) == 1:
        state["position"] = signals[0]
    state["waiting"] = [] if state.get("position") else waiting
    state["watch"] = watch(bars, zones, state.get("watch", []))
    state["cursor"] = last
    return state
