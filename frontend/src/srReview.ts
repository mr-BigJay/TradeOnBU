export type Review = {
  time:number; ended?:number; exit?:number; reason:string;
  entry:number; stop:number; target:number;
  zone:{first?:number;sign:number;low:number;high:number};
};

// The paper journal records hourly closes. Chart timestamps identify opens.
export function reviewWindow(bars:readonly (readonly number[])[],trade:Review){
  const entry=bars.findIndex(b=>b[0]===trade.time-3600000);
  const exit=trade.ended==null?bars.length-1:bars.findIndex(b=>b[0]===trade.ended!-3600000);
  if(entry<0||exit<entry)return null;
  return {entry,exit,from:Math.max(0,entry-32),to:exit+14};
}
