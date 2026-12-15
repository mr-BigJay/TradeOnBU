"""Structural trendline zones for the hourly scanner only.

All inputs must be closed, chronological candles. Angles use 10 elapsed hours
per ATR unit, not chart pixels. Width is fixed when anchors are selected.
Scores are heuristic structural scores, not probabilities.
"""
from math import atan, degrees

HOUR = 3_600_000
V14_MIN_BARS = 48
V14_CONTACT_GAP = 4 * HOUR
V14_MIN_SPAN = 12 * HOUR
V14_MAX_SPAN = 36 * HOUR
V14_MAX_BARS = 144
V14_MIN_CONTACT_BARS = 16
V14_MAX_CONTACT_BARS = 96
V14_MAX_CONTACT_GAP = 24 * HOUR
LOOKBACK = 720
DISPLAY_BARS = LOOKBACK  # Presentation only: expose the complete analysis window.
MIN_SPAN = 45
CLUSTER_GAP = 15
STRUCTURAL_WINDOW = 14*24*HOUR
MAX_CLUSTER_SPAN = 24
MAX_RANKED_ZONES = 2
PRIMARY_SCORE_TOLERANCE = 12.0
COLLINEAR_SCORE_TOLERANCE = 2.0
DETECTOR_VERSION = 10.1
MAX_TOUCH_GAP = 7 * 24 * HOUR
MIN_SCORE = 70
MIN_ANGLE = 15
V14_MIN_ANGLE = 30
V14_MAX_ANGLE = 65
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


def body_edge(bar, kind):
    """Price of the upper/lower real-body edge, independent of candle color."""
    return max(bar.open, bar.close) if kind == "HIGH" else min(bar.open, bar.close)


def pivots(bars, atr, kind, radius=4):
    sign = 1 if kind == "HIGH" else -1
    edge = [sign*body_edge(b, kind) for b in bars]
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


def within_touch_limit(line, clusters):
    if len(line) == 2 and line[1][0] - line[0][0] > MAX_TOUCH_GAP:
        return False
    return all(right["first"] - left["last"] <= MAX_TOUCH_GAP
               for left, right in zip(clusters, clusters[1:]))


def accepted_angle(angle, compact):
    if compact == "v14":
        return V14_MIN_ANGLE <= angle <= V14_MAX_ANGLE
    minimum = 6 if compact == "validated" else MIN_ANGLE
    return minimum <= angle <= MAX_ANGLE


def independent_contact(gap, elapsed_ms, excursion, compact):
    if excursion < 2:
        return False
    if compact == "v14":
        return gap >= V14_MIN_CONTACT_BARS and elapsed_ms >= V14_CONTACT_GAP
    return gap >= (4 if excursion >= 3 else 8 if excursion >= 2.5 else 12)


def v14_spacing(clusters, timestamps):
    """Measure consecutive cluster starts in real bars, before any retest."""
    if len(clusters) < 2:
        return False
    previous = None
    for left, right in zip(clusters, clusters[1:]):
        a, b = left["first"], right["first"]
        gap = b - a
        if not V14_MIN_CONTACT_BARS <= gap <= V14_MAX_CONTACT_BARS:
            return False
        if timestamps[b] - timestamps[a] > V14_MAX_CONTACT_GAP:
            return False
        if previous is not None and max(previous, gap) > 2 * min(previous, gap):
            return False
        previous = gap
    return True


def v14_saved_spacing(clusters, history):
    indices = {bar.time_ms: i for i, bar in enumerate(history)}
    if any(c.get("first") not in indices or c.get("last") not in indices for c in clusters):
        return False
    if any(b["first"] - a["last"] < V14_CONTACT_GAP or
           indices[b["first"]] - indices[a["last"]] < V14_MIN_CONTACT_BARS
           for a, b in zip(clusters, clusters[1:])):
        return False
    return v14_spacing([dict(first=indices[c["first"]]) for c in clusters],
                       [bar.time_ms for bar in history])


def _evaluate(bars, atr, kind, a, b, edge, opposite, closes, atr_prefix, pivot_scales=None, compact=False):
    sign = 1 if kind == "HIGH" else -1
    elapsed = (bars[b].time_ms-bars[a].time_ms)/HOUR
    scale = (atr_prefix[b+1]-atr_prefix[a])/(b-a+1)
    if elapsed <= 0 or scale <= 0 or bars[b].time_ms - bars[a].time_ms > MAX_TOUCH_GAP:
        return None
    slope = (edge[b]-edge[a])/elapsed
    angle = degrees(atan(-10*slope/scale))
    if not accepted_angle(angle, compact):
        return None
    width = 0.15*scale
    line = [[bars[a].time_ms, sign*edge[a]], [bars[b].time_ms, sign*edge[b]]]
    origin = bars[a].time_ms
    contacts, clusters = [], []
    prev_outside = False
    excursion = 0.0
    body_violations = 0
    previous_contact = None
    for i in range(a, len(bars)):
        level = edge[a]+slope*(bars[i].time_ms-origin)/HOUR
        outer = closes[i]-level > width
        if compact in ("validated", "v14") and closes[i]-level > scale:
            return None
        if outer and prev_outside:
            return None
        prev_outside = outer
        body_violations += int(outer)
        if body_violations > max(2, (i-a+1)//25):
            return None
        # Anchors remain body pivots. A wick may confirm a return after a clear excursion.
        delta = edge[i]-level
        contact = abs(delta) <= width or (width < delta <= 0.25*scale and not outer)
        wick = False
        if not contact and delta < -width and excursion >= 2:
            tip = sign*(bars[i].high if sign==1 else bars[i].low)
            wick = (abs(tip-level)<=width and closes[i]<=level-2*width)
            if wick:
                delta = tip-level
        if contact or wick:
            gap = i-previous_contact if previous_contact is not None else i+1
            previous_contact = i
            if not clusters:
                clusters.append(dict(first=i,last=i,raw=1,wicks=int(wick),errors=[abs(delta)]))
            else:
                last = clusters[-1]
                # Fast returns need stronger separation. A wick alone cannot
                # split a cluster just because the previous candle was volatile.
                elapsed_ms = bars[i].time_ms - bars[i-gap].time_ms
                if independent_contact(gap, elapsed_ms, excursion, compact):
                    limit = V14_MAX_CONTACT_GAP if compact == "v14" else MAX_TOUCH_GAP
                    if bars[i].time_ms - bars[last["last"]].time_ms > limit:
                        return None
                    clusters.append(dict(first=i,last=i,raw=1,wicks=int(wick),errors=[abs(delta)]))
                elif wick and compact == "v14":
                    # A shallow repeat cannot count or carry forward the old excursion.
                    excursion = 0.0
                    continue
                elif wick:
                    previous_contact = contacts[-1]
                    continue
                elif gap <= CLUSTER_GAP and i-last["first"] <= MAX_CLUSTER_SPAN:
                    last["last"] = i
                    last["raw"] += 1
                    last["errors"].append(abs(delta))
                else:
                    # A distant but non-independent contact is not allowed to
                    # extend a cluster indefinitely or refresh its validity.
                    excursion = 0.0
                    continue
            contacts.append(i)
            excursion = 0.0
        elif clusters:
            excursion = max(excursion, (level-opposite[i])/max(atr[i],1e-12))
    if len(clusters) < 2 or not contacts or len(bars)-1-contacts[-1] > MAX_TOUCH_AGE:
        return None
    # The second anchor must belong to a different structural cluster.
    if not any(c["first"] <= b <= c["last"] for c in clusters[1:]):
        return None
    if compact == "v14" and not v14_spacing(clusters, {c["first"]: bars[c["first"]].time_ms for c in clusters}):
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
    scales = pivot_scales or {i: 4 for i in (a, b)}
    origin_radius = scales.get(a, 4)
    second_radius = scales.get(b, 4)
    gap_score = spacing_score(span)/2
    if compact:
        max_age = 72
        if compact in ("validated", "v14"):
            # An isolated spike or a just-forming touch cannot renew a stale line.
            confirmed = [c["last"] for c,r in zip(clusters,reactions)
                         if r>=1.5 and c["raw"]>c["wicks"]]
            if angle<MIN_ANGLE and len(confirmed)<3:
                return None
            if len(confirmed)>=3:
                max_age = 120
            last = max([b,*confirmed])
            if bars[-1].time_ms-bars[last].time_ms > min(max_age,2*elapsed)*HOUR:
                return None
        if bars[-1].time_ms-bars[contacts[-1]].time_ms > max_age*HOUR:
            return None
        gap_score = 10 - max(0,48-elapsed)/6 - max(0,elapsed-120)/6
    angle_score = 10*max(.5,1-max(0,25-angle,angle-35)/20)
    # Structural importance: causal multiscale extrema, not simply age.
    origin_score = 10 + 7*(origin_radius-4)/8 + 3*(second_radius-4)/8
    lifespan = contacts[-1]-a
    lifespan_score = 10*min(1.0,lifespan/120)
    touch_score = min(20.0, 14.0+3.0*(len(clusters)-2))
    errors = [sum(c["errors"])/len(c["errors"]) for c in clusters]
    precision = 10*max(0.0,1-sum(errors)/len(errors)/(0.25*scale))
    reaction_score = 20*sum(reaction_credit(r) for r in reactions)/len(reactions)
    score = gap_score+angle_score+origin_score+lifespan_score+touch_score+precision+reaction_score
    if score < MIN_SCORE:
        return None
    return dict(line=line, half_width=width, atr=scale, angle=round(sign*-angle,2),
                span=span, score=round(score,1), kind=kind,
                detector_version=DETECTOR_VERSION, origin_radius=origin_radius,
                second_radius=second_radius, lifespan=lifespan,
                score_parts=dict(spacing=round(gap_score,2),angle=round(angle_score,2),
                                 origin=round(origin_score,2),lifespan=round(lifespan_score,2),
                                 touches=round(touch_score,2),precision=round(precision,2),
                                 reaction=round(reaction_score,2)),
                confirmed=any(min(x,y) >= 1.5 for x,y in zip(reactions,reactions[1:])),
                clusters=[dict(first=bars[c["first"]].time_ms,
                               last=bars[c["last"]].time_ms,
                               raw=c["raw"], wicks=c["wicks"], reaction_atr=round(r,2))
                          for c,r in zip(clusters,reactions)],
                last_touch=bars[contacts[-1]].time_ms)


def reaction_credit(r):
    """Reward strong reactions beyond 2 ATR, capped at 6 ATR."""
    return .7*min(1.0,max(0.0,r)/2)+.3*min(1.0,max(0.0,r-2)/4)


def pivot_radii(bars, atr, kind):
    result = {}
    for radius in (4,8,12):
        for i in pivots(bars,atr,kind,radius):
            result[i] = radius
    return result


def near_duplicate(a,b,now):
    # Compare both endpoints of overlapping structure, not merely current price.
    start=max(a["line"][0][0],b["line"][0][0])
    if start>=now:
        return False
    tolerance=max(a["half_width"]+b["half_width"],.25*min(a["atr"],b["atr"]))
    return all(abs(projected(a["line"],t)-projected(b["line"],t))<=tolerance
               for t in (start,now))


def outer_parent(parent,child,now):
    """Earlier, stronger-scale envelope of a younger internal line."""
    if not parent["confirmed"] or not child["confirmed"]:
        return False
    start=child["line"][0][0]
    if parent["line"][0][0]>=start or parent["line"][1][0]>now:
        return False
    if parent["origin_radius"]<8 or parent["score"]<child["score"]-PRIMARY_SCORE_TOLERANCE:
        return False
    if parent["last_touch"]<start or now<=start:
        return False
    sign=1 if child["kind"]=="LOW" else -1
    diffs=[sign*(projected(child["line"],t)-projected(parent["line"],t))
           for t in (start,now)]
    width=parent["half_width"]+child["half_width"]
    return min(diffs)>=-width and max(diffs)>width


def rank_distinct(candidates,now,price=None,previous=None):
    """Select a confirmed main structure plus at most one nonduplicate secondary."""
    ordered=sorted(candidates,key=lambda z:(z["confirmed"],z["score"],z["lifespan"],z["span"],z["last_touch"]),reverse=True)
    if not ordered:
        return []
    main=ordered[0]
    # Walk outward through causally established older envelopes; never promote
    # a substantially lower-scoring or unconfirmed old line merely for age.
    while True:
        parents=[z for z in ordered if outer_parent(z,main,now)
                 and z["score"]>=ordered[0]["score"]-PRIMARY_SCORE_TOLERANCE]
        if not parents:
            break
        main=max(parents,key=lambda z:(z["origin_radius"],z["score"],z["lifespan"]))
    # For equivalent geometries, keep the earliest origin and widest anchor
    # span, provided the actual quality score is essentially equivalent.
    equivalent=[z for z in ordered if z["confirmed"]==main["confirmed"]
                and z["score"]>=main["score"]-COLLINEAR_SCORE_TOLERANCE
                and near_duplicate(z,main,now)]
    if equivalent:
        main=max(equivalent+[main],key=lambda z:(-z["line"][0][0],z["span"],z["score"]))
    selected=[dict(main,role="PRIMARY")]
    # Only the secondary rank trades structural points for proximity.
    if price is not None:
        def secondary_rank(z):
            # Independent clusters only. Repeated candles inside a cluster carry no bonus.
            extra = max(0,len(z.get("clusters", []))-2)
            retained = any(old["line"]==z["line"] for old in (previous or {}).get("alternatives", []))
            gap = abs(projected(z["line"],now)-price)/max(z["atr"],1e-12)
            return (z["score"] + min(12,z["span"]/10) - min(20,6*gap)
                    + min(8,4*extra) + (2 if retained and ((z["kind"]=="HIGH") == (price<=projected(z["line"],now))) else 0))
        ordered.sort(key=secondary_rank, reverse=True)
    for z in ordered:
        if z is main or not z["confirmed"]:
            continue
        if any(near_duplicate(z,other,now) for other in selected):
            continue
        selected.append(dict(z,role="SECONDARY"))
        if len(selected)>=MAX_RANKED_ZONES:
            break
    return selected


def valid_span(bars, a, b, compact):
    if not compact:
        return b-a >= MIN_SPAN
    if compact == "v14":
        return V14_MIN_BARS <= b-a <= V14_MAX_BARS and V14_MIN_SPAN <= bars[b].time_ms-bars[a].time_ms <= V14_MAX_SPAN
    limit = 168*HOUR
    return b-a >= 24 and bars[b].time_ms-bars[a].time_ms <= limit


def ranked_zones(bars, previous=None, monitor=None, compact=False, *, broken=None, waiting=None):
    """Rank distinct structures using only the supplied closed candle prefix."""
    bars=bars[-LOOKBACK:]
    result={"HIGH":[],"LOW":[]}
    if len(bars)<(24 if compact else MIN_SPAN)+15:
        return result
    atr=atr_series(bars)
    atr_prefix=[0.0]
    for value in atr:
        atr_prefix.append(atr_prefix[-1]+value)
    for kind in result:
        sign=1 if kind=="HIGH" else -1
        edge=[sign*body_edge(c, kind) for c in bars]
        opposite=[sign*(c.low if sign==1 else c.high) for c in bars]
        closes=[sign*c.close for c in bars]
        if compact == "v14" and kind == waiting:
            continue
        cutoff = (broken or {}).get(kind) if compact == "v14" else None
        scales=pivot_radii(bars,atr,kind)
        points=sorted(scales)
        candidates=[]
        for j,b in enumerate(points):
            if cutoff is not None and bars[b].time_ms <= cutoff:
                continue
            for a in points[:j]:
                if not valid_span(bars,a,b,compact) or edge[b]>=edge[a]:
                    continue
                zone=_evaluate(bars,atr,kind,a,b,edge,opposite,closes,atr_prefix,scales,compact)
                if zone:
                    candidates.append(zone)
        result[kind]=rank_distinct(candidates,bars[-1].time_ms,bars[-1].close,
                                   (previous or {}).get(kind))
        if monitor is not None:
            # Observation only. Include strong alternatives displaced by the two display slots.
            for z in sorted(candidates,key=lambda x:(len(x["clusters"]),x["score"]),reverse=True):
                if z["confirmed"] and len(z["clusters"])>=3:
                    monitor.append(z)
                    if sum(item["kind"]==kind for item in monitor)>=8:
                        break
    return result


def best_zones(bars,previous=None,monitor=None,compact=False, *, broken=None, waiting=None):
    """Bundle each primary with its independently monitored secondary."""
    ranked=ranked_zones(bars,previous,monitor,compact,broken=broken,waiting=waiting)
    return {kind:dict(zones[0],alternatives=zones[1:]) if zones else None
            for kind,zones in ranked.items()}


def structural_backfill(bars,compact=False):
    """Chart-only reconstruction. Validate each candidate strictly before its first close."""
    if len(bars)<(24 if compact else MIN_SPAN)+17:
        return []
    cutoff = bars[-1].time_ms-STRUCTURAL_WINDOW
    atr = atr_series(bars)
    prefix = [0.]
    for x in atr:
        prefix.append(prefix[-1]+x)
    events = []
    for kind,sign in (("HIGH",1),("LOW",-1)):
        edge = [sign*body_edge(c,kind) for c in bars]
        opposite = [sign*(c.low if sign==1 else c.high) for c in bars]
        closes = [sign*c.close for c in bars]
        # Only radii already confirmed before the crossing are allowed below.
        radii = {r:set(pivots(bars,atr,kind,r)) for r in (4,8,12)}
        points = sorted(set.union(*radii.values()))
        for j,b in enumerate(points):
            for a in points[:j]:
                if not valid_span(bars,a,b,compact) or edge[b]>=edge[a]:
                    continue
                scale = (prefix[b+1]-prefix[a])/(b-a+1)
                elapsed = (bars[b].time_ms-bars[a].time_ms)/HOUR
                if scale<=0 or elapsed<=0 or bars[b].time_ms - bars[a].time_ms > MAX_TOUCH_GAP:
                    continue
                slope = (edge[b]-edge[a])/elapsed
                if not accepted_angle(degrees(atan(-10*slope/scale)), compact):
                    continue
                previous = False
                for i in range(b+1,min(len(bars),a+LOOKBACK-11)):
                    outer = closes[i]-edge[a]-slope*((bars[i].time_ms-bars[a].time_ms)/HOUR)>.15*scale
                    if not (outer and previous):
                        previous = outer
                        continue
                    first = i-1
                    if bars[i].time_ms<cutoff or first-a<(24 if compact else MIN_SPAN)+5:
                        break
                    known = {k:max((r for r,pts in radii.items() if k in pts and k+r<first),default=0)
                             for k in (a,b)}
                    if not all(known.values()):
                        break
                    z = _evaluate(bars[:first],atr,kind,a,b,edge,opposite,closes,prefix,known,compact)
                    if z and z["confirmed"] and len(z["clusters"])>=3 and not outside(z,bars[first-1],kind):
                        event = dict(zone=z,time=bars[i].time_ms,first_close=bars[first].time_ms,
                                     side="LONG" if sign==1 else "SHORT",historical=True)
                        for c in bars[i+1:]:
                            level = projected(z["line"],c.time_ms)
                            if c.low<=level+z["half_width"] and c.high>=level-z["half_width"]:
                                event["retest"] = c.time_ms
                                break
                        events.append(event)
                    break
    if compact == "v14":
        return distinct_breaks(events)
    return sorted(events,key=lambda e:e["time"])


def distinct_breaks(events, broken=None):
    """Keep the strongest simultaneous break per direction and require a new P2."""
    cutoff = dict(broken or {})
    result = []
    for event in sorted(events, key=lambda e:(e["time"], -e["zone"]["score"])):
        z = event["zone"]
        if z["line"][1][0] <= cutoff.get(z["kind"], -1):
            continue
        cutoff[z["kind"]] = event["time"]
        result.append(event)
    return result
