import { useEffect, useState } from "react";
import { apiFetch } from "./api";

type Point = [number, number];
type Trade = {opened:number; side:string; entry:number; stop:number; target:number; exit?:number; reason?:string; net?:number};
type Report = {ready:true; cursor:number; prices:Point[]; lines:Record<string,Point[] | null>; position:Trade|null; closed:Trade[]} | {ready:false};
const price = (n:number) => n.toLocaleString("fa-IR",{maximumSignificantDigits:8});
const hour = 3600000;

export function TrendlinePage() {
  const [symbol,setSymbol] = useState("BTCUSDT");
  const [summary,setSummary] = useState<{balance:number;equity:number;reserved:number;free:number;positions:number}>();
  const [stocks,setStocks] = useState<string[]>([]);
  const [issue,setIssue] = useState("");
  const [universe,setUniverse] = useState<string[]>([]);
  const [report,setReport] = useState<Report>();
  const [error,setError] = useState(false);
  useEffect(()=>{
    let live=true;
    setReport(undefined);
    async function refresh(){
      try {const r=await apiFetch("/api/gui/trendline?symbol="+encodeURIComponent(symbol)); if(live){const names:string[]=[...r.symbols,...r.retired];
        setUniverse(names);setSummary(r.account);setStocks(r.groups?.stocks || []);setIssue(r.error || "");
        if(names.length && !names.includes(symbol))setSymbol(names[0]);
        setReport(r);setError(false);}}
      catch {if(live)setError(true);}
    }
    void refresh();
    const timer=setInterval(refresh,60000);
    return ()=>{live=false;clearInterval(timer);};
  },[symbol]);
  const title=<><h1>ترندلاین</h1><p>پیپر زنده · یک‌ساعته · مارجین ۲۵ تتر · اهرم ۵×</p>{summary && <p>موجودی {price(summary.balance)} · ارزش حساب {price(summary.equity)} · مارجین درگیر {price(summary.reserved)} · آزاد {price(summary.free)} تتر · {summary.positions} پوزیشن باز</p>}{issue && <p role="alert">دریافت دادهٔ این نماد نیاز به بررسی دارد.</p>}<label>بازار <select value={symbol} onChange={e=>{setReport(undefined);setSymbol(e.target.value);}}>{universe.map(s=><option key={s}>{s} {stocks.includes(s)?"· سهام":""}</option>)}</select></label></>;
  if(!report?.ready)return <section>{title}<p>{error?"دریافت گزارش ناموفق بود": "در انتظار دادهٔ کندل‌های یک‌ساعته"}</p></section>;
  const points=report.prices, first=points[0][0], last=report.cursor;
  const lines=Object.entries(report.lines).flatMap(([kind,line])=>{
    if(!line)return [];
    const [[a,p],[b,q]]=line;
    const value=(t:number)=>p+(q-p)*(t-a)/(b-a);
    const start=Math.max(first,a);
    return [{kind,start,p:value(start),q:value(last)}];
  });
  const values=[...points.map(p=>p[1]),...lines.flatMap(l=>[l.p,l.q])];
  const lo=Math.min(...values),hi=Math.max(...values);
  const x=(t:number)=>10+780*(t-first)/Math.max(1,last-first);
  const y=(v:number)=>190-180*(v-lo)/Math.max(1,hi-lo);
  const trades=report.position?[report.position,...report.closed]:report.closed;
  return <section dir="rtl">{title}<p>{symbol} · بیت‌یونیکس · یک‌ساعته · معاملات آزمایشی</p>
    <p>آخرین بسته‌شدن کندل به وقت تهران {new Date(last+hour).toLocaleString("fa-IR",{timeZone:"Asia/Tehran"})}</p>
    {(error || Date.now()>last+2*hour+300000) && <p role="alert">گزارش به‌روز نیست.</p>}
    <svg viewBox="0 0 800 200" style={{width:"100%",background:"#101a29"}} role="img" aria-label="قیمت بسته‌شدن و خطوط روند فعال">
      <polyline fill="none" stroke="#cfdaea" strokeWidth="2" points={points.map(([t,v])=>x(t)+","+y(v)).join(" ")}/>
      {lines.map(l=><line key={l.kind} x1={x(l.start)} x2={x(last)} y1={y(l.p)} y2={y(l.q)} stroke={l.kind==="HIGH"?"#ff827e":"#57d9a2"} strokeWidth="2"/>)}
    </svg>
    <p>{lines.length?lines.map(l=>(l.kind==="HIGH"?"مقاومت نزولی":"حمایت صعودی")+" "+price(l.q)).join(" · "):"در انتظار دو پیوت معتبر برای رسم خط"}</p>
    <h2>معاملات شکست</h2>{trades.length===0?<p>هنوز معامله‌ای ثبت نشده است.</p>:<div style={{overflowX:"auto"}}><table><thead><tr>{["زمان ورود (تهران)","جهت","ورود","استاپ","هدف","خروج","سود خالص (تتر)"].map(s=><th key={s}>{s}</th>)}</tr></thead>
    <tbody>{trades.map(t=><tr key={t.opened}><td>{new Date(t.opened).toLocaleString("fa-IR",{timeZone:"Asia/Tehran"})}</td><td>{t.side==="LONG"?"خرید":"فروش"}</td><td>{price(t.entry)}</td><td>{price(t.stop)}</td><td>{price(t.target)}</td><td>{t.exit===undefined?"باز":price(t.exit)+" "+t.reason}</td><td>{t.net===undefined?"—":price(t.net)}</td></tr>)}</tbody></table></div>}
  </section>;
}
