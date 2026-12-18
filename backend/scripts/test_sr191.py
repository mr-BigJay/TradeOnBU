import unittest
from sr191 import STEP, mss, replay, stop_level, target_level


class EntryTest(unittest.TestCase):
    def test_confirmed_lower_high(self):
        rows = [[i*STEP,h-1,h,h-2,h-1] for i,h in enumerate([8,9,12,9,8,10,9,8,12])]
        self.assertEqual(mss(rows,1),10)
        self.assertIsNone(mss(rows[:-1],1))
        mirror = [[t,20-o,20-l,20-h,20-c] for t,o,h,l,c in rows]
        self.assertEqual(mss(mirror,-1),10)
        rows[-1][-1]=10
        self.assertIsNone(mss(rows,1))

    def test_stop_and_target(self):
        bars=[[i*STEP,100,101,l,100] for i,l in enumerate([99,98,95,98,99,97,98])]
        self.assertEqual(stop_level(bars,5,dict(low=96,atr=2),1),94.8)
        levels=[dict(kind="resistance",low=v,high=v+1) for v in (120,103)]
        self.assertEqual(target_level(levels,1,100),103)
        self.assertIsNone(target_level(levels,1,103))

    def test_never_skip_nearest_target_or_exit_on_signal_bar(self):
        bars=[[i*STEP,100,110,99,100] for i in range(1204)]
        zones={301:[dict(kind="resistance",low=v,high=v+1) for v in (101,110)]}
        events={1204:dict(side="LONG",mode="bounce",zone=dict(low=98,atr=1))}
        self.assertEqual(replay(bars,zones,events,"A",1)["counts"]["rr"],1)
        trade,=replay(bars,zones,events,"A",0)["trades"]
        self.assertEqual(trade["target"],101)
        self.assertNotIn("exit",trade)


if __name__=="__main__":
    unittest.main()
