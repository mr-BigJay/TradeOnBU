import json
from fastapi import APIRouter, Depends
from app.routes.auth import require_dashboard_access
from app.services.trendline_breakout import BOOK, account

router = APIRouter(dependencies=[Depends(require_dashboard_access)])

@router.get("/api/gui/trendline")
def snapshot(symbol: str = "BTCUSDT"):
    if not BOOK.exists():
        return dict(ready=False,symbols=[],retired=[])
    book=json.loads(BOOK.read_text())
    groups=book["groups"]
    symbols=groups["crypto"]+groups["stocks"]
    retired=[s for s in book["states"] if s not in symbols]
    data=dict(symbols=symbols,retired=retired,groups=groups,account=account(book),
              error=book["errors"].get(symbol),checked=book["checked"])
    state=book["states"].get(symbol)
    if not state or not state.get("prices"):
        return dict(ready=False,**data)
    return {**data,**state,"closed":state["closed"][-30:][::-1],"ready":True}
