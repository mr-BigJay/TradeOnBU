"""Prospective AI hourly playbooks tied to a known structural anchor."""
import math

LABELS = {"A":"برگشت", "B":"ادامهٔ موج", "C":"شکست و بازآزمایی"}
STRATEGIES = dict(A="ict_reversal", B="trend_continuation", C="breakout_retest")
PLAN_PROMPT = """
In market_summary_fa explicitly distinguish the weekly/monthly regime, current 4h leg and preferred intraday side (long, short or balanced). Explain why and what invalidates that preference. Weigh proximity to weekly extremes, 1h/4h ema_band_context, candles, volume, structural zones, channel and compression reversals together. Distinguish an intrabar wick from a closed reclaim, rejection or failed reclaim. Read successive closes relative to their own EMA20/50. Use verified fresh liquidity context when present: observed forced trades or OI alone cannot locate prospective liquidation clusters. Treat missing evidence as unknown. Do not require unanimous alignment or a fresh EMA crossover. Name the preferred A/B/C trigger, entry area, structural stop, first meaningful target and remaining net RR; distinguish directional preference from readiness to enter.
Return watch_reasons_fa as an object keyed by A, B and C for enabled strategies with no proposed hourly plan. Give the specific evidence or missing setup condition in one short Persian sentence per branch. Do not invent a plan to populate the report.
Additionally return hourly_watch, at most three prospective hourly reaction plans:
{strategy:"A"|"B"|"C",direction:"LONG"|"SHORT",anchor_ms:integer,zone_low:number,
zone_high:number,expect_fa:string,stop_reference:number,target:number}.
Read higher_timeframe_setup first: monthly/weekly locate price, daily closes establish context, and closed 4h candles define the tradable leg. Base the entry zone, structural invalidation and first reachable opposing objective on identifiable 4h supports, resistances, swings or channel edges. Explain all three anchors in expect_fa. Account for 4h ATR14 and ordinary volatility. A is a reversal at a 4h edge, B a pullback in the 4h leg, C a breakout and later retest of a 4h boundary. Mirror for both directions. Compare closed 4h EMA20/50 breakdown, pullback from below and rejection with the inverse sequence, including a wick through the far EMA and a close inside the band as partial rejection. State what would confirm or undo that reading. The hourly candle timestamps and reactions time entry into this setup; a local hourly swing alone cannot define a new trade. Use an exact confirmed 1h/4h candle open timestamp defining the opportunity and preserve it across reviews.
First address the closest relevant active channel or triangle boundary in market.chart_patterns.
Use horizontal_zones (original role, break_ms, retest_ms and state) to follow a broken horizontal level across reviews. Describe the relevant break and later retest in Persian. Compare it with the nearest horizontal zone. Explain in Persian which is encountered first and why.
For A consider an hourly sweep and reclaim at that edge; for C consider a closed break followed
by a later retest of the same moving edge; for B identify the first opposing boundary before target.
Before assigning watch slots compare feasible entries across grounded alternatives, using the best edge of each zone, structural invalidation of the four-hour setup plus four-hour volatility room, the first meaningful obstacle and costs. Prioritize opportunities that can reach net 1.5R. When all candidates fail, examine other documented levels and a different valid setup before returning observation-only branches. Never invent a setup or shorten a structural stop.
These are alternatives conditional on price behavior. Do not force an entry or every branch.
For a plan tied to a sloping edge name its timeframe, kind and side in expect_fa, and describe
how the zone follows it. If reference stop and objective leave net RR below 1.5, identify
the branch as watch-only in expect_fa. Do not adjust either level just to pass the threshold.
Anchor stops beyond the observed structural swing with room for ordinary four-hour volatility. Use the next meaningful structural destination. Never compress distances to manufacture RR. These are watch zones for hourly AI market execution. No 5m/15m confirmation or resting order.
"""
READ_PROMPT = """Review the latest CLOSED hourly BTC candle against the supplied plans and current evidence. Every key in watch is unfilled according to the execution ledger.
Never infer consumption from earlier price reactions, another plan, or narrative text.
Reconstruct break/retest chronology from the supplied closed candles and dated zone evidence. Record the latest touch, sweep, reclaim, or invalidation with its candle time in reason_fa. Distinguish an earlier touch from the latest candle. On WAIT optionally return retire_keys for invalidated or expired plans and new_plans using the hourly_watch schema below. Keep valid plans implicitly. When a closed candle establishes a new A/B/C opportunity, including an opposite compression breakout, register it before its trigger even if watch is empty. Anchor it to the actual hourly candle open timestamp in hourly_candles. Use enabled strategies only. For C wait for a later retest. Never ENTER a plan first identified this hour. Explain when no grounded replacement is feasible. new_plans items: {strategy,direction,anchor_ms,zone_low,zone_high,expect_fa,stop_reference,target}. All replacement plans inherit the daily and four-hour context in higher_timeframe_setup. Explain the four-hour zone, invalidating swing and structural destination for each replacement. The hourly timestamp identifies when the opportunity appeared.
Review correction_watch: keep the parent channel as context, weigh the opposite corrective channel only when tracking, and distinguish a pullback from a higher-timeframe reversal. Weigh fresh hourly EMA band behavior with the timestamped 4h EMA snapshot, weekly context, compression reversals, nearby levels and available market intelligence. A failed reclaim can change local preference in either direction. Observed liquidations do not establish future liquidation levels. Explain competing evidence concisely in reason_fa. EMA alignment is supporting context; it cannot replace a planned hourly reaction or veto it alone.
YOU judge zone interaction (including wick and reclaim), strategy-specific reaction,
branch prerequisites, structural stop, remaining room to target and net RR >=1.5 with costs.
Use horizontal_zones to distinguish intact, broken and subsequently retested horizontal levels. A zone state is evidence; you still judge the expected reaction. Use pattern_edges_at_close for the hourly value of any named moving boundary, and major_zones
for horizontal obstacles. Apply the moving boundary only to plans explicitly tied to it.
For C distinguish the close outside from a later retest; for B assess obstacles before target.
Use compression_watch to recognize a failed break, reclaim, and subsequent opposite breakout. Explain its implications for the supplied plans; C requires a later retest before entry. Ignore converged geometry. If a required moving edge is unavailable, WAIT on that branch.
Use the frozen four-hour stop_reference and target. Confirm the planned reaction with the latest closed hourly candle. Evaluate net RR at the actual entry after setting both structural levels. If the stop distance is below half the supplied four-hour ATR14, wait for a fresh setup. Never move a level to satisfy the ratio. If those levels leave insufficient room at market, WAIT. Use WAIT if no eligible plan or no reaction. Do not re-enter a consumed plan.
Return JSON {action:"WAIT"|"ENTER",plan_key:string,reason_fa:string,stop_loss:number,
take_profit:number}. ENTER means execute paper market immediately. Never invent fills."""

def watch_plans(rows, series):
    stamps = {b.time_ms for tf in ("1h","4h") for b in series.get(tf, [])}
    plans = {}
    for row in rows[:3] if isinstance(rows, list) else []:
        if not isinstance(row, dict):
            continue
        strategy, direction, anchor = (row.get(k) for k in ("strategy","direction","anchor_ms"))
        if strategy not in tuple(LABELS) or direction not in ("LONG","SHORT") or type(anchor) != int or anchor not in stamps:
            continue
        try:
            low, high, stop, target = [float(row[k]) for k in ("zone_low","zone_high","stop_reference","target")]
        except (ValueError, TypeError, KeyError, OverflowError):
            continue
        if not all(math.isfinite(v) and v>0 for v in (low,high,stop,target)) or low>high or not row.get("expect_fa"):
            continue
        key = f"{strategy}:{direction}:{anchor}"
        plans[key] = dict(strategy=strategy,direction=direction,zone_low=low,zone_high=high,
                          expect_fa=str(row["expect_fa"])[:700],stop_reference=stop,target=target)
    return plans



def pattern_edges_at_close(patterns, close_ms):
    """Project the frozen forecast geometry onto a closed hourly candle."""
    edges = []
    for pattern in patterns:
        try:
            values = {}
            for side in ("upper", "lower"):
                edge = pattern[side]
                stamp, anchor = edge["anchors"][0]
                if close_ms < stamp:
                    break
                values[side] = anchor + (close_ms - stamp) * edge["slope"]
            if (len(values) == 2 and all(math.isfinite(v) for v in values.values())
                    and values["upper"] > values["lower"] > 0):
                edges.append(dict(kind=pattern["kind"], timeframe=pattern["timeframe"], **values))
        except (KeyError, IndexError, TypeError, ValueError):
            continue
    return edges
