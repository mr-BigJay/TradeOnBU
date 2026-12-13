import { useEffect, useRef, useState } from "react";
import { createChart, ColorType, CrosshairMode, LineStyle, type IChartApi, type ISeriesApi, type ISeriesPrimitive, type ISeriesPrimitivePaneRenderer, type Time, type UTCTimestamp, type IPriceLine } from "lightweight-charts";
import { referenceTrend, cleanTrends, type Bar, type Point, type Pair, type ChartReport, CHART_HISTORY_BARS, DEFAULT_CHART_BARS, chartVisibleRange, validLine, project, lineSamples, measurement, snapPrice, displayedBreakouts, structuralHistory, allStructures, structureKey } from "./trendlineChartModel";

type Mode = "cursor"|"measure"|"trend"|"horizontal"|"vertical";
type Drawing = {mode:"trend"|"horizontal"|"vertical";a:Point;b:Point};
type XY = {x:number;y:number};
const utc=(ms:number)=>Math.floor(ms/1000) as UTCTimestamp;
const fmt=(n:number)=>n.toLocaleString("en-US",{maximumSignificantDigits:8});
const date=(t:number)=>new Date(t).toLocaleString("fa-IR",{timeZone:"Asia/Tehran",month:"short",day:"numeric",hour:"2-digit",minute:"2-digit"});
const signed=(n:number)=>(n>0?"+":"")+fmt(n);
const tools: {mode:Mode;icon:string;label:string}[]=[
  {mode:"cursor",icon:"cross",label:"نشانگر"},
  {mode:"trend",icon:"trend",label:"رسم ترندلاین"},
  {mode:"horizontal",icon:"horizontal",label:"خط افقی"},
  {mode:"vertical",icon:"vertical",label:"خط عمودی"},
  {mode:"measure",icon:"ruler",label:"اندازه‌گیری"}
];
function Icon({name}:{name:string}){
  const paths:Record<string,string>={cross:"M12 2v20M2 12h20",trend:"M4 19 20 5M3 19h2M19 5h2",horizontal:"M3 12h18",vertical:"M12 3v18",ruler:"m3 16 13-13 5 5L8 21zM8 11l3 3m1-7 3 3",magnet:"M4 13V5h6v8a2 2 0 0 0 4 0V5h6v8a8 8 0 0 1-16 0M4 9h6m4 0h6",trash:"M4 6h16M9 6V3h6v3M6 6l1 15h10l1-15M10 10v7m4-7v7",reset:"M4 11a8 8 0 1 1 3 7M4 4v7h7",eye:"M2 12s4-7 10-7 10 7 10 7-4 7-10 7-10-7-10-7zM12 9a3 3 0 1 0 0 6 3 3 0 0 0 0-6"};
  return <svg viewBox="0 0 24 24" width="19" height="19" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d={paths[name]??paths.cross}/></svg>;
}
function loadDrawings(symbol:string):Drawing[]{
  try {
    const value=JSON.parse(localStorage.getItem("tradeonbu:tl-draw:"+symbol)??"[]");
    return Array.isArray(value)?value.filter((d:Drawing)=>["trend","horizontal","vertical"].includes(d?.mode)&&[d.a,d.b].every(p=>p&&Number.isFinite(p.time)&&Number.isFinite(p.price))).slice(-50):[];
  }catch{return [];}
}
type OverlayState={report:ChartReport;drawings:Drawing[];start:Point|null;finish:Point|null;mode:Mode;structureId:string;showStructure:boolean;showBroken:boolean;showZones:boolean};
function makeOverlay(chart:IChartApi,series:ISeriesApi<"Candlestick">,get:()=>OverlayState){
  let redraw=()=>{};
  const point=(p:Point):XY|null=>{
    const x=chart.timeScale().timeToCoordinate(utc(p.time)),y=series.priceToCoordinate(p.price);
    return x==null||y==null?null:{x,y};
  };
  const renderer:ISeriesPrimitivePaneRenderer={
    draw(target){
      target.useMediaCoordinateSpace(({context:ctx,mediaSize:size})=>{
        const state=get(),r=state.report,bars=r.candles??[];
        if(!bars.length)return;
        const path=(pts:XY[],color:string,dash:number[]=[],width=1.5)=>{
          if(pts.length<2)return;
          ctx.beginPath();ctx.setLineDash(dash);ctx.strokeStyle=color;ctx.lineWidth=width;
          pts.forEach((p,i)=>i?ctx.lineTo(p.x,p.y):ctx.moveTo(p.x,p.y));ctx.stroke();ctx.setLineDash([]);
        };
        const dot=(p:XY,color:string)=>{
          ctx.beginPath();ctx.fillStyle=color;ctx.arc(p.x,p.y,3.5,0,Math.PI*2);ctx.fill();
          ctx.strokeStyle="#131722";ctx.lineWidth=1;ctx.stroke();
        };
        const label=(p:XY,text:string,color:string)=>{
          if(p.x<0||p.x>size.width||p.y<0||p.y>size.height)return;
          ctx.font="11px sans-serif";ctx.textAlign="left";
          const w=ctx.measureText(text).width+8,x=Math.max(0,Math.min(p.x+5,size.width-w)),y=Math.max(15,p.y-6);
          ctx.fillStyle="#131722e8";ctx.fillRect(x,y-13,w,16);ctx.fillStyle=color;ctx.fillText(text,x+4,y-1);
        };
        const line=(l:Pair[],w:number,col:string,dash:number[]=[],end=Infinity)=>{
          const samples=lineSamples(bars,l,end);
          const center=samples.map(point).filter((p):p is XY=>p!==null);
          if(w>0){
            const hi=samples.map(p=>point({...p,price:p.price+w})).filter((p):p is XY=>p!==null);
            const lo=samples.map(p=>point({...p,price:p.price-w})).filter((p):p is XY=>p!==null);
            if(hi.length>1&&lo.length>1){
              ctx.beginPath();[...hi,...lo.slice().reverse()].forEach((p,i)=>i?ctx.lineTo(p.x,p.y):ctx.moveTo(p.x,p.y));ctx.closePath();
              ctx.fillStyle=col+"22";ctx.fill();
            }
          }
          path(center,col,dash);
        };
        ctx.save();
        if(state.showZones&&!state.showStructure&&!state.showBroken){
          for(const z of cleanTrends(r)){
            if(!z||!validLine(z.line))continue;
            const col=z.kind==="HIGH"?"#a78bfa":"#2dd4bf";
            for(const other of (z.alternatives??[]).slice(0,1)){
              if(!validLine(other.line))continue;
              ctx.save();
              ctx.globalAlpha *= 0.5;
              line(other.line,other.half_width,col,[3,5]);
              for(const c of other.clusters){
                const p=point({time:c.last,price:project(other.line,c.last)});if(p)dot(p,col);
              }
              const last=bars[bars.length-1];
              const p=last&&point({time:last[0],price:project(other.line,last[0])});
              if(p)label(p,"Secondary · "+other.score,col);
              ctx.restore();
            }
            line(z.line,z.half_width,col,z.confirmed?[]:[4,4]);
            for(const [time,price] of z.line){const p=point({time,price});if(p)dot(p,col);}
            for(const c of z.clusters){
              const p=point({time:c.last,price:project(z.line,c.last)});if(p)dot(p,col);
            }
          }
        }
        if(state.showZones&&state.showStructure){
          for(const e of structuralHistory(r,state.structureId).slice(0,1)){
            const z=e.zone,col=z.kind==="HIGH"?"#a78bfa":"#2dd4bf";
            ctx.save();
            ctx.globalAlpha*=.7;
            line(z.line,z.half_width,col,[7,5],e.time);
            ctx.save();
            ctx.globalAlpha*=.4;
            const extension=lineSamples(bars,z.line,e.retest??e.time).filter(s=>s.time>=e.time)
              .map(point).filter((p):p is XY=>p!==null);
            path(extension,col,[3,5]);
            ctx.restore();
            for(const c of z.clusters){
              const p=point({time:c.last,price:project(z.line,c.last)});if(p)dot(p,col);
            }
            const t=e.retest??e.time;
            const p=point({time:t,price:project(z.line,t)});
            if(p){dot(p,col);label(p,(e.retest?"Retest":"Broken")+" · "+z.clusters.length,col);}
            ctx.restore();
          }
        }
        const ref=referenceTrend(r);
        if(state.showZones&&!state.showBroken&&!state.showStructure&&ref)
          line(ref.line,0,"#f7bb60",[4,4],ref.end);
        const selected=ref?.line;
        if(state.showZones&&state.showBroken&&validLine(selected))line(selected,0,"#f7bb60",[4,4]);
        const probe=r.breakout_probe;
        if(probe&&validLine(probe.zone.line)){
          const b=bars.find(c=>c[0]===probe.first_close);
          if(b){const p=point({time:b[0],price:b[4]});if(p){dot(p,"#f7bb60");label(p,"1/2 close","#f7bb60");}}
        }
        if(state.showZones&&state.showBroken){
          const history=displayedBreakouts(r);
          if(r.setup?.broken&&r.setup.zone&&!history.some(e=>e.time===r.setup!.broken)){
            history.push({time:r.setup.broken,first_close:r.setup.broken,side:r.setup.side??"LONG",zone:r.setup.zone});
          }
          for(const e of history.sort((a,b)=>b.time-a.time).slice(0,1)){
            if(!validLine(e.zone.line))continue;
            if(!validLine(selected))line(e.zone.line,e.zone.half_width,"#f59e0b",[5,4]);
            const first=bars.find(c=>c[0]===e.first_close);
            if(first&&e.first_close!==e.time){const p=point({time:first[0],price:first[4]});if(p)dot(p,"#f59e0b");}
            const b=bars.find(c=>c[0]===e.time);
            if(b){const p=point({time:b[0],price:b[4]});if(p){dot(p,"#f59e0b");label(p,e.side+" breakout","#f59e0b");}}
          }
        }
        const draw=(d:Drawing)=>{
          const a=point(d.a),b=point(d.b);
          if(d.mode==="horizontal"&&a){path([{x:0,y:a.y},{x:size.width,y:a.y}],"#60a5fa");}
          else if(d.mode==="vertical"&&a){path([{x:a.x,y:0},{x:a.x,y:size.height}],"#60a5fa");}
          else if(a&&b){path([a,b],"#60a5fa");dot(a,"#60a5fa");dot(b,"#60a5fa");}
        };
        state.drawings.forEach(draw);
        if(state.start){
          const a=point(state.start),b=state.finish?point(state.finish):null;
          if(a)dot(a,"#f3c76d");
          if(a&&b&&state.finish){
            if(state.mode==="measure"){
              ctx.fillStyle="#f3c76d22";ctx.fillRect(Math.min(a.x,b.x),Math.min(a.y,b.y),Math.abs(b.x-a.x),Math.abs(b.y-a.y));
              path([a,b],"#f3c76d",[4,3]);dot(b,"#f3c76d");
              const m=measurement(bars,state.start,state.finish);
              if(m)label({x:(a.x+b.x)/2,y:(a.y+b.y)/2},signed(m.pct)+"% · "+m.bars+" bars","#f3c76d");
            }else if(state.mode==="trend")draw({mode:"trend",a:state.start,b:state.finish});
          }
        }
        ctx.restore();
      });
    }
  };
  const views=[{renderer:()=>renderer}];
  const primitive:ISeriesPrimitive<Time>={paneViews:()=>views,attached:p=>{redraw=p.requestUpdate;},detached:()=>{redraw=()=>{};}};
  return {primitive,refresh:()=>redraw()};
}

export function TrendlineProChart({symbol,report}:{symbol:string;report:ChartReport}){
  const host=useRef<HTMLDivElement>(null),chartRef=useRef<IChartApi|null>(null),seriesRef=useRef<ISeriesApi<"Candlestick">|null>(null);
  const overlayRef=useRef<ReturnType<typeof makeOverlay>|null>(null),prices=useRef<IPriceLine[]>([]);
  const latest=useRef(report),previousBars=useRef<Bar[]>([]);
  // Keep the requested range across asynchronous backfill and resize. Manual
  // navigation opts out of this policy until another range button is selected.
  const requestedRange=useRef<number|"all"|"manual">(DEFAULT_CHART_BARS);
  const [visibleCount,setVisibleCount]=useState(0);
  const updateVisibleCount=()=>{
    const scale=chartRef.current?.timeScale(),n=previousBars.current.length;
    const r=scale?.getVisibleLogicalRange();
    const count=r&&n?Math.max(0,Math.min(n-1,Math.floor(r.to))-Math.max(0,Math.ceil(r.from))+1):0;
    setVisibleCount(count);
  };
  const applyRequestedRange=()=>{
    const scale=chartRef.current?.timeScale(),n=previousBars.current.length,requested=requestedRange.current;
    if(!scale||!n||requested==="manual")return;
    const range=chartVisibleRange(previousBars.current,requested);
    if(range)scale.setVisibleLogicalRange(range);
    updateVisibleCount();
  };
  const selectRange=(range:number|"all")=>{requestedRange.current=range;applyRequestedRange();};
  const [mode,setMode]=useState<Mode>("cursor"),[snap,setSnap]=useState(true),[height,setHeight]=useState(440);
  const [drawings,setDrawings]=useState<Drawing[]>(()=>loadDrawings(symbol));
  const [start,setStart]=useState<Point|null>(null),[end,setEnd]=useState<Point|null>(null),[hover,setHover]=useState<Point|null>(null);
  const [structureId,setStructureId]=useState("");
  const [showStructure,setShowStructure]=useState(false);
  const [showBroken,setShowBroken]=useState(false),[showZones,setShowZones]=useState(true),[ohlc,setOhlc]=useState<Bar|null>(null),[error,setError]=useState("");
  const inputRef=useRef({mode,snap,start,end});
  const overlayState=useRef<OverlayState>({report,drawings,start,finish:end??hover,mode,structureId,showStructure,showBroken,showZones});
  latest.current=report;inputRef.current={mode,snap,start,end};
  overlayState.current={report,drawings,start,finish:end??hover,mode,structureId,showStructure,showBroken,showZones};
  const bars=report.candles??[];
  const result=mode==="measure"&&start&&(end??hover)?measurement(bars,start,(end??hover)!):null;
  useEffect(()=>{
    try{localStorage.setItem("tradeonbu:tl-draw:"+symbol,JSON.stringify(drawings));}catch{/* optional local storage */}
  },[drawings,symbol]);
  useEffect(()=>{
    const el=host.current;if(!el)return;
    let chart:IChartApi|undefined,obs:ResizeObserver|undefined,removePointerListeners:(()=>void)|undefined;
    try{
      chart=createChart(el,{width:Math.max(180,el.clientWidth),height:el.clientHeight,
        layout:{background:{type:ColorType.Solid,color:"#131722"},textColor:"#a1b1c8",attributionLogo:true},
        grid:{vertLines:{color:"#242936"},horzLines:{color:"#242936"}},
        crosshair:{mode:CrosshairMode.Normal},
        rightPriceScale:{borderColor:"#303846",scaleMargins:{top:.08,bottom:.08}},
        timeScale:{borderColor:"#303846",timeVisible:true,secondsVisible:false,rightOffset:5,minBarSpacing:.05,lockVisibleTimeRangeOnResize:true},
        localization:{locale:"en-US",timeFormatter:(t:Time)=>typeof t==="number"?date(t*1000):String(t)},
        handleScroll:true,handleScale:true});
      const series=chart.addCandlestickSeries({upColor:"#26a69a",downColor:"#ef5350",borderVisible:false,wickUpColor:"#26a69a",wickDownColor:"#ef5350"});
      chartRef.current=chart;seriesRef.current=series;
      chart.timeScale().subscribeVisibleLogicalRangeChange(updateVisibleCount);
      const overlay=makeOverlay(chart,series,()=>overlayState.current);overlayRef.current=overlay;series.attachPrimitive(overlay.primitive);
      const pick=(p:{point?:{x:number;y:number};time?:Time}):Point|null=>{
        if(!p.point||typeof p.time!=="number")return null;
        const bar=latest.current.candles?.find(b=>b[0]===Number(p.time)*1000);
        const price=series.coordinateToPrice(p.point.y);
        return !bar||price===null?null:{time:bar[0],price:inputRef.current.snap?snapPrice(bar,price):price};
      };
      chart.subscribeCrosshairMove(p=>{
        const b=typeof p.time==="number"?latest.current.candles?.find(b=>b[0]===Number(p.time)*1000):undefined;
        setOhlc(b??null);
        const s=inputRef.current;
        if(s.start&&!s.end&&(s.mode==="measure"||s.mode==="trend"))setHover(pick(p));
      });
      // Native pointer clicks avoid the chart engine's double-click coalescing.
      // Keep scroll/drag/axis gestures native; select only stationary pane taps.
      let down:{id:number;x:number;y:number}|null=null;
      const onDown=(e:PointerEvent)=>{
        down=e.isPrimary&&e.button===0?{id:e.pointerId,x:e.clientX,y:e.clientY}:null;
      };
      const onUp=(e:PointerEvent)=>{
        const d=down;down=null;
        if(!d||d.id!==e.pointerId||Math.hypot(e.clientX-d.x,e.clientY-d.y)>5)return;
        const s=inputRef.current;if(s.mode==="cursor"||!chart)return;
        const rect=el.getBoundingClientRect(),x=e.clientX-rect.left,y=e.clientY-rect.top;
        const scale=chart.timeScale();
        if(x<0||x>=scale.width()||y<0||y>=el.clientHeight-scale.height())return;
        const t=scale.coordinateToTime(x);
        const a=pick({point:{x,y},time:t??undefined});if(!a)return;
        if(s.mode==="horizontal"||s.mode==="vertical"){
          setDrawings(d=>[...d,{mode:s.mode as "horizontal"|"vertical",a,b:a}].slice(-50));return;
        }
        if(!s.start||s.end){
          inputRef.current={...s,start:a,end:null};setStart(a);setEnd(null);setHover(a);
        }else if(s.mode==="trend"){
          const first=s.start;inputRef.current={...s,start:null,end:null};
          setDrawings(d=>[...d,{mode:"trend" as const,a:first,b:a}].slice(-50));setStart(null);setHover(null);
        }else{
          inputRef.current={...s,end:a};setEnd(a);setHover(null);
        }
      };
      const cancel=()=>{down=null;};
      const manualWheel=()=>{requestedRange.current="manual";};
      const manualDrag=(e:PointerEvent)=>{
        if(down&&down.id===e.pointerId&&Math.hypot(e.clientX-down.x,e.clientY-down.y)>5)requestedRange.current="manual";
      };
      el.addEventListener("pointerdown",onDown,true);
      el.addEventListener("pointerup",onUp,true);
      el.addEventListener("pointercancel",cancel,true);
      el.addEventListener("wheel",manualWheel,{passive:true,capture:true});
      el.addEventListener("pointermove",manualDrag,true);
      removePointerListeners=()=>{
        el.removeEventListener("pointerdown",onDown,true);
        el.removeEventListener("pointerup",onUp,true);
        el.removeEventListener("pointercancel",cancel,true);
        el.removeEventListener("wheel",manualWheel,true);
        el.removeEventListener("pointermove",manualDrag,true);
      };
      obs=new ResizeObserver(()=>{if(el.clientWidth&&el.clientHeight){chart?.resize(el.clientWidth,el.clientHeight);applyRequestedRange();updateVisibleCount();}});
      obs.observe(el);
    }catch(e){setError(e instanceof Error?e.message:String(e));}
    return()=>{removePointerListeners?.();obs?.disconnect();chart?.timeScale().unsubscribeVisibleLogicalRangeChange(updateVisibleCount);chart?.remove();chartRef.current=null;seriesRef.current=null;overlayRef.current=null;prices.current=[];previousBars.current=[];};
  },[]);
  useEffect(()=>{
    const chart=chartRef.current,series=seriesRef.current;if(!chart||!series)return;
    const data=report.candles??[],old=previousBars.current,range=chart.timeScale().getVisibleLogicalRange();
    try{
      const precision=Math.min(10,Math.max(2,...data.flatMap(b=>b.slice(1).map(p=>{const str=String(p);return str.includes("e-")?Number(str.split("e-")[1])+(str.split("e-")[0].split(".")[1]?.length??0):(str.split(".")[1]?.length??0);}))));
      series.applyOptions({priceFormat:{type:"price",precision,minMove:10**(-precision)}});
      series.setData(data.map(([t,open,high,low,close])=>({time:utc(t),open,high,low,close})));
      previousBars.current=data;
      if(requestedRange.current!=="manual")applyRequestedRange();
      else if(range&&old.length&&data.length){
        // Translate indices by matching timestamps, rather than assuming
        // changes in array length are all newer candles.
        const newFirst=data.findIndex(b=>b[0]===old[0][0]);
        const oldFirst=old.findIndex(b=>b[0]===data[0][0]);
        const shift=newFirst>=0?newFirst:oldFirst>=0?-oldFirst:null;
        if(shift!==null){
          const oldLastInNew=data.findIndex(b=>b[0]===old[old.length-1][0]);
          const follow=range.to>=old.length-1;
          const delta=follow&&oldLastInNew>=0?data.length-old.length:shift;
          chart.timeScale().setVisibleLogicalRange({from:range.from+delta,to:range.to+delta});
        }
      }
      updateVisibleCount();
      prices.current.forEach(p=>series.removePriceLine(p));prices.current=[];
      const p=report.position;
      const levels=p?[[p.entry,"ENTRY","#60a5fa"],[p.stop,"SL","#ef5350"],[p.target,"TP","#26a69a"]] as const:[];
      for(const [price,title,color] of levels)prices.current.push(series.createPriceLine({price,title,color,lineWidth:1,lineStyle:LineStyle.Dashed,axisLabelVisible:true}));
      const trigger=report.setup?.peak??report.setup?.trough;
      if(trigger!=null)prices.current.push(series.createPriceLine({price:trigger,title:"TRIGGER",color:"#f7bb60",lineWidth:1,lineStyle:LineStyle.Dashed,axisLabelVisible:true}));
      const marker=p ? Math.floor((p.opened-(p.engine===8?1:0))/3600000)*3600000 : 0;
      if(p&&data.some(b=>b[0]===marker))series.setMarkers([{time:utc(marker),position:p.side==="SHORT"?"aboveBar":"belowBar",shape:p.side==="SHORT"?"arrowDown":"arrowUp",color:p.side==="SHORT"?"#ef5350":"#26a69a",text:p.side??"LONG"}]);else series.setMarkers([]);
      overlayRef.current?.refresh();
    }catch(e){setError(e instanceof Error?e.message:String(e));}
  },[report]);
  useEffect(()=>{overlayRef.current?.refresh();},[drawings,start,end,hover,mode,structureId,showStructure,showBroken,showZones]);
  const choose=(m:Mode)=>{inputRef.current={...inputRef.current,mode:m,start:null,end:null};setMode(m);setStart(null);setEnd(null);setHover(null);};
  const reset=()=>{selectRange(DEFAULT_CHART_BARS);chartRef.current?.priceScale("right").applyOptions({autoScale:true});choose("cursor");};
  const current=ohlc??bars[bars.length-1];
  return <div className="tl-pro">
    {error&&<p className="tl-pro-error" role="alert">خطای چارت حرفه‌ای: {error} — از چارت کلاسیک استفاده کنید.</p>}
    <div className="tl-pro-top"><strong dir="ltr">{symbol} · 1H</strong>
      <span className="tl-pro-history-count" data-loaded-bars={bars.length} data-visible-bars={visibleCount}>نمایش {visibleCount} از {bars.length} کندل</span>
      <span className="tl-pro-ohlc" dir="ltr">{current&&["O","H","L","C"].map((k,i)=><span key={k}>{k} {fmt(current[i+1])} </span>)}</span>
      <label>ارتفاع <input type="range" min="280" max="800" step="20" value={height} onChange={e=>setHeight(Number(e.target.value))}/></label>
    </div>
    <div className="tl-pro-body" dir="ltr">
      <div className="tl-pro-toolbar" aria-label="ابزارهای نمودار">
        {tools.map(t=><button type="button" key={t.mode} title={t.label} aria-label={t.label} aria-pressed={mode===t.mode} onClick={()=>choose(t.mode)}><Icon name={t.icon}/></button>)}
        <i/>
        <button type="button" title="چسبش OHLC" aria-label="چسبش OHLC" aria-pressed={snap} onClick={()=>setSnap(!snap)}><Icon name="magnet"/></button>
        <button type="button" title="نمایش نواحی ربات" aria-label="نمایش نواحی ربات" aria-pressed={showZones} onClick={()=>setShowZones(!showZones)}><Icon name="eye"/></button>
        <button type="button" title="پاک کردن خطوط دستی و اندازه‌گیری" aria-label="پاک کردن خطوط دستی و اندازه‌گیری" onClick={()=>{setDrawings([]);choose("cursor");}}><Icon name="trash"/></button>
        <button type="button" title="بازنشانی زوم" aria-label="بازنشانی زوم" onClick={reset}><Icon name="reset"/></button>
      </div>
      <div className="tl-pro-chart" ref={host} style={{height,cursor:mode==="cursor"?"default":"crosshair"}}/>
    </div>
    <div className="tl-pro-bottom">
      <div>{[24,72,DEFAULT_CHART_BARS,168,336,720,CHART_HISTORY_BARS].map((n,i)=><button type="button" key={n} disabled={!bars.length} onClick={()=>selectRange(n)}>{["1D","3D","5D","7D","14D","30D","90D"][i]}</button>)}<button type="button" onClick={()=>selectRange("all")}>All</button></div>
      <label title="شکست ساختاری با حداقل سه برخورد مستقل، حتی بدون ورود"><input type="checkbox" checked={showStructure} disabled={!showZones} onChange={e=>{setShowStructure(e.target.checked);setShowBroken(false);}}/> ساختار شکسته · ۱۴ روز</label>
      {showStructure&&showZones&&<select aria-label="انتخاب ساختار شکسته" style={{maxWidth:"100%",background:"#131722",color:"#cbd5e1"}} value={structureId}
        onChange={e=>{setStructureId(e.target.value);if(e.target.value)selectRange(336);}}>
        <option value="">انتخاب خودکار</option>
        {allStructures(report).map(e=><option key={structureKey(e)} value={structureKey(e)}>
          {e.zone.kind==="HIGH"?"مقاومت":"حمایت"} · {date(e.time)} · {fmt(e.zone.line[0][1])} / {fmt(e.zone.line[1][1])} · {e.zone.clusters.length} برخورد {e.historical?"· بازسازی":""}
        </option>)}
      </select>}
      <label><input type="checkbox" checked={showBroken} onChange={e=>{setShowBroken(e.target.checked);setShowStructure(false);}}/> خط معامله یا آخرین شکست</label>
      <a href="https://www.tradingview.com/" target="_blank" rel="noreferrer">TradingView Lightweight Charts</a>
    </div>
    {mode!=="cursor"&&<p className="tl-measure-hint" data-selection={end?"complete":start?"started":"idle"}>{mode==="horizontal"||mode==="vertical"?"یک نقطه روی چارت انتخاب کنید.":start&&!end?"نقطه دوم را انتخاب کنید.":"نقطه اول را انتخاب کنید."}</p>}
    {result&&start&&(end??hover)&&<div className="tl-measure-result">
      <span>قیمت A <b dir="ltr">{fmt(start.price)}</b><small>{date(start.time)}</small></span><span>قیمت B <b dir="ltr">{fmt((end??hover)!.price)}</b><small>{date((end??hover)!.time)}</small></span>
      <span>اختلاف قیمت <b dir="ltr">{signed(result.delta)} USDT</b></span><span>درصد <b dir="ltr">{signed(result.pct)}%</b></span>
      <span>فاصله کندلی <b>{result.bars}</b></span><span>زمان سپری‌شده <b>{fmt(result.hours)} ساعت</b></span>
    </div>}
    <p className="tl-pro-note">کندل‌ها و نواحی از ربات · {bars.length} کندل · ابزارهای دستی فقط در مرورگر ذخیره می‌شوند.</p>
  </div>;
}
