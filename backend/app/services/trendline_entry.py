"""V8 paper execution. Use only fully closed 15m candles after hourly confirmation."""
from app.services.trendline_structure import HOUR, atr_series, projected
from app.domain.candle_quality import acceptable_prices, displacement_body

STEP = HOUR // 4
LIFETIME = 6 * HOUR
BUFFER = .30
MAX_DISTANCE = 1.5


def arm(setup, hourly):
    start = setup["broken"] + HOUR
    setup.update(engine=8, start=start, expires=start+LIFETIME,
                 hourly_atr=atr_series(hourly[-15:])[-1], next_bar=start)


def decision(setup, history, mode="AB"):
    """Return a fill or a cancellation. A wins simultaneous signals."""
    b = history[-1]
    end = b.time_ms + STEP
    if end > setup["expires"]:
        return None, "expired"
    side = setup["side"]
    sign = 1 if side == "LONG" else -1
    line = setup["line"]
    width = setup["zone"]["half_width"]
    level = projected(line, b.time_ms)
    distance = sign*(b.close-level)
    if distance < -width:
        return None, "failed_break"
    if distance <= width or displacement_body(b,sign) <= 0:
        return None, None
    post = [c for c in history if c.time_ms >= setup["start"]]
    if len(post)<2:
        return None, None
    def adverse(c):
        return c.low if sign == 1 else c.high
    def favorable(c):
        return c.high if sign == 1 else c.low
    # A: approach the frozen band, reject and close beyond the prior bar.
    touched = any(sign*(adverse(c)-projected(line,c.time_ms)) <= width
                  and sign*(favorable(c)-projected(line,c.time_ms)) >= -width
                  for c in post[-2:])
    model = None
    if "A" in mode and touched and sign*(b.close-favorable(post[-2]))>0:
        model = "A"
        extreme = min(sign*adverse(c) for c in post[-2:])
        anchor = min(extreme, sign*level-width)
    elif "B" in mode and len(post)>=4:
        # B: most recent 1-left/1-right local high (low for shorts).
        for i in range(len(post)-3,0,-1):
            pivot = sign*favorable(post[i])
            if pivot > max(sign*favorable(post[i-1]),sign*favorable(post[i+1])):
                pullback = post[i+1:-1]
                if (sign*b.close > pivot and max(sign*c.close for c in pullback)<=pivot
                        and min(sign*adverse(c) for c in pullback)<sign*adverse(post[i])):
                    model = "B"
                    anchor = min(sign*adverse(c) for c in post[i+1:])
                break
    if not model:
        return None, None
    if distance-width > MAX_DISTANCE*setup["hourly_atr"]:
        return None, "too_far"
    atr = atr_series(history[-15:])[-1]
    stop = sign*(anchor-BUFFER*atr)
    target = b.close + 2*(b.close-stop)
    if atr<=0 or min(stop,target)<=0 or sign*(b.close-stop)<=0:
        return None, "invalid_risk"
    return dict(engine=8, model=model, side=side, entry=b.close, stop=stop,
                target=target, opened=end, next_bar=end, anchor=sign*anchor,
                atr15=atr, line=line, zone=setup["zone"]),None


def exit_trade(p,b):
    long = p["side"]=="LONG"
    stop,target = p["stop"],p["target"]
    loss = b.low<=stop if long else b.high>=stop
    win = b.high>=target if long else b.low<=target
    if loss or win:
        opening = max(b.low,min(b.high,b.open))
        price = (min(opening,stop) if long else max(opening,stop)) if loss else target
        return dict(p,exit=price,ended=b.time_ms+STEP,reason="SL" if loss else "TP")


def validate(rows, start, now, crypto):
    if not rows or rows[0].time_ms>start:
        raise ValueError("Missing 15m execution history")
    for a,b in zip(rows,rows[1:]):
        if (b.time_ms<=a.time_ms or b.time_ms%STEP or not acceptable_prices(b,a,STEP)
                or (crypto and b.time_ms>=start and b.time_ms-a.time_ms!=STEP)):
            raise ValueError("Invalid 15m history")
    if crypto and rows[-1].time_ms+STEP < now//STEP*STEP:
        raise ValueError("Stale 15m feed")
