"""Review the existing BTC playbook at each UTC hourly close. Paper execution only."""
import asyncio
import httpx
import json
import math
import os
from datetime import datetime, timezone, timedelta
from types import SimpleNamespace

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from app.config import get_effective_settings
from app.db import SessionLocal
from app.domain.trading_calendar import new_entries_allowed
from app.models import AiAnalysisRun, HourlyReaction, SimPosition
from app.services import multi_setup_analyst as analyst
from app.services.ai_analysis_scheduler import scheduling_allowed
from app.services.ai_market_payload import serialize_candle
from app.services.market_data import MarketDataService
from app.services.position.execution_adapters import OrderRequest
from app.services.position.position_service import EntryRewardRiskError, SimPositionService
from app.services.position.settings_service import get_or_create_settings
from app.services.runtime_settings import get_runtime_settings
from app.services.telegram_message_format import format_persian_report_for_telegram
from app.services.telegram_notifier import TelegramNotifier

from app.services.horizontal_zone_memory import advance
from app.services.siwc.responses_client import OpenAIResponsesError
from app.services.hourly_playbook import LABELS, STRATEGIES, READ_PROMPT, pattern_edges_at_close, watch_plans

HOUR = 3_600_000

def enabled():
    return analyst.enabled() and os.getenv("HOURLY_AI_REACTION_ENABLED", "1") == "1"


async def ask(session, payload):
    from app.services.ai_ict_analysis import (_extract_json, effective_luna_api_effort, get_access_token,
        get_plain, get_secret, resolve_model_selection, stream_analysis_response)
    settings = get_effective_settings()
    provider = await get_plain(session,"ai","provider",settings.ai_provider)
    if provider == "openai_api":
        token = await get_secret(session,"ai","openai_api_key") or settings.openai_api_key.strip()
        model = "gpt-6-luna"
        effort = effective_luna_api_effort(await get_plain(session,"ai","api_reasoning_effort","high"))
    else:
        token, cred, error = await get_access_token(session)
        if error or not token:
            raise RuntimeError("hourly_credentials_unavailable")
        model, effort = resolve_model_selection(cred.preferred_model if cred else None,
                                                settings.ai_analysis_model, settings.ai_reasoning_effort)
    await session.commit()
    response = await stream_analysis_response(token, model=model, instructions=READ_PROMPT,
        user_input=json.dumps(payload, ensure_ascii=False), reasoning_effort=effort,
        timeout=settings.ai_response_timeout_seconds, max_output_tokens=2500)
    return _extract_json(response.text)


async def ask_with_retry(session, payload, slot):
    # Retry inference only. The unique slot has already been claimed and order
    # creation starts only after this function returns a decision.
    try:
        return await ask(session, payload)
    except (httpx.TransportError, TimeoutError, OpenAIResponsesError) as exc:
        if isinstance(exc, OpenAIResponsesError) and not (
            exc.http_status in (408, 429, 500, 502, 503, 504)
            or exc.code in ("incomplete", "server_error", "rate_limit_exceeded")
        ):
            raise
        await asyncio.sleep(2)
        if datetime.now(timezone.utc).timestamp()*1000 >= slot + HOUR:
            raise
        return await ask(session, payload)


async def notify_pending(now_ms):
    notifier = TelegramNotifier()
    if not notifier.enabled:
        return
    async with SessionLocal() as session:
        slot = await session.scalar(select(HourlyReaction.close_ms).where(
            HourlyReaction.notice.is_not(None), HourlyReaction.telegram_id.is_(None),
            HourlyReaction.notify_after_ms<=now_ms).order_by(HourlyReaction.close_ms).limit(1))
        if slot is None:
            return
        lease = await session.execute(update(HourlyReaction).where(HourlyReaction.close_ms==slot,
            HourlyReaction.notify_after_ms<=now_ms, HourlyReaction.telegram_id.is_(None)
            ).values(notify_after_ms=now_ms+300_000))
        await session.commit()
        if not lease.rowcount:
            return
        row = await session.get(HourlyReaction,slot)
        message_id = await notifier.send_ai_report(format_persian_report_for_telegram(row.notice))
        if message_id:
            row.telegram_id = message_id
            await session.commit()


async def review_close(slot, bars):
    from app.services.entry_strategies import strategy_settings
    boundary = datetime.fromtimestamp(slot/1000, timezone.utc)
    async with SessionLocal() as session:
        # Use only plans already published before the reviewed candle opened.
        run = await session.scalar(select(AiAnalysisRun).where(
            AiAnalysisRun.completed_at<=boundary-timedelta(hours=1), AiAnalysisRun.completed_at>=boundary-timedelta(hours=6),
            AiAnalysisRun.status.in_(("completed","completed_with_warnings")),
            AiAnalysisRun.structured["analyst_summary"]["hourly_watch"].as_string().is_not(None)
        ).order_by(AiAnalysisRun.completed_at.desc()).limit(1))
        summary = (run.structured or {})["analyst_summary"] if run else {}
        from app.services.strategy_features import ema_band_context
        hourly_ema = ema_band_context(bars, HOUR, slot)
        correction_bars = bars
        bars = bars[-12:]
        from app.services.compression_reversal import follow, notices
        watches = follow(summary.get("compression_watch"), (summary.get("chart_patterns") or []) +
                         (summary.get("recent_broken_drawings") or []), bars, slot)
        alerts = notices([watch for watch in watches if watch.get("reversal_ms") == slot])
        alert = "\n".join(dict.fromkeys(alerts))
        available = await strategy_settings(session)
        plans = dict(summary.get("hourly_watch") or {})
        history = await session.scalars(select(HourlyReaction).where(
            HourlyReaction.close_ms < slot, HourlyReaction.close_ms >= slot - 6 * HOUR,
        ).order_by(HourlyReaction.close_ms))
        retired = set()
        memory = []
        for prior in history:
            update = (prior.detail or {}).get("watch_update") or {}
            for key in update.get("retired", []):
                retired.add(key)
                plans.pop(key, None)
            for key, plan in update.get("added", {}).items():
                if key not in retired:
                    plans.setdefault(key, plan)
            if update.get("observation"):
                memory.append({"close_ms": prior.close_ms, "observation": update["observation"]})
        plans = {k:p for k,p in plans.items() if available.get(STRATEGIES[p["strategy"]])}
        filled_keys = set(await session.scalars(select(
            SimPosition.extra["hourly_plan"].as_string()
        ).where(
            SimPosition.extra["hourly_plan"].as_string().in_(plans),
            SimPosition.fill_price.is_not(None),
        )))
        plans = {key: plan for key, plan in plans.items() if key not in filled_keys}
        if run is None or (not plans and (not bars or not any(available.get(s) for s in STRATEGIES.values()))):
            if run is None:
                reason, explanation = "no_reference_run", "تحلیل مرجع برای این ساعت پیدا نشد."
            elif not summary.get("hourly_watch"):
                reason, explanation = "empty_watch", "تحلیل مرجع پلن ساعتی ندارد."
            elif filled_keys:
                reason, explanation = "already_filled", "برای همهٔ پلن‌های فعال پوزیشن ثبت شده است."
            else:
                reason, explanation = "strategies_disabled", "استراتژی پلن‌های این تحلیل غیرفعال است."
            row = await session.get(HourlyReaction, slot)
            row.run_id = run.id if run else None
            row.status = "wait"
            row.notice = alert or None
            row.detail = {"action": "WAIT", "execution_reason": reason, "reason_fa": explanation}
            await session.commit()
            return

        paper = await get_or_create_settings(session)
        payload = dict(hour_close_ms=slot, hourly_candles=[serialize_candle(b) for b in bars],
                       scenario=summary.get("market_scenario"), watch=plans, compression_watch=watches,
                       fees=dict(taker=paper.taker_fee_rate,slippage_bps=paper.slippage_bps))
        from app.services.ai_market_intelligence import load_ai_market_intelligence
        payload["market_intelligence"] = await load_ai_market_intelligence(session, symbol="BTCUSDT")
        payload["ema_band_context"] = {"1h": hourly_ema,
                                      "4h": (summary.get("ema_band_context") or {}).get("4h")}
        payload["higher_timeframe_setup"] = summary.get("higher_timeframe_setup") or {}
        long_term = summary.get("long_term_context") or {}
        payload["closed_weekly"] = (long_term.get("1w") or [])[-12:]
        payload["closed_monthly"] = (long_term.get("1M") or [])[-3:]
        patterns = summary.get("chart_patterns") or []
        payload["pattern_edges_at_close"] = [
            {"close_ms": b.time_ms + HOUR, "edges": pattern_edges_at_close(patterns, b.time_ms + HOUR)}
            for b in bars
        ]
        payload["major_zones"] = summary.get("outlook_major_levels") or []
        run_id = run.id if run else None
        stop_entries = (summary.get("market_scenario",{}).get("event") or {}).get("status") == "pause"
        payload["horizontal_zones"] = advance(summary.get("horizontal_zones") or {}, bars, slot)
        from app.services.correction_channel import correction_watch
        payload["correction_watch"] = correction_watch(summary.get("correction_watch"), [], correction_bars, [], slot)
        payload["recent_observations"] = memory
        payload["enabled_strategies"] = [s for s, name in STRATEGIES.items() if available.get(name)]
        decision = await ask_with_retry(session, payload, slot)
        # Only server-validated updates may be replayed as future watch state.
        decision.pop("watch_update", None)
        if decision.get("action") == "WAIT":
            raw_retired = decision.get("retire_keys")
            removed = [k for k in plans if isinstance(raw_retired, list) and k in raw_retired]
            additions = watch_plans(decision.get("new_plans"), {"1h": bars})
            candidates = {}
            for key, plan in additions.items():
                low, high = plan["zone_low"], plan["zone_high"]
                stop, target = plan["stop_reference"], plan["target"]
                valid = stop < low <= high < target if plan["direction"] == "LONG" else target < low <= high < stop
                if valid and key not in plans and key not in retired and available.get(STRATEGIES[plan["strategy"]]):
                    candidates[key] = plan
            if candidates:
                used = await session.scalars(select(SimPosition.extra["hourly_plan"].as_string()).where(
                    SimPosition.extra["hourly_plan"].as_string().in_(candidates),
                    SimPosition.fill_price.is_not(None)))
                for key in used:
                    candidates.pop(key, None)
            observation = str(decision.get("reason_fa") or "")[:700]
            decision["watch_update"] = {"added": candidates, "retired": removed, "observation": observation}
            updates = [f"رصد ساعتی جدید {p['strategy']} {p['direction']} | {p['zone_low']:,.1f} تا {p['zone_high']:,.1f} | {p['expect_fa']}" for p in candidates.values()]
            if removed:
                updates.append("پایان رصد " + "، ".join(removed))
            if updates or alert:
                alert = "\n".join(filter(None, [alert, *updates, observation]))
    async with SessionLocal() as session:
        row = await session.get(HourlyReaction,slot)
        row.run_id = run_id
        row.notice = alert or None
        row.detail = decision
        action = decision.get("action")
        if action == "WAIT":
            row.status = "wait"
        elif action == "ENTER":
            key = decision.get("plan_key")
            if not isinstance(key,str) or key not in plans:
                raise ValueError("unknown_or_consumed_plan")
            plan = plans[key]
            paper = await get_or_create_settings(session)
            runtime = await get_runtime_settings(session)
            if not new_entries_allowed(boundary) or not new_entries_allowed(datetime.now(timezone.utc)):
                row.status = "weekend_new_entries_disabled"
            elif stop_entries:
                row.status = "scenario_paused"
            elif not (await strategy_settings(session)).get(STRATEGIES[plan["strategy"]]) or not paper.auto_open_paper_positions or not paper.initial_balance_set or runtime.paper_trading_paused or runtime.paper_entry_dry_run:
                row.status = "paper_disabled"
            elif int(datetime.now(timezone.utc).timestamp()*1000) >= slot+HOUR:
                row.status = "stale_decision"
            else:
                stop, target = float(plan["stop_reference"]), float(plan["target"])
                row.detail = {**decision, "stop_loss": stop, "take_profit": target}
                if not all(math.isfinite(v) and v>0 for v in (stop,target)) or not decision.get("reason_fa"):
                    raise ValueError("invalid_order_fields")
                row.executed_plan = key
                await session.flush()
                service = SimPositionService()
                from app.services.verified_plan_risk import budget
                price, _ = await service.market.fetch_ticker("BTCUSDT")
                atr_4h = (summary.get("higher_timeframe_setup") or {}).get("atr14_4h")
                if atr_4h and abs(price - stop) < 0.5 * atr_4h:
                    row.executed_plan = None
                    row.status = "wait"
                    row.detail = {**row.detail, "action": "WAIT", "execution_reason": "stop_inside_4h_noise",
                                  "reason_fa": "فاصلهٔ ورود تا ابطال از نصف دامنهٔ واقعی میانگین چهارساعته کمتر است."}
                    await session.commit()
                    return
                risk, reason = await budget(session, paper, SimpleNamespace(direction=plan["direction"],
                    entry_price=price,stop_loss=stop),datetime.now(timezone.utc))
                if not risk:
                    row.executed_plan = None
                    row.status = "wallet_limit"
                    row.detail = {**decision,"execution_reason":reason}
                    await session.commit()
                    return
                # Market and risk lookups may straddle midnight in Tehran.
                if not new_entries_allowed(datetime.now(timezone.utc)):
                    row.executed_plan = None
                    row.status = "weekend_new_entries_disabled"
                    await session.commit()
                    return
                order = OrderRequest("BTCUSDT",plan["direction"],risk["margin"],risk["leverage"],
                    "market",None,stop,target,order_extra={"hourly_plan":key,"hour_close_ms":slot,
                    "four_hour_structural_target": bool(summary.get("higher_timeframe_setup"))})
                try:
                    result = await service.create_order(session, order, commit=False)
                except EntryRewardRiskError as exc:
                    row.executed_plan = None
                    row.status = "net_rr_below_min"
                    row.detail = {**decision, "execution_reason": str(exc)}
                    await session.commit()
                    return
                if result.success and result.payload.get("status")=="open":
                    pos = await service.get_position_by_public_id(session,result.position_id)
                    row.status,row.position_id = "opened",pos.public_id
                    row.notice = (f"پوزیشن آزمایشی {pos.direction} بیت‌کوین باز شد\n"
                        f"استراتژی {plan['strategy']} · {LABELS[plan['strategy']]}\n"
                        f"ناحیه {plan['zone_low']:,.1f} تا {plan['zone_high']:,.1f}\n"
                        f"واکنش یک‌ساعته: {str(decision['reason_fa'])[:600]}\n"
                        f"ورود انجام‌شده {pos.fill_price:,.1f} | هدف {pos.take_profit:,.1f} | حد ضرر {pos.stop_loss:,.1f}")
                else:
                    row.status,row.executed_plan = "unfilled",None
        else:
            raise ValueError("invalid_hourly_action")
        if alert and row.status == "opened":
            row.notice = alert + "\n" + row.notice
        await session.commit()


async def tick():
    if not enabled():
        return
    now = datetime.now(timezone.utc)
    now_ms = int(now.timestamp()*1000)
    await notify_pending(now_ms)
    slot = now_ms//HOUR*HOUR
    async with SessionLocal() as session:
        if await session.get(HourlyReaction,slot) or not (await scheduling_allowed(session))[0]:
            return
    bars = await MarketDataService(get_effective_settings()).fetch_closed_klines("BTCUSDT","1h",151)
    bars = [b for b in bars if b.time_ms+HOUR<=slot]
    if not bars or bars[-1].time_ms+HOUR != slot:
        return
    async with SessionLocal() as session:
        session.add(HourlyReaction(close_ms=slot))
        try:
            await session.commit()
        except IntegrityError:
            return
    try:
        await review_close(slot,bars)
    except Exception as exc:
        async with SessionLocal() as session:
            row = await session.get(HourlyReaction,slot)
            row.status,row.detail = "failed",{"error":type(exc).__name__,"reason":str(exc)[:180]}
            await session.commit()
        raise
    await notify_pending(now_ms)
