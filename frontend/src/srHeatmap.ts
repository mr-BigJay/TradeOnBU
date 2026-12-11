export type HeatBand={low:number;high:number;intensity:number;observed_notional_usd:number;long_notional_usd:number;short_notional_usd:number;event_count:number};
export type Heatmap={symbol:string;frame:string;supported:boolean;as_of_ms:number;window_hours:number;event_count:number;total_bands:number;bands:HeatBand[];sources:Record<string,{event_count:number;observed_notional_usd:number}>};

export function heatSpan(lastX:number|null,width:number,spacing:number){
  if(lastX==null||!Number.isFinite(lastX)||!Number.isFinite(width)||!Number.isFinite(spacing))return null;
  const start=Math.max(0,lastX+Math.max(12,spacing*.7)),end=width-5;
  return end-start>=8?{start,end}:null;
}

export function heatColor(intensity:number){
  const stops=[[68,1,84],[59,82,139],[33,145,140],[94,201,98],[253,231,37]];
  const x=Math.max(0,Math.min(1,Number.isFinite(intensity)?intensity:0))*4;
  const i=Math.min(3,Math.floor(x)),f=x-i;
  const rgb=stops[i].map((v,j)=>Math.round(v+(stops[i+1][j]-v)*f));
  return "rgba("+rgb.join(",")+",0.5)";
}
