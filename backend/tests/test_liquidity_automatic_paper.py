"""Exercise the real scheduler and Paper ledger with deterministic external inputs."""
import asyncio
import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.db import Base
from app.models import LiquidityReview, SimPosition
from app.services import ai_switches, liquidity_capture, liquidity_worker as worker
from app.services.position.settings_service import get_or_create_settings
from app.services.position.wallet_service import append_ledger
from app.services.runtime_settings import get_runtime_settings
from app.services.settings_store import set_plain
from app.services.telegram_notifier import TelegramNotifier


@pytest.mark.asyncio
async def test_closed_hour_opens_one_paper_trade(tmp_path, monkeypatch):
    engine = create_async_engine("sqlite+aiosqlite:///" + str(tmp_path / "test.db"))
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr(worker, "SessionLocal", sessions)
    monkeypatch.setattr(ai_switches, "ROOT", tmp_path / "switches")
    ai_switches.set_enabled("liquidity", True)
    now = datetime.now(timezone.utc)
    last_close = now.replace(minute=0, second=0, microsecond=0)
    context = {"price":46250, "1h":[{"time_ms":int(last_close.timestamp()*1000)-worker.HOUR}]}
    setup = dict(direction="LONG",entry=46250,zone_low=46200,zone_high=46300,stop_loss=45650,
                 take_profit=48050,expires_at=(now+timedelta(hours=5)).isoformat(),
                 confirmation="واکنش کندل بسته‌شده",invalidation="شکست کف")
    reports = [dict(inputs_verified=True,report_fa="فرصت آزمایشی", paths=[[dict(time_ms=1,price=46250)]],setup=setup),
               dict(decision="CONFIRM_ENTRY",reason_fa="شرط کندل برقرار است",setup=setup)]
    provider = AsyncMock(side_effect=[SimpleNamespace(text=json.dumps(r),response_metadata={}) for r in reports])
    for name,val in dict(credentials="token",model_ids=["gpt-6.2-sol","gpt-6.1-terra"],market_context=context).items():
        monkeypatch.setattr(worker,name,AsyncMock(return_value=val))
    monkeypatch.setattr(worker,"analyse",provider)
    monkeypatch.setattr(liquidity_capture,"collect",AsyncMock(return_value={"id":"a"*32}))
    monkeypatch.setattr(worker.MarketDataService,"fetch_ticker",AsyncMock(return_value=(46250,now.timestamp()*1000)))
    monkeypatch.setattr(TelegramNotifier,"send_message",AsyncMock())
    async with sessions() as db:
        cfg=await get_or_create_settings(db)
        cfg.initial_balance_set=cfg.auto_open_paper_positions=True
        rt=await get_runtime_settings(db)
        rt.paper_entry_dry_run=rt.paper_trading_paused=False
        await append_ledger(db,entry_type="deposit",amount_usdt=10000)
        await set_plain(db,"liquidity","start_hour",str(now.astimezone(ZoneInfo("Asia/Tehran")).hour))
        await db.commit()
    first=await worker.tick()
    assert first
    await worker.tick()
    assert provider.await_count==1
    async with sessions() as db:
        parent=await db.get(LiquidityReview,first)
        assert parent.status=="active",parent.body
        parent.created_at=last_close-timedelta(minutes=40)
        await db.commit()
    await asyncio.gather(worker.tick(),worker.tick())
    await worker.tick()
    async with sessions() as db:
        reviews=(await db.scalars(select(LiquidityReview).order_by(LiquidityReview.id))).all()
        assert [r.status for r in reviews]==["opened","CONFIRM_ENTRY"],[r.body for r in reviews]
        position=(await db.scalars(select(SimPosition))).one()
        assert position.status=="open" and position.stop_loss==45650 and position.take_profit==48050
    assert provider.await_count==2
    await engine.dispose()
