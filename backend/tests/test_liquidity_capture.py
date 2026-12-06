import asyncio
import json
from datetime import datetime, timezone

import pytest

from app.services import liquidity_capture as capture

NOW = datetime(2026, 12, 6, 20, 42, tzinfo=timezone.utc)

@pytest.mark.parametrize(("key","text"), [
    ("large_orders","12-06 20:40 Hyperliquid Perp placed a wall"),
    ("heatmap","Updated 20:40"),
    ("max_pain","Data 12-06 20:40"),
])
def test_visible_source_time(key,text):
    assert capture.source_time(key,text,NOW) == "2026-12-06T20:40:00+00:00"

@pytest.mark.parametrize("text", ["Data 12-05 15:35", "Data 12-06 22:00", "Loading"])
def test_invalid_max_pain(text):
    with pytest.raises(ValueError):
        capture.source_time("max_pain",text,NOW)

def test_collector_without_connection_never_uses_manual_data(tmp_path,monkeypatch):
    monkeypatch.delenv("LIQUIDITY_BROWSER_WS",raising=False)
    (tmp_path/"manual").mkdir()
    with pytest.raises(ValueError,match="not configured"):
        asyncio.run(capture.collect(tmp_path,"cycle"))
    assert [p.name for p in tmp_path.iterdir()]==["manual"]


def test_private_session_only_imports_coinglass_origins(tmp_path, monkeypatch):
    file = tmp_path / "session.json"
    monkeypatch.setenv("LIQUIDITY_COINGLASS_SESSION", str(file))
    with pytest.raises(ValueError, match="session unavailable"):
        capture.session_options()
    file.write_text(json.dumps({
        "cookies": [{"domain": ".coinglass.com"}, {"domain": "othercoinglass.com"}],
        "origins": [{"origin": "https://accounts.google.com"}, {"origin": "https://www.coinglass.com"}],
    }))
    state = capture.session_options()["storage_state"]
    assert state["cookies"] == [{"domain": ".coinglass.com"}]
    assert state["origins"] == [{"origin": "https://www.coinglass.com"}]
