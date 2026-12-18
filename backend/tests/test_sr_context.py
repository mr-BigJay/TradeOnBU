from app.services.sr_context import HOUR, evaluate, plan
from app.services.sr_paper import update


def zone():
    return dict(first=20*HOUR, low=99, high=100, sign=1, atr=2, tests=0, state="Fresh")


def candles(prices):
    return [[i*HOUR,p,p+.25,p-.25,p] for i,p in enumerate(prices)]


def test_pre_origin_reactions_and_pressure():
    rows = candles([104,104,100,100,100,104]*4 + [106]*4+[104]*4+[101]*4)
    z = evaluate(zone(), rows, [])
    assert z["history_tests"] == 4 and z["pressure"]
    assert z["breakout_score"] > z["bounce_score"]
    assert evaluate(zone(), rows+candles_at_day_40(), [])["history_tests"] == 0


def candles_at_day_40():
    return [[40*24*HOUR,103,104,102,103]]


def test_smaller_reaction_detected():
    z = evaluate(zone(),candles([103,103,100,106,106,106,106,100,102,102,102,102]),[])
    assert z["fading"] and z["history_tests"] == 2


def test_merge_same_role_only_and_protect_swing():
    known = [dict(sign=1,low=97,high=99.5,frame="4h"),
             dict(sign=-1,low=98,high=100.5,frame="4h"),
             dict(sign=-1,low=118,high=120,frame="1h"),
             dict(sign=-1,low=114,high=115,frame="4h")]
    rows = candles([102,100,96,99,100,102])
    z = evaluate(zone(),rows[:-1],known)
    assert (z["low"],z["high"],z["confluence"]) == (97,100,True)
    terms,reason = plan(z,rows,known,1)
    assert not reason and terms["stop"] == 95.25 and terms["target"] == 114
    assert terms["rr"] != 2


def test_no_target_or_too_close_skips_farther_level():
    bars = candles([102,102,102])
    assert plan(zone(),bars,[],1)[1] == "no_target"
    levels = [dict(sign=-1,low=p,high=p+1) for p in (120,104)]
    assert plan(zone(),bars,levels,1)[1] == "below_1R"
    levels[1]["low"] = 105.5
    assert plan(zone(),bars,levels,1)[0]["rr"] == 1


def test_legacy_position_and_closed_trades_unchanged():
    bars = candles([103]*30)
    old = dict(position=dict(stop=95,target=110,side="LONG",entry=102),
               closed=[dict(result=2)],cursor=bars[-1][0],waiting=[{}],watch=[{}])
    state = update(old,bars,[])
    assert state["position"] == old["position"] and state["closed"] == old["closed"]
    assert not state["waiting"] and not state["watch"]


def test_never_take_newly_discovered_target_on_entry_bar():
    bars = candles([103]*35)
    z = dict(kind="support",low=99,high=100,first=24*HOUR,state="Fresh",retests=0)
    state = update({},bars,[z])
    bars.append([35*HOUR,101,104,99,103])
    state = update(state,bars,[],[dict(kind="resistance",low=110,high=111,state="Fresh")])
    assert not state.get("position") and state["decisions"][-1]["reason"]=="no_target"
