import { useEffect, useState } from "react";
import { apiFetch } from "./api";

type Row = { ticket: number; side: string; lots: number; price: number; profit: number };
type Snapshot = { state: string; timestamp?: number; currency?: string; positions?: Row[]; deals?: Row[] };

function Rows({ title, rows, currency }: { title: string; rows: Row[]; currency: string }) {
  return <section><h3>{title}</h3>{rows.length === 0 ? <p>رکوردی ثبت نشده.</p> :
    <table><thead><tr>{["شناسه", "سمت", "حجم (لات)", "قیمت", "سود معامله (" + currency + ")"].map(x => <th key={x}>{x}</th>)}</tr></thead>
    <tbody>{rows.map(r => <tr key={r.ticket}><td>{r.ticket}</td><td>{r.side === "buy" ? "خرید" : "فروش"}</td><td>{r.lots}</td><td>{r.price}</td><td>{r.profit}</td></tr>)}</tbody></table>}</section>;
}

export function GoldReportPage() {
  const [data, setData] = useState<Snapshot | null>(null);
  const [error, setError] = useState(false);
  useEffect(() => {
    let active = true;
    const update = async () => {
      try {
        const result = await apiFetch("/api/gui/gold/report");
        if (active) { setData(result); setError(false); }
      } catch { if (active) setError(true); }
    };
    void update();
    const timer = window.setInterval(update, 15000);
    return () => { active = false; window.clearInterval(timer); };
  }, []);
  const fresh = !!data?.timestamp && Date.now() / 1000 - data.timestamp < 90;
  return <section dir="rtl"><h1>ربات طلای آلپاری</h1>
    <p>{error ? "دریافت گزارش ممکن نشد." : !data ? "در حال دریافت…" : data.state === "waiting" ? "در انتظار اولین گزارش حساب دمو" :
      !fresh ? "گزارش قدیمی است" : data.state === "ok" ? "گزارش حساب دمو به‌روز است" : "اتصال به حساب دموی تعیین‌شده برقرار نیست"}</p>
    {data?.timestamp && <p>زمان گزارش به وقت تهران · {new Date(data.timestamp * 1000).toLocaleString("fa-IR", {timeZone:"Asia/Tehran"})}</p>}
    {data?.state === "ok" && <><Rows title="پوزیشن‌های باز طلا" rows={data.positions || []} currency={data.currency || ""}/>
      <Rows title="آخرین اجراهای سفارش در هفت روز گذشته" rows={data.deals || []} currency={data.currency || ""}/></>}
  </section>;
}
