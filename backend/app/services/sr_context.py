"""S&R paper 2.0. All scores are ranking heuristics, not probabilities."""
HOUR = 3600000


def levels(hourly, higher):
    return [dict(sign=1 if z["kind"] == "support" else -1, low=z["low"], high=z["high"], frame=tf)
            for tf, rows in (("1h", hourly), ("4h", higher)) for z in rows
            if z["state"] not in ("Invalidated", "Consumed", "Weak")]


def evaluate(zone, history, known, broken=False):
    """Use only the prefix preceding the signal. Count returns from the correct side."""
    z = dict(zone)
    s, atr = z["sign"], z["atr"]
    lo, hi = z["low"], z["high"]
    matches = [r for r in known if r["sign"] == s and r["low"] <= hi and r["high"] >= lo]
    z["low"] = min([lo]+[r["low"] for r in matches])
    z["high"] = max([hi]+[r["high"] for r in matches])
    z["confluence"] = any(r["frame"] == "4h" for r in matches)
    near = z["high"] if s == 1 else z["low"]
    far = z["low"] if s == 1 else z["high"]
    rows = [b for b in history if history[-1][0]-b[0] < 720*HOUR]
    clean = 0
    reactions = []
    active = None
    for i, (_, _, h, l, close) in enumerate(rows):
        if s*(close-far) < 0:
            active = None
            clean = 0
            continue
        clear = l > near if s == 1 else h < near
        if not clear:
            if clean >= 2:
                active = i
            clean = 0
        else:
            clean += 1
        if active is not None:
            if i-active > 4:
                active = None
            elif s*(close-near) >= .5*atr:
                reactions.append(i)
                active = None
    # Compare the first four closes after each touch, without reading future bars.
    strengths = [max(s*(b[4]-near)/atr for b in rows[i:i+4])
                 for i in reactions if i+4 <= len(rows)]
    fading = len(strengths)>=2 and strengths[-1] < .7*strengths[-2]
    distances = [s*(b[4]-near)/atr for b in rows[-12:]]
    peaks = [max(distances[i:i+4]) for i in (0,4,8)] if len(distances)==12 else []
    pressure = bool(peaks and peaks[0]>peaks[1]>peaks[2] and distances[-1]<=1)
    count = max(z["tests"], len(reactions))
    # Weights are provisional and only rank candidates within a symbol.
    quality = (z.get("score",70)-70)*.4 + 8*z["confluence"] + 5*z.get("flip",False)
    quality += 5*(z.get("structure_type")=="external") + 4*z.get("bos",False)
    quality += min(5,z.get("displacement_atr",0))
    wear = min(36,9*count) + 16*pressure + 10*fading + 30*(z["state"] in ("Weak","Consumed"))
    def score(value):
        return max(0,min(100,round(value)))
    z.update(history_tests=len(reactions), pressure=pressure, fading=fading,
             bounce_score=score(65+quality-wear),
             breakout_score=score(30+quality*.25+wear+45*broken))
    return z


def plan(z, bars, known, direction):
    """Protect the zone, signal wick and most recent intact five-bar swing."""
    long = direction == 1
    edge = 3 if long else 2
    entry = bars[-1][4]
    boundary = z["low"] if long else z["high"]
    extremes = [direction*b[edge] for b in bars[-24:]]
    anchor = min(direction*boundary, extremes[-1])
    for i in range(len(extremes)-3,1,-1):
        if extremes[i] < min(extremes[i-2:i]) and extremes[i] <= min(extremes[i+1:]):
            anchor = min(anchor, extremes[i])
            break
    stop = direction*(anchor-.25*z["atr"])
    risk = direction*(entry-stop)
    opposite = [r for r in known if r["sign"] == -direction]
    if any(r["low"] <= entry <= r["high"] for r in opposite):
        return None, "inside_opposing_zone"
    targets = [r["low"] if long else r["high"] for r in opposite]
    target = min((direction*t for t in targets if direction*(t-entry)>0), default=None)
    if target is None:
        return None, "no_target"
    reward = target-direction*entry
    if stop <= 0 or risk <= 0 or reward+1e-12 < risk:
        return None, "below_1R"
    return dict(stop=stop, target=direction*target, rr=round(reward/risk,3)), None
