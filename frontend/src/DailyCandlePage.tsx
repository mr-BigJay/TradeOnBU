import { useState } from "react";
import "./dailyCandle.css";

type MenuItem = { id: string; label: string; short: string };
type Side = "LONG" | "SHORT" | "WAIT";
type Account = "E" | "G";
type Row = { symbol: string; pattern: string; side: Side; margin: number; status: string; pnl: number | null };
const SAMPLE: Row[] = [
  {symbol:"BTCUSDT",pattern:"سبز · شدوی پایین",side:"LONG",margin:35,status:"در انتظار پله دوم",pnl:3.12},
  {symbol:"ETHUSDT",pattern:"قرمز · شدوی بالا",side:"SHORT",margin:100,status:"هر دو پله فعال",pnl:5.4},
  {symbol:"SOLUSDT",pattern:"دوجی سنجاقک",side:"LONG",margin:35,status:"پله اول فعال",pnl:-1.26},
  {symbol:"XRPUSDT",pattern:"سبز مومنتوم",side:"WAIT",margin:0,status:"مومنتوم غیرفعال",pnl:null},
  {symbol:"BNBUSDT",pattern:"دوجی سنگ قبر",side:"SHORT",margin:35,status:"در انتظار پله دوم",pnl:2.1},
  {symbol:"DOGEUSDT",pattern:"ترکیبی",side:"WAIT",margin:0,status:"بدون ستاپ",pnl:null},
];
const ACCOUNTS = [{id:"E" as const, label:"TP 2% · بدون SL", net:128.4, win:"62.1%", pf:"1.48", trades:84, floating:12.6},{id:"G" as const,label:"TP 2% · SL 2%",net:96.2,win:"58.4%",pf:"1.36",trades:89,floating:-3.8}];
const money = (n: number | null) => n === null ? "—" : (n>0?"+":"") + n.toFixed(2);
const tone = (n:number|null) => n===null?"dc-muted":n>0?"dc-green":n<0?"dc-red":"";

function SampleChart({side}:{side:Side}) {
  if(side==="WAIT") return <p className="dc-empty">این پترن سیگنال ورود ندارد.</p>;
  const flip=side==="SHORT";
  return <svg className="dc-chart" viewBox="0 0 570 150" role="img" aria-label="مسیر شماتیک ورود پله‌ای و حد سود">
    <g stroke="#243249" strokeDasharray="3 4"><path d="M20 20H550M20 55H550M20 90H550M20 125H550"/></g>
    <g transform={flip?"translate(0 145) scale(1 -1)":undefined}>
      <g stroke={flip?"#f87171":"#4ade80"} fill={flip?"#dc4655":"#22a06b"}><path d="M70 25V125M120 45V130" strokeWidth="2"/><rect x="55" y="40" width="30" height="42"/><rect x="105" y="48" width="30" height="22"/></g>
      <path d="M135 48H550M135 59H550" stroke="#60a5fa" strokeDasharray="5 5"/>
      <path d="M135 15H550" stroke="#4ade80" strokeDasharray="5 5"/>
      <path d="M155 48L190 57L220 59L250 77L285 48L325 60L360 30L400 15" fill="none" stroke="#4ade80" strokeWidth="2.5"/>
      <circle cx="155" cy="48" r="4" fill="#60a5fa"/><circle cx="220" cy="59" r="4" fill="#60a5fa"/>
    </g>
    <g fill="#a5b4ca" fontSize="11" fontFamily="system-ui" direction="ltr">
      <text x="545" y={flip?125:12} textAnchor="end" fill="#4ade80">{flip?"TP −2%":"TP +2%"}</text>
      <text x="545" y={flip?105:44} textAnchor="end">Entry 35%</text>
      <text x="545" y={flip?73:74} textAnchor="end">Limit 65% · 50% Body</text>
      <text x="120" y="145" textAnchor="middle">D1 closed</text><text x="300" y="145" textAnchor="middle">Next D1 — example path</text>
    </g>
  </svg>;
}

export function DailyCandlePage({menu}:{menu:readonly MenuItem[]}) {
  const [basket,setBasket]=useState<10|20|50>(50);
  const [account,setAccount]=useState<Account>("E");
  const [preview,setPreview]=useState(false);
  const [filter,setFilter]=useState<"all"|Side>("all");
  const [query,setQuery]=useState("");
  const [selected,setSelected]=useState("BTCUSDT");
  // No network requests, polling, timers, storage writes or execution controls.
  // Preview data is opt-in and never represents real market or paper-account state.
  const source=preview?SAMPLE:[];
  const rows=source.map((r,i)=>({...r,rank:i+1})).filter(r=>(filter==="all"||r.side===filter)&&r.symbol.includes(query.trim().toUpperCase()));
  const detail=source.find(r=>r.symbol===selected);
  const signalCount=source.filter(r=>r.side!=="WAIT").length;
  return <section dir="rtl" className="dc-workspace" aria-label="استراتژی کندل روزانه">
    <aside className="dc-sidebar"><h2>منوی داشبورد</h2><nav aria-label="صفحات منو">{menu.map(item=><a key={item.id} href={"#/"+item.id} aria-current={item.id==="daily-candle"?"page":undefined}><bdi>{item.short}</bdi>{item.label}</a>)}</nav></aside>
    <div className="dc-main">
      <header className="dc-top"><div><p className="dc-small"><a href="#/menu">منو</a> / استراتژی‌های مستقل</p><h1>استراتژی کندل روزانه <bdi className="dc-blue">V4</bdi></h1><p className="dc-small">Bitunix Futures · تحلیل کندل بسته‌شده D1 · ورود پله‌ای ۳۵ / ۶۵</p></div><span className="dc-tag">{preview?"پیش‌نمایش · داده فرضی":"Paper only · موتور خاموش"}</span></header>
      <section className="dc-panel dc-controls" aria-label="کنترل‌ها"><div className="dc-controls"><span className="dc-small">سبد بازار</span><div className="dc-tabs" role="group" aria-label="تعداد ارزها">{([10,20,50] as const).map(n=><button type="button" key={n} aria-pressed={basket===n} onClick={()=>setBasket(n)}>Top {n}</button>)}</div><span className="dc-small">رتبه پیشنهادی: حجم ۲۴ ساعته · بدون استیبل‌کوین</span></div><div className="dc-controls"><span className="dc-small">موتور: خاموش</span><button type="button" aria-pressed={preview} onClick={()=>setPreview(v=>!v)}>{preview?"خروج از پیش‌نمایش":"نمایش نمونه طراحی"}</button></div></section>
      <div className="dc-stats">
        <div className="dc-stat"><span className="dc-small">نمادهای آماده</span><strong className="dc-blue">{preview?"6 نمونه":"— / "+basket}</strong><span className="dc-small">هدف سبد: {basket} ارز</span></div>
        <div className="dc-stat"><span className="dc-small">سیگنال روزانه</span><strong>{preview?signalCount:"—"}</strong><span className="dc-small"><bdi className="dc-green">{preview?"2 LONG":"— LONG"}</bdi> · <bdi className="dc-red">{preview?"2 SHORT":"— SHORT"}</bdi></span></div>
        <div className="dc-stat"><span className="dc-small">پوزیشن‌های باز</span><strong>{preview?"4":"—"}</strong><span className="dc-small">{preview?"ردیف‌های فرضی":"در انتظار داده حساب"}</span></div>
        <div className="dc-stat"><span className="dc-small">تا بسته‌شدن کندل روزانه</span><strong>{preview?"08:42:16":"—"}</strong><span className="dc-small">مبنای UTC {preview?"· زمان نمونه":""}</span></div>
      </div>
      <div className="dc-accounts" role="group" aria-label="حساب‌های مستقل">{ACCOUNTS.map(a=><button type="button" key={a.id} className="dc-account" aria-pressed={account===a.id} onClick={()=>setAccount(a.id)}>
        <span className="dc-account-head"><bdi className="dc-account-name">V4-{a.id}</bdi><span className="dc-small">{a.label}</span></span>
        <bdi className={"dc-value "+(preview?"dc-green":"")}>{preview?money(a.net)+" USDT":"— USDT"}</bdi><span className="dc-small">{preview?"سود محقق‌شده نمونه":"سود محقق‌شده"}</span>
        <span className="dc-metrics"><span>نرخ برد<strong>{preview?a.win:"—"}</strong></span><span>PF<strong>{preview?a.pf:"—"}</strong></span><span>معاملات بسته<strong>{preview?a.trades:"—"}</strong></span><span>سود شناور<strong className={preview?tone(a.floating):""}>{preview?money(a.floating):"—"}</strong></span></span>
      </button>)}</div>
      <section className="dc-panel"><div className="dc-controls dc-table-head"><h2>اسکن بازار و وضعیت معاملات <bdi className="dc-small">· V4-{account}</bdi></h2><div className="dc-controls"><input aria-label="جستجوی نماد" placeholder="جستجوی نماد…" value={query} onChange={e=>setQuery(e.target.value)}/><div className="dc-tabs" role="group" aria-label="فیلتر جهت">{(["all","LONG","SHORT","WAIT"] as const).map(f=><button key={f} type="button" aria-pressed={filter===f} onClick={()=>setFilter(f)}>{f==="all"?"همه":f}</button>)}</div></div></div>
        <div className="dc-tablewrap"><table><thead><tr>{["رتبه","نماد","پترن D1","تصمیم","ورود / مارجین","وضعیت","TP / SL","سود شناور"].map(h=><th key={h} scope="col">{h}</th>)}</tr></thead><tbody>
        {rows.map(r=><tr key={r.symbol}><td className="dc-small">{r.rank}</td><td><button className="dc-symbol" type="button" aria-pressed={selected===r.symbol} onClick={()=>setSelected(r.symbol)}><bdi>{r.symbol}</bdi></button></td><td>{r.pattern}</td><td><bdi className={"dc-pill dc-"+r.side.toLowerCase()}>{r.side}</bdi></td><td><bdi>{r.margin} / 100</bdi><span className="dc-line"><i style={{width:r.margin+"%"}}/></span></td><td className={r.side==="WAIT"?"dc-small":"dc-blue"}>{r.status}</td><td><bdi>{r.side==="WAIT"?"—":account==="E"?"2% / —":"2% / 2%"}</bdi></td><td className={tone(r.pnl)}><bdi>{money(r.pnl)}</bdi></td></tr>)}
        {!rows.length&&<tr><td colSpan={8} className="dc-empty">{preview?"نمادی یافت نشد.":"در انتظار اتصال موتور مستقل؛ هنوز داده‌ای از بازار دریافت نشده است."}</td></tr>}
        </tbody></table></div><div className="dc-controls dc-table-foot"><span className="dc-small">{preview?"۶ ردیف نمونه · رتبه‌ها و قیمت‌ها فرضی هستند":"دریافت داده و معاملات هنوز فعال نشده‌اند."}</span><span className="dc-small">{preview?"آخرین اسکن نمونه: 00:01 UTC":"آخرین اسکن: —"}</span></div>
      </section>
      <div className="dc-split"><section className="dc-panel"><h2>جزئیات ستاپ منتخب {detail&&<bdi className="dc-blue">{detail.symbol} · {detail.side}</bdi>}</h2>{detail?<><SampleChart side={detail.side}/><p className="dc-small">مسیر شماتیک · داده فرضی · سیگنال واقعی نیست.</p></>:<p className="dc-empty">پس از اتصال موتور و دریافت داده، نمودار ستاپ اینجا نمایش داده می‌شود.</p>}</section>
      <section className="dc-panel"><h2>تنظیمات موتور</h2>{[["مارجین هر ارز","100 USDT"],["اهرم / ورود","5× · 35/65"],["محل ورود دوم","50% Body"],["مومنتوم","غیرفعال"],["خروج زمانی","Daily Close"],["حالت اجرا","Paper only"]].map(([label,value])=><div className="dc-info" key={label}><span>{label}</span><bdi>{value}</bdi></div>)}</section></div>
      <p className="dc-note">{preview?"پیش‌نمایش اختیاری؛ تمام اعداد فرضی‌اند. هیچ اتصال API یا سفارشی وجود ندارد.":"صفحه آماده است. موتور مستقل، اسکن بازار و حساب‌های Paper هنوز متصل نیستند. هیچ سرویس یا پردازش پس‌زمینه‌ای از این صفحه اجرا نمی‌شود."}</p>
    </div>
  </section>;
}
