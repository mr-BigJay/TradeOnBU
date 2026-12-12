import asyncio
import time
from unittest.mock import AsyncMock

import httpx
import pytest
from app.services import market_hub as h


def fixtures():
    stocks = sorted(h.STOCKS)[:35]
    coins = [dict(id=str(i), symbol="c" + str(i), market_cap=i + 1) for i in range(35)]
    sec = [dict(symbol=s, isEtf=False, marketCap=i + 1) for i, s in enumerate(stocks)]
    sec.append(dict(symbol="SPY", isEtf=True, marketCap=10000))
    pairs = [
        dict(symbol=s + "USDT", base=s, quote="USDT", symbolStatus="OPEN")
        for s in stocks + ["SPY"] + [c["symbol"].upper() for c in coins]
    ]
    return pairs, coins, sec


def test_rank_excludes_stables_closed_and_duplicate_symbols():
    pairs, coins, sec = fixtures()
    pairs[-1]["symbolStatus"] = "STOP"
    rows = h.rank(pairs, coins + [coins[30]], {"33"}, sec)
    assert len({r["symbol"] for r in rows}) == 60
    assert rows[0]["symbol"] == "C32USDT"
    assert rows[30]["symbol"] == "SPYUSDT" and rows[30]["kind"] == "etf"
    assert rows[-1]["rank"] == 30
    with pytest.raises(ValueError):
        h.rank(pairs, coins, {}, sec[:29])


@pytest.mark.asyncio
@pytest.mark.parametrize("with_key", [False, True])
async def test_weekly_restart(tmp_path, monkeypatch, with_key):
    pairs, coins, sec = fixtures()

    def handler(req):
        if "coingecko" in req.url.host:
            data = [{"id": "stable"}] if "category" in req.url.params else coins
        elif req.url.host == "companiesmarketcap.com":
            etf = "/etfs/" in req.url.path
            return httpx.Response(
                200,
                text="Symbol,marketcap\n"
                + "".join(
                    f"{r['symbol']},{r['marketCap']}\n"
                    for r in sec
                    if r["isEtf"] == etf
                ),
            )
        elif "financialmodelingprep" in req.url.host:
            data = [s for s in sec if s["isEtf"] == (req.url.params["isEtf"] == "true")]
        else:
            data = {"code": 0, "data": pairs}
        return httpx.Response(200, json=data)

    monkeypatch.setenv("FMP_API_KEY", "fake" if with_key else "")
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        hub = h.Hub(tmp_path / "data", client)
        await hub.refresh()
        hub.db.close()
        restored = h.Hub(tmp_path / "data", client)
        assert restored.rows == hub.rows
        restored.refresh = AsyncMock()

        async def stop(_):
            raise asyncio.CancelledError

        monkeypatch.setattr(asyncio, "sleep", stop)
        for days in (0, 6, 7):
            restored.stamp = int(time.time()) - days * h.DAY
            with pytest.raises(asyncio.CancelledError):
                await restored.maintain()
            assert restored.refresh.await_count == int(days == 7)
        restored.db.close()


@pytest.mark.asyncio
async def test_persistent_shared_pages_and_forming(tmp_path):
    hub = h.Hub(tmp_path / "cache", None)
    step = 60000
    end = int(time.time() * 1000) // step * step - step

    def bar(t):
        return dict(
            time=str(t),
            open="100",
            low="99",
            high="101",
            close="100",
            baseVol="100.00000000001",
        )

    batch = [bar(end - step * i) for i in (3, 2, 1)]
    hub.public = AsyncMock(return_value=batch)
    a, b = await asyncio.gather(*(hub.page("BTCUSDT", "1m", 3, end) for _ in range(2)))
    assert a == b == batch and hub.public.await_count == 1
    hub.db.close()
    hub = h.Hub(tmp_path / "cache", None)
    assert await hub.page("BTCUSDT", "1m", 2, end) == batch[1:]
    hub.public = AsyncMock(return_value=[bar(end + step)])
    await hub.page("BTCUSDT", "1m", 1, end + step + 1)
    assert hub.db.execute("SELECT max(t) FROM bars").fetchone()[0] == end - step
    hub.public = AsyncMock(return_value=[bar(end), bar(end)])
    with pytest.raises(ValueError):
        await hub.page("BTCUSDT", "1m", 2, end + step)
    assert hub.db.execute("SELECT count(*) FROM bars").fetchone()[0] == 3
    hub.db.close()


@pytest.mark.asyncio
async def test_routes(tmp_path, monkeypatch):
    hub = h.Hub(tmp_path / "db", None)
    monkeypatch.setattr(h, "hub", hub, raising=False)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=h.app), base_url="http://test"
    ) as client:
        assert (await client.get("/universe")).status_code == 503
        assert (
            await client.get("/kline?symbol=BTCUSDT&interval=1m&limit=201")
        ).status_code == 422
        assert (await client.get("/status")).json()["healthy"] is False
        assert (await client.post("/kline")).status_code == 405
    hub.db.close()


def test_no_key_cap_validation():
    with pytest.raises(ValueError):
        h.parse_caps(b"<html>error</html>", True, {"SPY"})
    with pytest.raises(ValueError):
        h.parse_caps(b"Symbol,marketcap\nSPY,nan", True, {"SPY"})
    assert (
        h.parse_caps(b"Symbol,marketcap\nGOOG,100", False, {"GOOGL"})[0]["symbol"]
        == "GOOGL"
    )


@pytest.mark.parametrize("permanent", [True, False])
def test_preflight_refresh(monkeypatch, permanent, capsys):
    from app.services import market_preflight as check

    monkeypatch.setattr(check.time, "sleep", lambda n: None)
    calls = []

    def handler(req):
        assert req.url.params["endTime"] == "240000"
        calls.append(req.url.params.get("refresh"))
        wrong = req.url.host == "localhost" and (permanent or "true" not in calls)
        return httpx.Response(
            200,
            json={
                "code": 0,
                "data": [
                    dict(
                        time=i * 60000,
                        open=1,
                        high=2,
                        low=1,
                        close=1,
                        baseVol=2 if wrong else 1,
                    )
                    for i in (1, 2, 3)
                ],
            },
        )

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        args = (
            client,
            "http://localhost/",
            dict(symbol="SPCXUSDT", interval="1m", endTime=240000, limit=3),
            "stock",
        )
        if permanent:
            with pytest.raises(SystemExit):
                check.verify(*args)
        else:
            check.verify(*args)
    assert "baseVol hub=2 exchange=1" in capsys.readouterr().out
    assert calls.count("true") == (2 if permanent else 1)
