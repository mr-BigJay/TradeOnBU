"""Horizontal support/resistance detection on closed OHLC bars; no execution."""
from statistics import median
from math import isfinite
from app.services.sr_support import structural_candidates, select_supports

def merge_close_zones(zones, atr, price, bars):
    """Merge same-role bands with a bounded union width and unique touches."""
    index={b[0]:i for i,b in enumerate(bars)}
    out=[]
    for kind in ("support","resistance"):
        side=sorted((z for z in zones if z["kind"]==kind),key=lambda z:z["low"])
        merged=[]
        for z in side:
            if not merged:
                merged.append(dict(z))
                continue
            a=merged[-1]
            lo=min(a["low"],z["low"])
            hi=max(a["high"],z["high"])
            center=(lo+hi)/2
            gap=z["low"]-a["high"]
            # A bounded 1.5% grouping tolerance also captures the nearby
            # BTC levels in the reported chart; never merge a wide chain.
            threshold=max(min(.35*atr,.0025*price),.015*center)
            if gap>threshold or hi-lo>.018*center:
                if gap<=0:
                    if (z["score"],-z["distance"])>(a["score"],-a["distance"]):
                        merged[-1]=dict(z)
                else:
                    merged.append(dict(z))
                continue
            times=[]
            for t in sorted(set(a["touch_times"])|set(z["touch_times"])):
                if t not in index: continue
                if not times or index[t]-index[times[-1]]>=8:
                    times.append(t)
            dist=0 if lo<=price<=hi else min(abs(price-lo),abs(price-hi))/price*100
            merged[-1]=dict(a,low=lo,high=hi,center=center,
                score=max(a["score"],z["score"]),touches=len(times),
                touch_times=times,first=min(a["first"],z["first"]),
                last=max(a["last"],z["last"]),flip=a["flip"] or z["flip"],
                reaction=max(a["reaction"],z["reaction"]),distance=round(dist,3))
        out.extend(sorted(merged,key=lambda z:z["distance"])[:3])
    return out


def detect_legacy(bars):
    if len(bars) < 90:
        raise ValueError("Insufficient closed candles")
    tr = [max(b[2]-b[3], abs(b[2]-a[4]), abs(b[3]-a[4])) for a,b in zip(bars,bars[1:])]
    atr = median(tr[-80:])
    price = bars[-1][4]
    if not isfinite(atr) or atr <= 0 or price <= 0:
        raise ValueError("Invalid volatility")
    # Price-relative ceiling prevents fat zones in volatile contracts.
    half = min(.30*atr, .004*price)
    pad = max(half*.25, price*1e-10)
    pivots = []
    for i in range(4,len(bars)-8):
        b=bars[i]
        window=bars[i-4:i+5]
        after=bars[i+1:i+9]
        local=max(median(tr[max(0,i-20):i+8]), price*1e-10)
        for kind,idx in (("resistance",2),("support",3)):
            p=b[idx]
            values=[v[idx] for v in window]
            if p != (max(values) if idx==2 else min(values)):
                continue
            if values.index(p)!=4:
                continue
            reaction=(p-min(v[3] for v in after) if idx==2 else max(v[2] for v in after)-p)/local
            if reaction >= .9:
                pivots.append((p,i,kind,reaction))
    zones=[]
    # Every pivot is a candidate center. Fixed maximum span avoids chained clusters.
    for p,_,_,_ in pivots:
        group=[v for v in pivots if abs(v[0]-p)<=half]
        if len(group)<2: continue
        center=median(v[0] for v in group)
        group=[v for v in group if abs(v[0]-center)<=half]
        if len(group)<2: continue
        lo=min(v[0] for v in group)-pad
        hi=max(v[0] for v in group)+pad
        if lo<=0: continue
        kind="support" if price>=center else "resistance"
        independent=[]
        for v in sorted(group,key=lambda v:v[1]):
            if independent and v[1]-independent[-1][1]<8:
                if v[3]>independent[-1][3]: independent[-1]=v
            else: independent.append(v)
        if len(independent)<2 or independent[-1][1]-independent[0][1]<16: continue
        # A decisive close through the band invalidates the old role until a
        # subsequent confirmed reaction on the currently relevant side.
        breaks=[i for i in range(independent[0][1]+1,len(bars)-1)
                if (bars[i][4]<lo-pad and bars[i+1][4]<lo-pad if kind=="support"
                    else bars[i][4]>hi+pad and bars[i+1][4]>hi+pad)]
        last_break=breaks[-1]+1 if breaks else -1
        relevant=[v for v in independent if v[2]==kind and v[1]>last_break]
        if not relevant: continue
        flip=any(v[2]!=kind and v[1]<relevant[-1][1] for v in independent)
        reaction=median(v[3] for v in relevant)
        touches=len(independent)
        age=len(bars)-1-relevant[-1][1]
        score=round(min(30,10*touches)+min(30,10*reaction)+
                    min(15,(independent[-1][1]-independent[0][1])/4)+
                    max(0,15-age/30)+(10 if flip else 0))
        if score<55: continue
        dist=0 if lo<=price<=hi else min(abs(price-lo),abs(price-hi))/price*100
        zones.append(dict(kind=kind,low=lo,high=hi,center=center,score=min(100,score),
                          touches=touches,flip=flip,reaction=round(reaction,2),
                          first=bars[independent[0][1]][0],last=bars[relevant[-1][1]][0],
                          distance=round(dist,3),touch_times=[bars[v[1]][0] for v in independent]))
    chosen=[]
    # Preserve the existing resistance path exactly; support is selected
    # separately from ALL valid candidates before any top-three truncation.
    for kind in ("resistance",):
        candidates=sorted((z for z in zones if z["kind"]==kind),
                          key=lambda z:(-(z["score"]-min(15,z["distance"])),z["distance"]))
        side=[]
        for z in candidates:
            if any(z["low"]<=v["high"]+half and z["high"]>=v["low"]-half for v in side): continue
            side.append(z)
            if len(side)==3: break
        chosen.extend(sorted(side,key=lambda z:z["distance"]))
    supports=select_supports([z for z in zones if z['kind']=='support']+structural_candidates(bars,tr,price),bars,atr,price)
    return supports+merge_close_zones(chosen,atr,price,bars)


def detect(bars,frame="1h"):
    from app.services.sr_active import detect_active
    return detect_active(bars,frame)
