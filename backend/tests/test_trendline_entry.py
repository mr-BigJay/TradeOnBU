import json
import pytest
from app.domain.candles import Candle
from app.services import trendline_entry as engine
from app.services import trendline_breakout as worker

Q = engine.STEP
H = engine.HOUR


def sample(mode="A", sign=1):
    def bar(i,o,h,l,c):
        if sign==-1:
            o,h,l,c = 200-o,200-l,200-h,200-c
        return Candle(o,h,l,c,i*Q)
    rows=[bar(i,102,103,101,102) for i in range(-16,0)]
    if mode=="A":
        rows += [bar(0,102,102.2,99,100),bar(1,100,104,99.5,103)]
    else:
        rows += [bar(0,103,104,102,103),bar(1,103,105,103,104),
                 bar(2,104,104,101,102),bar(3,102,107,102,106)]
    line=[[-10*H,100],[-H,100]]
    setup=dict(side="LONG" if sign==1 else "SHORT",broken=-H,line=line,
               zone=dict(line=line,half_width=.5))
    engine.arm(setup,[Candle(100,103,97,101,i*H) for i in range(-15,0)])
    state=dict(position=None,setup=setup,closed=[],mark=102,cursor=-H)
    return dict(balance=1000,states={"MU":state}),state,rows,bar


@pytest.mark.parametrize("mode",["A","B"])
@pytest.mark.parametrize("sign",[1,-1])
def test_closed_entries_and_exit(mode,sign):
    book,state,rows,bar=sample(mode,sign)
    for i in range(16,len(rows)-1):
        worker.quarter(book,"MU",rows,i,True)
    worker.quarter(book,"MU",rows,len(rows)-1,True,partial=True)
    assert not state["position"]
    worker.quarter(book,"MU",rows,len(rows)-1,True)
    p=state["position"]
    assert p["model"]==mode and p["opened"]==rows[-1].time_ms+Q
    assert p["side"]==("LONG" if sign==1 else "SHORT")
    assert sign*(p["anchor"]-p["stop"])==pytest.approx(.3*p["atr15"])
    assert p["target"]-p["entry"]==pytest.approx(2*(p["entry"]-p["stop"]))
    frozen=json.dumps(book)
    worker.quarter(book,"MU",rows,len(rows)-1,True)
    assert json.dumps(book)==frozen
    rows.append(bar(len(rows)-16,103,130,80,103))
    worker.quarter(book,"MU",rows,len(rows)-1,True)
    assert state["closed"][0]["reason"]=="SL"
    assert book["balance"]==pytest.approx(1000+state["closed"][0]["net"])


@pytest.mark.parametrize("reason",["too_far","expired","failed_break","margin","missed_close"])
def test_cancel(reason):
    book,state,rows,bar=sample()
    if reason=="too_far":
        state["setup"]["hourly_atr"]=1
    if reason=="expired":
        state["setup"]["expires"]=Q
    if reason=="failed_break":
        rows[-1]=bar(1,100,102,98,99)
    if reason=="margin":
        book["balance"]=0
    worker.quarter(book,"MU",rows,len(rows)-1,reason!="missed_close")
    assert not state["position"] and not state["setup"]
    assert state["entry_cancel"]["reason"]==reason


def test_reject_gap_and_ignore_before_entry_extremes():
    book,state,rows,bar=sample()
    with pytest.raises(ValueError):
        engine.validate(rows[:-2]+rows[-1:],0,2*Q,True)
    worker.quarter(book,"MU",rows,len(rows)-1,True)
    worker.hourly(book,"MU",[Candle(100,150,50,103,0)],0,True)
    assert state["position"] and not state["closed"]


def test_legacy_exit_unchanged():
    book,state,rows,bar=sample()
    state.update(setup=None,position=dict(side="LONG",entry=102,stop=99,target=108,opened=-H))
    worker.hourly(book,"MU",[Candle(102,110,101,109,0)],0,True)
    assert not state["position"] and state["closed"][0]["exit"]==108


def test_worker_roundtrip_uses_15m_and_keeps_marked_trade(tmp_path,monkeypatch):
    import asyncio
    book,state,rows,bar=sample()
    book.update(groups=dict(crypto=["MU"],stocks=[]),updated=1)
    state.update(detector_version=7,lines={},zones={})
    path=tmp_path/"paper.json"
    worker.save(path,book)
    hours=[Candle(100,105,98,102,i*H) for i in range(-100,1)]
    class Feed:
        async def _fetch_klines_window(self,symbol,interval,limit,end_time_ms):
            assert interval in ("1h","15m")
            return [c for c in (hours if interval=="1h" else rows) if c.time_ms<end_time_ms]
    monkeypatch.setattr(worker,"BOOK",path)
    monkeypatch.setattr(worker,"MarketDataService",Feed)
    monkeypatch.setattr(worker,"_HISTORY_CACHE",{})
    monkeypatch.setattr(worker,"time",lambda:2*Q/1000+60)
    monkeypatch.setenv("MARKET_HUB","0")
    asyncio.run(worker.tick())
    first=json.loads(path.read_text())
    assert first["states"]["MU"]["position"]["model"]=="A"
    asyncio.run(worker.tick())
    assert first==json.loads(path.read_text())
