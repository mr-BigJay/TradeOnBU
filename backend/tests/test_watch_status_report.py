from app.services.analyst_brief_report import _scenario_lines


def test_strategy_rows_show_recorded_state():
    summary = {"hourly_watch": {"x": dict(strategy="B", direction="LONG", zone_low=9,
                                          zone_high=10, expect_fa="اصلاح")},
               "watch_strategy_enabled": {"A": False, "B": True, "C": True},
               "watch_reasons_fa": {"C": "بازآزمایی شکل نگرفته است."}}
    rows = [line for line in _scenario_lines(summary) if line.startswith("استراتژی")]
    assert len(rows) == 3
    assert "غیرفعال" in rows[0]
    assert "تحت رصد برای خرید" in rows[1]
    assert "بازآزمایی شکل نگرفته" in rows[2]


def test_empty_legacy_watch_does_not_invent_reasons():
    assert sum("دلیل ثبت نشده" in line for line in _scenario_lines({"hourly_watch": {}})) == 3
