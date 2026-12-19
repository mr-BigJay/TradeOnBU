// Use only historical pivot timestamps already confirmed by the scanner.
type Bar=readonly [number,number,number,number,number];
type AnchorZone={flip_watch?:boolean;first:number;touch_times:readonly number[];low:number;high:number};

export function zoneOrigin(bars:readonly Bar[],zone:AnchorZone):number|null{
  // For a role reversal first is the original pivot, even if a wick
  // extends outside the band. Never substitute a later retest.
  if(zone.flip_watch)return bars.some(b=>b[0]===zone.first)?zone.first:null;
  const times=new Set([zone.first,...zone.touch_times]);
  // The detector uses both swing highs and swing lows, including role flips.
  // An origin is an actual recorded pivot within the zone, not a random
  // candle whose body happens to cross the range.
  for(const [t,,high,low] of bars){
    if(times.has(t)&&((high>=zone.low&&high<=zone.high)||(low>=zone.low&&low<=zone.high)))return t;
  }
  return null;
}

export function zoneSpan(originX:number|null,lastX:number|null,paneWidth:number,spacing:number){
  if(originX==null||lastX==null||!Number.isFinite(originX)||!Number.isFinite(lastX)||originX>lastX||paneWidth<=5)return null;
  const end=paneWidth-5;
  // Anchor at the actual pivot's center; clip only if the origin is offscreen.
  const start=Math.max(0,originX);
  if(start>=end)return null;
  const future=Math.max(start,Math.min(end,lastX+Math.max(1,spacing*.5)));
  return {start,future,end};
}

// Price relevance is based on actual candles in the visible time window,
// never on future whitespace or the full loaded history.
export function visiblePriceBounds(bars:readonly Bar[],range:{from:number;to:number}|null){
  if(!range||!bars.length)return null;
  const first=Math.max(0,Math.ceil(range.from)),last=Math.min(bars.length-1,Math.floor(range.to));
  if(first>last)return null;
  let low=Infinity,high=-Infinity;
  for(let i=first;i<=last;i++){low=Math.min(low,bars[i][3]);high=Math.max(high,bars[i][2]);}
  const pad=Math.max((high-low)*.05,Math.abs((high+low)/2)*.001);
  return {low:low-pad,high:high+pad};
}
export function hourlyZoneVisible(zone:{low:number;high:number;display_scope?:string},bounds:{low:number;high:number}|null,showContext=false){
  return (showContext||zone.display_scope!=="context")&&!!bounds&&zone.high>=bounds.low&&zone.low<=bounds.high;
}

export function flipSegment(origin:number,breakX:number,kind:"support"|"resistance"){
  return {
    split:Math.max(0,breakX),
    original:kind==="support"?"R":"S",
    showOrigin:origin>=0,
    showBreak:breakX>=0,
  };
}
