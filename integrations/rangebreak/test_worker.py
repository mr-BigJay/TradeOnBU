import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import worker as w


class RangeBreakTests(unittest.TestCase):
    def bars(self):
        return [[i*60*w.MINUTE,100,105,95,100,10] for i in range(22)] + [
            [22*60*w.MINUTE,100,500,1,100,5000],
            [23*60*w.MINUTE,100,108,99,107,11]]

    def state(self):
        t = 24*60*w.MINUTE
        s = w.new_state(t)
        s["cursor"] = s["trade_after"] = t
        s["frames"]["60"]["bars"] = self.bars()
        return s,t

    def test_exact_window_shift_volume(self):
        bars=self.bars()
        self.assertEqual(w.signal(bars),(1,95,105))
        bars[-1][-1]=10
        self.assertIsNone(w.signal(bars))
        bars[-1][4]=94
        bars[-1][-1]=11
        self.assertEqual(w.signal(bars),(-1,95,105))

    def test_A_and_B_and_direction(self):
        s,t=self.state()
        opposite=dict(side=-1,entry_time=t-60000,entry=100,sl=200,tp=1,qty=5)
        for key in ("A-60-both","B-60-both"):
            s["positions"][key]=[opposite.copy()]
        w.step(s,(t,107,108,106,107,1))
        self.assertEqual(len(s["positions"]["A-60-both"]),2)
        self.assertEqual(len(s["positions"]["B-60-both"]),1)
        self.assertEqual(len(s["positions"]["A-60-short"]),0)
        self.assertEqual(len(s["positions"]["B-60-long"]),1)
        self.assertEqual(len(s["positions"]["A-120-both"]),0)

    def test_stop_priority_and_costs(self):
        s,t=self.state()
        out=w.step(s,(t,107,200,90,107,1))
        p=dict(out)["A-60-both"]
        self.assertEqual(p["reason"],"SL")
        self.assertAlmostEqual(p["exit"],95*(1-w.SLIP))
        self.assertAlmostEqual(p["net"],500/p["entry"]*(p["exit"]-p["entry"])-.3-500/p["entry"]*p["exit"]*w.FEE)

    def test_warmup_and_restart(self):
        s,t=self.state()
        s["trade_after"]=t+w.MINUTE
        self.assertFalse(w.step(s,(t,107,108,106,107,1)))
        self.assertFalse(s["positions"]["A-60-both"])
        with tempfile.TemporaryDirectory() as tmp:
            db=w.open_db(Path(tmp)/"test.db")
            w.save_state(db,"BTCUSDT",s,[])
            self.assertEqual(w.read_state(db,"BTCUSDT"),s)
            with self.assertRaises(ValueError):
                w.step(w.read_state(db,"BTCUSDT"),(t,107,108,106,107,1))
            self.assertTrue(w.report(db,t)["paper_only"])
            self.assertEqual(len(w.report(db,t)["portfolios"]),18)

    def test_public_data_rejects_gap(self):
        with patch.object(w,"public_json",return_value=[]):
            with self.assertRaises(ValueError):
                w.minute_rows("BTCUSDT",0,w.MINUTE)
        with self.assertRaises(ValueError):
            w.minute_rows("OTHER",0,w.MINUTE)

    def test_aggregation(self):
        f={"bars":[],"partial":None}
        for i in range(60):
            w.append_bar(f,60,(i*w.MINUTE,100,102,98,101,2))
        self.assertEqual(f["bars"],[[0,100,102,98,101,120]])
        self.assertIsNone(f["partial"])


if __name__ == "__main__":
    unittest.main()
