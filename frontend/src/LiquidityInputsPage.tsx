import { LiquidityControls } from "./LiquidityControls";
import { useEffect, useState } from "react";
import { apiFetch } from "./api";

const labels = {
  large_orders: "سفارش‌های بزرگ BTC · پنج دقیقه · حداقل ۱۰ میلیون دلار",
  heatmap: "هیت‌مپ BTCUSDT · Binance · مدل ۱ · سه روز · Heat",
  max_pain: "حداکثر فشار لیکوییدیشن BTC · دوازده ساعت",
};
type Source = keyof typeof labels;
const sources = Object.keys(labels) as Source[];
type Bundle = { id: string; received_at: string; images: Record<Source, {source_updated_at: string | null}> };

export function LiquidityInputsPage() {
  const [bundle, setBundle] = useState<Bundle | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => { apiFetch("/api/gui/liquidity/inputs/latest").then(setBundle).catch(e => setError(String(e))); }, []);
  return <section className="card" dir="rtl"><h1>هوش نقدینگی</h1>
    <LiquidityControls />
    <form onSubmit={async e => {
      e.preventDefault();
      const form = e.currentTarget;
      const data = new FormData(form);
      const times: Partial<Record<Source,string | null>> = {};
      setBusy(true); setError("");
      try {
        for (const key of sources) {
          const field = key + "_time";
          const raw = String(data.get(field) || "");
          times[key] = raw ? new Date(raw).toISOString() : null;
          data.delete(field);
        }
        data.set("source_times", JSON.stringify(times));
        setBundle(await apiFetch("/api/gui/liquidity/inputs", {method:"POST", body:data}));
        form.reset();
      } catch (reason) { setError(String(reason)); } finally { setBusy(false); }
    }}>
    <div style={{display:"grid",gridTemplateColumns:"repeat(auto-fit,minmax(210px,1fr))",gap:"1rem"}}>
    {sources.map(key => <fieldset key={key}><legend>{labels[key]}</legend>
      <label>تصویر صفحه <input required name={key} type="file" accept="image/png,image/jpeg" /></label>
      <label>زمان داده به وقت دستگاه، اگر معلوم است <input name={key+"_time"} type="datetime-local" /></label>
    </fieldset>)}</div><button disabled={busy}>{busy ? "در حال ارسال…" : "ذخیرهٔ سه تصویر"}</button></form>
    {error && <p role="alert">{error}</p>}
    {bundle && <><h2>آخرین مجموعه</h2><p>زمان بارگذاری {new Date(bundle.received_at).toLocaleString("fa-IR",{timeZone:"Asia/Tehran"})} تهران</p>
    <div style={{display:"grid",gridTemplateColumns:"repeat(auto-fit,minmax(210px,1fr))",gap:"1rem"}}>
      {sources.map(key => { const url = "/api/gui/liquidity/inputs/"+bundle.id+"/"+key; const t=bundle.images[key].source_updated_at;
        return <figure key={key}><a href={url} target="_blank" rel="noreferrer"><img style={{width:"100%"}} src={url} alt={labels[key]} /></a>
        <figcaption>{labels[key]}<br/>زمان داده {t ? new Date(t).toLocaleString("fa-IR",{timeZone:"Asia/Tehran"})+" تهران" : "نامشخص"}</figcaption></figure>; })}
    </div></>}
  </section>;
}
