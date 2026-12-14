"""Directional confirmation for paper trades. Only closed detector bars update context."""
from app.services.trendline_structure import HOUR, outside, projected
from app.domain.candle_quality import displacement_body


def update_context(state, bar, step=HOUR):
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
        if bar.time_ms == z["time"]+step and outside(z["zone"],bar,kind):
            active[kind] = dict(time=bar.time_ms,zone=z["zone"])


def observe(state, previous, bar, step=HOUR):
    update_context(state, bar, step)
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


def breakout_swing(hourly, side):
    """Last intact 2+2 hourly pivot known at the breakout close, including wicks."""
    bars = hourly[-27:]
    sign = 1 if side == "LONG" else -1
    edges = [c.low if sign == 1 else -c.high for c in bars]
    for i in range(len(bars)-3, 1, -1):
        if bars[-1].time_ms - bars[i].time_ms > 24*HOUR:
            break
        if edges[i] <= min(edges[i-2:i]) and edges[i] < min(edges[i+1:]):
            return dict(price=sign*edges[i], time=bars[i].time_ms)
    return None


# Fixed universe from the 72-hour paper replay.
SYMBOLS = """
BTCUSDT ETHUSDT BNBUSDT XRPUSDT SOLUSDT TRXUSDT
HYPEUSDT ZECUSDT DOGEUSDT XMRUSDT LINKUSDT ADAUSDT
XLMUSDT BCHUSDT NEARUSDT BTWUSDT LTCUSDT CCUSDT
AVAXUSDT SUIUSDT UNIUSDT GRAMUSDT HBARUSDT 1000SHIBUSDT
OKBUSDT TAOUSDT QNTUSDT CROUSDT 1000PEPEUSDT AAVEUSDT
ENAUSDT PIEVERSEUSDT MUSDT JSTUSDT VVVUSDT ONDOUSDT
ASTERUSDT SKYUSDT DOTUSDT MORPHOUSDT ALGOUSDT ICPUSDT
ETCUSDT WLDUSDT MNTUSDT PIUSDT ARBUSDT KASUSDT
JUPUSDT POLUSDT NIGHTUSDT RENDERUSDT ATOMUSDT CAKEUSDT
INJUSDT ZROUSDT STXUSDT DASHUSDT ETHFIUSDT FILUSDT
""".split()

def complete_hours(rows):
    """Build only complete UTC hours from closed, contiguous quarters."""
    from app.domain.candles import Candle
    result = []
    for i in range(max(0, len(rows)-484), len(rows)-3):
        if rows[i].time_ms % HOUR:
            continue
        chunk = rows[i:i+4]
        if all(c.time_ms == chunk[0].time_ms+j*HOUR//4 for j,c in enumerate(chunk)):
            result.append(Candle(chunk[0].open, max(c.high for c in chunk),
                                 min(c.low for c in chunk), chunk[-1].close, chunk[0].time_ms))
    return result[-120:]
