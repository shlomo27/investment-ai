/**
 * Which of the figures the committee reads were followed by better returns,
 * over seven years of filings and prices. Admin only, free, no AI.
 * See backend app/services/evidence_test.py.
 */
import React, { useCallback, useEffect, useState } from "react";
import { EvidenceTest, performanceApi } from "../../api/client";
import { useLanguage } from "../../i18n/t";

const pct = (v: number | null | undefined) => (v == null ? "—" : `${v > 0 ? "+" : ""}${v.toFixed(1)}%`);
const RULES: Record<string, string> = {
  "Market cap below $500M": "שווי חברה מתחת ל־500 מיליון דולר",
  "Revenue down year on year 3 quarters running": "הכנסות יורדות 3 רבעונים ברצף",
  "Three-year average free cash flow negative": "תזרים מזומנים שלילי בממוצע 3 שנים",
  "Dividends above free cash flow": "דיבידנד גבוה מהתזרים",
  "Net debt above 4.5x EBITDA": "חוב גבוה מאוד ביחס לרווח",
};

const EvidenceTestPanel: React.FC = () => {
  const he = useLanguage() === "he";
  const L = (h: string, e: string) => (he ? h : e);
  const [data, setData] = useState<EvidenceTest | null>(null);
  const [failed, setFailed] = useState(false);
  const load = useCallback(async () => {
    try { setData(await performanceApi.evidenceTest()); setFailed(false); } catch { setFailed(true); }
  }, []);
  useEffect(() => { load(); }, [load]);
  const st = data?.status;
  const running = st?.state === "running" && Date.now() - new Date(st.at).getTime() < 5 * 60000;
  useEffect(() => {
    if (!running) return;
    const id = setInterval(load, 8000);
    return () => clearInterval(id);
  }, [running, load]);
  const start = async () => {
    try { await performanceApi.runEvidenceTest(); await load(); } catch { setFailed(true); }
  };
  const res = data?.result?.figures ? data.result : null;
  const line = (key: string, name: string, m: { avg: number | null; low: number | null; high: number | null }, note: string, tone: string) => (
    <div key={key} className="flex justify-between gap-3 border-b border-gray-800/60 pb-1.5">
      <div><p className={tone}>{name}</p><p className="text-gray-500">{note}</p></div>
      <p className="text-end whitespace-nowrap"><bdi dir="ltr" className="font-bold">{pct(m.avg)}</bdi>
        {m.low != null && <span className="block text-gray-500"><bdi dir="ltr">{pct(m.low)} … {pct(m.high)}</bdi></span>}</p>
    </div>
  );

  type Row = NonNullable<EvidenceTest["result"]>["figures"][number];
  const figure = (f: Row) => line(f.key, he ? f.he : f.en, f,
              `${L("חצי ראשון", "First half")} ${pct(f.early)} · ${L("חצי שני", "second half")} ${pct(f.late)}`,
              !f.holds ? "text-gray-300" : (f.avg ?? 0) > 0 ? "text-green-400 font-semibold" : "text-red-400 font-semibold");

  return (
    <div dir={he ? "rtl" : "ltr"} className="bg-gray-900 rounded-2xl p-5 border border-gray-800 space-y-3 text-xs">
      <div className="flex justify-between items-start gap-3">
        <div>
          <h3 className="font-bold text-base">{L("אילו נתונים באמת עזרו?", "Which figures really helped?")}</h3>
          <p className="text-gray-500 mt-1 leading-relaxed">
            {L("7 שנים של דוחות ומחירים: האם מניות זולות, צומחות או רווחיות עשו יותר מהאחרות ב־3 החודשים הבאים? חינם, בלי AI. הריצה גם מודדת כמה השוק משלם בכל ענף, והניתוחים ישתמשו בזה.",
               "Seven years of filings and prices: did cheap, growing or profitable stocks do better than the others over the next 3 months? Free, no AI. The run also measures what the market pays in each group, which the analyses then use.")}
          </p>
        </div>
        <button onClick={start} disabled={running} className="rounded-lg px-4 py-2 text-sm bg-blue-600 hover:bg-blue-700 disabled:opacity-50 shrink-0">
          {running ? "..." : L("הרץ", "Run")}
        </button>
      </div>
      {failed && <p className="text-red-400">{L("הפעולה נכשלה. נסה שוב.", "That failed. Try again.")}</p>}
      {running && <p className="text-blue-300">{st!.step === "filings" ? L(`קורא דוחות: ${st!.done} מתוך ${st!.total} חברות. אפשר לעזוב את הדף.`, `Reading filings: ${st!.done} of ${st!.total} companies. You can leave the page.`)
        : L(`מוריד מחירים: ${st!.done} מתוך ${st!.total}. אפשר לעזוב את הדף.`, `Loading prices: ${st!.done} of ${st!.total}. You can leave the page.`)}</p>}
      {st?.state === "failed" && <p className="text-red-400">{L("הריצה נעצרה", "The run stopped")}: <bdi dir="ltr">{st.error}</bdi></p>}
      {res && (
        <div className="space-y-3">
          <p className="text-gray-400 leading-relaxed">
            {L(`${res.stocks} מניות, ${res.months} חודשים, ${res.from} עד ${res.to}. המספר: כמה השליש הגבוה עשה יותר מהשליש הנמוך ב־3 חודשים. ירוק או אדום: רק מה שהחזיק בשני חצאי התקופה, לפי כלל שנקבע מראש.`,
               `${res.stocks} stocks, ${res.months} months, ${res.from} to ${res.to}. The number: how much more the top third made than the bottom third over 3 months. Green or red: only what held in both halves of the period, by a rule set in advance.`)}
          </p>
          {res.dear_pct != null && (
            <p className="text-amber-300">
              {L(`מודל התזרים, בלי הכיול החדש, מצא ש־${res.dear_pct}% מהמניות יקרות מדי.`, `The cash-flow model, without the new calibration, found ${res.dear_pct}% of stocks too dear.`)}
            </p>
          )}
          {res.together && (<>
            <p className="font-semibold text-sm">{L("ביחד", "Together")}</p>
            <div className="space-y-1.5">{[...res.together].reverse().map(figure)}</div>
            <p className="font-semibold text-sm pt-1">{L("כל נתון לבד", "Each figure alone")}</p>
          </>)}
          <div className="space-y-1.5">
            {[...res.figures].sort((a, b) => (b.avg ?? -99) - (a.avg ?? -99)).map(figure)}
          </div>
          <p className="font-semibold text-sm pt-1">{L("הכללים שפוסלים מניות", "The rules that exclude stocks")}</p>
          <p className="text-gray-500">{L("כמה עשו המניות שנפסלו מול כל השאר. מספר שלילי אומר שהכלל עזר.", "What the excluded stocks made against the rest. Negative means the rule helped.")}</p>
          <div className="space-y-1.5">
            {res.rules.map((x) => line(x.rule, he ? RULES[x.rule] ?? x.rule : x.rule, x,
              L(`כ־${x.stocks} מניות בחודש`, `About ${x.stocks} stocks a month`), "text-gray-300"))}
          </div>
          <p className="text-gray-500">{L(`בכל חודש 900 המניות הנסחרות ביותר באותו זמן. ${res.left} מהחברות כבר לא נסחרות, ול־${res.left_found} מהן נמצאו דוחות. בסך הכול יש נתונים ל־${res.covered_pct}% מהמקרים.`,
               `Each month, the 900 most traded stocks of that time. ${res.left} of the companies no longer trade, and filings were found for ${res.left_found}. In all, ${res.covered_pct}% of cases have data.`)}</p>
        </div>
      )}
    </div>
  );
};

export default EvidenceTestPanel;
