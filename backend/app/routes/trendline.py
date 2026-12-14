import json
import math
from time import time
from fastapi import APIRouter, Depends, HTTPException, Query
from app.domain.candle_quality import price_shape
from app.services.market_data import MarketDataService
from app.routes.auth import require_dashboard_access
from app.services.trendline_breakout import BOOK, account, NOTIONAL, COST, MARGIN, LEVERAGE

router = APIRouter(dependencies=[Depends(require_dashboard_access)])

CHART_HISTORY_BARS = 2160
CHART_HOUR = 3_600_000
CHART_PAGE_SIZE = 200

def market_row(symbol, state, group, error):
    prices = state.get("prices", [])
    setup = state.get("setup") or {}
    stage = "scanning"
    if not prices or error:
        stage = "unavailable"
    elif state.get("position"):
        stage = "open"
    elif setup.get("peak") is not None or setup.get("trough") is not None:
        stage = "armed"
    elif setup:
        stage = "pullback"
    elif any((state.get("zones") or {}).values()):
        stage = "line"
    return dict(symbol=symbol, group=group, stage=stage, mark=state.get("mark"),
                side=(state.get("position") or setup).get("side", "LONG") if state.get("position") or setup else None,
                series=[p[1] for p in prices[-24:]])


@router.get("/api/gui/trendline")
def snapshot(symbol: str = "BTCUSDT"):
    if not BOOK.exists():
        return dict(ready=False,symbols=[],retired=[])
    book=json.loads(BOOK.read_text())
    groups=book["groups"]
    symbols=groups["crypto"]+groups["stocks"]
    retired=[s for s in book["states"] if s not in symbols]
    data=dict(margin=MARGIN,leverage=LEVERAGE,interval=book.get("interval","1h"),entry_engine=book.get("entry_engine",8),symbols=symbols,retired=retired,groups=groups,account=account(book),
              error=book["errors"].get(symbol),checked=book["checked"])
    data["markets"] = [
        market_row(s, book["states"].get(s, {}), group, book["errors"].get(s))
        for group, items in (("crypto", groups["crypto"]), ("stocks", groups["stocks"]), ("retired", retired))
        for s in items
    ]
    state=book["states"].get(symbol)
    if not state or not state.get("prices"):
        return dict(ready=False,**data)
    return {**data,**state,"closed":state["closed"][-30:][::-1],"ready":True}


@router.get("/api/gui/trendline/history")
async def chart_history(symbol: str, before: int):
    """Read-only, paginated chart backfill; never feeds the trading worker."""
    if not BOOK.exists():
        return dict(candles=[], has_more=False)
    book = json.loads(BOOK.read_text())
    state = book.get("states", {}).get(symbol)
    if not state or not state.get("candles"):
        return dict(candles=[], has_more=False)
    recent = state["candles"]
    latest = recent[-1][0]
    interval = book.get("interval","1h")
    cutoff = latest - (CHART_HISTORY_BARS-1)*(CHART_HOUR//4 if interval=="15m" else CHART_HOUR)
    if before <= cutoff or before > latest:
        return dict(candles=[], has_more=False)
    try:
        # One bounded exchange request per page, only when a chart is opened.
        page = await MarketDataService()._fetch_klines_window(
            symbol, interval, CHART_PAGE_SIZE, end_time_ms=before)
    except Exception as exc:
        raise HTTPException(503, "Older chart candles temporarily unavailable") from exc
    rows = {b.time_ms: [b.time_ms,b.open,b.high,b.low,b.close]
            for b in page if cutoff <= b.time_ms < before and price_shape(b)}
    candles = [rows[t] for t in sorted(rows)]
    has_more = bool(candles and candles[0][0] > cutoff and len(page) >= CHART_PAGE_SIZE)
    return dict(candles=candles, has_more=has_more)


TRADE_PAGE_SIZE = 10


def estimated_net(position, price):
    """Same round-trip cost assumption as the paper settlement, read-only."""
    entry = position.get("entry")
    if not isinstance(entry, (int, float)) or not isinstance(price, (int, float)):
        return None
    if not (math.isfinite(entry) and math.isfinite(price) and entry > 0 and price > 0):
        return None
    ratio = price / entry
    direction = -1 if position.get("side") == "SHORT" else 1
    return position.get("realized",0) + NOTIONAL * (position.get("remaining",1)*(direction*(ratio-1)-COST*ratio)-COST)


@router.get("/api/gui/trendline/trades")
async def trade_history(symbol: str, page: int = Query(1, ge=1)):
    """Read-only selected-symbol journal and live estimate of open net P&L."""
    book = json.loads(BOOK.read_text()) if BOOK.exists() else {}
    state = book.get("states", {}).get(symbol, {})
    closed = sorted(state.get("closed", []),
                    key=lambda t: (t.get("opened", 0), t.get("ended", 0)), reverse=True)
    total = len(closed)
    pages = max(1, (total + TRADE_PAGE_SIZE - 1) // TRADE_PAGE_SIZE)
    page = min(page, pages)
    offset = (page - 1) * TRADE_PAGE_SIZE
    position = state.get("position")
    current = None
    if position:
        current = dict(position, net=None, quote_price=None, quote_at=None, quote_status="unavailable")
        try:
            price, exchange_ms = await MarketDataService().fetch_ticker(symbol)
            net = estimated_net(position, price)
            if net is not None:
                current.update(net=net, quote_price=price,
                               quote_at=int(time()*1000), exchange_time=exchange_ms,
                               quote_status="live")
        except Exception:
            pass  # No fabricated or stale live profit on exchange errors.
    return dict(symbol=symbol, position=current,
                closed=closed[offset:offset+TRADE_PAGE_SIZE],
                total=total, page=page, pages=pages, page_size=TRADE_PAGE_SIZE)


GLOBAL_TRADE_PAGE_SIZE=TRADE_PAGE_SIZE


def global_journal(book, status="all", query="", side="all", page=1):
    """Every retained paper trade, including symbols retired from the scanner."""
    states=book.get("states", {})
    rows=[]
    for symbol,state in states.items():
        p=state.get("position")
        if p:
            # No exchange fan-out. Mark and net are scan-time estimates only.
            mark=state.get("mark")
            if book.get("errors",{}).get(symbol):
                mark=None
            net=estimated_net(p,mark)
            rows.append({**p,"symbol":symbol,"status":"open","net":net,
                         "quote_price":mark if net is not None else None})
        for trade in state.get("closed",[]):
            rows.append({**trade,"symbol":symbol,"status":"closed"})
    counts=dict(open=sum(t["status"]=="open" for t in rows),
                closed=sum(t["status"]=="closed" for t in rows))
    counts["all"]=len(rows)
    query=query.strip().upper()
    rows=[t for t in rows if (status=="all" or t["status"]==status)
          and query in t["symbol"].upper()
          and (side=="all" or t.get("side","LONG")==side)]
    rows.sort(key=lambda t:(t.get("opened") or 0,t.get("ended") or 0,t["symbol"]),reverse=True)
    total=len(rows)
    pages=max(1,(total+GLOBAL_TRADE_PAGE_SIZE-1)//GLOBAL_TRADE_PAGE_SIZE)
    page=min(max(1,page),pages)
    offset=(page-1)*GLOBAL_TRADE_PAGE_SIZE
    # Return only fields needed by the journal, not internal setup payloads.
    fields=("symbol","status","side","opened","ended","entry","stop","target",
            "exit","net","reason","quote_price")
    items=[{k:t.get(k) for k in fields} for t in rows[offset:offset+GLOBAL_TRADE_PAGE_SIZE]]
    return dict(ready=bool(book),items=items,counts=counts,total=total,page=page,
                pages=pages,page_size=GLOBAL_TRADE_PAGE_SIZE,checked=book.get("checked"))


@router.get("/api/gui/trendline/journal")
def all_trades(status: str=Query("all",pattern="^(all|open|closed)$"),
               query: str=Query("",max_length=40),
               side: str=Query("all",pattern="^(all|LONG|SHORT)$"),
               page: int=Query(1,ge=1)):
    book=json.loads(BOOK.read_text()) if BOOK.exists() else {}
    return global_journal(book,status,query,side,page)
