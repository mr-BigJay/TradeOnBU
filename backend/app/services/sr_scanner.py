"""Isolated public-market S/R worker. No accounts, DB or orders."""
import json
import logging
import os
import time
from pathlib import Path
import httpx
from app.services.sr_structure import detect
from app.services.sr_active import VERSION
from app.services import sr_paper
from app.domain.candles import Candle
from app.domain.candle_quality import acceptable_prices, price_shape

BOOK=Path(os.getenv("DATA_DIR","data"))/"sr-live"/"snapshot.json"
BASE="https://fapi.bitunix.com/api/v1/futures/market/"
FRAMES={"1h":(3600000,2160),"4h":(14400000,720),"1d":(86400000,365)}
from app.services.market_assets import STABLE, STOCKS, NON_CRYPTO, ETFS
GROUP_LIMIT=30
CACHE={}
logger=logging.getLogger(__name__)

def universe(pairs,tickers):
    eligible={p["symbol"]:p for p in pairs if p.get("symbolStatus")=="OPEN" and p.get("quote")=="USDT" and p.get("base") not in STABLE | NON_CRYPTO}
    rows=[]
    for t in tickers:
        s=t["symbol"]
        if s not in eligible: continue
        try:
            turnover=float(t["quoteVol"])
            price=float(t["lastPrice"])
        except (ValueError,TypeError,KeyError): continue
        if not (0<=turnover<float("inf") and 0<price<float("inf")): continue
        rows.append(dict(symbol=s,group="stocks" if eligible[s]["base"] in STOCKS else "other",turnover=turnover,price=price))
    rows.sort(key=lambda t:(-t["turnover"],t["symbol"]))
    selected=[]
    for group in ("other","stocks"):
        subset=[t for t in rows if t["group"]==group][:GROUP_LIMIT]
        for i,t in enumerate(subset,1):
            t["rank"]=i
        selected.extend(subset)
    return selected

def get(client,name,**params):
    # Conservative request pacing to leave headroom for existing workers.
    time.sleep(.5)
    endpoint = "http://market-hub:8010/" if os.getenv("MARKET_HUB")=="1" else BASE
    response=client.get(endpoint+name,params=params)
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
    cutoff=end-cap*step if frame=="1h" else None
    def visible(rows):
        return [[b.time_ms,b.open,b.high,b.low,b.close] for b in rows[-cap:] if cutoff is None or b.time_ms>=cutoff]
    if old and old[-1].time_ms==end-step:
        return visible(old[1:])
    merged={b.time_ms:b for b in old}
    cursor=end
    # Keep one predecessor beyond the displayed window, including across pages.
    for _ in range((cap+200)//200+2):
        page=get(client,"kline",symbol=symbol,interval=frame,endTime=cursor,limit=200,type="LAST_PRICE")
        if not page: break
        earliest=cursor
        for row in page:
            ts=int(row["time"])
            if ts>=cursor or ts+step>now: continue
            o,h,l,c=(float(row[k]) for k in ("open","high","low","close"))
            merged[ts]=Candle(open=o,high=h,low=l,close=c,time_ms=ts)
            earliest=min(earliest,ts)
        if earliest>=cursor: break
        cursor=earliest
        if len(merged)>=cap+1 and (not old or cursor<=old[-1].time_ms): break
        if len(page)<200: break
    raw=sorted(merged.values(),key=lambda b:b.time_ms)[-cap-1:]
    if not raw: raise ValueError("No closed candles")
    if not price_shape(raw[0]):
        raise ValueError(f"Invalid OHLC predecessor at {raw[0].time_ms}")
    for i,b in enumerate(raw[1:],1):
        if not acceptable_prices(b,raw[i-1],step):
            raise ValueError(f"Invalid OHLC at {b.time_ms}: O={b.open} H={b.high} L={b.low} C={b.close}")
    bars=raw[1:]
    if len(visible(bars))<90: raise ValueError("Insufficient history")
    stock=symbol.endswith("USDT") and symbol[:-4] in STOCKS | ETFS
    if not stock:
        if end-step!=bars[-1].time_ms: raise ValueError("Latest closed candle unavailable")
        if any(b.time_ms-a.time_ms!=step for a,b in zip(raw,raw[1:])):
            raise ValueError("Missing candles in history")
    # Equities may have calendar/session gaps; do not fabricate missing bars.
    # Preserve raw high/low and carried open, as in the trendline ingestion.
    CACHE[key]=raw
    return visible(bars)

def save(report):
    BOOK.parent.mkdir(parents=True,exist_ok=True)
    tmp=BOOK.with_suffix(".tmp")
    with tmp.open("w") as handle:
        json.dump(report,handle,allow_nan=False,separators=(",",":"))
    tmp.replace(BOOK)

def scan(client):
    now=int(time.time()*1000)
    ranked_at = now//1000
    shared = os.getenv("MARKET_HUB")=="1"
    if shared:
        response = client.get("http://market-hub:8010/universe")
        response.raise_for_status()
        snapshot = response.json()
        ranked_at = snapshot["stamp"]
        prices = {t["symbol"]:t for t in get(client,"tickers")}
        markets = [dict(m,price=float(prices[m["symbol"]]["lastPrice"]),
                        turnover=float(prices[m["symbol"]]["quoteVol"])) for m in snapshot["markets"]]
    else:
        markets=universe(get(client,"trading_pairs"),get(client,"tickers"))
    if not markets: raise ValueError("Empty ranked universe")
    active={m["symbol"] for m in markets}
    for key in list(CACHE):
        if key[0] not in active: del CACHE[key]
    # Retain last successful data for surviving markets while rescanning.
    previous={}
    if BOOK.exists():
        # Never overwrite an unreadable journal with an empty book.
        previous=json.loads(BOOK.read_text())
    paper=previous.get("paper",{})
    for symbol,state in paper.items():
        if symbol in active:
            continue
        state.update(waiting=[],watch=[])
        if state.get("position"):
            try:
                bars=history(client,symbol,"1h",now)
                paper[symbol]=sr_paper.update(state,bars,[])
                paper[symbol].pop("error",None)
            except Exception as exc:
                state["error"]=str(exc)[:160]
    if previous.get("model_version")!=VERSION:
        previous={}
    results={m["symbol"]:dict(previous.get("results",{}).get(m["symbol"],{})) for m in markets}
    total=len(markets)*len(FRAMES)
    completed=0
    report=dict(paper=paper,model_version=VERSION,checked=previous.get("checked",0),ranked_at=ranked_at,markets=markets,results=results,
                ranking="USD market cap" if shared else "24h quote turnover; separate top 30 non-stock and top 30 known equities",
                progress=dict(done=0,total=total,scanning=True))
    save(report)
    for m in markets:
        s=m["symbol"]
        for tf in ("4h", "1h", "1d"):
            try:
                bars=history(client,s,tf,now)
                closed=bars[-1][0]+FRAMES[tf][0]
                old=results[s].get(tf,{})
                zones=old["zones"] if old.get("candles")==bars else detect(bars,tf)
                results[s][tf]={"candles":bars,"zones":zones,"last_closed":closed}
                if tf=="1h":
                    try:
                        higher=results[s].get("4h",{})
                        context=higher.get("zones",[]) if higher.get("last_closed",closed+1)<=closed else []
                        paper[s]=sr_paper.update(paper.get(s,{}),bars,zones,context)
                        paper[s].pop("error",None)
                    except Exception as exc:
                        paper.setdefault(s,{})["error"]=str(exc)[:160]
                        logger.exception("S/R paper update failed: %s",s)
            except Exception as exc:
                if tf=="1h":
                    paper.setdefault(s,{})["error"]=str(exc)[:160]
                CACHE.pop((s,tf),None)
                results[s][tf]={"error":str(exc)[:160],"candles":[],"zones":[]}
            completed+=1
        report["progress"]["done"]=completed
        save(report)
        logger.info("S/R progress %d/%d frames; %s",completed,total,s)
    report.update(checked=int(time.time()),progress=dict(done=total,total=total,scanning=False))
    save(report)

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
