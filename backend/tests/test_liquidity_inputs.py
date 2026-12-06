import io
from datetime import datetime, timezone

import pytest
from fastapi import HTTPException, UploadFile
from PIL import Image

from app.routes import liquidity_inputs as liq


def picture():
    data = io.BytesIO()
    Image.new("RGB", (20, 20)).save(data, format="PNG")
    data.seek(0)
    return UploadFile(data, filename="chart.png")


def test_complete_bundle_and_rollback(tmp_path, monkeypatch):
    monkeypatch.setattr(liq, "ROOT", tmp_path)
    times = '{"large_orders":null,"max_pain":null,"heatmap":null}'
    manifest = liq.upload_inputs(picture(), picture(), picture(), times)
    assert liq.latest() == manifest
    assert set(manifest["images"]) == set(liq.SOURCES)
    assert manifest["images"]["max_pain"]["source_updated_at"] is None
    with pytest.raises(HTTPException):
        liq.upload_inputs(picture(), picture(), UploadFile(io.BytesIO(b"invalid")), times)
    assert list(tmp_path.iterdir()) == [tmp_path / manifest["id"]]


def test_reject_future_source_time(tmp_path, monkeypatch):
    monkeypatch.setattr(liq, "ROOT", tmp_path)
    with pytest.raises(HTTPException):
        liq.upload_inputs(picture(), picture(), picture(),
                          '{"large_orders":null,"max_pain":null,"heatmap":"2099-01-01T00:00:00Z"}')
    assert liq.latest() is None


@pytest.mark.asyncio
async def test_disabled_dispatch_never_contacts_provider(tmp_path, monkeypatch):
    import asyncio
    from unittest.mock import Mock
    from app.services import ai_switches
    from app.services.siwc import responses_client

    monkeypatch.setattr(ai_switches, "ROOT", tmp_path)
    assert ai_switches.enabled("legacy")
    assert not ai_switches.enabled("liquidity")
    ai_switches.set_enabled("legacy", False)
    client = Mock()
    monkeypatch.setattr(responses_client.httpx, "AsyncClient", client)
    for scope in ("legacy", "liquidity"):
        results = await asyncio.gather(*(
            responses_client.stream_analysis_response(
                "test", model="test", instructions="test", user_input="test", scope=scope)
            for _ in range(8)), return_exceptions=True)
        assert all(isinstance(e, responses_client.OpenAIResponsesError) and
                   e.code == "ai_disabled" for e in results)
    client.assert_not_called()


@pytest.mark.asyncio
async def test_joint_vision_request(tmp_path, monkeypatch):
    from unittest.mock import AsyncMock
    from app.services import ai_switches, liquidity_vision
    import json
    monkeypatch.setattr(liq, "ROOT", tmp_path / "inputs")
    monkeypatch.setattr(ai_switches, "ROOT", tmp_path / "switches")
    ai_switches.set_enabled("liquidity", True)
    manifest = liq.upload_inputs(picture(), picture(), picture(), json.dumps(
        dict.fromkeys(liq.SOURCES, datetime.now(timezone.utc).isoformat())))
    spy = AsyncMock()
    monkeypatch.setattr(liquidity_vision, "stream_analysis_response", spy)
    await liquidity_vision.analyse("test", "chosen-model", liq.ROOT / manifest["id"], {})
    spy.assert_awaited_once()
    request = spy.await_args.kwargs
    assert request["model"] == "chosen-model"
    assert sum(part["type"] == "input_image" for part in request["user_input"]) == 3
