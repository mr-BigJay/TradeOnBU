import unittest
from app.services.sr_support import structural_candidates, select_supports
from app.services.sr_structure import detect_legacy as detect


class StructuralSupportTests(unittest.TestCase):
    def bars(self):
        # A calm period, major selloff to a single low, sustained rebound,
        # then a pair of small higher lows near the current price.
        anchors=[(0,110),(50,110),(74,100),(80,88),(104,104),
                 (120,103),(132,100),(144,104),(156,100.5),(168,104),(199,105)]
        rows=[]
        for (start,a),(end,b) in zip(anchors,anchors[1:]):
            for i in range(start,end):
                p=a+(b-a)*(i-start)/(end-start)
                rows.append([i*3600000,p,p+.4,p-.4,p])
        rows.append([199*3600000,105,105.4,104.6,105])
        return rows

    def major(self,bars):
        tr=[max(b[2]-b[3],abs(b[2]-a[4]),abs(b[3]-a[4])) for a,b in zip(bars,bars[1:])]
        return structural_candidates(bars,tr,bars[-1][4])

    def test_single_major_low_survives_and_reserves_deep_slot(self):
        bars=self.bars()
        major=next(z for z in self.major(bars) if z["first"]==bars[80][0])
        self.assertEqual(major["touches"],1)
        self.assertTrue(major["low"]<=87.6<=major["high"])
        self.assertGreaterEqual(major["rebound_atr"],3)
        zones=[z for z in detect(bars) if z["kind"]=="support"]
        self.assertEqual(len(zones),2)
        self.assertEqual(zones[0]["tier"],"near")
        self.assertEqual(zones[1]["tier"],"structural")
        self.assertTrue(zones[1]["low"]<=87.6<=zones[1]["high"])

    def test_invalidated_major_low_is_removed(self):
        bars=self.bars()
        for i in (180,181):
            bars[i]=[bars[i][0],86,86.4,85.6,86]
        self.assertFalse(any(z["first"]==bars[80][0] for z in self.major(bars)))

    def test_no_unconfirmed_recent_low(self):
        bars=self.bars()[:100] # fewer than 24 closed bars after the low
        self.assertFalse(any(z["first"]==bars[80][0] for z in self.major(bars)))

    def test_wick_only_rebound_is_not_major(self):
        bars=self.bars()
        for i in range(81,105):
            bars[i]=[bars[i][0],88,104 if i==90 else 88.4,87.7,88]
        self.assertFalse(any(z["first"]==bars[80][0] for z in self.major(bars)))

    def test_nearby_btc_like_supports_merge_before_deep_selection(self):
        bars=self.bars()
        def zone(lo,hi,score,indices,major=False):
            times=[bars[i][0] for i in indices]
            return dict(kind="support",low=lo,high=hi,center=(lo+hi)/2,
                score=score,touches=len(times),flip=False,reaction=4.,
                first=times[0],last=times[-1],distance=(46600-hi)/46600*100,
                touch_times=times,structural=major,rebound_atr=9. if major else 0.)
        candidates=[zone(46008,46220,69,[120,144]),zone(45363,45548,81,[132,156]),
                    zone(42000,42300,87,[80],True)]
        result=select_supports(candidates,bars,400,46600)
        self.assertEqual(len(result),2)
        self.assertEqual((result[0]["low"],result[0]["high"]),(45363,46220))
        self.assertEqual(result[0]["touches"],4)
        self.assertEqual(result[1]["tier"],"structural")
        self.assertEqual(result[1]["first"],bars[80][0])

    def test_no_forced_second_support(self):
        bars=self.bars()
        self.assertEqual(select_supports([],bars,1,105),[])


if __name__=="__main__":
    unittest.main()
