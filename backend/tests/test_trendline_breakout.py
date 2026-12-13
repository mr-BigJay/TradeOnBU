from math import sin, pi
from app.domain.candles import Candle
from app.services.trendline_breakout import HOUR, advance, candidate, migrate_detector
from app.services.trendline_structure import best_zones, outside, LOOKBACK, MIN_SPAN


def structural_bars(kind="HIGH"):
    # Two long-spaced clusters (75 bars), with multiple nearby touches.
    # Price is always inside the structural side of the zone.
    result = []
    for i in range(125):
        level = 100 - .06*i if kind == "HIGH" else 100 + .06*i
        distance = min(abs(i-j) for j in (20, 23, 95, 98))
        offset = min(3.0, distance*.35)
        edge = level-offset if kind == "HIGH" else level+offset
        if kind == "HIGH":
            result.append(Candle(edge-.5,edge,edge-1,edge-.5,i*HOUR))
        else:
            result.append(Candle(edge+.5,edge+1,edge,edge+.5,i*HOUR))
    return result


def test_structural_zones_both_directions_and_clusters():
    for kind in ("HIGH", "LOW"):
        bars = structural_bars(kind)
        zone = best_zones(bars)[kind]
        assert zone is not None
        assert zone["confirmed"]
        assert zone["span"] >= MIN_SPAN
        assert 15 <= abs(zone["angle"]) <= 50
        assert len(zone["clusters"]) == 2
        assert all(c["raw"] >= 2 for c in zone["clusters"])
        assert abs(zone["half_width"]/zone["atr"]-.15) < 1e-9
        assert zone["score"] >= 70


def test_nearby_pivots_alone_do_not_form_structural_line():
    highs = [12, 13, 20, 13, 12, 13, 18, 12, 13]
    bars = [Candle(10,h,8,11,i*HOUR) for i,h in enumerate(highs)]
    assert candidate(bars, "HIGH") is None


def test_scale_invariance():
    bars = structural_bars()
    scaled = [Candle(b.open*100,b.high*100,b.low*100,b.close*100,b.time_ms) for b in bars]
    first, second = best_zones(bars)["HIGH"], best_zones(scaled)["HIGH"]
    assert first["line"][0][0] == second["line"][0][0]
    assert first["angle"] == second["angle"]
    assert abs(second["half_width"]/first["half_width"]-100) < 1e-8


def test_breakout_requires_two_closed_candles_and_keeps_original_entry(monkeypatch):
    from app.services import trendline_breakout as worker
    zone = dict(line=[[0,20],[30*HOUR,18]],half_width=.25,confirmed=True)
    state = {"position":None,"lines":{},"closed":[],"zones":{"HIGH":zone,"LOW":None}}
    monkeypatch.setattr(worker,"best_zones",lambda bars,*args:{"HIGH":None,"LOW":None})
    history = [Candle(17,18,16,17,i*HOUR) for i in range(31)]
    wick = Candle(17,20,16,17,31*HOUR)
    advance(state,history,wick)
    assert not state.get("setup") and not state.get("breakout_probe")
    history.append(wick)
    state["zones"]["HIGH"] = zone
    one = Candle(17,19,16,18.5,32*HOUR)
    advance(state,history,one,scan=False)
    assert not state.get("breakout_probe")  # forming candle cannot confirm
    advance(state,history,one)
    assert not state.get("setup") and state.get("breakout_probe")
    history.append(one)
    two = Candle(18.5,19,18,18.7,33*HOUR)
    advance(state,history,two)
    assert state["setup"]["zone"] == zone
    assert state["chart_breakouts"] == [dict(time=two.time_ms, first_close=one.time_ms, side="LONG", zone=zone)]
    history.append(two)
    for i,(high,low,close) in enumerate([(21,17,20),(20,16,18),(19,15,17),
                                         (21,16,20),(22,18,21)],34):
        c = Candle(close,high,low,close,i*HOUR)
        advance(state,history,c)
        history.append(c)
    assert state["position"]["entry"] == 21
    assert state["position"]["stop"] == 15*.9999


def test_legacy_state_migration_preserves_trades():
    state = dict(position=None,closed=[{"net":5}],setup={"peak":100},lines={"HIGH":[]},cursor=123)
    migrate_detector(state,structural_bars())
    assert state["setup"] is None
    assert state["closed"] == [{"net":5}]
    assert state["cursor"] == 123 and state["detector_version"] == 10.1
    assert state["zones"]["HIGH"]
    pos = {"entry":100}
    state = dict(position=pos,closed=[],lines={})
    migrate_detector(state,structural_bars())
    assert state["position"] is pos


def test_ranked_universe_excludes_stables_unlisted_and_duplicate_symbols():
    from app.services.trendline_breakout import select_symbols
    ranked = [dict(id="usd", symbol="usd"), dict(id="missing",symbol="other")]
    ranked += [dict(id=str(n),symbol=str(n)) for n in range(32)]
    ranked.insert(4, ranked[2])
    contracts = {"USDUSDT"} | {str(n)+"USDT" for n in range(32)}
    assert select_symbols(ranked, {"usd"}, contracts) == [str(n)+"USDT" for n in range(30)]


def test_shared_margin_and_idempotent_live_fill():
    from app.services.trendline_breakout import process, account
    bars = [Candle(100, 101, 99, 100, i*HOUR) for i in range(7)]
    bars[-1] = Candle(100, 102, 99, 101, 6*HOUR)
    book = dict(balance=1000., states={})
    for i in range(45):
        symbol = str(i)
        state = dict(cursor=5*HOUR, lines={}, position=None, closed=[], mark=101,
                     setup=dict(peak=101, low=95, broken=0, line=[]))
        book["states"][symbol] = state
        process(book,symbol,bars,6,True,partial=True)
        process(book,symbol,bars,6,True,partial=True)
    stats = account(book)
    assert stats["positions"] == 39 and stats["reserved"] == 975
    assert all(not state["closed"] for state in book["states"].values())
    bars[-1] = Candle(100, 120, 99, 116, 6*HOUR)
    process(book,"0",bars,6,True,partial=True)
    assert len(book["states"]["0"]["closed"]) == 1
    assert account(book)["reserved"] == 950


def long_window_bars(second, size, first=20):
    bars = []
    for i in range(size):
        level = 200 - .06*i
        distance = min(abs(i-first), abs(i-second))
        edge = level-min(3.0, distance*.35)
        bars.append(Candle(edge-.5,edge,edge-1,edge-.5,i*HOUR))
    return bars


def test_minimum_anchor_span_45_boundary():
    assert MIN_SPAN == 45
    assert best_zones(long_window_bars(64,100))["HIGH"] is None
    zone = best_zones(long_window_bars(65,100))["HIGH"]
    assert zone and zone["span"] == 45


def test_30_day_window_excludes_older_anchor():
    assert LOOKBACK == 720
    bars = long_window_bars(1100,1250,first=100)
    assert best_zones(bars)["HIGH"] is None
    bars = long_window_bars(1100,1250,first=950)
    zone = best_zones(bars)["HIGH"]
    assert zone and zone["span"] == 150
    assert zone["line"][0][0] == 950*HOUR


def test_v2_upgrade_revalidates_saved_pending_entries():
    bars = structural_bars()
    for span in (44,45):
        setup = {"zone":{"span":span,"line":[[20*HOUR,100],[(20+span)*HOUR,95]]}, "peak":100}
        state = dict(detector_version=2,position=None,closed=[{"net":5}],
                     setup=setup,breakout_probe={"old":True},lines={},cursor=123)
        migrate_detector(state,bars)
        assert state["detector_version"] == 10.1
        assert state["setup"] == (setup if span >= MIN_SPAN else None)
        assert "breakout_probe" not in state
        assert state["closed"] == [{"net":5}] and state["cursor"] == 123


def test_pagination_budget_covers_extended_window():
    from app.services.trendline_breakout import HISTORY_CAP, MAX_HISTORY_PAGES
    assert HISTORY_CAP >= LOOKBACK + 176
    assert 175 + MAX_HISTORY_PAGES * 200 >= HISTORY_CAP + 1


def test_v21_upgrade_drops_out_of_window_pending_anchor():
    bars = long_window_bars(1100,1250,first=950)
    for first,keep in ((100,False),(600,False),(950,True)):
        setup = dict(zone=dict(span=1100-first,line=[[first*HOUR,180],[1100*HOUR,134]]))
        state = dict(detector_version=3,position=None,closed=[{"net":5}],
                     setup=setup,breakout_probe={"old":True},lines={},cursor=bars[-1].time_ms)
        migrate_detector(state,bars)
        assert state["detector_version"] == 10.1
        assert state["history_bars"] == 720
        assert state["setup"] == (setup if keep else None)
        assert state["closed"] == [{"net":5}]
        assert "breakout_probe" not in state


def test_short_breakdown_mirrors_long_and_requires_two_closed_candles(monkeypatch):
    from app.services import trendline_breakout as worker
    # Reflect the existing LONG fixture around price 40.
    zone = dict(line=[[0,20],[30*HOUR,22]],half_width=.25,confirmed=True)
    state = {"position":None,"lines":{},"closed":[],"zones":{"HIGH":None,"LOW":zone}}
    monkeypatch.setattr(worker,"best_zones",lambda bars,*args:{"HIGH":None,"LOW":None})
    def mirror(o,h,l,c,i):
        return Candle(40-o,40-l,40-h,40-c,i*HOUR)
    history = [mirror(17,18,16,17,i) for i in range(31)]
    wick = mirror(17,20,16,17,31)
    advance(state,history,wick)
    assert not state.get("breakout_probe")
    history.append(wick)
    state["zones"]["LOW"] = zone
    one = mirror(17,19,16,18.5,32)
    advance(state,history,one,scan=False)
    assert not state.get("breakout_probe")
    advance(state,history,one)
    assert state["breakout_probe"]["kind"] == "LOW"
    assert not state.get("setup")
    history.append(one)
    two = mirror(18.5,19,18,18.7,33)
    advance(state,history,two)
    assert state["setup"]["side"] == "SHORT"
    assert state["chart_breakouts"] == [dict(time=two.time_ms, first_close=one.time_ms, side="SHORT", zone=zone)]
    history.append(two)
    for i,(high,low,close) in enumerate([(21,17,20),(20,16,18),(19,15,17),
                                         (21,16,20),(22,18,21)],34):
        bar = mirror(close,high,low,close,i)
        advance(state,history,bar)
        history.append(bar)
    p = state["position"]
    assert p["side"] == "SHORT" and p["entry"] == 19
    assert p["stop"] == 25*1.0001
    assert p["target"] == p["entry"]-2*(p["stop"]-p["entry"])


def test_short_exit_stop_priority_and_accounting():
    from app.services.trendline_breakout import account, settle, NOTIONAL, COST
    import pytest
    pos = dict(side="SHORT", entry=100, stop=110, target=80, opened=0)
    state = dict(position=pos,mark=90,closed=[],lines={})
    book = dict(balance=1000-NOTIONAL*COST,states={"BTC":state})
    assert account(book)["floating"] == pytest.approx(12.5)
    state["mark"] = 110
    assert account(book)["floating"] == pytest.approx(-12.5)
    advance(state,[],Candle(100,109,79,81,HOUR),scan=False)
    trade = state["closed"][-1]
    assert trade["exit"] == 80 and trade["reason"] == "TP"
    settle(book,trade)
    assert trade["net"] == pytest.approx(125*(.2-COST*1.8))
    assert book["balance"] == pytest.approx(1000+trade["net"])
    state["position"] = pos
    advance(state,[],Candle(112,114,79,100,2*HOUR),scan=False)
    trade = state["closed"][-1]
    assert trade["reason"] == "SL" and trade["exit"] == 112
    settle(book,trade)
    assert trade["net"] == pytest.approx(125*(-.12-COST*2.12))


def test_short_live_fill_is_idempotent_and_reserves_margin():
    from app.services.trendline_breakout import process, account, COST, NOTIONAL
    import pytest
    bars = [Candle(100,101,99,100,i*HOUR) for i in range(7)]
    bars[-1] = Candle(100,101,98,99,6*HOUR)
    state = dict(cursor=5*HOUR,lines={},position=None,closed=[],mark=99,
                 setup=dict(side="SHORT",trough=99,high=105,broken=0,line=[]))
    book = dict(balance=1000.,states={"BTC":state})
    process(book,"BTC",bars,6,True,partial=True)
    process(book,"BTC",bars,6,True,partial=True)
    assert state["position"]["side"] == "SHORT"
    assert account(book)["reserved"] == 25
    assert book["balance"] == pytest.approx(1000-NOTIONAL*COST)
    bars[-1] = Candle(100,101,85,86,6*HOUR)
    process(book,"BTC",bars,6,True,partial=True)
    process(book,"BTC",bars,6,True,partial=True)
    assert len(state["closed"]) == 1 and state["closed"][0]["net"] > 0
    assert account(book)["reserved"] == 0


def test_short_setup_rejects_nonpositive_target():
    state = dict(position=None,closed=[],lines={},
                 setup=dict(side="SHORT",trough=10,high=20,broken=0,line=[]))
    advance(state,[],Candle(9,10,8,9,HOUR),scan=False)
    assert state["position"] is None and not state["closed"]
    assert state["setup"] is None


def test_market_row_reports_short_trigger():
    from app.routes.trendline import market_row
    row = market_row("BTC",dict(prices=[[0,100]],setup=dict(side="SHORT",trough=99)),
                     "crypto",None)
    assert row["stage"] == "armed" and row["side"] == "SHORT"


def test_spacing_score_never_penalizes_long_valid_spans():
    from app.services.trendline_structure import spacing_score
    assert spacing_score(45) == 18
    assert spacing_score(50) == 20
    assert all(spacing_score(n) == 20 for n in (55, 120, 121, 165, 240, 500, 719))
    assert all(spacing_score(n) <= spacing_score(n+1) for n in range(45,719))


def test_long_collinear_structure_preserves_earliest_valid_anchor():
    # Synthetic PAXG-like geometry: first two touches 55 bars apart;
    # all three belong to the same well-respected structural line.
    anchors = (20, 75, 185)
    for kind in ("LOW", "HIGH"):
        bars = []
        for i in range(215):
            level = 100 + (.06*i if kind == "LOW" else -.06*i)
            offset = min(3.0, min(abs(i-j) for j in anchors)*.35)
            if kind == "LOW":
                low = level+offset
                bars.append(Candle(low+.5,low+1,low,low+.5,i*HOUR))
            else:
                high = level-offset
                bars.append(Candle(high-.5,high,high-1,high-.5,i*HOUR))
        zone = best_zones(bars)[kind]
        assert zone and zone["confirmed"]
        assert zone["line"][0][0] == anchors[0]*HOUR
        assert zone["line"][1][0] == anchors[-1]*HOUR
        assert zone["span"] == 165
        assert len(zone["clusters"]) == 3


def test_normalized_angle_range_15_to_50_both_directions():
    from math import radians, tan
    from app.services.trendline_structure import _evaluate, MIN_ANGLE, MAX_ANGLE
    from itertools import accumulate
    assert (MIN_ANGLE, MAX_ANGLE) == (15, 50)
    # Isolate the normalized-angle filter with a constant ATR and precise
    # synthetic touches, including the TSM diagnostic angle (47.76).
    for kind in ("HIGH", "LOW"):
        sign = 1 if kind == "HIGH" else -1
        for angle, accepted in ((14.9,False),(15.1,True),(45,True),
                                (47.76,True),(49.99,True),(50.01,False)):
            slope = -tan(radians(angle))/10
            bars, edge, opposite, closes = [], [], [], []
            for i in range(150):
                level = sign*200+slope*i
                delta = min(3.0, min(abs(i-j) for j in (20, 100))*.35)
                e = level-delta
                op = e-1.0
                cl = e-.5
                edge.append(e)
                opposite.append(op)
                closes.append(cl)
                h,l = (e,op) if sign == 1 else (-op,-e)
                bars.append(Candle(sign*cl,h,l,sign*cl,i*HOUR))
            atr = [1.0]*len(bars)
            prefix = [0.0]+list(accumulate(atr))
            zone = _evaluate(bars,atr,kind,20,100,edge,opposite,closes,prefix)
            assert (zone is not None) == accepted, (kind,angle,zone)
            if accepted:
                assert abs(abs(zone["angle"])-angle) <= .01
                assert zone["confirmed"]


def test_chart_history_is_display_only_and_expires(monkeypatch):
    from app.services import trendline_breakout as worker
    from app.services.trendline_structure import DISPLAY_BARS
    assert DISPLAY_BARS == LOOKBACK == 720
    monkeypatch.setattr(worker,"best_zones",lambda bars,*args:{"HIGH":None,"LOW":None})
    old = dict(time=HOUR, first_close=0, side="LONG", zone={})
    state = dict(position=None,closed=[],lines={},zones={"HIGH":None,"LOW":None},
                 chart_breakouts=[old])
    advance(state,[],Candle(100,101,99,100,50*HOUR))
    assert state["chart_breakouts"] == []
    assert state["position"] is None and state["closed"] == []
    assert state.get("setup") is None


def test_chart_backfill_is_read_only_bounded_and_independent(tmp_path, monkeypatch):
    import asyncio
    import json
    from app.routes import trendline as route
    from app.services.trendline_breakout import HISTORY_CAP
    from app.services.trendline_structure import DISPLAY_BARS
    assert LOOKBACK == DISPLAY_BARS == 720
    assert HISTORY_CAP == LOOKBACK + 14*24 + 2
    assert route.CHART_HISTORY_BARS == 2160
    book = tmp_path / "paper.json"
    original = json.dumps({"states":{"BTCUSDT":{"candles":[[i*HOUR,100,101,99,100]
        for i in range(2281,3001)],"position":{"entry":100}}}})
    book.write_text(original)
    monkeypatch.setattr(route,"BOOK",book)
    calls = []
    class FakeMarket:
        async def _fetch_klines_window(self,symbol,interval,limit,end_time_ms):
            calls.append((symbol,interval,limit,end_time_ms))
            return [Candle(100,101,99,100,i*HOUR) for i in range(end_time_ms//HOUR-199,end_time_ms//HOUR+1)]
    monkeypatch.setattr(route,"MarketDataService",FakeMarket)
    result = asyncio.run(route.chart_history("BTCUSDT",2281*HOUR))
    assert calls == [("BTCUSDT","1h",200,2281*HOUR)]
    assert len(result["candles"]) == 199
    assert result["candles"][-1][0] == 2280*HOUR
    assert result["has_more"]
    result = asyncio.run(route.chart_history("BTCUSDT",850*HOUR))
    assert result["candles"][0][0] == 841*HOUR
    assert result["candles"][-1][0] == 849*HOUR
    assert not result["has_more"]
    assert asyncio.run(route.chart_history("UNKNOWN",2281*HOUR))["candles"] == []
    assert asyncio.run(route.chart_history("BTCUSDT",840*HOUR))["candles"] == []
    assert len(calls) == 2
    assert book.read_text() == original


def test_read_only_live_trade_journal_and_full_history(tmp_path, monkeypatch):
    import asyncio
    import json
    from app.routes import trendline as route
    from app.services.trendline_breakout import settle, NOTIONAL, COST
    from pytest import approx
    book = tmp_path / "paper.json"
    closed = [dict(opened=i*HOUR, ended=(i+1)*HOUR, entry=100, exit=101,
                   side="LONG", net=i/10) for i in range(35)]
    position = dict(opened=40*HOUR,entry=100,side="SHORT",stop=110,target=80)
    original = json.dumps({"states":{"BTCUSDT":{"position":position,"closed":closed[::2]+closed[1::2]},
                                      "ETHUSDT":{"position":None,"closed":[]}}})
    book.write_text(original)
    monkeypatch.setattr(route,"BOOK",book)
    calls = []
    class FakeMarket:
        async def fetch_ticker(self,symbol):
            calls.append(symbol)
            return 95, None
    monkeypatch.setattr(route,"MarketDataService",FakeMarket)
    for side in ("LONG", "SHORT"):
        for price in (95,100,105):
            trade = dict(entry=100, exit=price, side=side)
            settle({"balance":1000},trade)
            assert route.estimated_net(trade,price) == approx(trade["net"])
    assert route.estimated_net(position,100) == approx(-2*NOTIONAL*COST)
    assert route.estimated_net(position,float("nan")) is None
    for page,expected in [(1,list(range(34,24,-1))),(2,list(range(24,14,-1))),
                          (3,list(range(14,4,-1))),(4,list(range(4,-1,-1)))]:
        result = asyncio.run(route.trade_history("BTCUSDT",page))
        assert result["total"] == 35 and result["pages"] == 4 and result["page"] == page
        assert [t["opened"]//HOUR for t in result["closed"]] == expected
        assert result["position"]["net"] == approx(6.25-NOTIONAL*COST*1.95)
        assert result["position"]["quote_price"] == 95
        assert result["position"]["quote_status"] == "live"
    assert asyncio.run(route.trade_history("BTCUSDT",999))["page"] == 4
    assert asyncio.run(route.trade_history("ETHUSDT",1))["position"] is None
    assert asyncio.run(route.trade_history("UNKNOWN",1))["total"] == 0
    assert calls == ["BTCUSDT"]*5
    class FailedMarket:
        async def fetch_ticker(self,symbol):
            raise RuntimeError("offline")
    monkeypatch.setattr(route,"MarketDataService",FailedMarket)
    result = asyncio.run(route.trade_history("BTCUSDT",1))
    assert result["position"]["net"] is None
    assert result["position"]["quote_status"] == "unavailable"
    assert len(result["closed"]) == 10
    assert book.read_text() == original


def test_quality_detector_later_contacts_and_score():
    from app.services import trendline_structure as s
    from itertools import accumulate
    for kind in ("HIGH","LOW"):
        bars=[]
        for i in range(160):
            level=200+(.06*i if kind=="LOW" else -.06*i)
            d=min(3.,.35*min(abs(i-j) for j in (20,75,100,125)))
            if kind=="LOW":
                low=level+d
                bars.append(Candle(low+.5,low+1,low,low+.5,i*HOUR))
            else:
                high=level-d
                bars.append(Candle(high-.5,high,high-1,high-.5,i*HOUR))
        atr=s.atr_series(bars)
        sign=1 if kind=="HIGH" else -1
        edge=[sign*s.body_edge(b,kind) for b in bars]
        opposite=[sign*(b.low if sign==1 else b.high) for b in bars]
        zone=s._evaluate(bars,atr,kind,20,75,edge,opposite,[sign*b.close for b in bars],
                         [0.]+list(accumulate(atr)),s.pivot_radii(bars,atr,kind))
        assert zone and zone["confirmed"]
        assert [c["first"]//HOUR for c in zone["clusters"]]==[20,75,100,125]
        assert zone["lifespan"]==105
        assert zone["span"]==55
    assert s.reaction_credit(2)<s.reaction_credit(4)<s.reaction_credit(6)
    assert s.reaction_credit(6)==s.reaction_credit(20)


def test_quality_multiscale_is_causal():
    from app.services import trendline_structure as s
    bars=structural_bars()
    short=bars[:100]
    ranks=s.pivot_radii(short,s.atr_series(short),"HIGH")
    assert all(i+radius<len(short) for i,radius in ranks.items())
    full=s.pivot_radii(bars,s.atr_series(bars),"HIGH")
    assert full[20]>=8


def test_quality_ranking_prefers_outer_structure_and_deduplicates():
    from app.services import trendline_structure as s
    def zone(start,end,p,q,score,radius=12,confirmed=True,kind="LOW"):
        return dict(line=[[start*HOUR,p],[end*HOUR,q]],score=score,
                    origin_radius=radius,confirmed=confirmed,kind=kind,
                    half_width=.05,atr=.4,span=end-start,lifespan=end-start,last_touch=end*HOUR)
    primary=zone(10,65,57.62,57.95,89.8)
    internal=zone(65,138,57.95,59.37,91.9)
    duplicate=zone(10,65,57.63,57.96,89.7)
    stale_weak=zone(0,65,55.,56.,65.)
    unconfirmed=zone(65,138,57.95,59.5,99.,confirmed=False)
    ranked=s.rank_distinct([internal,duplicate,primary,stale_weak,unconfirmed],155*HOUR)
    assert ranked[0]["line"]==primary["line"]
    assert ranked[1]["role"]=="SECONDARY"
    assert duplicate["line"] not in [r["line"] for r in ranked]
    assert len(ranked)==2 and all(r["confirmed"] for r in ranked)
    assert s.rank_distinct([internal,stale_weak],155*HOUR)[0]["line"]==internal["line"]


def test_quality_upgrade_preserves_open_trade_and_closed_history():
    from app.services.trendline_structure import DETECTOR_VERSION
    bars=structural_bars()
    pending={"zone":{"span":75,"line":[[20*HOUR,100],[95*HOUR,95]]}}
    state=dict(detector_version=5,position=None,closed=[{"net":5}],cursor=123,
               setup=pending,breakout_probe={"old":True},lines={})
    migrate_detector(state,bars)
    assert state["detector_version"]==DETECTOR_VERSION==10.1
    assert state["setup"] is None and "breakout_probe" not in state
    assert state["closed"]==[{"net":5}] and state["cursor"]==123
    pos={"entry":100,"side":"LONG","stop":95,"target":110}
    state=dict(detector_version=5,position=pos,closed=[{"net":5}],lines={})
    migrate_detector(state,bars)
    assert state["position"] is pos and state["closed"]==[{"net":5}]


def test_v6_body_edges_ignore_wick_only_touches():
    from app.services.trendline_structure import body_edge, ranked_zones
    for kind in ("HIGH", "LOW"):
        bars = structural_bars(kind)
        zone = best_zones(bars)[kind]
        assert zone and zone["confirmed"]
        by_time = {b.time_ms: b for b in bars}
        for t, price in zone["line"]:
            b = by_time[t]
            assert price == body_edge(b, kind)
            assert price != (b.high if kind == "HIGH" else b.low)
        # Keep identical body geometry but reverse the candle colors.
        flipped = [Candle(b.close,b.high,b.low,b.open,b.time_ms) for b in bars]
        assert best_zones(flipped)[kind]["line"] == zone["line"]
    # Wicks trace descending/ascending boundaries; all bodies are flat.
    wick_only = [Candle(100, max(101,b.high+10), min(99,b.low-10), 100,b.time_ms)
                 for b in structural_bars()]
    assert ranked_zones(wick_only) == {"HIGH": [], "LOW": []}


def test_v6_rank_caps_each_direction_at_primary_plus_one():
    from app.services.trendline_structure import rank_distinct
    for kind in ("HIGH", "LOW"):
        sign = 1 if kind == "LOW" else -1
        zones = [dict(line=[[20*HOUR,100+4*j],[80*HOUR,100+4*j+sign*3]],
                      score=95-j,origin_radius=12,confirmed=True,kind=kind,
                      half_width=.05,atr=1.,span=60,lifespan=60,last_touch=80*HOUR)
                 for j in range(5)]
        result = rank_distinct(zones, 100*HOUR)
        assert [z["role"] for z in result] == ["PRIMARY","SECONDARY"]
        assert [z["line"] for z in result] == [z["line"] for z in zones[:2]]


def test_v7_secondary_survives_failed_primary_and_reranking(monkeypatch):
    from app.services import trendline_breakout as worker
    secondary = dict(line=[[0,20],[30*HOUR,18]],half_width=.25,confirmed=True,
                     role="SECONDARY",score=80)
    main = dict(secondary,line=[[0,21],[30*HOUR,19]],role="PRIMARY",
                score=90,alternatives=[secondary])
    state = dict(position=None,closed=[],zones={"HIGH":main})
    monkeypatch.setattr(worker,"best_zones",lambda bars,*args:{})
    history = [Candle(17,18,16,17,i*HOUR) for i in range(31)]
    first = Candle(17,21,16,20,31*HOUR)
    advance(state,history,first)
    assert not state.get("setup")
    advance(state,history+[first],Candle(20,21,18,18.5,32*HOUR))
    assert state["setup"]["zone"] == secondary
    assert len(state["chart_breakouts"]) == 1


def test_v7_third_touch_does_not_erase_two_established_reactions():
    bars = structural_bars()
    level = 100-.06*125
    bars.append(Candle(level-.5,level,level-1,level-.5,125*HOUR))
    zone = best_zones(bars)["HIGH"]
    assert len(zone["clusters"]) == 3 and zone["confirmed"]


def test_v7_secondary_prefers_nearby_structure_without_changing_primary():
    from app.services.trendline_structure import rank_distinct
    def zone(price,score):
        return dict(line=[[0,price+2],[60*HOUR,price]],score=score,confirmed=True,
                    lifespan=60,span=60,last_touch=60*HOUR,kind="HIGH",
                    origin_radius=4,atr=1,half_width=.15)
    candidates = [zone(110,95),zone(105,85),zone(101,80)]
    selected = rank_distinct(candidates,60*HOUR,100)
    assert [z["score"] for z in selected] == [95,80]


def test_v9_records_break_and_retest_during_position_without_changing_execution():
    from app.services.trendline_breakout import observe_structure
    zone=dict(kind="HIGH",line=[[0,102],[HOUR,101]],half_width=.25)
    state=dict(position={"engine":8},setup=None,structural_watch=[zone])
    bars=[Candle(100,101,99,100,HOUR),Candle(100,102,99,101,2*HOUR)]
    observe_structure(state,bars)
    assert not state["structural_breaks"]
    state["structural_watch"]=[]
    bars.append(Candle(101,102,100,101,3*HOUR))
    observe_structure(state,bars)
    observe_structure(state,bars)
    event,=state["structural_breaks"]
    assert event["zone"]==zone and "retest" not in event
    bars.append(Candle(101,102,98,100,4*HOUR))
    observe_structure(state,bars)
    assert event["retest"]==4*HOUR
    assert state["position"]=={"engine":8} and state["setup"] is None
    assert "chart_breakouts" not in state and "breakout_probe" not in state
    observe_structure(state,[bars[-1],Candle(90,91,89,90,52*HOUR)])
    assert state["structural_breaks"]==[event]
    observe_structure(state,[bars[-1],Candle(90,91,89,90,340*HOUR)])
    assert not state["structural_breaks"]


def test_v9_bonus_uses_independent_clusters_not_raw_candles():
    from app.services.trendline_structure import rank_distinct
    def zone(offset,score,count,raw):
        return dict(kind="HIGH",line=[[0,offset+5],[60*HOUR,offset]],score=score,
                    span=60,lifespan=60,origin_radius=4,confirmed=True,atr=10,
                    last_touch=60*HOUR,half_width=.2,clusters=[dict(raw=raw)]*count)
    candidates=[zone(127,95,2,1),zone(102,83,2,24),zone(105,82,3,1)]
    main,other=rank_distinct(candidates,60*HOUR,100)
    assert main["score"]==95 and other["score"]==82


def test_v10_rebuild_observes_rejection_wick_without_trading():
    from app.services.trendline_structure import structural_backfill
    bars=structural_bars()
    # Strong return less than 25 bars after the second group.
    i=114
    level=100-.06*i
    bars[i]=Candle(level-3.1,level-.5,level-4,level-3.5,i*HOUR)
    zone=best_zones(bars)["HIGH"]
    assert zone["clusters"][-1]["first"]==i*HOUR
    assert zone["clusters"][-1]["wicks"]==1
    assert all(t!=i*HOUR for t,_ in zone["line"])
    bars.append(Candle(92,96,91,95,125*HOUR))
    assert not structural_backfill(bars)
    bars.append(Candle(95,96,94,95,126*HOUR))
    events=structural_backfill(bars)
    assert any(e["time"]==126*HOUR and e["side"]=="LONG" for e in events)
    state=dict(detector_version=9,position=None,closed=[],setup=None,lines={})
    migrate_detector(state,bars)
    assert state["structural_breaks"]==events
    assert not state["position"] and not state["setup"] and not state["closed"]
    assert not state.get("breakout_probe") and not state.get("chart_breakouts")
    migrate_detector(state,bars)
    assert state["structural_breaks"]==events


def test_v101_anchor_limit_and_pending_v8():
    for gap in (168, 169, 403):
        bars = long_window_bars(20+gap, 50+gap)
        zone = best_zones(bars)["HIGH"]
        assert bool(zone) == (gap == 168)
        setup = dict(engine=8, zone=dict(span=gap, line=[[20*HOUR,200],[(20+gap)*HOUR,170]]))
        state = dict(detector_version=10, setup=setup)
        migrate_detector(state, bars)
        assert bool(state["setup"]) == (gap == 168)
