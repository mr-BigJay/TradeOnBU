import { describe,it,expect } from "vitest";
import { type ChartReport, type Bar, type Zone, type Breakout, lineSamples, mergeChartCandles, CHART_HISTORY_BARS, measurement, snapPrice, displayedBreakouts, project } from "./trendlineChartModel";
const H=3600000;
const bars:Bar[]=[[0,100,103,98,102],[H,102,105,100,104],[4*H,104,108,103,107],[5*H,107,110,106,109]];
describe("read-only trendline chart geometry",()=>{
  it("uses elapsed timestamps for line projection across missing sessions",()=>{
    const line:[[number,number],[number,number]]=[[0,100],[H,101]];
    expect(lineSamples(bars,line)).toEqual([{time:0,price:100},{time:H,price:101},{time:4*H,price:104},{time:5*H,price:105}]);
    expect(project(line,4*H)).toBe(104);
    expect(lineSamples(bars,line,H)).toHaveLength(2);
  });
  it("counts actual bars separately from elapsed hours, in either direction",()=>{
    expect(measurement(bars,{time:0,price:100},{time:4*H,price:110})).toEqual({delta:10,pct:expect.closeTo(10),bars:2,hours:4});
    expect(measurement(bars,{time:4*H,price:110},{time:0,price:100})?.bars).toBe(2);
    expect(measurement(bars,{time:2*H,price:100},{time:4*H,price:110})).toBeNull();
    expect(snapPrice(bars[0],102.8)).toBe(103);
  });
  it("shows only recorded breakout events in the last 48 hours",()=>{
    const zone:Zone={line:[[0,100],[H,99]],half_width:.15,atr:1,angle:-30,span:45,score:80,kind:"HIGH",confirmed:true,clusters:[],last_touch:H};
    const event:Breakout={time:4*H,first_close:H,side:"LONG",zone};
    expect(displayedBreakouts({candles:bars,chart_breakouts:[event]})).toEqual([event]);
    expect(displayedBreakouts({candles:[[60*H,1,1,1,1]],chart_breakouts:[event]})).toEqual([]);
    expect(displayedBreakouts({candles:bars})).toEqual([]);
  });
});


describe("90-day display history",()=>{
  it("caps to 2160 hours, deduplicates and preserves recent worker prices",()=>{
    const full:Bar[]=Array.from({length:2500},(_,i)=>[i*H,100,103,98,102]);
    const recent:Bar[]=full.slice(-720).map(b=>[b[0],110,113,108,112]);
    const merged=mergeChartCandles(recent,[...full].reverse());
    expect(CHART_HISTORY_BARS).toBe(2160);
    expect(merged).toHaveLength(2160);
    expect(merged[0][0]).toBe(340*H);
    expect(merged.slice(-720)).toEqual(recent);
    expect(mergeChartCandles([],full)).toEqual([]);
  });
  it("does not fabricate candles across missing equity sessions",()=>{
    const current:Bar[]=[[3000*H,100,103,98,102]];
    expect(mergeChartCandles(current,[[500*H,100,103,98,102],[1000*H,100,103,98,102]])).toHaveLength(2);
  });
});

import {structuralHistory,structureKey,allStructures} from "./trendlineChartModel";
it("keeps a strong three-contact retest separate from trade markers",()=>{
  const zone={line:[[0,110],[H,109]],clusters:[{},{},{}],score:80} as Zone;
  const first:Breakout={time:2*H,first_close:H,side:"LONG",zone,retest:4*H};
  const report={candles:bars,structural_breaks:[first,{...first,zone:{...zone,score:72}},
    {...first,time:5*H,zone:{...zone,clusters:zone.clusters.slice(0,2)}}]};
  expect(structuralHistory(report)).toEqual([first]);
  expect(displayedBreakouts(report)).toEqual([]);
});

it("can select an older reconstructed break and drops it past 14 days",()=>{
  const zone={line:[[0,110],[H,109]],clusters:[{},{},{}],score:84} as Zone;
  const older:Breakout={time:2*H,first_close:H,side:"LONG",zone,historical:true};
  const newer:Breakout={...older,time:335*H,first_close:334*H};
  const report:ChartReport={candles:[[338*H,1,1,1,1]],structural_breaks:[older,newer]};
  expect(structuralHistory(report)).toEqual([newer]);
  expect(structuralHistory(report,structureKey(older))).toEqual([older]);
  expect(allStructures({...report,candles:[[339*H,1,1,1,1]]})).toEqual([newer]);
});

it("prefers a broad multi-day move to a later internal retest on either side",()=>{
  for(const side of ["SHORT","LONG"] as const){
    const sign=side==="SHORT"?1:-1;
    const event=(start:number,span:number,move:number,score:number,time:number):Breakout=>({
      side,time:time*H,first_close:(time-1)*H,retest:(time+1)*H,
      zone:{line:[[start*H,100],[(start+span)*H,100+sign*move]],atr:1,
        span,score,clusters:[{},{},{}]} as Zone
    });
    const main=event(0,90,10.6,82.2,161);
    const local=event(117,51,2.3,73.4,174);
    const report:ChartReport={candles:[[400*H,1,1,1,1]],structural_breaks:[local,main]};
    expect(structuralHistory(report)).toEqual([main]);
    expect(structuralHistory(report,structureKey(local))).toEqual([local]);
  }
});

import {cleanTrends} from "./trendlineChartModel";
describe("automatic trend selection",()=>{
  const make=(offset=0,shift=0):Zone=>({
    kind:"HIGH",line:[[0,110+offset],[72*H,100+offset]],span:72,angle:-30,
    half_width:.15,atr:1,score:90,confirmed:true,last_touch:(72+shift)*H,
    clusters:[0,36,72].map(t=>({first:(t+shift)*H,last:(t+shift)*H,raw:1,reaction_atr:2}))
  });
  const pick=(high:Zone,low?:Zone)=>cleanTrends({candles:[[96*H,1,1,1,1]],zones:{HIGH:high,LOW:low}});
  it("ignores raw noisy candles and weak structures",()=>{
    const z=make();
    expect(pick({...z,clusters:z.clusters.map(c=>({...c,raw:50,reaction_atr:.2}))})).toEqual([]);
    expect(pick({...z,score:69})).toEqual([]);
    expect(pick({...z,confirmed:false})).toEqual([]);
  });
  it("removes close copies, shared pivots and opposite trends",()=>{
    const z=make();
    const result=pick({...z,alternatives:[make(.2,8),make(2)]},
      {...z,kind:"LOW",line:[[0,90],[72*H,96]],score:86});
    expect(result).toHaveLength(1);
    expect(result[0].alternatives).toEqual([]);
  });
  it("keeps only one independent secondary",()=>{
    const result=pick({...make(),alternatives:[make(2,8),make(4,16)]});
    expect(result[0].alternatives).toHaveLength(1);
    expect(result[0].alternatives?.[0].role).toBe("SECONDARY");
  });
});

import {referenceTrend} from "./trendlineChartModel";
it("preserves the BTC short reference even without active zones",()=>{
  const line:Zone["line"]=[[0,41000],[72*H,46000]];
  const position={line,side:"SHORT" as const,entry:47482.3,opened:95*H,stop:48815.58,target:44815.74};
  expect(referenceTrend({position})).toEqual({line,end:95*H});
});
it("falls back to a confirmed pair but never stacks copies on a trade",()=>{
  const z:Zone={kind:"LOW",line:[[0,100],[45*H,105]],span:45,angle:30,
    atr:1,half_width:.15,score:76,confirmed:true,last_touch:45*H,
    clusters:[0,45].map(i=>({first:i*H,last:i*H,raw:1,reaction_atr:2}))};
  const r:ChartReport={candles:[[60*H,1,1,1,1]],zones:{LOW:z}};
  expect(cleanTrends(r)).toHaveLength(1);
  expect(cleanTrends({...r,setup:{line:z.line}})).toHaveLength(0);
});
