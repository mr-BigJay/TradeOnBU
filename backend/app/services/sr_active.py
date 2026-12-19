"""V1.9.3 active supply/demand zones; closed candles, symmetric roles, no orders."""
from math import isfinite
from statistics import median

VERSION="1.9.3"
HORIZON={"1h":10,"4h":8,"1d":6}


def local_ranges(bars):
    return [max(b[2]-b[3],abs(b[2]-a[4]),abs(b[3]-a[4]))
            for a,b in zip(bars,bars[1:])]


def pivots(bars,radius=4):
    result={1:[],-1:[]}
    for i in range(radius,len(bars)-radius):
        for sign,idx in ((1,3),(-1,2)):
            values=[sign*b[idx] for b in bars[i-radius:i+radius+1]]
            if values.index(min(values))==radius:
                result[sign].append(i)
    return result


def origin_candidates(bars,frame="1h"):
    """An actual pivot followed promptly by directional displacement."""
    tr=local_ranges(bars)
    swing=pivots(bars)
    horizon=HORIZON[frame]
    output=[]
    for sign,idx in ((1,3),(-1,2)):
        for i in swing[sign]:
            if i<24 or i+horizon>=len(bars):
                continue
            t,o,h,l,c=bars[i]
            p=bars[i][idx]
            atr=max(median(tr[i-24:i]),p*1e-10)
            # Width follows the real pivot wick/body, with a volatility cap.
            body=min(h,max(l,o))
            edge=min(body,c) if sign==1 else max(body,c)
            width=min(max(.18*atr,abs(edge-p)),.65*atr,.009*p)
            pad=min(.08*atr,.001*p)
            lo,hi=(p-pad,p+width) if sign==1 else (p-width,p+pad)
            if lo<=0 or hi<=lo:
                continue
            proximal=hi if sign==1 else lo
            after=bars[i+1:i+horizon+1]
            progress=[sign*(b[4]-proximal)/atr for b in after]
            # Require direct departure in the first three bars; a later
            # unrelated selloff/rally cannot retroactively qualify the pivot.
            if max(progress[:3])<.7:
                continue
            previous=[j for j in swing[-sign] if i-72<=j<=i-4
                      and sign*(bars[j][2 if sign==1 else 3]-p)>=.8*atr]
            structure=bars[previous[-1]][2 if sign==1 else 3] if previous else None
            best=None
            for k in range(2,horizon):
                if min(progress[k-1:k+1])<1.0 or progress[k]<1.5:
                    continue
                leg=after[:k+1]
                if any(sign*(b[4]-(lo if sign==1 else hi))<0 for b in leg):
                    break
                bodies=[max(0,sign*(b[4]-min(b[2],max(b[3],b[1]))))/atr for b in leg]
                if max(bodies)<.65 and sum(x>=.35 for x in bodies)<2:
                    continue
                path=sum(abs(b[4]-a[4]) for a,b in zip([bars[i]]+leg,leg))
                efficiency=sign*(leg[-1][4]-c)/max(path,atr*1e-9)
                if efficiency<.52:
                    continue
                bos=structure is not None and any(sign*(b[4]-structure)>.10*atr for b in leg)
                if not bos and progress[k]<2.4:
                    continue
                major=(bos and i>=12 and i+12<len(bars) and
                       sign*p==min(sign*b[idx] for b in bars[i-12:i+13]))
                best=dict(kind="support" if sign==1 else "resistance",sign=sign,
                          low=lo,high=hi,origin=i,confirmed=max(i+4,i+k+1,i+12 if major else i),atr=atr,
                          displacement=progress[k],efficiency=efficiency,bos=bool(bos),
                          structural=bool(major))
                # Earliest qualifying departure is the origin evidence.
                # Continue briefly to obtain BOS if not yet confirmed.
                if bos:
                    break
            if best:
                output.append(best)
    return sorted(output,key=lambda z:z["origin"])


def external_origins(bars):
    """Confirmed 1H major swing with meaningful approach and reversal legs.

    A slower structural reversal can qualify without a short-horizon BOS.
    Use closes for prominence; a wick alone cannot certify a reversal.
    """
    tr=local_ranges(bars)
    swings=pivots(bars,12)
    output=[]
    for sign,idx in ((1,3),(-1,2)):
        for i in swings[sign]:
            if i<24:
                continue
            _,o,h,l,c=bars[i]
            p=bars[i][idx]
            atr=max(median(tr[i-24:i]),p*1e-10)
            body=min(h,max(l,o))
            edge=min(body,c) if sign==1 else max(body,c)
            width=min(max(.18*atr,abs(edge-p)),.65*atr,.009*p)
            pad=min(.08*atr,.001*p)
            lo,hi=(p-pad,p+width) if sign==1 else (p-width,p+pad)
            if lo<=0 or hi<=lo:
                continue
            proximal=hi if sign==1 else lo
            distal=lo if sign==1 else hi
            # A large approach leg plus a sustained close-based reversal.
            # The percent floor prevents tiny quiet-market swings becoming major.
            threshold=max(3*atr,.012*p)
            approach=max(sign*(b[4]-proximal) for b in bars[i-24:i])
            if approach<threshold:
                continue
            after=bars[i+1:i+37]
            progress=[sign*(b[4]-proximal) for b in after]
            if not progress or max(progress[:8])<.8*atr:
                continue
            previous=[j for j in swings[-sign] if i-96<=j<=i-12]
            structure=bars[previous[-1]][2 if sign==1 else 3] if previous else None
            for k in range(1,len(after)):
                leg=after[:k+1]
                if any(sign*(b[4]-distal)<0 for b in leg):
                    break
                if min(progress[k-1:k+1])<threshold:
                    continue
                path=sum(abs(b[4]-a[4]) for a,b in zip([bars[i]]+leg,leg))
                efficiency=sign*(leg[-1][4]-c)/max(path,atr*1e-9)
                bodies=[max(0,sign*(b[4]-min(b[2],max(b[3],b[1]))))/atr for b in leg]
                if efficiency<.30 or (max(bodies)<.5 and sum(x>=.25 for x in bodies)<2):
                    continue
                bos=structure is not None and any(sign*(b[4]-structure)>.10*atr for b in leg)
                output.append(dict(kind="support" if sign==1 else "resistance",
                    sign=sign,low=lo,high=hi,origin=i,confirmed=max(i+12,i+k+1),
                    atr=atr,displacement=progress[k]/atr,efficiency=efficiency,
                    bos=bool(bos),structural=True,external=True,
                    prominence=min(approach,progress[k])/atr))
                break
    return output


def break_index(bars,start,stop,sign,distal,atr):
    """Same close-based break for invalidation and role reversal."""
    outside=0
    for i in range(start,stop):
        beyond=-sign*(bars[i][4]-distal)
        outside=outside+1 if beyond>0 else 0
        if outside>=2 or beyond>.35*atr:
            return i
    return None


def broken(bars,start,stop,sign,distal,atr):
    return break_index(bars,start,stop,sign,distal,atr) is not None


def lifecycle(bars,z):
    """Count retest episodes, not candles; invalidate and never resurrect."""
    s,lo,hi,atr=z["sign"],z["low"],z["high"],z["atr"]
    distal=lo if s==1 else hi
    proximal=hi if s==1 else lo
    start=z["origin"]+1
    # Invalidation is checked from origin, including departure candles.
    if broken(bars,start,len(bars),s,distal,atr):
        return dict(state="Invalidated",retests=[],deep=0,weak=0)
    # First clean departure. Later return episodes must leave the band
    # for two candles before another touch can be counted.
    away=False
    clean=0
    active=None
    retests=[]
    for i in range(start,len(bars)):
        b=bars[i]
        overlap=b[2]>=lo and b[3]<=hi
        clear=(b[3]>hi if s==1 else b[2]<lo)
        if not away:
            if clear and s*(b[4]-proximal)>=.3*atr:
                away=True
            continue
        if overlap:
            penetration=(hi-b[3])/(hi-lo) if s==1 else (b[2]-lo)/(hi-lo)
            penetration=max(0,min(1,penetration))
            if active is None:
                active=dict(first=i,last=i,depth=penetration)
            else:
                active["last"]=i
                active["depth"]=max(active["depth"],penetration)
            clean=0
        elif active is not None:
            clean=clean+1 if clear else 0
            if clean>=2:
                retests.append(active)
                active=None
                clean=0
    if active is not None:
        retests.append(active)
    deep=0
    weak=0
    pending=False
    for j,r in enumerate(retests):
        deep+=r["depth"]>=.7
        # Do not credit a later unrelated wave to the retest.
        stop=min(len(bars),r["last"]+5,retests[j+1]["first"] if j+1<len(retests) else len(bars))
        after=bars[r["last"]+1:stop]
        reaction=max((s*(b[4]-proximal)/atr for b in after),default=0)
        r["reaction"]=round(max(0,reaction),3)
        r["pending"]=len(after)<4 and reaction<.8 and j==len(retests)-1
        pending|=r["pending"]
        weak+=reaction<.8 and not r["pending"]
    if len(retests)>=3 or deep>=2 or weak>=2:
        state="Consumed"
    elif weak or (deep and pending):
        state="Weak"
    elif deep:
        state="Mitigated"
    elif retests:
        state="Tested"
    else:
        state="Fresh"
    return dict(state=state,retests=retests,deep=deep,weak=weak)


def is_flip(bars,z,origins):
    """Require a previously qualified opposite origin, break, then new retest."""
    for old in reversed(origins):
        if old["confirmed"]>=z["origin"] or old["sign"]==z["sign"]:
            continue
        if min(old["high"],z["high"])<max(old["low"],z["low"]):
            continue
        edge=old["high"] if z["sign"]==1 else old["low"]
        if broken(bars,old["confirmed"]+1,z["origin"],old["sign"],edge,old["atr"]):
            return True
    return False


def widen_band(z, frame):
    """Expand toward price only after the pivot and departure have qualified."""
    caps = {"1h": .011, "4h": .020}
    if frame not in caps:
        return z
    low, high = z["low"], z["high"]
    width = high - low
    support = z["sign"] == 1
    outer = low if support else high
    # Leave invalidation at the original extreme. Limit quiet and volatile tails.
    desired = max(2 * width, .85 * z["atr"])
    span = max(width, min(desired, 3.2 * width, caps[frame] * outer))
    return dict(z, high=low+span) if support else dict(z, low=high-span)


def flip_zone(bars,z,i,score):
    """Reuse the original band only after a confirmed close-based break."""
    s,lo,hi,atr=-z["sign"],z["low"],z["high"],z["atr"]
    edge=lo if s==1 else hi
    near=hi if s==1 else lo
    if broken(bars,i+1,len(bars),s,edge,atr) or s*(bars[-1][4]-edge)<0:
        return None
    tests=[]
    clear=2
    confirmed=None
    for j in range(i+1,len(bars)):
        b=bars[j]
        if b[2]>=lo and b[3]<=hi:
            if clear>=2:
                tests.append(j)
            clear=0
        else:
            clear+=1
        if tests and confirmed is None:
            if s*(b[4]-near)>=.8*atr:
                confirmed=b[0]
            elif j-tests[-1]>=4:
                return None
    if len(tests)>=3:
        return None
    price=bars[-1][4]
    times=[bars[z["origin"]][0]]+[bars[j][0] for j in tests]
    return dict(kind="support" if s==1 else "resistance",low=lo,high=hi,
                center=(lo+hi)/2,score=score,flip=True,flip_watch=True,
                broken_at=bars[i][0],confirmed_at=confirmed,
                state="Confirmed" if confirmed is not None else "Pending",
                first=times[0],last=times[-1],touch_times=times,touches=len(times),
                retests=len(tests),distance=round(100*max(lo-price,price-hi,0)/price,3))


def append_flips(active,flips):
    result=list(active)
    for kind in ("support","resistance"):
        for z in sorted((f for f in flips if f["kind"]==kind),
                        key=lambda f:(f["distance"],-f["broken_at"],-f["score"])):
            if any(v["low"]<=z["high"] and z["low"]<=v["high"] for v in result):
                continue
            result.append(z)
            break
    return result


def detect_active(bars,frame="1h",*,include_flips=False):
    if len(bars)<90:
        raise ValueError("Insufficient closed candles")
    price=bars[-1][4]
    atr=median(local_ranges(bars)[-80:])
    if not isfinite(atr) or atr<=0 or not isfinite(price) or price<=0:
        raise ValueError("Invalid volatility")
    origins=origin_candidates(bars,frame)
    if frame=="1h":
        by_origin={(z["sign"],z["origin"]):z for z in origins}
        for z in external_origins(bars):
            old=by_origin.get((z["sign"],z["origin"]))
            if old:
                # A confirmed internal BOS remains valid evidence.
                z["bos"]=z["bos"] or old["bos"]
            by_origin[(z["sign"],z["origin"])]=z
        origins=sorted(by_origin.values(),key=lambda z:z["origin"])
    origins = [widen_band(z, frame) for z in origins]
    candidates=[]
    flips=[]
    for z in origins:
        s,lo,hi=z["sign"],z["low"],z["high"]
        center=(lo+hi)/2
        edge=lo if s==1 else hi
        i=None
        if include_flips and frame in ("1h","4h"):
            i=break_index(bars,z["origin"]+1,len(bars),s,edge,z["atr"])
        if i is not None:
            if i<=z["confirmed"] or bars[-1][0]-bars[i][0]>30*86400000:
                continue
        elif s*(price-edge)<0:
            continue
        life=lifecycle(bars[:i] if i is not None else bars,z)
        if life["state"] in ("Invalidated","Consumed","Weak"):
            continue
        retests=life["retests"]
        flip=is_flip(bars,z,origins)
        age=(i if i is not None else len(bars))-1-z["origin"]
        freshness=max(0,20-5*len(retests)-5*life["deep"]-min(8,age/120))
        quality=5 if not retests else min(5,2.5*median(r["reaction"] for r in retests))
        # Major swing evidence substitutes for short-horizon BOS only when
        # independently verified by both legs. Never fabricate a BOS flag.
        evidence=25 if z["bos"] else min(25,5*z.get("prominence",0))
        score=round(min(25,7*z["displacement"])+evidence+freshness+
                    min(15,15*z["efficiency"])+(10 if z["structural"] else 5)+quality)
        score=min(92,score)
        if score<58:
            continue
        if i is not None:
            zone=flip_zone(bars,z,i,score)
            if zone:
                flips.append(zone)
            continue
        distance=0 if lo<=price<=hi else min(abs(price-lo),abs(price-hi))/price*100
        times=[bars[z["origin"]][0]]+[bars[r["first"]][0] for r in retests]
        candidates.append(dict(kind=z["kind"],low=lo,high=hi,center=center,score=score,
            touches=len(times),flip=flip,reaction=round(z["displacement"],2),
            first=times[0],last=times[-1],touch_times=times,distance=round(distance,3),
            tier="major" if z["structural"] else "minor",structural=z["structural"],
            **(dict(structure_type="external" if z.get("external") else "internal",
                    prominence_atr=round(z["prominence"],2) if z.get("external") else None)
               if frame=="1h" else {}),
            state=life["state"],retests=len(retests),max_penetration=round(max((r["depth"] for r in retests),default=0),3),
            bos=z["bos"],displacement_atr=round(z["displacement"],2),confirmed_at=bars[z["confirmed"]][0]))
    active=select_zones(candidates,price,atr,frame,bars[-1][0])
    return append_flips(active,flips) if flips else active


def select_hourly(chosen,price,atr,now=None):
    """Keep local actionable zones distinct from distant structural context."""
    limit=max(6*atr,.08*price)
    close_limit=min(limit,max(2*atr,.02*price))
    # Distance uses the near edge, not the midpoint or rounded percentage.
    def gap(z):
        return max(z["low"]-price,price-z["high"],0)
    def state_rank(z):
        return {"Fresh":0,"Tested":1,"Mitigated":2}.get(z["state"],3)
    def tagged(z,scope,reason):
        return dict(z,display_scope=scope,display_reason=reason)
    ordered=sorted(chosen,key=lambda z:(gap(z),state_rank(z),-z["score"],-z["first"]))
    nearest=ordered[0]
    eligible=[z for z in ordered if gap(z)<=limit and
              (z["state"]!="Mitigated" or (z is nearest and gap(z)<=close_limit))]
    # Recent confirmed wave extremes have an independent display budget.
    # This is deliberately wider than the internal 8% relevance window.
    external_limit=max(12*atr,.15*price)
    major=[z for z in ordered if z.get("structure_type")=="external"
           and gap(z)<=external_limit and z["state"] in ("Fresh","Tested")
           and (now is None or 0<=now-z["first"]<=14*86400000)]
    result=[]
    near=None
    separation=max(min(atr,.015*price),.004*price)
    if eligible:
        first=eligible[0]
        # Prefer fresher evidence only among comparably close zones; do not
        # skip an important nearby level for a much more distant high score.
        tolerance=min(.5*atr,.005*price)
        near=min((z for z in eligible if gap(z)<=gap(first)+tolerance),
                 key=lambda z:(state_rank(z),gap(z),-z["score"],-z["first"]))
        result.append(tagged(near,"local","near"))
    # Reserve the second slot for the nearest confirmed external swing.
    # If the near zone itself is external, it already fills that role.
    if not near or near.get("structure_type")!="external":
        main=[z for z in major if near is None or
              (z is not near and max(z["low"]-near["high"],near["low"]-z["high"],0)>=separation)]
        if main:
            chosen_main=min(main,key=lambda z:(gap(z),state_rank(z),-z["first"],-z["score"]))
            result.append(tagged(chosen_main,"local","external"))
    if near and len(result)<2:
        deeper=[z for z in eligible if z is not near and gap(z)>gap(near)
                and z["state"] in ("Fresh","Tested") and z["bos"] and z["score"]>=70
                and max(z["low"]-near["high"],near["low"]-z["high"],0)>=separation]
        if deeper:
            second=min(deeper,key=lambda z:(gap(z),state_rank(z),-z["score"],-z["first"]))
            result.append(tagged(second,"local","secondary"))
    # At most one context zone per side, only if a slot remains. Never force
    # a second local level, and never disguise weak evidence as actionable.
    if len(result)<2:
        remote=[z for z in ordered if gap(z)>limit and z["state"] in ("Fresh","Tested")
                and not any(v["first"]==z["first"] and v["center"]==z["center"] for v in result)]
        if remote:
            context=max(remote,key=lambda z:(z["structural"],z["score"],-gap(z),-state_rank(z)))
            result.append(tagged(context,"context","distance"))
    return result


def select_zones(candidates,price,atr,frame,now=None):
    result=[]
    for kind in ("support","resistance"):
        chosen=[]
        # Nearby separate waves must not be unioned into a wide consumed
        # zone. Keep the highest-quality active origin as representative.
        def representative(v):
            if frame=="1h":
                gap=max(v["low"]-price,price-v["high"],0)
                limit=max(6*atr,.08*price)
                close_limit=min(limit,max(2*atr,.02*price))
                local=gap<=limit and (v["state"]!="Mitigated" or gap<=close_limit)
                state={"Fresh":0,"Tested":1,"Mitigated":2}.get(v["state"],3)
                external=(v.get("structure_type")=="external" and v["state"] in ("Fresh","Tested")
                          and gap<=max(12*atr,.15*price) and (now is None or 0<=now-v["first"]<=14*86400000))
                return (not (local or external),not external,state,-v["score"],gap,-v["first"])
            return (-v["score"],-v["first"],v["distance"])
        for z in sorted((v for v in candidates if v["kind"]==kind),key=representative):
            if any(max(z["low"]-a["high"],a["low"]-z["high"],0)
                   <=min(.45*atr,.006*z["center"]) for a in chosen):
                continue
            chosen.append(z)
        if not chosen:
            continue
        if frame=="1h":
            result.extend(select_hourly(chosen,price,atr,now))
            continue
        near=min(chosen,key=lambda v:(v["distance"],-v["score"]))
        result.append(near)
        separated=[v for v in chosen if v is not near and
                   max(v["low"]-near["high"],near["low"]-v["high"],0)
                   >=max(min(atr,.015*price),.004*price)]
        if separated:
            result.append(max(separated,key=lambda v:(v["structural"],v["score"],-v["distance"])))
    return result
