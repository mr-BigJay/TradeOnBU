from types import SimpleNamespace
import pytest
from app.services.compression_reversal import HOUR, follow, notices


@pytest.mark.parametrize("first,opposite,direction", [(89,111,"LONG"),(111,89,"SHORT")])
def test_closed_opposite_break_survives_review(first, opposite, direction):
    pattern = dict(kind="triangle", timeframe="4h", formed_ms=2*HOUR, as_of_ms=2*HOUR,
                   upper={"anchors":[[0,110],[HOUR,110]],"slope":0},
                   lower={"anchors":[[0,90],[HOUR,90]],"slope":0})
    bars = [SimpleNamespace(time_ms=i*HOUR, close=price) for i, price in
            enumerate([first, 100, opposite], start=2)]
    early = follow([], [pattern], bars, 4*HOUR)
    assert early[0]["reclaimed"] and not notices(early)
    end = follow(early, [], bars, 5*HOUR)
    assert end[0]["reversal"] == direction and end[0]["reversal_ms"] == 5*HOUR
    assert len(notices(end)) == 1
