from types import SimpleNamespace
import pytest
from app.services.trendline_structure import HOUR, valid_span
from app.services.trendline_v11 import structural_exit


def test_compact_anchors():
    bars=[SimpleNamespace(time_ms=i*HOUR) for i in range(400)]
    for i,ok in [(23,False),(24,True),(168,True),(169,False),(357,False)]:
        assert valid_span(bars,0,i,True)==ok
    assert valid_span(bars,0,357,False)
    bars[72].time_ms=170*HOUR
    assert not valid_span(bars,0,72,True)


@pytest.mark.parametrize("sign",[1,-1])
def test_one_exit_protects_swing(sign):
    lows=[100*sign-x for x in [0,1,2,1,.5]]
    bars=[SimpleNamespace(time_ms=i,high=101,low=99,close=100) for i in range(5)]
    setup=dict(side="LONG" if sign==1 else "SHORT",line=[],zone={"half_width":.1},
               hourly_atr=2,start=0,barriers=[sign*100+10])
    p,_=structural_exit(setup,bars,lows,sign,sign*100,1,sign*100-.3)
    assert p["engine"]==12 and "tp1" not in p
    assert sign*p["stop"]<min(lows)
    assert abs(p["target"]-100)==pytest.approx(2*abs(p["stop"]-100))
    setup["barriers"]=[sign*100+4]
    assert structural_exit(setup,bars,lows,sign,sign*100,1,sign*100-.3)[0]["target"]==pytest.approx(100+sign*3.9)
    setup["barriers"]=[sign*100+2]
    assert structural_exit(setup,bars,lows,sign,sign*100,1,sign*100-.3)==(None,None)
