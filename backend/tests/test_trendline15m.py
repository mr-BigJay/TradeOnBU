import pytest
from app.domain.candles import Candle
from app.services import trendline15m as m
from app.services import trendline15m_worker as worker

T = m.STEP


def bar(n, lo, hi, close):
    return Candle(close, hi, lo, close, n * T)


def sample():
    return [
        bar(
            i,
            93 if i == 10 else 90 if i == 5 else 98,
            104 if i == 15 else 109 if i == 20 else 102,
            100,
        )
        for i in range(30)
    ]


@pytest.mark.parametrize("side", ["LONG", "SHORT"])
def test_wicks_can_define_a_line(side):
    sign = 1 if side == "LONG" else -1
    bars = []
    for i in range(100):
        v = 110 - 0.05 * i
        c = 96
        high = v if i in (15, 70) else c + 1
        bars.append(
            bar(i, c - 1, high, c) if sign > 0 else bar(i, 200 - high, 201 - c, 200 - c)
        )
    assert any(z["side"] == side and z["wick"] for z in m.detect(bars))


@pytest.mark.parametrize("side", ["LONG", "SHORT"])
def test_first_touch_without_close_and_structural_levels(side):
    d = 1 if side == "LONG" else -1
    bars = sample()
    line = [[0, 100 + d * 3.4], [10 * T, 100 + d * 2.4]]
    s = {"lines": [dict(line=line, side=side)]}
    bars.append(bar(30, 97, 103, 100 + d))
    m.close_bar(s, bars)
    assert s["setup"]["away"] == 0
    for i in range(31, 34):
        bars.append(bar(i, 101, 103, 102) if d == 1 else bar(i, 97, 99, 98))
        m.close_bar(s, bars)
        m.close_bar(s, bars)
    assert s["setup"]["away"] == 3
    assert not m.print_trade(s, bars, 34 * T, 100 + d)
    assert m.print_trade(s, bars, 34 * T + 1000, 100)
    p = s["position"]
    assert p["entry"] == 100 and p["opened"] == 34 * T + 1000
    assert p["support"] == 93 and p["resistance"] == 104
    if d == 1:
        assert p["target"] == 104 and p["stop"] < 93 and p["rr"] < 1
    else:
        assert p["target"] == 93 and p["stop"] > 104
    assert m.print_trade(s, bars, 34 * T + 2000, p["target"])
    assert s["last"]["reason"] == "TP"
    assert not m.print_trade(s, bars, 34 * T + 3000, 100)
    assert not s["position"]


def test_early_wick_and_missing_levels():
    s = dict(
        cursor=29 * T,
        setup=dict(away=2, side="LONG", line=[[0, 103], [10 * T, 102]], broken=27 * T),
    )
    bars = sample()
    m.close_bar(s, bars + [bar(30, 100, 103, 102)])
    assert s["setup"] is None
    s["setup"] = dict(away=3, side="LONG", line=[[0, 103], [10 * T, 102]])
    assert m.print_trade(s, [], 31 * T, 99)
    assert s["setup"] is None and not s.get("position")


def test_isolated_journal(tmp_path, monkeypatch):
    from app.routes import trendline15m as api

    path = tmp_path / "paper.json"
    monkeypatch.setattr(worker, "BOOK", path)
    monkeypatch.setattr(api, "BOOK", path)
    st = dict(position=dict(side="SHORT", entry=100, stop=102, target=97))
    book = dict(states=dict(BTCUSDT=st), journal=[])
    worker.record(book, "BTCUSDT", [], 32 * T, 103)
    assert api.snapshot()["journal"][0]["reason"] == "SL"
    assert api.snapshot()["state"]["position"] is None


@pytest.mark.asyncio
async def test_hub_15m_closed_only():
    class Feed:
        async def _fetch_klines_window(self, symbol, interval, limit, end):
            assert interval == "15m"
            return [bar(i, 99, 101, 100) for i in range(100)]

    assert len(await worker.candles(Feed(), "BTCUSDT", 100 * T, [])) == 100
    with pytest.raises(ValueError):
        await worker.candles(Feed(), "BTCUSDT", 99 * T, [])


@pytest.mark.asyncio
async def test_single_subscription_frame_for_all_60_symbols():
    import json
    from unittest.mock import AsyncMock

    symbols = tuple(f"TEST{i}USDT" for i in range(60))
    ws = AsyncMock()
    await worker.subscribe(ws, symbols)
    ws.send.assert_awaited_once()
    assert json.loads(ws.send.await_args.args[0]) == {
        "op": "subscribe",
        "args": [{"symbol": s, "ch": "trade"} for s in symbols],
    }


@pytest.mark.asyncio
async def test_disconnect_backoff(monkeypatch):
    from unittest.mock import Mock

    delays = []

    async def sleep(seconds):
        delays.append(seconds)
        if len(delays) == 7:
            raise worker.asyncio.CancelledError

    monkeypatch.setattr(worker.asyncio, "sleep", sleep)
    monkeypatch.setattr(
        worker.websockets, "connect", Mock(side_effect=ConnectionError())
    )
    book = {"states": {"BTCUSDT": {"setup": {"away": 3}}}}
    with pytest.raises(worker.asyncio.CancelledError):
        await worker.stream(book, {}, {})
    assert delays == [5, 10, 20, 40, 80, 120, 120]
    assert book["disconnects"] == 7 and not book["connected"]
    assert book["states"]["BTCUSDT"]["setup"] is None
