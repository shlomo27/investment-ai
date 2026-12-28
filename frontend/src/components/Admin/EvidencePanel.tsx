/**
 * What an analysis of a stock would be based on, exactly as the AI would read
 * it. Admin only and free: it runs no AI. See backend app/agents/evidence.py.
 */
import React, { useEffect, useRef, useState } from "react";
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

const RULE_HE: Record<string, string> = {
  "Market cap below": "שווי שוק מתחת ל־500 מיליון דולר", "Revenue down": "ההכנסות ירדו 3 רבעונים ברצף",
  "Three-year average free": "תזרים חופשי שלילי ב־3 השנים האחרונות", "Dividends above": "דיבידנד גבוה מהתזרים החופשי",
  "Net debt above": "חוב גבוה מדי ביחס לרווח", "Analyst consensus is to sell": "האנליסטים ממליצים למכור",
};

const EvidencePanel: React.FC = () => {
  const he = useLanguage() === "he";
  const L = (h: string, e: string) => (he ? h : e);
  const [symbols, setSymbols] = useState("AAPL, JPM, XOM, NVDA, PFE");
  const [report, setReport] = useState<EvidenceReport | null>(null);
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(false);

  const [scan, setScan] = useState<Awaited<ReturnType<typeof marketApi.coverage>> | null>(null);
  const [copied, setCopied] = useState(false);
  const timer = useRef<number | null>(null);
  const stop = () => { if (timer.current) window.clearInterval(timer.current); timer.current = null; };
  const loadScan = async () => {
    try {
      const r = await marketApi.coverage();
      setScan(r);
      if (r.status?.state === "running") {
        if (!timer.current) timer.current = window.setInterval(loadScan, 5000);
      } else stop();
    } catch { /* the next tick tries again */ }
  };
  useEffect(() => {
    loadScan();
    return stop;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  const runScan = async () => {
    try { await marketApi.runCoverage(); await loadScan(); } catch { setFailed(true); }
  };
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(scan!.result!.text);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 2500);
    } catch { /* the text can still be selected by hand */ }
  };
  const scanning = scan?.status?.state === "running";

  /** Whether a purchase is still possible, before any AI is paid. */
  const ruled = (why: string[]) => {
    if (!why.length) return L("יכולה לעבור: הוועדה תנתח אותה.", "Can pass: the committee would analyse it.");
    const n = why[0].match(/supports is ([+-][\d.]+)%.*?([+-][\d.]+)%/);
    return L("נפסלת בלי תשלום: ", "Ruled out at no cost: ") + (!he ? why.join("; ")
      : n ? `הנתונים תומכים ב־\u2066${n[1]}%\u2069 לכל היותר, ונדרש \u2066${n[2]}%\u2069.`
      : why[0].startsWith("No independent") ? "אין מקור שתומך בערך גבוה מהמחיר."
      : why.map((w) => RULE_HE[Object.keys(RULE_HE).find((k) => w.startsWith(k)) ?? ""] ?? w).join(", ") + ".");
  };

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
              {s.target !== undefined && (<>
                <p className={s.target ? "text-gray-300" : "text-red-400"}>
                  {s.target
                    ? <>{L("תחזית האנליסטים:", "Analysts' target:")} <bdi dir="ltr">${s.target.toFixed(2)} ({(s.target_pct ?? 0) > 0 ? "+" : ""}{s.target_pct}%)</bdi></>
                    : L("אין תחזית אנליסטים. בלעדיה הוועדה לא יכולה לאשר מניה בעלייה.", "No analysts' target. Without it the committee cannot approve a rising stock.")}
                  {s.results_on && <> · {L("דוח הבא:", "Next results:")} {new Date(s.results_on).toLocaleDateString(he ? "he-IL" : undefined)}</>}
                </p>
                <p className={s.ruled_out?.length ? "text-amber-300" : "text-green-400"}>{ruled(s.ruled_out ?? [])}</p>
              </>)}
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

      <div className="pt-3 border-t border-gray-800 space-y-2">
        <div className="flex items-start justify-between gap-3">
          <div>
            <p className="text-sm font-semibold">{L("סריקת כל המניות", "Scan every stock")}</p>
            <p className="text-xs text-gray-500 mt-1 leading-relaxed">
              {L("בודק לכמה מכל המניות יש דוחות מלאים, ומה חסר לשאר. חינם. אפשר לעזוב את העמוד ולחזור.",
                 "How many of all the stocks have complete filings, and what the rest lack. Free. You can leave the page and come back.")}
            </p>
          </div>
          <button onClick={runScan} disabled={scanning}
                  className="shrink-0 text-sm bg-blue-600 hover:bg-blue-700 disabled:opacity-50 rounded-lg px-4 py-2">
            {scanning ? "..." : L("סרוק", "Scan")}
          </button>
        </div>
        {scanning && <p className="text-xs text-amber-300">{L("נסרקו", "Scanned")} {scan?.status.done ?? 0} / {scan?.status.total || "…"}</p>}
        {scan?.status?.state === "failed" && <p className="text-xs text-red-400" dir="ltr">{scan.status.error}</p>}
        {scan?.result && !scanning && (
          <>
            <button onClick={copy}
                    className={`text-sm rounded-lg px-4 py-2 border transition-colors ${copied
                      ? "bg-green-900/50 border-green-600 text-green-300"
                      : "bg-gray-800 border-gray-700 text-gray-200 hover:border-gray-500"}`}>
              {copied ? `✓ ${L("הועתק", "Copied")}` : `📋 ${L("העתק את התוצאה", "Copy the result")}`}
            </button>
            <pre dir="ltr" className="max-h-96 overflow-y-auto whitespace-pre-wrap break-words text-[11px] text-gray-400 text-left">{scan.result.text}</pre>
          </>
        )}
      </div>
    </div>
  );
};

export default EvidencePanel;
