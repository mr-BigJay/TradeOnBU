import math
import unittest
from app.services.sr_structure import detect
from app.services.sr_scanner import universe

class SRTests(unittest.TestCase):
    def bars(self):
        rows=[]
        for i in range(240):
            p=100+5*math.sin(2*math.pi*i/32)
            rows.append([i*3600000,p,p+.25,p-.25,p])
        return rows

    def test_repeated_reactions(self):
        bars=self.bars()
        zones=detect(bars)
        self.assertTrue(any(z["kind"]=="support" for z in zones))
        self.assertTrue(any(z["kind"]=="resistance" for z in zones))
        self.assertLessEqual(len(zones),6)
        for z in zones:
            self.assertGreaterEqual(z["touches"],2)
            self.assertLessEqual(z["high"]-z["low"],.011*bars[-1][4])
            self.assertLessEqual(z["last"],bars[-9][0])
            self.assertGreaterEqual(z["score"],55)

    def test_short_history(self):
        with self.assertRaises(ValueError):
            detect(self.bars()[:20])

    def test_rank_and_equity_reservation(self):
        assets=["C"+str(i) for i in range(60)]+["NVDA","AAPL","USDC"]
        pairs=[dict(symbol=s+"USDT",base=s,quote="USDT",symbolStatus="OPEN") for s in assets]
        tickers=[dict(symbol=s+"USDT",lastPrice="1",quoteVol=str(1000-i)) for i,s in enumerate(assets)]
        rows=universe(pairs,tickers)
        self.assertEqual(len(rows),32)
        self.assertNotIn("USDCUSDT",[r["symbol"] for r in rows])
        self.assertEqual(sum(r["group"]=="stocks" for r in rows),2)
        self.assertEqual([r["rank"] for r in rows if r["group"]=="other"],list(range(1,31)))
        self.assertEqual([r["rank"] for r in rows if r["group"]=="stocks"],[1,2])

    def test_independent_caps_and_zero_volume(self):
        from app.services.sr_scanner import STOCKS
        assets=["C"+str(i) for i in range(60)]+sorted(STOCKS)[:40]+["XAU","SPY","USDC"]
        pairs=[dict(symbol=s+"USDT",base=s,quote="USDT",symbolStatus="OPEN") for s in assets]
        tickers=[dict(symbol=s+"USDT",lastPrice="1",quoteVol="0" if s in STOCKS else "100") for s in assets]
        rows=universe(pairs,tickers)
        self.assertEqual(len(rows),60)
        for group in ("other","stocks"):
            self.assertEqual([r["rank"] for r in rows if r["group"]==group],list(range(1,31)))
        self.assertFalse({"XAUUSDT","SPYUSDT","USDCUSDT"} & {r["symbol"] for r in rows})

if __name__=="__main__":
    unittest.main()
