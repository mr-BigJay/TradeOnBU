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
  return <div dir="rtl" className="rb-workspace">
    <header className="rb-top">
      <div><h1 dir="ltr">RangeBreak A/B</h1><p>معاملات آزمایشی · Bitunix Futures</p></div>
      <div className="rb-switch" role="group" aria-label="حساب‌های نمایشی">
        <button aria-pressed={!ema} onClick={()=>setEma(false)}>حساب‌های پایه</button>
        <button aria-pressed={ema} onClick={()=>setEma(true)}>آزمون EMA50</button>
      </div>
    </header>
    <RangeBreakReport key={String(ema)} ema={ema}/>
  </div>;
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
    <div className="rb-status"><strong className={online?"rb-gain":"rb-muted"}>{error?"خطای دریافت گزارش":!data?"در حال دریافت":data.state==="waiting"?"در انتظار راه‌اندازی":!fresh?"گزارش قدیمی":online?"● گزارش به‌روز":"در حال گرم‌شدن"}</strong>
      {data?.timestamp && <span>آخرین گزارش · {dt(data.timestamp*1000)}</span>}
      <span>{ema?"ورود ۱H · فیلتر EMA50 چهارساعته · هر دو جهت":"تایم‌فریم‌های ۱، ۲ و ۴ ساعته"}</span>
    </div>
    {!!data?.symbols?.length && <details className="rb-panel"><summary>وضعیت نمادها · {num.format(fresh&&!error?data.symbols.filter(s=>s.ready).length:0)} از {num.format(data.symbols.length)} آماده</summary>
      <div className="rb-symbols">{data.symbols.map(s=><div key={s.symbol}><bdi>{s.symbol}</bdi><small>{fresh&&!error&&s.ready?"آماده":"قدیمی / ناقص"} · {s.cursor==null?"—":dt(s.cursor)}</small></div>)}</div>
    </details>}
    {ema ? <div className="rb-pair">{portfolios.map(r=><article key={r.id} className="rb-panel rb-account" data-selected={mode===r.mode}>
      <div className="rb-account-head"><h2>حساب {r.mode}</h2><button aria-pressed={mode===r.mode} onClick={()=>setMode(r.mode)}>{mode===r.mode?"انتخاب‌شده":"مشاهدهٔ جزئیات"}</button></div>
      <span>ارزش حساب</span><strong className="rb-equity" dir="ltr">{fmt(r.equity)} <small>USDT</small></strong>
      <dl>{[["بازده",fmt(100*(r.equity-r.initial)/r.initial)+"٪"],["سود بسته‌شده",fmt(r.booked)],["سود شناور",fmt(r.floating)],["پوزیشن باز",num.format(r.positions.length)],["معاملات بسته",num.format(r.trades)],["نرخ برد",r.win_rate==null?"—":fmt(r.win_rate)+"٪"],["ضریب سود",fmt(r.pf)],["مارجین درگیر",fmt(r.margin)]].map(([label,value])=><div key={label}><dt>{label}</dt><dd><bdi>{value}</bdi></dd></div>)}</dl>
    </article>)}</div> : <section className="rb-panel"><h2>مقایسهٔ حساب‌های پایه</h2>
      <div className="rb-scroll"><table><thead><tr>{["حالت","TF","جهت","سود بسته‌شده","سود شناور","ارزش حساب","بازده","معاملات بسته","نرخ برد","PF","باز"].map(x=><th key={x}>{x}</th>)}</tr></thead><tbody>
      {portfolios.map(r=><tr key={r.id}><td><button type="button" onClick={()=>{setMode(r.mode);setTf(r.tf);setDirection(r.direction);}}>{r.mode}</button></td><td><bdi>{r.tf/60}H</bdi></td><td><bdi>{r.direction.toUpperCase()}</bdi></td>
      <td className={tone(r.booked)}>{fmt(r.booked)}</td><td className={tone(r.floating)}>{fmt(r.floating)}</td><td>{fmt(r.equity)}</td><td>{fmt(100*(r.equity-r.initial)/r.initial)}٪</td><td>{num.format(r.trades)}</td><td>{r.win_rate==null?"—":fmt(r.win_rate)+"٪"}</td><td>{fmt(r.pf)}</td><td>{num.format(r.positions.length)}</td></tr>)}</tbody></table></div>
      {!portfolios.length&&<p>هنوز گزارشی دریافت نشده است.</p>}
    </section>}
    <section className="rb-panel"><h2>جزئیات حساب {p?.mode}</h2>
      {!ema && <div className="rb-controls"><label>حالت <select value={mode} onChange={e=>setMode(e.target.value as "A"|"B")}><option value="A">A — مستقل</option><option value="B">B — یک پوزیشن روی هر ارز</option></select></label>
      <label>تایم‌فریم <select disabled={ema} value={tf} onChange={e=>setTf(Number(e.target.value) as 60|120|240)}>{[60,120,240].map(v=><option key={v} value={v}>{v/60}H</option>)}</select></label>
      <label>جهت <select disabled={ema} value={direction} onChange={e=>setDirection(e.target.value as typeof direction)}><option value="both">LONG + SHORT</option><option value="long">LONG</option><option value="short">SHORT</option></select></label></div>}
      {p&&<>{!ema && <div className="rb-metrics">{[["سود بسته‌شده",p.booked],["سود شناور",p.floating],["ارزش حساب",p.equity],["مارجین فرضی درگیر",p.margin]].map(([label,v])=><div key={String(label)}><span>{label}</span><strong><bdi>{fmt(Number(v))} USDT</bdi></strong></div>)}</div>}
      <div className="rb-controls"><button type="button" aria-pressed={!history} onClick={()=>setHistory(false)}>پوزیشن‌های باز ({num.format(p.positions.length)})</button><button type="button" aria-pressed={history} onClick={()=>setHistory(true)}>۳۰ معامله آخر</button></div>
      <Rows rows={history?p.history:p.positions} history={history}/></>}
    </section>
    <details className="rb-panel"><summary>شرایط شبیه‌سازی</summary><p>سرمایهٔ آغازین هر حساب ۱۰٬۰۰۰ تتر و ارزش هر معامله ۵۰۰ تتر است. نسبت هدف به ریسک ۲ و معیار حجم baseVol است. اجرا بر اساس کندل بسته شبیه‌سازی می‌شود. فاندینگ، لیکوییدیشن و محدودیت مارجین واقعی در محاسبه لحاظ نمی‌شوند.</p></details>
  </section>;
}
