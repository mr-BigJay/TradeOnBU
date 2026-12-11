import { useEffect, useState } from "react";
import { apiFetch } from "./api";

type Trade = {
  side?:"LONG"|"SHORT"; opened:number; ended?:number; entry:number;
  exit?:number; net?:number|null; reason?:string; quote_price?:number|null;
  quote_at?:number|null; quote_status?:"live"|"unavailable";
};
type Journal = {symbol:string;position:Trade|null;closed:Trade[];total:number;page:number;pages:number;page_size:number};
const num=(n:number|undefined|null)=>n==null||!Number.isFinite(n)?"—":n.toLocaleString("en-US",{maximumSignificantDigits:8});
const date=(t:number)=>new Date(t).toLocaleString("fa-IR",{timeZone:"Asia/Tehran",year:"numeric",month:"short",day:"numeric",hour:"2-digit",minute:"2-digit"});
const money=(n:number)=> (n>0?"+":"")+n.toLocaleString("en-US",{minimumFractionDigits:2,maximumFractionDigits:2});
function Net({value}:{value?:number|null}){
  return <strong dir="ltr" className={value==null?"tl-net-neutral":value>0?"tl-net-positive":value<0?"tl-net-negative":"tl-net-neutral"}>{value==null||!Number.isFinite(value)?"—":money(value)}</strong>;
}
function Side({trade}:{trade:Trade}){
  return <strong dir="ltr" className={trade.side==="SHORT"?"tl-net-negative":"tl-net-positive"}>{trade.side??"LONG"}</strong>;
}

export function TrendlineTradeHistory({symbol}:{symbol:string}){
  const [page,setPage]=useState(1),[journal,setJournal]=useState<Journal|null>(null),[failed,setFailed]=useState(false);
  useEffect(()=>{
    let live=true,timer:ReturnType<typeof setTimeout>;
    async function refresh(){
      let delay=5000;
      try{
        const data:Journal=await apiFetch("/api/gui/trendline/trades?symbol="+encodeURIComponent(symbol)+"&page="+page);
        if(!live)return;
        setJournal(data);setFailed(false);
        delay=data.position?5000:30000;
      }catch{
        if(!live)return;
        setFailed(true);
      }finally{
        if(live)timer=setTimeout(refresh,delay);
      }
    }
    void refresh();
    return()=>{live=false;clearTimeout(timer);};
  },[symbol,page]);
  const data=journal?.symbol===symbol?journal:null;
  const p=data?.position;
  const displayedPage=data?.page??page,pages=data?.pages??1;
  const pageReady=!!data&&data.page===Math.min(page,pages);
  const liveNet=!failed&&p?.quote_status==="live"?p.net:null;
  const nav=(next:number)=>setPage(Math.max(1,Math.min(pages,next)));
  return <section className="tl-trades tl-journal">
    <h2>پوزیشن باز این نماد</h2>
    {failed&&<p className="tl-journal-warning" role="status">دریافت اطلاعات لحظه‌ای ناموفق بود؛ سود خالص زنده تا اتصال مجدد نمایش داده نمی‌شود.</p>}
    {!data?<p>در حال دریافت معاملات…</p>:p?<><div className="tl-scroll"><table aria-label="پوزیشن باز"><thead><tr>{["ورود (تهران)","جهت","قیمت ورود","قیمت فعلی","خالص (تتر)"].map(t=><th key={t}>{t}</th>)}</tr></thead><tbody><tr>
      <td>{date(p.opened)}</td><td><Side trade={p}/></td><td dir="ltr">{num(p.entry)}</td>
      <td dir="ltr">{!failed&&p.quote_status==="live"?num(p.quote_price):"—"}</td>
      <td className="tl-open-net"><Net value={liveNet}/></td>
    </tr></tbody></table></div>
    <div className="tl-journal-live-note">
      <span className={!failed&&p.quote_status==="live"?"tl-net-positive":"tl-net-neutral"}>{!failed&&p.quote_status==="live"?"● قیمت لحظه‌ای · به‌روزرسانی هر ۵ ثانیه":"قیمت لحظه‌ای در دسترس نیست"}</span>
      <span>{!failed&&p.quote_status==="live"&&p.quote_at?date(p.quote_at):""}</span>
    </div><small className="tl-journal-caption">خالص تخمینی در صورت خروج با قیمت فعلی، با کسر هزینه ورود و خروج طبق مدل معاملات آزمایشی ربات؛ سود تحقق‌یافته نیست.</small></>:<p>پوزیشن بازی برای این نماد وجود ندارد.</p>}
    <div className="tl-journal-heading"><h2>سابقه پوزیشن‌های بسته‌شده</h2><span>{data?data.total.toLocaleString("fa-IR")+" معامله":""}</span></div>
    {!data||!pageReady?<p>در حال دریافت صفحه…</p>:data.closed.length?<div className="tl-scroll"><table aria-label="سابقه معاملات"><thead><tr>{["ورود (تهران)","جهت","قیمت ورود","قیمت خروج","خالص (تتر)"].map(t=><th key={t}>{t}</th>)}</tr></thead><tbody>{data.closed.map((t,i)=><tr key={t.opened+":"+t.ended+":"+i}>
      <td>{date(t.opened)}<small className="tl-journal-ended">{t.ended?date(t.ended):""}</small></td>
      <td><Side trade={t}/></td><td dir="ltr">{num(t.entry)}</td><td dir="ltr">{num(t.exit)}{t.reason&&<small className="tl-journal-ended">{t.reason}</small>}</td><td><Net value={t.net}/></td>
    </tr>)}</tbody></table></div>:<p>هنوز معامله بسته‌شده‌ای برای این نماد ثبت نشده است.</p>}
    {data&&data.total>0&&<nav className="tl-journal-pagination" aria-label="صفحه‌بندی معاملات">
      <button type="button" disabled={!pageReady||displayedPage<=1} onClick={()=>nav(1)}>اول</button>
      <button type="button" disabled={!pageReady||displayedPage<=1} onClick={()=>nav(displayedPage-1)}>قبلی</button>
      <span>صفحه {displayedPage.toLocaleString("fa-IR")} از {pages.toLocaleString("fa-IR")}</span>
      <button type="button" disabled={!pageReady||displayedPage>=pages} onClick={()=>nav(displayedPage+1)}>بعدی</button>
      <button type="button" disabled={!pageReady||displayedPage>=pages} onClick={()=>nav(pages)}>آخر</button>
      <small>{((displayedPage-1)*10+1).toLocaleString("fa-IR")}–{Math.min(displayedPage*10,data.total).toLocaleString("fa-IR")} از {data.total.toLocaleString("fa-IR")}</small>
    </nav>}
  </section>;
}
