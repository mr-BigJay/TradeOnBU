"""Isolated public-market S/R worker. No accounts, DB or orders."""
import json
import logging
import os
import time
from pathlib import Path
from math import isfinite
import httpx
from app.services.sr_structure import detect
from app.services.sr_active import VERSION
from app.services.sr_market_cap import ALIASES, COINS, load as load_market_caps
from app.domain.candles import Candle
from app.domain.candle_quality import acceptable_prices, price_shape

BOOK=Path(os.getenv("DATA_DIR","data"))/"sr-live"/"snapshot.json"
BASE="https://fapi.bitunix.com/api/v1/futures/market/"
FRAMES={"1h":(3600000,2160),"4h":(14400000,720),"1d":(86400000,365)}
STABLE=set("USDT USDC DAI FDUSD USDE USDS USD1 TUSD PYUSD USDP BUSD USDD RLUSD GUSD USTC EURC".split())
# Known equity contracts from the project; public pair metadata has no
# documented asset class. Unknown symbols are not asserted to be crypto.
STOCKS=set("NVDA AAPL GOOGL GOOG MSFT AMZN AVGO META TSLA TSM WMT LLY JPM V ORCL XOM JNJ ASML MU COST AMD NFLX PLTR INTC CSCO IBM AMAT QCOM CRM LRCX GS BA DIS DELL HOOD COIN MSTR CRCL HPE".split())
# Additional listed stock perps reviewed against https://www.bitunix.com/tradfi
# 2026-12-10; public trading_pairs does not expose an asset class.
STOCKS.update("SNDK SKHYNIX SPCX ANT SKHY SAMSUNG NBIS BE BMNR MINIMAX NET ZHIPU COHR ZHONGJI MRVL IREN AXTI CRWV FRHC CBRS SOFI AAOI TENCENT MARA CXMT WDC UNITREE LITE MRNA ADBE SHAZ APP SMR STRC PANW SMCI TTWO USAR ASTS BABA BRKB GIGADEV CIEN GLW BNC RKLB STXX IONQ DJT CRDO BBX USDEX ARM CYPH UBER SNPS FWDI PENG XIAOMI ALAB LGELECTRONICS OXY NOW RDDT SONY SNOW VKTX ONDS TER KLAC BAC SAMSUNGEM GEV CRML NOK BYD HYUNDAI TXN AMC OKLO GTLB ACN FLNC HUT ZS CVNA PAYP RIVN ZM BSP GME MELI TEAM BOT CAT PYPL GPRO MP ANET HANMI NIO MDB PATH VST EBAY TEM UNH PFE IBKR DKNG NVO WEN BX POPMART PDD FUTU SECZ FLEX NAVER TWST NKE HD SHOP APLD RUM DDOG KUAISHOU RDW CEG NU INFQ SHEIN AMGN MCD QBTS MRK AKAM PEP AGPU MEITUAN MDT".split())
NON_CRYPTO=set("XAU XAG NATGAS CL BZ COPPER XPT XPD PAXG XAUT SOXL SOXS KORU QQQ TQQQ MUU SNXX SPY SQQQ EWY NVDL UVXY DRAM CSOPSKHYNIX2L MSTU MVLL INTW CSOPSAMSUNG2L SKDD TBT RAM SOXX KSTR SKUU TSLL EWT TZA TMF ZCSH EWJ EWZS GDX AMDL SHLD IWM DAMD URNM NVD ANUU XLE LYTE ANDD EWZ BWET SMH BITO XBI ARTY IGV KODEX200".split())
GROUP_LIMIT=30
CACHE={}
logger=logging.getLogger(__name__)

def universe(pairs,tickers,caps):
    """Rank verified tradable crypto by circulating market cap, not turnover."""
    eligible={p["symbol"]:p for p in pairs if p.get("symbolStatus")=="OPEN" and p.get("quote")=="USDT" and p.get("base") not in STABLE | NON_CRYPTO}
    crypto={}
    stocks=[]
    for t in tickers:
        s=t["symbol"]
        if s not in eligible: continue
        base=eligible[s]["base"]
        try:
            price=float(t["lastPrice"])
        except (ValueError,TypeError,KeyError): continue
        if not (isfinite(price) and price>0): continue
        try:
            turnover=float(t["quoteVol"])
            if not (isfinite(turnover) and turnover>=0): turnover=None
        except (ValueError,TypeError,KeyError): turnover=None
        row=dict(symbol=s,price=price,turnover=turnover)
        if base in STOCKS:
            if turnover is not None:
                stocks.append(dict(row,group="stocks",rank_basis="quote_turnover_24h"))
            continue
        canonical=ALIASES.get(base,base)
        if canonical not in COINS: continue
        cap=caps.get(canonical)
        if cap is None or not isfinite(cap) or cap<=0: continue
        candidate=dict(row,group="other",market_cap=cap,coin_id=COINS[canonical],
                       rank_basis="market_cap_usd")
        # Prefer the regular contract over a multiplier alias for the same coin.
        old=crypto.get(canonical)
        if old is None or (s!=canonical+"USDT",s)<(old["symbol"]!=canonical+"USDT",old["symbol"]):
            crypto[canonical]=candidate
    selected=[]
    for subset in (sorted(crypto.values(),key=lambda t:(-t["market_cap"],t["symbol"])),
                   sorted(stocks,key=lambda t:(-t["turnover"],t["symbol"]))):
        for i,t in enumerate(subset[:GROUP_LIMIT],1):
            t["rank"]=i
            selected.append(t)
    return selected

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
    stock=symbol.endswith("USDT") and symbol[:-4] in STOCKS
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
    pairs=get(client,"trading_pairs")
    tickers=get(client,"tickers")
    if not pairs or not tickers: raise ValueError("Empty exchange market data")
    caps,cap_status=load_market_caps(client,BOOK.parent/"market_caps.json",now//1000)
    markets=universe(pairs,tickers,caps)
    active={m["symbol"] for m in markets}
    for key in list(CACHE):
        if key[0] not in active: del CACHE[key]
    # Retain last successful data for surviving markets while rescanning.
    previous={}
    if BOOK.exists():
        try: previous=json.loads(BOOK.read_text())
        except (OSError,ValueError): pass
    if previous.get("model_version")!=VERSION:
        previous={}
    results={m["symbol"]:dict(previous.get("results",{}).get(m["symbol"],{})) for m in markets}
    total=len(markets)*len(FRAMES)
    completed=0
    report=dict(model_version=VERSION,checked=previous.get("checked",0),ranked_at=now//1000,markets=markets,results=results,
                ranking="CoinGecko circulating market cap USD for mapped crypto; separate equities by 24h quote turnover",
                crypto_ranking=cap_status,
                progress=dict(done=0,total=total,scanning=True))
    save(report)
    for m in markets:
        s=m["symbol"]
        for tf in FRAMES:
            try:
                bars=history(client,s,tf,now)
                results[s][tf]={"candles":bars,"zones":detect(bars,tf),"last_closed":bars[-1][0]+FRAMES[tf][0]}
            except Exception as exc:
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
