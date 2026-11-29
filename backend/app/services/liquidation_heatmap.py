"""Anonymous BTC liquidation heatmap for scheduled four-hour reviews."""
import asyncio
import json
import math
from datetime import datetime, timezone

import httpx

URL = "https://api.bitcoincounterflow.com/api/mcp"
_lock = asyncio.Lock()
_cached = {}


async def _rpc(client, method, params, number=None):
    body = {"jsonrpc": "2.0", "method": method, "params": params}
    if number is not None:
        body["id"] = number
    response = await client.post(URL, json=body)
    response.raise_for_status()
    if session := response.headers.get("mcp-session-id"):
        client.headers["Mcp-Session-Id"] = session
    if number is None:
        return
    if "text/event-stream" in response.headers.get("content-type", ""):
        lines = []
        for line in [*response.text.splitlines(), ""]:
            if line.startswith("data:"):
                lines.append(line[5:].lstrip())
            elif not line and lines:
                message = json.loads("\n".join(lines))
                lines.clear()
                if message.get("id") == number:
                    break
        else:
            raise ValueError("missing_rpc_response")
    else:
        message = response.json()
    if message.get("id") != number or not isinstance(message.get("result"), dict):
        raise ValueError("invalid_rpc_response")
    return message["result"]


async def _fetch():
    async with httpx.AsyncClient(headers={"Accept": "application/json, text/event-stream"}) as client:
        init = await _rpc(client, "initialize", {
            "protocolVersion": "2025-03-26", "capabilities": {},
            "clientInfo": {"name": "TradeOnBU", "version": "1"}}, 1)
        client.headers["MCP-Protocol-Version"] = init["protocolVersion"]
        await _rpc(client, "notifications/initialized", {})
        result = await _rpc(client, "tools/call", {"name": "get_liquidation_heatmap",
                           "arguments": {"metric": "liquidation-heatmap"}}, 2)
    if result.get("isError"):
        raise ValueError("heatmap_tool_error")
    return parse_rows(result["structuredContent"]["data"])


def parse_rows(rows):
    if not isinstance(rows, list) or not 1 < len(rows) <= 100:
        raise ValueError("unexpected_heatmap_grid")
    grid = []
    for row in rows:
        values = [float(row[key]) for key in ("price", "volume", "long", "short")]
        if not all(math.isfinite(v) and v >= 0 for v in values) or values[0] == 0:
            raise ValueError("invalid_heatmap_value")
        grid.append(values)
    grid.sort()
    if len({r[0] for r in grid}) != len(grid):
        raise ValueError("duplicate_heatmap_price")
    return grid


async def for_review(trigger, now_ms, previous):
    global _cached
    slot = now_ms // 14_400_000
    saved = ((previous or {}).get("analyst_summary") or {}).get("liquidation_heatmap") or {}
    async with _lock:
        for item in (_cached, saved):
            if item.get("slot") == slot:
                return item
        if trigger != "scheduled":
            return {"status": "not_sampled"}
        info = {"slot": slot, "source": "BitcoinCounterFlow anonymous heatmap",
                "source_updated_at": None, "volume_unit": "unspecified"}
        try:
            rows = await asyncio.wait_for(_fetch(), timeout=12)
            info.update(status="available", received_at=datetime.now(timezone.utc).isoformat(),
                        columns=["price", "volume", "long", "short"], rows=rows)
        except (httpx.HTTPError, TimeoutError, KeyError, ValueError, TypeError, AttributeError, OverflowError) as exc:
            info.update(status="unavailable", reason=type(exc).__name__)
        _cached = info
        return info
