"""Offline only. Run from backend: PYTHONPATH=. python scripts/sr191.py V14-data.zip"""
import json
import sys
import zipfile
from collections import Counter
from multiprocessing import Pool

from app.services.sr_paper import update
from app.services.sr_structure import detect

STEP = 900000


def prepare(rows):
    assert len(rows) >= 4080
    rows = rows[-4080:]
    assert rows[0][0] % (4*STEP) == 0
    assert all(b[0]-a[0] == STEP for a,b in zip(rows, rows[1:]))
    hours = [[q[0][0],q[0][1],max(b[2] for b in q),min(b[3] for b in q),q[-1][4]]
             for q in (rows[i:i+4] for i in range(0,len(rows),4))]
    return rows, hours, {i:detect(hours[:i],"1h") for i in range(300,len(hours)+1)}


def swings(values):
    return [i for i in range(2,len(values)-2)
            if values[i] > max(values[i-2:i]) and values[i] >= max(values[i+1:i+3])]


def mss(rows, side):
    # The crossing bar cannot confirm the pivot it breaks.
    highs = [side*b[2 if side == 1 else 3] for b in rows[:-1]]
    pivots = swings(highs)
    if len(pivots) < 2:
        return None
    a,b = pivots[-2:]
    level = highs[b]
    if highs[a] > level and max(side*c[4] for c in rows[b:-1]) <= level < side*rows[-1][4]:
        return side*level


def stop_level(rows, start, zone, side):
    lows = [side*r[3 if side==1 else 2] for r in rows]
    anchor = min(side*zone["low" if side==1 else "high"],min(lows[start:]))
    for i in reversed(swings([-x for x in lows])):
        if lows[i] <= min(lows[i+1:]):
            anchor = min(anchor,lows[i])
            break
    return side*(anchor-.1*zone["atr"])


def target_level(levels, side, entry):
    candidates = []
    for z in levels:
        if z["kind"] != ("resistance" if side==1 else "support"):
            continue
        if z["low"] <= entry <= z["high"]:
            return None
        edge = z["low" if side==1 else "high"]
        if side*(edge-entry)>0:
            candidates.append(edge)
    return min(candidates,key=lambda x:abs(x-entry),default=None)


def candidates(hours, zones):
    # Reuse the production V1.9 watch, break and retest rules. Discard its
    # fixed-2R positions so each arm can simulate its own holding period.
    state = {}
    out = {}
    for i in range(300,len(hours)+1):
        state = update(state,hours[:i],zones[i])
        setup = state.pop("position",None)
        if setup:
            out[i*4] = setup
    return out


def replay(rows,zones,events,arm,floor):
    trades,counts = [],Counter()
    pending = active = None
    for j in range(1200,len(rows)):
        bar = rows[j]
        if active:
            side = active["side"]
            low,high = (bar[3],bar[2]) if side==1 else (bar[2],bar[3])
            if side*(low-active["stop"])<=0:
                active["exit"] = side*min(side*bar[1],side*active["stop"])
            elif side*(high-active["target"])>=0:
                active["exit"] = active["target"]
            if "exit" in active:
                active["ended"] = bar[0]+STEP
                active = None
        if pending and not active:
            side,stop = pending["side"],pending["stop"]
            low,high = (bar[3],bar[2]) if side==1 else (bar[2],bar[3])
            if j >= pending["deadline"]:
                counts["expired"] += 1
                pending = None
            elif "limit" in pending:
                limit = pending["limit"]
                if bar[3] <= limit <= bar[2] and side*(bar[1]-limit)>=0:
                    active = dict(pending,entry=limit,time=bar[0])
                    trades.append(active)
                    # Unknown intrabar order: count a stop, never credit a same-bar TP.
                    if side*(low-stop)<=0:
                        active.update(exit=stop,ended=bar[0]+STEP)
                        active = None
                    pending = None
                elif side*(high-pending["target"])>=0 or side*(bar[1]-limit)<0:
                    counts["missed"] += 1
                    pending = None
            elif side*(low-stop)<=0:
                counts["invalid"] += 1
                pending = None
            else:
                level = mss(rows[j-32:j+1],side)
                if level is not None:
                    counts["mss"] += 1
                    pending["trigger"] = level
        if j+1 in events and not pending and not active:
            setup = events[j+1]
            side = 1 if setup["side"]=="LONG" else -1
            pending = dict(side=side,mode=setup["mode"],start=j+1,deadline=j+17,
                           stop=stop_level(rows[j-31:j+1],28,setup["zone"],side))
            counts["setups"] += 1
            if arm=="A":
                pending["trigger"] = bar[4]
        if pending and "trigger" in pending:
            trigger = pending.pop("trigger")
            entry = trigger if arm=="C" else bar[4]
            side = pending["side"]
            target = target_level(zones[(j+1)//4],side,entry)
            risk = side*(entry-pending["stop"])
            if target is None or risk<=0 or side*(target-bar[4])<=0:
                counts["no_valid_path"] += 1
                pending = None
            elif side*(target-entry) < floor*risk:
                counts["rr"] += 1
                pending = None
            elif arm=="C":
                pending.update(limit=entry,target=target,deadline=j+17)
            else:
                active = dict(pending,entry=entry,time=bar[0]+STEP,target=target)
                trades.append(active)
                pending = None
    for t in trades:
        t["r"] = (t.get("exit",rows[-1][4])-t["entry"])/(t["entry"]-t["stop"])
    return dict(trades=trades,counts=counts)


def compare(data):
    rows,hours,zones = data
    events = candidates(hours,zones)
    result = {arm+str(floor):replay(rows,zones,events,arm,floor)
              for floor in (1,0) for arm in "ABC"}
    breaks = {k:v for k,v in events.items() if v["mode"]=="retest"}
    result.update({arm+"R":replay(rows,zones,breaks,arm,1) for arm in "ABC"})
    return result


def run(item):
    key,rows = item
    return key,compare(prepare(rows))


if __name__=="__main__":
    with zipfile.ZipFile(sys.argv[1]) as archive:
        raw = json.loads(archive.read("Bitunix-15m.json"))["candles"]
    with Pool(5) as pool:
        print(json.dumps(dict(pool.imap_unordered(run,raw.items()))))
