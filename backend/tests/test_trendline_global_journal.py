import unittest
from app.routes.trendline import global_journal


class GlobalJournalTests(unittest.TestCase):
    def book(self):
        return {"checked":1800000000,"groups":{"crypto":["BTCUSDT"],"stocks":[]},
                "errors":{},"states":{
                    "BTCUSDT":{"mark":95,"position":{"opened":1000,"entry":100,"side":"SHORT","stop":105,"target":90},
                               "closed":[{"opened":i+1,"ended":i+2,"entry":100,"exit":90,"side":"SHORT","net":10,"reason":"TP"} for i in range(25)]},
                    "RETIREDUSDT":{"closed":[{"opened":500,"ended":501,"entry":1,"exit":2,"net":1,"side":"LONG"}]}
                }}

    def test_all_including_retired_and_open(self):
        data=global_journal(self.book())
        self.assertEqual(data["counts"],{"open":1,"closed":26,"all":27})
        self.assertEqual(data["total"],27)
        self.assertEqual(data["pages"],3)
        self.assertEqual(data["page_size"],10)
        self.assertEqual(len(data["items"]),10)
        self.assertEqual(data["items"][0]["status"],"open")
        self.assertGreater(data["items"][0]["net"],0)
        self.assertEqual(data["items"][1]["symbol"],"RETIREDUSDT")

    def test_filters_and_full_pagination(self):
        book=self.book()
        data=global_journal(book,"closed","btc","SHORT",2)
        self.assertEqual(data["total"],25)
        self.assertEqual(len(data["items"]),10)
        self.assertEqual(len(global_journal(book,"closed","btc","SHORT",3)["items"]),5)
        self.assertEqual(global_journal(book,"all","retired","LONG")["total"],1)
        self.assertEqual(global_journal(book,page=999)["page"],3)
        self.assertEqual(global_journal(book,"open")["total"],1)

    def test_missing_quote_and_empty_history(self):
        book=self.book()
        book["errors"]["BTCUSDT"]="unavailable"
        row=global_journal(book,"open")["items"][0]
        self.assertIsNone(row["quote_price"])
        self.assertIsNone(row["net"])
        self.assertFalse(global_journal({})["ready"])
        self.assertEqual(global_journal({})["items"],[])
