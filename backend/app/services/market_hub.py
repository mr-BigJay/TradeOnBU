"""Private, single-worker Bitunix LAST_PRICE feed. No trading credentials."""

import asyncio
import csv
import io
from collections import Counter, defaultdict
from contextlib import asynccontextmanager
import json
import logging
import math
import os
from pathlib import Path
import re
import shutil
import sqlite3
import time

import httpx
from fastapi import FastAPI, HTTPException, Query
from app.services.market_assets import STABLE, STOCKS, NON_CRYPTO, ETFS

BASE = "https://fapi.bitunix.com/api/v1/futures/market/"
STEP = {
    k: v * 60000
    for k, v in zip(
        ("1m", "5m", "15m", "30m", "1h", "2h", "4h", "1d"),
        (1, 5, 15, 30, 60, 120, 240, 1440),
    )
}
DAYS = dict(zip(STEP, (30, 90, 90, 90, 183, 183, 365, 730)))
SYMBOL = r"^[A-Z0-9]{1,24}USDT$"
DAY = 86400
log = logging.getLogger("uvicorn.error")


CAP_FILES = (
    ("https://companiesmarketcap.com/?download=csv", False),
    (
        "https://companiesmarketcap.com/etfs/largest-etfs-by-marketcap/?download=csv",
        True,
    ),
)


def parse_caps(raw, etf, bases):
    if len(raw) > 8_000_000:
        raise ValueError("Oversized cap file")
    aliases = {
        "BRK-B": "BRKB",
        "005930.KS": "SAMSUNG",
        "000660.KS": "SKHYNIX",
        "TCEHY": "TENCENT",
        "688825.SS": "CXMT",
    }
    if "GOOG" not in bases:
        aliases["GOOG"] = "GOOGL"
    rows = []
    for item in csv.DictReader(io.StringIO(raw.decode("utf-8-sig"))):
        symbol = item["Symbol"].strip()
        if not etf:
            symbol = aliases.get(symbol, symbol)
        if symbol not in bases or symbol not in (ETFS if etf else STOCKS):
            continue
        cap = float(item["marketcap"])
        if math.isfinite(cap) and cap > 0:
            rows.append(dict(symbol=symbol, isEtf=etf, marketCap=cap))
    if not rows:
        raise ValueError("No matching market caps")
    return rows


def rank(pairs, coins, stable_ids, securities):
    eligible = {
        p["base"]: p["symbol"]
        for p in pairs
        if p.get("symbolStatus") == "OPEN"
        and p.get("quote") == "USDT"
        and p["symbol"] == p["base"] + "USDT"
        and re.fullmatch(SYMBOL, p["symbol"])
    }
    groups = {"other": {}, "stocks": {}}

    def add(base, kind, value):
        if base not in eligible or not value:
            return
        cap = float(value)
        if not math.isfinite(cap) or cap <= 0:
            return
        group = "other" if kind == "crypto" else "stocks"
        items = groups[group]
        if base not in items or items[base]["cap"] < cap:
            items[base] = dict(symbol=eligible[base], group=group, kind=kind, cap=cap)

    for c in coins:
        base = c["symbol"].upper()
        if c["id"] not in stable_ids and base not in STABLE | STOCKS | NON_CRYPTO:
            add(base, "crypto", c.get("market_cap"))
    for s in securities:
        base = {"BRK-B": "BRKB"}.get(s["symbol"], s["symbol"])
        if base in (ETFS if s["isEtf"] else STOCKS):
            add(base, "etf" if s["isEtf"] else "stock", s.get("marketCap"))
    rows = []
    for group, items in groups.items():
        if len(items) < 30:
            raise ValueError(f"Only {len(items)} matched in {group}")
        top = sorted(items.values(), key=lambda x: (-x["cap"], x["symbol"]))[:30]
        rows.extend(dict(item, rank=i) for i, item in enumerate(top, 1))
    return rows


class Hub:
    def __init__(self, path, client):
        self.folder = Path(path).parent
        self.client = client
        self.db = sqlite3.connect(path)
        self.db.executescript("""
        PRAGMA journal_mode=WAL;
        CREATE TABLE IF NOT EXISTS bars(s TEXT,f TEXT,t INTEGER,raw TEXT,PRIMARY KEY(s,f,t)) WITHOUT ROWID;
        CREATE INDEX IF NOT EXISTS expiry ON bars(f,t);
        CREATE TABLE IF NOT EXISTS ranking(id INTEGER PRIMARY KEY,stamp INTEGER,raw TEXT);
        """)
        row = self.db.execute("SELECT stamp,raw FROM ranking WHERE id=1").fetchone()
        self.stamp, self.rows = (row[0], json.loads(row[1])) if row else (0, [])
        self.error = None
        self.gate = asyncio.Lock()
        self.next = 0
        self.locks = defaultdict(asyncio.Lock)
        self.live = {}
        self.counts = Counter()
        self.failures = {}

    async def public(self, name, **params):
        async with self.gate:
            await asyncio.sleep(max(0, self.next - time.monotonic()))
            self.next = time.monotonic() + 0.16
        self.counts["upstream"] += 1
        response = await self.client.get(BASE + name, params=params)
        if response.status_code in (418, 429):
            self.next = time.monotonic() + 60
            raise HTTPException(429, "Rate limited")
        response.raise_for_status()
        body = response.json()
        if body.get("code") != 0 or not isinstance(body.get("data"), list):
            raise ValueError("Invalid Bitunix response")
        return body["data"]

    async def refresh(self):
        key = os.getenv("FMP_API_KEY")
        pairs = await self.public("trading_pairs")

        async def markets(**params):
            r = await self.client.get(
                "https://api.coingecko.com/api/v3/coins/markets",
                params=dict(
                    order="market_cap_desc", vs_currency="usd", per_page=250, **params
                ),
            )
            r.raise_for_status()
            return r.json()

        securities = []
        if not key:
            bases = {p["base"] for p in pairs if p.get("symbolStatus") == "OPEN"}
            for url, etf in CAP_FILES:
                r = await self.client.get(url, timeout=35)
                r.raise_for_status()
                securities.extend(parse_caps(r.content, etf, bases))
        else:
            for etf in (True, False):
                r = await self.client.get(
                    "https://financialmodelingprep.com/stable/company-screener",
                    params=dict(
                        apikey=key,
                        isEtf=str(etf).lower(),
                        isActivelyTrading="true",
                        marketCapMoreThan=1000000000,
                        limit=10000,
                        exchange="NASDAQ,NYSE,AMEX",
                    ),
                )
                r.raise_for_status()
                batch = r.json()
                if not isinstance(batch, list) or not any(
                    x.get("marketCap") for x in batch
                ):
                    raise ValueError("Missing securities data")
                securities.extend(dict(x, isEtf=etf) for x in batch)
        coins = await markets()
        stable = await markets(category="stablecoins")
        if not stable:
            raise ValueError("Missing stablecoin list")
        rows = rank(
            pairs,
            coins,
            {c["id"] for c in stable},
            securities,
        )
        stamp = int(time.time())
        with self.db:
            self.db.execute(
                "REPLACE INTO ranking VALUES(1,?,?)", (stamp, json.dumps(rows))
            )
        self.stamp, self.rows, self.error = stamp, rows, None

    async def maintain(self):
        retry = 0
        while True:
            if time.time() - self.stamp >= 7 * DAY and time.time() >= retry:
                try:
                    await self.refresh()
                except Exception as exc:
                    retry = time.time() + 6 * 3600
                    # Never serialize request URLs containing credentials.
                    self.error = type(exc).__name__
                    log.warning("Ranking unavailable: %s", self.error)
            with self.db:
                for f, days in DAYS.items():
                    self.db.execute(
                        "DELETE FROM bars WHERE f=? AND t<?",
                        (f, int((time.time() - days * DAY) * 1000)),
                    )
            await asyncio.sleep(900)

    async def collect(self):
        # One low-priority page per turn. New closes always precede backfill.
        due = {}
        cursors = {}
        while True:
            await asyncio.sleep(0.2)
            now = int(time.time() * 1000)
            if not self.rows or now // 1000 - self.stamp >= 14 * DAY:
                await asyncio.sleep(3)
                continue
            keys = [(m["symbol"], f) for f in STEP for m in self.rows]
            key = next((k for k in keys if due.get(k, 0) <= now), None)
            history = key is None
            if history:
                if shutil.disk_usage(self.folder).free < 2 * 1024**3:
                    await asyncio.sleep(5)
                    continue
                key = next((k for k in keys if cursors.get(k, 1)), None)
                if key is None:
                    await asyncio.sleep(3)
                    continue
            s, f = key
            step = STEP[f]
            boundary = (now - 5000) // step * step
            if history:
                end = cursors.get(key, boundary)
                n = 200
            else:
                end = boundary
                last = self.db.execute(
                    "SELECT max(t) FROM bars WHERE s=? AND f=?", key
                ).fetchone()[0]
                n = min(200, max(2, (end - last) // step)) if last else 200
            try:
                rows = await self.page(s, f, n, end)
                if history:
                    earliest = int(rows[0]["time"]) if rows else 0
                    cursors[key] = (
                        earliest
                        if len(rows) == n and earliest > now - DAYS[f] * DAY * 1000
                        else 0
                    )
                else:
                    if s[:-4] not in STOCKS | ETFS and (
                        not rows or int(rows[-1]["time"]) != end - step
                    ):
                        raise ValueError("Latest close missing")
                    due[key] = boundary + step + 5000
                    self.failures.get(s, set()).discard(f)
            except Exception:
                self.failures.setdefault(s, set()).add(f)
                if history:
                    cursors[key] = 0
                else:
                    due[key] = now + 30000

    async def page(self, s, f, n, end, refresh=False):
        async with self.locks[s, f]:
            step = STEP[f]
            now = int(time.time() * 1000)
            boundary = now // step * step
            # Bitunix defaults to an exclusive upper bound at the current open.
            if end is None:
                end = boundary
            if end > now + 5000:
                raise ValueError("Future endTime")
            if end > boundary:
                cached = self.live.get((s, f))
                if (
                    cached
                    and cached[0] // step == now // step
                    and 0 <= now - cached[0] < 3000
                    and len(cached[1]) >= n
                ):
                    self.counts["hits"] += 1
                    return cached[1][-n:]
            elif not refresh and end % step == 0:
                rows = self.db.execute(
                    "SELECT t,raw FROM bars WHERE s=? AND f=? AND t>=? AND t<? ORDER BY t",
                    (s, f, end - step * n, end),
                ).fetchall()
                if len(rows) == n and all(
                    t == end - step * (n - i) for i, (t, _) in enumerate(rows)
                ):
                    self.counts["hits"] += 1
                    return [json.loads(raw) for _, raw in rows]
            params = dict(symbol=s, interval=f, limit=n, type="LAST_PRICE")
            params["endTime"] = end
            rows = sorted(
                await self.public("kline", **params), key=lambda b: int(b["time"])
            )
            seen = set()
            closed = []
            for b in rows:
                t = int(b["time"])
                o, h, l, c, v = (
                    float(b[k]) for k in ("open", "high", "low", "close", "baseVol")
                )
                if (
                    t in seen
                    or t % step
                    or t > boundary
                    or (end is not None and t >= end)
                    or not all(math.isfinite(x) for x in (o, h, l, c, v))
                    or min(o, l) <= 0
                    or not l <= c <= h
                    or v < 0
                ):
                    raise ValueError("Invalid candle")
                seen.add(t)
                if t + step <= now - 3000 and t >= now - DAYS[f] * DAY * 1000:
                    closed.append((s, f, t, json.dumps(b, allow_nan=False)))
            if len(rows) > n:
                raise ValueError("Oversized page")
            if s[:-4] not in STOCKS | ETFS and any(
                int(b["time"]) - int(a["time"]) != step for a, b in zip(rows, rows[1:])
            ):
                raise ValueError("Crypto history gap")
            with self.db:
                self.db.executemany(
                    "INSERT INTO bars VALUES(?,?,?,?) ON CONFLICT(s,f,t) DO UPDATE SET raw=excluded.raw WHERE raw!=excluded.raw",
                    closed,
                )
            if end > boundary:
                self.live[s, f] = now, rows
            return rows


@asynccontextmanager
async def lifespan(app):
    global hub
    folder = Path(os.getenv("HUB_DIR", "/feed"))
    folder.mkdir(exist_ok=True, parents=True)
    async with httpx.AsyncClient(timeout=10) as client:
        hub = Hub(folder / "bars.sqlite", client)
        tasks = [
            asyncio.create_task(hub.maintain()),
            asyncio.create_task(hub.collect()),
        ]
        hub.jobs = tasks
        try:
            yield
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            hub.db.close()


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


@app.get("/universe")
async def universe():
    if not hub.rows or not 0 <= time.time() - hub.stamp < 14 * DAY:
        raise HTTPException(503, "Rankings unavailable")
    return {"stamp": hub.stamp, "markets": hub.rows}


@app.get("/status")
async def status():
    if any(t.done() for t in getattr(hub, "jobs", [])):
        raise HTTPException(503, "Collection task stopped")
    markets = []
    for row in hub.rows:
        latest = {
            f: hub.db.execute(
                "SELECT max(t) FROM bars WHERE s=? AND f=?", (row["symbol"], f)
            ).fetchone()[0]
            for f in STEP
        }
        markets.append(
            dict(
                row,
                latest=latest,
                errors=sorted(hub.failures.get(row["symbol"], set())),
            )
        )
    return dict(
        stamp=hub.stamp,
        markets=markets,
        error=hub.error,
        counts=hub.counts,
        healthy=bool(hub.rows and time.time() - hub.stamp < 14 * DAY),
    )


@app.get("/kline")
async def kline(
    interval: str,
    symbol: str = Query(pattern=SYMBOL),
    limit: int = Query(200, ge=1, le=200),
    endTime: int | None = Query(None, gt=0),
    type: str = "LAST_PRICE",
    refresh: bool = False,
):
    if interval not in STEP or type != "LAST_PRICE":
        raise HTTPException(400, "Unsupported kline")
    try:
        data = await hub.page(symbol, interval, limit, endTime, refresh)
    except HTTPException:
        raise
    except Exception:
        hub.failures.setdefault(symbol, set()).add(interval)
        raise HTTPException(502, "Bitunix page unavailable") from None
    hub.failures.get(symbol, set()).discard(interval)
    return {"code": 0, "data": data}


@app.get("/tickers")
async def tickers():
    return {"code": 0, "data": await hub.public("tickers")}
