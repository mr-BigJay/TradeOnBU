"""One-off comparison from inside the hub container before enabling consumers."""

import time
from decimal import Decimal
import httpx
from app.services.market_hub import BASE, STEP


def values(rows):
    return sorted(
        tuple(
            Decimal(str(b[k]))
            for k in ("time", "open", "high", "low", "close", "baseVol")
        )
        for b in rows
    )


def verify(client, local, params, kind):
    label = f"{params['symbol']} {params['interval']} end={params['endTime']}"
    for attempt in range(3):
        try:
            if attempt:
                time.sleep(3 * attempt)
                # Revalidate stale cache entries through the same rate-limited feed.
                client.get(
                    local + "kline", params={**params, "refresh": True}
                ).raise_for_status()
            cached = (
                client.get(local + "kline", params=params).raise_for_status().json()
            )
            time.sleep(0.5)
            direct = client.get(BASE + "kline", params=params).raise_for_status().json()
            if direct.get("code") != 0:
                raise ValueError(
                    f"Bitunix code={direct.get('code')} msg={str(direct.get('msg'))[:120]}"
                )
            rows, actual = values(cached["data"]), values(direct["data"])
            if len(rows) != 3 or len(actual) != 3:
                raise ValueError(f"count hub={len(rows)} exchange={len(actual)}")
            for a, b in zip(rows, actual):
                for field, x, y in zip(
                    ("time", "open", "high", "low", "close", "baseVol"), a, b
                ):
                    if x != y:
                        raise ValueError(f"t={a[0]} {field} hub={x} exchange={y}")
            if (
                kind == "crypto"
                and rows[-1][0] != params["endTime"] - STEP[params["interval"]]
            ):
                raise ValueError(f"stale crypto last={rows[-1][0]}")
            return
        except (
            ValueError,
            KeyError,
            TypeError,
            ArithmeticError,
            httpx.HTTPError,
        ) as exc:
            print(f"{label} attempt={attempt+1}/3 {exc}", flush=True)
            if isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code in (
                418,
                429,
            ):
                time.sleep(65)
            if attempt == 2:
                raise SystemExit(f"Verification failed: {label}") from None


def main():
    with httpx.Client(timeout=25) as client:
        local = "http://127.0.0.1:8010/"
        for _ in range(45):
            status = client.get(local + "status").raise_for_status().json()
            if status["error"]:
                raise SystemExit("Ranking failed: " + status["error"])
            if status["healthy"]:
                break
            time.sleep(2)
        markets = client.get(local + "universe").raise_for_status().json()["markets"]
        if (
            len(set(m["symbol"] for m in markets)) != 60
            or sum(m["group"] == "stocks" for m in markets) != 30
        ):
            raise SystemExit("Incomplete 30+30 universe")
        for m in markets:
            for frame in ("1m", "1h", "4h", "1d"):
                step = STEP[frame]
                end = (int(time.time() * 1000) - 5000) // step * step
                params = dict(
                    symbol=m["symbol"],
                    interval=frame,
                    endTime=end,
                    limit=3,
                    type="LAST_PRICE",
                )
                verify(client, local, params, m["kind"])
            print(m["symbol"], "verified", flush=True)
        print("PASS 60 markets / 240 windows")


if __name__ == "__main__":
    main()
