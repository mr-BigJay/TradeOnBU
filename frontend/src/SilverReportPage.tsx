import { useEffect, useState } from "react";
import { apiFetch } from "./api";
import "./goldReport.css";

type EventRow = {id:number; tick_ms:number; event:string; sign?:number; entry?:number; sl?:number};
type Report = {timestamp:number|null; counts:Record<string,number>; events:EventRow[]};
const labels:Record<string,string> = {setup:"ستاپ", expired:"منقضی", filled:"ورود شبیه‌سازی‌شده", closed:"خروج شبیه‌سازی‌شده"};
const date = (ms:number) => new Date(ms).toLocaleString("fa-IR",{timeZone:"Asia/Tehran"});

export function SilverReportPage() {
  const [data,setData] = useState<Report|null>(null);
  const [error,setError] = useState(false);
  useEffect(()=>{
    let active=true;
    let timer:number;
    async function update() {
      try {
        const result = await apiFetch("/api/gui/silver/report");
        if(active){setData(result); setError(false);}
      } catch { if(active)setError(true); }
      finally { if(active)timer=window.setTimeout(update,15000); }
    }
    void update();
    return ()=>{active=false;window.clearTimeout(timer);};
  },[]);
  const stamp=data?.timestamp;
  const fresh=!!stamp && Math.abs(Date.now()/1000-stamp)<120;
  return <section className="gold-report" dir="rtl">
    <header className="gold-head"><div className="gold-brand"><b aria-hidden="true">Ag</b><div><h1>ربات نقره آلپاری</h1><p><bdi>XAGUSD_i</bdi> · معاملات شبیه‌سازی‌شده</p></div></div>
      <div className="gold-sync"><strong>{error?"خطای دریافت گزارش":!data?"در حال دریافت":!stamp?"در انتظار گزارش اولیه":fresh?"گزارش به‌روز":"گزارش قدیمی"}</strong>
      {stamp&&<p>آخرین گزارش · {date(stamp*1000)}</p>}</div></header>
    {stamp && data && <><div className="gold-metrics">{Object.entries(data.counts).map(([key,n])=><article className="gold-metric" key={key}><span>{labels[key]??key}</span><strong>{n.toLocaleString("fa-IR")}</strong></article>)}</div>
    <section className="gold-list"><h2>آخرین رویدادهای نقره</h2>{data.events.length?<div className="gold-scroll"><table><thead><tr>{["زمان تهران","رویداد","جهت","قیمت ورود ستاپ","حد ضرر"].map(h=><th key={h}>{h}</th>)}</tr></thead>
    <tbody>{data.events.map(e=><tr key={e.id}><td>{date(e.tick_ms)}</td><td>{labels[e.event]??e.event}</td><td>{e.sign===1?"خرید":e.sign===-1?"فروش":"—"}</td><td>{e.entry??"—"}</td><td>{e.sl??"—"}</td></tr>)}</tbody></table></div>:<p>هنوز رویدادی ثبت نشده است.</p>}</section></>}
  </section>;
}
