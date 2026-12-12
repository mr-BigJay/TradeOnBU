import unittest
from unittest.mock import patch
import worker as w


class SharedTests(unittest.TestCase):
    def test_equity_break_no_fake_candles(self):
        state = w.new_state(1000000000)
        state["cursor"] = 0
        for i in [0, 1, 7] + list(range(60, 120)):
            w.step(state, (i * w.MINUTE, 1, 2, 1, 2, "1"), equity=True)
        self.assertEqual(len(state["frames"]["60"]["bars"]), 1)
        self.assertEqual(state["frames"]["60"]["bars"][0][0], 60 * w.MINUTE)
        self.assertFalse(state["frames"]["240"]["bars"])

    def test_rotation_retains_open_position(self):
        db = w.open_db(":memory:")
        s = w.new_state(1000000000)
        s["positions"][w.PORTFOLIOS[0][0]] = [{"side": 1}]
        w.save_state(db, "OLDUSDT", s, [])
        rows = [
            dict(symbol=f"C{i}USDT", group="other" if i < 30 else "stocks")
            for i in range(60)
        ]
        with patch.object(
            w, "public_json", return_value={"markets": rows}
        ), patch.object(w, "SYMBOLS", ()), patch.object(
            w, "ACTIVE", None
        ), patch.object(
            w, "EQUITIES", set()
        ):
            w.load_symbols(db, 1000000000)
            self.assertEqual(len(w.SYMBOLS), 61)
            self.assertNotIn("OLDUSDT", w.ACTIVE)
            self.assertEqual(len(w.EQUITIES), 30)
        db.close()
