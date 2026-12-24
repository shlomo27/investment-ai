/**
 * What an analysis of a stock would be based on, exactly as the AI would read
 * it. Admin only and free: it runs no AI. See backend app/agents/evidence.py.
 */
import React, { useState } from "react";
import { marketApi, EvidenceReport } from "../../api/client";
import { useLanguage } from "../../i18n/t";

/** Names the server uses for missing evidence. */
const HE: Record<string, string> = {
  "price history": "היסטוריית מחירים", "market cap": "שווי שוק", "sector": "ענף",
  "8 quarters of revenue": "הכנסות ב־8 רבעונים", "revenue growth": "צמיחת הכנסות", "net income": "רווח נקי",
  "operating cash flow": "תזרים מפעילות", "change in share count": "שינוי במספר המניות",
  "P/E or a reported loss": "מכפיל רווח", "price to book or sales": "מכפיל הון או מכירות",
  "earnings against estimates": "רווח מול תחזית", "news": "חדשות",
  "three years of free cash flow": "תזרים חופשי ל־3 שנים", "net debt and EBITDA": "חוב נטו ו־EBITDA",
};

const EvidencePanel: React.FC = () => {
  const he = useLanguage() === "he";
  const L = (h: string, e: string) => (he ? h : e);
  const [symbols, setSymbols] = useState("AAPL, JPM, XOM, NVDA, PFE");
  const [report, setReport] = useState<EvidenceReport | null>(null);
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(false);

  const run = async () => {
    setBusy(true); setFailed(false); setReport(null);
    try { setReport(await marketApi.evidence(symbols)); } catch { setFailed(true); } finally { setBusy(false); }
  };

  return (
    <div dir={he ? "rtl" : "ltr"} className="bg-gray-900 rounded-2xl p-5 border border-gray-800 space-y-3">
      <div>
        <h3 className="font-bold">{L("בדיקת הנתונים לניתוח", "Evidence check")}</h3>
        <p className="text-xs text-gray-500 mt-1 leading-relaxed">
          {L("בודק אילו נתונים אמיתיים יש לכל מניה לפני שמנתחים אותה: דוחות מה־SEC, מחירים ותוצאות מול תחזית. חינם, בלי AI. עד 8 מניות.",
             "Which real figures exist for a stock before it is analysed: SEC filings, prices, results against estimates. Free, no AI. Up to 8 stocks.")}
        </p>
      </div>
      <div className="flex gap-2">
        <input value={symbols} onChange={(e) => setSymbols(e.target.value)} dir="ltr"
               className="flex-1 min-w-0 bg-gray-800 border border-gray-700 rounded-lg px-3 py-2 text-sm" />
        <button onClick={run} disabled={busy || !symbols.trim()}
                className="shrink-0 text-sm bg-blue-600 hover:bg-blue-700 disabled:opacity-50 rounded-lg px-4 py-2">
          {busy ? "..." : L("בדוק", "Check")}
        </button>
      </div>
      {failed && <p className="text-xs text-red-400">{L("הבדיקה נכשלה. נסה שוב.", "The check failed. Try again.")}</p>}
      {report && (
        <div className="divide-y divide-gray-800">
          {report.stocks.map((s) => (
            <div key={s.symbol} className="py-3 text-xs space-y-1">
              <div className="flex items-center justify-between gap-3">
                <p className="font-bold text-sm" dir="ltr">{s.symbol}{s.sector ? <span className="ms-2 text-xs font-normal text-gray-500">{s.sector}</span> : null}</p>
                <p className={`font-bold ${s.pct >= report.required_pct ? "text-green-400" : "text-red-400"}`}>
                  {s.pct}% · {s.pct >= report.required_pct ? L("מספיק לניתוח", "enough") : L("לא מספיק", "not enough")}
                </p>
              </div>
              {!!s.missing.length && (
                <p className="text-gray-400">{L("חסר", "Missing")}: {s.missing.map((m) => (he ? HE[m] ?? m : m)).join(", ")}</p>
              )}
              {s.errors.map((e) => <p key={e} className="text-red-400 break-words" dir="ltr">{e}</p>)}
              {s.text && (
                <details>
                  <summary className="cursor-pointer text-blue-400">{L("מה ה־AI יקבל", "What the AI would read")}</summary>
                  <pre dir="ltr" className="mt-2 whitespace-pre-wrap break-words text-[11px] text-gray-400 text-left">{s.text}</pre>
                </details>
              )}
            </div>
          ))}
        </div>
      )}
    </div>
  );
};

export default EvidencePanel;
