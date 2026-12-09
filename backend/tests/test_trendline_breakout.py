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
        assert 15 <= abs(zone["angle"]) <= 45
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


def test_legacy_state_migration_preserves_trades():
    state = dict(position=None,closed=[{"net":5}],setup={"peak":100},lines={"HIGH":[]},cursor=123)
    migrate_detector(state,structural_bars())
    assert state["setup"] is None
    assert state["closed"] == [{"net":5}]
    assert state["cursor"] == 123 and state["detector_version"] == 4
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
    bars = long_window_bars(1100,1250,first=600)
    zone = best_zones(bars)["HIGH"]
    assert zone and zone["span"] == 500
    assert zone["line"][0][0] == 600*HOUR


def test_v2_upgrade_revalidates_saved_pending_entries():
    bars = structural_bars()
    for span in (44,45):
        setup = {"zone":{"span":span,"line":[[20*HOUR,100],[(20+span)*HOUR,95]]}, "peak":100}
        state = dict(detector_version=2,position=None,closed=[{"net":5}],
                     setup=setup,breakout_probe={"old":True},lines={},cursor=123)
        migrate_detector(state,bars)
        assert state["detector_version"] == 4
        assert state["setup"] == (setup if span >= MIN_SPAN else None)
        assert "breakout_probe" not in state
        assert state["closed"] == [{"net":5}] and state["cursor"] == 123


def test_pagination_budget_covers_extended_window():
    from app.services.trendline_breakout import HISTORY_CAP, MAX_HISTORY_PAGES
    assert HISTORY_CAP >= LOOKBACK + 176
    assert 175 + MAX_HISTORY_PAGES * 200 >= HISTORY_CAP + 1


def test_v21_upgrade_drops_out_of_window_pending_anchor():
    bars = long_window_bars(1100,1250,first=600)
    for first,keep in ((100,False),(600,True)):
        setup = dict(zone=dict(span=1100-first,line=[[first*HOUR,180],[1100*HOUR,134]]))
        state = dict(detector_version=3,position=None,closed=[{"net":5}],
                     setup=setup,breakout_probe={"old":True},lines={},cursor=bars[-1].time_ms)
        migrate_detector(state,bars)
        assert state["detector_version"] == 4
        assert state["history_bars"] == 720
        assert state["setup"] == (setup if keep else None)
        assert state["closed"] == [{"net":5}]
        assert "breakout_probe" not in state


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


def test_market_row_reports_short_trigger():
    from app.routes.trendline import market_row
    row = market_row("BTC",dict(prices=[[0,100]],setup=dict(side="SHORT",trough=99)),
                     "crypto",None)
    assert row["stage"] == "armed" and row["side"] == "SHORT"


# V2.4 tests use a horizontal synthetic zone solely to make the exact body
# boundary and price arithmetic unambiguous. Structural slope is tested above.
def scale_fixture(monkeypatch, short=False):
    from app.services import trendline_breakout as worker
    zone = dict(line=[[0,100],[HOUR,100]],half_width=1,confirmed=True,score=90)
    kind = "LOW" if short else "HIGH"
    def candle(o,h,l,c,i):
        if short:
            return Candle(200-o,200-l,200-h,200-c,i*HOUR)
        return Candle(o,h,l,c,i*HOUR)
    history = [candle(98,100,l,98,i) for i,l in enumerate([95,94,90,94,95])]
    state = dict(cursor=history[-1].time_ms,position=None,closed=[],lines={},
                 mark=history[-1].close,zones={kind:zone})
    book = dict(balance=1000.,states={"BTC":state})
    monkeypatch.setattr(worker,"best_zones",lambda bars:{"HIGH":None,"LOW":None})
    return candle,history,state,book,zone,kind


def test_exact_two_thirds_directional_body_and_wick_rejection(monkeypatch):
    from app.services.trendline_breakout import body_breakout
    for short in (False,True):
        candle,_,_,_,zone,kind = scale_fixture(monkeypatch,short)
        assert body_breakout(zone,candle(99,106,98,105,5),kind)
        assert not body_breakout(zone,candle(99,106,98,104.99,5),kind)
        assert not body_breakout(zone,candle(98,110,97,100,5),kind)
        assert not body_breakout(zone,candle(105,106,103,104,5),kind)
        assert not body_breakout(zone,candle(105,106,104,105,5),kind)


def test_two_stage_entry_both_directions(monkeypatch):
    import pytest
    from app.services.trendline_breakout import process,account,COST
    for short in (False,True):
        candle,bars,state,book,zone,kind = scale_fixture(monkeypatch,short)
        bars.append(candle(99,106,98,105,5))
        process(book,"BTC",bars,5,True,partial=True)
        assert state["position"] is None
        process(book,"BTC",bars,5,True)
        p = state["position"]
        first = 95 if short else 105
        stop = 110*1.0001 if short else 90*.9999
        assert p["side"] == ("SHORT" if short else "LONG")
        assert p["entry"] == first and p["stop"] == stop
        assert p["opened"] == 6*HOUR and p["notional"] == 50
        assert p["pending_margin"] == 15 and "second_entry" not in p
        assert account(book)["used_margin"] == 10
        assert account(book)["pending_margin"] == 15
        assert account(book)["reserved"] == 25
        assert book["balance"] == pytest.approx(1000-50*COST)
        bars.append(candle(105,106,99,102,6))
        process(book,"BTC",bars,6,True,partial=True)
        process(book,"BTC",bars,6,True,partial=True)
        p = state["position"]
        avg = 125/(50/first+75/100)
        assert p["entry"] == pytest.approx(avg)
        assert p["second_entry"] == 100 and p["pending_margin"] == 0
        assert p["notional"] == 125 and p["stop"] == stop
        assert p["target"] == pytest.approx(avg+2*(avg-stop))
        assert account(book)["reserved"] == 25
        assert book["balance"] == pytest.approx(1000-125*COST)
        process(book,"BTC",bars,6,True)
        assert book["balance"] == pytest.approx(1000-125*COST)
        target = p["target"]
        # Following hour hits the recalculated target.
        raw_target = 200-target if short else target
        bars.append(candle(102,raw_target+1,101,raw_target,7))
        process(book,"BTC",bars,7,True,partial=True)
        process(book,"BTC",bars,7,True,partial=True)
        assert state["position"] is None and len(state["closed"]) == 1
        trade = state["closed"][0]
        ratio = trade["exit"]/avg
        expected = 125*((-1 if short else 1)*(ratio-1)-COST*(1+ratio))
        assert trade["net"] == pytest.approx(expected)
        assert book["balance"] == pytest.approx(1000+expected)
        assert account(book)["reserved"] == 0


def test_first_stage_target_cancels_unfilled_limit(monkeypatch):
    import pytest
    from app.services.trendline_breakout import process,account,COST
    candle,bars,state,book,_,_ = scale_fixture(monkeypatch)
    bars.append(candle(99,106,98,105,5))
    process(book,"BTC",bars,5,True)
    p = state["position"]
    target = p["target"]
    bars.append(candle(106,target+1,104,target,6))
    process(book,"BTC",bars,6,True,partial=True)
    trade = state["closed"][0]
    assert trade["notional"] == 50 and trade["pending_margin"] == 0
    assert "second_entry" not in trade and trade["reason"] == "TP"
    ratio = target/105
    assert trade["net"] == pytest.approx(50*(ratio-1-COST*(1+ratio)))
    assert book["balance"] == pytest.approx(1000+trade["net"])
    assert account(book)["reserved"] == 0


def test_limit_and_stop_same_hour_account_for_both_fills(monkeypatch):
    import pytest
    from app.services.trendline_breakout import process,COST
    candle,bars,state,book,_,_ = scale_fixture(monkeypatch)
    bars.append(candle(99,106,98,105,5))
    process(book,"BTC",bars,5,True)
    bars.append(candle(104,150,89,99,6))
    process(book,"BTC",bars,6,True,partial=True)
    trade = state["closed"][0]
    assert trade["reason"] == "SL" and trade["notional"] == 125
    assert trade["second_entry"] == 100
    assert book["balance"] == pytest.approx(1000+trade["net"])


def test_gap_past_stop_cancels_limit_without_add(monkeypatch):
    from app.services.trendline_breakout import process
    candle,bars,state,book,_,_ = scale_fixture(monkeypatch)
    bars.append(candle(99,106,98,105,5))
    process(book,"BTC",bars,5,True)
    bars.append(candle(88,99,87,98,6))
    process(book,"BTC",bars,6,True)
    trade = state["closed"][0]
    assert trade["reason"] == "SL" and trade["exit"] == 88
    assert trade["notional"] == 50 and trade["pending_margin"] == 0


def test_margin_reserved_and_no_duplicate_first_fill(monkeypatch):
    import pytest
    from app.services.trendline_breakout import process,account,COST
    candle,bars,state,book,zone,kind = scale_fixture(monkeypatch)
    bars.append(candle(99,106,98,105,5))
    book["balance"] = 50
    for symbol in ("BTC","ETH"):
        if symbol != "BTC":
            book["states"][symbol] = dict(cursor=4*HOUR,position=None,closed=[],
                                          lines={},mark=98,zones={kind:zone})
        process(book,symbol,bars,5,True)
    process(book,"BTC",bars,5,True)
    assert account(book)["positions"] == 1
    assert account(book)["reserved"] == 25
    assert book["states"]["ETH"]["position"] is None
    assert book["balance"] == pytest.approx(50-50*COST)


def test_execution_migration_keeps_open_trade_and_journal():
    from app.services.trendline_breakout import migrate_execution
    p = dict(side="LONG",entry=100,stop=95,target=110)
    state = dict(position=p,closed=[{"net":5}],setup={"peak":100},breakout_probe={})
    migrate_execution(state)
    assert state["position"] is p and state["closed"] == [{"net":5}]
    assert state["setup"] is None and "breakout_probe" not in state
    assert state["execution_version"] == 24
