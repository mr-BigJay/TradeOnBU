import { useEffect, useState } from "react";
import { apiFetch } from "./api";

import "./goldReport.css";

type Row = { ticket: number; side: string; lots: number; price: number; profit: number };
type Snapshot = { state: string; timestamp?: number; summary?: { opened: number; open: number; booked: number; floating: number }; currency?: string; positions?: Row[]; deals?: Row[] };

const amount = new Intl.NumberFormat("fa-IR", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const count = new Intl.NumberFormat("fa-IR");
function tone(value?: number) {
  return value && value > 0 ? "gain" : value && value < 0 ? "loss" : "";
}
function Rows({ rows, currency }: { rows: Row[]; currency: string }) {
  return <div className="gold-scroll"><table><thead><tr>
    {["شناسه", "جهت", "حجم (لات)", "قیمت", `سود و زیان (${currency})`].map(label => <th key={label}>{label}</th>)}
  </tr></thead><tbody>{rows.map(row => <tr key={row.ticket}>
    <td><bdi>{row.ticket}</bdi></td><td><span className={"gold-side " + row.side}>{row.side === "buy" ? "خرید" : "فروش"}</span></td>
    <td><bdi>{amount.format(row.lots)}</bdi></td><td><bdi>{amount.format(row.price)}</bdi></td>
    <td className={tone(row.profit)}><bdi>{amount.format(row.profit)}</bdi></td>
  </tr>)}</tbody></table></div>;
}

export function GoldReportPage() {
  const [data, setData] = useState<Snapshot | null>(null);
  const [error, setError] = useState(false);
  const [history, setHistory] = useState(true);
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
  const summary = data?.summary;
  const currency = data?.currency || "USD";
  const positions = data?.positions || [];
  const deals = data?.deals || [];
  const rows = history ? deals : positions;
  const online = !error && fresh && data?.state === "ok";
  const status = error ? "خطای دریافت" : !data ? "در حال دریافت" : data.state === "waiting" ? "در انتظار گزارش" :
    !fresh ? "گزارش قدیمی" : online ? "گزارش به‌روز" : "حساب قطع است";
  function metric(label: string, value: number | undefined, money: boolean, note: string) {
    return <article className="gold-metric"><span>{label}</span>
      <strong className={money ? tone(value) : ""}><bdi>{value == null ? "—" : (money ? amount : count).format(value)}</bdi>
        {money && <small>{currency}</small>}</strong><footer>{note}</footer></article>;
  }
  return <section dir="rtl" className="gold-report">
    <header className="gold-head"><div className="gold-brand"><span className="gold-mark" aria-hidden="true">Au</span>
      <div><h1>ربات طلای آلپاری</h1><p>حساب دمو · <bdi>XAUUSD_i</bdi> · یک‌دقیقه‌ای</p></div></div>
      <div className="gold-sync"><span className={"gold-status " + (online ? "online" : "")}>{status}</span>
        {data?.timestamp && <p>آخرین گزارش به وقت تهران<br/><time>{new Date(data.timestamp * 1000).toLocaleString("fa-IR", {timeZone:"Asia/Tehran"})}</time></p>}
      </div></header>
    {data?.state === "ok" && <>
      <div className="gold-metrics">
        {metric("سود و زیان ثبت‌شده", summary?.booked, true, "خالص پس از هزینه‌ها")}
        {metric("سود و زیان شناور", summary?.floating, true, "پوزیشن‌های باز فعلی")}
        {metric("کل پوزیشن‌های بازشده", summary?.opened, false, "از ابتدای سابقهٔ موجود")}
        {metric("پوزیشن‌های باز", summary?.open ?? positions.length, false, "در زمان آخرین گزارش")}
      </div>
      {!summary && <p className="gold-note">آمار تجمیعی پس از به‌روزرسانی گزارش‌گیر نمایش داده می‌شود.</p>}
      <section className="gold-list"><div className="gold-list-head"><h2>فعالیت معاملاتی</h2>
        <div className="gold-switch">{[[true, "تاریخچهٔ اجراها"], [false, "پوزیشن‌های باز"]].map(([value,label]) =>
          <button type="button" key={String(label)} aria-pressed={history === value} onClick={() => setHistory(value === true)}>{String(label)}</button>)}</div></div>
        <p>{history ? "آخرین اجراهای سفارش در هفت روز گذشته" : "پوزیشن‌های باز ربات روی طلا"}</p>
        {rows.length ? <Rows rows={rows} currency={currency}/> : <div className="gold-empty">
          {history ? "در این بازه اجرای سفارشی ثبت نشده است." : "در حال حاضر پوزیشن بازی ثبت نشده است."}</div>}
      </section></>}
  </section>;
}
