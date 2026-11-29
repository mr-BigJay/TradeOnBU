from datetime import datetime, timezone
from unittest.mock import AsyncMock, Mock

import pytest

from app.services import ai_ict_analysis as ai


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", [False, True])
async def test_overview_and_entry_share_album_before_report(tmp_path, monkeypatch, failure):
    photos = []
    notifier = Mock(enabled=True, send_ai_report=AsyncMock(return_value=3))

    async def send(entry, overview, caption):
        assert entry.is_file() and overview.is_file()
        photos.extend([entry.name, overview.name])
        if failure:
            raise RuntimeError("upload failed")
        return 1, 2

    notifier.send_chart_album = send
    monkeypatch.setattr(ai, "TelegramNotifier", lambda: notifier)

    def render(**kwargs):
        assert kwargs["interval"] == "4h" and kwargs["candles"] == list(range(10, 250))
        assert kwargs["overlays"]["chart_patterns"] == [{"timeframe": "4h"}]
        kwargs["output_path"].write_bytes(b"overview")

    monkeypatch.setattr(ai, "render_ict_chart_png", render)
    from app.services import analyst_brief_report
    monkeypatch.setattr(analyst_brief_report, "telegram_analyst_brief", lambda *a, **kw: "report")
    draft = ai._RunDraft(report_fa="report", structured={"analyst_summary": {
        "chart_patterns": [{"timeframe": "4h"}, {"timeframe": "1h"}]}})
    entry = tmp_path / "entry.png"
    entry.write_bytes(b"hourly")
    await ai._deliver_ai_telegram(draft=draft, symbol="BTCUSDT", live=100,
        chart_path=entry, analyzed_at=datetime.now(timezone.utc), four_hour_bars=list(range(250)))
    assert photos == ["entry.png", "BTCUSDT-4h.png"]
    notifier.send_photo_file.assert_not_called()
    notifier.send_ai_report.assert_awaited_once_with("report")
    meta = draft.structured["_artifacts"]["telegram"]
    assert meta.get("overview_photo_message_id") == (None if failure else 2)
    assert ("overview_photo_error" in meta) == failure
