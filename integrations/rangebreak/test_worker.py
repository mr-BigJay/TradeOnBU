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
        with patch.object(w,"public_json",return_value={"code":0,"data":[]}):
            with self.assertRaises(ValueError):
                w.minute_rows("BTCUSDT",0,w.MINUTE)
        with self.assertRaises(ValueError):
            w.minute_rows("OTHER",0,w.MINUTE)

    def test_bitunix_contract_reverse_order_and_decimal_volume(self):
        rows=[dict(time=str(i*w.MINUTE),open="100",high="102",low="98",close="101",
                   baseVol="0.125",quoteVol="9876") for i in (2,1,0)]
        with patch.object(w,"public_json",return_value={"code":0,"data":rows}) as api:
            self.assertEqual(w.minute_rows("BTCUSDT",w.MINUTE,3*w.MINUTE),
                             [(w.MINUTE,100,102,98,101,"0.125"),(2*w.MINUTE,100,102,98,101,"0.125")])
            api.assert_called_once_with("/api/v1/futures/market/kline",
                dict(symbol="BTCUSDT",interval="1m",endTime=3*w.MINUTE,limit=3,type="LAST_PRICE"))
        for bad in ([rows[0],rows[0]], [rows[0],dict(rows[1],baseVol="NaN")],
                    [rows[0],dict(rows[1],baseVol="-0.1")], [rows[0],dict(rows[1],time=2*w.MINUTE)]):
            with patch.object(w,"public_json",return_value={"code":0,"data":bad+[rows[2]]}):
                with self.assertRaises(ValueError):
                    w.minute_rows("BTCUSDT",w.MINUTE,3*w.MINUTE)
        with self.assertRaises(ValueError):
            w.minute_rows("BTCUSDT",0,200*w.MINUTE)

    def test_carried_open(self):
        anchor = dict(time=0,open="99",high="101",low="99",close="101",baseVol="1")
        bar = dict(anchor,time=w.MINUTE,open="101",high="100",low="98",close="98")
        next_bar = dict(bar,time=2*w.MINUTE,open="98",low="99",close="100")
        with patch.object(w,"public_json",return_value={"code":0,"data":[next_bar,bar,anchor]}):
            self.assertEqual(w.minute_rows("BTCUSDT",w.MINUTE,3*w.MINUTE),
                             [(w.MINUTE,100,100,98,98,"1"),(2*w.MINUTE,99,100,99,100,"1")])
            bar["open"]="101.0000000000000001"
            with self.assertRaisesRegex(w.CandleError,"previous close"):
                w.minute_rows("BTCUSDT",w.MINUTE,3*w.MINUTE)

    def test_ema_trial_uses_last_closed_bar_for_direction(self):
        for close, allowed in ((99, False), (100, False), (101, True)):
            state,t = self.state()
            state["ema50"] = 100
            state["frames"]["240"]["bars"] = [[t-240*w.MINUTE,100,101,99,close,"1"]]
            with patch.object(w,"EMA_TRIAL",True):
                w.step(state,(t,107,108,106,107,1))
            self.assertEqual(bool(state["positions"]["B-60-both"]), allowed)

    def test_ema_trial_seeds_only_at_four_hour_close(self):
        with patch.object(w, "EMA_TRIAL", True):
            state = w.new_state(240 * w.MINUTE * 60)
            for i in range(50):
                end = state["cursor"] + 240 * w.MINUTE
                while state["cursor"] < end:
                    t = state["cursor"]
                    w.step(state, (t,100,101,99,100,1))
                if i < 49:
                    self.assertNotIn("ema50", state)
            self.assertEqual(state["ema50"], 100)
            self.assertNotIn("ema_seed", state)

    def test_exact_decimal_volume_comparison(self):
        bars=self.bars()
        for b in bars[:22]:
            b[5]="0.1"
        bars[-1][5]="0.100"
        self.assertIsNone(w.signal(bars))
        bars[-1][5]="0.10000001"
        self.assertEqual(w.signal(bars),(1,95,105))
        f={"bars":[],"partial":None}
        for i in range(60):
            w.append_bar(f,60,(i*w.MINUTE,100,102,98,101,"0.1"))
        self.assertEqual(w.volume(f["bars"][0][5]),w.volume("6"))

    def test_state_source_version_guard(self):
        with tempfile.TemporaryDirectory() as tmp:
            db=w.open_db(Path(tmp)/"test.db")
            s=w.new_state(10_000_000)
            s["schema"]=1
            w.save_state(db,"BTCUSDT",s,[])
            with self.assertRaises(ValueError):
                w.read_state(db,"BTCUSDT")

    def test_endpoint_allowlist(self):
        with patch.object(w.http.client,"HTTPSConnection") as conn:
            with self.assertRaises(ValueError):
                w.public_json("/api/v1/futures/trade/place_order")
            conn.assert_not_called()

    def test_aggregation(self):
        f={"bars":[],"partial":None}
        for i in range(60):
            w.append_bar(f,60,(i*w.MINUTE,100,102,98,101,2))
        self.assertEqual(f["bars"],[[0,100,102,98,101,"120"]])
        self.assertIsNone(f["partial"])


if __name__ == "__main__":
    unittest.main()
