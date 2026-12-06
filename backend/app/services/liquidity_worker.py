"""One combined review per snapshot and one confirmation per closed hour and setup."""
import asyncio
import fcntl
import json
import logging
import time
from dataclasses import asdict
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.config import get_effective_settings
from app.db import SessionLocal
from app.models import LiquidityReview as Review
from app.services import ai_switches
from app.services.liquidity_vision import Decision, PrimaryReport, Setup, analyse
from app.services.market_data import MarketDataService
from app.services.settings_store import get_plain, get_secret
from app.services.siwc.credentials import get_access_token

log = logging.getLogger(__name__)
HOUR = 3600000


async def credentials(session):
    settings = get_effective_settings()
    if await get_plain(session, "ai", "provider", settings.ai_provider) == "openai_api":
        token = await get_secret(session, "ai", "openai_api_key") or settings.openai_api_key.strip()
    else:
        token, _, error = await get_access_token(session)
        if error:
            raise ValueError("provider_unavailable")
    if not token:
        raise ValueError("provider_unavailable")
    return token


async def model_ids(token):
    import httpx

    async with httpx.AsyncClient(timeout=20) as client:
        response = await client.get("https://api.openai.com/v1/models", headers={"Authorization": "Bearer " + token})
        response.raise_for_status()
    return sorted({m.get("id") or m.get("slug") for m in response.json()["data"] if m.get("id") or m.get("slug")})


async def market_context():
    market = MarketDataService()
    (price, price_ms), hourly, four_hour = await asyncio.gather(
        market.fetch_ticker("BTCUSDT"), market.fetch_closed_klines("BTCUSDT", "1h", 64),
        market.fetch_closed_klines("BTCUSDT", "4h", 32))
    now = int(time.time() * 1000)
    if not price_ms or not 0 <= now-price_ms <= 120000:
        raise ValueError("quote_time_unverified")
    for candles, step in ((hourly, HOUR), (four_hour, 4*HOUR)):
        if not candles or not 0 <= now-(candles[-1].time_ms+step) < step:
            raise ValueError("closed_candle_stale")
    return {"symbol": "BTCUSDT", "price": price, "price_ms": price_ms,
            "1h": [asdict(c) for c in hourly], "4h": [asdict(c) for c in four_hour]}


async def paper_entry(session, setup, run_id, parent_id):
    from app.services.position.position_service import SimPositionService
    from app.services.position.execution_adapters import OrderRequest
    from app.services.position.settings_service import get_or_create_settings
    from app.services.runtime_settings import get_runtime_settings
    from app.services.verified_plan_risk import budget
    from app.services.execution_model_sim import auto_paper_rr_from_settings
    from types import SimpleNamespace

    service = SimPositionService()
    price, stamp = await service.market.fetch_ticker("BTCUSDT")
    if not stamp or not 0 <= time.time()*1000-stamp <= 120000 or not setup.zone_low <= price <= setup.zone_high:
        raise ValueError("price_moved_or_stale")
    cfg = await get_or_create_settings(session)
    runtime = await get_runtime_settings(session)
    if not cfg.initial_balance_set or not cfg.auto_open_paper_positions or runtime.paper_trading_paused or runtime.paper_entry_dry_run:
        raise ValueError("paper_unavailable")
    rr = auto_paper_rr_from_settings(cfg, direction=setup.direction, entry=price, sl=setup.stop_loss,
        tp=setup.take_profit, min_net_rr=1.5, preserve_structural_target=True, order_type="market")
    if not rr.acceptable:
        raise ValueError("net_rr_below_minimum")
    risk, error = await budget(session, cfg, SimpleNamespace(direction=setup.direction,
        entry_price=price, stop_loss=setup.stop_loss), datetime.now(timezone.utc))
    if error:
        raise ValueError(error)
    if not ai_switches.enabled("liquidity"):
        raise ValueError("liquidity_disabled")
    result = await service.create_order(session, OrderRequest(symbol="BTCUSDT", direction=setup.direction,
        margin_usdt=risk["margin"], leverage=risk["leverage"], order_type="market", entry_price=None,
        stop_loss=setup.stop_loss, take_profit=setup.take_profit, order_extra={
            "auto_paper":True, "source":"AI_LIQUIDITY", "liquidity_review_id":run_id, "liquidity_analysis_id":parent_id,
            "four_hour_structural_target":True}), commit=False)
    if not result.success:
        raise ValueError("paper_execution_rejected")
    from app.models import SimPosition
    pos = await session.scalar(select(SimPosition).where(SimPosition.public_id == result.position_id))
    if (not pos or not pos.fill_price or not setup.zone_low <= pos.fill_price <= setup.zone_high
            or not ai_switches.enabled("liquidity")):
        raise ValueError("paper_fill_unverified")
    return result.position_id


async def _run(session, manual):
    from app.routes.liquidity_inputs import ROOT
    from app.services.liquidity_capture import collect
    now = datetime.now(timezone.utc)
    local = now.astimezone(ZoneInfo("Asia/Tehran"))
    parent = await session.scalar(select(Review).where(Review.parent_id.is_(None),
        Review.status.in_(("active","completed","opened","invalidated","expired"))).order_by(Review.id.desc()).limit(1))
    start = int(await get_plain(session, "liquidity", "start_hour", "8"))
    interval = int(await get_plain(session, "liquidity", "interval_hours", "12"))
    primary = manual or (local.hour-start) % interval == 0
    cycle = local.replace(minute=0, second=0, microsecond=0).isoformat()
    primary_slot = "auto:" + cycle
    if primary and await session.scalar(select(Review.id).where(Review.slot == primary_slot)):
        if manual:
            return
        primary = False
    if not primary and (not parent or parent.status != "active"):
        return
    plan = None
    if not primary:
        revised = await session.scalar(select(Review).where(Review.parent_id == parent.id,
            Review.status == "UPDATE_SETUP").order_by(Review.id.desc()).limit(1))
        plan = Setup.model_validate((revised or parent).body["result"]["setup"])
        if plan.expires_at <= now:
            parent.status = "expired"
            await session.commit()
            return
    market = None
    key = primary_slot
    if not primary:
        market = await market_context()
        close_ms = market["1h"][-1]["time_ms"] + HOUR
        key = f"hour:{parent.id}:{close_ms}"
        created = parent.created_at.replace(tzinfo=timezone.utc) if parent.created_at.tzinfo is None else parent.created_at
        if close_ms <= created.timestamp()*1000:
            return
    if await session.scalar(select(Review.id).where(Review.slot == key)):
        return
    model = await get_plain(session, "liquidity", "primary_model" if primary else "hourly_model",
                            "gpt-6.2-sol" if primary else "gpt-6.1-terra")
    row = Review(slot=key, parent_id=None if primary else parent.id, model=model,
                 bundle="" if primary else parent.bundle)
    session.add(row)
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        return
    started = time.monotonic()
    try:
        if primary:
            bundle = await collect(ROOT, primary_slot)
            row.bundle = bundle["id"]
            market = await market_context()
        token = await credentials(session)
        if model not in await model_ids(token):
            raise ValueError("model_unavailable")
        context = dict(market, previous=parent.body.get("result") if parent else None,
                       active_setup=plan.model_dump(mode="json") if plan else None,
                       response_schema=(PrimaryReport if primary else Decision).model_json_schema())
        response = await analyse(token, model, ROOT / row.bundle, context, hourly=not primary)
        row.usage = response.response_metadata.get("usage") or {}
        result = (PrimaryReport if primary else Decision).model_validate_json(response.text)
        if not ai_switches.enabled("liquidity"):
            raise ValueError("liquidity_disabled")
        if result.setup and not now < result.setup.expires_at <= now + timedelta(hours=48):
            raise ValueError("invalid_expiration")
        row.body = {"result": result.model_dump(mode="json"), "market": market}
        if primary:
            row.status = "active" if result.setup else "completed"
            if parent and parent.status == "active":
                parent.status = "invalidated"
        else:
            row.status = result.decision
            if result.decision == "INVALIDATE":
                parent.status = "invalidated"
            if result.decision == "CONFIRM_ENTRY":
                if plan.expires_at <= datetime.now(timezone.utc) or plan.direction != result.setup.direction:
                    raise ValueError("setup_changed_or_expired")
                async with session.begin_nested():
                    position = await paper_entry(session, result.setup, row.id, parent.id)
                parent.status = "opened"
                row.body = dict(row.body, position_id=position)
    except Exception as exc:
        row.status = "error"
        row.body = dict(row.body or {}, error=str(exc)[:240])
        log.warning("Liquidity review %s failed (%s)", row.id, type(exc).__name__)
    row.latency_ms = round((time.monotonic()-started)*1000)
    await session.commit()
    if row.status != "error" and (primary or row.status == "CONFIRM_ENTRY"):
        from app.services.telegram_notifier import TelegramNotifier
        heading = "تحلیل جامع نقدینگی" if primary else "تأیید ورود و ثبت پوزیشن آزمایشی"
        message = [heading, f"BTCUSDT · #{row.id}", result.report_fa if primary else result.reason_fa]
        if result.setup:
            plan = result.setup
            message.append(f"{plan.direction} | ورود {plan.entry:g} | حد ضرر {plan.stop_loss:g} | حد سود {plan.take_profit:g}")
        if row.body.get("position_id"):
            message.append(f"شناسه پوزیشن {row.body['position_id']}")
        await TelegramNotifier().send_message("\n".join(message), parse_mode=None)
    return row.id


async def tick(manual=False):
    if not ai_switches.enabled("liquidity"):
        return
    ai_switches.ROOT.mkdir(parents=True, exist_ok=True)
    with (ai_switches.ROOT / "liquidity.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
        async with SessionLocal() as session:
            return await _run(session, manual)
