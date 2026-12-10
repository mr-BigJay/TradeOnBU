import json
from fastapi import APIRouter, Depends, Query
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
    return {"ready":True,"checked":report["checked"],"ranked_at":report["ranked_at"],
            "ranking":report["ranking"],"progress":report.get("progress"),"markets":rows,"symbol":selected,"detail":detail}
