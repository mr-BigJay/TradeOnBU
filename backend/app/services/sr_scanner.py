"""Isolated public-market S/R worker. No accounts, DB or orders."""
import json
import logging
import os
import time
from pathlib import Path
import httpx
from app.services.sr_structure import detect

BOOK=Path(os.getenv("DATA_DIR","data"))/"sr-live"/"snapshot.json"
BASE="https://fapi.bitunix.com/api/v1/futures/market/"
FRAMES={"1h":(3600000,720),"4h":(14400000,720),"1d":(86400000,365)}
STABLE=set("USDT USDC DAI FDUSD USDE USDS USD1 TUSD PYUSD USDP BUSD USDD RLUSD GUSD USTC EURC".split())
# Known equity contracts from the project; public pair metadata has no
# documented asset class. Unknown symbols are not asserted to be crypto.
STOCKS=set("NVDA AAPL GOOGL GOOG MSFT AMZN AVGO META TSLA TSM WMT LLY JPM V ORCL XOM JNJ ASML MU COST AMD NFLX PLTR INTC CSCO IBM AMAT QCOM CRM LRCX GS BA DIS DELL HOOD COIN MSTR CRCL HPE".split())
CACHE={}
logger=logging.getLogger(__name__)

def universe(pairs,tickers):
    eligible={p["symbol"]:p for p in pairs if p.get("symbolStatus")=="OPEN" and p.get("quote")=="USDT" and p.get("base") not in STABLE}
    rows=[]
    for t in tickers:
        s=t["symbol"]
        if s not in eligible: continue
        try:
            turnover=float(t["quoteVol"])
            price=float(t["lastPrice"])
        except (ValueError,TypeError,KeyError): continue
        if not (0<turnover<float("inf") and 0<price<float("inf")): continue
        rows.append(dict(symbol=s,group="stocks" if eligible[s]["base"] in STOCKS else "other",turnover=turnover,price=price))
    rows.sort(key=lambda t:(-t["turnover"],t["symbol"]))
    for i,t in enumerate(rows,1): t["rank"]=i
    # Mixed 50: guarantee up to ten recognized stock contracts, fill by
    # exchange-wide turnover rank. No synthetic symbols or silent substitution.
    selected=rows[:50]
    for stock in [t for t in rows if t["group"]=="stocks"][:10]:
        if stock in selected: continue
        replacement=next((t for t in reversed(selected) if t["group"]!="stocks"),None)
        if replacement is not None: selected.remove(replacement); selected.append(stock)
    return sorted(selected,key=lambda t:t["rank"])

def get(client,name,**params):
    # Conservative request pacing to leave headroom for existing workers.
    time.sleep(.5)
    response=client.get(BASE+name,params=params)
    response.raise_for_status()
    payload=response.json()
    if payload.get("code")!=0 or not isinstance(payload.get("data"),list):
        raise ValueError("Bitunix market response unavailable")
    return payload["data"]

def history(client,symbol,frame,now):
    step,cap=FRAMES[frame]
    end=now//step*step
    key=(symbol,frame)
    old=CACHE.get(key,[])
    if old and old[-1][0]==end-step:
        return old
    merged={b[0]:b for b in old}
    cursor=end
    for _ in range((cap+199)//200+2):
        page=get(client,"kline",symbol=symbol,interval=frame,endTime=cursor,limit=200,type="LAST_PRICE")
        if not page: break
        earliest=cursor
        for row in page:
            ts=int(row["time"])
            if ts>=cursor or ts+step>now: continue
            o,h,l,c=(float(row[k]) for k in ("open","high","low","close"))
            if not (0<l<=min(o,c)<=max(o,c)<=h<float("inf")):
                raise ValueError("Invalid OHLC")
            merged[ts]=[ts,o,h,l,c]
            earliest=min(earliest,ts)
        if earliest>=cursor: break
        cursor=earliest
        if len(merged)>=cap and (not old or cursor<=old[-1][0]): break
        if len(page)<200: break
    bars=sorted(merged.values())[-cap:]
    if len(bars)<90: raise ValueError("Insufficient history")
    if end-step!=bars[-1][0]: raise ValueError("Latest closed candle unavailable")
    if any(b[0]-a[0]!=step for a,b in zip(bars,bars[1:])):
        raise ValueError("Missing candles in history")
    CACHE[key]=bars
    return bars

def save(report):
    BOOK.parent.mkdir(parents=True,exist_ok=True)
    tmp=BOOK.with_suffix(".tmp")
    tmp.write_text(json.dumps(report,allow_nan=False))
    tmp.replace(BOOK)

def scan(client):
    now=int(time.time()*1000)
    markets=universe(get(client,"trading_pairs"),get(client,"tickers"))
    if not markets: raise ValueError("Empty ranked universe")
    active={m["symbol"] for m in markets}
    for key in list(CACHE):
        if key[0] not in active: del CACHE[key]
    results={}
    for m in markets:
        s=m["symbol"]
        frames={}
        for tf in FRAMES:
            try:
                bars=history(client,s,tf,now)
                frames[tf]={"candles":bars,"zones":detect(bars),"last_closed":bars[-1][0]+FRAMES[tf][0]}
            except Exception as exc:
                CACHE.pop((s,tf),None)
                frames[tf]={"error":str(exc)[:160],"candles":[],"zones":[]}
        results[s]=frames
    save(dict(checked=int(time.time()),ranked_at=now//1000,markets=markets,results=results,ranking="24h quote turnover; mixed 50 with up to 10 known equities reserved"))

def run():
    with httpx.Client(timeout=12) as client:
        while True:
            started=time.monotonic()
            try: scan(client)
            except Exception: logger.exception("S/R scan failed; previous snapshot retained")
            time.sleep(max(30,900-(time.monotonic()-started)))

if __name__=="__main__":
    logging.basicConfig(level=logging.INFO)
    run()
