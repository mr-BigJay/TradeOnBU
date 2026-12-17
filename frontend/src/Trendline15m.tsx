import {useEffect, useRef, useState} from "react"
import {ColorType, createChart, LineStyle, type UTCTimestamp} from "lightweight-charts"
import {apiFetch} from "./api"
import {project, type Bar, type Pair} from "./trendlineChartModel"
import "./trendline15m.css"

type Line = {line:Pair[],side:"LONG"|"SHORT",touches:number,wick:boolean}
type Setup = Line & {away:number,broken:number}
type Position = Setup & {entry:number,stop:number,target:number,rr:number,opened:number}
type Market = {symbol:string,setup?:Setup,position?:Position,mark?:number,tick?:number,error?:string}
type State = Market & {candles?:Bar[],live?:Bar,lines?:Line[],skip?:number}
type Report = {version:string,updated:number,symbol:string,state?:State,connected?:boolean,error?:string,
  markets:Market[],journal:(Position & {symbol:string,reason:string,gross_pct:number,closed:number})[]}
const fmt=(n:number)=>n.toLocaleString("en-US",{maximumSignificantDigits:8})
const utc=(n:number)=>Math.floor(n/1000) as UTCTimestamp
const time=(n:number)=>new Date(n).toLocaleString("fa-IR",{timeZone:"Asia/Tehran",month:"short",day:"numeric",hour:"2-digit",minute:"2-digit"})
const status=(m:Market)=> m.position?m.position.side:m.error?"داده ناقص":m.setup?
  m.setup.away>=3?"منتظر لمس":("فاصله "+m.setup.away+"/3"):"رصد"

function Chart({state}:{state:State}){
 const host=useRef<HTMLDivElement>(null)
 const refresh=useRef<(s:State)=>void>()
 useEffect(()=>{
  const c=createChart(host.current!,{autoSize:true,layout:{background:{type:ColorType.Solid,color:"#101824"},textColor:"#a3b4cf"},
   grid:{vertLines:{color:"#1e2a39"},horzLines:{color:"#1e2a39"}},timeScale:{timeVisible:true,rightOffset:6}})
  const candles=c.addCandlestickSeries({upColor:"#2dd4bf",downColor:"#f65e73",borderVisible:false,wickUpColor:"#2dd4bf",wickDownColor:"#f65e73"})
  const tracks=Array.from({length:5},()=>c.addLineSeries({priceLineVisible:false,lastValueVisible:false,crosshairMarkerVisible:false}))
  let levels:ReturnType<typeof candles.createPriceLine>[]=[]
  let loaded=false
  refresh.current=s=>{
   const bars=[...(s.candles??[])]
   if(s.live && s.live[0]>(bars.at(-1)?.[0]??0)) bars.push(s.live)
   if(!bars.length)return
   const precision=Math.min(10,Math.max(2,Math.ceil(5-Math.log10(bars.at(-1)![4]))))
   const priceFormat={type:"price" as const,precision,minMove:10**(-precision)}
   candles.applyOptions({priceFormat})
   candles.setData(bars.map(([t,open,high,low,close])=>({time:utc(t),open,high,low,close})))
   const p=s.position, focus=p||s.setup
   const lines=focus?[focus]:s.lines??[]
   tracks.forEach((series,i)=>{
    const z=lines[i]
    if(!z){series.setData([]);return}
    series.applyOptions({priceFormat,color:focus?"#fbbf24":z.side==="LONG"?"#ae92f7":"#2dd4bf",lineWidth:focus?2:1})
    series.setData(bars.filter(b=>b[0]>=z.line[0][0]).map(b=>({time:utc(b[0]),value:project(z.line,b[0])})))
   })
   levels.forEach(l=>candles.removePriceLine(l))
   levels=p?([["Entry",p.entry,"#60a5fa"],["SL",p.stop,"#fb7185"],["TP",p.target,"#2dd4bf"]] as const)
    .map(([title,price,color])=>candles.createPriceLine({title,price,color,lineStyle:LineStyle.Dashed})): []
   candles.setMarkers(p&&p.opened>=bars[0][0]?[{time:utc(Math.floor(p.opened/900000)*900000),text:p.side,
    position:p.side==="LONG"?"belowBar":"aboveBar",shape:p.side==="LONG"?"arrowUp":"arrowDown",color:"#fbbf24"}]:[])
   if(!loaded){c.timeScale().setVisibleLogicalRange({from:Math.max(0,bars.length-192),to:bars.length+6});loaded=true}
  }
  return ()=>c.remove()
 },[])
 useEffect(()=>refresh.current?.(state),[state])
 return <div dir="ltr" style={{height:"clamp(320px,51vh,620px)"}} ref={host}/>
}

export function Trendline15m(){
 const [symbol,select]=useState("BTCUSDT")
 const [data,set]=useState<Report>()
 const [failed,fail]=useState(false)
 useEffect(()=>{
  let alive=true,timer=0
  async function poll(){
   try{
    const r=await apiFetch("/api/gui/trendline-15m?symbol="+encodeURIComponent(symbol))
    if(alive){set(r);fail(false)}
   }catch{if(alive)fail(true)}
   if(alive) timer=window.setTimeout(poll,5000)
  }
  poll()
  return ()=>{alive=false;clearTimeout(timer)}
 },[symbol])
 const s=data?.state,p=s?.position,a=s?.setup
 const online=data?.connected && Date.now()-data.updated<20000 && !failed
 return <section className="tl15" dir="rtl">
  <header><strong>ترندلاین-15</strong><b dir="ltr">{data?.version??"15m.v10.2"}</b> آزمایشی · Bitunix
  <span style={{color:online?"#2dd4bf":"#fbbf24"}}>{failed?"خطای دریافت گزارش":online?"جریان معاملات متصل":"سرویس غیرفعال یا در حال اتصال"}</span>
  <span>پوزیشن باز {data?.markets.filter(m=>m.position).length??0}</span></header>
  {data?.error&&<p>خطای فهرست بازارها · {data.error}</p>}
  {s&&<div className="tl15grid">
   <aside>{[...data!.markets].sort((a,b)=>Number(!!b.position)-Number(!!a.position)||Number(!!b.setup)-Number(!!a.setup)).map(m=>
    <button key={m.symbol} aria-pressed={data?.symbol===m.symbol} onClick={()=>select(m.symbol)}><b>{m.symbol}</b><span>{status(m)}</span></button>)}</aside>
   <article><header><strong dir="ltr">{data?.symbol} · 15m</strong><b>{s.mark&&fmt(s.mark)}</b>{status(s)}
   {s.tick&&<span>آخرین تیک {time(s.tick)}</span>}</header>
   {s.error&&<p>کندل‌ها به‌روز نیستند · {s.error}</p>}
   {s.candles?.length?<Chart key={data?.symbol} state={s}/>:<p>در انتظار کندل‌های ۱۵ دقیقه‌ای</p>}
   {p?<header dir="ltr">Entry {fmt(p.entry)}　 SL {fmt(p.stop)}　 TP {fmt(p.target)}　 R:R 1:{p.rr.toFixed(2)}</header>:
   a?<header>{a.side} · شکست {time(a.broken)} · {a.touches} برخورد · {a.wick?"پیوت سایه":"پیوت بدنه"} · {a.away} کندل فاصله</header>:
   <p>شکست و ۳ کندل کامل فاصله · ورود روی اولین لمس خط</p>}
   {s.skip&&<small>آخرین لمس بدون دو سطح معتبر · {time(s.skip)}</small>}
   </article></div>}
  <article><h3>معاملات بسته‌شده · بازده ناخالص</h3>
   {!data?.journal.length&&<p>هنوز معامله‌ای بسته نشده است.</p>}
   {data?.journal.map(t=><header key={t.symbol+t.closed}><b>{t.symbol}</b>{t.side} · {time(t.closed)}
    <span dir="ltr">Entry {fmt(t.entry)}　{t.reason}　{t.gross_pct.toFixed(2)}%</span></header>)}
  </article>
 </section>
}
