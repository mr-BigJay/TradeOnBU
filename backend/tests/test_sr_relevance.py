import unittest
from app.services.sr_active import select_zones


def zone(kind,lo,hi,score=85,state="Fresh",bos=True,structural=True,price=100):
    return dict(kind=kind,low=lo,high=hi,center=(lo+hi)/2,
                score=score,state=state,bos=bos,structural=structural,
                first=1,distance=100*max(lo-price,price-hi,0)/price)


class RelevanceTests(unittest.TestCase):
    def test_btc_like_near_and_deep_support_remote_resistance(self):
        p=46630
        zones=[zone("support",45465.79,45790,78,"Tested",price=p),
               zone("support",43357.5,43605.3,90,price=p),
               zone("resistance",48484.3,48850.87,85,price=p),
               zone("resistance",61983.35,62230.82,92,price=p)]
        out=select_zones(zones,p,450,"1h")
        self.assertEqual([(z["kind"],z["display_scope"]) for z in out],
                         [("support","local"),("support","local"),
                          ("resistance","local"),("resistance","context")])
        self.assertEqual(out[1]["display_reason"],"secondary")

    def test_eth_like_remote_levels_context_only(self):
        p=1441.54
        zones=[zone("support",1400.55,1410.14,92,price=p),
               zone("support",1241.43,1253.85,58,bos=False,structural=False,price=p),
               zone("resistance",1463.08,1466.61,69,"Mitigated",price=p),
               zone("resistance",1746.56,1755.54,92,price=p)]
        out=select_zones(zones,p,12,"1h")
        self.assertEqual([z["display_scope"] for z in out],["local","context","local","context"])

    def test_nearest_valid_secondary_beats_distant_score(self):
        zones=[zone("resistance",102,102.2),zone("resistance",104,104.2,75),
               zone("resistance",107,107.2,92),zone("resistance",130,131,92)]
        out=select_zones(zones,100,1,"1h")
        self.assertEqual([z["low"] for z in out],[102,104])
        self.assertTrue(all(z["display_scope"]=="local" for z in out))

    def test_no_forced_secondary_or_distant_mitigated(self):
        zones=[zone("resistance",101,101.2,state="Mitigated"),
               zone("resistance",105,105.2,state="Mitigated"),
               zone("resistance",106,106.2,60,bos=False)]
        out=select_zones(zones,100,1,"1h")
        self.assertEqual(len(out),1)
        self.assertEqual(out[0]["low"],101)
        self.assertEqual(select_zones([zone("support",95,95.2,state="Mitigated")],100,1,"1h"),[])

    def test_freshness_only_compares_nearby_candidates(self):
        zones=[zone("resistance",101,101.1,70,"Tested"),
               zone("resistance",101.48,101.58,75),
               zone("resistance",107,107.1,92)]
        out=select_zones(zones,100,1,"1h")
        self.assertEqual(out[0]["low"],101.48)
        self.assertEqual(out[1]["low"],107)

    def test_remote_only_not_mislabelled_local(self):
        out=select_zones([zone("support",70,71)],100,1,"1h")
        self.assertEqual(out[0]["display_scope"],"context")

    def test_volatility_expands_limit_and_higher_frames_preserved(self):
        zones=[zone("resistance",110,111)]
        self.assertEqual(select_zones(zones,100,2,"1h")[0]["display_scope"],"local")
        self.assertNotIn("display_scope",select_zones(zones,100,1,"4h")[0])
        self.assertNotIn("display_scope",select_zones(zones,100,1,"1d")[0])

    def test_overlapping_fresh_beats_mitigated_and_limit_edge(self):
        zones=[zone("resistance",101,101.2,92,"Mitigated"),
               zone("resistance",101.1,101.3,72,"Fresh")]
        out=select_zones(zones,100,1,"1h")
        self.assertEqual(len(out),1)
        self.assertEqual(out[0]["state"],"Fresh")
        zones=[zone("resistance",107.9,108.1,70),
               zone("resistance",108.2,108.4,92)]
        out=select_zones(zones,100,1,"1h")
        self.assertEqual(out[0]["display_scope"],"local")
        self.assertEqual(out[0]["low"],107.9)
