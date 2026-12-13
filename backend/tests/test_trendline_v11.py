import pytest
from app.domain.candles import Candle
from app.services import trendline_v11 as v, trendline_breakout as w
from app.routes.trendline import estimated_net


def setup_rows():
    rows = [Candle(100,101,99,100,i*v.STEP) for i in range(14)]
    rows += [Candle(100,100.5,98.8,100,14*v.STEP),
             Candle(100,101,99.5,100.8,15*v.STEP)]
    setup = dict(side="LONG",start=14*v.STEP,expires=20*v.STEP,barriers=[],
                 line=[[0,102],[14*v.STEP,99]],zone={"half_width":.1},hourly_atr=4)
    return setup, rows


def test_retest_and_obstacle():
    setup,rows=setup_rows()
    assert v.decision(setup,rows[:-1])==(None,None)
    p,_=v.decision(setup,rows)
    assert p["anchor"]==98.8 and p["stop"]<98.8 and p["entry"]==100.8
    setup["barriers"]=[102]
    assert v.decision(setup,rows)==(None,"blocked")
    setup["barriers"]=[105.5]
    assert v.decision(setup,rows)[0]["target"]<105.5
    setup["hourly_atr"]=1
    assert v.decision(setup,rows)==(None,None)


@pytest.mark.parametrize("sign",[1,-1])
def test_half_exit_and_costs(sign):
    p=dict(side="LONG" if sign==1 else "SHORT",entry=100,engine=11,next_bar=0,
           stop=100-sign*2,tp1=100+sign*2,target=100+sign*4)
    state=dict(position=p,closed=[])
    book=dict(states={"X":state},balance=1000-w.NOTIONAL*w.COST)
    rows=[Candle(100,103 if sign==1 else 101,99 if sign==1 else 97,100+sign,0),
          Candle(100,101,99,100,v.STEP)]
    w.quarter(book,"X",rows,0,True,partial=True)
    assert p["stop"]!=100
    w.quarter(book,"X",rows,0,True)
    assert p["stop"]==100 and w.account(book)["reserved"]==w.MARGIN/2
    expected=w.NOTIONAL*(.01-w.COST*(2+.01*sign))
    assert estimated_net(p,100)==pytest.approx(expected)
    w.quarter(book,"X",rows,1,True)
    assert state["closed"][0]["net"]==pytest.approx(expected)
    assert book["balance"]==pytest.approx(1000+expected)


def test_one_confirmed_hour(monkeypatch):
    monkeypatch.setattr(w,"ENTRY_ENGINE",11)
    bars=[Candle(100,101,99,100,i*v.HOUR) for i in range(16)]
    bars.append(Candle(100,103,100,102,16*v.HOUR))
    z=dict(line=[[0,105],[15*v.HOUR,101]],half_width=.1,confirmed=True)
    st=dict(cursor=bars[-2].time_ms,position=None,closed=[],lines={},zones={"HIGH":z})
    w.hourly(dict(states={"X":st}),"X",bars,16,True)
    assert st["setup"]["engine"]==11 and st["setup"]["start"]==17*v.HOUR
