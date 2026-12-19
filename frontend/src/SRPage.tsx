import { useEffect, useState, type CSSProperties } from "react";
import { apiFetch } from "./api";
import { SRChart, num, zoneColor, type Bar, type Zone } from "./SRChart";
import "./trendline.css";
import "./sr.css";

type Market={symbol:string;group:string;rank:number;price:number;turnover:number;zones:Zone[];error?:string;pending?:boolean;last_closed?:number};
type Trade={ended?:number;exit?:number;symbol:string;status:"open"|"waiting"|"closed";error?:string;time:number;expires:number;side:string;entry:number;target:number;stop:number;mode:string;result:number;reason:string;zone:{sign:number;low:number;high:number;state:string;tests:number}};
type Report={symbol_history?:Trade[];paper?:Trade[];model_version?:string;progress?:{done:number;total:number;scanning:boolean};ready:boolean;checked?:number;markets:Market[];symbol?:string;detail?:{candles?:Bar[];zones?:Zone[];error?:string}};
const pct=(n:number)=>n.toFixed(2)+"%";
const stamp=(ms:number)=>new Date(ms).toLocaleString("fa-IR",{timeZone:"Asia/Tehran",month:"short",day:"numeric",hour:"2-digit",minute:"2-digit"});
const emptyBars:Bar[]=[],emptyZones:Zone[]=[];
export function SRPage(){
  const [frame,setFrame]=useState("1h"),[symbol,setSymbol]=useState("");
  const [report,setReport]=useState<Report|null>(null),[loaded,setLoaded]=useState(""),[error,setError]=useState(""),[query,setQuery]=useState("");
  const [group,setGroup]=useState("all"),[near,setNear]=useState(false),[wide,setWide]=useState(false),[chartShare,setChartShare]=useState(67);
  const [picked,pick]=useState<number|null>(null);
  const history=report?.symbol===symbol ? report.symbol_history??[] : [];
  const review=history.find(t=>t.time===picked);
  const requestKey=frame+":"+symbol;
  useEffect(()=>{
    let active=true;
    async function load(){
      try{
        const r:Report=await apiFetch("/api/gui/sr?frame="+frame+"&symbol="+encodeURIComponent(symbol));
        if(!active)return;
        setReport(r);setLoaded(requestKey);setError("");
        if(r.markets.length&&!r.markets.some(m=>m.symbol===symbol))setSymbol(r.markets[0].symbol);
      }catch(e){if(active)setError(e instanceof Error?e.message:String(e));}
    }
    void load();const timer=window.setInterval(load,30000);
    return()=>{active=false;window.clearInterval(timer);};
  },[frame,symbol,requestKey]);
  const rows=report?.markets??[], selected=rows.find(m=>m.symbol===symbol);
  const detail=loaded===requestKey&&report?.symbol===symbol?report.detail:undefined;
  const visible=rows.filter(m=>(group==="all"||m.group===group)&&m.symbol.includes(query.trim().toUpperCase())&&(!near||m.zones.some(z=>z.distance<=1)));
  const zones=detail?.zones??emptyZones, bars=detail?.candles??emptyBars;
  const local=(z:Zone)=>z.display_scope!=="context";
  const valid=rows.filter(m=>!m.error&&!m.pending).length;
  const progress=report?.progress;
  return <section className="tl sr-page" dir="rtl">
    <header className="tl-head"><div><small>BITUNIX / MARKET STRUCTURE</small><h1>اسکنر S&amp;R {report?.model_version&&<small>V{report.model_version}</small>}</h1></div><div className="tl-status">{error?"خطای دریافت گزارش":progress?.scanning?"در حال اسکن":report?.checked?(Date.now()/1000-report.checked>1800?"گزارش قدیمی":"آخرین اسکن")+" · "+stamp(report.checked*1000):"در انتظار گزارش"}</div></header>
    <div className="tl-stats sr-stats">{[["نمادها",rows.length+"/60"],["ارزها",rows.filter(m=>m.group==="other").length+"/30"],["سهام و ETF",rows.filter(m=>m.group==="stocks").length+"/30"],["داده معتبر",valid],["نزدیک ناحیه (۱٪)",rows.filter(m=>m.zones.some(z=>z.distance<=1)).length],["حمایت‌ها",rows.reduce((n,m)=>n+m.zones.filter(z=>z.kind==="support").length,0)],["مقاومت‌ها",rows.reduce((n,m)=>n+m.zones.filter(z=>z.kind==="resistance").length,0)]].map(([label,value])=><div key={label}><span>{label}</span><b dir="ltr">{value}</b></div>)}</div>
    {progress?.scanning&&<div className="sr-progress"><span>پیشرفت اسکن · {progress.done}/{progress.total} تایم‌فریم</span><progress max={Math.max(1,progress.total)} value={progress.done}/></div>}
    {error&&<p className="sr-error" role="alert">{error}</p>}
    <div className={"sr-layout"+(wide?" sr-wide":"")} style={{"--sr-market":(100-chartShare)+"fr","--sr-chart":chartShare+"fr"} as CSSProperties}>
      <section className="tl-panel sr-markets"><header><h2>بازارها</h2><span>{visible.length} نماد · رتبه هر گروه</span></header>
        <div className="tl-tools"><div>{[["all","همه"],["other","ارزها / سایر"],["stocks","سهام و ETF"]].map(([g,label])=><button type="button" aria-pressed={group===g} key={g} onClick={()=>setGroup(g)}>{label}</button>)}</div><input value={query} onChange={e=>setQuery(e.target.value)} aria-label="جستجوی نماد" placeholder="جستجوی نماد"/><label className="sr-near"><input type="checkbox" checked={near} onChange={e=>setNear(e.target.checked)}/> فقط نزدیک ناحیه</label></div>
        <div className="tl-scroll sr-scroll"><table><thead><tr><th>رنک</th><th>نماد</th><th>قیمت اسکن</th><th>حمایت %</th><th>مقاومت %</th></tr></thead><tbody>{visible.map(m=>{const s=m.zones.find(z=>z.kind==="support"&&local(z)),r=m.zones.find(z=>z.kind==="resistance"&&local(z));return <tr key={m.symbol} className={symbol===m.symbol?"selected":""} onClick={()=>{pick(null);setSymbol(m.symbol)}}><td>{m.rank}</td><td><button type="button" className="tl-ticker" onClick={()=>{pick(null);setSymbol(m.symbol)}}>{m.symbol.replace(/USDT$/,"")} <small>USDT</small></button><small className="sr-market-kind">{m.pending?"در انتظار اسکن":m.error?"داده نامعتبر":m.group==="stocks"?"Stock perp":""}</small></td><td dir="ltr">{num(m.price)}</td><td className="sr-green" dir="ltr">{s?pct(s.distance):"—"}</td><td className="sr-red" dir="ltr">{r?pct(r.distance):"—"}</td></tr>})}</tbody></table>{!visible.length&&<p className="tl-empty">نمادی برای نمایش وجود ندارد.</p>}</div>
      </section>
      <section className="tl-panel sr-chart-panel"><header><strong dir="ltr">{symbol||"—"}</strong><div className="tl-tools sr-tf"><div>{["1h","4h","1d"].map(tf=><button type="button" aria-pressed={tf===frame} key={tf} onClick={()=>{pick(null);setFrame(tf)}}>{tf.toUpperCase()}</button>)}</div></div><label className="tl-width-control">عرض چارت <input type="range" min="50" max="80" step="5" value={chartShare} disabled={wide} onChange={e=>setChartShare(Number(e.target.value))}/></label><button type="button" className="tl-expand" aria-pressed={wide} onClick={()=>setWide(!wide)}>{wide?"نمای معمولی":"نمای عریض ⛶"}</button></header>
        <div className="tl-quote"><b dir="ltr">{num(selected?.price)} <small>USDT</small></b><span>{bars.length} کندل · {frame.toUpperCase()} {frame==="1h"&&bars.length>0&&" · "+Math.min(90,Math.round((bars[bars.length-1][0]-bars[0][0]+3600000)/86400000))+" روز تقویمی"}</span></div>
        {detail?.error&&<p className="sr-error">{detail.error}</p>}
        {review&&<div className="sr-review" role="status">
          <span>{review.zone.sign===1?"حمایت":"مقاومت"} <bdi>{num(review.zone.low)} – {num(review.zone.high)}</bdi> · ورود {stamp(review.time)}
          {review.ended&&<> · خروج {stamp(review.ended)} · <bdi>{review.reason} {num(review.exit)}</bdi></>}</span>
          <button type="button" onClick={()=>pick(null)}>بازگشت به چارت زنده</button>
        </div>}
        <SRChart review={review} position={review??report?.paper?.find(p=>p.symbol===symbol&&p.status==="open")} key={symbol+":"+frame+":"+(review?.time??"live")} symbol={symbol} frame={frame} bars={bars} zones={zones}/>
        {!review&&zones.some(z=>z.flip_watch)&&<div className="tl-empty">نقطه، منشأ ناحیه · خط عمودی، شکست · <span style={{color:"#f59e0b"}}>نارنجی، مقاومت احتمالی</span> · <span style={{color:"#60a5fa"}}>آبی، حمایت احتمالی</span> · پس از تأیید با برچسب FLIP · فقط برای مشاهده</div>}
        <div className="sr-history">
          <strong>آخرین ستاپ‌های <bdi>{symbol} · 1H</bdi></strong>
          {history.length===0 ? <p>{report?.symbol===symbol?"هنوز معامله‌ای برای این نماد ثبت نشده.":"در حال دریافت سوابق…"}</p> :
          <div className="sr-cards">{history.map(t=><button type="button" key={t.time} aria-pressed={picked===t.time}
            onClick={()=>{setFrame("1h");pick(t.time===picked?null:t.time)}}>
            <span><b className={t.side==="LONG"?"sr-green":"sr-red"}>{t.side}</b>
            <b dir="ltr" className={t.reason==="TP"?"sr-green":t.reason==="SL"?"sr-red":""}>{t.status==="open"?"باز":t.reason+" "+t.result+"R"}</b></span>
            <small>{stamp(t.time)} · {t.mode==="bounce"?"برگشت":"شکست"}</small>
            <span>ورود <bdi>{num(t.entry)}</bdi></span>
            <span dir="ltr"><b className="sr-red">SL {num(t.stop)}</b><b className="sr-green">TP {num(t.target)}</b></span>
          </button>)}</div>}
        </div>
      </section>
      <section className="tl-panel sr-levels"><header><h2>لیست حمایت و مقاومت</h2><span dir="ltr">{symbol||"—"} · {frame.toUpperCase()}</span></header>
        <div className="sr-zone-columns">{(["support","resistance"] as const).map(kind=><div key={kind} className="sr-zone-column"><h3 className={kind==="support"?"sr-green":"sr-red"}>{kind==="support"?"حمایت‌ها":"مقاومت‌ها"}</h3><div className="sr-zone-scroll"><table><thead><tr><th>محدوده قیمت</th><th>اعتبار</th><th>بازآزمایی</th><th>نوع / وضعیت</th><th>فاصله</th><th>نمایش</th><th>آخرین برخورد</th><th>تغییر نقش</th></tr></thead><tbody>{zones.filter(z=>z.kind===kind).map(z=><tr key={kind+":"+z.center}><td dir="ltr" style={{color:zoneColor(z)}}>{num(z.low)} – {num(z.high)}</td><td dir="ltr">{z.score}/100</td><td>{z.retests??Math.max(0,z.touches-1)}</td><td dir="ltr" title={z.displacement_atr!=null?"Displacement "+z.displacement_atr+" ATR"+(z.prominence_atr!=null?" · Prominence "+z.prominence_atr+" ATR":""):undefined}>{z.flip_watch?"Flip":z.structure_type==="external"?"External":z.structure_type==="internal"?"Internal":z.tier??"—"} / {z.state??"—"}{z.bos?" · BOS":""}</td><td dir="ltr">{pct(z.distance)}</td><td>{z.flip_watch?"فقط نمایش":z.display_scope==="context"?<span className="sr-context" title="دور از قیمت فعلی؛ پیش‌فرض فقط جدول">ساختاری دور</span>:z.display_reason==="external"?"ساختار اصلی":z.display_reason==="secondary"?"دوم":z.display_reason==="near"?"نزدیک":"فعال"}</td><td>{stamp(z.last)}</td><td>{z.flip_watch?<span style={{color:zoneColor(z)}}>{z.state==="Pending"?"در انتظار تأیید":"تأیید شده"} · منشأ {stamp(z.first)} · شکست {stamp(z.broken_at!)}</span>:z.flip?"بله":"—"}</td></tr>)}</tbody></table>{!zones.some(z=>z.kind===kind)&&<p className="tl-empty">{detail?"ناحیه معتبری پیدا نشد.":"در انتظار داده"}</p>}</div></div>)}</div>
      </section>
    </div>
    <section className="tl-panel sr-levels">
      <header><h2>ستاپ‌های آزمایشی · 1H</h2><span>باز و در انتظار · ۳۰ خروج اخیر</span></header>
      <p className="sr-foot">ورود فرضی در قیمت بسته‌شدن کندل تأیید · هدف ۲R · نتیجه بدون هزینه و لغزش</p>
      {!report?.paper?.length ? <p className="sr-foot">در انتظار واکنش به نواحی ثبت‌شده</p> :
      <div className="tl-scroll sr-scroll"><table><thead><tr>{["نماد","وضعیت","ستاپ","جهت","ناحیه","برخورد قبلی","ورود","استاپ","هدف","ورود / انقضا","نتیجه"].map(h=><th key={h}>{h}</th>)}</tr></thead>
      <tbody>{report.paper.map((p,i)=>{
        const waiting=p.status==="waiting";
        const side=waiting?(p.zone.sign===1?"SHORT":"LONG"):p.side;
        return <tr key={i}><td><button className="tl-ticker" disabled={!rows.some(m=>m.symbol===p.symbol)} onClick={()=>{setFrame("1h");setSymbol(p.symbol)}}>{p.symbol}</button></td>
          <td title={p.error}>{p.error?"خطای داده":waiting?"انتظار بازآزمایی":p.status==="open"?"باز":"بسته"}</td>
          <td>{p.mode==="bounce"?"برگشت":"شکست"}</td>
          <td className={side==="LONG"?"sr-green":"sr-red"}>{side}</td>
          <td dir="ltr">{num(p.zone.low)} – {num(p.zone.high)}</td><td>{p.zone.tests} · {p.zone.state}</td>
          <td>{num(p.entry)}</td><td className="sr-red">{num(p.stop)}</td><td className="sr-green">{num(p.target)}</td>
          <td>{stamp(waiting?p.expires:p.time)}</td><td dir="ltr">{p.status==="closed"?p.reason+" "+p.result+"R":"—"}</td></tr>
      })}</tbody></table></div>}
    </section>
    <p className="sr-foot">رتبه بر اساس ارزش معاملات ۲۴ ساعت؛ ۳۰ ارز / سایر و حداکثر ۳۰ سهم شناخته‌شده، رتبه‌بندی جداگانه. فاصله از آخرین کندل بسته‌شده · ساختار اصلی و محلی در 1H جداگانه؛ نواحی دور پیش‌فرض فقط در جدول؛ رسم تابع بازه قابل مشاهده · فقط تحلیل · بدون هزینه AI.</p>
  </section>;
}
