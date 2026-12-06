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
type Bundle = { id: string; method: string; received_at: string; images: Record<Source, {source_updated_at: string | null}> };

export function LiquidityInputsPage() {
  const [bundle, setBundle] = useState<Bundle | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    const refresh = () => apiFetch("/api/gui/liquidity/inputs/latest").then(setBundle).catch(e => setError(String(e)));
    refresh();
    const timer = setInterval(refresh, 60000);
    return () => clearInterval(timer);
  }, []);
  return <section className="card" dir="rtl"><h1>هوش نقدینگی</h1>
    <LiquidityControls />
    {error && <p role="alert">{error}</p>}
    {bundle && <><h2>آخرین مجموعه · {bundle.method === "browser" ? "دریافت خودکار" : "بارگذاری قبلی"}</h2><p>زمان بارگذاری {new Date(bundle.received_at).toLocaleString("fa-IR",{timeZone:"Asia/Tehran"})} تهران</p>
    <div style={{display:"grid",gridTemplateColumns:"repeat(auto-fit,minmax(210px,1fr))",gap:"1rem"}}>
      {sources.map(key => { const url = "/api/gui/liquidity/inputs/"+bundle.id+"/"+key; const t=bundle.images[key].source_updated_at;
        return <figure key={key}><a href={url} target="_blank" rel="noreferrer"><img style={{width:"100%"}} src={url} alt={labels[key]} /></a>
        <figcaption>{labels[key]}<br/>زمان داده {t ? new Date(t).toLocaleString("fa-IR",{timeZone:"Asia/Tehran"})+" تهران" : "نامشخص"}</figcaption></figure>; })}
    </div></>}
  </section>;
}
