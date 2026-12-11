import math
import unittest
from app.services.sr_structure import detect, detect_legacy
from app.services.sr_scanner import universe

class SRTests(unittest.TestCase):
    def bars(self):
        rows=[]
        for i in range(240):
            p=100+5*math.sin(2*math.pi*i/32)
            rows.append([i*3600000,p,p+.25,p-.25,p])
        return rows

    def test_legacy_repeated_reactions(self):
        bars=self.bars()
        zones=detect_legacy(bars)
        self.assertTrue(any(z["kind"]=="support" for z in zones))
        self.assertTrue(any(z["kind"]=="resistance" for z in zones))
        self.assertLessEqual(len(zones),6)
        for z in zones:
            self.assertGreaterEqual(z["touches"],2)
            self.assertLessEqual(z["high"]-z["low"],.011*bars[-1][4])
            self.assertLessEqual(z["last"],bars[-9][0])
            self.assertGreaterEqual(z["score"],55)

    def test_merge_nearby_zones_without_duplicate_touches(self):
        from app.services.sr_structure import merge_close_zones
        bars=self.bars()
        times=[b[0] for b in bars]
        def zone(kind,lo,hi,score,indices):
            return dict(kind=kind,low=lo,high=hi,center=(lo+hi)/2,
                        score=score,touches=len(indices),flip=False,reaction=2.,
                        first=times[indices[0]],last=times[indices[-1]],
                        distance=1.,touch_times=[times[i] for i in indices])
        zones=[
            zone("resistance",59450,59510,94,[8,40,72]),
            zone("resistance",60140,60210,93,[40,73,104]),
            zone("resistance",60900,60960,85,[16,48,80]),
            zone("support",45420,45490,81,[8,40,72]),
            zone("support",46080,46150,70,[40,73,104]),
        ]
        merged=merge_close_zones(zones,600,47000,bars)
        support=[z for z in merged if z["kind"]=="support"]
        resistance=[z for z in merged if z["kind"]=="resistance"]
        self.assertEqual(len(support),1)
        self.assertEqual(len(resistance),2)
        self.assertEqual((support[0]["low"],support[0]["high"]),(45420,46150))
        first=next(z for z in resistance if z["low"]==59450)
        self.assertEqual(first["high"],60210)
        self.assertEqual(first["score"],94)
        self.assertEqual(first["touches"],4)
        self.assertAlmostEqual(first["distance"],26.489,places=3)
        self.assertTrue(all(z["high"]-z["low"]<=.018*z["center"] for z in merged))

    def test_merge_never_combines_opposite_roles(self):
        from app.services.sr_structure import merge_close_zones
        bars=self.bars()
        times=[bars[8][0],bars[32][0]]
        base=dict(low=99.9,high=100.1,center=100.,score=80,touches=2,
                  flip=False,reaction=2.,first=times[0],last=times[1],
                  distance=0.,touch_times=times)
        merged=merge_close_zones([dict(base,kind="support"),dict(base,kind="resistance")],1.,100.,bars)
        self.assertEqual({z["kind"] for z in merged},{"support","resistance"})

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

    def test_progressive_publication(self):
        from app.services import sr_scanner as scanner
        from unittest.mock import patch
        from tempfile import TemporaryDirectory
        from pathlib import Path
        from copy import deepcopy
        assets=["BTC","NVDA"]
        pairs=[dict(symbol=s+"USDT",base=s,quote="USDT",symbolStatus="OPEN") for s in assets]
        tickers=[dict(symbol=s+"USDT",lastPrice="1",quoteVol="10") for s in assets]
        snapshots=[]
        with TemporaryDirectory() as tmp, patch.object(scanner,"BOOK",Path(tmp)/"snapshot.json"), patch.object(scanner,"get",side_effect=[pairs,tickers]), patch.object(scanner,"history",return_value=self.bars()), patch.object(scanner,"detect",return_value=[]), patch.object(scanner,"save",side_effect=lambda r:snapshots.append(deepcopy(r))):
            scanner.scan(None)
        self.assertEqual(len(snapshots[0]["markets"]),2)
        self.assertEqual(snapshots[0]["progress"],dict(done=0,total=6,scanning=True))
        self.assertEqual(snapshots[1]["progress"]["done"],3)
        self.assertEqual(snapshots[-1]["progress"],dict(done=6,total=6,scanning=False))
        self.assertTrue(all(len(v)==3 for v in snapshots[-1]["results"].values()))

    def history_fixture(self, symbol="BTCUSDT", bad=None, gap=False):
        from app.services import sr_scanner as scanner
        from unittest.mock import patch
        step,cap=scanner.FRAMES["1h"]
        rows=[]
        for i in range(2400):
            t=(i+1)*step
            if gap and i>=1200: t+=48*step
            rows.append(dict(time=t,open="100",high="101",low="99",close="100"))
        # Exactly at the boundary between two 200-candle pages: open
        # equals the prior close but lies below the actual traded low.
        carried_index=2200
        rows[carried_index].update(open="100",high="104",low="101",close="102")
        if bad=="open": rows[600]["open"]="98"
        if bad=="close": rows[600]["close"]="105"
        if bad=="nan": rows[600]["open"]="nan"
        now=rows[-1]["time"]+step
        if gap: now+=2*step
        def page(client,name,**params):
            return list(reversed([r for r in rows if r["time"]<params["endTime"]][-200:]))
        with patch.object(scanner,"CACHE",{}),patch.object(scanner,"get",side_effect=page):
            bars=scanner.history(None,symbol,"1h",now)
            if not gap:
                self.assertEqual(scanner.history(None,symbol,"1h",now),bars)
        return bars,rows[carried_index]["time"],cap

    def test_carried_open_across_page_preserves_raw_extremes(self):
        bars,t,cap=self.history_fixture()
        self.assertEqual(len(bars),cap)
        self.assertEqual(next(b for b in bars if b[0]==t),[t,100.,104.,101.,102.])

    def test_unverified_or_invalid_ohlc_rejected(self):
        for bad in ("open","close","nan"):
            with self.subTest(bad=bad),self.assertRaisesRegex(ValueError,"Invalid OHLC"):
                self.history_fixture(bad=bad)

    def test_stock_session_gaps_allowed_crypto_not(self):
        bars,t,cap=self.history_fixture(symbol="NVDAUSDT",gap=True)
        self.assertEqual(len(bars),cap-50)
        self.assertTrue(any(b[0]-a[0]>3600000 for a,b in zip(bars,bars[1:])))
        with self.assertRaisesRegex(ValueError,"Latest closed candle unavailable|Missing candles"):
            self.history_fixture(gap=True)

if __name__=="__main__":
    unittest.main()
