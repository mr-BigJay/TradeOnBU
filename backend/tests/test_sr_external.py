import unittest
from unittest.mock import patch
from app.services.sr_active import external_origins, detect_active, lifecycle, select_zones

HOUR=3600000


def swing():
    # A slow reversal: meaningful approach and departure, no previous
    # confirmed opposite major swing to certify a BOS.
    anchors=[(0,100),(24,100),(49,110),(50,111),(54,110.7),
             (58,110),(62,108.5),(68,104),(75,102),(90,103),(129,102.5)]
    prices=[]
    for (a,x),(b,y) in zip(anchors,anchors[1:]):
        prices.extend(x+(y-x)*(i-a)/(b-a) for i in range(a,b))
    prices.append(102.5)
    return [[i*HOUR,prices[max(0,i-1)],max(prices[max(0,i-1)],p)+.1,
             min(prices[max(0,i-1)],p)-.1,p] for i,p in enumerate(prices)]


def zone(kind,lo,hi,score=85,external=False,bos=True,age=1,state="Fresh",price=46499.2):
    return dict(kind=kind,low=lo,high=hi,center=(lo+hi)/2,
                score=score,state=state,bos=bos,structural=external,
                structure_type="external" if external else "internal",
                first=(1000-age*24)*HOUR,
                distance=100*max(lo-price,price-hi,0)/price)


class ExternalTests(unittest.TestCase):
    def test_slow_major_reversal_and_mirror(self):
        bars=swing()
        z=next(z for z in external_origins(bars) if z["sign"]==-1 and z["origin"]==50)
        self.assertTrue(z["external"])
        self.assertFalse(z["bos"])
        self.assertGreaterEqual(z["confirmed"],62)
        self.assertEqual(lifecycle(bars,z)["state"],"Fresh")
        self.assertGreaterEqual(z["prominence"],3)
        reflected=[[t,220-o,220-l,220-h,220-c] for t,o,h,l,c in bars]
        other=next(z for z in external_origins(reflected) if z["sign"]==1 and z["origin"]==50)
        self.assertAlmostEqual(other["low"],220-z["high"])
        self.assertAlmostEqual(other["high"],220-z["low"])
        self.assertTrue(any(v["first"]==50*HOUR and v["structure_type"]=="external"
                            for v in detect_active(bars)))

    def test_never_confirms_before_right_radius(self):
        self.assertFalse(any(z["origin"]==50 for z in external_origins(swing()[:62])))

    def test_wick_only_not_enough(self):
        bars=swing()
        for i in range(51,len(bars)):
            bars[i]=[i*HOUR,110.9,111.0,100.,110.9]
        self.assertFalse(any(z["origin"]==50 for z in external_origins(bars)))

    def test_external_break_still_invalidates(self):
        bars=swing()
        bars += [[i*HOUR,112,113,111.9,112.5] for i in range(130,133)]
        self.assertFalse(any(v["first"]==50*HOUR for v in detect_active(bars)))

    def test_reported_btc_structure_selected_without_short_bos(self):
        p=46499.2
        zones=[zone("support",45465.79,45790,78,state="Tested"),
               zone("support",43357.5,43605.3,90),
               zone("support",40760,41150,77,True,False,age=6),
               zone("resistance",48484.3,48850.87,85),
               zone("resistance",50773.96,51144.4,78,True,False,age=2),
               zone("resistance",61983.35,62230.82,92,True,True,age=15)]
        out=select_zones(zones,p,450,"1h",1000*HOUR)
        self.assertEqual([(z["low"],z["display_reason"]) for z in out],
                         [(45465.79,"near"),(40760,"external"),
                          (48484.3,"near"),(50773.96,"external")])
        self.assertFalse(out[-1]["bos"])

    def test_old_or_far_external_does_not_displace_local(self):
        zones=[zone("resistance",48484,48851),
               zone("resistance",49400,49500),
               zone("resistance",50774,51144,92,True,False,age=20),
               zone("resistance",61983,62231,92,True,True)]
        out=select_zones(zones,46499.2,450,"1h",1000*HOUR)
        self.assertEqual([z["display_reason"] for z in out],["near","secondary"])

    def test_single_external_no_duplicate(self):
        zones=[zone("resistance",50774,51144,80,True,False)]
        out=select_zones(zones,46499.2,450,"1h",1000*HOUR)
        self.assertEqual(len(out),1)
        self.assertEqual(out[0]["display_reason"],"external")
