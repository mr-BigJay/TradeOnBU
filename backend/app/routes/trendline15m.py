import json

from fastapi import APIRouter, Depends

from app.routes.auth import require_dashboard_access
from app.services.trendline15m import BOOK, VERSION

router = APIRouter(dependencies=[Depends(require_dashboard_access)])


@router.get("/api/gui/trendline-15m")
def snapshot(symbol: str = "BTCUSDT"):
    if not BOOK.exists():
        return dict(version=VERSION, markets=[], journal=[], updated=0)
    book = json.loads(BOOK.read_text())
    states = book.pop("states")
    selected = symbol if symbol in states else next(iter(states), "")
    if selected and selected.isalnum():
        chart = BOOK.with_name(selected + ".json")
        if chart.exists():
            states[selected]["candles"] = json.loads(chart.read_text())
    markets = [
        dict(
            symbol=s,
            **{k: row.get(k) for k in ("position", "setup", "error", "mark", "tick")}
        )
        for s, row in states.items()
    ]
    return dict(book, symbol=selected, markets=markets, state=states.get(selected, {}))
