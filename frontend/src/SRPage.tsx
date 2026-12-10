import { useEffect, useState } from "react";
import { apiFetch } from "./api";
import "./sr.css";

type Bar=[number,number,number,number,number];
type Zone={kind:"support"|"resistance";low:number;high:number;center:number;score:number;touches:number;distance:number;flip:boolean;first:number;last:number;touch_times:number[]};
type Market={symbol:string;group:string;rank:number;price:number;turnover:number;zones:Zone[];error?:string;last_closed?:number};
type Report={ready:boolean;checked?:number;markets:Market[];symbol?:string;detail?:{candles?:Bar[];zones?:Zone[];error?:string}};
const num=(n:number)=>n.toLocaleString("en-US",{maximumSignificantDigits:7});
const pct=(n:number)=>n.toFixed(2)+"%";
const color=(z:Zone)=>z.kind==="support"?"#38d9a9":"#f47791";
function Chart({bars,zones,count}:{bars:Bar[];zones:Zone[];count:number}){
  const shown=bars.slice(-count);
  if(!shown.length)return <p>داده معتبر موجود نیست.</p>;
  const w=940,h=390, left=12,right=836,top=16,bottom=354;
  const min=Math.min(...shown.map(b=>b[3]),...zones.map(z=>z.low));
  const max=Math.max(...shown.map(b=>b[2]),...zones.map(z=>z.high));
  const pad=(max-min||max*.01)*.06;
  const y=(v:number)=>bottom-(v-min+pad)/(max-min+2*pad)*(bottom-top);
  const x=(i:number)=>left+(i+.5)*(right-left)/shown.length;
  const bw=Math.max(.7,(right-left)/shown.length*.65);
  return <svg className="sr-chart" viewBox={`0 0 ${w} ${h}`} role="img" aria-label="نمودار کندل و نواحی حمایت مقاومت">
    {Array.from({length:6},(_,i)=>min-pad+(max-min+2*pad)*i/5).map((v,i)=><g key={i}><line x1={left} x2={right} y1={y(v)} y2={y(v)} stroke="#273344"/><text x={right+8} y={y(v)+4} fill="#91a2ba" fontSize="11">{num(v)}</text></g>)}
    {zones.map(z=><g key={z.kind+z.center}><rect x={left} y={y(z.high)} width={right-left} height={Math.max(1,y(z.low)-y(z.high))} fill={color(z)} opacity=".15"/><line x1={left} x2={right} y1={y(z.center)} y2={y(z.center)} stroke={color(z)} strokeDasharray="5 4"/><text x={right+8} y={y(z.center)+4} fill={color(z)} fontSize="11">{num(z.center)}</text></g>)}
    {shown.map((b,i)=>{const c=b[4]>=b[1]?"#38d9a9":"#f47791";return <g key={b[0]}><line x1={x(i)} x2={x(i)} y1={y(b[2])} y2={y(b[3])} stroke={c}/><rect x={x(i)-bw/2} y={Math.min(y(b[1]),y(b[4]))} width={bw} height={Math.max(1,Math.abs(y(b[1])-y(b[4])))} fill={c}/><title>{new Date(b[0]).toISOString()} O {num(b[1])} H {num(b[2])} L {num(b[3])} C {num(b[4])}</title></g>})}
    {zones.flatMap(z=>z.touch_times.map(t=>{const i=shown.findIndex(b=>b[0]===t);return i<0?null:<circle key={z.center+":"+t} cx={x(i)} cy={y(z.center)} r="3.5" stroke={color(z)} strokeWidth="1.5" fill="#121a27"/>}))}
    {[0,Math.floor(shown.length/2),shown.length-1].map((i,j)=><text key={j} x={x(i)} y={377} fill="#91a2ba" textAnchor={j===0?"start":j===2?"end":"middle"} fontSize="11">{new Date(shown[i][0]).toISOString().slice(0,10)}</text>)}
  </svg>;
}
export function SRPage(){
  const [frame,setFrame]=useState("1h"),[symbol,setSymbol]=useState("");
  const [report,setReport]=useState<Report|null>(null),[error,setError]=useState(""),[query,setQuery]=useState("");
  const [group,setGroup]=useState("all"),[near,setNear]=useState(false),[count,setCount]=useState(720);
  useEffect(()=>{
    let active=true;
    const load=()=>apiFetch("/api/gui/sr?frame="+frame+"&symbol="+encodeURIComponent(symbol)).then((r:Report)=>{if(active){setReport(r);setError("");}}).catch((e:Error)=>{if(active)setError(e.message)});
    setReport(null);load();const timer=window.setInterval(load,30000);
    return()=>{active=false;window.clearInterval(timer)};
  },[frame,symbol]);
  const rows=report?.markets??[], selected=rows.find(m=>m.symbol===report?.symbol);
  const visible=rows.filter(m=>(group==="all"||m.group===group)&&m.symbol.includes(query.toUpperCase())&&(!near||m.zones.some(z=>z.distance<=1)));
  const zones=report?.detail?.zones??[];
  const valid=rows.filter(m=>!m.error).length;
  return <section className="sr-page" dir="rtl">
    <div className="sr-head"><div><h1>S&amp;R <small>SCANNER</small></h1><p>اسکن حمایت و مقاومت | Bitunix Futures | فقط تحلیل</p></div><span className="sr-pill">{report?.ready?"آخرین اسکن ثبت شد":"در انتظار داده"}</span></div>
    <div className="sr-metrics"><div><small>نمادها</small><strong>{rows.length}/50</strong></div><div><small>داده معتبر</small><strong>{valid}</strong></div><div><small>نزدیک ناحیه (۱٪)</small><strong>{rows.filter(m=>m.zones.some(z=>z.distance<=1)).length}</strong></div><div><small>آخرین اسکن</small><strong>{report?.checked?new Date(report.checked*1000).toLocaleTimeString("fa-IR"):"—"}</strong></div></div>
    <div className="sr-controls"><div>{["1h","4h","1d"].map(tf=><button type="button" className={tf===frame?"sr-active":""} key={tf} onClick={()=>setFrame(tf)}>{tf}</button>)}</div><input placeholder="جستجوی نماد" value={query} onChange={e=>setQuery(e.target.value)}/><select value={group} onChange={e=>setGroup(e.target.value)}><option value="all">همه بازارها</option><option value="stocks">سهام شناخته‌شده</option><option value="other">سایر نمادها</option></select><label><input type="checkbox" checked={near} onChange={e=>setNear(e.target.checked)}/> فقط نزدیک ناحیه</label></div>
    {error&&<p role="alert" className="sr-error">{error}</p>}
    {report?.checked&&Date.now()/1000-report.checked>1800&&<p className="sr-error">داده اسکن قدیمی است؛ وضعیت سرویس را بررسی کنید.</p>}
    <div className="sr-layout"><div className="sr-list"><table><thead><tr><th>رنک</th><th>نماد</th><th>قیمت اسکن</th><th>حمایت</th><th>مقاومت</th></tr></thead><tbody>{visible.map(m=>{const s=m.zones.find(z=>z.kind==="support"),r=m.zones.find(z=>z.kind==="resistance");return <tr key={m.symbol} className={selected?.symbol===m.symbol?"sr-selected":""}><td>{m.rank}</td><td><button type="button" onClick={()=>setSymbol(m.symbol)}>{m.symbol}</button><small>{m.error?"داده نامعتبر":m.group==="stocks"?"Stock perp":""}</small></td><td>{num(m.price)}</td><td className="sr-green">{s?pct(s.distance):"—"}</td><td className="sr-red">{r?pct(r.distance):"—"}</td></tr>})}</tbody></table>{!visible.length&&<p>نمادی برای نمایش وجود ندارد.</p>}</div>
    <div className="sr-detail"><div className="sr-chart-head"><strong dir="ltr">{selected?.symbol??"—"} · {frame}</strong><select value={count} onChange={e=>setCount(Number(e.target.value))}><option value={120}>120 کندل</option><option value={360}>360 کندل</option><option value={720}>همه کندل‌ها</option></select></div>
    {report?.detail?.error&&<p className="sr-error">{report.detail.error}</p>}<Chart bars={report?.detail?.candles??[]} zones={zones} count={count}/>
    <div className="sr-zones">{zones.map(z=><div key={z.kind+z.center} style={{borderRight:"3px solid "+color(z)}}><strong style={{color:color(z)}}>{z.kind==="support"?"حمایت":"مقاومت"} · {z.score}/100</strong><span dir="ltr">{num(z.low)} – {num(z.high)}</span><small>{z.touches} برخورد · فاصله {pct(z.distance)} {z.flip?"· تغییر نقش":""}</small></div>)}</div></div></div>
    <p className="sr-foot">رتبه بر اساس ارزش معاملات ۲۴ ساعت؛ حداکثر ۱۰ سهم شناخته‌شده در ترکیب ۵۰ نماد رزرو شده‌اند. فاصله ناحیه از آخرین کندل بسته‌شده محاسبه می‌شود. بدون سفارش و هزینه AI.</p>
  </section>;
}
