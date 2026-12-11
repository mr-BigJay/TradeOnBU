from __future__ import annotations

import asyncio
import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from sqlalchemy import select

from app.config import get_effective_settings
from app.db import SessionLocal
from app.models import AiAnalysisRun, AiProposedSetup
from app.services.ai_analysis_scheduler import get_or_create_settings, record_run_outcome
from app.domain.candles import Candle
from app.services.ai_market_payload import MarketContextError, build_raw_market_payload
from app.services.ai_market_intelligence import load_ai_market_intelligence
from app.services.ai_setup_memory import build_ai_memory_context
from app.services.ai_telegram_summary import build_ai_telegram_caption, build_ai_telegram_summary
from app.services.chart_media import chart_artifact_meta, chart_path_for_run
from app.services.chart_renderer import ChartRenderError, render_ict_chart_png
from app.services.execution_model import ExecutionModel
from app.services.siwc.credentials import get_access_token
from app.services.settings_store import get_plain, get_secret
from app.services.ai_api_reasoning import effective_luna_api_effort
from app.services.siwc.model_profiles import get_model_profile, resolve_model_selection
from app.services.siwc.responses_client import AnalysisResponse, OpenAIResponsesError, stream_analysis_response
from app.services.ai_trader_instructions import ICT_TRADER_INSTRUCTIONS
from app.services.entry_strategies import strategy_settings, shared_strategy_instructions
from app.services.ai_trader_report import finalize_user_report, prepare_structured_for_user_report
from app.services.telegram_notifier import TelegramNotifier

INSTRUCTIONS = ICT_TRADER_INSTRUCTIONS


@dataclass
class _RunDraft:
    persisted: bool = False
    status: str = "failed"
    model_slug: str | None = None
    decision: str | None = None
    report_fa: str | None = None
    structured: dict[str, Any] = field(default_factory=dict)
    validation: dict[str, Any] = field(default_factory=dict)
    telegram_sent: bool = False
    telegram_photo_sent: bool = False
    error_code: str | None = None
    error_detail: str | None = None
    completed_at: datetime | None = None


def _extract_json(text: str) -> dict[str, Any]:
    match = re.search(r"```json\s*(\{.*?\})\s*```", text, re.DOTALL | re.IGNORECASE)
    raw = match.group(1) if match else text.strip()
    if not raw.startswith("{"):
        start = raw.find("{")
        end = raw.rfind("}")
        if start >= 0 and end > start:
            raw = raw[start : end + 1]
    return json.loads(raw)


def _paper_safety_notes(data: dict[str, Any], live: float) -> dict[str, Any]:
    """Objective checks only — never override AI decision."""
    decision = str(data.get("decision", "NO_TRADE")).upper()
    out: dict[str, Any] = {"ok": True, "warnings": [], "paper_action": "none", "ai_decision": decision}
    if decision == "NO_TRADE":
        return out
    if decision not in ("LONG", "SHORT"):
        out["warnings"].append("non_standard_decision_label")
        return out
    if live <= 0:
        out["warnings"].append("missing_live_price")
        return out
    try:
        entry = float(data["entry_price"])
        sl = float(data["stop_loss"])
        tp = float(data["take_profit"])
    except (KeyError, TypeError, ValueError):
        out["warnings"].append("missing_levels")
        return out
    drift = abs(entry - live) / live * 100
    if drift > 2.5:
        out["warnings"].append(f"entry_far_from_live:{drift:.2f}%")
    sl_dist_pct = abs(entry - sl) / entry * 100 if entry > 0 else 0.0
    tp_dist_pct = abs(tp - entry) / entry * 100 if entry > 0 else 0.0
    out["sl_distance_pct"] = round(sl_dist_pct, 4)
    out["tp1_distance_pct"] = round(tp_dist_pct, 4)
    if sl_dist_pct < 0.30:
        if data.get("sl_tight_structural"):
            out["warnings"].append(f"sl_tight_structural:{sl_dist_pct:.3f}%")
        else:
            out["warnings"].append(f"sl_below_guideline_review_noise:{sl_dist_pct:.3f}%")
    elif sl_dist_pct < 0.50:
        out["warnings"].append(f"sl_below_preferred_intraday:{sl_dist_pct:.3f}%")
    if tp_dist_pct < 0.80 and not data.get("tp_liquidity_target"):
        out["warnings"].append(f"tp1_move_small_no_liquidity_target:{tp_dist_pct:.3f}%")
    elif tp_dist_pct < 0.80:
        out["warnings"].append(f"tp1_move_below_guideline:{tp_dist_pct:.3f}%")
    model = ExecutionModel()
    rr = model.calc_rr(decision, entry, sl, tp, "LIMIT", min_net_rr=get_effective_settings().min_net_rr)
    out["net_rr"] = rr.net_rr
    out["acceptable_rr"] = rr.acceptable
    if not rr.acceptable:
        out["warnings"].append("net_rr_below_threshold")
    out["paper_action"] = "ai_proposal_only"
    return out


def _candles_from_payload(market: dict[str, Any], interval: str = "15m") -> list[Candle]:
    tf = (market.get("timeframes") or {}).get(interval) or {}
    rows = tf.get("candles") or []
    out: list[Candle] = []
    for row in rows:
        try:
            out.append(
                Candle(
                    open=float(row["open"]),
                    high=float(row["high"]),
                    low=float(row["low"]),
                    close=float(row["close"]),
                    time_ms=int(row["time_ms"]),
                    volume=float(row["volume"]) if row.get("volume") is not None else None,
                )
            )
        except (KeyError, TypeError, ValueError):
            continue
    return out


def _levels_for_chart(structured: dict[str, Any]) -> dict[str, Any] | None:
    summary = structured.get("analyst_summary") or {}
    if "hourly_watch" in summary:
        return None  # Hourly fills are reported separately with their actual execution prices.
    decision = str(structured.get("decision", "NO_TRADE")).upper()
    if decision not in ("LONG", "SHORT"):
        plan = structured.get("verified_trade_plan") or {}
        result = ((structured.get("_artifacts") or {}).get("strategy_persistence") or {}).get(structured.get("strategy_id")) or {}
        if result.get("chart_levels"):
            return result["chart_levels"]
        if plan and all(plan.get(k) for k in ("entry", "stop", "target")) and (structured.get("analyst_summary") or result.get("created") or result.get("updated")):
            levels = {"entry": plan["entry"], "stop_loss": plan["stop"], "take_profit": plan["target"]}
            from app.services.breakout_boundaries import chart_zone
            levels.update(chart_zone(plan))
            levels["analytical_only"] = not (result.get("created") or result.get("updated"))
            return levels
        forecasts = (structured.get("analyst_summary") or {}).get("forecast_scenarios") or []
        if forecasts and forecasts[0].get("level"):
            item = forecasts[0]
            return {"forecast": item}
        return None
    try:
        return {
            "entry": float(structured["entry_price"]),
            "stop_loss": float(structured["stop_loss"]),
            "take_profit": float(structured["take_profit"]),
        }
    except (KeyError, TypeError, ValueError):
        return None


def _merge_artifacts(structured: dict[str, Any], artifacts: dict[str, Any]) -> dict[str, Any]:
    merged = dict(structured)
    base = dict(merged.get("_artifacts") or {})
    for key, value in artifacts.items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            nested = dict(base[key])
            nested.update(value)
            base[key] = nested
        else:
            base[key] = value
    merged["_artifacts"] = base
    return merged


def _chart_overlays_from_ai(structured: dict[str, Any]) -> dict[str, Any]:
    raw = structured.get("chart_overlays")
    overlays = dict(raw) if isinstance(raw, dict) else {}
    overlays["major_zones"] = (structured.get("analyst_summary") or {}).get("outlook_major_levels") or []
    overlays["hourly_watch"] = (structured.get("analyst_summary") or {}).get("hourly_watch") or {}
    overlays["market_scenario"] = (structured.get("analyst_summary") or {}).get("market_scenario") or {}
    summary = structured.get("analyst_summary") or {}
    overlays["forecast_scenarios"] = summary.get("forecast_scenarios") or []
    overlays["chart_patterns"] = list(summary.get("chart_patterns") or []) + list(summary.get("recent_broken_drawings") or [])
    return overlays


async def _generate_chart_for_run(
    *,
    run_id: int,
    symbol: str,
    market_payload: dict[str, Any],
    structured: dict[str, Any],
    live: float,
    decision: str,
    analyzed_at: datetime,
    hourly_chart=None,
) -> tuple[Path | None, dict[str, Any]]:
    try:
        chart_path = chart_path_for_run(run_id)
        interval = "1h" if "analyst_summary" in structured else "15m"
        candles = hourly_chart if interval == "1h" and hourly_chart else _candles_from_payload(market_payload, interval)
        overlays = _chart_overlays_from_ai(structured)
        trade_levels = _levels_for_chart(structured)
        try:
            await asyncio.to_thread(
                render_ict_chart_png,
                output_path=chart_path,
                symbol=symbol,
                interval=interval,
                candles=candles,
                overlays=overlays,
                live_price=live,
                decision=decision,
                trade_levels=trade_levels,
                analyzed_at=analyzed_at,
            )
        except ChartRenderError as exc:
            return None, _merge_artifacts(structured, {"chart": chart_artifact_meta(run_id, error=str(exc))})
        except Exception as exc:
            return None, _merge_artifacts(
                structured,
                {"chart": chart_artifact_meta(run_id, error=f"render_failed:{exc}")},
            )

        meta = chart_artifact_meta(run_id)
        meta["generated_at"] = analyzed_at.isoformat()
        return chart_path, _merge_artifacts(structured, {"chart": meta})
    except Exception as exc:
        return None, _merge_artifacts(
            structured,
            {"chart": chart_artifact_meta(run_id, error=f"unexpected:{exc}")},
        )


async def _deliver_ai_telegram(
    *,
    draft: _RunDraft,
    symbol: str,
    live: float,
    chart_path: Path | None,
    analyzed_at: datetime,
    four_hour_bars=None,
) -> None:
    if not draft.report_fa:
        return

    try:
        notifier = TelegramNotifier()
    except Exception as exc:
        draft.structured = _merge_artifacts(
            draft.structured,
            {"telegram": {"notifier_error": str(exc)[:500]}},
        )
        return

    if not notifier.enabled:
        return

    if draft.structured.get("analyst_summary") and not (draft.structured["analyst_summary"].get("ai_direct_paper") or {}).get("enabled"):
        from app.services.analyst_brief_report import telegram_analyst_brief
        from app.domain.tehran_time import format_tehran
        full_text = telegram_analyst_brief(draft.structured, symbol=symbol, live=live, analyzed_at=analyzed_at)
        from app.services.telegram_message_format import format_persian_report_for_telegram
        caption = format_persian_report_for_telegram(f"نمودار {symbol} | زمان تهران {format_tehran(analyzed_at)}")
    else:
        full_text = build_ai_telegram_summary(
            symbol=symbol, live=live, decision=draft.decision, structured=draft.structured,
            validation=draft.validation, report_fa=draft.report_fa, analyzed_at=analyzed_at,
        )
        decisions = (draft.structured.get("_artifacts") or {}).get("strategy_persistence") or {}
        notes = [item["idea_fa"] for item in decisions.values() if item.get("idea_fa")]
        if notes:
            full_text = "\n".join(notes) + "\n\n" + full_text
        caption = build_ai_telegram_caption(
            symbol=symbol, live=live, decision=draft.decision, structured=draft.structured,
            validation=draft.validation, analyzed_at=analyzed_at,
        )
    telegram_meta: dict[str, Any] = {"delivery_mode": "full_text"}

    if four_hour_bars and draft.structured.get("analyst_summary"):
        try:
            summary = draft.structured["analyst_summary"]
            overview = {
                "hourly_watch": summary.get("hourly_watch") or {},
                "forecast_scenarios": summary.get("forecast_scenarios") or [],
                "major_zones": [z for z in summary.get("outlook_major_levels") or []
                                if z.get("timeframe") == "4h"],
                "chart_patterns": [p for p in summary.get("chart_patterns") or []
                                   if p.get("timeframe") == "4h"],
                "market_scenario": summary.get("market_scenario") or {},
            }
            with TemporaryDirectory() as directory:
                path = Path(directory) / "BTCUSDT-4h.png"
                await asyncio.to_thread(
                    render_ict_chart_png, output_path=path, symbol=symbol, interval="4h",
                    candles=four_hour_bars[-240:], overlays=overview, live_price=live,
                    decision="MARKET OVERVIEW", trade_levels=None, analyzed_at=analyzed_at,
                )
                if chart_path is not None and chart_path.is_file():
                    entry_id, overview_id = await notifier.send_chart_album(chart_path, path, caption)
                    draft.telegram_photo_sent = True
                    telegram_meta["photo_message_id"] = entry_id
                else:
                    overview_id = await notifier.send_photo_file(path, f"{symbol} | نمای کلی چهارساعته")
            telegram_meta["overview_photo_message_id"] = overview_id
            if overview_id is None:
                telegram_meta["overview_photo_error"] = "send_photo_failed"
        except Exception as exc:
            telegram_meta["overview_photo_error"] = str(exc)[:500]

    elif chart_path is not None:
        try:
            if chart_path.is_file():
                photo_id = await notifier.send_photo_file(chart_path, caption)
                draft.telegram_photo_sent = photo_id is not None
                telegram_meta["photo_message_id"] = photo_id
                if photo_id is None:
                    telegram_meta["photo_error"] = "send_photo_failed"
        except Exception as exc:
            telegram_meta["photo_error"] = str(exc)[:500]

    # A photo caption is limited to 1024 UTF-16 units. Always deliver the full
    # four-hour outlook as a separate text message, even when the chart succeeds.
    try:
        text_id = await notifier.send_ai_report(full_text)
        telegram_meta["text_message_id"] = text_id
        telegram_meta["text_message_ids"] = [text_id] if text_id is not None else []
        telegram_meta["text_part_count"] = 1
        telegram_meta["full_text_sent"] = text_id is not None
        if text_id is None:
            telegram_meta["text_error"] = "send_message_failed"
    except Exception as exc:
        telegram_meta["text_error"] = str(exc)[:500]

    draft.telegram_sent = draft.telegram_photo_sent or bool(telegram_meta.get("overview_photo_message_id")) or bool(telegram_meta.get("full_text_sent"))
    if draft.telegram_photo_sent:
        telegram_meta["delivery_mode"] = "album_plus_full_text" if telegram_meta.get("overview_photo_message_id") else "photo_plus_full_text"

    draft.structured = _merge_artifacts(draft.structured, {"telegram": telegram_meta})


async def _create_run_record(*, trigger: str) -> int:
    async with SessionLocal() as session:
        run = AiAnalysisRun(
            status="running",
            trigger=trigger,
            is_ai=True,
            started_at=datetime.now(timezone.utc),
        )
        session.add(run)
        await session.commit()
        await session.refresh(run)
        return run.id


async def _persist_run_draft(run_id: int, draft: _RunDraft, *, symbol: str) -> AiAnalysisRun:
    completed = draft.completed_at or datetime.now(timezone.utc)
    async with SessionLocal() as session:
        run = (
            await session.execute(select(AiAnalysisRun).where(AiAnalysisRun.id == run_id))
        ).scalar_one()
        run.status = draft.status
        run.model_slug = draft.model_slug
        run.decision = draft.decision
        structured = draft.structured or {}
        run.final_ai_decision = str(structured.get("final_ai_decision") or draft.decision or "NO_TRADE").upper()
        run.setup_mode = str(structured.get("setup_mode") or "flat").lower()
        run.report_fa = draft.report_fa
        run.structured = draft.structured
        run.is_ai = not bool(draft.validation.get("api_skipped"))
        run.validation = draft.validation
        run.telegram_sent = draft.telegram_sent
        run.error_code = draft.error_code
        run.error_detail = draft.error_detail
        run.completed_at = completed
        setup_row: AiProposedSetup | None = None
        if draft.status.startswith("completed") and draft.structured:
            mi_ctx = ((draft.structured or {}).get("_artifacts") or {}).get("market_intelligence_context")
            from app.services.strategy_candidates import persist_strategy_candidates

            candidate_rows, candidate_results = await persist_strategy_candidates(
                session,
                run_id=run_id,
                symbol=symbol,
                structured=draft.structured,
                market_intelligence=mi_ctx if isinstance(mi_ctx, dict) else None,
            )
            primary = draft.structured.get("strategy_id", "ict_reversal")
            primary = primary if isinstance(primary, str) else "unknown_entry_strategy"
            setup_row = candidate_rows.get(primary)
            setup_meta = candidate_results.get(primary, {"skipped": True, "reason": "unknown_entry_strategy"})
            draft.structured = _merge_artifacts(draft.structured, {
                "setup_persistence": setup_meta,
                "strategy_persistence": candidate_results,
            })
            run.structured = draft.structured
        cfg = await get_or_create_settings(session)
        record_run_outcome(cfg, run.status, draft.error_detail, trigger=run.trigger or "scheduled")
        if setup_row is not None and draft.status.startswith("completed"):
            draft.structured = _merge_artifacts(
                draft.structured,
                {
                    "opportunity": {
                        "setup_id": setup_row.setup_id,
                        "lifecycle_state": setup_row.lifecycle_state,
                        "setup_mode": setup_row.setup_mode,
                        "note": "Paper execution deferred to opportunity monitor until READY + objective confirmations.",
                    }
                },
            )
            run.structured = draft.structured
        await session.commit()
        await session.refresh(run)
        return run


def _response_audit(analysis):
    return {'requested_model':analysis.requested_model,
            'requested_reasoning_effort':analysis.requested_reasoning_effort,
            'confirmed_reasoning_effort':analysis.confirmed_reasoning_effort,
            'response_model':analysis.response_model, 'response_id':analysis.response_id,
            'response_metadata':analysis.response_metadata,
            'response_text':analysis.text[:32000]}


async def _execute_inference(*, run_id: int, trigger: str, model_override: str | None) -> _RunDraft:
    settings = get_effective_settings()
    symbol = settings.default_symbol
    draft = _RunDraft()
    response_audit = None
    analyst_payload_audit = None
    async with SessionLocal() as session:
        provider = await get_plain(session, "ai", "provider", settings.ai_provider)
        stored_key = await get_secret(session, "ai", "openai_api_key")
        stored_api_effort = await get_plain(session, "ai", "api_reasoning_effort", "high")
    if provider == "openai_api":
        # Paid API requires no OAuth/Subscription Sharing credentials.
        token = stored_key or settings.openai_api_key.strip()
        if not token:
            draft.error_code = "openai_api_key_missing"
            draft.error_detail = "OpenAI API key is not configured on the server"
            draft.completed_at = datetime.now(timezone.utc)
            return draft
        # Paid API model stays on Luna; effort is independent from SIWC.
        requested_model = model_override or "gpt-6-luna"
        if requested_model != "gpt-6-luna":
            draft.error_code = "model_not_supported"
            draft.error_detail = "Unsupported API model override"
            draft.completed_at = datetime.now(timezone.utc)
            return draft
        model = "gpt-6-luna"
        reasoning_effort = effective_luna_api_effort(stored_api_effort)
    else:
        async with SessionLocal() as session:
            token, cred, err = await get_access_token(session)
            preferred_model = cred.preferred_model if cred and get_model_profile(cred.preferred_model) else None
            await session.commit()

        if err or not token:
            draft.error_code = err or "not_connected"
            draft.error_detail = "ChatGPT plan not connected"
            draft.completed_at = datetime.now(timezone.utc)
            return draft

        requested_model = model_override or preferred_model or settings.ai_analysis_model
        profile = get_model_profile(requested_model)
        if profile is None:
            draft.error_code = "model_not_supported"
            draft.error_detail = f"Model {requested_model} is not an allowed ICT analysis model"
            draft.completed_at = datetime.now(timezone.utc)
            return draft
        model, reasoning_effort = resolve_model_selection(
            model_override or preferred_model,
            settings.ai_analysis_model,
            settings.ai_reasoning_effort,
        )

    draft.model_slug = model
    try:
        from app.services.market_data import MarketDataService

        market_svc = MarketDataService(settings)
        from app.services import multi_setup_analyst as analyst
        channel_history = [] if analyst.enabled() else None
        hourly_chart = []
        market_payload, live, candles_by_interval = await build_raw_market_payload(
            symbol, settings, market=market_svc, hourly_chart=hourly_chart, channel_history=channel_history
        )
        from app.services import verified_trade_plan as verified
        from app.services import multi_setup_analyst as analyst
        analyst_mode=analyst.enabled()
        observed_ms=int(datetime.now(timezone.utc).timestamp()*1000)
        compact_retry = False
        evidence=[];analyst_slot=None
        verified_candidates, verified_diagnostics, verified_audit = [], {}, {}
        if analyst_mode:
            from app.services.position.settings_service import get_or_create_settings as paper_settings
            if symbol!='BTCUSDT':raise ValueError('unsupported_symbol')
            evidence=analyst.catalog(candles_by_interval,observed_ms)
            outlook_major_levels=analyst.select_major_levels(evidence,candles_by_interval)
            async with SessionLocal() as candidate_session:
                costs=await paper_settings(candidate_session)
                allowed,analyst_slot=await analyst.review_allowed(candidate_session,datetime.now(timezone.utc))
                if allowed and trigger == "scheduled":
                    slot_start = datetime.fromtimestamp(analyst_slot / 1000, timezone.utc)
                    prior = await candidate_session.scalar(select(AiAnalysisRun).where(
                        AiAnalysisRun.started_at >= slot_start, AiAnalysisRun.trigger == "scheduled",
                        AiAnalysisRun.error_code == "response_incomplete",
                    ).order_by(AiAnalysisRun.id.desc()).limit(1))
                    compact_retry = prior is not None and analyst.exhausted_scheduled_review(prior)
                    if compact_retry and reasoning_effort in ("medium", "high", "xhigh", "max"):
                        reasoning_effort = "low"
                await candidate_session.commit()
            if not allowed:
                draft.structured=verified.flat('بررسی این بازهٔ چهار‌ساعته قبلاً انجام شده است.')
                draft.status='completed';draft.decision='NO_TRADE'
                draft.validation={'api_skipped':True,'reason':'analyst_slot_already_attempted'}
                draft.report_fa=finalize_user_report(draft.structured,symbol=symbol,live=live)
                draft.completed_at=datetime.now(timezone.utc)
                return draft
        if verified.enabled() and not analyst_mode:
            from app.services.position.settings_service import get_or_create_settings as paper_settings
            async with SessionLocal() as candidate_session:
                costs = await paper_settings(candidate_session)
                verified_candidates, verified_diagnostics = verified.build_candidates(
                    candles_by_interval, costs, int(datetime.now(timezone.utc).timestamp()*1000), live, audit=verified_audit)
                if not (await strategy_settings(candidate_session)).get('ict_reversal'):
                    verified_candidates, verified_diagnostics = [], {'strategy_disabled': 1}
                if symbol != 'BTCUSDT':
                    verified_candidates, verified_diagnostics = [], {'unsupported_symbol': 1}
                for tf, step in (('1m', 60000), ('4h', 14400000)):
                    if not verified.valid_bars(candles_by_interval.get(tf, []), step,
                            int(datetime.now(timezone.utc).timestamp()*1000), 20):
                        verified_candidates = []
                        verified_diagnostics['invalid_or_stale_'+tf] = 1
                if verified_candidates:
                    verified_candidates, skip_reason = await verified.unreviewed_candidates(
                        candidate_session, verified_candidates, datetime.now(timezone.utc))
                    if skip_reason:
                        verified_diagnostics[skip_reason] = 1
                await candidate_session.commit()
            if not verified_candidates:
                draft.structured = verified.flat('ستاپ کندلی معتبر برای بررسی API وجود ندارد.', verified_diagnostics)
                draft.structured['verified_plan_review']['candidate_audit'] = verified_audit
                draft.report_fa = finalize_user_report(draft.structured, symbol=symbol, live=live)
                draft.structured['report_fa'] = draft.report_fa
                draft.decision = 'NO_TRADE'
                draft.status = 'completed'
                draft.validation = {'ok': True, 'api_skipped': True, 'reason': 'no_verified_candidate',
                                    'diagnostics': verified_diagnostics, 'candidate_audit': verified_audit}
                draft.completed_at = datetime.now(timezone.utc)
                return draft
        async with SessionLocal() as session:
            enabled_strategies = await strategy_settings(session)
            memory = await build_ai_memory_context(
                session,
                symbol=symbol,
                candles_by_interval=candles_by_interval,
                market=market_svc,
            )
            # Public exchange evidence is optional and must never block ICT analysis.
            market_intelligence = await load_ai_market_intelligence(session, symbol=symbol)
            await session.commit()

        from app.services.strategy_features import strategy_features

        from app.services import structure_shadow
        shadow_candidates = []
        if not verified.enabled() and structure_shadow.enabled() and enabled_strategies.get("ict_reversal") and symbol == "BTCUSDT":
            async with SessionLocal() as shadow_session:
                shadow_candidates = await structure_shadow.reviewable(shadow_session)
        features = strategy_features(candles_by_interval)
        user_payload = json.dumps(
            {
                "market": market_payload,
                "strategy_features": features,
                "verified_candidates": verified_candidates,
                **({"shadow_candidates": shadow_candidates} if shadow_candidates else {}),
                "memory": memory,
                "market_intelligence": market_intelligence,
                "requested_inference": {
                    "model": model,
                    "reasoning_effort": reasoning_effort,
                    "trigger": trigger,
                },
            },
            ensure_ascii=False,
        )
        if analyst_mode:
            from app.services.analyst_payload import build_analyst_payload
            from app.services.analyst_regime import executable_regime
            from app.services import ai_direct_paper

            direct_requested = False  # A/B/C strategies, not independent AI-direct trades
            analyst_instructions = (
                analyst.INSTRUCTIONS + ai_direct_paper.DIRECT_INSTRUCTIONS
                if direct_requested else analyst.INSTRUCTIONS
            )
            from app.services import hourly_reaction, hourly_playbook
            if hourly_reaction.enabled():
                analyst_instructions += hourly_playbook.PLAN_PROMPT
            from app.services.analyst_feasibility import build_execution_feasibility
            feasibility = build_execution_feasibility(
                evidence, candles_by_interval, costs, observed_ms, enabled_strategies)
            async with SessionLocal() as prior_session:
                previous = (await prior_session.execute(select(AiAnalysisRun.structured).where(
                    AiAnalysisRun.id < run_id,
                    AiAnalysisRun.status.in_(("completed", "completed_with_warnings")),
                    AiAnalysisRun.structured["analyst_summary"]["forecast_scenarios"].as_string().is_not(None)
                ).order_by(AiAnalysisRun.id.desc()).limit(1))).scalar_one_or_none()
            from app.services.analyst_outlook import review_previous
            prior_review = review_previous(previous, candles_by_interval["5m"], observed_ms)
            from app.services.pattern_memory import update_drawings
            from app.services.chart_patterns import pattern_context
            triangles = [
                {"timeframe": p["timeframe"], "kind": "triangle",
                 **{side: [t for t, _ in p[side]["anchors"]] for side in ("upper", "lower")}}
                for p in pattern_context({tf: candles_by_interval.get(tf, []) for tf in ("1h","4h")}, observed_ms)
                if p["kind"] == "triangle" and p["position"] not in ("above","below")
            ]
            drawings = update_drawings(previous, triangles, candles_by_interval, observed_ms)
            patterns = drawings["active"]
            from app.services.ict_structure import find_swings
            four_hour_bars = [bar for bar in (channel_history or candles_by_interval.get("4h", []))
                              if bar.time_ms + 14_400_000 <= observed_ms]
            from app.services.market_scenario import broad_channel, channel_cutoff, channel_triangle, review as review_scenario
            swings = find_swings(four_hour_bars, left=3, right=3)
            channel = next((p for p in patterns if p["timeframe"] == "4h"
                            and p["kind"].endswith("_channel")), None)
            if channel is not None and channel.get("span_scoring_version") != 2:
                patterns.remove(channel)
                channel = None  # Refit geometry saved by the previous detector once.
            if channel is None:
                from app.services.daily_outlook_data import aggregate_complete
                from app.services.verified_trade_plan import trend
                daily = trend(aggregate_complete(four_hour_bars, days=1, now_ms=observed_ms))
                candidate = broad_channel(four_hour_bars, swings, since=channel_cutoff(drawings), daily=daily, allow_provisional=True)
                if candidate:
                    cutoff = drawings["replacement_after"].get("4h:"+candidate["kind"], 0)
                    if max(candidate[k]["anchors"][-1][0] for k in ("upper","lower")) > cutoff:
                        channel = candidate
                        patterns.append(channel)
            if channel and channel.get("stage") != "provisional" and not any(p["kind"]=="triangle" and p["timeframe"]=="4h" for p in patterns):
                triangle = channel_triangle(channel, four_hour_bars, swings,
                                            drawings["replacement_after"].get("4h:triangle",0))
                if triangle:
                    patterns.append(triangle)
            from app.services.market_scenario import recent_channel_breaks, hourly_break_watch
            broken_drawings = recent_channel_breaks(previous, drawings, four_hour_bars, swings)
            from app.services.compression_reversal import follow
            prior_summary = (previous or {}).get("analyst_summary") or {}
            from app.services.correction_channel import correction_watch
            correction = correction_watch(prior_summary.get("correction_watch"), broken_drawings,
                hourly_chart or candles_by_interval.get("1h", []), four_hour_bars, observed_ms)
            analyst_instructions += "\nReview correction_watch. Preserve the broken parent as historical context. Report in Persian whether an opposite hourly corrective channel is forming, tracking, or price returned to the parent. Use its frozen anchors only when tracking. A correction alone does not establish a macro reversal or authorize entry."
            reversals = follow(prior_summary.get("compression_watch"),
                               patterns + drawings["ended"] + broken_drawings,
                               candles_by_interval.get("1h", []), observed_ms)
            analyst_instructions += "\nReview compression_watch: a reclaimed failed break followed by an opposite close shifts the local watch direction. Consider a prospective C retest of the opposite edge; preserve structural risk rules."
            for item in patterns:
                if item["timeframe"] == "4h" and item["kind"].endswith("_channel"):
                    hourly_break_watch(item, candles_by_interval.get("1h", []), observed_ms)
            scenario = review_scenario(previous, four_hour_bars, swings, channel if channel and channel.get("stage") != "provisional" else None, observed_ms)
            from app.services.analyst_events import enrich
            scenario["event"] = await enrich(scenario["event"], observed_ms)
            if len(four_hour_bars) >= 16 and scenario["event"]["status"] != "pause":
                from app.services.verified_trade_plan import atr
                baseline = atr(four_hour_bars[:-1])
                latest = four_hour_bars[-1]
                if baseline and abs(latest.close-four_hour_bars[-2].close) >= 2.5*baseline:
                    scenario["event"].update(status="pause", title="جهش قیمت در کندل بستهٔ چهارساعته",
                                             source="Bitunix BTCUSDT 4h")
            channel_swings = [
                {"time_ms": swing.time_ms, "kind": swing.kind, "price": swing.price}
                for swing in swings
            ]
            from app.services.horizontal_zone_memory import snapshot
            from app.services.long_term_context import load_context
            long_term = await load_context(market_svc, symbol, observed_ms, previous)
            from app.services.strategy_features import ema_band_context
            ema_context = {
                "1h": ema_band_context(hourly_chart or candles_by_interval.get("1h", []), 3_600_000, observed_ms),
                "4h": ema_band_context(four_hour_bars, 14_400_000, observed_ms),
            }
            from app.services.daily_outlook_data import aggregate_complete
            from app.services.verified_trade_plan import atr
            daily_bars = aggregate_complete(four_hour_bars, days=1, now_ms=observed_ms)
            setup_context = {"columns": ["open_time_ms", "open", "high", "low", "close"],
                             "atr14_4h": atr(four_hour_bars)}
            for interval, bars in (("1d", daily_bars[-14:]), ("4h", four_hour_bars[-18:])):
                setup_context[interval] = [[b.time_ms, b.open, b.high, b.low, b.close] for b in bars]
            market_payload["higher_timeframe_setup"] = setup_context
            market_payload["ema_band_context"] = ema_context
            market_payload["long_term_context"] = long_term
            analyst_instructions += (
                "\nRead the closed monthly and weekly OHLC in market.long_term_context. "
                "In market_summary_fa briefly state the monthly and weekly directions with price evidence, "
                "and whether the four-hour scenario aligns or is corrective. These frames give context, "
                "not a new entry veto or an independent reason to replace an active scenario. "
                "If unavailable say so; do not infer missing history."
            )
            if compact_retry:
                analyst_instructions += (
                    "\nRecovery after output limit: reason briefly and return the complete required JSON. "
                    "Use short Persian sentences and omit repeated explanations. Keep all required fields."
                )
            horizontal_zones = snapshot(previous, outlook_major_levels, candles_by_interval.get("1h", []), observed_ms)
            analyst_instructions += "\nProvisional channel edge bands can seed hourly watches. Require the strategy reaction for entry; proximity alone is insufficient."
            user_payload, analyst_payload_audit = build_analyst_payload(
                market={**market_payload, "correction_watch": correction, "compression_watch": reversals, "horizontal_zones": horizontal_zones, "previous_hourly_watch": ((previous or {}).get("analyst_summary") or {}).get("hourly_watch", {}), "market_scenario":scenario, "channel_swings_4h": channel_swings, "previous_review": prior_review, "chart_patterns": patterns, "ended_patterns": drawings["ended"], "recent_broken_drawings": broken_drawings},
                evidence_catalog=evidence,
                outlook_major_levels=outlook_major_levels,
                market_intelligence=market_intelligence,
                strategy_features=features,
                enabled_strategies=enabled_strategies,
                execution_regime=executable_regime(candles_by_interval),
                direct_paper_execution=(
                    ai_direct_paper.execution_context(costs, reference_price=live)
                    if direct_requested else None
                ),
                instructions=analyst_instructions,
                execution_feasibility=feasibility,
            )
        elif verified.enabled():
            # No old narratives or competing discretionary plans in the reviewer input.
            from app.services.poi_context import market_zones
            market_payload['poi_context'] = market_zones(candles_by_interval)
            user_payload = json.dumps({'market': market_payload, 'verified_candidates': verified_candidates,
                                       'market_intelligence': market_intelligence, 'strategy_features': features}, ensure_ascii=False)
        verified_review_meta = {}
        if verified.enabled():
            verified_review_meta = {'version': analyst.VERSION if analyst_mode else verified.VERSION, 'api_attempted': True,
                'opportunity_ids': [c['opportunity_id'] for c in verified_candidates],
                'diagnostics': verified_diagnostics, 'candidate_audit': verified_audit}
            draft.structured = verified.flat('بررسی API آغاز شد')
            draft.structured['verified_plan_review'] = verified_review_meta
            if analyst_mode:
                draft.structured['analyst_review']={'slot_ms':analyst_slot,'version':analyst.VERSION,'api_attempted':True,
                    'payload_sizes':analyst_payload_audit}
            # Journal the attempt BEFORE network I/O, so a worker crash cannot
            # bypass deduplication or reset the daily paid-call budget.
            async with SessionLocal() as review_session:
                review_run = await review_session.get(AiAnalysisRun, run_id)
                if review_run is None:
                    raise RuntimeError('analysis_run_missing_before_review')
                review_run.structured = draft.structured
                await review_session.commit()
        from app.services import ai_direct_paper
        direct_mode = False  # A/B/C alone may submit paper positions
        analysis: AnalysisResponse = await stream_analysis_response(
            token,
            model=model,
            instructions=(analyst_instructions if analyst_mode else verified.REVIEW_INSTRUCTIONS if verified.enabled() else shared_strategy_instructions(INSTRUCTIONS, enabled_strategies) + (structure_shadow.REVIEW if shadow_candidates else "")),
            user_input=user_payload,
            reasoning_effort=reasoning_effort,
            timeout=settings.ai_response_timeout_seconds,
            **({"max_output_tokens":25000} if analyst_mode else {}),
        )
        # Record provider usage before JSON/schema validation can fail.
        response_audit = _response_audit(analysis)
        if analyst_payload_audit is not None:
            tokens = (analysis.response_metadata or {}).get("usage") or {}
            analyst_payload_audit["provider_usage"] = {
                "input_tokens": tokens.get("input_tokens"),
                "output_tokens": tokens.get("output_tokens"),
                "cached_tokens": (tokens.get("input_tokens_details") or {}).get("cached_tokens"),
                "cache_write_tokens": (tokens.get("input_tokens_details") or {}).get("cache_write_tokens"),
                "measurement_note": "Only total input tokens come from provider; section shares are measured characters.",
            }
        draft.structured = _merge_artifacts(draft.structured, {'inference':response_audit})
        structured = _extract_json(analysis.text)
        direct_proposal = structured.get("trade_now") if direct_mode else None
        if analyst_mode:
            proposals = structured.get("new_drawings")
            drawings = update_drawings(previous, (proposals[:6] if isinstance(proposals,list) else []),
                                       candles_by_interval, observed_ms)
            for triangle in patterns:
                if triangle["kind"] == "triangle" and not any(
                    p["kind"] == "triangle" and p["timeframe"] == triangle["timeframe"] for p in drawings["active"]
                ):
                    drawings["active"].append(triangle)
            # Use exactly one primary channel. A new AI drawing must be based
            # on the market structure formed since the last confirmed break.
            cutoff = max([channel_cutoff(drawings)] + [p["as_of_ms"] for p in broken_drawings
                         if p["kind"].endswith("_channel")])
            if cutoff:
                drawings["replacement_after"]["4h:descending_channel"] = cutoff
                drawings["replacement_after"]["4h:ascending_channel"] = cutoff
            drawings["active"] = ([channel] if channel else []) + [
                p for p in drawings["active"] if not (p["timeframe"]=="4h" and p["kind"].endswith("_channel"))]
            hourly_watch = hourly_playbook.watch_plans(structured.get("hourly_watch"), candles_by_interval)
            reasons = structured.get("watch_reasons_fa")
            reasons = reasons if isinstance(reasons, dict) else {}
            structured=analyst.compile_response(structured,evidence,candles_by_interval,costs,
                int(datetime.now(timezone.utc).timestamp()*1000),observed_ms,enabled_strategies,
                outlook_major_levels=outlook_major_levels,
                execution_feasibility=feasibility, market_scenario=scenario)
            if hourly_reaction.enabled():
                structured["analyst_summary"]["hourly_watch"] = hourly_watch
                structured["analyst_summary"]["watch_strategy_enabled"] = {
                    key: bool(enabled_strategies.get(strategy))
                    for key, strategy in hourly_playbook.STRATEGIES.items()
                }
                structured["analyst_summary"]["watch_reasons_fa"] = {
                    key: " ".join(reasons[key].split())[:220] for key in hourly_playbook.LABELS
                    if isinstance(reasons.get(key), str) and reasons[key].strip()
                }
            structured["analyst_summary"]["higher_timeframe_setup"] = setup_context
            structured["analyst_summary"]["ema_band_context"] = ema_context
            structured["analyst_summary"]["long_term_context"] = long_term
            structured["analyst_summary"]["horizontal_zones"] = horizontal_zones
            structured["analyst_summary"]["market_scenario"] = scenario
            structured["analyst_summary"]["recent_broken_drawings"] = broken_drawings
            structured["analyst_summary"]["correction_watch"] = correction
            structured["analyst_summary"]["compression_watch"] = reversals
            structured["analyst_summary"]["drawing_memory"] = drawings
            structured["analyst_summary"]["chart_patterns"] = drawings["active"]
            structured["analyst_summary"]["previous_review"] = prior_review
            structured["analyst_summary"]["execution_feasibility"] = feasibility
            if direct_mode:
                structured["analyst_summary"]["ai_direct_proposal"] = (
                    direct_proposal if isinstance(direct_proposal, dict) else None
                )
            structured['analyst_review']={'slot_ms':analyst_slot,'version':analyst.VERSION,'api_attempted':True,
                'payload_sizes':analyst_payload_audit}
            verified_review_meta['candidate_audit']={'candidate_count':structured['analyst_summary']['accepted']}
            structured['verified_plan_review']=verified_review_meta
        elif verified.enabled():
            structured = verified.apply_review(structured, verified_candidates,
                int(datetime.now(timezone.utc).timestamp()*1000))
            structured['verified_plan_review'] = verified_review_meta
        review = structure_shadow.validate_review(shadow_candidates, structured.pop("shadow_review", None))
        structured = prepare_structured_for_user_report(structured)
        if analyst_mode:
            # The model still receives the *complete* evidence/indicator payload.
            # Only the user-visible analyst report is compact. Every signed
            # A/B/C trade level, strategy candidate and forecast remains in
            # structured JSON and passes through the unchanged paper gates.
            from app.services.analyst_brief_report import compact_analyst_report_fa
            structured["report_fa"] = compact_analyst_report_fa(structured, live=live)
        else:
            structured["report_fa"] = finalize_user_report(
                structured, symbol=symbol, live=live
            )
        safety = _paper_safety_notes(structured, live)
        draft.decision = str(structured.get("decision", "NO_TRADE")).upper()
        draft.report_fa = structured["report_fa"]
        draft.structured = structured
        draft.validation = safety
        draft.status = "completed"
        if safety.get("warnings"):
            draft.status = "completed_with_warnings"
            draft.error_code = "safety_warning"
            draft.error_detail = ",".join(safety["warnings"])

        from app.services.strategy_timing_review import review_recent_patterns

        timing_review = review_recent_patterns(structured, candles_by_interval.get("5m", []))
        inference_meta = {
            "enabled_strategies": enabled_strategies,
            "strategy_prompt_version": analyst.PROMPT_VERSION if analyst_mode else 2,
            "provider": provider,
            "requested_model": analysis.requested_model,
            "requested_reasoning_effort": analysis.requested_reasoning_effort,
            "confirmed_reasoning_effort": analysis.confirmed_reasoning_effort,
            "response_model": analysis.response_model,
            "response_id": analysis.response_id,
            "response_metadata": analysis.response_metadata,
        }
        draft.structured = _merge_artifacts(
            draft.structured,
            {
                "inference": inference_meta,
                "market_intelligence_context": market_intelligence,
                "strategy_features": features,
                **({"analyst_evidence_catalog": evidence, "analyst_payload": analyst_payload_audit} if analyst_mode else {}),
                "strategy_timing_review": timing_review,
                **({"structure_shadow": review} if shadow_candidates else {}),
            },
        )

        analyzed_at = datetime.now(timezone.utc)
        if verified.enabled():
            # Make approved opportunities visible to the independent monitor
            # before chart rendering or Telegram network latency can consume entry.
            draft.completed_at = analyzed_at
            await _persist_run_draft(run_id, draft, symbol=symbol)
            draft.persisted = True
            if direct_mode:
                try:
                    from app.services.ai_direct_paper import execute_direct_paper
                    # Fresh post-inference ticker; no replaying a stale model price.
                    execution_price, _ = await market_svc.fetch_ticker(symbol)
                    async with SessionLocal() as direct_session:
                        direct_result = await execute_direct_paper(
                            direct_session,
                            run_id=run_id,
                            proposal=direct_proposal,
                            reference_price=live,
                            current_price=execution_price,
                            symbol=symbol,
                        )
                        await direct_session.commit()
                except Exception as exc:
                    direct_result = {"enabled": True, "attempted": True,
                                     "created": False, "reason": "direct_execution_error",
                                     "detail": str(exc)[:160]}
                overview = draft.structured.get("analyst_summary") or {}
                overview["ai_direct_paper"] = direct_result
                draft.structured["analyst_summary"] = overview
                if direct_result.get("created"):
                    side = "لانگ" if direct_result.get("direction") == "LONG" else "شورت"
                    direct_line = (
                        f"پوزیشن آزمایشی مستقیم AI باز شد: {side} | "
                        f"ورود مرجع {direct_result['entry_reference']:,.1f} | "
                        f"SL {direct_result['stop_loss']:,.1f} | "
                        f"TP {direct_result['take_profit']:,.1f} | "
                        f"R:R خالص پیش‌بررسی {direct_result['net_rr_preflight']:g}"
                    )
                else:
                    direct_line = ("ورود مستقیم AI: انجام نشد؛ علت: "
                                   + str(direct_result.get("reason") or "نامشخص"))
                draft.report_fa = direct_line + "\n\n" + (draft.report_fa or "")
                draft.structured["report_fa"] = draft.report_fa
        chart_path: Path | None = None
        try:
            chart_path, structured_with_art = await _generate_chart_for_run(
                run_id=run_id,
                symbol=symbol,
                market_payload=market_payload,
                structured=draft.structured,
                live=live,
                decision=draft.decision or "NO_TRADE",
                hourly_chart=hourly_chart,
                analyzed_at=analyzed_at,
            )
            draft.structured = structured_with_art
        except Exception as exc:
            draft.structured = _merge_artifacts(
                draft.structured,
                {"chart": chart_artifact_meta(run_id, error=f"unexpected:{exc}")},
            )

        try:
            await _deliver_ai_telegram(
                draft=draft,
                symbol=symbol,
                live=live,
                chart_path=chart_path,
                analyzed_at=analyzed_at,
                four_hour_bars=four_hour_bars if analyst_mode else None,
            )
        except Exception as exc:
            draft.structured = _merge_artifacts(
                draft.structured,
                {"telegram": {"delivery_error": str(exc)[:500]}},
            )
    except MarketContextError as exc:
        draft.status = "failed"
        draft.error_code = exc.code
        draft.error_detail = exc.detail
    except OpenAIResponsesError as exc:
        draft.status = "failed"
        draft.error_code = exc.code
        draft.error_detail = str(exc)
        if exc.partial:
            response_audit = _response_audit(exc.partial)
        review = draft.structured.get('analyst_review')
        if review:
            review['retryable'] = (exc.code not in ('insufficient_quota','invalid_api_key','response_incomplete')
                and (exc.http_status == 429 or (exc.http_status is not None and exc.http_status >= 500)
                     or exc.code in ('stream_interrupted','incomplete','server_error')))
    except Exception as exc:
        draft.status = "failed"
        draft.error_code = "analysis_error"
        draft.error_detail = str(exc)[:500]
        import httpx
        review = draft.structured.get('analyst_review')
        if review:
            review['retryable'] = isinstance(exc, (httpx.TimeoutException, httpx.TransportError))
    finally:
        if analyst_payload_audit is not None and response_audit is not None:
            tokens = (response_audit.get("response_metadata") or {}).get("usage") or {}
            analyst_payload_audit["provider_usage"] = {
                "input_tokens": tokens.get("input_tokens"),
                "output_tokens": tokens.get("output_tokens"),
                "cached_tokens": (tokens.get("input_tokens_details") or {}).get("cached_tokens"),
                "cache_write_tokens": (tokens.get("input_tokens_details") or {}).get("cache_write_tokens"),
                "measurement_note": "Exact total input tokens from provider; section sizes are measured characters.",
            }
            review = draft.structured.get("analyst_review")
            if isinstance(review, dict):
                review["payload_sizes"] = analyst_payload_audit
        if response_audit is not None:
            existing=(draft.structured.get('_artifacts') or {}).get('inference') or {}
            draft.structured = _merge_artifacts(draft.structured, {'inference':{**response_audit, **existing}})
        draft.completed_at = datetime.now(timezone.utc)
    return draft


async def run_ai_analysis(*, trigger: str = "scheduled", model_override: str | None = None) -> AiAnalysisRun:
    settings = get_effective_settings()
    run_id = await _create_run_record(trigger=trigger)
    draft = await _execute_inference(run_id=run_id, trigger=trigger, model_override=model_override)
    if draft.persisted:
        # Delivery metadata only: never create/revise the opportunity a second time.
        async with SessionLocal() as session:
            run = await session.get(AiAnalysisRun, run_id)
            run.structured = draft.structured
            run.report_fa = draft.report_fa
            run.telegram_sent = draft.telegram_sent
            await session.commit()
            await session.refresh(run)
            return run
    return await _persist_run_draft(run_id, draft, symbol=settings.default_symbol)


# Backward-compatible alias for tests/imports
async def build_market_context(symbol: str) -> tuple[dict[str, Any], float]:
    payload, live, _ = await build_raw_market_payload(symbol)
    return payload, live

