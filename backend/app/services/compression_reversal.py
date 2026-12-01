"""Follow both frozen edges after a compression breaks, using closed hourly bars."""
from app.services.hourly_playbook import pattern_edges_at_close

HOUR = 3_600_000
KINDS = {"triangle", "rising_wedge", "falling_wedge"}


def follow(previous, patterns, bars, now):
    watches = {}
    for item in previous or []:
        watches[item["key"]] = dict(item)
    for pattern in patterns:
        if pattern.get("kind") not in KINDS:
            continue
        key = str((pattern["timeframe"], pattern["kind"],
                   *(tuple(tuple(a) for a in pattern[s]["anchors"]) for s in ("upper", "lower"))))
        outside = pattern.get("position") in ("above", "below")
        start = pattern["as_of_ms"] if outside else pattern.get("formed_ms", pattern["as_of_ms"])
        if key not in watches:
            watches[key] = dict(key=key, pattern=pattern, cursor=start,
                                first=pattern["position"] if outside else None, reclaimed=False,
                                started=start if outside else None, seen=now)
        watches[key]["seen"] = now

    result = []
    for watch in watches.values():
        for bar in bars:
            stamp = bar.time_ms + HOUR
            if not watch["cursor"] < stamp <= now:
                continue
            edges = pattern_edges_at_close([watch["pattern"]], stamp)
            if not edges:
                break
            edge = edges[0]
            side = "above" if bar.close > edge["upper"] else "below" if bar.close < edge["lower"] else None
            if watch["cursor"] + HOUR < stamp and watch["first"]:
                watch.update(first=None, reclaimed=False, started=None, reversal=None)
            watch["cursor"] = stamp
            if watch.get("reversal"):
                continue
            if watch["first"] is None and side:
                watch.update(first=side, started=stamp)
            elif watch["first"] and side is None:
                if not watch["reclaimed"]:
                    watch["reclaim_ms"] = stamp
                watch["reclaimed"] = True
            elif side == watch["first"]:
                watch["reclaimed"] = False
            elif watch["first"] and side != watch["first"]:
                watch.update(reversal="LONG" if side == "above" else "SHORT", reversal_ms=stamp)
        expiry = watch.get("reversal_ms") or watch.get("started") or watch["seen"]
        if now-expiry <= 48*HOUR and pattern_edges_at_close([watch["pattern"]], now):
            result.append(watch)
    return result


def notices(watches):
    return [("شکست نزولی فشردگی ناموفق شد؛ کندل ساعتی بالای ضلع مقابل بسته شد. پایش بازآزمایی صعودی."
             if watch["reversal"] == "LONG" else
             "شکست صعودی فشردگی ناموفق شد؛ کندل ساعتی زیر ضلع مقابل بسته شد. پایش بازآزمایی نزولی.")
            for watch in watches if watch.get("reversal")]
