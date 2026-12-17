"""One independent paper worker. Never send orders or read account credentials."""

import asyncio
import json
import logging
from time import time, monotonic

import httpx
import websockets

from app.domain.candle_quality import acceptable_prices
from app.services.market_data import MarketDataService
from app.services.price_forecast.trade_rollup import parse_trade_event_ms
from app.services.trendline15m import (
    BOOK,
    VERSION,
    STEP,
    WINDOW,
    close_bar,
    print_trade,
)

log = logging.getLogger("15m")


def now():
    return int(time() * 1000)


def save(book):
    BOOK.parent.mkdir(parents=True, exist_ok=True)
    temp = BOOK.with_suffix(".tmp")
    book["updated"] = now()
    temp.write_text(json.dumps(book, allow_nan=False))
    temp.replace(BOOK)


async def candles(feed, symbol, boundary, old):
    merged = {b.time_ms: b for b in old}
    end = boundary
    for _ in range(4):
        page = await feed._fetch_klines_window(symbol, "15m", 200, end)
        if not page:
            break
        for i, c in enumerate(page):
            if c.time_ms >= boundary or c.time_ms % STEP:
                raise ValueError("invalid timestamp")
            if not acceptable_prices(
                c, page[i - 1] if i else merged.get(c.time_ms - STEP), STEP
            ):
                if i == 0:
                    continue
                raise ValueError("invalid prices")
            merged[c.time_ms] = c
        end = page[0].time_ms
        if len(merged) >= WINDOW or len(page) < 200:
            break
    bars = sorted(merged.values(), key=lambda c: c.time_ms)[-WINDOW:]
    if len(bars) < 60 or bars[-1].time_ms != boundary - STEP:
        raise ValueError("waiting for final 15m candle")
    return bars


def record(book, symbol, bars, ts, price):
    state = book["states"][symbol]
    if print_trade(state, bars, ts, price):
        if state.get("last", {}).get("closed") == ts:
            book["journal"] = [dict(state["last"], symbol=symbol)] + book["journal"][
                :199
            ]
        save(book)


async def scan(book, history, queues):
    feed = MarketDataService()
    lock = asyncio.Semaphore(5)
    retry = {}

    async def refresh(symbol, boundary):
        state = book["states"][symbol]
        if state.get("cursor") == boundary - STEP and symbol in history:
            return
        if now() < retry.get(symbol, 0):
            return
        try:
            async with lock:
                bars = await candles(feed, symbol, boundary, history.get(symbol, []))
            if boundary != now() // STEP * STEP:
                return
            if state.get("cursor") != boundary - 2 * STEP:
                state.update(lines=[], setup=None)
            history[symbol] = bars
            close_bar(state, bars)
            state.pop("error", None)
            rows = [[c.time_ms, c.open, c.high, c.low, c.close] for c in bars]
            dest = BOOK.with_name(symbol + ".json")
            tmp = dest.with_suffix(".tmp")
            tmp.write_text(json.dumps(rows, allow_nan=False))
            tmp.replace(dest)
            for ts, price in queues.pop(symbol, []):
                if boundary <= ts < boundary + STEP:
                    record(book, symbol, bars, ts, price)
        except Exception as exc:
            retry[symbol] = now() + (5000 if state.get("setup") else 60000)
            state["error"] = str(exc)[:100]
            log.warning("%s: %s", symbol, exc)

    async with httpx.AsyncClient() as client:
        while True:
            if now() >= book.get("refresh", 0):
                try:
                    r = await client.get("http://market-hub:8010/universe")
                    r.raise_for_status()
                    symbols = [
                        m["symbol"]
                        for m in r.json()["markets"]
                        if m["symbol"].isalnum()
                    ]
                    if not symbols:
                        raise ValueError("empty universe")
                    for sym in symbols:
                        book["states"].setdefault(sym, {})
                    for sym, st in list(book["states"].items()):
                        if sym not in symbols and not st.get("position"):
                            del book["states"][sym]
                            history.pop(sym, None)
                            queues.pop(sym, None)
                    book["refresh"] = now() + 3600000
                    book.pop("error", None)
                except Exception as exc:
                    book.update(error=str(exc)[:100], refresh=now() + 30000)
            boundary = (now() - 3000) // STEP * STEP
            await asyncio.gather(*(refresh(s, boundary) for s in book["states"]))
            await asyncio.sleep(2)


async def subscribe(ws, symbols):
    # Bitunix disconnects above five messages/sec, but permits 300
    # channels per connection. Send our entire universe in one frame.
    args = [dict(symbol=s, ch="trade") for s in symbols]
    await ws.send(json.dumps(dict(op="subscribe", args=args)))


async def stream(book, history, queues):
    delay = 5
    book["disconnects"] = 0
    while True:
        symbols = tuple(book["states"])
        if not symbols:
            await asyncio.sleep(1)
            continue
        started = monotonic()
        try:
            async with websockets.connect("wss://fapi.bitunix.com/public/") as ws:
                await subscribe(ws, symbols)
                ping, last = monotonic(), monotonic()
                while symbols == tuple(book["states"]):
                    if monotonic() - ping >= 15:
                        await ws.send(json.dumps(dict(op="ping", ping=int(time()))))
                        ping = monotonic()
                    if monotonic() - last > 45:
                        raise TimeoutError("no trades")
                    try:
                        msg = json.loads(await asyncio.wait_for(ws.recv(), 3))
                    except asyncio.TimeoutError:
                        continue
                    sym = msg.get("symbol")
                    if sym not in book["states"] or msg.get("ch") != "trade":
                        continue
                    state = book["states"][sym]
                    for tr in sorted(
                        msg.get("data") or [],
                        key=lambda t: parse_trade_event_ms(t) or 0,
                    ):
                        ts = parse_trade_event_ms(tr)
                        if not ts or not -5000 <= now() - ts <= 30000:
                            continue
                        last = monotonic()
                        if not book["connected"]:
                            book["connected_since"] = now()
                        book["connected"] = True
                        price = float(tr["p"])
                        if state.get("position") or (
                            sym in history
                            and state.get("cursor") == ts // STEP * STEP - STEP
                        ):
                            record(book, sym, history.get(sym, []), ts, price)
                        elif ts // STEP * STEP > state.get("cursor", -1):
                            queue = queues.setdefault(sym, [])
                            if len(queue) >= 10000:
                                state["setup"] = None
                                queues.pop(sym, None)
                            else:
                                queue.append((ts, price))
        except Exception as exc:
            if monotonic() - started >= 120 and book["connected"]:
                delay = 5
            book["disconnects"] += 1
            book["last_disconnect"] = now()
            log.warning("trade stream: %s (retry in %ss)", exc, delay)
        else:
            delay = 5
        book["connected"] = False
        # A first touch may have happened offline. Never fill a later touch as first.
        for st in book["states"].values():
            st["setup"] = None
        queues.clear()
        await asyncio.sleep(delay)
        delay = min(120, delay * 2)


async def main():
    book = (
        json.loads(BOOK.read_text()) if BOOK.exists() else dict(states={}, journal=[])
    )
    book.update(
        version=VERSION,
        refresh=0,
        connected=False,
        connected_since=None,
        last_disconnect=None,
    )
    for st in book["states"].values():
        st.update(setup=None, lines=[])
        st.pop("candles", None)
        st.pop("cursor", None)
    history, queues = {}, {}

    async def publish():
        while True:
            save(book)
            await asyncio.sleep(5)

    await asyncio.gather(
        scan(book, history, queues), stream(book, history, queues), publish()
    )


if __name__ == "__main__":
    asyncio.run(main())
