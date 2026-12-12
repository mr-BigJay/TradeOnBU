import { useEffect, useState } from "react";
import { apiFetch } from "./api";
import { PositionChart } from "./RangeBreakChart";
import "./rangeBreak.css";

export type Trade = {symbol:string; side:"LONG"|"SHORT"; entry_time:number; exit_time?:number; entry:number; sl:number; tp:number; exit?:number; mark?:number; net:number; reason?:string};
type Portfolio = {id:string; mode:"A"|"B"; tf:60|120|240; direction:"both"|"long"|"short"; initial:number; booked:number; floating:number; equity:number; margin:number; trades:number; wins:number; win_rate:number|null; pf:number|null; positions:Trade[]; history:Trade[]};
type Snapshot = {state:"waiting"|"ok"|"degraded"; timestamp?:number; paper_only:true; symbols?:{symbol:string;cursor:number|null;ready:boolean}[]; portfolios?:Portfolio[]};
const amount = new Intl.NumberFormat("fa-IR",{maximumFractionDigits:2,minimumFractionDigits:2});
const price = new Intl.NumberFormat("en-US",{maximumFractionDigits:10,useGrouping:false});
const num = new Intl.NumberFormat("fa-IR");
const fmt = (v:number|null|undefined) => v == null ? "—" : amount.format(v);
const tone = (v:number) => v>0?"rb-gain":v<0?"rb-loss":"";
const dt = (ms:number) => new Date(ms).toLocaleString("fa-IR",{timeZone:"Asia/Tehran"});

const tradeKey=(r:Trade)=>[r.symbol,r.side,r.entry_time].join("-");
function Rows({rows,history,selected,pick}:{rows:Trade[];history:boolean;selected?:Trade;pick:(r:Trade)=>void}) {
  if (!rows.length) return <p>موردی ثبت نشده است.</p>;
  return <div className="rb-scroll"><table><thead><tr>{["نماد","جهت","زمان ورود","Entry","SL","TP",history?"خروج":"آخرین قیمت","سود / زیان",...(history?["علت خروج","زمان خروج"]:[])].map(h=><th key={h}>{h}</th>)}</tr></thead>
  <tbody>{rows.map(r=><tr key={tradeKey(r)} className={history?"":r===selected?"rb-pick chosen":"rb-pick"} onClick={history?undefined:()=>pick(r)}><td>{history?<bdi>{r.symbol}</bdi>:<button className="rb-symbol-link" aria-pressed={r===selected} aria-label={`نمودار ${r.symbol} ${r.side}`}><bdi>{r.symbol}</bdi> ↗</button>}</td><td><bdi>{r.side}</bdi></td><td>{dt(r.entry_time)}</td>
    {[r.entry,r.sl,r.tp,history?r.exit:r.mark].map((v,i)=><td key={i}><bdi>{v==null?"—":price.format(v)}</bdi></td>)}
    <td className={tone(r.net)}><bdi>{fmt(r.net)}</bdi></td>{history&&<><td>{r.reason}</td><td>{r.exit_time==null?"—":dt(r.exit_time)}</td></>}</tr>)}</tbody></table></div>;
}

export function RangeBreakPage() {
  const [ema,setEma]=useState(true);
  return <div dir="rtl" className="rb-workspace">
    <RangeBreakReport key={String(ema)} ema={ema} setEma={setEma}/>
  </div>;
}

function RangeBreakReport({ema,setEma}:{ema:boolean;setEma:(value:boolean)=>void}) {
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
  const [key,setKey]=useState("");
  const selected=p?.positions.find(r=>p.id+tradeKey(r)===key);
  useEffect(()=>{setKey("")},[mode,tf,direction,history]);
  const pair=portfolios.filter(r=>r.tf===tf&&r.direction===direction);
  const symbols=data?.symbols??[];
  return <section className="rb-page" dir="rtl">
    <div className="rb-primary">
      <section className="rb-panel">
    <header className="rb-top">
      <div><h1 dir="ltr">RangeBreak A/B</h1><p>معاملات آزمایشی · Bitunix Futures</p></div>
      <div className="rb-switch" role="group" aria-label="حساب‌های نمایشی">
        <button aria-pressed={!ema} onClick={()=>setEma(false)}>مقایسه · بدون فیلتر EMA</button>
        <button aria-pressed={ema} onClick={()=>setEma(true)}>آزمون اصلی · EMA50</button>
      </div>
    </header>
    <div className="rb-status"><strong className={online?"rb-gain":"rb-muted"}>{error?"خطای دریافت گزارش":!data?"در حال دریافت":data.state==="waiting"?"در انتظار راه‌اندازی":!fresh?"گزارش قدیمی":online?"● گزارش به‌روز":"در حال گرم‌شدن"}</strong>
      {data?.timestamp && <span>آخرین گزارش · {dt(data.timestamp*1000)}</span>}
      <span>{ema?"ورود ۱H · فیلتر EMA50 چهارساعته · هر دو جهت":"تایم‌فریم‌های ۱، ۲ و ۴ ساعته"}</span>
    </div>
      </section>
      <section className="rb-panel"><h2>{ema?"آزمون EMA50":"بدون فیلتر EMA"} · حساب {mode} · <bdi>{tf/60}H / {direction.toUpperCase()}</bdi></h2>
      {!ema && <div className="rb-controls"><label>حالت <select value={mode} onChange={e=>setMode(e.target.value as "A"|"B")}><option value="A">A — مستقل</option><option value="B">B — یک پوزیشن روی هر ارز</option></select></label>
      <label>تایم‌فریم <select disabled={ema} value={tf} onChange={e=>setTf(Number(e.target.value) as 60|120|240)}>{[60,120,240].map(v=><option key={v} value={v}>{v/60}H</option>)}</select></label>
      <label>جهت <select disabled={ema} value={direction} onChange={e=>setDirection(e.target.value as typeof direction)}><option value="both">LONG + SHORT</option><option value="long">LONG</option><option value="short">SHORT</option></select></label></div>}
        {p ? <>
          <div className="rb-controls"><button aria-pressed={!history} onClick={()=>setHistory(false)}>پوزیشن‌های باز ({num.format(p.positions.length)})</button><button aria-pressed={history} onClick={()=>setHistory(true)}>۳۰ معامله آخر</button></div>
          {!history && selected && <PositionChart key={key} trade={selected} portfolio={p.id} tf={tf} ema={ema} close={()=>setKey("")}/>}
          {!history && !selected && p.positions.length>0 && <p className="rb-muted">برای دیدن نمودار و نقطه ورود، روی ردیف پوزیشن بزن.</p>}
          {!history && !p.positions.length ? <p>{ema?"در این حسابِ آزمون EMA50 پوزیشن بازی ثبت نشده است. ورود با شکست یک‌ساعته در جهت EMA50 چهارساعته بررسی می‌شود.":"این حسابِ بدون فیلتر EMA پوزیشن بازی ندارد."}</p> : <Rows rows={history?p.history:p.positions} history={history} selected={selected} pick={r=>setKey(p.id+tradeKey(r))}/>}
        </> : <p>در انتظار اطلاعات حساب</p>}
      </section>
    </div>
    <aside className="rb-side">
      <section className="rb-panel"><h2>حساب‌ها (A/B)</h2>
        <small><bdi>{tf/60}H · {direction.toUpperCase()}</bdi> · تتر</small>
        <div className="rb-scroll"><table><thead><tr><th>حساب</th><th>ارزش حساب</th><th>سود شناور</th><th>سود کل</th></tr></thead><tbody>
          {pair.map(r=><tr key={r.id}><td><button aria-pressed={mode===r.mode} onClick={()=>setMode(r.mode)}>{r.mode}</button></td><td>{fmt(r.equity)}</td><td className={tone(r.floating)}>{fmt(r.floating)}</td><td className={tone(r.equity-r.initial)}>{fmt(r.equity-r.initial)}</td></tr>)}
        </tbody></table></div>
      </section>
      <section className="rb-panel"><h2>وضعیت داده‌ها</h2><div className="rb-symbols">{symbols.map(s=><div key={s.symbol} title={s.cursor==null?"":dt(s.cursor)}><bdi>{s.symbol}</bdi><small className={fresh&&!error&&s.ready?"rb-gain":"rb-loss"}>{fresh&&!error&&s.ready?"● آماده":"● قدیمی / ناقص"}</small></div>)}</div></section>
      <section className="rb-panel"><h2>خلاصهٔ عملکرد</h2><div className="rb-scroll"><table><thead><tr><th>حساب</th><th>معاملات بسته</th><th>نرخ برد</th><th>PF</th><th>سود بسته‌شده</th></tr></thead><tbody>
        {pair.map(r=><tr key={r.id}><td>{r.mode}</td><td>{num.format(r.trades)}</td><td>{r.win_rate==null?"—":fmt(r.win_rate)+"٪"}</td><td>{fmt(r.pf)}</td><td className={tone(r.booked)}>{fmt(r.booked)}</td></tr>)}
      </tbody></table></div></section>
    </aside>
    {!ema && <details className="rb-panel rb-secondary"><summary>مقایسهٔ ۱۸ حساب بدون فیلتر EMA</summary>
      <div className="rb-scroll"><table><thead><tr>{["حالت","TF","جهت","سود بسته‌شده","سود شناور","ارزش حساب","بازده","معاملات بسته","نرخ برد","PF","باز"].map(x=><th key={x}>{x}</th>)}</tr></thead><tbody>
      {portfolios.map(r=><tr key={r.id}><td><button type="button" onClick={()=>{setMode(r.mode);setTf(r.tf);setDirection(r.direction);}}>{r.mode}</button></td><td><bdi>{r.tf/60}H</bdi></td><td><bdi>{r.direction.toUpperCase()}</bdi></td>
      <td className={tone(r.booked)}>{fmt(r.booked)}</td><td className={tone(r.floating)}>{fmt(r.floating)}</td><td>{fmt(r.equity)}</td><td>{fmt(100*(r.equity-r.initial)/r.initial)}٪</td><td>{num.format(r.trades)}</td><td>{r.win_rate==null?"—":fmt(r.win_rate)+"٪"}</td><td>{fmt(r.pf)}</td><td>{num.format(r.positions.length)}</td></tr>)}</tbody></table></div>
      {!portfolios.length&&<p>هنوز گزارشی دریافت نشده است.</p>}
    </details>}
    <details className="rb-panel"><summary>شرایط شبیه‌سازی</summary><p>سرمایهٔ آغازین هر حساب ۱۰٬۰۰۰ تتر و ارزش هر معامله ۵۰۰ تتر است. نسبت هدف به ریسک ۲ و معیار حجم baseVol است. اجرا بر اساس کندل بسته شبیه‌سازی می‌شود. فاندینگ، لیکوییدیشن و محدودیت مارجین واقعی در محاسبه لحاظ نمی‌شوند.</p></details>
  </section>;
}
