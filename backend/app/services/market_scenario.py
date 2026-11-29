"""Persistent four-hour market context, independent of intraday order lifetimes."""
import json
from datetime import datetime, timezone
from pathlib import Path

from app.services.verified_trade_plan import atr, trend

STEP = 14_400_000


def event_risk(now_ms, path=Path("/app/data/market_events.json")):
    """Operator-verified calendar or news windows in UTC epoch milliseconds."""
    try:
        rows = json.loads(path.read_text())
        if not isinstance(rows, list):
            raise ValueError
        for row in rows:
            if (isinstance(row, dict) and isinstance(row.get("source"), str)
                    and row["source"].startswith("https://") and isinstance(row.get("title"), str)
                    and isinstance(row.get("start_ms"), int) and isinstance(row.get("end_ms"), int)
                    and row["start_ms"] <= now_ms < row["end_ms"]):
                return {"status": "pause", "title": row["title"][:120], "source": row["source"]}
        return {"status": "no_listed_event"}
    except (OSError, ValueError):
        return {"status": "unavailable"}


def channel_cutoff(drawings):
    return max((stamp for key, stamp in drawings["replacement_after"].items()
                if key in ("4h:ascending_channel", "4h:descending_channel")), default=0)


def _formation_penalty(exits, volatility):
    """Measure worst overshoot in ATR and extra consecutive closes on the same side."""
    previous = 0.
    run = longest = 0
    deepest = 0.
    for depth in exits:
        deepest = max(deepest, abs(depth))
        if depth:
            run = run + 1 if previous * depth > 0 else 1
            longest = max(longest, run)
        else:
            run = 0
        previous = depth
    return deepest / volatility + max(0, longest - 1)


def _independent_touches(points):
    separated = []
    for point in points:
        if not separated or point.index - separated[-1].index >= 6:
            separated.append(point)
    return separated


def broad_channel(bars, swings, *, since=0, daily="unclear", allow_provisional=False):
    """Fit parallel boundaries using separated, confirmed reactions on both sides."""
    volatility = atr(bars)
    tolerance = volatility * .5
    if not tolerance:
        return None
    local_atr = {bar.time_ms: atr(bars[max(0, i-14):i+1]) or bar.high-bar.low
                 for i, bar in enumerate(bars)}
    best, score = None, ()
    for side, kind, sign in (("upper", "HIGH", 1), ("lower", "LOW", -1)):
        points = [p for p in swings if p.kind == kind and p.time_ms >= since]
        for i, a in enumerate(points):
            for b in points[i+1:]:
                span = b.index - a.index
                if span < 24 or len(bars)-1-b.index > span or sign*(b.price-a.price) >= -tolerance:
                    continue
                slope = (b.price-a.price)/(b.time_ms-a.time_ms)
                def line(t):
                    return a.price + slope*(t-a.time_ms)
                others = [p for p in swings if p.kind != kind and p.index >= a.index]
                if not others:
                    continue
                primary_touches = [p for p in points if p.index >= a.index
                                   and abs(line(p.time_ms) - p.price) <= tolerance]
                # Compare every supported parallel boundary, including inner ones.
                distances = sorted({sign*(line(p.time_ms)-p.price) for p in others}, reverse=True)
                for width in distances:
                    if width <= 2*tolerance:
                        break
                    touches = _independent_touches(p for p in others
                                                   if abs(sign*(line(p.time_ms)-p.price)-width)
                                                   <= min(.5 * local_atr[bars[p.index].time_ms], .12 * width))
                    opposite_span = touches[-1].index - touches[0].index
                    provisional = opposite_span < 6
                    if provisional and not allow_provisional:
                        continue
                    # Earlier closes describe the fit. Only after both edges
                    # have two separated anchors can a close invalidate it.
                    second_touch = next((p for p in touches if p.index >= touches[0].index + 6), touches[0])
                    established = max(b.index, second_touch.index)
                    def signed_exit(c):
                        distance = sign * (line(c.time_ms + STEP) - c.close)
                        band = min(.5 * local_atr[c.time_ms], .12 * width)
                        if distance < -band:
                            return distance + band
                        return max(0., distance - width - band)

                    formation = bars[a.index:established]
                    if any(signed_exit(c) for c in bars[established:]):
                        continue
                    exits = [signed_exit(c) for c in formation]
                    if sum(bool(depth) for depth in exits) * 10 > len(formation):
                        continue
                    normalized = [depth / max(local_atr[c.time_ms], 1e-12)
                                  for c, depth in zip(formation, exits)]
                    if any(x*y > 0 and min(abs(x), abs(y)) >= .5
                           for x, y in zip(normalized, normalized[1:])):
                        continue
                    fit_penalty = _formation_penalty(normalized, 1.)
                    # Discount long spans whose evidence on either edge has gone stale.
                    # Use the most recent confirmed pivot on each side, including
                    # reactions occurring after the two slope-defining pivots.
                    coverage = span if provisional else (span * opposite_span) ** .5
                    age = len(bars) - 1 - min(primary_touches[-1].index, touches[-1].index)
                    supported_span = coverage * coverage / (coverage + 2 * age)
                    reaction_count = min(len(_independent_touches(primary_touches)), len(touches))
                    quality = supported_span * min(reaction_count, 4) ** .5 / (1 + fit_penalty)
                    rank = (not provisional, quality, coverage, span,
                            daily == ("bearish" if sign == 1 else "bullish"), len(touches))
                    if rank <= score:
                        continue
                    def edge(first, last, offset):
                        return {"anchors": [[p.time_ms,line(p.time_ms)+offset] for p in (first,last)],
                                "slope": slope,"price":line(bars[-1].time_ms+STEP)+offset}
                    opposite = "lower" if side == "upper" else "upper"
                    stamp = bars[-1].time_ms+STEP
                    best = {side: edge(a,b,0), opposite: edge(touches[0],touches[-1],-sign*width),
                            "kind": "descending_channel" if sign == 1 else "ascending_channel",
                            "span_scoring_version": 2,
                            "stage": "provisional" if provisional else "confirmed",
                            "band_half_width": min(tolerance, .12 * width),
                            "timeframe":"4h", "formed_ms":stamp, "as_of_ms":stamp, "position":"inside"}
                    score = rank
    return best


def channel_triangle(channel, bars, swings, cutoff):
    """Use the parent channel edge and the latest two opposing converging pivots."""
    descending = channel["kind"] == "descending_channel"
    fixed, moving = ("upper","lower") if descending else ("lower","upper")
    pivots = [p for p in swings if p.kind == ("LOW" if descending else "HIGH")]
    if len(pivots) < 2:
        return None
    # Major rising lows can remain valid through several smaller local pivots.
    # Prefer the widest supported line among recent confirmed reactions.
    recent = pivots[-8:]
    pairs = sorted(((a, b) for i, a in enumerate(recent) for b in recent[i+1:]),
                   key=lambda pair: pair[1].index - pair[0].index, reverse=True)
    for a, b in pairs:
        triangle = _fit_compression(channel, bars, cutoff, descending, fixed, moving, a, b)
        if triangle:
            return triangle
    return None


def _fit_compression(channel, bars, cutoff, descending, fixed, moving, a, b):
    anchor, base = channel[fixed]["anchors"][0]
    if a.time_ms < anchor or b.time_ms <= cutoff or b.index-a.index < 3:
        return None
    slope = (b.price-a.price)/(b.time_ms-a.time_ms)
    if (slope if descending else -slope) <= 0:
        return None
    stamp = bars[-1].time_ms+STEP
    edges = {fixed:channel[fixed], moving:{"anchors":[[a.time_ms,a.price],[b.time_ms,b.price]],
             "slope":slope,"price":a.price+slope*(stamp-a.time_ms)}}
    tolerance = .2*atr(bars)
    def at(side, t):
        edge = edges[side]
        origin, price = edge["anchors"][0]
        return price + edge["slope"]*(t-origin)
    if at("upper",stamp)-at("lower",stamp) <= 2*tolerance:
        return None
    if any(not at("lower",bar.time_ms+STEP)-tolerance <= bar.close <= at("upper",bar.time_ms+STEP)+tolerance
           for bar in bars[a.index:]):
        return None
    return dict(kind="triangle",timeframe="4h",formed_ms=stamp,as_of_ms=stamp,
                position="inside", **edges)


def review(previous, bars, swings, channel, now_ms):
    from app.services.daily_outlook_data import aggregate_complete
    daily = trend(aggregate_complete(bars, days=1, now_ms=now_ms))
    old = (previous or {}).get("analyst_summary", {}).get("market_scenario") or {}
    direction = old.get("direction")
    level = old.get("level")
    breached = None
    if direction and level:
        for bar in bars:
            if bar.time_ms+STEP <= old["as_of_ms"]:
                continue
            if (bar.close-level)*(1 if direction=="SHORT" else -1)>0:
                breached = bar
                break
    event = event_risk(now_ms)
    scenario = dict(daily=daily, event=event, as_of_ms=bars[-1].time_ms+STEP if bars else 0)
    if direction and level and breached is None:
        return {**old, **scenario, "status":"continued", "broken":None}
    bias = daily if daily in ("bullish","bearish") else trend(bars)
    if channel:
        bias = "bearish" if channel["kind"]=="descending_channel" else "bullish"
    direction = {"bearish":"SHORT","bullish":"LONG"}.get(bias)
    sign = 1 if direction=="SHORT" else -1
    levels = [p.price for p in swings if p.kind==("HIGH" if sign==1 else "LOW")
              and sign*(p.price-bars[-1].close)>=atr(bars)]
    active = direction and levels
    return {**scenario,"direction":direction if active else None,"level":levels[-1] if active else None,
            "status":"new" if active else "range",
            "broken": {"level":level,"close":breached.close,"time":datetime.fromtimestamp(
                (breached.time_ms+STEP)/1000,timezone.utc).strftime("%Y-%m-%d %H:%M UTC")} if breached else None}


def hourly_break_watch(channel, hourly, now_ms):
    """Compare only hourly closes after the most recent closed four-hour bar."""
    if channel.get("pending_exit"):
        return
    channel.pop("break_status", None)
    for bar in reversed(hourly):
        stamp = bar.time_ms + STEP // 4
        if stamp > now_ms:
            continue
        if stamp <= channel["as_of_ms"]:
            break
        for side, sign in (("upper", 1), ("lower", -1)):
            edge = channel[side]
            t, price = edge["anchors"][0]
            if sign * (bar.close - price - (stamp-t)*edge["slope"]) > channel.get("band_half_width", 0):
                channel["break_status"] = "1h outside " + side + ", awaiting 4h close"
        break


def recent_channel_breaks(previous, drawings, bars, swings):
    """Keep recent closed-4h breaks visible, including the initial cold start."""
    if not bars:
        return []
    latest = bars[-1]
    stamp = latest.time_ms + STEP
    old = (previous or {}).get("analyst_summary") or {}
    retained = [p for p in old.get("recent_broken_drawings", [])
                if stamp - p["as_of_ms"] <= 6 * STEP]
    ended = list(drawings["ended"])
    if not any(p["kind"].endswith("_channel") for p in ended + drawings["active"] + retained):
        # Reconstruct only from swings confirmed before the breakout candle.
        prior = broad_channel(bars[:-1], [p for p in swings if p.index + 3 < len(bars)-1], since=channel_cutoff(drawings)) if len(bars)>30 else None
        if prior:
            from app.services.pattern_memory import _position
            pos = _position(prior, latest, STEP, .2 * atr(bars))
            if pos in ("above", "below"):
                ended.append(dict(prior, position=pos, as_of_ms=stamp))
                triangle = channel_triangle(prior, bars[:-1],
                    [p for p in swings if p.index + 3 < len(bars)-1],
                    drawings["replacement_after"].get("4h:triangle", 0))
                if triangle and _position(triangle, latest, STEP, .2 * atr(bars)) == pos:
                    ended.append(dict(triangle, position=pos, as_of_ms=stamp))
    for item in ended:
        if item["timeframe"] == "4h" and item["position"] in ("above", "below") and stamp-item["as_of_ms"] <= 6*STEP:
            retained = [p for p in retained if p["kind"] != item["kind"]]
            retained.append(dict(item, break_status="4h close " + item["position"]))
    return retained
