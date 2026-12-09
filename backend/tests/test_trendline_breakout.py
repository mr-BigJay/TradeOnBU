from app.domain.candles import Candle
from app.services.trendline_breakout import HOUR, advance, candidate


def test_confirmed_resistance_wick_then_close_and_stop():
    highs = [12, 13, 20, 13, 12, 13, 18, 12, 13]
    bars = [Candle(10, h, 5 if i == 5 else 8, 11, i*HOUR) for i, h in enumerate(highs)]
    assert candidate(bars[:-1], "HIGH") is None
    line = candidate(bars, "HIGH")
    assert line == [[2*HOUR, 20], [6*HOUR, 18]]
    state = {"position": None, "lines": {}, "closed": []}
    wick = Candle(11, 19, 9, 12, 9*HOUR)
    advance(state, bars, wick)
    assert state["position"] is None and state["lines"]["HIGH"] == line
    breakout = Candle(12, 19, 10, 18, 10*HOUR)
    advance(state, bars+[wick], breakout)
    assert state["position"] is None and state["setup"]["peak"] is None
    bars += [wick, breakout]
    for i, (high, low, close) in enumerate([(21, 17, 20), (20, 16, 18), (19, 15, 17),
                                              (21, 16, 20), (22, 18, 21)], 11):
        c = Candle(close, high, low, close, i*HOUR)
        advance(state, bars, c)
        bars.append(c)
        if i < 15:
            assert state["position"] is None
    assert state["position"]["entry"] == 21
    assert state["position"]["stop"] == 15 * 0.9999


def test_ranked_universe_excludes_stables_unlisted_and_duplicate_symbols():
    from app.services.trendline_breakout import select_symbols
    ranked = [dict(id="usd", symbol="usd"), dict(id="missing",symbol="other")]
    ranked += [dict(id=str(n),symbol=str(n)) for n in range(32)]
    ranked.insert(4, ranked[2])
    contracts = {"USDUSDT"} | {str(n)+"USDT" for n in range(32)}
    assert select_symbols(ranked, {"usd"}, contracts) == [str(n)+"USDT" for n in range(30)]


def test_shared_margin_and_idempotent_live_fill():
    from app.services.trendline_breakout import process, account
    bars = [Candle(100, 101, 99, 100, i*HOUR) for i in range(7)]
    bars[-1] = Candle(100, 102, 99, 101, 6*HOUR)
    book = dict(balance=1000., states={})
    for i in range(45):
        symbol = str(i)
        state = dict(cursor=5*HOUR, lines={}, position=None, closed=[], mark=101,
                     setup=dict(peak=101, low=95, broken=0, line=[]))
        book["states"][symbol] = state
        process(book,symbol,bars,6,True,partial=True)
        process(book,symbol,bars,6,True,partial=True)
    stats = account(book)
    assert stats["positions"] == 39 and stats["reserved"] == 975
    assert all(not state["closed"] for state in book["states"].values())
    bars[-1] = Candle(100, 120, 99, 116, 6*HOUR)
    process(book,"0",bars,6,True,partial=True)
    assert len(book["states"]["0"]["closed"]) == 1
    assert account(book)["reserved"] == 950
