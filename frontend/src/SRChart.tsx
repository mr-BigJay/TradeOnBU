import { useEffect, useRef, useState } from "react";
import { createChart, ColorType, CrosshairMode, LineStyle, type IChartApi, type ISeriesApi, type ISeriesPrimitive, type ISeriesPrimitivePaneRenderer, type IPriceLine, type Time, type UTCTimestamp } from "lightweight-charts";

export type Bar=[number,number,number,number,number];
export type Zone={kind:"support"|"resistance";low:number;high:number;center:number;score:number;touches:number;distance:number;flip:boolean;first:number;last:number;touch_times:number[]};
export const zoneColor=(z:Zone)=>z.kind==="support"?"#2dd4bf":"#f0788f";
export const num=(n:number|undefined|null)=>n==null?"—":n.toLocaleString("en-US",{maximumSignificantDigits:9});
const utc=(ms:number)=>Math.floor(ms/1000) as UTCTimestamp;

function zoneOverlay(chart:IChartApi,series:ISeriesApi<"Candlestick">,get:()=>{zones:Zone[];show:boolean}){
  let redraw=()=>{};
  const renderer:ISeriesPrimitivePaneRenderer={
    draw(target){
      target.useMediaCoordinateSpace(({context:ctx,mediaSize:size})=>{
        const {zones,show}=get();if(!show)return;
        ctx.save();
        for(const z of zones){
          const high=series.priceToCoordinate(z.high),low=series.priceToCoordinate(z.low),mid=series.priceToCoordinate(z.center);
          if(high==null||low==null||mid==null)continue;
          const col=zoneColor(z);
          ctx.fillStyle=col+"24";ctx.fillRect(0,Math.min(high,low),size.width,Math.max(1,Math.abs(low-high)));
          ctx.strokeStyle=col;ctx.lineWidth=.8;ctx.setLineDash([3,3]);
          for(const y of [high,low]){ctx.beginPath();ctx.moveTo(0,y);ctx.lineTo(size.width,y);ctx.stroke();}
          ctx.setLineDash([]);
          for(const t of z.touch_times){
            const x=chart.timeScale().timeToCoordinate(utc(t));
            if(x==null||x<0||x>size.width)continue;
            ctx.beginPath();ctx.arc(x,mid,3.5,0,Math.PI*2);ctx.fillStyle=col;ctx.fill();ctx.strokeStyle="#131722";ctx.stroke();
          }
        }
        ctx.restore();
      });
    }
  };
  const views=[{renderer:()=>renderer,zOrder:()=>"bottom" as const}];
  const primitive:ISeriesPrimitive<Time>={paneViews:()=>views,attached:p=>{redraw=p.requestUpdate;},detached:()=>{redraw=()=>{};}};
  return {primitive,refresh:()=>redraw()};
}

export function SRChart({symbol,frame,bars,zones}:{symbol:string;frame:string;bars:Bar[];zones:Zone[]}){
  const host=useRef<HTMLDivElement>(null),chartRef=useRef<IChartApi|null>(null),seriesRef=useRef<ISeriesApi<"Candlestick">|null>(null);
  const overlayRef=useRef<ReturnType<typeof zoneOverlay>|null>(null),lines=useRef<IPriceLine[]>([]),previous=useRef<Bar[]>([]);
  const [height,setHeight]=useState(480),[show,setShow]=useState(true),[hover,setHover]=useState<Bar|null>(null),[error,setError]=useState("");
  const latest=useRef(bars),overlayState=useRef({zones,show});
  latest.current=bars;overlayState.current={zones,show};
  useEffect(()=>{
    const el=host.current;if(!el)return;
    let chart:IChartApi|undefined,observer:ResizeObserver|undefined;
    try{
      chart=createChart(el,{width:Math.max(180,el.clientWidth),height:el.clientHeight,
        layout:{background:{type:ColorType.Solid,color:"#131722"},textColor:"#a1b1c8",attributionLogo:true},
        grid:{vertLines:{color:"#242936"},horzLines:{color:"#242936"}},
        crosshair:{mode:CrosshairMode.Normal},rightPriceScale:{borderColor:"#303846",scaleMargins:{top:.08,bottom:.08}},
        timeScale:{borderColor:"#303846",timeVisible:frame!=="1d",secondsVisible:false,rightOffset:5},
        localization:{locale:"en-US"},handleScroll:true,handleScale:true});
      const series=chart.addCandlestickSeries({upColor:"#26a69a",downColor:"#ef5350",borderVisible:false,wickUpColor:"#26a69a",wickDownColor:"#ef5350"});
      chartRef.current=chart;seriesRef.current=series;
      const overlay=zoneOverlay(chart,series,()=>overlayState.current);overlayRef.current=overlay;series.attachPrimitive(overlay.primitive);
      chart.subscribeCrosshairMove(p=>setHover(typeof p.time==="number"?latest.current.find(b=>b[0]===Number(p.time)*1000)??null:null));
      observer=new ResizeObserver(()=>{if(el.clientWidth&&el.clientHeight)chart?.resize(el.clientWidth,el.clientHeight);});observer.observe(el);
    }catch(e){setError(e instanceof Error?e.message:String(e));}
    return()=>{observer?.disconnect();chart?.remove();chartRef.current=null;seriesRef.current=null;overlayRef.current=null;lines.current=[];previous.current=[];};
  },[frame]);
  useEffect(()=>{
    const chart=chartRef.current,series=seriesRef.current;if(!chart||!series)return;
    try{
      const old=previous.current,range=chart.timeScale().getVisibleLogicalRange();
      const precision=Math.min(12,Math.max(2,...bars.flatMap(b=>b.slice(1).map(p=>{const [mantissa,exponent]=String(p).toLowerCase().split("e");return Math.max(0,(mantissa.split(".")[1]?.length??0)-Number(exponent??0));}))));
      series.applyOptions({priceFormat:{type:"price",precision,minMove:10**(-precision)}});
      series.setData(bars.map(([t,open,high,low,close])=>({time:utc(t),open,high,low,close})));
      if(!old.length&&bars.length)chart.timeScale().fitContent();
      else if(range&&old.length&&bars.length){
        const shift=old.findIndex(b=>b[0]===bars[0][0]);
        if(shift>=0){const delta=range.to>=old.length-1?bars.length-old.length:-shift;chart.timeScale().setVisibleLogicalRange({from:range.from+delta,to:range.to+delta});}
      }
      previous.current=bars;
      setError("");
    }catch(e){setError(e instanceof Error?e.message:String(e));}
  },[bars,frame]);
  useEffect(()=>{
    const series=seriesRef.current;if(!series)return;
    lines.current.forEach(p=>series.removePriceLine(p));lines.current=[];
    if(show)for(const z of zones)lines.current.push(series.createPriceLine({price:z.center,color:zoneColor(z),title:(z.kind==="support"?"S":"R")+" "+z.score,lineWidth:1,lineStyle:LineStyle.Dashed,axisLabelVisible:true}));
    overlayRef.current?.refresh();
  },[zones,show,frame]);
  const current=hover??bars[bars.length-1];
  const reset=()=>{chartRef.current?.timeScale().fitContent();chartRef.current?.priceScale("right").applyOptions({autoScale:true});};
  return <div className="tl-pro sr-pro">
    {error&&<p className="tl-pro-error" role="alert">خطای نمودار: {error}</p>}
    <div className="tl-pro-top"><strong dir="ltr">{symbol} · {frame.toUpperCase()}</strong><span className="tl-pro-ohlc" dir="ltr">{current&&["O","H","L","C"].map((k,i)=><span key={k}>{k} {num(current[i+1])}</span>)}</span><label>ارتفاع <input type="range" min="300" max="800" step="20" value={height} onChange={e=>setHeight(Number(e.target.value))}/></label></div>
    <div className="sr-chart-wrap" dir="ltr"><div className="tl-pro-chart sr-chart-host" ref={host} style={{height}} aria-label="TradingView Lightweight Charts"/>{!bars.length&&<div className="sr-chart-empty">در انتظار کندل معتبر</div>}</div>
    <div className="tl-pro-bottom"><div>{[60,120,360,720].map(n=><button type="button" key={n} disabled={!bars.length} onClick={()=>chartRef.current?.timeScale().setVisibleLogicalRange({from:Math.max(0,bars.length-n),to:bars.length+4})}>{n}</button>)}<button type="button" onClick={reset}>All</button></div><label><input type="checkbox" checked={show} onChange={e=>setShow(e.target.checked)}/> نمایش نواحی</label><a href="https://www.tradingview.com/" target="_blank" rel="noreferrer">TradingView Lightweight Charts</a></div>
  </div>;
}
