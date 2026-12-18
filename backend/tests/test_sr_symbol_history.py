import json

from app.routes import sr


def test_history_precedes_global_limit_and_excludes_waiting(tmp_path, monkeypatch):
    book = tmp_path / "sr.json"
    monkeypatch.setattr(sr, "BOOK", book)
    old = [dict(time=i, ended=i+1) for i in [3, 1, 5, 7]]
    newer = [dict(time=i, ended=i+1) for i in range(20, 60)]
    book.write_text(json.dumps(dict(
        markets=[dict(symbol="AAA"),dict(symbol="BBB")], results={}, checked=0,
        ranked_at=0, ranking={}, paper=dict(
            AAA=dict(closed=old,position=dict(time=9)),
            BBB=dict(closed=newer,waiting=[dict(expires=100)])))))
    a = sr.snapshot("AAA","1h")
    b = sr.snapshot("BBB","4h")
    assert a["paper"] == b["paper"] and len(a["paper"]) == 32
    assert [t["time"] for t in a["symbol_history"]] == [9,7,5]
    assert [t["time"] for t in b["symbol_history"]] == [59,58,57]
    assert sr.snapshot("CCC","1h")["symbol_history"] == []
