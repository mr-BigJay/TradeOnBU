from app.services.sr_active import break_index, flip_zone, append_flips


def test_reversal_requires_close_not_wick():
    bars=[[1,101,102,95,101],[2,101,101,99,99.9],[3,100,100,99,99.8]]
    assert break_index(bars,0,2,1,100,1) is None
    assert break_index(bars,0,3,1,100,1)==2


def test_support_break_retest_and_invalidation():
    origin=dict(origin=0,sign=1,low=100,high=102,atr=2)
    bars=[[1,101,103,100,102],[2,103,104,97,98]]
    watch=flip_zone(bars,origin,1,80)
    assert watch["kind"]=="resistance" and watch["state"]=="Pending"
    assert watch["broken_at"]==2 and watch["retests"]==0
    bars.append([3,98,101,97,100])
    assert flip_zone(bars,origin,1,80)["state"]=="Pending"
    bars.append([4,100,101,97,98])
    assert flip_zone(bars,origin,1,80)["confirmed_at"]==4
    bars.append([5,98,105,98,104])
    assert flip_zone(bars,origin,1,80) is None


def test_resistance_becomes_support_without_duplicate():
    origin=dict(origin=0,sign=-1,low=100,high=102,atr=2)
    bars=[[1,101,102,97,99],[2,99,105,99,104],[3,104,106,101,105]]
    watch=flip_zone(bars,origin,1,80)
    assert watch["kind"]=="support" and watch["state"]=="Confirmed"
    assert append_flips([], [watch,watch])==[watch]
    active=[dict(low=101,high=103)]
    assert append_flips(active,[watch])==active
