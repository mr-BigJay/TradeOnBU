import pytest
from app.domain.candles import Candle
from app.services import trendline_v14 as v, trendline_v11 as entry
from app.services.trendline_structure import HOUR


def bar(i, close):
    return Candle(100, max(100,close), min(100,close), close, i*HOUR)


def zone(price=100):
    return dict(line=[[0,price],[HOUR,price]],confirmed=True,half_width=.5,atr=2)


@pytest.mark.parametrize("kind,side,sign",[("LOW","LONG",-1),("HIGH","SHORT",1)])
def test_opposing_break_requires_two_closes_and_clears_on_reclaim(kind,side,sign):
    state={"zones":{kind:zone()}}
    v.observe(state,bar(0,100),bar(1,100+sign))
    assert not v.blocked(state,side)
    state["zones"]={}
    v.observe(state,bar(1,100+sign),bar(2,100+sign))
    assert v.blocked(state,side)
    assert not v.blocked(state,"SHORT" if side=="LONG" else "LONG")
    v.update_context(state,bar(3,100-sign))
    assert not v.blocked(state,side)


def test_primary_and_break_buffer():
    p=dict(kind="HIGH",zone=zone())
    assert not v.valid_break(p,bar(1,100.6),None)
    assert not v.valid_break(p,bar(1,101),zone(102))
    assert v.valid_break(p,bar(1,101),zone())


def test_context_expires():
    state={"v14_breaks":{"LOW":dict(time=0,zone=zone())}}
    v.update_context(state,bar(48,99))
    assert not v.blocked(state,"LONG")


@pytest.mark.parametrize("sign",[1,-1])
def test_trigger_strictly_beyond_wick(sign,monkeypatch):
    def c(i,o,h,l,close):
        vals=[100+sign*x for x in (o,h,l,close)]
        return Candle(vals[0],max(vals),min(vals),vals[3],i*entry.STEP)
    setup=dict(engine=14,start=14*entry.STEP,expires=20*entry.STEP,
               side="LONG" if sign==1 else "SHORT",line=zone()["line"],
               zone=zone(),hourly_atr=4)
    rows=[c(i,0,1,-1,0) for i in range(14)]+[c(14,0,1,-1.2,.1)]
    monkeypatch.setattr(entry,"structural_exit",lambda *a:("triggered",None))
    for price in (.8,1,1.1):
        trade,_=entry.decision(setup,rows+[c(15,0,1.2,-.5,price)])
        assert bool(trade)==(price>1)


def test_v14_pivot_limit_elapsed_hours():
    from app.services.trendline_structure import valid_span
    bars = [bar(i, 100) for i in range(169)]
    for i, expected in ((11, False), (12, False), (47, False), (48, False), (60, False), (61, False), (96, False), (168, False)):
        assert valid_span(bars, 0, i, "v14") == expected
    assert valid_span(bars, 0, 168, "validated")
    assert valid_span(bars, 0, 168, True)
    assert not valid_span(bars[:24] + [bar(121, 100)], 0, 24, "v14")


def test_v14_quarter_hour_limit():
    from app.services.trendline_structure import valid_span
    bars = [Candle(100, 100, 100, 100, i * HOUR // 4) for i in range(290)]
    assert not valid_span(bars, 0, 47, "v14")
    assert valid_span(bars, 0, 48, "v14")
    assert valid_span(bars, 0, 144, "v14")
    assert not valid_span(bars, 0, 145, "v14")


def test_v14_migration_drops_stale_setup(monkeypatch):
    from app.services import trendline_breakout as worker
    monkeypatch.setattr(worker, "COMPACT", "v14")
    for hours in (11, 12, 24, 25, 36, 37, 60, 72):
        setup = dict(engine=14, swing={"price": 99}, zone=dict(angle=-35, line=[[0, 120], [hours*HOUR, 110]], span=hours*4, clusters=[dict(first=t,last=t) for t in (0,hours*HOUR)]))
        state = dict(compact="v14", pivot_cap_ms=96*HOUR, min_angle=30, max_angle=65, detector_version=worker.DETECTOR_VERSION,
                     setup=setup, v14_pending={"HIGH":{}}, v14_breaks={"LOW":{}})
        worker.migrate_detector(state, [Candle(100,100,100,100,i*HOUR//4) for i in range(290)])
        assert state["pivot_cap_ms"] == 36*HOUR
        assert bool(state["setup"]) == (12 <= hours <= 24)
        assert not state.get("v14_pending") and not state.get("v14_breaks")


@pytest.mark.parametrize("sign", [1,-1])
def test_hourly_swing_stop_and_reward_floor(sign):
    side = "LONG" if sign == 1 else "SHORT"
    def candle(i, edge):
        a,b = 100-sign*edge,100+sign
        return Candle(100,max(a,b),min(a,b),100,i*HOUR)
    rows = [candle(i,edge) for i,edge in enumerate([1,2,5,2,1])]
    assert v.breakout_swing(rows[:-1],side) is None
    swing = v.breakout_swing(rows,side)
    assert swing == dict(price=100-sign*5,time=2*HOUR)
    history = [candle(i+5,x) for i,x in enumerate([1,2,3,2,1])]
    lows = [sign*100-x for x in [1,2,3,2,1]]
    setup = dict(engine=14,side=side,start=5*HOUR,swing=swing,line=[],
                 zone={"half_width":.1},hourly_atr=4,barriers=[sign*100+5.7])
    def plan():
        return entry.structural_exit(setup,history,lows,sign,sign*100,1,sign*100)
    trade,_ = plan()
    assert trade["stop"] == pytest.approx(100-sign*5.6)
    assert trade["target"] == pytest.approx(100+sign*5.6)
    setup["barriers"] = [sign*100+5.6]
    assert plan()[0] is None
    setup["swing"] = None
    assert plan()[1]=="missing_hourly_swing"
    setup["swing"] = dict(price=100-sign*2)
    assert plan()[1]=="invalidated_swing"


@pytest.mark.parametrize("angle,expected", [(6,False),(10.23,False),(19.999,False),
                                            (20,False),(29.999,False),(30,True),(50,True),(64.55,True),(65,True),(65.01,False)])
def test_v14_angle_range(angle,expected):
    from app.services.trendline_structure import accepted_angle
    assert accepted_angle(angle,"v14") is expected
    assert accepted_angle(10.23,"validated")
    assert accepted_angle(15,False)
    assert not accepted_angle(51, "validated")


def test_v14_angle_upgrade(monkeypatch):
    from app.services import trendline_breakout as worker
    monkeypatch.setattr(worker, "COMPACT", "v14")
    for angle in (-10.23, 10.23, -20, 20, -30, 30, 65, -65, 66):
        setup = dict(engine=14, swing={"price":99}, zone=dict(
            angle=angle,line=[[0,120],[15*HOUR,110]],span=60, clusters=[dict(first=t,last=t) for t in (0,15*HOUR)]))
        state = dict(compact="v14", pivot_cap_ms=60*HOUR, detector_version=worker.DETECTOR_VERSION,
                     setup=setup, v14_pending={"HIGH":{}}, v14_breaks={"LOW":{}})
        worker.migrate_detector(state, [Candle(100,100,100,100,i*HOUR//4) for i in range(80)])
        assert bool(state["setup"]) == (30 <= abs(angle) <= 65)
        assert not state.get("v14_pending") and not state.get("v14_breaks")


def test_complete_hours_ignore_partial_edges():
    rows = [Candle(10+i, 12+i, 9+i, 11+i, i*HOUR//4) for i in range(1,11)]
    assert v.complete_hours(rows) == [Candle(14,19,13,18,HOUR)]
    assert not v.complete_hours(rows[:4]+rows[5:])


def test_v14_paper_fresh_start_and_restart(tmp_path):
    import os
    import subprocess
    import sys
    from pathlib import Path
    script = """
import asyncio, json
from app.services import trendline_breakout as w
from app.domain.candles import Candle
assert len(set(w.entry14.SYMBOLS)) == 60
assert (w.MARGIN,w.LEVERAGE,w.NOTIONAL)==(50,5,250)
assert w.BOOK.name == "paper-v14-72h.json"
w.BOOK.parent.mkdir(parents=True)
legacy = w.BOOK.with_name("paper-v1.json")
legacy.write_text('{"balance":123}')
w.entry14.SYMBOLS = ["BTCUSDT"]
step = 900000
w.time = lambda: (1300*step+5000)/1000
class Feed:
    async def _fetch_klines_window(self,symbol,interval,n,end_time_ms):
        assert interval=="15m"
        end = end_time_ms//step
        return [Candle(100,101,99,100,i*step) for i in range(end-n,end)]
w.MarketDataService = Feed
asyncio.run(w.tick())
b=json.loads(w.BOOK.read_text())
assert not b["errors"] and b["balance"]==1000
s=b["states"]["BTCUSDT"]
assert s["cursor"]==1299*step and not s["position"] and not s["closed"] and not s.get("setup")
b["balance"]=999
w.save(w.BOOK,b)
w._HISTORY_CACHE.clear()
asyncio.run(w.tick())
assert json.loads(w.BOOK.read_text())["balance"]==999
assert json.loads(legacy.read_text())["balance"]==123
"""
    subprocess.run([sys.executable, "-c", script], check=True,
                   cwd=Path(__file__).resolve().parents[1],
                   env=dict(os.environ, DATA_DIR=str(tmp_path), TRENDLINE_ENTRY_ENGINE="14", MARKET_HUB="0"))

@pytest.mark.parametrize("atr,bars", [(2,16),(2.49,16),(2.5,16),(2.99,16),(3,16),(5,16)])
def test_v14_independent_touches(atr, bars):
    from app.services.trendline_structure import independent_contact
    assert independent_contact(bars, bars*HOUR//4, atr, "v14")
    assert not independent_contact(bars-1, (bars-1)*HOUR//4, atr, "v14")
    assert not independent_contact(20, 5*HOUR, 1.99, "v14")
    assert independent_contact(4, HOUR, 3, False)


def test_v14_backup_and_migration(tmp_path, monkeypatch):
    import json
    from app.services import trendline_breakout as worker
    monkeypatch.setattr(worker, "COMPACT", "v14")
    path = tmp_path / "paper-v14-72h.json"
    state = dict(position={"entry":100}, closed=[{"net":5}], compact="v14",
                 pivot_cap_ms=72*HOUR, detector_version=worker.DETECTOR_VERSION,
                 min_angle=30, max_angle=65)
    book = dict(balance=1005,states={"BTC":state})
    worker.save(path,book)
    before = path.read_bytes()
    worker.backup_v14_before_migration(path,book)
    worker.migrate_detector(state, [Candle(100,100,100,100,i*HOUR//4) for i in range(80)])
    worker.save(path,book)
    worker.backup_v14_before_migration(path,book)
    assert path.with_name("paper-v14-before-14.2.json").read_bytes() == before
    assert state["position"] == {"entry":100} and state["closed"] == [{"net":5}]
    assert state["pivot_cap_ms"] == 36*HOUR
    assert json.loads(path.read_bytes())["balance"] == 1005


def test_v14_hub_stocks_and_retired_position(tmp_path, monkeypatch):
    import asyncio
    import json
    import httpx
    from app.services import trendline_breakout as w

    monkeypatch.setenv("MARKET_HUB", "1")
    monkeypatch.setattr(w, "V14_LIVE", True)
    monkeypatch.setattr(w, "ENTRY_ENGINE", 14)
    monkeypatch.setattr(w, "BOOK", tmp_path / "paper.json")
    monkeypatch.setattr(w, "_HISTORY_CACHE", {})
    monkeypatch.setattr(w, "migrate_detector", lambda *args: None)
    crypto = v.SYMBOLS[:30]
    stocks = ["AAPLUSDT", "SPYUSDT"] + [f"S{i}USDT" for i in range(28)]
    rows = [dict(symbol=s, group=g) for g, items in
            (("other", crypto), ("stocks", stocks)) for s in items]
    client = httpx.AsyncClient
    def handler(request):
        assert request.url.path == "/universe"
        return httpx.Response(200, json=dict(markets=rows, stamp=123))
    monkeypatch.setattr(w.httpx, "AsyncClient", lambda **kw:
                        client(transport=httpx.MockTransport(handler), **kw))
    step = w.SCAN_STEP
    monkeypatch.setattr(w, "time", lambda: 4000*step/1000)
    seen = set()
    class Feed:
        async def _fetch_klines_window(self, symbol, interval, n, end_time_ms):
            seen.add(symbol)
            end = end_time_ms // step
            return [Candle(100,101,99,100,i*step) for i in range(end-n,end)]
    monkeypatch.setattr(w, "MarketDataService", Feed)
    retired = v.SYMBOLS[-1]
    old = dict(position={"entry":100}, closed=[{"net":5}],cursor=3999*step)
    w.save(w.BOOK,dict(groups=dict(crypto=v.SYMBOLS,stocks=[]), balance=987,
                       pivot_cap_ms=w.V14_MAX_SPAN, states={retired:old}))
    for _ in range(2):
        asyncio.run(w.tick())
        b = json.loads(w.BOOK.read_text())
        assert not b["errors"] and b["balance"] == 987
        assert b["groups"] == dict(crypto=crypto,stocks=stocks)
        assert seen == set(crypto+stocks+[retired])
        assert b["states"][retired]["position"] == old["position"]
        assert b["states"][retired]["closed"] == old["closed"]
        rows.pop()  # A partial snapshot must not replace the good list.
        seen.clear()


def test_v14_sessions_require_actual_bars_and_elapsed_time():
    from app.services.trendline_structure import valid_span
    rows = [Candle(1,1,1,1,i*HOUR//4 + (12*HOUR if i>20 else 0)) for i in range(49)]
    assert not valid_span(rows,0,47,"v14")
    assert valid_span(rows,0,48,"v14")
    assert not valid_span([Candle(1,1,1,1,i*HOUR//6) for i in range(49)],0,48,"v14")


def test_v14_structure_history_blocks_reanchoring():
    from app.services.trendline_structure import distinct_breaks
    def event(t, p2, kind="HIGH", score=80):
        return dict(time=t,zone=dict(line=[[1,110],[p2,100]],kind=kind,score=score))
    first = event(100,70)
    other = event(101,65,"LOW")
    fresh = event(130,105)
    assert distinct_breaks([first,event(100,80,score=70),event(101,95),
                            other,event(120,100),fresh]) == [first,other,fresh]


def test_v14_wait_lock_and_fresh_pivot_after_restart(monkeypatch):
    from app.services import trendline_structure as st
    from app.services import trendline_breakout as w
    import json
    monkeypatch.setattr(w,"COMPACT","v14")
    rows = [Candle(100,102,98,100,i*HOUR//4) for i in range(110)]
    monkeypatch.setattr(st,"pivot_radii",lambda *args:{15:4,65:4,90:4})
    monkeypatch.setattr(st,"body_edge",lambda c,k:
                        (1 if k=="HIGH" else -1)*(100-c.time_ms/HOUR))
    calls = []
    def evaluate(bars,atr,kind,a,b,*args):
        calls.append((kind,b))
    monkeypatch.setattr(st,"_evaluate",evaluate)
    state = dict(setup=dict(zone=dict(kind="HIGH")), v14_broken_at={"HIGH":rows[65].time_ms})
    w.refresh_zones(state,rows)
    assert calls and all(k=="LOW" for k,b in calls)
    state = json.loads(json.dumps(state))
    state["setup"] = None
    calls.clear()
    w.refresh_zones(state, rows)
    assert ("HIGH",90) in calls and ("HIGH",65) not in calls
    assert ("LOW",65) in calls


def test_v14_freeze_on_break_and_record_once(monkeypatch):
    from app.services import trendline_breakout as w
    monkeypatch.setattr(w, "ENTRY_ENGINE", 14)
    monkeypatch.setattr(w, "V14_LIVE", True)
    monkeypatch.setattr(w, "COMPACT", "v14")
    monkeypatch.setattr(w, "SCAN_STEP", HOUR//4)
    bars = [Candle(99,100,98,99,i*HOUR//4) for i in range(100)]
    bars.extend(Candle(99,104,98,103,i*HOUR//4) for i in range(100,103))
    z = dict(zone(),kind="HIGH",score=88,clusters=[],line=[[0,101],[12*HOUR,100]])
    state = dict(position=None,setup=None,lines={},closed=[],zones={"HIGH":z,"LOW":None},
                 structural_watch=[z],cursor=bars[99].time_ms)
    book = dict(balance=1000,states={"TEST":state})
    w.hourly(book,"TEST",bars,100,True)
    assert state["setup"]["line"] == z["line"] and state["zones"]["HIGH"] is None
    for i in [101,102]:
        w.hourly(book,"TEST",bars,i,True)
    assert state["setup"]["line"] == z["line"]
    assert state["v14_broken_at"]["HIGH"] == bars[101].time_ms
    assert len(state["structural_breaks"]) == 1


@pytest.mark.parametrize("kind,sign", [("HIGH",1),("LOW",-1)])
def test_v14_groups_nearby_reactions_even_after_strong_move(kind,sign):
    from app.services.trendline_structure import best_zones
    bars = []
    for i in range(145):
        distance = min(abs(i-j) for j in (20, 32, 113, 125))
        price = 100 - sign*(.035*i + min(4, distance*.8))
        bars.append(Candle(price, price+.5, price-.5, price, i*HOUR//4))
    z = best_zones(bars,compact="v14")[kind]
    assert z["confirmed"] and len(z["clusters"]) == 2
    assert all(c["raw"] >= 2 for c in z["clusters"])


@pytest.mark.parametrize("gaps,expected", [
    ([80,65,90,75],True), ([50,70,45,60],True), ([200,50],False),
    ([120,15,18],False), ([96,48,96],True), ([96,47],False),
    ([16,32],True), ([16,33],False), ([97],False), ([15],False),
])
def test_v142_contact_spacing(gaps, expected):
    from itertools import accumulate
    from app.services.trendline_structure import v14_spacing
    clusters = [dict(first=i) for i in accumulate(gaps, initial=0)]
    assert v14_spacing(clusters, [i*HOUR//4 for i in range(sum(gaps)+1)]) == expected
