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
