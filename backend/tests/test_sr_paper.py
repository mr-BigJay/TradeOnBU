import json
import pytest
from app.services.sr_paper import HOUR, update


TARGETS = [dict(kind="support", low=87, high=88, state="Fresh"),
           dict(kind="resistance", low=112, high=113, state="Fresh")]


def example(sign):
    def bar(i,o,h,l,c):
        if sign==-1:
            o,h,l,c=200-o,200-l,200-h,200-c
        return [i*HOUR,o,h,l,c]
    bars=[bar(i,103,104,102,103) for i in range(35)]
    bars[24]=bar(24,101,102,99,101)
    z=dict(kind="support" if sign==1 else "resistance",low=99,high=101,
           first=24*HOUR,state="Fresh",retests=0)
    return bar,bars,update({},bars,[z],TARGETS)


@pytest.mark.parametrize("sign",[1,-1])
def test_bounce_and_same_bar_sl_first(sign):
    bar,bars,state=example(sign)
    assert not state.get("position")
    bars.append(bar(35,102,104,100,103))
    state=update(state,bars,[])
    assert state["position"]["side"]==("LONG" if sign==1 else "SHORT")
    assert update(json.loads(json.dumps(state)),bars,[])==state
    bars.append(bar(36,103,120,80,103))
    state=update(state,bars,[])
    assert state["closed"][0]["result"]==-1
    assert state["position"] is None


@pytest.mark.parametrize("sign",[1,-1])
def test_consumed_break_and_retest(sign):
    bar,bars,state=example(sign)
    state["watch"][0].update(state="Consumed",tests=3)
    bars.append(bar(35,103,104,97,98))
    state=update(state,bars,[],TARGETS)
    assert state["waiting"] and not state.get("position")
    assert not state["watch"]
    bars.append(bar(36,98,100,96,97))
    state=update(state,bars,[])
    assert state["position"]["side"]==("SHORT" if sign==1 else "LONG")
    assert state["position"]["mode"]=="retest"
    bars.append(bar(37,97,98,80,92))
    assert update(state,bars,[])["closed"][0]["result"]==2


def test_consumed_no_bounce_and_no_future_zone():
    bar,bars,state=example(1)
    state["watch"][0].update(state="Consumed",tests=3)
    bars.append(bar(35,102,104,100,103))
    assert not update(state,bars,[]).get("position")
    assert not update({},bars,[]).get("position")


def test_retest_expires():
    bar,bars,state=example(1)
    bars.append(bar(35,103,104,97,98))
    state=update(state,bars,[],TARGETS)
    for i in range(36,42):
        bars.append(bar(i,98,98,96,97))
        state=update(state,bars,[])
    bars.append(bar(42,98,100,96,97))
    state=update(state,bars,[])
    assert not state["waiting"] and not state.get("position")


def test_scan_restart_error_and_dashboard(tmp_path,monkeypatch):
    from app.services import sr_scanner as scanner
    from app.routes import sr
    path=tmp_path/"snapshot.json"
    monkeypatch.setattr(scanner,"BOOK",path)
    monkeypatch.setattr(sr,"BOOK",path)
    monkeypatch.setenv("MARKET_HUB","0")
    monkeypatch.setattr(scanner,"get",lambda *args: [])
    monkeypatch.setattr(scanner,"universe",lambda *args: [dict(symbol="BTCUSDT")])
    bar,bars,_=example(1)
    monkeypatch.setattr(scanner,"history",lambda *args: bars[:-3] if args[2]=="4h" else bars[:])
    monkeypatch.setattr(scanner,"detect",lambda *args: TARGETS if args[1]=="4h" else [dict(first=24*HOUR,kind="support",low=99,high=101,state="Fresh",retests=0)])
    scanner.scan(None)
    assert sr.snapshot("BTCUSDT","1h")["paper"]==[]
    bars.append(bar(35,102,104,100,103))
    scanner.scan(None)
    scanner.scan(None)
    trade,=sr.snapshot("BTCUSDT","1h")["paper"]
    assert trade["status"]=="open" and trade["side"]=="LONG"
    def missing(*args):
        raise ValueError("unavailable")
    monkeypatch.setattr(scanner,"history",missing)
    scanner.scan(None)
    trade,=sr.snapshot("BTCUSDT","1h")["paper"]
    assert trade["status"]=="open" and trade["error"]=="unavailable"
