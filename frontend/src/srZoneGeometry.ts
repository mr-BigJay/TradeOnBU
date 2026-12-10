// Use only historical pivot timestamps already confirmed by the scanner.
type Bar=readonly [number,number,number,number,number];
type AnchorZone={first:number;touch_times:readonly number[];low:number;high:number};

export function zoneOrigin(bars:readonly Bar[],zone:AnchorZone):number|null{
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
