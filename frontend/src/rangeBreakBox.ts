import type {IChartApi, ISeriesApi, ISeriesPrimitivePaneRenderer, UTCTimestamp} from "lightweight-charts";

type Bar={time:number; high:number; low:number; close:number};

// Mirror worker.signal: the penultimate bar is intentionally excluded.
export function priorRange(bars:Bar[], index:number, tf:number, long:boolean, sl:number){
  if(index<24 || index>=bars.length) return null;
  const window=bars.slice(index-24,index-2);
  const high=Math.max(...window.map(b=>b.high));
  const low=Math.min(...window.map(b=>b.low));
  const breakout=bars[index-1];
  if(breakout.time+tf*60!==bars[index].time || high<=low) return null;
  if(long ? low!==sl || breakout.close<=high : high!==sl || breakout.close>=low) return null;
  return {high,low,start:window[0].time,end:window[21].time};
}
export type RangeBox=ReturnType<typeof priorRange>;

export function attachRange(chart:IChartApi,series:ISeriesApi<"Candlestick">,getBox:()=>RangeBox){
  const renderer:ISeriesPrimitivePaneRenderer={
    draw(target){
      const box=getBox();
      if(!box)return;
      const scale=chart.timeScale();
      const left=scale.timeToCoordinate(box.start as UTCTimestamp);
      const right=scale.timeToCoordinate(box.end as UTCTimestamp);
      const top=series.priceToCoordinate(box.high);
      const bottom=series.priceToCoordinate(box.low);
      if(left==null||right==null||top==null||bottom==null)return;
      target.useMediaCoordinateSpace(({context:c})=>{
        const half=(right-left)/42;
        const x=left-half,w=right-left+2*half;
        c.save();
        c.fillStyle="rgba(251,191,36,.10)";
        c.fillRect(x,top,w,bottom-top);
        c.strokeStyle="#fbbf24";
        c.lineWidth=1.5;
        c.strokeRect(x,top,w,bottom-top);
        c.restore();
      });
    }
  };
  const views=[{zOrder:()=>"bottom" as const,renderer:()=>renderer}];
  series.attachPrimitive({paneViews:()=>views});
}
