import { useEffect, useState } from "react";
import { apiFetch } from "./api";

type Config = { enabled: boolean; primary_model: string; hourly_model: string; start_hour: number; interval_hours: number };
type Point = {time_ms:number; price:number};
type Candle = {time_ms:number; open:number; close:number; high:number; low:number};
type Setup = {stop_loss:number; take_profit:number; entry:number};
type Review = {id:number; stage:string; status:string; model:string; error?:string; position_id?:string;
  latency_ms:number; usage:{input_tokens?:number;output_tokens?:number}; candles:Candle[];
  result?:{report_fa?:string;reason_fa?:string;paths?:Point[][];setup?:Setup}};

function Chart({review}:{review:Review}) {
  const bars=review.candles.slice(-36), paths=review.result?.paths ?? [], setup=review.result?.setup;
  if (!bars.length) return null;
  const prices=[...bars.flatMap(b=>[b.high,b.low]),...paths.flat().map(p=>p.price),...(setup?[setup.entry,setup.stop_loss,setup.take_profit]:[])];
  const start=bars[0].time_ms, last=bars[bars.length-1].time_ms, end=Math.max(last+3600000,...paths.flat().map(p=>p.time_ms));
  const low=Math.min(...prices), high=Math.max(...prices);
  const x=(t:number)=>10+780*(t-start)/(end-start), y=(p:number)=>190-180*(p-low)/(high-low || 1);
  return <svg viewBox="0 0 800 200" role="img" aria-label="کندل‌های یک‌ساعته و مسیر پیشنهادی" style={{width:"100%",background:"#0d1523"}}>
    {bars.map(b=><g key={b.time_ms} stroke={b.close>=b.open?"#54d4a0":"#fa7f80"}><title>{new Date(b.time_ms).toLocaleString("fa-IR")} · {b.close}</title>
      <line x1={x(b.time_ms)} x2={x(b.time_ms)} y1={y(b.high)} y2={y(b.low)}/><line strokeWidth="4" x1={x(b.time_ms)} x2={x(b.time_ms)} y1={y(b.open)} y2={y(b.close)}/></g>)}
    {setup && [[setup.take_profit,"#22ad77"],[setup.stop_loss,"#ca5555"]].map(([p,c])=><rect key={c} x={x(last)} width={790-x(last)} y={Math.min(y(Number(p)),y(setup.entry))} height={Math.abs(y(Number(p))-y(setup.entry))} fill={String(c)} opacity=".22"/>)}
    {paths.map((path,i)=><polyline key={i} points={path.map(p=>x(p.time_ms)+","+y(p.price)).join(" ")} fill="none" stroke={i?"#b5a4ec":"#f2cd72"} strokeWidth="2" strokeDasharray="6 4"/>)}
  </svg>;
}

export function LiquidityControls() {
  const [cfg,setCfg]=useState<Config|null>(null),[available,setAvailable]=useState<string[]>([]),[requested,setRequested]=useState<string[]>([]);
  const [rows,setRows]=useState<Review[]>([]),[error,setError]=useState(""),[busy,setBusy]=useState(false);
  const history=()=>apiFetch("/api/gui/liquidity/history").then(setRows);
  useEffect(()=>{
    Promise.all([apiFetch("/api/gui/liquidity/settings").then(setCfg),apiFetch("/api/gui/liquidity/models").then(r=>{setAvailable(r.available);setRequested(r.requested);}),history()]).catch(e=>setError(String(e)));
    const timer=setInterval(()=>history().catch(e=>setError(String(e))),60000); return ()=>clearInterval(timer);
  },[]);
  const action=async(save:boolean)=>{
    setBusy(true);setError("");
    try {
      if(save) setCfg(await apiFetch("/api/gui/liquidity/settings",{method:"PUT",body:JSON.stringify(cfg)}));
      else {await apiFetch("/api/gui/liquidity/analyse",{method:"POST"},650000);await history();}
    }catch(e){setError(String(e));}finally{setBusy(false);}
  };
  return <><h2>تنظیمات تحلیل و معاملهٔ آزمایشی</h2>{cfg && <>
    <label><input type="checkbox" checked={cfg.enabled} onChange={e=>setCfg({...cfg,enabled:e.target.checked})}/>فعال‌سازی هوش نقدینگی</label>
    {(["primary_model","hourly_model"] as const).map((key,i)=><label key={key}>{i?"مدل تأیید ورود یک‌ساعته":"مدل تحلیل جامع"}
      <select value={cfg[key]} onChange={e=>setCfg({...cfg,[key]:e.target.value})}>{[...new Set([...requested,...available,cfg[key]])].map(m=><option disabled={!available.includes(m)} key={m}>{m}{/* label must not alter model ID */}</option>)}</select>
      {!available.includes(cfg[key]) && <small>دسترسی تأیید نشده</small>}</label>)}
    <label>ساعت شروع به وقت تهران <input type="number" min="0" max="23" value={cfg.start_hour} onChange={e=>setCfg({...cfg,start_hour:Number(e.target.value)})}/></label>
    <label>فاصلهٔ تحلیل‌ها (ساعت) <select value={cfg.interval_hours} onChange={e=>setCfg({...cfg,interval_hours:Number(e.target.value)})}>{[4,6,8,12,24].map(h=><option key={h}>{h}</option>)}</select></label>
    <button disabled={busy} onClick={()=>action(true)}>ذخیرهٔ تنظیمات</button> <button disabled={busy||!cfg.enabled} onClick={()=>action(false)}>تحلیل اکنون</button>
    </>}{error && <p role="alert">{error}</p>}
    <h2>تاریخچهٔ تحلیل و تأیید ورود</h2>{!rows.length && <p>هنوز تحلیلی ثبت نشده است.</p>}
    {rows.map(r=><details key={r.id}><summary>#{r.id} · {r.stage==="primary"?"تحلیل جامع":"تأیید ورود"} · {r.model} · {r.status}</summary>
      <p>{r.error || r.result?.report_fa || r.result?.reason_fa}</p><Chart review={r}/><p>توکن ورودی {r.usage?.input_tokens ?? "—"} · خروجی {r.usage?.output_tokens ?? "—"} · زمان {r.latency_ms} ms</p>
      {r.position_id && <p>پوزیشن آزمایشی {r.position_id}</p>}</details>)}</>;
}
