export type HeatBand={low:number;high:number;intensity:number;observed_notional_usd:number;long_notional_usd:number;short_notional_usd:number;event_count:number};
export type Heatmap={symbol:string;frame:string;supported:boolean;as_of_ms:number;window_hours:number;event_count:number;total_bands:number;bands:HeatBand[];sources:Record<string,{event_count:number;observed_notional_usd:number}>};

type PriceBar=readonly [number,number,number,number,number];

// The most recent candle intersecting this particular price band is its
// visual anchor. Earlier intersections must never cause a band to cross
// a later candle. Include the open/close in case of carried-open candles.
// If the external exchange's band never intersects our chart, fall back
// to the last candle; do not invent a historical contact.
export function heatAnchor(bars:readonly PriceBar[],low:number,high:number):number|null{
  if(!bars.length||!Number.isFinite(low)||!Number.isFinite(high)||low>high)return null;
  for(let i=bars.length-1;i>=0;i--){
    const [t,o,h,l,c]=bars[i];
    if(Math.max(o,h,l,c)>=low&&Math.min(o,h,l,c)<=high)return t;
  }
  return bars[bars.length-1][0];
}

export function heatSpan(lastX:number|null,width:number,spacing:number){
  if(lastX==null||!Number.isFinite(lastX)||!Number.isFinite(width)||!Number.isFinite(spacing))return null;
  const start=Math.max(0,lastX+Math.max(3,spacing*.5+2)),end=width-5;
  return end-start>=8?{start,end}:null;
}

export function heatColor(intensity:number){
  const stops=[[68,1,84],[59,82,139],[33,145,140],[94,201,98],[253,231,37]];
  const x=Math.max(0,Math.min(1,Number.isFinite(intensity)?intensity:0))*4;
  const i=Math.min(3,Math.floor(x)),f=x-i;
  const rgb=stops[i].map((v,j)=>Math.round(v+(stops[i+1][j]-v)*f));
  return "rgba("+rgb.join(",")+",0.5)";
}
