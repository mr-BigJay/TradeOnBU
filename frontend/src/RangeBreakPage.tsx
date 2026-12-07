import { useEffect, useState } from "react";
import { apiFetch } from "./api";
import "./rangeBreak.css";

type Trade = {symbol:string; side:"LONG"|"SHORT"; entry_time:number; exit_time?:number; entry:number; sl:number; tp:number; exit?:number; mark?:number; net:number; reason?:string};
type Portfolio = {id:string; mode:"A"|"B"; tf:60|120|240; direction:"both"|"long"|"short"; initial:number; booked:number; floating:number; equity:number; margin:number; trades:number; wins:number; win_rate:number|null; pf:number|null; positions:Trade[]; history:Trade[]};
type Snapshot = {state:"waiting"|"ok"|"degraded"; timestamp?:number; paper_only:true; symbols?:{symbol:string;cursor:number|null;ready:boolean}[]; portfolios?:Portfolio[]};
const amount = new Intl.NumberFormat("fa-IR",{maximumFractionDigits:2,minimumFractionDigits:2});
const price = new Intl.NumberFormat("en-US",{maximumFractionDigits:10,useGrouping:false});
const num = new Intl.NumberFormat("fa-IR");
const fmt = (v:number|null|undefined) => v == null ? "—" : amount.format(v);
const tone = (v:number) => v>0?"rb-gain":v<0?"rb-loss":"";
const dt = (ms:number) => new Date(ms).toLocaleString("fa-IR",{timeZone:"Asia/Tehran"});

function Rows({rows,history}:{rows:Trade[];history:boolean}) {
  if (!rows.length) return <p>موردی ثبت نشده است.</p>;
  return <div className="rb-scroll"><table><thead><tr>{["ارز","جهت","زمان ورود","Entry","SL","TP",history?"خروج":"آخرین قیمت","سود / زیان",...(history?["علت خروج","زمان خروج"]:[])].map(h=><th key={h}>{h}</th>)}</tr></thead>
  <tbody>{rows.map(r=><tr key={r.symbol+"-"+r.side+"-"+r.entry_time}><td><bdi>{r.symbol}</bdi></td><td><bdi>{r.side}</bdi></td><td>{dt(r.entry_time)}</td>
    {[r.entry,r.sl,r.tp,history?r.exit:r.mark].map((v,i)=><td key={i}><bdi>{v==null?"—":price.format(v)}</bdi></td>)}
    <td className={tone(r.net)}><bdi>{fmt(r.net)}</bdi></td>{history&&<><td>{r.reason}</td><td>{r.exit_time==null?"—":dt(r.exit_time)}</td></>}</tr>)}</tbody></table></div>;
}

export function RangeBreakPage() {
  const [ema,setEma]=useState(false);
  return <><label>حساب‌های نمایشی <select value={ema?"ema":"base"} onChange={e=>setEma(e.target.value==="ema")}><option value="base">پایه</option><option value="ema">آزمون EMA50 چهارساعته · A و B یک‌ساعته</option></select></label><RangeBreakReport key={String(ema)} ema={ema}/></>;
}

function RangeBreakReport({ema}:{ema:boolean}) {
  const [data,setData]=useState<Snapshot|null>(null);
  const [error,setError]=useState(false);
  const [mode,setMode]=useState<"A"|"B">("A");
  const [tf,setTf]=useState<60|120|240>(60);
  const [direction,setDirection]=useState<"both"|"long"|"short">("both");
  const [history,setHistory]=useState(false);
  const [now,setNow]=useState(Date.now());
  useEffect(()=>{
    let active=true;
    let timer:number|undefined;
    const update=async()=>{
      try {
        const d=await apiFetch(ema?"/api/gui/rangebreak/report?ema=true":"/api/gui/rangebreak/report");
        if(active){setData(d);setError(false);}
      } catch {if(active)setError(true);}
      finally {if(active){setNow(Date.now());timer=window.setTimeout(update,15000);}}
    };
    void update();
    const clock=window.setInterval(()=>setNow(Date.now()),5000);
    return ()=>{active=false;window.clearTimeout(timer);window.clearInterval(clock);};
  },[ema]);
  const fresh=!!data?.timestamp && now/1000-data.timestamp>=-30 && now/1000-data.timestamp<180;
  const online=!error&&fresh&&data?.state==="ok";
  const portfolios=data?.portfolios??[];
  const p=portfolios.find(x=>x.mode===mode&&x.tf===tf&&x.direction===direction);
  return <section className="rb-page" dir="rtl">
    <header className="card"><h1>RangeBreak A/B</h1><p>ربات شکست محدوده · ۱۰ ارز · Bitunix Futures عمومی · معیار حجم baseVol · فقط معاملات آزمایشی</p>
      <strong className={online?"rb-gain":"rb-loss"}>{error?"خطای دریافت گزارش":!data?"در حال دریافت":data.state==="waiting"?"در انتظار راه‌اندازی ربات":!fresh?"گزارش قدیمی":online?"گزارش به‌روز":"در حال گرم‌شدن / داده ناقص"}</strong>
      {data?.timestamp&&<p>آخرین گزارش: {dt(data.timestamp*1000)}</p>}
      <p>هر حساب مستقل با ۱۰٬۰۰۰ تتر فرضی، حجم ثابت ۵۰۰ تتر و نسبت سود به ریسک ۲؛ بدون دسترسی به حساب واقعی. پر شدن سفارش‌ها شبیه‌سازی تاریخی کندل بسته‌شده است. فاندینگ، لیکوییدیشن و محدودیت مارجین واقعی محاسبه نمی‌شوند. نتایج نسخه قبلی Binance به این نسخه قابل تعمیم نیست؛ بک‌تست مستقل Bitunix هنوز انجام نشده است.</p></header>
    {!!data?.symbols?.length&&<section className="card"><h2>وضعیت داده‌ها</h2><div className="rb-symbols">{data.symbols.map(s=><span key={s.symbol} className={fresh&&s.ready?"rb-gain":"rb-loss"}><bdi>{s.symbol}</bdi> — {fresh&&s.ready?"آماده":"قدیمی / ناقص"}{s.cursor!=null&&<small> {dt(s.cursor)}</small>}</span>)}</div></section>}
    <section className="card"><h2>مقایسه حساب‌های مستقل</h2>
      <div className="rb-scroll"><table><thead><tr>{["حالت","TF","جهت","سود بسته‌شده","سود شناور","ارزش حساب","بازده","معاملات بسته","نرخ برد","PF","باز"].map(x=><th key={x}>{x}</th>)}</tr></thead><tbody>
      {portfolios.map(r=><tr key={r.id}><td><button type="button" onClick={()=>{setMode(r.mode);setTf(r.tf);setDirection(r.direction);}}>{r.mode}</button></td><td><bdi>{r.tf/60}H</bdi></td><td><bdi>{r.direction.toUpperCase()}</bdi></td>
      <td className={tone(r.booked)}>{fmt(r.booked)}</td><td className={tone(r.floating)}>{fmt(r.floating)}</td><td>{fmt(r.equity)}</td><td>{fmt(100*(r.equity-r.initial)/r.initial)}٪</td><td>{num.format(r.trades)}</td><td>{r.win_rate==null?"—":fmt(r.win_rate)+"٪"}</td><td>{fmt(r.pf)}</td><td>{num.format(r.positions.length)}</td></tr>)}</tbody></table></div>
      {!portfolios.length&&<p>هنوز گزارشی دریافت نشده است.</p>}
    </section>
    <section className="card"><h2>جزئیات حساب انتخابی</h2>
      <div className="rb-controls"><label>حالت <select value={mode} onChange={e=>setMode(e.target.value as "A"|"B")}><option value="A">A — مستقل</option><option value="B">B — یک پوزیشن روی هر ارز</option></select></label>
      <label>تایم‌فریم <select disabled={ema} value={tf} onChange={e=>setTf(Number(e.target.value) as 60|120|240)}>{[60,120,240].map(v=><option key={v} value={v}>{v/60}H</option>)}</select></label>
      <label>جهت <select disabled={ema} value={direction} onChange={e=>setDirection(e.target.value as typeof direction)}><option value="both">LONG + SHORT</option><option value="long">LONG</option><option value="short">SHORT</option></select></label></div>
      {p&&<><div className="rb-metrics">{[["سود بسته‌شده",p.booked],["سود شناور",p.floating],["ارزش حساب",p.equity],["مارجین فرضی درگیر",p.margin]].map(([label,v])=><div key={String(label)}><span>{label}</span><strong><bdi>{fmt(Number(v))} USDT</bdi></strong></div>)}</div>
      <div className="rb-controls"><button type="button" aria-pressed={!history} onClick={()=>setHistory(false)}>پوزیشن‌های باز ({num.format(p.positions.length)})</button><button type="button" aria-pressed={history} onClick={()=>setHistory(true)}>۳۰ معامله آخر</button></div>
      <Rows rows={history?p.history:p.positions} history={history}/></>}
    </section>
  </section>;
}
