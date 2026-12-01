from app.domain.candles import Candle
from app.services.strategy_features import ema_band_context


def test_reclaim_then_failed_reclaim_uses_only_closed_candles():
    step = 3600000
    bars = [Candle(v,v+1,v-1,v,i*step) for i,v in enumerate([100]*60 + [94,105,93,111])]
    result = ema_band_context(bars, step, 63*step)
    samples = result["recent"]
    assert [s["position"] for s in samples] == ["below", "above", "below"]
    assert samples[-1]["reaction"] == "lost_below"
    assert samples[-1]["close_ms"] == 63*step
    assert ema_band_context(bars[:20], step, 20*step)["status"] == "unavailable"
    assert ema_band_context(bars[:30]+bars[31:], step, 63*step)["status"] == "unavailable"
