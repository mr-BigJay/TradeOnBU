from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock
import pytest
from app.domain.candles import Candle
from app.models import AiAnalysisRun, HourlyReaction
from app.services import hourly_reaction as hourly
from tests.conftest import TestSession


@pytest.mark.asyncio
async def test_ai_is_asked_even_when_price_is_far_from_zone(session, monkeypatch):
    close = datetime.now(timezone.utc).replace(minute=0,second=0,microsecond=0)
    slot = int(close.timestamp()*1000)
    plan = {"strategy":"A","direction":"LONG","zone_low":80,"zone_high":85}
    session.add(AiAnalysisRun(status="completed",completed_at=close-timedelta(hours=2),
        structured={"analyst_summary":{"hourly_watch":{"A:LONG:1":plan}}}))
    session.add(HourlyReaction(close_ms=slot-hourly.HOUR, status="wait",
        detail={"plan_key":"A:LONG:1","reason_fa":"A مصرف شده"}))
    session.add(HourlyReaction(close_ms=slot))
    await session.commit()
    ask = AsyncMock(return_value={"action":"WAIT","reason_fa":"ناحیه لمس نشد"})
    monkeypatch.setattr(hourly,"SessionLocal",TestSession)
    monkeypatch.setattr(hourly,"ask",ask)
    await hourly.review_close(slot,[Candle(200,202,198,201,slot-hourly.HOUR)])
    assert ask.await_args.args[1]["watch"]["A:LONG:1"] == plan
    assert "مصرف شده" not in str(ask.await_args.args[1])
    await session.rollback()
    row = await session.get(HourlyReaction,slot)
    assert row.status == "wait"
    assert row.notice is None


@pytest.mark.asyncio
async def test_weekend_enter_records_review_without_opening(session, monkeypatch):
    close = datetime(2026, 11, 28, 8, tzinfo=timezone.utc)
    slot = int(close.timestamp()*1000)
    key = "A:LONG:1"
    plan = {"strategy":"A", "direction":"LONG", "zone_low":99, "zone_high":102}
    session.add(AiAnalysisRun(status="completed", completed_at=close-timedelta(hours=2),
        structured={"analyst_summary":{"hourly_watch":{key:plan}}}))
    session.add(HourlyReaction(close_ms=slot))
    await session.commit()
    ask = AsyncMock(return_value={"action":"ENTER", "plan_key":key})
    monkeypatch.setattr(hourly, "SessionLocal", TestSession)
    monkeypatch.setattr(hourly, "ask", ask)
    await hourly.review_close(slot, [Candle(100,105,99,104,slot-hourly.HOUR)])
    ask.assert_awaited_once()
    await session.rollback()
    row = await session.get(HourlyReaction, slot)
    assert row.status == "weekend_new_entries_disabled"
    assert row.executed_plan is None and row.position_id is None and row.notice is None


@pytest.mark.asyncio
@pytest.mark.parametrize("has_run", [True, False])
async def test_empty_watch_skips_inference(session, monkeypatch, has_run):
    close = datetime.now(timezone.utc)
    slot = int(close.timestamp()*1000)
    if has_run:
        session.add(AiAnalysisRun(status="completed", completed_at=close-timedelta(hours=2),
            structured={"analyst_summary":{"hourly_watch":{}}}))
    session.add(HourlyReaction(close_ms=slot))
    await session.commit()
    ask = AsyncMock()
    monkeypatch.setattr(hourly, "SessionLocal", TestSession)
    monkeypatch.setattr(hourly, "ask", ask)
    await hourly.review_close(slot, [])
    ask.assert_not_awaited()
    row = await session.get(HourlyReaction, slot)
    assert row.detail["execution_reason"] == ("empty_watch" if has_run else "no_reference_run")


@pytest.mark.asyncio
async def test_only_exact_filled_key_is_removed(session, monkeypatch):
    from app.models import SimPosition

    close = datetime.now(timezone.utc)
    slot = int(close.timestamp()*1000)
    old, fresh = "A:LONG:1", "A:LONG:2"
    plan = {"strategy":"A","direction":"LONG","zone_low":80,"zone_high":85}
    session.add(AiAnalysisRun(status="completed", completed_at=close-timedelta(hours=2),
        structured={"analyst_summary":{"hourly_watch":{old:plan, fresh:plan}}}))
    session.add(SimPosition(public_id="filled-hourly", direction="LONG", status="closed",
        order_type="market", margin_usdt=50, leverage=1, fill_price=85, stop_loss=80,
        take_profit=95, extra={"hourly_plan":old}))
    session.add(HourlyReaction(close_ms=slot))
    await session.commit()
    ask = AsyncMock(return_value={"action":"WAIT","plan_key":fresh})
    monkeypatch.setattr(hourly, "SessionLocal", TestSession)
    monkeypatch.setattr(hourly, "ask", ask)
    await hourly.review_close(slot, [])
    assert set(ask.await_args.args[1]["watch"]) == {fresh}


@pytest.mark.asyncio
async def test_empty_reference_can_register_then_retire_hourly_retest(session, monkeypatch):
    close = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
    slot = int(close.timestamp() * 1000)
    anchor = slot - hourly.HOUR
    key = f"C:LONG:{anchor}"
    plan = dict(strategy="C", direction="LONG", anchor_ms=anchor, zone_low=100,
                zone_high=101, stop_reference=95, target=115, expect_fa="بازآزمایی ضلع بالا")
    session.add(AiAnalysisRun(status="completed", completed_at=close-timedelta(hours=2),
        structured={"analyst_summary":{"hourly_watch":{}}}))
    for i in range(3):
        session.add(HourlyReaction(close_ms=slot+i*hourly.HOUR))
    await session.commit()
    ask = AsyncMock(side_effect=[
        dict(action="WAIT", new_plans=[plan], reason_fa="شکست ثبت شد"),
        dict(action="WAIT", retire_keys=[key], reason_fa="ضلع از دست رفت"),
        dict(action="WAIT", reason_fa="فرصت تازه‌ای نیست"),
    ])
    monkeypatch.setattr(hourly, "SessionLocal", TestSession)
    monkeypatch.setattr(hourly, "ask", ask)
    for i in range(3):
        await hourly.review_close(slot+i*hourly.HOUR, [Candle(100,105,99,104,anchor+i*hourly.HOUR)])
    payloads = [call.args[1] for call in ask.await_args_list]
    assert not payloads[0]["watch"]
    assert key in payloads[1]["watch"] and not payloads[2]["watch"]
    assert payloads[1]["recent_observations"][-1]["close_ms"] == slot
    row = await session.get(HourlyReaction, slot)
    assert row.position_id is None and "رصد ساعتی جدید" in row.notice
