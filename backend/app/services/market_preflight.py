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
                cached = (
                    client.get(local + "kline", params=params)
                    .raise_for_status()
                    .json()["data"]
                )
                time.sleep(0.5)
                direct = (
                    client.get(BASE + "kline", params=params).raise_for_status().json()
                )
                rows = values(cached)
                if (
                    direct["code"] != 0
                    or len(rows) != 3
                    or rows != values(direct["data"])
                    or (m["kind"] == "crypto" and rows[-1][0] != end - step)
                ):
                    raise SystemExit(f"Mismatch or missing data: {m['symbol']} {frame}")
            print(m["symbol"], "verified", flush=True)
        print("PASS 60 markets / 240 windows")


if __name__ == "__main__":
    main()
