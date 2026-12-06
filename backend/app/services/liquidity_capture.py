"""Capture the three rendered CoinGlass pages in a dedicated browser context."""
import asyncio
import json
import os
import re
import tempfile
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

PAGES = {
    "large_orders": "https://www.coinglass.com/large-orderbook-statistics/BTC",
    "heatmap": "https://www.coinglass.com/pro/futures/LiquidationHeatMap",
    "max_pain": "https://www.coinglass.com/liquidation-maxpain",
}


def source_time(source, text, now):
    patterns = {
        "heatmap": r"Updated\s+(\d\d:\d\d)\b",
        "max_pain": r"Data\s+(\d\d-\d\d\s+\d\d:\d\d)\b",
        "large_orders": r"(\d\d-\d\d\s+\d\d:\d\d)\s+[^\n]*?placed",
    }
    match = re.search(patterns[source], text, re.I)
    if not match:
        raise ValueError(f"{source}: source time unavailable")
    value = match[1]
    if source == "heatmap":
        hour, minute = map(int, value.split(":"))
        stamp = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if stamp > now:
            stamp -= timedelta(days=1)
    else:
        stamp = datetime.strptime(f"{now.year}-{value}", "%Y-%m-%d %H:%M").replace(tzinfo=timezone.utc)
        if stamp > now and now.month == 1 and stamp.month == 12:
            stamp = stamp.replace(year=now.year - 1)
    if not timedelta(0) <= now - stamp <= timedelta(hours=12):
        raise ValueError(f"{source}: stale or future source time")
    return stamp.isoformat()


async def choose(page, control, desired):
    button = page.locator("button:visible, [role=combobox]:visible").filter(has_text=re.compile(control, re.I)).first
    pattern = re.compile(desired, re.I)
    if not pattern.search(await button.inner_text()):
        await button.click()
        await page.get_by_text(pattern, exact=False).filter(visible=True).last.click()
    if not pattern.search(await button.inner_text()):
        raise ValueError(f"unverified control: {control}")


async def capture_page(context, source, target):
    page = await context.new_page()
    page.set_default_timeout(12000)
    try:
        response = await page.goto(PAGES[source], wait_until="domcontentloaded", timeout=35000)
        if not response or response.status >= 400:
            raise ValueError(f"HTTP {response.status if response else 'unavailable'}")
        if source == "large_orders":
            await choose(page, "Symbol", r"\bBTC\b")
            await choose(page, "Timeframe", r"\b5m\b")
            await choose(page, "Size threshold", r"[≥>]\s*\$?10M\b")
            await page.get_by_text("New walls", exact=True).first.click()
            ready = r"Nearest ask wall"
        elif source == "max_pain":
            await choose(page, "Window", r"\b12H\b")
            await page.get_by_role("row").filter(has_text=re.compile(r"\bBTC\b")).last.click()
            ready = r"Short pain above"
        else:
            await page.get_by_text("Model 1", exact=True).first.click()
            await page.get_by_text("Pair", exact=True).first.click()
            await choose(page, "BTCUSDT|Binance", r"BTCUSDT\s*Binance")
            await choose(page, r"Range|^\s*\d+\s*(day|hour)", r"\b3\s*days?\b")
            await choose(page, r"Lens|^Heat$|^Liquidity$", r"\bHeat\b")
            ready = r"Key liquidation levels"
        await page.get_by_text(re.compile(ready,re.I)).first.wait_for()
        await page.wait_for_function("""() => [...document.querySelectorAll('svg,canvas')].some(e=>{
          const b=e.getBoundingClientRect();return b.width>250 && b.height>150})""")
        text = await page.locator("body").inner_text()
        stamp = source_time(source, text, datetime.now(timezone.utc))
        await page.screenshot(path=str(target), type="png", full_page=True, animations="disabled")
        return {"source_updated_at": stamp, "media_type": "image/png"}
    except Exception as exc:
        raise ValueError(f"{source}: {str(exc)[:160]}") from exc
    finally:
        await page.close()


def session_options():
    """Only import CoinGlass state, even after an OAuth login on another origin."""
    from urllib.parse import urlsplit

    path = os.getenv("LIQUIDITY_COINGLASS_SESSION")
    if not path:
        return {}
    try:
        state = json.loads(Path(path).read_text())
        def allowed(host):
            host = (host or "").lower().lstrip(".")
            return host == "coinglass.com" or host.endswith(".coinglass.com")
        cookies = [c for c in state["cookies"] if allowed(c["domain"])]
        origins = [o for o in state["origins"] if allowed(urlsplit(o["origin"]).hostname)]
        if not (cookies or origins):
            raise ValueError()
    except (OSError, KeyError, TypeError, ValueError) as exc:
        raise ValueError("CoinGlass session unavailable; renew the private browser session") from exc
    return {"storage_state": {"cookies": cookies, "origins": origins}}


async def collect(root: Path, slot: str):
    """Atomic publication, including reuse after a restart before review creation."""
    ident = uuid.uuid5(uuid.NAMESPACE_URL, "tradeonbu:coinglass:"+slot).hex
    dest = root / ident
    if dest.exists():
        return json.loads((dest / "manifest.json").read_text())
    endpoint = os.getenv("LIQUIDITY_BROWSER_WS")
    if not endpoint:
        raise ValueError("CoinGlass browser connection is not configured")
    from playwright.async_api import async_playwright
    root.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(dir=root, prefix=".capture-") as work:
        stage = Path(work) / ident
        stage.mkdir()
        async with async_playwright() as pw:
            browser = await pw.chromium.connect(endpoint, timeout=15000)
            try:
                context = await browser.new_context(locale="en-US", timezone_id="UTC",
                                                    viewport={"width":1920,"height":1200}, **session_options())
                results = await asyncio.gather(*(capture_page(context,k,stage/k) for k in PAGES),
                                               return_exceptions=True)
                for result in results:
                    if isinstance(result, BaseException):
                        raise result
            finally:
                await browser.close()
        manifest = {"id":ident, "method":"browser", "received_at":datetime.now(timezone.utc).isoformat(),
                    "images":dict(zip(PAGES, results))}
        (stage/"manifest.json").write_text(json.dumps(manifest))
        stage.rename(dest)
        return manifest
