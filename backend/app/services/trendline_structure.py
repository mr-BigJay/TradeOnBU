"""Structural trendline zones for the hourly scanner only.

All inputs must be closed, chronological candles. Angles use 10 elapsed hours
per ATR unit, not chart pixels. Width is fixed when anchors are selected.
Scores are heuristic structural scores, not probabilities.
"""
from math import atan, degrees

HOUR = 3_600_000
LOOKBACK = 720
DISPLAY_BARS = LOOKBACK  # Presentation only: expose the complete analysis window.
MIN_SPAN = 45
CLUSTER_GAP = 15
MIN_SCORE = 70
MIN_ANGLE = 15
MAX_ANGLE = 50
MAX_TOUCH_AGE = 240


def projected(line, t):
    (a, p), (b, q) = line
    return q + (q - p) * (t - b) / (b - a)


def atr_series(bars, period=14):
    result, total, ranges = [], 0.0, []
    for i, c in enumerate(bars):
        prev = bars[i-1].close if i else c.close
        tr = max(c.high-c.low, abs(c.high-prev), abs(c.low-prev))
        ranges.append(tr)
        total += tr
        if i >= period:
            total -= ranges[i-period]
        result.append(total/min(i+1, period))
    return result


def pivots(bars, atr, kind, radius=4):
    sign = 1 if kind == "HIGH" else -1
    edge = [sign*(b.high if sign == 1 else b.low) for b in bars]
    opposite = [sign*(b.low if sign == 1 else b.high) for b in bars]
    points = []
    for i in range(max(radius, 13), len(bars)-radius):
        if atr[i] <= 0 or edge[i] != max(edge[i-radius:i+radius+1]):
            continue
        if edge[i] in edge[i-radius:i]:  # plateau: one anchor
            continue
        left = edge[i]-min(opposite[max(0,i-12):i])
        right = edge[i]-min(opposite[i+1:i+radius+1])
        if min(left, right) >= 0.75*atr[i]:
            points.append(i)
    return points


def outside(zone, bar, kind):
    sign = 1 if kind == "HIGH" else -1
    return sign*(bar.close-projected(zone["line"], bar.time_ms)) > zone["half_width"]


def spacing_score(span):
    """Reward sufficient separation without penalizing older valid anchors."""
    return 20*min(1.0,span/50)


def _evaluate(bars, atr, kind, a, b, edge, opposite, closes, atr_prefix):
    sign = 1 if kind == "HIGH" else -1
    elapsed = (bars[b].time_ms-bars[a].time_ms)/HOUR
    scale = (atr_prefix[b+1]-atr_prefix[a])/(b-a+1)
    if elapsed <= 0 or scale <= 0:
        return None
    slope = (edge[b]-edge[a])/elapsed
    angle = degrees(atan(-10*slope/scale))
    if not MIN_ANGLE <= angle <= MAX_ANGLE:
        return None
    width = 0.15*scale
    line = [[bars[a].time_ms, sign*edge[a]], [bars[b].time_ms, sign*edge[b]]]
    origin = bars[a].time_ms
    contacts, clusters = [], []
    prev_outside = False
    excursion = 0.0
    body_violations = 0
    for i in range(a, len(bars)):
        level = edge[a]+slope*(bars[i].time_ms-origin)/HOUR
        outer = closes[i]-level > width
        if outer and prev_outside:
            return None
        prev_outside = outer
        body_violations += int(outer)
        if body_violations > max(2, (i-a+1)//25):
            return None
        # A long wick is not a touch; small penetration is allowed.
        delta = edge[i]-level
        contact = abs(delta) <= width or (width < delta <= 0.25*scale and not outer)
        if contact:
            if not clusters:
                clusters.append(dict(first=i,last=i,raw=1,errors=[abs(delta)]))
            else:
                last = clusters[-1]
                if (i-last["last"] > CLUSTER_GAP and i-last["first"] >= MIN_SPAN
                        and excursion >= 2.0):
                    clusters.append(dict(first=i,last=i,raw=1,errors=[abs(delta)]))
                else:
                    last["last"] = i
                    last["raw"] += 1
                    last["errors"].append(abs(delta))
            contacts.append(i)
            excursion = 0.0
        elif clusters:
            excursion = max(excursion, (level-opposite[i])/max(atr[i],1e-12))
    if len(clusters) < 2 or not contacts or len(bars)-1-contacts[-1] > MAX_TOUCH_AGE:
        return None
    # The second anchor must belong to a different structural cluster.
    if not any(c["first"] <= b <= c["last"] for c in clusters[1:]):
        return None
    reactions = []
    for k,c in enumerate(clusters):
        end = min(len(bars), c["last"]+25,
                  clusters[k+1]["first"] if k+1<len(clusters) else len(bars))
        reaction = max((max(0.0,(edge[a]+slope*(bars[i].time_ms-origin)/HOUR-width-opposite[i])
                            /max(atr[i],1e-12))
                        for i in range(c["last"]+1,end)),default=0.0)
        reactions.append(reaction)
    span = b-a
    gap_score = spacing_score(span)
    angle_score = 20*max(.5,1-max(0,25-angle,angle-35)/20)
    errors = [sum(c["errors"])/len(c["errors"]) for c in clusters]
    # Equal weight per cluster; raw repeated touches never inflate count.
    precision = 10*max(0.0,1-sum(errors)/len(errors)/(0.25*scale))
    reaction_score = 30*sum(min(1.0,r/2) for r in reactions)/len(reactions)
    score = (gap_score+angle_score+10*min(1.0,span/120)
             +10*min(1.0,len(clusters)/3)+precision+reaction_score)
    if score < MIN_SCORE:
        return None
    return dict(line=line, half_width=width, atr=scale, angle=round(sign*-angle,2),
                span=span, score=round(score,1), kind=kind,
                confirmed=all(r >= 1.5 for r in reactions[-2:]),
                clusters=[dict(first=bars[c["first"]].time_ms,
                               last=bars[c["last"]].time_ms,
                               raw=c["raw"], reaction_atr=round(r,2))
                          for c,r in zip(clusters,reactions)],
                last_touch=bars[contacts[-1]].time_ms)


def best_zones(bars):
    """Rank every eligible pair; return at most one zone for each direction."""
    bars = bars[-LOOKBACK:]
    result = {"HIGH": None, "LOW": None}
    if len(bars) < MIN_SPAN+15:
        return result
    atr = atr_series(bars)
    atr_prefix = [0.0]
    for value in atr:
        atr_prefix.append(atr_prefix[-1]+value)
    for kind in result:
        sign = 1 if kind == "HIGH" else -1
        edge = [sign*(c.high if sign == 1 else c.low) for c in bars]
        opposite = [sign*(c.low if sign == 1 else c.high) for c in bars]
        closes = [sign*c.close for c in bars]
        points = pivots(bars, atr, kind)
        best = None
        for j,b in enumerate(points):
            for a in points[:j]:
                if b-a < MIN_SPAN or edge[b] >= edge[a]:
                    continue
                zone = _evaluate(bars,atr,kind,a,b,edge,opposite,closes,atr_prefix)
                if zone and (best is None or
                             (zone["score"],zone["span"],zone["last_touch"]) >
                             (best["score"],best["span"],best["last_touch"])):
                    best = zone
        result[kind] = best
    return result
