import {useEffect, useState} from "react";
import {apiFetch} from "./api";
import "./marketHub.css";

type Row = {symbol:string;kind:"crypto"|"stock"|"etf";rank:number;cap:number;latest:Record<string,number|null>;errors:string[]};
type Status = {enabled:boolean;healthy:boolean;stamp:number;markets:Row[];error?:string;counts:Record<string,number>};
const steps:Record<string,number>={"1m":1,"5m":5,"15m":15,"30m":30,"1h":60,"2h":120,"4h":240,"1d":1440};
const labels={crypto:"ارز",stock:"سهام",etf:"ETF"};
const date=(t:number)=>t?new Date(t).toLocaleString("fa-IR",{timeZone:"Asia/Tehran",month:"short",day:"numeric",hour:"2-digit",minute:"2-digit"}):"—";
const money=new Intl.NumberFormat("en-US",{style:"currency",currency:"USD",notation:"compact",maximumFractionDigits:2});

export function MarketHubPage(){
  const [data,setData]=useState<Status>(),[error,setError]=useState(false);
  const [query,setQuery]=useState(""),[frame,setFrame]=useState("1h");
  useEffect(()=>{
    let active=true;
    async function refresh(){
      try{
        const result:Status=await apiFetch("/api/gui/market-hub");
        if(active){setData(result);setError(false);}
      }catch{if(active)setError(true);}
    }
    refresh();
    const id=setInterval(refresh,30000);
    return ()=>{active=false;clearInterval(id);};
  },[]);
  const rows=data?.markets??[];
  const duration=steps[frame]*60000;
  return <section className="mdh" dir="rtl">
    <header><div><small>BITUNIX · MARKET DATA</small><h1>مرکز داده بازار</h1></div>
      <strong>{error?"ارتباط قطع است":!data?"در حال دریافت":!data.healthy?"رتبه‌بندی در دسترس نیست":data.enabled?"دریافت مشترک فعال":"پیش‌نمایش"}</strong></header>
    <div className="mdh-grid">{[["ارز دیجیتال",rows.filter(r=>r.kind==="crypto").length+" / 30"],["سهام و ETF",rows.filter(r=>r.kind!=="crypto").length+" / 30"],["درخواست به صرافی",data?.counts.upstream??0],["پاسخ از حافظه",data?.counts.hits??0]].map(([label,n])=><div key={label}>{label}<b dir="ltr">{n}</b></div>)}</div>
    <p>آخرین رتبه‌بندی هفتگی بر اساس ارزش بازار · {date((data?.stamp??0)*1000)} به وقت تهران</p>
    {data?.error&&<p role="alert">خطای دریافت رتبه‌ها · <bdi>{data.error}</bdi></p>}
    <header><input aria-label="جستجوی نماد" placeholder="جستجوی نماد" value={query} onChange={e=>setQuery(e.target.value)}/>
      <select aria-label="بازه کندل" dir="ltr" value={frame} onChange={e=>setFrame(e.target.value)}>{Object.keys(steps).map(f=><option key={f}>{f}</option>)}</select></header>
    <div className="mdh-scroll"><table><thead><tr>{["رتبه","نماد","نوع","ارزش بازار","آخرین بسته‌شدن ذخیره‌شده","وضعیت"].map(t=><th key={t}>{t}</th>)}</tr></thead>
    <tbody>{rows.filter(r=>r.symbol.includes(query.trim().toUpperCase())).map(r=>{
      const t=r.latest[frame],close=t?t+duration:0;
      const ok=!error&&!r.errors.includes(frame)&&close===Math.floor(Date.now()/duration)*duration;
      return <tr key={r.symbol}><td>{r.rank}</td><td dir="ltr">{r.symbol}</td><td>{labels[r.kind]}</td><td dir="ltr">{money.format(r.cap)}</td><td>{date(close)}</td>
      <td className={ok?"mdh-ok":""}>{error?"نامشخص":r.errors.includes(frame)?"خطا":ok?"به‌روز":!close?"در انتظار داده":r.kind==="crypto"?"قدیمی":"وقفه یا تعطیلی"}</td></tr>;
    })}</tbody></table></div>
    <p>شمارنده‌ها از زمان شروع سرویس محاسبه می‌شوند. زمان‌ها مربوط به کندل بسته هستند.</p>
  </section>;
}
