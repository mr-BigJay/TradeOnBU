import { useEffect, useState } from "react";
import { apiFetch } from "./api";
import "./trendline.css";

type Pair = [number, number];
type Bar = [number, number, number, number, number];
type Zone = {line:Pair[];half_width:number;atr:number;angle:number;span:number;score:number;kind:"HIGH"|"LOW";confirmed:boolean;clusters:{first:number;last:number;raw:number;reaction_atr:number}[];last_touch:number};
type Side = "LONG"|"SHORT";
type Trade = {side?:Side;first_entry?:number;second_entry?:number;pending_margin?:number;limit_price?:number|null;notional?:number;opened:number; entry:number; stop:number; target:number; exit?:number; net?:number; line?:Pair[];zone?:Zone};
const stages = {open:"پوزیشن باز", armed:"در انتظار شکست پیوت", pullback:"در انتظار پیوت و اصلاح", line:"ناحیه ساختاری فعال", scanning:"در جست‌وجوی خط", unavailable:"داده در دسترس نیست"};
type Market = {side?:Side|null;symbol:string;group:string;stage:keyof typeof stages;mark:number|null;series:number[]};
type Report = {ready:boolean;checked?:number;markets?:Market[];account?:{equity:number;balance:number;reserved:number;used_margin?:number;pending_margin?:number;free:number;positions:number};candles?:Bar[];position?:Trade;closed?:Trade[];lines?:{HIGH?:Pair[];LOW?:Pair[]};zones?:{HIGH?:Zone|null;LOW?:Zone|null};history_bars?:number;setup?:{side?:Side;line:Pair[];peak?:number;trough?:number;zone?:Zone};cursor?:number};
const direction=(s:Side|undefined|null)=>s?<strong dir="ltr" style={{color:s==="SHORT"?"#f0788f":"#45ddba"}}>{s}</strong>:null;
const num=(n:number|undefined|null)=> n==null?"—":n.toLocaleString("en-US",{maximumSignificantDigits:7});
const stamp=(ms:number)=>new Date(ms).toLocaleString("fa-IR",{timeZone:"Asia/Tehran",month:"short",day:"numeric",hour:"2-digit",minute:"2-digit"});
const kinds = {all:"همه",crypto:"ارز دیجیتال",stocks:"سهام"};
function Spark({values}:{values:number[]}) {
  if(values.length<2)return <span>—</span>;
  const min=Math.min(...values), span=Math.max(...values)-min;
  const pts=values.map((p,i)=>[i*76/(values.length-1),22-(span?(p-min)/span:0.5)*18].join(",")).join(" ");
  return <svg viewBox="0 0 78 26" width="72" aria-label="روند کلوزهای اخیر"><polyline points={pts} fill="none" stroke={values[values.length-1]>=values[0]?"#45ddba":"#fa8294"} strokeWidth="1.7"/></svg>;
}
function CandleChart({report}:{report:Report}){
  const bars=report.candles;
  if(!bars?.length)return <p className="tl-empty">در انتظار اولین مجموعهٔ کندل‌های یک‌ساعته</p>;
  const first=bars[0][0],last=bars[bars.length-1][0],line=report.position?.line||report.setup?.line;
  const zones=[report.zones?.HIGH,report.zones?.LOW].filter((z):z is Zone=>!!z);
  const levels: [number,string,string][] = report.position ? [[report.position.entry,"AVG","#a7c7ff"],[report.position.stop,"SL","#ff8196"],[report.position.target,"TP","#51e2bd"]] : [];
  if(report.position?.limit_price!=null) levels.push([report.position.limit_price,"LIMIT","#eab308"]);
  const value=(t:number,l:Pair[]=line!)=>l[0][1]+(l[1][1]-l[0][1])*(t-l[0][0])/(l[1][0]-l[0][0]);
  const start=line?.length===2?Math.max(first,line[0][0]):first;
  const values=[...bars.flatMap(b=>[b[2],b[3]]),...levels.map(l=>l[0]),...(line?.length===2?[value(start),value(last)]:[]),...zones.flatMap(z=>[value(Math.max(first,z.line[0][0]),z.line)+z.half_width,value(Math.max(first,z.line[0][0]),z.line)-z.half_width,value(last,z.line)+z.half_width,value(last,z.line)-z.half_width])];
  const low=Math.min(...values),high=Math.max(...values),range=high-low||1;
  const x=(t:number)=>7+480*(t-first)/(last-first||1), y=(p:number)=>225-203*(p-low)/range;
  return <svg viewBox="0 0 572 258" role="img" aria-label="کندل‌های یک‌ساعته و سطوح ثبت‌شدهٔ ربات" className="tl-chart" direction="ltr">
    {[0,1,2,3,4].map(i=>{const p=low+i*range/4;return <g key={i}><line x1="0" x2="492" y1={y(p)} y2={y(p)} stroke="#233246"/><text x="498" y={y(p)+4}>{num(p)}</text></g>;})}
    {bars.map(([t,o,h,l,c])=>{const col=c>=o?"#44daba":"#f0788f";return <g key={t} stroke={col}><line x1={x(t)} x2={x(t)} y1={y(h)} y2={y(l)}/><line x1={x(t)} x2={x(t)} y1={y(o)} y2={y(c)+0.4} strokeWidth={Math.min(3,350/bars.length)}/></g>;})}
    {zones.map(z=>{
      const s=Math.max(first,z.line[0][0]), a=value(s,z.line), b=value(last,z.line), w=z.half_width;
      const col=z.kind==="HIGH"?"#a5a1ff":"#45ddba";
      return <g key={z.kind} stroke={col}>
        <polygon points={[[x(s),y(a+w)],[x(last),y(b+w)],[x(last),y(b-w)],[x(s),y(a-w)]].map(p=>p.join(",")).join(" ")} fill={col} fillOpacity=".15" strokeWidth=".8"/>
        <line x1={x(s)} x2={x(last)} y1={y(a)} y2={y(b)} strokeDasharray="4 3" strokeWidth="1.2"/>
        {z.clusters.filter(c=>c.last>=first&&c.last<=last).map(c=><circle key={c.first} cx={x(c.last)} cy={y(value(c.last,z.line))} r="3" fill={col} stroke="#101a28"/>)}
      </g>;
    })}
    {line?.length===2 && <line x1={x(start)} x2={x(last)} y1={y(value(start))} y2={y(value(last))} stroke="#f7bb60" strokeDasharray="3 4" strokeWidth="1.2"/>}
    {levels.map(([p,label,col])=><g key={label}><line x1={x(Math.max(first,Math.min(last,report.position!.opened)))} x2="492" y1={y(p)} y2={y(p)} stroke={col} strokeDasharray="4 3"/><text x="467" y={y(p)-4} style={{fill:col}}>{label}</text></g>)}
    {[0,0.5,1].map(f=><text key={f} x={7+435*f} y="249">{new Date(first+(last-first)*f).toLocaleDateString("fa-IR",{timeZone:"Asia/Tehran",day:"numeric",month:"short"})}</text>)}
  </svg>;
}
export function TrendlinePage(){
  const [symbol,select]=useState("BTCUSDT"),[data,setData]=useState<Report>(),[loaded,setLoaded]=useState(""),[failed,setFailed]=useState(false);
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
  const active=markets.find(m=>m.symbol===symbol),r=loaded===symbol?data:undefined,acc=data?.account;
  const trades=r?.position?[r.position,...(r.closed||[])]:r?.closed||[];
  return <section className="tl" dir="rtl"><header className="tl-head"><div><small>BITUNIX  /  PAPER</small><h1>اسکنر ترندلاین</h1></div><div className="tl-status">{failed?"خطای دریافت گزارش":data?.checked?(Date.now()/1000-data.checked>180?"گزارش قدیمی":"آخرین اسکن")+" · "+stamp(data.checked*1000):"در انتظار گزارش"}</div></header>
  <div className="tl-stats">{[["ارزش حساب",num(acc?.equity),"USDT"],["مارجین آزاد",num(acc?.free),"USDT"],["مارجین مصرفی / رزرو",`${num(acc?.used_margin??acc?.reserved)} / ${num(acc?.pending_margin)}`,"USDT"],["پوزیشن باز",num(acc?.positions),""],["مارجین دو مرحله","10 + 15","USDT · 5×"]].map(([label,v,u])=><div key={label}><span>{label}</span><b dir="ltr">{v} <small>{u}</small></b></div>)}</div>
  <div className="tl-grid"><section className="tl-panel"><header><h2>بازارها</h2><span>{all.length.toLocaleString("fa-IR")} نماد</span></header>
  <div className="tl-tools"><div>{Object.entries(kinds).map(([k,label])=><button type="button" aria-pressed={kind===k} key={k} onClick={()=>setKind(k as keyof typeof kinds)}>{label}</button>)}</div><input value={query} onChange={e=>setQuery(e.target.value)} aria-label="جست‌وجوی نماد" placeholder="جست‌وجوی نماد"/><select aria-label="مرحلهٔ ستاپ" value={filter} onChange={e=>setFilter(e.target.value)}><option value="">همهٔ مراحل</option>{Object.entries(stages).map(([k,l])=><option key={k} value={k}>{l}</option>)}</select></div>
  <div className="tl-scroll"><table><thead><tr><th>نماد</th><th>قیمت · USDT</th><th>روند اخیر</th><th>مرحلهٔ ستاپ</th></tr></thead><tbody>{all.map(m=><tr key={m.symbol} className={symbol===m.symbol?"selected":""} onClick={()=>select(m.symbol)}><td><button className="tl-ticker" onClick={()=>select(m.symbol)}>{m.symbol.replace(/USDT$/,"")} <small>USDT</small></button></td><td dir="ltr">{num(m.mark)}</td><td><Spark values={m.series}/></td><td><span className={"tl-phase "+m.stage}>{stages[m.stage]} {direction(m.side)}</span></td></tr>)}</tbody></table>{!all.length&&<p className="tl-empty">{markets.length?"نمادی با این فیلتر پیدا نشد":"در انتظار دادهٔ بازارها"}</p>}</div></section>
  <aside className="tl-panel"><header><strong dir="ltr">{symbol}</strong><span>کندل یک‌ساعته</span></header><div className="tl-quote"><b dir="ltr">{num(active?.mark)} <small>USDT</small></b><span>{active&&stages[active.stage]} {direction(r?.position?.side??r?.setup?.side??active?.side)}</span></div>
  {r?<><CandleChart report={r}/><div className="tl-zone-info"><small>Structural V2.4 · {r.history_bars??0} کندل بررسی‌شده</small>
    {([r.zones?.LOW,r.zones?.HIGH].filter((z):z is Zone=>!!z)).map(z=><div className="tl-zone" key={z.kind}>
      <strong style={{color:z.kind==="HIGH"?"#a5a1ff":"#45ddba"}}>{z.kind==="HIGH"?"مقاومت نزولی":"حمایت صعودی"} · {z.confirmed?"تأیید واکنش":"کاندید"}</strong>
      <span dir="ltr">{z.score}/100 · {Math.abs(z.angle)}° · {z.span} bars · ±{num(z.half_width)} · {z.clusters.length} clusters</span>
      <small>واکنش خوشه‌ها (ATR): {z.clusters.map(c=>num(c.reaction_atr)).join(" / ")}</small>
    </div>)}
    {!r.zones?.LOW&&!r.zones?.HIGH&&<small>ناحیه معتبر ساختاری پیدا نشد.</small>}
    </div></>:<p className="tl-empty">در حال دریافت چارت</p>}
  <div className="tl-levels">{[[r?.setup?.side==="SHORT"?"کف ورود":"سطح ورود",r?.setup?.trough??r?.setup?.peak??r?.position?.entry],["حد ضرر",r?.position?.stop],["هدف",r?.position?.target]].map(([l,v])=><div key={String(l)}><span>{l}</span><b dir="ltr">{num(v as number|undefined)}</b></div>)}</div>
  {r?.position?.first_entry!=null&&<div className="tl-levels">{[["ورود اول (۱۰ تتر)",r.position.first_entry],["ورود دوم (۱۵ تتر)",r.position.second_entry??r.position.limit_price],["وضعیت ورود دوم",r.position.second_entry!=null?"انجام شد":r.position.pending_margin?"لیمیت فعال":"لغو / غیرفعال"]].map(([l,v])=><div key={String(l)}><span>{l}</span><b dir="ltr">{typeof v==="string"?v:num(v as number|null|undefined)}</b></div>)}</div>}
  <section className="tl-trades"><h2>معاملات این نماد</h2>{trades.length?<div className="tl-scroll"><table><thead><tr>{["ورود (تهران)","جهت","قیمت ورود","خروج","خالص (تتر)"].map(t=><th key={t}>{t}</th>)}</tr></thead><tbody>{trades.map(t=><tr key={t.opened}><td>{stamp(t.opened)}</td><td>{direction(t.side??"LONG")}</td><td>{num(t.entry)}</td><td>{t.exit===undefined?"باز":num(t.exit)}</td><td>{num(t.net)}</td></tr>)}</tbody></table></div>:<p>هنوز معامله‌ای برای این نماد ثبت نشده است.</p>}</section></aside></div></section>;
}
