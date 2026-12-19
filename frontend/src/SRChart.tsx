import { reviewWindow, type Review } from "./srReview";
import { useEffect, useRef, useState } from "react";
import { createChart, ColorType, CrosshairMode, type AutoscaleInfo, type IChartApi, type ISeriesApi, type ISeriesPrimitive, type ISeriesPrimitivePaneRenderer, type Time, type UTCTimestamp } from "lightweight-charts";

import { srWindow } from "./srWindow";
import { flipSegment, zoneOrigin, zoneSpan, visiblePriceBounds, hourlyZoneVisible } from "./srZoneGeometry";
import { apiFetch } from "./api";
import { heatAnchor, heatSpan, heatColor, type HeatBand, type Heatmap } from "./srHeatmap";

export type Bar=[number,number,number,number,number];
export type Zone={kind:"support"|"resistance";low:number;high:number;center:number;score:number;touches:number;distance:number;flip:boolean;flip_watch?:boolean;broken_at?:number;first:number;last:number;touch_times:number[];tier?:string;state?:string;retests?:number;bos?:boolean;displacement_atr?:number;max_penetration?:number;display_scope?:"local"|"context";structure_type?:"external"|"internal";prominence_atr?:number|null;display_reason?:"near"|"secondary"|"distance"|"external"};
export const zoneColor=(z:Zone)=>z.flip_watch&&z.state==="Pending"?(z.kind==="support"?"#60a5fa":"#f59e0b"):z.kind==="support"?"#2dd4bf":"#f0788f";
export const num=(n:number|undefined|null)=>n==null?"—":n.toLocaleString("en-US",{maximumSignificantDigits:9});
const utc=(ms:number)=>Math.floor(ms/1000) as UTCTimestamp;

// Reserve approximately one quarter of the viewport for future zones.
function showRange(chart:IChartApi,length:number,count:number){
  if(!length)return;
  const visible=Math.min(length,count);
  chart.timeScale().setVisibleLogicalRange({from:length-visible-.5,to:length-1+Math.max(8,visible/3)});
}
function zoneOverlay(chart:IChartApi,series:ISeriesApi<"Candlestick">,get:()=>{zones:Zone[];show:boolean;bars:Bar[];heatBands:HeatBand[];frame:string;showContext:boolean;review?:Review}){
  let redraw=()=>{};
  const renderer:ISeriesPrimitivePaneRenderer={
    draw(target){
      target.useMediaCoordinateSpace(({context:ctx,mediaSize:size})=>{
        const {zones,show,bars,heatBands,frame,showContext,review}=get();if(!bars.length||(!review&&!show&&!heatBands.length))return;
        const scale=chart.timeScale(),last=scale.timeToCoordinate(utc(bars[bars.length-1][0]));
        if(last==null)return;
        const range=scale.getVisibleLogicalRange();
        if(review){
          const window=reviewWindow(bars,review);
          if(!window)return;
          const {zone}=review;
          const start=scale.timeToCoordinate(utc(Math.max(zone.first??bars[window.entry][0],bars[0][0])));
          const end=scale.timeToCoordinate(utc(bars[window.exit][0]));
          const top=series.priceToCoordinate(zone.high),bottom=series.priceToCoordinate(zone.low);
          ctx.save();
          if(show&&start!=null&&end!=null&&top!=null&&bottom!=null){
            const color=zone.sign===1?"#2dd4bf":"#f0788f";
            ctx.fillStyle=color+"25";ctx.strokeStyle=color+"aa";
            ctx.fillRect(start,top,end-start,Math.max(2,bottom-top));
            ctx.strokeRect(start,top,end-start,Math.max(2,bottom-top));
          }
          function dot(i:number,price:number,color:string){
            const x=scale.timeToCoordinate(utc(bars[i][0])),y=series.priceToCoordinate(price);
            if(x==null||y==null)return;
            ctx.fillStyle=color;ctx.strokeStyle="#fff";ctx.beginPath();ctx.arc(x,y,4,0,Math.PI*2);ctx.fill();ctx.stroke();
          }
          dot(window.entry,review.entry,"#60a5fa");
          if(review.exit!=null)dot(window.exit,review.exit,review.reason==="TP"?"#26a69a":"#ef5350");
          ctx.restore();
          return;
        }
        const spacing=range?size.width/Math.max(1,range.to-range.from):8;
        const end=size.width-5;
        ctx.save();
        // Each heat band extends from the rightmost candle intersecting
        // its own price range. Start beyond that candle's entire width,
        // not at a shared vertical boundary. Include a small price-space
        // safety margin so antialiased candle wicks remain unobscured.
        for(const band of heatBands){
          const hi=series.priceToCoordinate(band.high),lo=series.priceToCoordinate(band.low);
          if(hi==null||lo==null)continue;
          const rawTop=Math.min(hi,lo),rawBottom=Math.max(hi,lo);
          const top=Math.max(0,rawTop),bottom=Math.min(size.height,rawBottom);
          if(bottom<=top)continue;
          const p1=series.coordinateToPrice(rawTop-2),p2=series.coordinateToPrice(rawBottom+2);
          const safeLow=p1==null||p2==null?band.low:Math.min(band.low,p1,p2);
          const safeHigh=p1==null||p2==null?band.high:Math.max(band.high,p1,p2);
          const anchor=heatAnchor(bars,safeLow,safeHigh);
          if(anchor==null)continue;
          const span=heatSpan(scale.timeToCoordinate(utc(anchor)),size.width,spacing);
          if(!span)continue;
          ctx.fillStyle=heatColor(band.intensity);
          ctx.fillRect(span.start,top,span.end-span.start,bottom-top);
        }
        const labels:{y:number;text:string;color:string;start:number}[]=[];
        const bounds=frame==="1h"?visiblePriceBounds(bars,range):null;
        for(const z of show?zones:[]){
          if(frame==="1h"&&!hourlyZoneVisible(z,bounds,showContext))continue;
          const origin=zoneOrigin(bars,z);
          if(origin==null)continue;
          const originX=scale.timeToCoordinate(utc(origin));
          if(originX==null)continue;
          const span=zoneSpan(originX,last,size.width,spacing);
          if(!span)continue;
          const {start,future}=span;
          const high=series.priceToCoordinate(z.high),low=series.priceToCoordinate(z.low);
          if(high==null||low==null)continue;
          const top=Math.max(0,Math.min(high,low)),bottom=Math.min(size.height,Math.max(high,low));
          if(bottom<=top)continue;
          const col=zoneColor(z),height=Math.max(1,bottom-top);
          const band=(left:number,right:number,color:string)=>{
            if(right<=left)return;
            ctx.fillStyle=color+"15";ctx.fillRect(left,top,right-left,height);
            ctx.strokeStyle=color+"78";ctx.lineWidth=.8;
            ctx.strokeRect(left+.5,top+.5,Math.max(0,right-left-1),Math.max(0,height-1));
          };
          const breakX=z.flip_watch&&z.broken_at!=null?scale.timeToCoordinate(utc(z.broken_at)):null;
          const flip=breakX!=null&&breakX>=originX?flipSegment(originX,breakX,z.kind):null;
          const split=flip?.split??start;
          band(split,end,col);
          ctx.fillStyle=col+"26";ctx.fillRect(future,top,end-future,height);
          if(flip){
            const old=flip.original==="S"?"#2dd4bf":"#f0788f";
            band(start,split,old);
            ctx.save();
            if(flip.showOrigin){
              ctx.fillStyle=old;ctx.beginPath();
              ctx.arc(start,flip.original==="S"?bottom:top,3,0,Math.PI*2);ctx.fill();
            }
            if(flip.showBreak){
              ctx.strokeStyle=col;ctx.lineWidth=1.5;ctx.beginPath();
              ctx.moveTo(split,top-5);ctx.lineTo(split,bottom+5);ctx.stroke();
            }
            ctx.restore();
          }
          if(end-future>=48)labels.push({y:(top+bottom)/2,start:future,text:(z.flip_watch?(z.state==="Pending"?"FLIP? ":"FLIP "):"")+(flip?flip.original+"→":"")+(z.kind==="support"?"S":"R")+(z.structure_type==="external"?" MAIN":"")+" "+z.score+"  "+num(z.low)+" – "+num(z.high),color:col});
        }
        // Labels are kept entirely within the forward area and separated
        // vertically; the colored bands themselves retain their true scale.
        ctx.font="11px sans-serif";ctx.textAlign="right";ctx.textBaseline="middle";
        labels.sort((a,b)=>a.y-b.y);
        let lastLabel=-20;
        for(const label of labels){
          const y=Math.max(10,label.y,lastLabel+17);
          if(y>size.height-9)continue;
          const maxWidth=end-label.start-8;
          if(maxWidth<40)continue;
          const w=Math.min(maxWidth,ctx.measureText(label.text).width+10);
          ctx.fillStyle="#131722ed";ctx.fillRect(end-w-3,y-8,w,16);
          ctx.fillStyle=label.color;ctx.fillText(label.text,end-7,y,Math.max(1,w-8));
          lastLabel=y;
        }
        ctx.restore();
      });
    }
  };
  const views=[{renderer:()=>renderer,zOrder:()=>"bottom" as const}];
  const primitive:ISeriesPrimitive<Time>={paneViews:()=>views,attached:p=>{redraw=p.requestUpdate;},detached:()=>{redraw=()=>{};}};
  return {primitive,refresh:()=>redraw()};
}

export function SRChart({symbol,frame,bars,zones,position,review}:{review?:Review;position?:{entry:number;stop:number;target:number;side:string;time:number};symbol:string;frame:string;bars:Bar[];zones:Zone[]}){
  const focus=review?reviewWindow(bars,review):null;
  const focused=useRef(false);
  const host=useRef<HTMLDivElement>(null),chartRef=useRef<IChartApi|null>(null),seriesRef=useRef<ISeriesApi<"Candlestick">|null>(null);
  const overlayRef=useRef<ReturnType<typeof zoneOverlay>|null>(null),previous=useRef<Bar[]>([]);
  const [height,setHeight]=useState(480),[show,setShow]=useState(true),[hover,setHover]=useState<Bar|null>(null),[error,setError]=useState("");
  const [showContext,setShowContext]=useState(false);
  const [showHeat,setShowHeat]=useState(true),[heatmap,setHeatmap]=useState<Heatmap|null>(null),[heatError,setHeatError]=useState("");
  const supported=!review&&symbol==="BTCUSDT";
  const currentHeat=heatmap?.symbol===symbol&&heatmap?.frame===frame?heatmap:null;
  const heatBands=showHeat&&supported?(currentHeat?.bands??[]):[];
  useEffect(()=>{
    if(!supported||!showHeat)return;
    let active=true,loading=false;
    const load=async()=>{
      if(loading)return;
      loading=true;
      try{
        const data:Heatmap=await apiFetch("/api/gui/sr/heatmap?symbol="+encodeURIComponent(symbol)+"&frame="+encodeURIComponent(frame));
        if(active){setHeatmap(data);setHeatError("");}
      }catch(e){if(active){setHeatmap(null);setHeatError(e instanceof Error?e.message:String(e));}}
      finally{loading=false;}
    };
    void load();const timer=window.setInterval(load,60000);
    return()=>{active=false;window.clearInterval(timer);};
  },[supported,showHeat,symbol,frame]);
  const latest=useRef(bars),overlayState=useRef({zones,show,bars,heatBands,frame,showContext,review});
  latest.current=bars;overlayState.current={zones,show,bars,heatBands,frame,showContext,review};
  useEffect(()=>{
    const el=host.current;if(!el)return;
    let chart:IChartApi|undefined,observer:ResizeObserver|undefined;
    try{
      chart=createChart(el,{width:Math.max(180,el.clientWidth),height:el.clientHeight,
        layout:{background:{type:ColorType.Solid,color:"#131722"},textColor:"#a1b1c8",attributionLogo:true},
        grid:{vertLines:{color:"#242936"},horzLines:{color:"#242936"}},
        crosshair:{mode:CrosshairMode.Normal},rightPriceScale:{borderColor:"#303846",scaleMargins:{top:.08,bottom:.08}},
        timeScale:{borderColor:"#303846",timeVisible:frame!=="1d",secondsVisible:false,rightOffset:5,minBarSpacing:.1},
        localization:{locale:"en-US"},handleScroll:true,handleScale:true});
      const series=chart.addCandlestickSeries({upColor:"#26a69a",downColor:"#ef5350",borderVisible:false,wickUpColor:"#26a69a",wickDownColor:"#ef5350"});
      chartRef.current=chart;seriesRef.current=series;
      const overlay=zoneOverlay(chart,series,()=>overlayState.current);overlayRef.current=overlay;series.attachPrimitive(overlay.primitive);
      chart.timeScale().subscribeVisibleLogicalRangeChange(()=>overlay.refresh());
      chart.subscribeCrosshairMove(p=>setHover(typeof p.time==="number"?latest.current.find(b=>b[0]===Number(p.time)*1000)??null:null));
      observer=new ResizeObserver(()=>{if(el.clientWidth&&el.clientHeight)chart?.resize(el.clientWidth,el.clientHeight);});observer.observe(el);
    }catch(e){setError(e instanceof Error?e.message:String(e));}
    return()=>{observer?.disconnect();chart?.remove();chartRef.current=null;seriesRef.current=null;overlayRef.current=null;previous.current=[];};
  },[frame]);
  useEffect(()=>{
    const chart=chartRef.current,series=seriesRef.current;if(!chart||!series)return;
    try{
      const old=previous.current,range=chart.timeScale().getVisibleLogicalRange();
      const precision=Math.min(12,Math.max(2,...bars.flatMap(b=>b.slice(1).map(p=>{const [mantissa,exponent]=String(p).toLowerCase().split("e");return Math.max(0,(mantissa.split(".")[1]?.length??0)-Number(exponent??0));}))));
      series.applyOptions({priceFormat:{type:"price",precision,minMove:10**(-precision)}});
      series.setData(bars.map(([t,open,high,low,close])=>({time:utc(t),open,high,low,close})));
      if(!old.length&&bars.length)showRange(chart,bars.length,srWindow(frame));
      else if(range&&old.length&&bars.length){
        const shift=old.findIndex(b=>b[0]===bars[0][0]);
        if(shift>=0){const delta=range.to>=old.length-1?bars.length-old.length:-shift;chart.timeScale().setVisibleLogicalRange({from:range.from+delta,to:range.to+delta});}
      }
      previous.current=bars;
      setError("");
    }catch(e){setError(e instanceof Error?e.message:String(e));}
  },[bars,frame]);
  useEffect(()=>{
    overlayRef.current?.refresh();
  },[zones,show,frame,bars,heatBands,showContext]);
  useEffect(()=>{
    const series=seriesRef.current;
    if(!series||!position||frame!=="1h"||!bars.length)return;
    if(review&&!focus)return;
    if(review&&focus){
      if(!focused.current){
        chartRef.current?.timeScale().setVisibleLogicalRange({from:focus.from,to:focus.to});
        focused.current=true;
      }
      series.applyOptions({priceLineVisible:false,lastValueVisible:false,autoscaleInfoProvider:(original:()=>AutoscaleInfo|null)=>{
        const info=original();
        if(info?.priceRange){
          info.priceRange.minValue=Math.min(info.priceRange.minValue,review.stop,review.target,review.zone.low);
          info.priceRange.maxValue=Math.max(info.priceRange.maxValue,review.stop,review.target,review.zone.high);
        }
        return info;
      }});
    }
    const level=(price:number,color:string,title:string)=>series.createPriceLine({price,color,title,lineWidth:1,lineStyle:2,axisLabelVisible:true});
    const lines=[level(position.entry,"#60a5fa","ENTRY"),level(position.stop,"#ef5350","SL"),level(position.target,"#26a69a","TP")];
    const long=position.side==="LONG";
    const time=position.time-3600000;
    if(bars.some(b=>b[0]===time)){
      const markers:Parameters<typeof series.setMarkers>[0]=[{time:utc(time),position:long?"belowBar":"aboveBar",shape:long?"arrowUp":"arrowDown",color:review?"#60a5fa":long?"#26a69a":"#ef5350",text:position.side}];
      if(review?.ended&&focus)markers.push({time:utc(bars[focus.exit][0]),position:long?"aboveBar":"belowBar",shape:"circle",color:review.reason==="TP"?"#26a69a":"#ef5350",text:review.reason+" "+num(review.exit)});
      series.setMarkers(markers);
    }
    return ()=>{
      if(seriesRef.current===series){
        lines.forEach(line=>series.removePriceLine(line));
        series.setMarkers([]);
      }
    };
  },[position,frame,bars,review]);
  const current=hover??bars[bars.length-1];
  const reset=(count:number)=>{if(chartRef.current)showRange(chartRef.current,bars.length,count);chartRef.current?.priceScale("right").applyOptions({autoScale:true});};
  return <div className="tl-pro sr-pro">
    {error&&<p className="tl-pro-error" role="alert">خطای نمودار: {error}</p>}
    <div className="tl-pro-top"><strong dir="ltr">{symbol} · {frame.toUpperCase()}</strong><span className="tl-pro-ohlc" dir="ltr">{current&&["O","H","L","C"].map((k,i)=><span key={k}>{k} {num(current[i+1])}</span>)}</span><label>ارتفاع <input type="range" min="300" max="800" step="20" value={height} onChange={e=>setHeight(Number(e.target.value))}/></label></div>
    {supported&&<div className="sr-heat-controls">
      <label><input type="checkbox" checked={showHeat} onChange={e=>setShowHeat(e.target.checked)}/> نمایش Heatmap</label>
      <span>Opacity 50% · Binance + Bybit · 24h</span>
      {showHeat&&<><span className="sr-heat-legend" aria-label="شدت نسبی لیکوییدیشن ثبت‌شده"><i/> کم ← زیاد</span>
      <span role="status">{heatError?"خطای دریافت هیت‌مپ":!currentHeat?"در انتظار داده":currentHeat.event_count===0?"در ۲۴ ساعت اخیر رویداد ثبت‌شده موجود نیست":`${currentHeat.event_count} رویداد · Binance ${currentHeat.sources.binance?.event_count??0} / Bybit ${currentHeat.sources.bybit?.event_count??0}`}</span>
      <small>لیکوییدیشن‌های ثبت‌شده گذشته؛ تخمین پوزیشن باز نیست. پوشش منابع ممکن است ناقص باشد.</small></>}
    </div>}
    {!review&&!supported&&symbol&&<div className="sr-heat-controls"><small>هیت‌مپ فعلاً فقط برای BTCUSDT داده دارد.</small></div>}
    {review&&bars.length>0&&!focus&&<p className="sr-error">کندل ورود یا خروج در تاریخچهٔ موجود نیست.</p>}
    <div className="sr-chart-wrap" dir="ltr"><div className="tl-pro-chart sr-chart-host" ref={host} style={{height}} aria-label="TradingView Lightweight Charts"/>{!bars.length&&<div className="sr-chart-empty">در انتظار کندل معتبر</div>}</div>
    <div className="tl-pro-bottom"><div>{(frame==="1d"?[5,14,30,90,180]:[1,3,5,14,30,90]).map(days=><button type="button" key={days} disabled={!bars.length} onClick={()=>reset(srWindow(frame,days))}>{days}D</button>)}<button type="button" onClick={()=>reset(bars.length)}>All</button></div><label><input type="checkbox" checked={show} onChange={e=>setShow(e.target.checked)}/> نمایش نواحی</label>{frame==="1h"&&zones.some(z=>z.display_scope==="context")&&<label title="فقط در صورت قرار گرفتن در بازه قیمت کندل‌های قابل مشاهده"><input type="checkbox" checked={showContext} disabled={!show} onChange={e=>setShowContext(e.target.checked)}/> نواحی دور</label>}<a href="https://www.tradingview.com/" target="_blank" rel="noreferrer">TradingView Lightweight Charts</a></div>
  </div>;
}
