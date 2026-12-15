export type Bar = [number,number,number,number,number];
export type Pair = [number,number];
export type Zone = {line:Pair[];half_width:number;atr:number;angle:number;span:number;score:number;kind:"HIGH"|"LOW";confirmed:boolean;clusters:{first:number;last:number;raw:number;wicks?:number;reaction_atr:number}[];last_touch:number;detector_version?:number;role?:"PRIMARY"|"SECONDARY"|"INTERNAL";origin_radius?:number;second_radius?:number;lifespan?:number;alternatives?:Zone[]};
export type Point = {time:number;price:number};
export type Breakout = {historical?:boolean;retest?:number;time:number;first_close:number;side:"LONG"|"SHORT";zone:Zone};
export type ChartReport = {structure_policy?:string;interval?:string;candles?:Bar[];zones?:{HIGH?:Zone|null;LOW?:Zone|null};position?:{tp1?:number;tp1_at?:number;engine?:number;side?:"LONG"|"SHORT";opened:number;entry:number;stop:number;target:number;line?:Pair[];zone?:Zone};setup?:{engine?:number;side?:"LONG"|"SHORT";line:Pair[];zone?:Zone;broken?:number;peak?:number;trough?:number};breakout_probe?:{first_close:number;kind?:"HIGH"|"LOW";zone:Zone};structural_breaks?:Breakout[];chart_breakouts?:Breakout[]};
export function validLine(line:Pair[]|undefined):line is Pair[]{
  return !!line&&line.length===2&&line.every(p=>p.every(Number.isFinite))&&line[0][0]<line[1][0];
}
export function project(line:Pair[],t:number){
  return line[0][1]+(line[1][1]-line[0][1])*(t-line[0][0])/(line[1][0]-line[0][0]);
}
export function lineSamples(bars:Bar[],line:Pair[],end=Infinity){
  return validLine(line)?bars.filter(b=>b[0]>=line[0][0]&&b[0]<=end).map(b=>({time:b[0],price:project(line,b[0])})):[];
}
export function measurement(bars:Bar[],a:Point,b:Point){
  const ai=bars.findIndex(c=>c[0]===a.time),bi=bars.findIndex(c=>c[0]===b.time);
  if(ai<0||bi<0||!a.price)return null;
  return {delta:b.price-a.price,pct:(b.price/a.price-1)*100,bars:Math.abs(bi-ai),hours:Math.abs(b.time-a.time)/3600000};
}
export function snapPrice(bar:Bar,price:number){
  return bar.slice(1).reduce((best,p)=>Math.abs(p-price)<Math.abs(best-price)?p:best,bar[1]);
}
export function displayedBreakouts(report:ChartReport):Breakout[]{
  const bars=report.candles??[],last=bars[bars.length-1]?.[0]??0;
  const list=(report.chart_breakouts??[]).filter(e=>e.time>=last-48*3600000&&e.time<=last&&validLine(e.zone.line));
  return list;
}


export const CHART_HISTORY_BARS=2160;
export function mergeChartCandles(recent:Bar[],older:Bar[]):Bar[]{
  if(!recent.length)return [];
  const last=recent[recent.length-1][0],cutoff=last-(CHART_HISTORY_BARS-1)*3600000;
  const rows=new Map<number,Bar>();
  for(const b of [...older,...recent])if(b[0]>=cutoff&&b[0]<=last)rows.set(b[0],b);
  return [...rows.values()].sort((a,b)=>a[0]-b[0]).slice(-CHART_HISTORY_BARS);
}

// Five calendar days ending at the latest available hourly candle.
export const DEFAULT_CHART_BARS=120;
export function chartVisibleRange(bars:Bar[],requested:number|"all"){
  const n=bars.length;
  if(!n)return null;
  const cutoff=bars[n-1][0]-(DEFAULT_CHART_BARS-1)*3600000;
  const first=requested===DEFAULT_CHART_BARS?bars.findIndex(b=>b[0]>=cutoff):requested==="all"?0:Math.max(0,n-requested);
  return {from:Math.max(0,first)-.5,to:n+4};
}

export function structureKey(e:Breakout){
  return [e.time,e.side,...e.zone.line.flat()].join(":");
}

export function allStructures(report:ChartReport):Breakout[]{
  const bars=report.candles??[],last=bars[bars.length-1]?.[0]??0;
  return (report.structural_breaks??[]).filter(e=>e.time>=last-14*86400000&&
    e.time<=last&&validLine(e.zone.line)&&e.zone.clusters.length>=3)
    .sort((a,b)=>b.time-a.time||b.zone.score-a.zone.score);
}

// Compare the reach of confirmed structures across instruments in ATR units.
// Cap both dimensions so an ancient or unusually steep line cannot win on size alone.
function structureRank(e:Breakout,last:number){
  const z=e.zone;
  const travel=z.atr>0?Math.abs(z.line[1][1]-z.line[0][1])/z.atr:0;
  const reach=Math.min(7,travel)+Math.min(4,(z.span??0)/24);
  const ageDays=(last-e.time)/86400000;
  return z.score*.5+reach+Math.min(5,z.clusters.length)+(e.retest?10:0)-ageDays*2;
}

export function structuralHistory(report:ChartReport,key=""):Breakout[]{
  const eligible=allStructures(report);
  const selected=eligible.find(e=>structureKey(e)===key);
  if(selected)return [selected];
  const bars=report.candles??[],last=bars[bars.length-1]?.[0]??0;
  eligible.sort((a,b)=>structureRank(b,last)-structureRank(a,last)||b.time-a.time||b.zone.score-a.zone.score);
  return eligible.filter((e,i)=>eligible.findIndex(other=>other.side===e.side)===i);
}

// Count by line slope, independently of position side or overlay source.
export function trendLayers(r:ChartReport,opts={showZones:true,showStructure:false,showBroken:false,structureId:""}){
  const zones=opts.showZones?[r.zones?.HIGH,r.zones?.LOW]
    .filter((z):z is Zone=>!!z&&validLine(z.line)).sort((a,b)=>b.score-a.score):[];
  const structures=opts.showZones&&opts.showStructure?structuralHistory(r,opts.structureId):[];
  const history=opts.showBroken?displayedBreakouts(r):[];
  if(opts.showBroken&&r.setup?.broken&&r.setup.zone&&!history.some(e=>e.time===r.setup!.broken)){
    history.push({time:r.setup.broken,first_close:r.setup.broken,side:r.setup.side??"LONG",zone:r.setup.zone});
  }
  const trade=r.position??r.setup;
  const anchor=validLine(trade?.line)?trade.line:trade?.zone?.line;
  const rising=new Set<string>(), falling=new Set<string>();
  function take(l?:Pair[]){
    if(!validLine(l))return false;
    const sign=Math.sign(l[1][1]-l[0][1]),key=l.flat().join(":");
    const used=sign>0?rising:falling;
    if(!sign||used.size>=2||used.has(key))return false;
    used.add(key);
    return true;
  }
  const manual=structures.find(e=>structureKey(e)===opts.structureId);
  const broken=manual&&take(manual.zone.line)?[manual]:[];
  const selected=take(anchor)?anchor:undefined;
  const events=history.sort((a,b)=>b.time-a.time).filter(e=>take(e.zone.line));
  // An anchor can already represent the primary. Keep its distinct sibling eligible.
  const active=zones.flatMap(z=>{
    if(take(z.line))return [z];
    const other=z.alternatives?.[0];
    return other&&take(other.line)?[{...other,alternatives:[]}]:[];
  });
  if(!manual)broken.push(...structures.filter(e=>take(e.zone.line)));
  return {selected,history:events,structures:broken,zones:active.map(z=>({...z,
    alternatives:(z.alternatives??[]).slice(0,1).filter(a=>take(a.line))}))};
}
