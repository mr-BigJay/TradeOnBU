"""Track a countertrend hourly channel after an opposite-side four-hour exit."""
from app.services.chart_patterns import pattern_context
from app.services.pattern_memory import _price

HOUR = 3_600_000
OPPOSITE = {"descending_channel": ("above", "ascending_channel"),
            "ascending_channel": ("below", "descending_channel")}


def correction_watch(previous, breaks, hourly, four_hour, now):
    state = previous or {}
    parent = state.get("parent")
    child = state.get("channel")
    for item in sorted(breaks, key=lambda p: p["as_of_ms"]):
        expected = OPPOSITE.get(item["kind"])
        if (expected and item.get("timeframe") == "4h" and item["position"] == expected[0]
                and (not parent or item["as_of_ms"] > parent["as_of_ms"])):
            parent, child = item, None
            state = {}
    if not parent:
        return {}
    exit_time = parent["as_of_ms"]
    cutoff = state.get("cutoff", exit_time)
    expected_side, expected_kind = OPPOSITE[parent["kind"]]
    for bar in four_hour:
        stamp = bar.time_ms + 4 * HOUR
        if not exit_time < stamp <= now:
            continue
        band = parent.get("band_half_width", 0)
        inside = (bar.close < _price(parent["upper"], stamp) - band if expected_side == "above"
                  else bar.close > _price(parent["lower"], stamp) + band)
        if inside:
            return dict(parent=parent, channel=None, status="returned_to_parent")
    if state.get("status") == "returned_to_parent":
        return state
    bars = [bar for bar in hourly if cutoff <= bar.time_ms and bar.time_ms + HOUR <= now]
    if child:
        for bar in bars:
            stamp = bar.time_ms + HOUR
            if stamp <= child["as_of_ms"]:
                continue
            if not _price(child["lower"], stamp) <= bar.close <= _price(child["upper"], stamp):
                cutoff, child = stamp, None
                break
    if not child:
        candidates = pattern_context({"1h": [b for b in bars if b.time_ms >= cutoff]}, now)
        child = next((p for p in candidates if p["kind"] == expected_kind
                      and p["position"] not in ("above", "below")), None)
    return dict(parent=parent, expected_kind=expected_kind, channel=child, cutoff=cutoff,
                status="tracking" if child else "forming")
