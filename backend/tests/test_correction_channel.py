from types import SimpleNamespace
import pytest
from app.services import correction_channel as c


@pytest.mark.parametrize("kind,side,other", [
    ("descending_channel","above","ascending_channel"),
    ("ascending_channel","below","descending_channel"),
])
def test_parent_and_corrective_channel_survive_review(monkeypatch, kind, side, other):
    def edge(p):
        return {"anchors": [[0,p],[c.HOUR,p]], "slope": 0}
    parent = dict(kind=kind, timeframe="4h", position=side, as_of_ms=4*c.HOUR,
                  upper=edge(110), lower=edge(90))
    child = dict(kind=other, timeframe="1h", position="inside", as_of_ms=9*c.HOUR,
                 upper=edge(130), lower=edge(60))
    monkeypatch.setattr(c, "pattern_context", lambda series, now: [child] if series["1h"] else [])
    waiting = c.correction_watch({}, [parent], [], [], 4*c.HOUR)
    assert waiting["status"] == "forming"
    active = c.correction_watch(waiting, [], [SimpleNamespace(time_ms=8*c.HOUR)], [], 9*c.HOUR)
    assert active["channel"] == child and active["parent"] == parent
    assert c.correction_watch(active, [], [], [], 10*c.HOUR)["channel"] == child
    ended = c.correction_watch(active, [], [], [SimpleNamespace(time_ms=8*c.HOUR,close=100)], 12*c.HOUR)
    assert ended["status"] == "returned_to_parent" and not ended["channel"]
