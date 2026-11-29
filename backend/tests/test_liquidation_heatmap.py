import asyncio
from unittest.mock import AsyncMock, patch

from app.services import liquidation_heatmap as heatmap


def test_vps_grid_and_single_call_per_slot():
    rows = [{"price": 57000, "volume": 3, "long": 3, "short": 0},
            {"price": 61000, "volume": 2, "long": 0, "short": 2}]
    fetch = AsyncMock(return_value=heatmap.parse_rows(rows))
    async def replay():
        with patch.object(heatmap, "_cached", {}), patch.object(heatmap, "_fetch", fetch):
            assert (await heatmap.for_review("manual", 0, {}))["status"] == "not_sampled"
            result = await heatmap.for_review("scheduled", 0, {})
            assert result["source_updated_at"] is None
            assert result["rows"][0] == [57000, 3, 3, 0]
            assert await heatmap.for_review("scheduled", 1000, {}) == result
            fetch.assert_awaited_once()
            fetch.side_effect = TimeoutError()
            assert (await heatmap.for_review("scheduled", 14400000, {}))["status"] == "unavailable"
    asyncio.run(replay())
