from __future__ import annotations

import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import mplfinance as mpf
import pandas as pd
from matplotlib.ticker import FuncFormatter, MaxNLocator

from app.domain.candles import Candle

logger = logging.getLogger(__name__)

CHART_DPI = 120
CHART_WIDTH = 10
CHART_HEIGHT = 6


class ChartRenderError(Exception):
    pass


def _sanitize_candles(candles: list[Candle], limit: int = 120) -> list[Candle]:
    if not candles:
        raise ChartRenderError("no_candles")
    by_time: dict[int, Candle] = {}
    for c in candles:
        if c.time_ms <= 0:
            continue
        if c.open <= 0 or c.high <= 0 or c.low <= 0 or c.close <= 0:
            continue
        if c.high < max(c.open, c.close, c.low) or c.low > min(c.open, c.close, c.high):
            continue
        by_time[c.time_ms] = c
    ordered = [by_time[t] for t in sorted(by_time.keys())]
    if len(ordered) < 10:
        raise ChartRenderError("insufficient_valid_candles")
    return ordered[-limit:]


def _candles_to_df(candles: list[Candle]) -> pd.DataFrame:
    rows = []
    for c in candles:
        ts = datetime.fromtimestamp(c.time_ms / 1000.0, tz=timezone.utc)
        rows.append(
            {
                "Date": ts,
                "Open": c.open,
                "High": c.high,
                "Low": c.low,
                "Close": c.close,
                "Volume": 0.0,
            }
        )
    df = pd.DataFrame(rows).set_index("Date")
    return df


def _time_to_index(df: pd.DataFrame, time_ms: int | None) -> datetime | None:
    if time_ms is None:
        return None
    ts = datetime.fromtimestamp(time_ms / 1000.0, tz=timezone.utc)
    if ts in df.index:
        return ts
    # nearest index
    idx = df.index.get_indexer([ts], method="nearest")
    if idx.size and idx[0] >= 0:
        return df.index[int(idx[0])]
    return None


def _format_price(value: float) -> str:
    if value >= 1000:
        return f"{value:,.2f}"
    return f"{value:.4f}"


def _fvg_zone_color(direction: str | None) -> str:
    d = str(direction or "").upper()
    if d in ("LONG", "BULLISH", "BULL"):
        return "#a78bfa"
    if d in ("SHORT", "BEARISH", "BEAR"):
        return "#fb7185"
    return "#94a3b8"


def format_candle_axis_tick(index: pd.DatetimeIndex, x: float, _pos: float) -> str:
    """Map mplfinance integer candle positions to real UTC timestamps."""
    if len(index) == 0:
        return ""
    ix = int(round(x))
    if ix >= len(index):
        return ""
    ix = max(0, ix)
    ts = index[ix]
    if hasattr(ts, "to_pydatetime"):
        ts = ts.to_pydatetime()
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    else:
        ts = ts.astimezone(timezone.utc)
    return ts.strftime("%m-%d %H:%M")


def apply_candle_time_axis(ax, index: pd.DatetimeIndex, *, max_ticks: int = 8) -> None:
    """mplfinance plots candles on integer x positions when gaps are collapsed."""
    ax.xaxis.set_major_locator(MaxNLocator(nbins=max_ticks, integer=True, min_n_ticks=3))
    ax.xaxis.set_major_formatter(FuncFormatter(lambda x, p: format_candle_axis_tick(index, x, p)))


def render_ict_chart_png(
    *,
    output_path: Path,
    symbol: str,
    interval: str,
    candles: list[Candle],
    overlays: dict[str, Any] | None,
    live_price: float,
    decision: str,
    trade_levels: dict[str, Any] | None,
    analyzed_at: datetime,
) -> None:
    """Render candlestick PNG with ICT overlays and optional trade levels."""
    clean = _sanitize_candles(candles, limit={"1h": 320, "4h": 240}.get(interval, 120))
    df = _candles_to_df(clean)
    overlays = overlays or {}
    decision_u = (decision or "NO_TRADE").upper()

    style = mpf.make_mpf_style(
        base_mpf_style="nightclouds",
        gridcolor="#2a3548",
        facecolor="#0b1018",
        edgecolor="#2a3548",
        figcolor="#0b1018",
        rc={
            "axes.labelcolor": "#cbd5e1",
            "xtick.color": "#94a3b8",
            "ytick.color": "#94a3b8",
            "font.size": 9,
        },
    )

    addplots = []
    if live_price > 0:
        addplots.append(
            mpf.make_addplot(
                [live_price] * len(df),
                color="#38bdf8",
                linestyle="--",
                width=1.0,
                alpha=0.85,
            )
        )

    fig, axes = mpf.plot(
        df,
        type="candle",
        style=style,
        volume=False,
        figsize=(16, 9) if interval in ("1h", "4h") else (CHART_WIDTH, CHART_HEIGHT),
        returnfig=True,
        addplot=addplots if addplots else None,
        datetime_format="%m-%d %H:%M",
        xrotation=0,
        tight_layout=True,
    )
    ax = axes[0] if isinstance(axes, list) else axes

    # Trade levels (only when provided — caller must not invent)
    level_colors = {
        "entry": "#fbbf24",
        "stop_loss": "#f87171",
        "take_profit": "#4ade80",
    }
    last_x = len(df) - 1

    zones = overlays.get("major_zones") or []
    for role, color in (("support","#34d399"), ("resistance","#fb7185")):
        for zone in [z for z in zones if z.get("role")==role][:4 if interval == "4h" else 2]:
            lo, hi = zone["low"], zone["high"]
            label = f"{zone['timeframe']} {role} {_format_price(lo)}–{_format_price(hi)}"
            if interval == "4h" and zone.get("time_ms") is not None:
                first = df.index.searchsorted(pd.to_datetime(zone["time_ms"], unit="ms", utc=True))
                if first <= last_x:
                    ax.fill_between([first, last_x + 8], lo, hi, color=color, alpha=.25, label=label)
            else:
                ax.axhspan(lo, hi, color=color, alpha=.16, zorder=0, label=label)

    pattern_count = 0
    colors = ("#22d3ee", "#fb923c", "#c084fc", "#a3e635", "#f472b6", "#60a5fa", "#fde047", "#34d399")
    for pattern in overlays.get("chart_patterns") or []:
        color = colors[pattern_count % len(colors)]
        shared_start = None
        if interval == "4h" and pattern["kind"].endswith("_channel"):
            shared_start = min(pattern[k]["anchors"][0][0] for k in ("upper", "lower"))
        for side in ("upper", "lower"):
            edge = pattern[side]
            start, price = edge["anchors"][0]
            points = [(i, price+(bar.time_ms-start)*edge["slope"]) for i,bar in enumerate(clean)
                      if (shared_start if shared_start is not None else start) <= bar.time_ms <= pattern["as_of_ms"]]
            if len(points) >= 2:
                xs, ys = zip(*points)
                label = f"{pattern['timeframe']} {pattern['kind'].replace('_',' ')}" if side == "upper" else None
                if label and pattern.get("break_status"):
                    label += " · " + pattern["break_status"]
                provisional = pattern.get("stage") == "provisional"
                if provisional and label:
                    label += " (provisional)"
                band = pattern.get("band_half_width", 0)
                if band:
                    ax.fill_between(xs, [y-band for y in ys], [y+band for y in ys],
                                    color=color, alpha=.18)
                ax.plot(xs, ys, color=color, linewidth=1.1, label=label,
                        linestyle=":" if provisional else "-")
                for stamp, anchor in edge["anchors"]:
                    if clean[0].time_ms <= stamp <= clean[-1].time_ms:
                        idx = df.index.get_indexer([pd.to_datetime(stamp,unit="ms",utc=True)],method="nearest")[0]
                        ax.scatter(idx,anchor,color=color,s=12)
        if pattern["kind"] in ("triangle", "rising_wedge", "falling_wedge") and interval in ("1h", "4h"):
            step = 3_600_000 if interval == "1h" else 14_400_000
            last_stamp = clean[-1].time_ms
            upper, lower = pattern["upper"], pattern["lower"]
            def projected(edge, stamp):
                anchor, price = edge["anchors"][0]
                return price + (stamp-anchor)*edge["slope"]
            gap = projected(upper,last_stamp) - projected(lower,last_stamp)
            convergence = (lower["slope"] - upper["slope"]) * step
            horizon = 50 if interval == "1h" else 8
            if gap > 0 and convergence > 0:
                end = min(horizon, gap / convergence)
                start = max(-last_x, min(0, (pattern["as_of_ms"]-last_stamp)/step))
                for edge in (upper, lower):
                    ax.plot([last_x+start,last_x+end],
                            [projected(edge,last_stamp+start*step),projected(edge,last_stamp+end*step)],
                            color=color, linestyle=":", linewidth=1)
        if pattern["kind"].endswith("_channel"):
            upper, lower = pattern["upper"], pattern["lower"]
            start = shared_start if shared_start is not None else max(upper["anchors"][0][0], lower["anchors"][0][0])
            midpoints = []
            for i, bar in enumerate(clean):
                if start <= bar.time_ms <= pattern["as_of_ms"]:
                    prices = [e["anchors"][0][1] + (bar.time_ms-e["anchors"][0][0])*e["slope"]
                              for e in (upper, lower)]
                    midpoints.append((i, sum(prices)/2))
            if len(midpoints) >= 2:
                ax.plot(*zip(*midpoints), color=color, linewidth=.8, linestyle="--")
        pattern_count += 1
    scenario = overlays.get("market_scenario") or {}
    direction = scenario.get("direction")
    invalidation = scenario.get("level")
    if direction in ("LONG", "SHORT") and invalidation:
        bias = "bullish ↑" if direction == "LONG" else "bearish ↓"
        ax.axhline(invalidation, color="#f472b6", linewidth=1, linestyle="-.",
                   label=f"4H scenario {bias} | invalidation {_format_price(invalidation)}")
    if zones or pattern_count or (direction and invalidation):
        ax.legend(loc="upper left", fontsize=7, ncol=2)

    watch = overlays.get("hourly_watch") or {}
    for color, plan in zip(("#fbbf24", "#a78bfa", "#60a5fa"), watch.values()):
        lo, hi = plan["zone_low"], plan["zone_high"]
        label = f"{plan['strategy']} {plan['direction']} watch {_format_price(lo)}–{_format_price(hi)}"
        ax.axhspan(lo, hi, color=color, alpha=.16, label=label)
        midpoint = (lo + hi) / 2
        stride = 2 if interval == "4h" else 5
        ax.plot([last_x, last_x+stride, last_x+2*stride], [live_price, midpoint, plan["target"]],
                linestyle=":", color=color, alpha=.8)
    if watch:
        ax.legend(loc="upper left", fontsize=7, ncol=2)
    if trade_levels:
        for key, color in level_colors.items():
            val = trade_levels.get(key)
            if val is None or val <= 0:
                continue
            ax.axhline(val, color=color, linewidth=1.2, linestyle="-", alpha=0.9)
            ax.text(
                last_x,
                val,
                f" {key.replace('_', ' ').upper()} {_format_price(val)}",
                color=color,
                fontsize=8,
                va="center",
                ha="left",
            )

    forecast = (trade_levels or {}).get("forecast")
    if not watch and not trade_levels and overlays.get("forecast_scenarios"):
        forecast = overlays["forecast_scenarios"][0]
    if forecast and live_price > 0:
        level, target = forecast["level"], forecast.get("target")
        path = [live_price, level["price"]]
        if target:
            path.append(target["price"])
        if forecast["scenario_type"] in ("support_break", "resistance_break"):
            sign = 1 if forecast["direction"] == "LONG" else -1
            edge = level["high"] if sign == 1 else level["low"]
            path.insert(1, edge + sign*(level["high"]-level["low"])*.5)
        ax.axhspan(level["low"], level["high"], color="#a78bfa", alpha=.15)
        stride = 2 if interval == "4h" else 6
        ax.plot([last_x + i*stride for i in range(len(path))], path, "--o",
                color="#e9d5ff", label="4H conditional outlook")
        ax.legend(loc="upper left")
    if trade_levels and live_price > 0:
        entry, target = trade_levels.get("entry"), trade_levels.get("take_profit")
        if entry and target and entry > 0 and target > 0:
            bottom, top = ax.get_ylim()
            bottom = min(bottom, live_price, entry, target, trade_levels.get("stop_loss") or entry)
            top = max(top, live_price, entry, target, trade_levels.get("stop_loss") or entry)
            padding = (top - bottom) * 0.06
            ax.set_ylim(bottom - padding, top + padding)
            step = max(4, len(df) // 10)
            path = [live_price, entry, target]
            label = "Possible path: price → entry → TP"
            if "zone_low" in trade_levels:
                lo, hi = trade_levels["zone_low"], trade_levels["zone_high"]
                ax.axhspan(lo, hi, color="#fbbf24", alpha=.16, label="Retest area")
                line = trade_levels.get("pattern_zone")
                if line:
                    from app.services.breakout_boundaries import line_price
                    points = [(i,line_price(line,b.time_ms)) for i,b in enumerate(clean) if b.time_ms >= line["first_ms"]]
                    if points:
                        xs, ys = zip(*points)
                        ax.plot(xs, ys, color="#fbbf24", linewidth=1, label=line["pattern"])
                for key, marker in (("origin_ms", "o"), ("last_touch_ms", "s")):
                    stamp = trade_levels.get(key)
                    if stamp:
                        duration = 3600000 if trade_levels["timeframe"] == "1h" else 14400000
                        candles_in_zone = [(i,b) for i,b in enumerate(clean) if stamp <= b.time_ms < stamp+duration]
                        if key == "origin_ms":
                            price = trade_levels["origin_price"]
                            matches = [(i,price) for i,b in candles_in_zone if b.low <= price <= b.high]
                        else:
                            matches = [(i,min(hi,max(lo,b.close))) for i,b in candles_in_zone if b.low <= hi and b.high >= lo]
                        if matches:
                            ax.scatter(*matches[0], marker=marker, color="#fbbf24", label=key.replace("_ms", ""))
                sign = 1 if target > entry else -1
                if not trade_levels.get("breakout_confirmed"):
                    edge = hi if sign == 1 else lo
                    path.insert(1, edge + sign * (hi-lo)*.5)
                    label = "Scenario: break → retest → TP"
            if interval == "1h":
                step = min(step, 48 // (len(path) - 1))
            positions = [last_x + i * step for i in range(len(path))]
            ax.plot(positions, path, "--o", color="#e9d5ff", linewidth=1.5, markersize=4, label=label)
            ax.set_xlim(ax.get_xlim()[0], positions[-1] + 2)
            ax.legend(loc="upper left")

    # Liquidity levels from structure analysis
    for lvl in overlays.get("liquidity_levels") or []:
        try:
            price = float(lvl)
        except (TypeError, ValueError):
            continue
        if price <= 0:
            continue
        ax.axhline(price, color="#64748b", linewidth=0.8, linestyle=":", alpha=0.65)

    def _xaxis_fraction(ts: datetime) -> float:
        loc = df.index.get_loc(ts)
        if isinstance(loc, slice):
            idx = loc.start if loc.start is not None else 0
        elif isinstance(loc, (list, tuple)):
            idx = int(loc[0]) if loc else 0
        else:
            idx = int(loc)
        return max(0.0, min(1.0, idx / max(len(df) - 1, 1)))

    # FVG zones
    for zone in overlays.get("fvg_zones") or []:
        try:
            z_low = float(zone["low"])
            z_high = float(zone["high"])
        except (KeyError, TypeError, ValueError):
            continue
        if z_low <= 0 or z_high <= 0:
            continue
        t_start = _time_to_index(df, zone.get("time_ms"))
        if t_start is None:
            t_start = df.index[max(0, len(df) - 20)]
        color = _fvg_zone_color(zone.get("direction"))
        ax.axhspan(
            z_low,
            z_high,
            xmin=_xaxis_fraction(t_start),
            xmax=1.0,
            color=color,
            alpha=0.18,
        )

    # Liquidity sweep marker
    sweep = overlays.get("liquidity_sweep")
    if isinstance(sweep, dict) and sweep.get("time_ms"):
        t_sw = _time_to_index(df, int(sweep["time_ms"]))
        if t_sw is not None:
            loc = df.index.get_loc(t_sw)
            if isinstance(loc, slice):
                x_pos = loc.start if loc.start is not None else 0
            elif isinstance(loc, (list, tuple)):
                x_pos = int(loc[0]) if loc else 0
            else:
                x_pos = int(loc)
            ax.axvline(x_pos, color="#e879f9", linewidth=1.0, linestyle="--", alpha=0.75)

    # Title / branding
    ts_label = analyzed_at.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    bos = overlays.get("bos")
    mss = overlays.get("mss")
    structure_bits = []
    if bos:
        structure_bits.append(f"BOS {bos}")
    if mss:
        structure_bits.append(f"MSS {mss}")
    structure_line = " · ".join(structure_bits) if structure_bits else "Structure n/a"

    if (trade_levels or {}).get("analytical_only"):
        decision_u = "CONDITIONAL OUTLOOK"
    title = f"TradeOnBU · {symbol} · {interval} · {decision_u}"
    subtitle = f"{structure_line} · Live {_format_price(live_price)} · {ts_label} · PAPER ONLY"
    fig.suptitle(title, color="#f1f5f9", fontsize=12, fontweight="bold", y=0.98)
    ax.set_title(subtitle, color="#94a3b8", fontsize=9, pad=8)
    if interval in ("1h", "4h"):
        # Keep the 320 + 50 time window independent of the PNG aspect ratio.
        for chart_axis in axes:
            chart_axis.set_position([0.07, 0.08, 0.91, 0.82])
        ax.set_xlim(-0.5, len(df) - 1 + (50.5 if interval == "1h" else 8.5))
        bottom, top = ax.get_ylim()
        margin = (top - bottom) * 0.08
        ax.set_ylim(bottom - margin, top + margin)
    apply_candle_time_axis(ax, df.index)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(output_path, dpi=CHART_DPI, facecolor=fig.get_facecolor(), bbox_inches=None if interval in ("1h", "4h") else "tight")
    plt.close(fig)
    logger.info("Chart saved run chart %s", output_path.name)
