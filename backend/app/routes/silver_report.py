"""Authenticated, read-only snapshot of simulated silver events."""
import json
import os
import stat
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field
from app.routes.auth import require_dashboard_access

router = APIRouter(prefix="/api/gui/silver", dependencies=[Depends(require_dashboard_access)])
REPORT = Path("/app/data/sp2l-silver-report/status.json")


class Event(BaseModel):
    id: int
    tick_ms: int
    event: str = Field(max_length=80)
    sign: int | None = None
    entry: float | None = None
    sl: float | None = None


class Snapshot(BaseModel):
    timestamp: int
    counts: dict[str, int]
    events: list[Event] = Field(max_length=50)


@router.get("/report")
def report(response: Response):
    response.headers["Cache-Control"] = "no-store"
    try:
        fd = os.open(REPORT, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
        with os.fdopen(fd, "rb") as stream:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                raise ValueError("invalid report")
            raw = stream.read(131073)
            if len(raw) > 131072:
                raise ValueError("oversized report")
        return Snapshot.model_validate(json.loads(raw)).model_dump()
    except FileNotFoundError:
        return {"timestamp": None, "events": [], "counts": {}}
    except (ValueError, OSError):
        raise HTTPException(503, "خواندن گزارش نقره ممکن نشد.")
