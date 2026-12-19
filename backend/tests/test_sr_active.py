import unittest
from app.services.sr_active import origin_candidates, lifecycle, detect_active, is_flip


def wave():
    anchors=[(0,104),(15,107),(35,100),(50,110),(57,94),
             (75,96),(90,95),(109,96),(129,95)]
    prices=[]
    for (a,x),(b,y) in zip(anchors,anchors[1:]):
        prices.extend(x+(y-x)*(i-a)/(b-a) for i in range(a,b))
    prices.append(95)
    return [[i*3600000,prices[max(0,i-1)],max(prices[max(0,i-1)],p)+.2,
             min(prices[max(0,i-1)],p)-.2,p] for i,p in enumerate(prices)]


def origin():
    return dict(sign=-1,kind="resistance",low=109,high=110,atr=1,
                origin=0,confirmed=3)


def series(values):
    return [[i*3600000,p,p+.1,p-.1,p] for i,p in enumerate(values)]


class ActiveZoneTests(unittest.TestCase):
    def test_strong_origin_and_bos_symmetric(self):
        bars=wave()
        z=next(z for z in origin_candidates(bars) if z["sign"]==-1 and z["origin"] in (50,51))
        self.assertTrue(z["bos"])
        self.assertTrue(z["structural"])
        self.assertEqual(lifecycle(bars,z)["state"],"Fresh")
        self.assertTrue(any(v["first"]==bars[z["origin"]][0] and v["bos"] for v in detect_active(bars)))
        reflected=[[t,200-o,200-l,200-h,200-c] for t,o,h,l,c in bars]
        mirrored=next(v for v in origin_candidates(reflected) if v["sign"]==1 and v["origin"]==z["origin"])
        self.assertTrue(mirrored["bos"])
        self.assertAlmostEqual(mirrored["low"],200-z["high"])
        self.assertAlmostEqual(mirrored["high"],200-z["low"])

    def test_delayed_or_wick_only_move_rejected(self):
        bars=wave()
        # The same apparent high followed by no meaningful closing departure.
        for i in range(51,61):
            bars[i]=[bars[i][0],109.9,110.0,95.,109.9]
        self.assertFalse(any(z["sign"]==-1 and z["origin"] in (50,51) for z in origin_candidates(bars)))

    def test_consumed_after_three_retest_episodes(self):
        bars=series([110,108,107,106,109.2,109.3,107,106,105,
                     109.2,107,106,105,109.2,107,106,105])
        life=lifecycle(bars,origin())
        self.assertEqual(len(life["retests"]),3)
        self.assertEqual(life["state"],"Consumed")

    def test_two_deep_retests_consume_zone(self):
        bars=series([110,108,107,106,109.8,107,106,105,109.8,107,106,105])
        self.assertEqual(lifecycle(bars,origin())["state"],"Consumed")

    def test_one_sustained_retest_is_not_automatically_consumed(self):
        bars=series([110,108,107,106,109.2,109.3,109.2,107,106,105,104])
        life=lifecycle(bars,origin())
        self.assertEqual(len(life["retests"]),1)
        self.assertEqual(life["state"],"Tested")

    def test_break_invalidates_even_if_price_returns(self):
        bars=series([110,108,107,106,110.1,110.2,108,107])
        self.assertEqual(lifecycle(bars,origin())["state"],"Invalidated")

    def test_weak_reaction_not_active(self):
        bars=series([110,108,107,106,109.2,108.7,108.6,108.6,108.6,108.6])
        self.assertEqual(lifecycle(bars,origin())["state"],"Weak")

    def test_flip_requires_old_origin_and_intervening_break(self):
        old=origin()
        new=dict(sign=1,kind="support",low=109.5,high=110.2,atr=1,origin=7,confirmed=10)
        bars=series([110,108,107,106,111,112,111,110,111,112,113])
        self.assertTrue(is_flip(bars,new,[old,new]))
        self.assertFalse(is_flip(bars,new,[new]))
        for i in (4,5,6):
            bars[i]=[bars[i][0],108,108.1,107.9,108]
        self.assertFalse(is_flip(bars,new,[old,new]))

    def test_90_day_bounded_active_output(self):
        bars=[]
        for i in range(17):
            bars.extend([[b[0]+i*130*3600000,*b[1:]] for b in wave()])
        bars=bars[-2160:]
        zones=detect_active(bars)
        self.assertLessEqual(len(zones),4)
        self.assertTrue(all(z["state"] in ("Fresh","Tested","Mitigated") for z in zones))
        self.assertTrue(all(z["score"]<=92 for z in zones))


if __name__=="__main__":
    unittest.main()


class ZoneBoundaryTests(unittest.TestCase):
    def test_isolated_small_close_does_not_flip(self):
        old=origin()
        new=dict(sign=1,low=109.5,high=110.2,origin=7)
        bars=series([110,108,107,106,110.2,109,108,110])
        self.assertFalse(is_flip(bars,new,[old]))
        bars[5][4]=110.1
        self.assertTrue(is_flip(bars,new,[old]))

    def test_price_inside_distal_half_still_in_zone(self):
        from unittest.mock import patch
        bars=series([109]*99+[109.6])
        z=dict(origin(),displacement=3,efficiency=.9,bos=True,structural=True)
        with patch("app.services.sr_active.origin_candidates",return_value=[z]):
            zones=detect_active(bars,"4h")
        self.assertEqual(len(zones),1)
        self.assertEqual(zones[0]["distance"],0)


class WiderBandTests(unittest.TestCase):
    def test_support_example_and_cap(self):
        from app.services.sr_active import widen_band
        original = dict(sign=1, low=.045288, high=.04544, atr=.00058, origin=12)
        z = widen_band(original, "1h")
        self.assertEqual(z["low"], original["low"])
        self.assertAlmostEqual(z["high"], .0457744)
        self.assertEqual(z["origin"], 12)
        self.assertEqual(original["high"], .04544)
        capped = widen_band(dict(original, high=.04573, atr=.003), "1h")
        self.assertAlmostEqual(capped["high"], original["low"]*1.011)

    def test_resistance_example_and_daily(self):
        from app.services.sr_active import widen_band
        original = dict(sign=-1, low=.05060046, high=.05111106, atr=.0014)
        z = widen_band(original, "4h")
        self.assertAlmostEqual(z["low"], .0500888388)
        self.assertEqual(z["high"], original["high"])
        self.assertEqual(widen_band(original, "1d"), original)

    def test_wider_bounds_used_in_detection(self):
        bars = wave()
        src = next(z for z in origin_candidates(bars,"4h") if z["sign"]==-1 and z["origin"] in (50,51))
        band = next(z for z in detect_active(bars,"4h") if z["first"]==bars[src["origin"]][0])
        self.assertLess(band["low"],src["low"])
        self.assertEqual(band["high"],src["high"])
