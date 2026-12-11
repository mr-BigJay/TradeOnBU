"""Structural support selection for S&R; no orders or resistance changes."""
from statistics import median


def structural_candidates(bars, tr, price):
    """Confirmed major swing lows, including a single exceptional rebound."""
    candidates=[]
    for i in range(12,len(bars)-24):
        p=bars[i][3]
        window=[b[3] for b in bars[i-12:i+13]]
        if p!=min(window) or window.index(p)!=12 or p>=price:
            continue
        local=max(median(tr[max(0,i-24):i]),p*1e-10)
        before=bars[i-24 if i>=24 else 0:i]
        after=bars[i+1:i+25]
        decline=(max(b[2] for b in before)-p)/local
        rebound=(max(b[4] for b in after)-p)/local
        # A long wick alone is insufficient: require sustained closing recovery.
        sustained=any(all(b[4]>=p+1.5*local for b in after[j:j+3])
                      for j in range(len(after)-2))
        if decline<3 or rebound<3 or not sustained:
            continue
        pad=min(.12*local,.002*p)
        lo=p-pad
        hi=p+min(.35*local,.009*p)
        if lo<=0 or price<(lo+hi)/2:
            continue
        if any(a[4]<lo and b[4]<lo for a,b in zip(bars[i+1:],bars[i+2:])):
            continue
        if bars[-1][4]<lo:
            continue
        age=len(bars)-1-i
        score=round(min(35,decline*5)+min(35,rebound*5)+15+max(0,15-age/40))
        candidates.append(dict(kind="support",low=lo,high=hi,center=(lo+hi)/2,
            score=min(100,score),touches=1,flip=False,reaction=round(rebound,2),
            first=bars[i][0],last=bars[i][0],touch_times=[bars[i][0]],
            distance=round(max(0,price-hi)/price*100,3),structural=True,
            rebound_atr=round(rebound,2)))
    return candidates


def select_supports(candidates, bars, atr, price):
    """Consolidate before limiting output, then reserve a deeper major level."""
    index={b[0]:i for i,b in enumerate(bars)}
    groups=[]
    # Strongest first prevents weak duplicate candidates from bridging zones.
    for z in sorted(candidates,key=lambda z:(-z["score"],z["distance"],z["low"])):
        if z["kind"]!="support" or z["center"]>price:
            continue
        z=dict(z)
        eligible=[]
        for j,a in enumerate(groups):
            lo=min(a["low"],z["low"])
            hi=max(a["high"],z["high"])
            center=(lo+hi)/2
            gap=max(a["low"]-z["high"],z["low"]-a["high"],0)
            tolerance=max(min(.5*atr,.004*price),.018*center)
            if gap<=tolerance and hi-lo<=.024*center:
                eligible.append((gap,hi-lo,j,lo,hi))
        if not eligible:
            # Do not publish overlapping zones if their union is too wide.
            if not any(z["low"]<=a["high"] and z["high"]>=a["low"] for a in groups):
                groups.append(z)
            continue
        _,_,j,lo,hi=min(eligible)
        a=groups[j]
        if any(k!=j and lo<=b["high"] and hi>=b["low"] for k,b in enumerate(groups)):
            continue
        times=[]
        for t in sorted(set(a["touch_times"])|set(z["touch_times"])):
            if t in index and (not times or index[t]-index[times[-1]]>=8):
                times.append(t)
        groups[j]=dict(a,low=lo,high=hi,center=(lo+hi)/2,
            score=max(a["score"],z["score"]),touches=len(times),
            first=min(a["first"],z["first"]),last=max(a["last"],z["last"]),
            touch_times=times,flip=a["flip"] or z["flip"],
            reaction=max(a["reaction"],z["reaction"]),
            distance=round(max(0,price-hi)/price*100,3),
            structural=bool(a.get("structural") or z.get("structural")),
            rebound_atr=max(a.get("rebound_atr",0),z.get("rebound_atr",0)))
    if not groups:
        return []
    near=min(groups,key=lambda z:(z["distance"],-z["score"]))
    # Reject another micro-support immediately beside the near zone.
    separation=max(min(1.5*atr,.02*price),.0075*price)
    deeper=[z for z in groups if z["high"]<=near["low"]-separation]
    major=[z for z in deeper if z.get("structural")]
    result=[dict(near,tier="near")]
    if major:
        best=max(major,key=lambda z:(z.get("rebound_atr",0),z["score"],-z["distance"]))
        result.append(dict(best,tier="structural"))
    elif deeper:
        best=max(deeper,key=lambda z:(z["score"],-z["distance"]))
        result.append(dict(best,tier="secondary"))
    return result
