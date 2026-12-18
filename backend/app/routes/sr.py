import json
import time
from fastapi import APIRouter, Depends, Query
from app.db import get_db
from sqlalchemy.ext.asyncio import AsyncSession
from app.services.liquidation_intelligence.sr_heatmap import observed_heatmap
from app.routes.auth import require_dashboard_access
from app.services.sr_scanner import BOOK, FRAMES

router=APIRouter(dependencies=[Depends(require_dashboard_access)])

@router.get("/api/gui/sr")
def snapshot(symbol: str="", frame: str=Query("1h",pattern="^(1h|4h|1d)$")):
    if not BOOK.exists():
        return {"ready":False,"markets":[],"progress":{"done":0,"total":0,"scanning":False}}
    report=json.loads(BOOK.read_text())
    rows=[]
    for market in report["markets"]:
        data=report["results"].get(market["symbol"],{}).get(frame,{})
        rows.append({**market,"zones":data.get("zones",[]),"pending":not bool(data),"error":data.get("error"),"last_closed":data.get("last_closed")})
    selected=symbol or (rows[0]["symbol"] if rows else "")
    detail=report["results"].get(selected,{}).get(frame,{})
    trades=[]
    for ticker,state in report.get("paper",{}).items():
        if state.get("position"):
            trades.append(dict(state["position"],symbol=ticker,status="open",error=state.get("error")))
        for wait in state.get("waiting",[]):
            trades.append(dict(wait,symbol=ticker,status="waiting",error=state.get("error")))
        for trade in state.get("closed",[]):
            trades.append(dict(trade,symbol=ticker,status="closed"))
    live=[t for t in trades if t["status"]!="closed"]
    recent=sorted((t for t in trades if t["status"]=="closed"),key=lambda t:t["ended"],reverse=True)
    history = sorted((t for t in trades if t["symbol"] == selected and t["status"] != "waiting"),
                     key=lambda t: t["time"], reverse=True)[:3]
    return {"symbol_history":history,"paper":live+recent[:30],"ready":True,"checked":report["checked"],"ranked_at":report["ranked_at"],
            "model_version":report.get("model_version"),"ranking":report["ranking"],"progress":report.get("progress"),"markets":rows,"symbol":selected,"detail":detail}


@router.get("/api/gui/sr/heatmap")
async def heatmap(symbol: str=Query("BTCUSDT",max_length=32),
                  frame: str=Query("1h",pattern="^(1h|4h|1d)$"),
                  db: AsyncSession=Depends(get_db)):
    return await observed_heatmap(db,symbol.upper(),frame,int(time.time()*1000))
