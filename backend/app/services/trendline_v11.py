"""Opt-in paper strategy. All prices are signed during setup evaluation."""
from app.services.trendline_entry import STEP, displacement_body
from app.services.trendline_structure import HOUR, atr_series, projected


def arm(probe, hourly, step=HOUR):
    sign = 1 if probe["kind"] == "HIGH" else -1
    zone = probe["zone"]
    start = probe["first_close"] + step
    highs = [sign*(b.high if sign == 1 else b.low) for b in hourly[-120:]]
    levels = [v for i,v in enumerate(highs) if 2 <= i < len(highs)-2
              and v == max(highs[i-2:i+3]) and v > max(highs[i+2:])]
    return dict(engine=11, side="LONG" if sign == 1 else "SHORT",
                line=zone["line"], zone=zone, broken=probe["first_close"],
                start=start, next_bar=start, expires=start+4*HOUR,
                hourly_atr=atr_series(hourly[-15:])[-1], barriers=levels)


def decision(setup, history):
    b = history[-1]
    end = b.time_ms + STEP
    if end > setup["expires"]:
        return None, "expired"
    sign = 1 if setup["side"] == "LONG" else -1
    entry = sign*b.close
    line = setup["line"]
    width = setup["zone"]["half_width"]
    distance = entry-sign*projected(line,b.time_ms)
    if distance < -width:
        return None, "failed_break"
    atr = atr_series(history[-15:])[-1]
    hourly = setup["hourly_atr"]
    if min(atr,hourly) <= 0:
        return None, "invalid_risk"
    # Allow a stretched impulse to return before expiry.
    if not width < distance <= width+.6*hourly or displacement_body(b,sign)<=0:
        return None, None
    lows = [sign*(c.low if sign==1 else c.high) for c in history]
    for i in range(len(history)-2, max(0,len(history)-5), -1):
        pivot = history[i]
        if pivot.time_ms < setup["start"] or not lows[i-1] >= lows[i] < lows[i+1]:
            continue
        if min(lows[i+1:]) <= lows[i]:
            continue
        if abs(lows[i]-sign*projected(line,pivot.time_ms)) > width+.5*atr:
            continue
        # A higher low / lower high and reclaim of the pivot body
        # confirms rejection without chasing the end of a long wick.
        trigger = max(sign*pivot.close, sign*min(pivot.high,max(pivot.low,pivot.open)))
        if setup.get("engine")==14:
            trigger = sign*pivot.high if sign==1 else -pivot.low
        if entry <= trigger:
            return None, None
        if setup.get("engine") in (12,14):
            return structural_exit(setup,history,lows,sign,entry,atr,sign*projected(line,b.time_ms))
        stop = lows[i]-.3*atr
        risk = entry-stop
        if not 0 < risk <= hourly:
            return None, "too_far"
        room = min((v-entry-.1*atr for v in setup["barriers"] if v>entry and all(sign*c.close<v for c in history if c.time_ms>=setup["start"])),
                   default=2*risk)
        if room < 1.5*risk:
            return None, "blocked"
        target = entry+min(2*risk,room)
        if min(sign*stop,sign*target)<=0:
            return None, "invalid_risk"
        return dict(engine=11,model="Retest",side=setup["side"],line=line,
                    zone=setup["zone"],opened=end,next_bar=end,entry=b.close,
                    anchor=sign*lows[i],atr15=atr,stop=sign*stop,initial_stop=sign*stop,
                    tp1=sign*(entry+risk),target=sign*target),None
    return None,None


def structural_exit(setup, history, lows, sign, entry, atr, level):
    """Use a confirmed five-bar swing and protect the whole retest zone."""
    hourly = setup["hourly_atr"]
    # A previous swing must have held through all later bars.
    anchor = next((lows[j] for j in range(len(lows)-3,1,-1)
                   if lows[j] <= min(lows[j-2:j]) and lows[j] < min(lows[j+1:])
                   and max(sign*(c.high if sign==1 else c.low)
                           for c in history[j+1:])-lows[j] >= atr), None)
    if anchor is None:
        return None,None
    v14 = setup.get("engine") == 14
    if v14:
        swing = setup.get("swing")
        if not swing:
            return None, "missing_hourly_swing"
        if any(low <= sign*swing["price"] for low,c in zip(lows, history)
               if c.time_ms >= setup["start"]):
            return None, "invalidated_swing"
        anchor = min(anchor, sign*swing["price"])
    stop = min(anchor,level-setup["zone"]["half_width"])-max(.35*atr,.15*hourly)
    risk = entry-stop
    if risk <= 0 or (not v14 and risk > 1.5*hourly):
        return None,None
    post = [c for c in history if c.time_ms >= setup["start"]]
    barrier = min((v for v in setup["barriers"] if v>entry
                   and all(sign*c.close<v for c in post)),default=None)
    if barrier is None:
        return None,None
    target = min(barrier-.1*atr, entry+2*risk)
    if target-entry < (1 if v14 else 1.5)*risk or min(sign*stop,sign*target)<=0:
        return None,None
    return dict(engine=setup.get("engine",12),model="Structural",side=setup["side"],line=setup["line"],
                zone=setup["zone"],opened=history[-1].time_ms+STEP,
                next_bar=history[-1].time_ms+STEP,entry=sign*entry,anchor=sign*anchor,
                atr15=atr,stop=sign*stop,target=sign*target,barrier=sign*barrier,
                **({"swing":setup["swing"]} if v14 else {})),None
