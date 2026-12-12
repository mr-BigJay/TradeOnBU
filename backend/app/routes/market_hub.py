import os
import httpx
from fastapi import APIRouter, Depends, HTTPException
from app.routes.auth import require_dashboard_access

router = APIRouter(dependencies=[Depends(require_dashboard_access)])


@router.get("/api/gui/market-hub")
async def dashboard():
    try:
        async with httpx.AsyncClient(timeout=5) as client:
            response = await client.get("http://market-hub:8010/status")
            response.raise_for_status()
            return dict(response.json(), enabled=os.getenv("MARKET_HUB") == "1")
    except httpx.HTTPError:
        raise HTTPException(503,"Market hub unavailable") from None
