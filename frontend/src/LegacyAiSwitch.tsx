import { useEffect, useState } from "react";
import { apiFetch } from "./api";

export function LegacyAiSwitch() {
  const [enabled, setEnabled] = useState<boolean | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => {
    apiFetch("/api/gui/liquidity/legacy-switch").then(r => setEnabled(r.enabled)).catch(e => setError(String(e)));
  }, []);
  return <section className="card"><label><input type="checkbox" checked={enabled === true}
    disabled={enabled === null || busy} onChange={async e => {
      const next = e.target.checked;
      setBusy(true);
      try {
        const r = await apiFetch("/api/gui/liquidity/legacy-switch?enabled=" + next, {method: "PUT"});
        setEnabled(r.enabled); setError("");
      } catch (reason) { setError(String(reason)); } finally { setBusy(false); }
    }} /> فعال‌سازی تحلیل هوش مصنوعی A / B / C</label>{error && <p role="alert">{error}</p>}</section>;
}
