import { useEffect, useId, useMemo, useRef, useState, type PointerEvent, type CSSProperties } from "react";
import { apiFetch } from "./api";
import { TrendlineProChart } from "./TrendlineProChart";
import { TrendlineTradeHistory } from "./TrendlineTradeHistory";
import { TrendlineGlobalJournal } from "./TrendlineGlobalJournal";
import { trendLayers, mergeChartCandles, CHART_HISTORY_BARS, type ChartReport } from "./trendlineChartModel";
import "./trendline.css";

type Pair = [number, number];
type Bar = [number, number, number, number, number];
type Zone = {line:Pair[];half_width:number;atr:number;angle:number;span:number;score:number;kind:"HIGH"|"LOW";confirmed:boolean;clusters:{first:number;last:number;raw:number;reaction_atr:number}[];last_touch:number;detector_version?:number;role?:"PRIMARY"|"SECONDARY"|"INTERNAL";origin_radius?:number;second_radius?:number;lifespan?:number;alternatives?:Zone[]};
type Side = "LONG"|"SHORT";
type Trade = {model?:string;engine?:number;anchor?:number;side?:Side;opened:number; entry:number; stop:number; target:number; exit?:number; net?:number; line?:Pair[];zone?:Zone};
const stages = {open:"پوزیشن باز", armed:"در انتظار شکست پیوت", pullback:"در انتظار تأیید ۱۵ دقیقه‌ای", line:"ناحیه ساختاری فعال", scanning:"در جست‌وجوی خط", unavailable:"داده در دسترس نیست"};
type Market = {side?:Side|null;symbol:string;group:string;stage:keyof typeof stages;mark:number|null;series:number[]};
type Report = ChartReport & {margin?:number;leverage?:number;entry_engine?:number;detector_version?:number;entry_cancel?:{time:number;reason:string};ready:boolean;checked?:number;markets?:Market[];account?:{equity:number;balance:number;reserved:number;free:number;positions:number};candles?:Bar[];position?:Trade;closed?:Trade[];lines?:{HIGH?:Pair[];LOW?:Pair[]};zones?:{HIGH?:Zone|null;LOW?:Zone|null};history_bars?:number;setup?:{expires?:number;side?:Side;line:Pair[];peak?:number;trough?:number;zone?:Zone};cursor?:number};
const direction=(s:Side|undefined|null)=>s?<strong dir="ltr" style={{color:s==="SHORT"?"#f0788f":"#45ddba"}}>{s}</strong>:null;
const num=(n:number|undefined|null)=> n==null?"—":n.toLocaleString("en-US",{maximumSignificantDigits:7});
const stamp=(ms:number)=>new Date(ms).toLocaleString("fa-IR",{timeZone:"Asia/Tehran",month:"short",day:"numeric",hour:"2-digit",minute:"2-digit"});
const kinds = {all:"همه",crypto:"ارز دیجیتال",stocks:"سهام و ETF"};
function Spark({values}:{values:number[]}) {
  if(values.length<2)return <span>—</span>;
  const min=Math.min(...values), span=Math.max(...values)-min;
  const pts=values.map((p,i)=>[i*76/(values.length-1),22-(span?(p-min)/span:0.5)*18].join(",")).join(" ");
  return <svg viewBox="0 0 78 26" width="72" aria-label="روند کلوزهای اخیر"><polyline points={pts} fill="none" stroke={values[values.length-1]>=values[0]?"#45ddba":"#fa8294"} strokeWidth="1.7"/></svg>;
}
type MeasurePoint = {time:number;price:number};
function CandleChart({report}:{report:Report}){
  const bars=report.candles??[];
  const host=useRef<HTMLDivElement>(null), svg=useRef<SVGSVGElement>(null);
  const clipId=useId();
  const [width,setWidth]=useState(560),[height,setHeight]=useState(340);
  const [count,setCount]=useState(120),[back,setBack]=useState(0);
  const [measuring,setMeasuring]=useState(false),[snap,setSnap]=useState(true);
  const [startPoint,setStartPoint]=useState<MeasurePoint|null>(null),[endPoint,setEndPoint]=useState<MeasurePoint|null>(null),[hover,setHover]=useState<MeasurePoint|null>(null);
  useEffect(()=>{
    const el=host.current;if(!el)return;
    const obs=new ResizeObserver(([entry])=>setWidth(Math.max(220,Math.floor(entry.contentRect.width))));
    obs.observe(el);return ()=>obs.disconnect();
  },[]);
  const n=bars.length,shown=Math.min(n,Math.max(1,count)),maxBack=Math.max(0,n-shown),offset=Math.min(back,maxBack);
  const base=n-shown-offset,visible=bars.slice(base,base+shown);
  const zoom=(factor:number)=>{setCount(Math.min(n,Math.max(Math.min(20,n),Math.round(shown*factor))));};
  const reset=()=>{setCount(Math.min(n||120,120));setBack(0);setHeight(340);setStartPoint(null);setEndPoint(null);setHover(null);setMeasuring(false);};
  const clear=()=>{setStartPoint(null);setEndPoint(null);setHover(null);};
  const first=visible[0]?.[0]??0,last=visible[visible.length-1]?.[0]??0;
  const {selected:line,zones:active}=trendLayers(report);
  const zones=active.flatMap(z=>[z,...(z.alternatives??[]).slice(0,1).map(a=>({...a,role:"SECONDARY" as const}))]).filter(z=>z.line.length===2&&z.line[0][0]<z.line[1][0]&&z.line[0][0]<=last);
  const levels=report.position ? [[report.position.entry,"ورود","#a7c7ff"],[report.position.stop,"SL","#ff8196"],...(report.position.tp1?[[report.position.tp1,"TP1","#51e2bd"] as const]:[]),[report.position.target,report.position.tp1?"TP2":"TP","#51e2bd"]] as const : [];
  const value=(t:number,l:Pair[])=>l[0][1]+(l[1][1]-l[0][1])*(t-l[0][0])/(l[1][0]-l[0][0]);
  const hasLine=!!line&&line.length===2&&line[0][0]<line[1][0]&&line[0][0]<=last;
  const lineStart=hasLine?Math.max(first,line![0][0]):first;
  const values=[...visible.flatMap(b=>[b[2],b[3]]),...levels.map(l=>l[0]),
    ...(hasLine?[value(lineStart,line!),value(last,line!)]:[]),
    ...zones.flatMap(z=>[value(Math.max(first,z.line[0][0]),z.line)+z.half_width,value(Math.max(first,z.line[0][0]),z.line)-z.half_width,value(last,z.line)+z.half_width,value(last,z.line)-z.half_width])];
  const lo=values.length?Math.min(...values):0,hi=values.length?Math.max(...values):1;
  const pad=(hi-lo||Math.max(Math.abs(hi)*.01,.000001))*.05,low=lo-pad,high=hi+pad,range=high-low;
  const left=10,right=Math.max(80,width-90),top=16,bottom=height-32;
  // Calendar gaps retain their actual width; candle counts are index based.
  const x=(t:number)=>left+(right-left)*(last===first?.5:(t-first)/(last-first));
  const y=(p:number)=>bottom-(bottom-top)*(p-low)/range;
  const toPoint=(e:PointerEvent<SVGSVGElement>):MeasurePoint|null=>{
    if(!svg.current||!visible.length)return null;
    const rect=svg.current.getBoundingClientRect();
    const px=(e.clientX-rect.left)*width/rect.width,py=(e.clientY-rect.top)*height/rect.height;
    if(px<left-3||px>right+3||py<top||py>bottom)return null;
    const t=first+(last-first)*(px-left)/(right-left);
    const bar=visible.reduce((best,b)=>Math.abs(b[0]-t)<Math.abs(best[0]-t)?b:best,visible[0]);
    const raw=low+(bottom-py)*range/(bottom-top);
    const prices=bar.slice(1);
    const price=snap?prices.reduce((best,p)=>Math.abs(p-raw)<Math.abs(best-raw)?p:best,prices[0]):raw;
    return {time:bar[0],price};
  };
  const measureClick=(e:PointerEvent<SVGSVGElement>)=>{
    if(!measuring||e.button!==0)return;
    const p=toPoint(e);if(!p)return;
    if(!startPoint||endPoint){setStartPoint(p);setEndPoint(null);setHover(p);}
    else {setEndPoint(p);setHover(null);}
  };
  const finish=endPoint??hover;
  const ai=startPoint?bars.findIndex(b=>b[0]===startPoint.time):-1;
  const bi=finish?bars.findIndex(b=>b[0]===finish.time):-1;
  const result=startPoint&&finish&&ai>=0&&bi>=0?{
    delta:finish.price-startPoint.price,pct:startPoint.price?(finish.price/startPoint.price-1)*100:0,
    bars:Math.abs(bi-ai),hours:Math.abs(finish.time-startPoint.time)/3600000
  }:null;
  const signed=(v:number)=> (v>0?"+":"")+num(v);
  const inside=(p:MeasurePoint)=>p.time>=first&&p.time<=last;
  const candleWidth=Math.max(1,Math.min(8,(right-left)/Math.max(1,shown)*.65));
  return <div className="tl-chart-workspace" ref={host}>
    <div className="tl-chart-tools">
      <button type="button" className="tl-measure-button" aria-pressed={measuring} title="اندازه‌گیری فاصله، درصد و کندل‌ها" onClick={()=>{setMeasuring(!measuring);setHover(null);}}>
        <svg viewBox="0 0 24 24" width="17" height="17" fill="none" stroke="currentColor" strokeWidth="1.7" aria-hidden="true"><path d="m3 16 13-13 5 5L8 21zM8 11l3 3m1-7 3 3m-7 5 2 2"/></svg> اندازه‌گیری
      </button>
      <button type="button" aria-pressed={snap} title="اتصال به نزدیک‌ترین قیمت واقعی کندل" onClick={()=>setSnap(!snap)}>چسبش OHLC</button>
      <button type="button" onClick={()=>zoom(.67)} disabled={shown<=Math.min(20,n)} title="بزرگ‌نمایی">＋</button>
      <button type="button" onClick={()=>zoom(1.5)} disabled={shown>=n} title="کوچک‌نمایی">−</button>
      <button type="button" onClick={clear}>پاک کردن</button>
      <button type="button" onClick={reset}>بازنشانی</button>
    </div>
    <div className="tl-chart-settings">
      <label>ارتفاع <input type="range" min="240" max="760" step="20" value={height} onChange={e=>setHeight(Number(e.target.value))}/></label>
      <label>تعداد کندل <input type="range" min={Math.min(20,n||20)} max={Math.max(20,n)} value={shown||20} onChange={e=>setCount(Number(e.target.value))}/><b dir="ltr">{shown}/{n}</b></label>
      <label>حرکت در تاریخچه <input dir="rtl" type="range" min="0" max={maxBack||1} value={offset} disabled={!maxBack} onChange={e=>setBack(Number(e.target.value))}/></label>
    </div>
    {measuring&&<p className="tl-measure-hint">{startPoint&&!endPoint?"نقطه دوم را انتخاب کنید.":"نقطه اول را انتخاب کنید؛ سپس روی نقطه دوم کلیک کنید."}</p>}
    {!n?<p className="tl-empty">در انتظار اولین مجموعهٔ کندل‌ها</p>:
    <svg ref={svg} viewBox={`0 0 ${width} ${height}`} style={{height,cursor:measuring?"crosshair":undefined}} role="img" aria-label="کندل‌ها و ابزار اندازه‌گیری" className="tl-chart" direction="ltr"
      onPointerDown={measureClick} onPointerMove={e=>{if(measuring&&startPoint&&!endPoint)setHover(toPoint(e));}} onPointerLeave={()=>setHover(null)}>
      <defs><clipPath id={clipId}><rect x={left-4} y={top} width={right-left+8} height={bottom-top}/></clipPath></defs>
      {[0,1,2,3,4,5].map(i=>{const p=low+i*range/5;return <g key={i}><line x1={left} x2={right} y1={y(p)} y2={y(p)} stroke="#233246"/><text x={right+8} y={y(p)+4}>{num(p)}</text></g>;})}
      <g clipPath={`url(#${clipId})`}>
      {visible.map(([t,o,h,l,c])=>{const col=c>=o?"#44daba":"#f0788f";return <g key={t} stroke={col}><line x1={x(t)} x2={x(t)} y1={y(h)} y2={y(l)}/><line x1={x(t)} x2={x(t)} y1={y(o)} y2={y(c)+0.4} strokeWidth={candleWidth}/></g>;})}
      {zones.map(z=>{
        const s=Math.max(first,z.line[0][0]),a=value(s,z.line),b=value(last,z.line),w=z.half_width,col=z.kind==="HIGH"?"#a5a1ff":"#45ddba";
        return <g key={`${z.kind}-${z.role??"PRIMARY"}`} stroke={col} opacity={z.role==="SECONDARY"?0.5:1}>
          <polygon points={[[x(s),y(a+w)],[x(last),y(b+w)],[x(last),y(b-w)],[x(s),y(a-w)]].map(p=>p.join(",")).join(" ")} fill={col} fillOpacity=".15" strokeWidth=".8"/>
          <line x1={x(s)} x2={x(last)} y1={y(a)} y2={y(b)} strokeDasharray={z.role==="SECONDARY"?"4 5":undefined} strokeWidth="1.2"/>
          {z.clusters.filter(c=>c.last>=first&&c.last<=last).map(c=><circle key={c.first} cx={x(c.last)} cy={y(value(c.last,z.line))} r="3" fill={col} stroke="#101a28"/>)}
        </g>;
      })}
      {hasLine&&<line x1={x(lineStart)} x2={x(last)} y1={y(value(lineStart,line!))} y2={y(value(last,line!))} stroke="#f7bb60" strokeDasharray="3 4" strokeWidth="1.2"/>}
      {levels.map(([p,label,col])=><g key={label}><line x1={x(Math.max(first,Math.min(last,report.position!.opened)))} x2={right} y1={y(p)} y2={y(p)} stroke={col} strokeDasharray="4 3"/><text x={right-25} y={y(p)-4} style={{fill:col}}>{label}</text></g>)}
      {result&&startPoint&&finish&&inside(startPoint)&&inside(finish)&&<g stroke="#f3c76d">
        <rect x={Math.min(x(startPoint.time),x(finish.time))} y={Math.min(y(startPoint.price),y(finish.price))} width={Math.abs(x(finish.time)-x(startPoint.time))} height={Math.abs(y(finish.price)-y(startPoint.price))} fill="#f3c76d" fillOpacity=".11" strokeDasharray="4 3"/>
        <line x1={x(startPoint.time)} y1={y(startPoint.price)} x2={x(finish.time)} y2={y(finish.price)} strokeWidth="1.4"/>
        <circle cx={x(finish.time)} cy={y(finish.price)} r="4" fill="#f3c76d"/>
      </g>}
      {startPoint&&inside(startPoint)&&<circle cx={x(startPoint.time)} cy={y(startPoint.price)} r="4" fill="#f3c76d" stroke="#101a28"/>}
      </g>
      {[0,.5,1].map(f=><text key={f} x={left+(right-left)*f} y={height-10} textAnchor={f===0?"start":f===1?"end":"middle"}>{new Date(first+(last-first)*f).toLocaleDateString("fa-IR",{timeZone:"Asia/Tehran",day:"numeric",month:"short"})}</text>)}
    </svg>}
    {result&&startPoint&&finish&&<div className="tl-measure-result" role="status">
      <span>قیمت A <b dir="ltr">{num(startPoint.price)}</b><small>{stamp(startPoint.time)}</small></span><span>قیمت B <b dir="ltr">{num(finish.price)}</b><small>{stamp(finish.time)}</small></span>
      <span>اختلاف قیمت <b dir="ltr">{signed(result.delta)} USDT</b></span><span>درصد <b dir="ltr">{signed(result.pct)}%</b></span>
      <span>فاصله کندلی <b>{result.bars}</b></span><span>زمان سپری‌شده <b>{num(result.hours)} ساعت</b></span>
      <small>فاصله کندلی = اختلاف اندیس دو کندل (A تا B مجاور = ۱)، زمان = اختلاف واقعی ساعت‌ها.</small>
    </div>}
  </div>;
}
export function TrendlinePage(){
  const [symbol,select]=useState("BTCUSDT"),[data,setData]=useState<Report>(),[loaded,setLoaded]=useState(""),[failed,setFailed]=useState(false);
  const [older,setOlder]=useState<{symbol:string;bars:Bar[];status:"loading"|"ready"|"partial"}>();
  const chartCache=useRef(new Map<string,Bar[]>());
  const recentRef=useRef<Bar[]>([]);
  const baseReady=loaded===symbol&&!!data?.candles?.length;
  recentRef.current=baseReady?data!.candles!:[];
  useEffect(()=>{
    if(!baseReady)return;
    let live=true;
    async function backfill(){
      const recent=recentRef.current;
      let history=mergeChartCandles(recent,chartCache.current.get(symbol)??[]);
      const cutoff=recent[recent.length-1][0]-(CHART_HISTORY_BARS-1)*(data?.interval==="15m"?900000:3600000);
      const publish=(status:"loading"|"ready"|"partial")=>{
        if(!live)return;
        chartCache.current.delete(symbol);
        chartCache.current.set(symbol,history);
        if(chartCache.current.size>8)chartCache.current.delete(chartCache.current.keys().next().value!);
        setOlder({symbol,bars:history,status});
      };
      publish("loading");
      try{
        for(let i=0;i<Math.ceil(CHART_HISTORY_BARS/200)+1&&live&&history.length<CHART_HISTORY_BARS&&history[0][0]>cutoff;i++){
          const before=history[0][0];
          const page=await apiFetch("/api/gui/trendline/history?symbol="+encodeURIComponent(symbol)+"&before="+before);
          if(!live)return;
          history=mergeChartCandles(recentRef.current,[...history,...(page.candles??[])]);
          publish("loading");
          if(!page.has_more||history[0][0]>=before)break;
        }
        publish("ready");
      }catch{publish("partial");}
    }
    void backfill();
    return()=>{live=false;};
  },[symbol,baseReady]);
  const [wide,setWide]=useState(false),[chartShare,setChartShare]=useState(45),[pro,setPro]=useState(true);
  const [kind,setKind]=useState<keyof typeof kinds>("all"),[query,setQuery]=useState(""),[filter,setFilter]=useState("");
  useEffect(()=>{
    let live=true;
    async function refresh(){
      try {const r=await apiFetch("/api/gui/trendline?symbol="+encodeURIComponent(symbol));if(live){setData(r);setLoaded(symbol);setFailed(false);if(r.markets?.length&&!r.markets.some((m:Market)=>m.symbol===symbol))select(r.markets[0].symbol);}}
      catch {if(live)setFailed(true);}
    }
    void refresh();const timer=setInterval(refresh,60000);return ()=>{live=false;clearInterval(timer);};
  },[symbol]);
  const markets=data?.markets||[], all=markets.filter(m=>(kind==="all"||m.group===kind)&&(!filter||m.stage===filter)&&m.symbol.includes(query.trim().toUpperCase()));
  const active=markets.find(m=>m.symbol===symbol),acc=data?.account;
  const r=useMemo(()=>loaded===symbol&&data?{...data,candles:mergeChartCandles(data.candles??[],older?.symbol===symbol?older.bars:[])}:undefined,[loaded,symbol,data,older]);
  return <section className="tl" dir="rtl"><header className="tl-head"><div><small>BITUNIX  /  PAPER</small><h1>اسکنر ترندلاین</h1></div><a className="tl-journal-link" href="#trendline-all-trades">تاریخچه تمام پوزیشن‌ها ↓</a><div className="tl-status">{failed?"خطای دریافت گزارش":data?.checked?(Date.now()/1000-data.checked>180?"گزارش قدیمی":"آخرین اسکن")+" · "+stamp(data.checked*1000):"در انتظار گزارش"}</div></header>
  <div className="tl-stats">{[["ارزش حساب",num(acc?.equity),"USDT"],["مارجین آزاد",num(acc?.free),"USDT"],["مارجین درگیر",num(acc?.reserved),"USDT"],["پوزیشن باز",num(acc?.positions),""],["مارجین هر ورود",num(data?.margin),"USDT · "+num(data?.leverage)+"×"]].map(([label,v,u])=><div key={label}><span>{label}</span><b dir="ltr">{v} <small>{u}</small></b></div>)}</div>
  <div className={"tl-grid"+(wide?" tl-chart-wide":"")} style={{"--tl-market-fr":(100-chartShare)+"fr","--tl-chart-fr":chartShare+"fr"} as CSSProperties}><section className="tl-panel"><header><h2>بازارها</h2><span>{all.length.toLocaleString("fa-IR")} نماد</span></header>
  <div className="tl-tools"><div>{Object.entries(kinds).map(([k,label])=><button type="button" aria-pressed={kind===k} key={k} onClick={()=>setKind(k as keyof typeof kinds)}>{label}</button>)}</div><input value={query} onChange={e=>setQuery(e.target.value)} aria-label="جست‌وجوی نماد" placeholder="جست‌وجوی نماد"/><select aria-label="مرحلهٔ ستاپ" value={filter} onChange={e=>setFilter(e.target.value)}><option value="">همهٔ مراحل</option>{Object.entries(stages).map(([k,l])=><option key={k} value={k}>{l}</option>)}</select></div>
  <div className="tl-scroll"><table><thead><tr><th>نماد</th><th>قیمت · USDT</th><th>روند اخیر</th><th>مرحلهٔ ستاپ</th></tr></thead><tbody>{all.map(m=><tr key={m.symbol} className={symbol===m.symbol?"selected":""} onClick={()=>select(m.symbol)}><td><button className="tl-ticker" onClick={()=>select(m.symbol)}>{m.symbol.replace(/USDT$/,"")} <small>USDT</small></button></td><td dir="ltr">{num(m.mark)}</td><td><Spark values={m.series}/></td><td><span className={"tl-phase "+m.stage}>{stages[m.stage]} {direction(m.side)}</span></td></tr>)}</tbody></table>{!all.length&&<p className="tl-empty">{markets.length?"نمادی با این فیلتر پیدا نشد":"در انتظار دادهٔ بازارها"}</p>}</div></section>
  <aside className="tl-panel tl-chart-panel"><header><strong dir="ltr">{symbol}</strong><span>کندل {r?.interval??"1h"}</span><label className="tl-width-control">عرض چارت <input type="range" min="35" max="75" step="5" value={chartShare} disabled={wide} onChange={e=>setChartShare(Number(e.target.value))}/></label><button type="button" className="tl-expand" aria-pressed={wide} onClick={()=>setWide(!wide)}>{wide?"نمای معمولی":"نمای عریض ⛶"}</button></header><div className="tl-quote"><b dir="ltr">{num(active?.mark)} <small>USDT</small></b><span>{active&&stages[active.stage]} {direction(r?.position?.side??r?.setup?.side??active?.side)}</span></div>
  {r?<><div className="tl-chart-switch"><button type="button" aria-pressed={!pro} onClick={()=>setPro(false)}>چارت کلاسیک</button><button type="button" aria-pressed={pro} onClick={()=>setPro(true)}>چارت حرفه‌ای · TradingView</button></div>{pro?<TrendlineProChart key={symbol} symbol={symbol} report={r}/>:<CandleChart key={symbol} report={r}/>}<div className="tl-zone-info"><small>Structural {r.structure_policy==="14.2"?"V14.2 · 15m · 30°–65° · 48–144 bars · Touch 16–96 · ×0.5–2":r.structure_policy==="14.1"?"V14.1 · 15m · 30°–65° · 12–60h · ≥48 bars · Touch ≥4h":r.entry_engine===14?"V14 · 15m · 30°–65° · 12–60h · Touch 2–4h":r.detector_version===10.1?"Detector V10.1 · Entry V8 · 15m":r.detector_version===10?`Detector V10 · Entry V${r.position?.engine??r.setup?.engine??r.entry_engine??8} · 15m`:r.detector_version===9?"Detector V9 · Entry V8 · 15m":r.zones?.HIGH?.detector_version===7||r.zones?.LOW?.detector_version===7?"Detector V7 · Entry V8 · 15m":r.zones?.HIGH?.detector_version===6||r.zones?.LOW?.detector_version===6?"Detector V6 · Body edges · Execution V2.3":r.zones?.HIGH?.detector_version===5||r.zones?.LOW?.detector_version===5?"Detector V5 آزمایشی · Execution V2.3":"V2.3"} · {r.history_bars??0} کندل بررسی‌شده</small><small>تاریخچه نمایشی: {r.candles?.length??0} کندل از حداکثر {CHART_HISTORY_BARS} · {older?.symbol===symbol&&older.status==="loading"?"در حال دریافت تاریخچه قدیمی‌تر":older?.symbol===symbol&&older.status==="partial"?"بخشی از تاریخچه در دسترس نیست":"تا ۹۰ روز"}</small>
    {(r.position?.engine===12||r.position?.engine===14)?<small>بازآزمایی ساختاری · یک هدف و یک استاپ ثابت · پیوت {num(r.position.anchor)}</small>
      :r.position?.engine===11?<small>بازآزمایی ۱۵ دقیقه‌ای · هدف اول {num(r.position.tp1)} · {r.position.tp1_at?"نصف حجم بسته شد و استاپ به ورود منتقل شد":"خروج نصف حجم در هدف اول"}</small>
      :r.position?.engine===8?<small>ورود {r.position.model==="A"?"بازآزمایی خط (A)":"شکست پیوت (B)"} · مرز ابطال {num(r.position.anchor)} · حاشیه استاپ ۰٫۳ ATR</small>
      :r.setup?.expires?<small>انتظار تأیید ۱۵ دقیقه‌ای تا {new Date(r.setup.expires).toLocaleString("fa-IR",{timeZone:"Asia/Tehran"})} تهران</small>
      :!r.position&&r.entry_cancel?<small>آخرین لغو در {new Date(r.entry_cancel.time).toLocaleString("fa-IR",{timeZone:"Asia/Tehran"})} · {({opposing_break:"شکست ساختار مخالف",blocked:"فضای ناکافی تا مانع بعدی",expired:"انقضای فرصت",failed_break:"بازگشت به سمت قبلی خط",too_far:"فاصله زیاد از خط",margin:"مارجین ناکافی",missed_close:"تأیید قدیمی یا توقف ورود",invalid_risk:"ریسک نامعتبر"} as Record<string,string>)[r.entry_cancel.reason]}</small>:null}
    {([r.zones?.LOW,r.zones?.HIGH].filter((z):z is Zone=>!!z)).map(z=><div className="tl-zone" key={z.kind}>
      <strong style={{color:z.kind==="HIGH"?"#a5a1ff":"#45ddba"}}>{z.kind==="HIGH"?"مقاومت نزولی":"حمایت صعودی"} · {z.confirmed?"تأیید واکنش":"کاندید"}</strong>
      <span dir="ltr">{z.score}/100 · {Math.abs(z.angle)}° · {z.span} bars · ±{num(z.half_width)} · {z.clusters.length} clusters</span>
      <small>واکنش خوشه‌ها (ATR): {z.clusters.map(c=>num(c.reaction_atr)).join(" / ")}</small>
      {(z.detector_version??0)>=5&&<small>ساختار اصلی · مقیاس پیوت‌ها: {z.origin_radius}/{z.second_radius} · عمر ساختار: {z.lifespan} کندل</small>}
      {z.alternatives?.slice(0,1).map((a,i)=><small key={i}>ثانویه · {a.score}/100 · {a.span} کندل · {a.clusters.length} برخورد مستقل · پایش شکست</small>)}
    </div>)}
    {!r.zones?.LOW&&!r.zones?.HIGH&&<small>ناحیه معتبر ساختاری پیدا نشد.</small>}
    </div></>:<p className="tl-empty">در حال دریافت چارت</p>}
  <div className="tl-levels">{[[r?.setup?.side==="SHORT"?"کف ورود":"سطح ورود",r?.setup?.trough??r?.setup?.peak??r?.position?.entry],["حد ضرر",r?.position?.stop],["هدف",r?.position?.target]].map(([l,v])=><div key={String(l)}><span>{l}</span><b dir="ltr">{num(v as number|undefined)}</b></div>)}</div>
  <TrendlineTradeHistory key={symbol} symbol={symbol}/></aside></div><TrendlineGlobalJournal onSelect={select}/></section>;
}
