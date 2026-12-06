from pathlib import Path
import json
import pytest

from app.routes.rangebreak_report import load_report


def test_missing_snapshot(tmp_path):
    with pytest.raises(FileNotFoundError):
        load_report(tmp_path/"missing.json")


def test_rejects_bad_snapshot(tmp_path):
    p=tmp_path/"status.json"
    p.write_text(json.dumps({"state":"ok","secret":"not exposed"}))
    with pytest.raises(ValueError):
        load_report(p)
    p.write_bytes(b"x"*(1024*1024+1))
    with pytest.raises(ValueError):
        load_report(p)


def test_rejects_symlink(tmp_path):
    real=tmp_path/"other.json"
    real.write_text("{}")
    p=tmp_path/"status.json"
    p.symlink_to(real)
    with pytest.raises(OSError):
        load_report(p)


def test_worker_snapshot_roundtrip(tmp_path):
    import importlib.util
    worker_path = Path(__file__).resolve().parents[2] / "integrations/rangebreak/worker.py"
    spec = importlib.util.spec_from_file_location("rangebreak_worker_test", worker_path)
    worker = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(worker)
    db = worker.open_db(tmp_path/"paper.db")
    snapshot = worker.report(db, 1000000000)
    p = tmp_path/"status.json"
    p.write_text(json.dumps(snapshot))
    parsed = load_report(p)
    assert parsed["schema"] == 2
    assert parsed["source"] == "Bitunix Futures public klines (baseVol)"
    assert parsed["paper_only"] is True
    assert len(parsed["portfolios"]) == 18
    assert all(x["trades"] == 0 for x in parsed["portfolios"])
    old = dict(snapshot, schema=1, source="Binance USDT-M public klines")
    p.write_text(json.dumps(old))
    with pytest.raises(ValueError):
        load_report(p)
    snapshot["portfolios"][0]["id"] = snapshot["portfolios"][1]["id"]
    p.write_text(json.dumps(snapshot))
    with pytest.raises(ValueError):
        load_report(p)


def test_route_requires_session_and_is_read_only(monkeypatch, tmp_path):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from app.routes import auth, rangebreak_report
    from app.db import get_db
    monkeypatch.setenv("SESSION_AUTH_ENABLED", "1")
    async def no_session(*args, **kwargs):
        return None
    monkeypatch.setattr(auth, "get_session_user", no_session)
    monkeypatch.setattr(rangebreak_report, "REPORT", tmp_path/"missing.json")
    app = FastAPI()
    app.include_router(rangebreak_report.router)
    app.dependency_overrides[get_db] = lambda: None
    client = TestClient(app)
    assert client.get("/api/gui/rangebreak/report").status_code == 401
    assert client.post("/api/gui/rangebreak/report").status_code == 405
    app.dependency_overrides[auth.require_dashboard_access] = lambda: None
    response = client.get("/api/gui/rangebreak/report")
    assert response.status_code == 200
    assert response.json() == {"state":"waiting","paper_only":True}
    assert response.headers["Cache-Control"] == "no-store"
