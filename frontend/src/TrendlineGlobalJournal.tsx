import { useEffect,useState } from "react";
import { apiFetch } from "./api";

type Trade={symbol:string;status:"open"|"closed";side:"LONG"|"SHORT"|null;opened:number;ended:number|null;entry:number;stop:number|null;target:number|null;exit:number|null;net:number|null;reason:string|null;quote_price:number|null};
type Journal={ready:boolean;items:Trade[];counts:{all:number;open:number;closed:number};total:number;page:number;pages:number;page_size:number;checked?:number};
const num=(n:number|null|undefined)=>n==null||!Number.isFinite(n)?"—":n.toLocaleString("en-US",{maximumSignificantDigits:8});
const date=(t:number|null|undefined)=>t?new Date(t).toLocaleString("fa-IR",{timeZone:"Asia/Tehran",year:"numeric",month:"short",day:"numeric",hour:"2-digit",minute:"2-digit"}):"—";
const statuses=[["all","همه پوزیشن‌ها"],["open","باز"],["closed","بسته‌شده"]] as const;
type Status=typeof statuses[number][0];
export function TrendlineGlobalJournal({onSelect}:{onSelect:(symbol:string)=>void}){
  const [status,setStatus]=useState<Status>("all"),[query,setQuery]=useState(""),[side,setSide]=useState("all"),[page,setPage]=useState(1);
  const [result,setResult]=useState<{key:string;data:Journal}|null>(null),[failed,setFailed]=useState(false);
  const key=JSON.stringify([status,query,side,page]);
  useEffect(()=>{
    let live=true,timer:ReturnType<typeof setTimeout>;
    async function refresh(){
      try{
        const params=new URLSearchParams({status,query,side,page:String(page)});
        const data:Journal=await apiFetch("/api/gui/trendline/journal?"+params.toString());
        if(live){setResult({key,data});setFailed(false);}
      }catch{if(live)setFailed(true);}
      finally{if(live)timer=setTimeout(refresh,15000);}
    }
    void refresh();return()=>{live=false;clearTimeout(timer);};
  },[key,status,query,side,page]);
  const data=result?.key===key?result.data:null;
  const counts=result?.data.counts;
  const navigate=(p:number)=>setPage(Math.max(1,Math.min(data?.pages??1,p)));
  return <section className="tl-panel tl-global-journal tl-journal" id="trendline-all-trades">
    <header><div><h2>تاریخچه تمام پوزیشن‌های ترندلاین</h2><small>همه نمادها · حساب آزمایشی · شامل نمادهای خارج از اسکن</small></div><span>{data?.checked? "آخرین اسکن: "+date(data.checked*1000):""}</span></header>
    <div className="tl-tools">
      <div>{statuses.map(([s,label])=><button type="button" key={s} aria-pressed={status===s} onClick={()=>{setStatus(s);setPage(1);}}>{label} {counts?.[s]??"—"}</button>)}</div>
      <input value={query} maxLength={40} onChange={e=>{setQuery(e.target.value);setPage(1);}} aria-label="جستجوی نماد معاملات" placeholder="جستجوی نماد"/>
      <select aria-label="جهت معامله" value={side} onChange={e=>{setSide(e.target.value);setPage(1);}}><option value="all">همه جهت‌ها</option><option value="LONG">LONG</option><option value="SHORT">SHORT</option></select>
    </div>
    {failed&&<p className="tl-journal-warning" role="status">خطای دریافت تاریخچه؛ ارقام قبلی ممکن است قدیمی باشند.</p>}
    {!data?<p className="tl-empty">در حال دریافت تاریخچه…</p>:!data.ready?<p className="tl-empty">فایل معاملات هنوز آماده نیست.</p>:data.items.length?<div className="tl-scroll"><table aria-label="تمام پوزیشن‌های ترندلاین"><thead><tr>{["نماد","وضعیت","جهت","زمان ورود","ورود","SL","TP","فعلی / خروج","زمان خروج","علت خروج","خالص (USDT)"].map(t=><th key={t}>{t}</th>)}</tr></thead><tbody>
      {data.items.map((t,i)=><tr key={t.symbol+":"+t.opened+":"+t.ended+":"+i}>
        <td><button type="button" className="tl-journal-symbol" onClick={()=>onSelect(t.symbol)}>{t.symbol}</button></td>
        <td>{t.status==="open"?"باز":"بسته‌شده"}</td><td dir="ltr" className={t.side==="SHORT"?"tl-net-negative":"tl-net-positive"}>{t.side??"—"}</td>
        <td>{date(t.opened)}</td><td dir="ltr">{num(t.entry)}</td><td dir="ltr">{num(t.stop)}</td><td dir="ltr">{num(t.target)}</td>
        <td dir="ltr">{num(t.status==="open"?t.quote_price:t.exit)}</td><td>{date(t.ended)}</td><td dir="ltr">{t.reason??"—"}</td>
        <td dir="ltr" className={t.net==null?"tl-net-neutral":t.net>0?"tl-net-positive":t.net<0?"tl-net-negative":"tl-net-neutral"}>{t.net==null||!Number.isFinite(t.net)?"—":(t.net>0?"+":"")+t.net.toFixed(2)}{t.status==="open"&&<small className="tl-journal-ended">تخمینی</small>}</td>
      </tr>)}
    </tbody></table></div>:<p className="tl-empty">پوزیشن مطابق فیلترها ثبت نشده است.</p>}
    {data&&data.total>0&&<nav className="tl-journal-pagination" aria-label="صفحه‌بندی کل معاملات">
      <button type="button" disabled={data.page<=1} onClick={()=>navigate(1)}>اول</button>
      <button type="button" disabled={data.page<=1} onClick={()=>navigate(data.page-1)}>قبلی</button>
      <span>{data.page} / {data.pages} · {data.total} پوزیشن</span>
      <button type="button" disabled={data.page>=data.pages} onClick={()=>navigate(data.page+1)}>بعدی</button>
      <button type="button" disabled={data.page>=data.pages} onClick={()=>navigate(data.pages)}>آخر</button>
    </nav>}
    <p className="tl-global-note">سود و زیان معاملات بسته‌شده از گزارش ثبت‌شده ربات است. سود باز با قیمت آخرین اسکن و هزینه مدل آزمایشی تخمین زده می‌شود. فقط معاملات موجود در تاریخچه ذخیره‌شده ربات نمایش داده می‌شوند.</p>
  </section>;
}
