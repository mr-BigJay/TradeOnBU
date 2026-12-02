from types import SimpleNamespace
from app.services.hourly_playbook import watch_plans


def test_revisions_keep_identity_and_reject_unknown_anchor():
    plan = dict(strategy="B",direction="LONG",anchor_ms=1000,zone_low=80,zone_high=82,
                expect_fa="بازپس‌گیری حمایت",stop_reference=79,target=100)
    series = {"1h":[SimpleNamespace(time_ms=1000)]}
    first = watch_plans([plan],series)
    assert list(first) == ["B:LONG:1000"]
    assert watch_plans([{**plan,"zone_low":81}],series).keys() == first.keys()
    assert not watch_plans([{**plan,"anchor_ms":2000}],series)
    assert not watch_plans([{**plan,"target":float("nan")}],series)


def test_hourly_projection_moves_and_stops_after_convergence():
    from app.services.hourly_playbook import pattern_edges_at_close
    pattern = {"kind":"triangle", "timeframe":"4h",
               "upper":{"anchors":[[1000,110]], "slope":-.001},
               "lower":{"anchors":[[1000,90]], "slope":.001}}
    assert pattern_edges_at_close([pattern], 2000)[0]["lower"] == 91
    assert pattern_edges_at_close([pattern], 3000)[0]["upper"] == 108
    assert not pattern_edges_at_close([pattern], 12000)
    assert not pattern_edges_at_close([pattern], 999)


def test_four_hour_objective_survives_execution_and_fill():
    from types import SimpleNamespace
    from app.domain.execution_tp_cap import apply_execution_take_profit_cap
    from app.services.execution_tp_cap_apply import build_execution_tp_extra, compute_post_fill_execution_tp

    for side, stop, target in (("LONG", 95, 120), ("SHORT", 105, 80)):
        cap = apply_execution_take_profit_cap(direction=side, entry=100, stop_loss=stop,
                                              take_profit_ai=target, preserve_structural_target=True)
        assert cap.execution_take_profit == target and not cap.was_capped
        extra = build_execution_tp_extra(tp_cap=cap, entry_ref=100, direction=side, stop_loss=stop)
        extra["four_hour_structural_target"] = True
        pos = SimpleNamespace(direction=side, stop_loss=stop, take_profit=target, extra=extra)
        result = compute_post_fill_execution_tp(pos, fill_price=101)
        assert result.geometry_ok and result.take_profit == target
