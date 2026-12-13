"""Directional confirmation for paper trades. Only closed hourly bars update context."""
from app.services.trendline_structure import HOUR, outside, projected
from app.domain.candle_quality import displacement_body


def update_context(state, bar):
    # Freeze primary lines at their first crossing, independently of chart backfill.
    active = state.setdefault("v14_breaks", {})
    for kind, event in list(active.items()):
        z = event["zone"]
        sign = 1 if kind == "HIGH" else -1
        gap = sign*(bar.close-projected(z["line"],bar.time_ms))
        if bar.time_ms-event["time"] >= 48*HOUR or gap < -z["half_width"]:
            del active[kind]
    pending = state.pop("v14_pending", {})
    for kind, z in pending.items():
        if bar.time_ms == z["time"]+HOUR and outside(z["zone"],bar,kind):
            active[kind] = dict(time=bar.time_ms,zone=z["zone"])


def observe(state, previous, bar):
    update_context(state, bar)
    if not previous:
        return
    for kind,z in (state.get("zones") or {}).items():
        if z and z["confirmed"] and not outside(z,previous,kind) and outside(z,bar,kind):
            state.setdefault("v14_pending",{})[kind] = dict(time=bar.time_ms,zone=z)


def blocked(state, side):
    return ("LOW" if side=="LONG" else "HIGH") in state.get("v14_breaks",{})


def valid_break(probe, bar, primary):
    kind, z = probe["kind"],probe["zone"]
    sign = 1 if kind=="HIGH" else -1
    gap = sign*(bar.close-projected(z["line"],bar.time_ms))
    if displacement_body(bar,sign)<=0 or gap <= z["half_width"]+.1*z["atr"]:
        return False
    # Do not trade through an unbroken primary envelope on a secondary signal.
    return not primary or not primary["confirmed"] or outside(primary,bar,kind)
