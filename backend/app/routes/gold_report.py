"""Read the independent SP2L reporter's atomic snapshot."""
import json
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Response

from app.routes.auth import require_dashboard_access

router = APIRouter(prefix="/api/gui/gold", dependencies=[Depends(require_dashboard_access)])


@router.get("/report")
def report(response: Response):
    response.headers["Cache-Control"] = "no-store"
    try:
        with Path("/app/data/sp2l-report/status.json").open("rb") as stream:
            raw = stream.read(131073)
        if len(raw) > 131072:
            raise ValueError("oversized snapshot")
        return json.loads(raw)
    except FileNotFoundError:
        return {"state": "waiting"}
    except (ValueError, OSError):
        raise HTTPException(503, "خواندن گزارش طلا ممکن نشد.")
