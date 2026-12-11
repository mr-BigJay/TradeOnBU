import unittest
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
from app.models import LiquidationEvent
from app.services.liquidation_intelligence.sr_heatmap import observed_heatmap, summarize, WINDOW_MS

class HeatmapTests(unittest.IsolatedAsyncioTestCase):
    def test_merge_and_intensity(self):
        result=summarize([(46000,"binance","long",100.,2),
                          (46000,"bybit","short",300.,1),
                          (46250,"bybit","long",100.,1),
                          (46000,"other","long",1000.,1)],125)
        self.assertEqual(result["event_count"],4)
        self.assertEqual(result["bands"][0]["observed_notional_usd"],400)
        self.assertEqual(result["bands"][0]["long_notional_usd"],100)
        self.assertEqual(result["bands"][0]["short_notional_usd"],300)
        self.assertEqual(result["bands"][1]["intensity"],.25)
        self.assertEqual(summarize([],125)["bands"],[])

    def test_cap_preserves_total_count(self):
        rows=[(45000+i*125,"binance","long",float(i+1),1) for i in range(30)]
        result=summarize(rows,125)
        self.assertEqual(len(result["bands"]),24)
        self.assertEqual(result["event_count"],30)
        self.assertEqual(result["total_bands"],30)

    async def test_sql_filters_and_price_buckets(self):
        engine=create_async_engine("sqlite+aiosqlite:///:memory:")
        try:
            async with engine.begin() as conn:
                await conn.run_sync(LiquidationEvent.__table__.create)
            now=1800000000000
            async with async_sessionmaker(engine)() as session:
                for i,(src,side,price,notional,ts,symbol) in enumerate([
                    ("binance","long",46100,100,now-1,"BTCUSDT"),
                    ("bybit","short",46120,300,now-2,"BTCUSDT"),
                    ("binance","long",46200,200,now-3,"BTCUSDT"),
                    ("binance","long",46100,900,now-WINDOW_MS-1,"BTCUSDT"),
                    ("binance","long",46100,900,now+1,"BTCUSDT"),
                    ("other","long",46100,900,now-1,"BTCUSDT"),
                    ("binance","long",46100,900,now-1,"ETHUSDT"),
                ]):
                    session.add(LiquidationEvent(dedupe_key=str(i),source_exchange=src,
                      symbol=symbol,event_timestamp_ms=ts,received_timestamp_ms=ts,
                      liquidated_position_side=side,native_order_side="SELL",
                      price=price,quantity_btc=notional/price,estimated_notional_usd=notional,
                      price_type="avg_fill_price"))
                await session.commit()
                result=await observed_heatmap(session,"BTCUSDT","1h",now)
                self.assertEqual(result["event_count"],3)
                self.assertEqual(result["bands"][0]["low"],46000)
                self.assertEqual(result["bands"][0]["high"],46125)
                self.assertEqual(result["bands"][0]["observed_notional_usd"],400)
                self.assertEqual(result["sources"]["binance"]["event_count"],2)
                self.assertFalse((await observed_heatmap(session,"ETHUSDT","1h",now))["supported"])
        finally:
            await engine.dispose()

if __name__=="__main__":
    unittest.main()
