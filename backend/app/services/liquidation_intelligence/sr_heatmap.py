"""Read-only price distribution of observed liquidation events, not a forecast."""
from collections import defaultdict
from math import isfinite

from sqlalchemy import Integer, cast, func, select
from app.models import LiquidationEvent

BUCKETS={"1h":125,"4h":250,"1d":500}
SOURCES=("binance","bybit")
WINDOW_MS=24*60*60*1000


def summarize(rows, bucket):
    bands={}
    sources={s:{"event_count":0,"observed_notional_usd":0.0} for s in SOURCES}
    for lo,source,side,notional,count in rows:
        if source not in sources or side not in ("long","short"):
            continue
        if not isfinite(notional) or notional<=0 or count<=0:
            continue
        lo=int(lo)
        band=bands.setdefault(lo,dict(low=lo,high=lo+bucket,
            observed_notional_usd=0.0,long_notional_usd=0.0,
            short_notional_usd=0.0,event_count=0))
        band["observed_notional_usd"]+=notional
        band[side+"_notional_usd"]+=notional
        band["event_count"]+=count
        sources[source]["event_count"]+=count
        sources[source]["observed_notional_usd"]+=notional
    peak=max((b["observed_notional_usd"] for b in bands.values()),default=0)
    ranked=sorted(bands.values(),key=lambda b:(-b["observed_notional_usd"],b["low"]))
    for b in ranked:
        b["intensity"]=b["observed_notional_usd"]/peak if peak else 0
    return dict(bands=ranked[:24],sources=sources,total_bands=len(ranked),
                event_count=sum(s["event_count"] for s in sources.values()))


async def observed_heatmap(session, symbol, frame, now_ms):
    bucket=BUCKETS[frame]
    base=dict(symbol=symbol,frame=frame,window_hours=24,bucket_usd=bucket,
              as_of_ms=now_ms,since_ms=now_ms-WINDOW_MS,
              semantic="observed_historical_liquidations")
    if symbol!="BTCUSDT":
        return dict(base,supported=False,bands=[],sources={},event_count=0,total_bands=0)
    e=LiquidationEvent
    lo=(cast(e.price/bucket,Integer)*bucket).label("price_bucket")
    q=(select(lo,e.source_exchange,e.liquidated_position_side,
              func.sum(e.estimated_notional_usd),func.count(e.id))
       .where(e.symbol==symbol,e.source_exchange.in_(SOURCES),
              e.liquidated_position_side.in_(("long","short")),
              e.event_timestamp_ms>=now_ms-WINDOW_MS,e.event_timestamp_ms<=now_ms,
              e.price>=bucket,e.price<1e9,e.estimated_notional_usd>0,
              e.estimated_notional_usd<1e15)
       .group_by(lo,e.source_exchange,e.liquidated_position_side))
    rows=(await session.execute(q)).all()
    return dict(base,supported=True,**summarize(rows,bucket))
