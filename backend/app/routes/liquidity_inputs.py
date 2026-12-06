"""Authenticated, immutable sets of three manually supplied CoinGlass images."""
import json
import os
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from PIL import Image, UnidentifiedImageError

from app.routes.auth import require_dashboard_access

router = APIRouter(prefix="/api/gui/liquidity", dependencies=[Depends(require_dashboard_access)])
ROOT = Path("/app/data/ai-liquidity/inputs")
SOURCES = ("large_orders", "heatmap", "max_pain")
MAX_BYTES = 8 * 1024 * 1024


def save_image(upload: UploadFile, destination: Path) -> str:
    size = 0
    with destination.open("wb") as target:
        while chunk := upload.file.read(65536):
            size += len(chunk)
            if size > MAX_BYTES:
                raise HTTPException(413, "حداکثر حجم هر تصویر ۸ مگابایت است.")
            target.write(chunk)
    try:
        with Image.open(destination) as image:
            if image.format not in ("PNG", "JPEG") or image.width * image.height > 24000000:
                raise ValueError()
            media_type = Image.MIME[image.format]
            image.verify()
        with Image.open(destination) as image:
            image.load()
    except (OSError, ValueError, UnidentifiedImageError, Image.DecompressionBombError) as exc:
        raise HTTPException(422, "تصویر PNG یا JPEG خوانا لازم است.") from exc
    return media_type


@router.post("/inputs", status_code=201)
def upload_inputs(large_orders: UploadFile = File(...), heatmap: UploadFile = File(...),
                  max_pain: UploadFile = File(...), source_times: str = Form(...)):
    try:
        times = json.loads(source_times)
        if not isinstance(times, dict) or set(times) != set(SOURCES):
            raise ValueError()
        for key, value in times.items():
            if value is not None:
                updated = datetime.fromisoformat(value)
                if updated.tzinfo is None or updated > datetime.now(timezone.utc):
                    raise ValueError()
                times[key] = updated.astimezone(timezone.utc).isoformat()
    except (TypeError, ValueError) as exc:
        raise HTTPException(422, "زمان منبع نامعتبر است.") from exc

    ROOT.mkdir(parents=True, exist_ok=True)
    identifier = uuid.uuid4().hex
    with tempfile.TemporaryDirectory(dir=ROOT, prefix=".incoming-") as tmp:
        stage = Path(tmp) / identifier
        stage.mkdir()
        images = {}
        for key, upload in zip(SOURCES, (large_orders, heatmap, max_pain)):
            images[key] = {"media_type": save_image(upload, stage / key),
                           "source_updated_at": times[key]}
        manifest = {"id": identifier, "received_at": datetime.now(timezone.utc).isoformat(),
                    "method": "manual", "images": images}
        (stage / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
        os.rename(stage, ROOT / identifier)
    return manifest


@router.get("/inputs/latest")
def latest():
    files = ROOT.glob("[0-9a-f]*/manifest.json")
    path = max(files, key=lambda p: p.stat().st_mtime_ns, default=None)
    return json.loads(path.read_text()) if path else None


@router.get("/inputs/{identifier}/{source}")
def image(identifier: uuid.UUID, source: Literal["large_orders", "heatmap", "max_pain"]):
    folder = ROOT / identifier.hex
    if not (folder / "manifest.json").is_file():
        raise HTTPException(404)
    meta = json.loads((folder / "manifest.json").read_text())
    return FileResponse(folder / source, media_type=meta["images"][source]["media_type"],
                        headers={"Cache-Control": "private, no-store"})


@router.get("/legacy-switch")
def legacy_switch():
    from app.services.ai_switches import enabled
    return {"enabled": enabled("legacy")}


@router.put("/legacy-switch")
def change_legacy_switch(enabled: bool):
    from app.services.ai_switches import set_enabled
    set_enabled("legacy", enabled)
    return {"enabled": enabled}


from pydantic import BaseModel, Field
from sqlalchemy import select
from app.db import get_db
from app.models import LiquidityReview
from app.services import ai_switches, liquidity_worker
from app.services.liquidity_vision import MODEL_IDS
from app.services.settings_store import get_plain, set_plain


class Configuration(BaseModel):
    enabled: bool = False
    primary_model: str = Field(default=MODEL_IDS[0], min_length=1, max_length=100)
    hourly_model: str = Field(default=MODEL_IDS[1], min_length=1, max_length=100)
    start_hour: int = Field(default=8, ge=0, le=23)
    interval_hours: Literal[4, 6, 8, 12, 24] = 12


@router.get("/settings")
async def configuration(session=Depends(get_db)):
    settings = Configuration(enabled=ai_switches.enabled("liquidity")).model_dump()
    for key in ("primary_model", "hourly_model", "start_hour", "interval_hours"):
        settings[key] = await get_plain(session, "liquidity", key, str(settings[key]))
    settings["interval_hours"] = int(settings["interval_hours"])
    return Configuration.model_validate(settings)


@router.get("/models")
async def models(session=Depends(get_db)):
    try:
        available = await liquidity_worker.model_ids(await liquidity_worker.credentials(session))
        return {"available": available, "requested": MODEL_IDS, "verified": True}
    except Exception:
        return {"available": [], "requested": MODEL_IDS, "verified": False}


@router.put("/settings")
async def save_settings(value: Configuration, session=Depends(get_db)):
    if value.enabled:
        catalog = await models(session)
        if any(m not in catalog["available"] for m in (value.primary_model, value.hourly_model)):
            raise HTTPException(422, "دسترسی مدل‌های انتخابی تأیید نشد.")
    else:
        ai_switches.set_enabled("liquidity", False)
    for key, setting in value.model_dump(exclude={"enabled"}).items():
        await set_plain(session, "liquidity", key, str(setting))
    await session.commit()
    if value.enabled:
        ai_switches.set_enabled("liquidity", True)
    return value


@router.post("/analyse")
async def analyse_now():
    if not ai_switches.enabled("liquidity"):
        raise HTTPException(409, "هوش نقدینگی غیرفعال است.")
    return {"review_id": await liquidity_worker.tick(manual=True)}


@router.get("/history")
async def history(session=Depends(get_db)):
    rows = (await session.scalars(select(LiquidityReview).order_by(LiquidityReview.id.desc()).limit(30))).all()
    return [{"id": r.id, "stage": "hourly" if r.parent_id else "primary", "status": r.status,
             "model": r.model, "created_at": r.created_at, "latency_ms": r.latency_ms, "usage": r.usage,
             "result": r.body.get("result"), "error": r.body.get("error"), "position_id":r.body.get("position_id"),
             "candles": r.body.get("market", {}).get("1h", [])} for r in rows]
