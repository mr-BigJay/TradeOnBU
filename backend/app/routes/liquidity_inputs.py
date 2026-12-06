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
