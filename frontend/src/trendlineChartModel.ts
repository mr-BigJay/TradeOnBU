export type Bar = [number,number,number,number,number];
export type Pair = [number,number];
export type Zone = {line:Pair[];half_width:number;atr:number;angle:number;span:number;score:number;kind:"HIGH"|"LOW";confirmed:boolean;clusters:{first:number;last:number;raw:number;wicks?:number;reaction_atr:number}[];last_touch:number;detector_version?:number;role?:"PRIMARY"|"SECONDARY"|"INTERNAL";origin_radius?:number;second_radius?:number;lifespan?:number;alternatives?:Zone[]};
export type Point = {time:number;price:number};
export type Breakout = {historical?:boolean;retest?:number;time:number;first_close:number;side:"LONG"|"SHORT";zone:Zone};
export type ChartReport = {candles?:Bar[];zones?:{HIGH?:Zone|null;LOW?:Zone|null};position?:{engine?:number;side?:"LONG"|"SHORT";opened:number;entry:number;stop:number;target:number;line?:Pair[];zone?:Zone};setup?:{side?:"LONG"|"SHORT";line:Pair[];zone?:Zone;broken?:number;peak?:number;trough?:number};breakout_probe?:{first_close:number;kind?:"HIGH"|"LOW";zone:Zone};structural_breaks?:Breakout[];chart_breakouts?:Breakout[]};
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

export function referenceTrend(r:ChartReport){
  const trade=r.position??r.setup;
  const line=validLine(trade?.line)?trade.line:trade?.zone?.line;
  if(!validLine(line))return;
  return {line,end:r.position?.opened??r.setup?.broken??Infinity};
}

// Rank independent reactions, never the number of candles inside a contact.
export function cleanTrends(r:ChartReport):Zone[]{
  const bars=r.candles??[], now=bars[bars.length-1]?.[0];
  if(now==null)return [];
  const quality=(z:Zone)=>z.score+Math.min(6,z.span/24)+Math.min(5,z.clusters.length);
  const ref=referenceTrend(r);
  const candidates=[r.zones?.HIGH,r.zones?.LOW]
    .flatMap(z=>z?[z,...(z.alternatives??[])]:[])
    .filter(z=>validLine(z.line)&&z.line[1][0]<=now&&z.atr>0&&z.confirmed&&
      z.score>=70&&z.span>=45&&z.clusters.length>=2&&
      z.clusters.filter(c=>c.reaction_atr>=1.5).length>=2)
    .filter(z=>{
      if(!ref)return true;
      const slope=(l:Pair[])=>l[1][1]-l[0][1];
      const gap=(t:number)=>project(z.line,t)-project(ref.line,t);
      const start=Math.max(z.line[0][0],ref.line[0][0]);
      return slope(z.line)*slope(ref.line)>0&&gap(start)*gap(now)>0&&Math.abs(gap(now))>=z.atr;
    })
    .sort((a,b)=>quality(b)-quality(a));
  // The detector already requires two strong independent reactions.
  // Relax display-only restrictions only if no preferred structure survives.
  const preferred=candidates.filter(z=>z.score>=80&&z.span>=48&&z.clusters.length>=3);
  if(ref||!preferred.length){
    const best=preferred[0]??candidates[0];
    return best?[{...best,role:"PRIMARY",alternatives:[]}]:[];
  }
  const main=preferred[0];
  if(!main)return [];
  const second=preferred.slice(1).find(z=>{
    if(z.kind!==main.kind||z.score<85||quality(main)-quality(z)>6)return false;
    const gap=(t:number)=>project(z.line,t)-project(main.line,t);
    const start=Math.max(main.line[0][0],z.line[0][0]);
    const tolerance=Math.max(main.atr,z.atr,main.half_width+z.half_width);
    // Reject crossings, converging copies and fits built from the same contacts.
    return gap(start)*gap(now)>0&&Math.abs(gap(now))>=tolerance&&
      z.clusters.filter(c=>c.reaction_atr>=1.5&&!main.clusters.some(m=>
        c.first<=m.last+4*3600000&&c.last>=m.first-4*3600000)).length>=2;
  });
  return [{...main,role:"PRIMARY",alternatives:second?[{...second,role:"SECONDARY",alternatives:[]}]:[]}];
}
