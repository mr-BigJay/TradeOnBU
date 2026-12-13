"""Run from backend with PYTHONPATH=. and Replay.json, case and symbol as arguments."""
import json
import sys
from app.services import trendline_breakout as w
from app.domain.candles import Candle

def replay(rows, case):
    w.ENTRY_ENGINE = 12 if case in ("both","risk","validated") else 11
    w.COMPACT = "validated" if case=="validated" else case in ("both","pivot")
    if case in ("trigger","break","all"):
        w.ENTRY_ENGINE = 14
        w.COMPACT = "validated"
        w.V14_FILTERS = case
    q = [Candle(*r[1:5],r[0]) for r in rows]
    assert len(q)%4==0 and q[0].time_ms%w.HOUR==0
    assert all(b.time_ms-a.time_ms==900000 for a,b in zip(q,q[1:]))
    h=[]
    for i in range(0,len(q),4):
        b=q[i:i+4]
        h.append(Candle(b[0].open,max(c.high for c in b),min(c.low for c in b),b[-1].close,b[0].time_ms))
    st=dict(position=None,closed=[],lines={},cursor=h[299].time_ms,mark=h[299].close)
    book=dict(balance=1000,states={"S":st})
    w.refresh_zones(st,h[:300])
    for i in range(300,len(h)):
        for k in range(i*4,i*4+4):
            w.quarter(book,"S",q,k,True)
        w.hourly(book,"S",h,i,True)
    return dict(account=w.account(book),closed=st["closed"],position=st["position"])

if __name__=="__main__":
    path,case,symbol=sys.argv[1:]
    print(json.dumps(replay(json.load(open(path))["candles"][symbol],case)))
