/**
 * Which recommendations worked, whether the committee's choice helps, and
 * whether the ranking that fills the pool does. Admin only, free, read-only.
 * See backend app/services/quality_tests.py. Hebrew and English only: the
 * labels come from the server in both.
 */
import React, { useEffect, useRef, useState } from "react";
import { performanceApi, QualityReport, QualityRow } from "../../api/client";
import { useLanguage } from "../../i18n/t";

const pct = (v: number | null | undefined) => (v == null ? "—" : `${v > 0 ? "+" : ""}${v.toFixed(1)}%`);
const tone = (r: QualityRow) => (!r.clear ? "text-gray-300" : (r.avg ?? 0) > 0 ? "text-green-400" : "text-red-400");

const QualityTestsPanel: React.FC = () => {
  const he = useLanguage() === "he";
  const L = (h: string, e: string) => (he ? h : e);
  const [report, setReport] = useState<QualityReport | null>(null);
  const [status, setStatus] = useState<any>(null);
  const [failed, setFailed] = useState(false);
  const timer = useRef<number | null>(null);

  const load = async () => {
    try {
      const r = await performanceApi.qualityTests();
      setReport(r.result);
      setStatus(r.status);
      return r.status;
    } catch { return null; }
  };
  const stop = () => { if (timer.current) window.clearInterval(timer.current); timer.current = null; };
  const poll = () => {
    stop();
    timer.current = window.setInterval(async () => {
      const st = await load();
      if (st && st.state !== "running") stop();
    }, 5000);
  };
  useEffect(() => {
    load().then((st) => st?.state === "running" && poll());
    return stop;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const run = async () => {
    setFailed(false);
    try { await performanceApi.runQualityTests(); await load(); poll(); }
    catch { setFailed(true); }
  };
  const running = status?.state === "running";

  const Extra: React.FC<{ label: string; r?: QualityRow }> = ({ label, r }) =>
    !r || !r.n ? null : (
      <p className="text-gray-500 mt-0.5">
        {label}: <bdi dir="ltr" className={`font-medium ${tone(r)}`}>{pct(r.avg)}</bdi>
        {r.low != null && <> (<bdi dir="ltr">{pct(r.low)} … {pct(r.high)}</bdi>)</>} · {r.n}
      </p>
    );

  const Rows: React.FC<{ rows: (QualityRow & { label: string })[] }> = ({ rows }) => (
    <div className="divide-y divide-gray-800">
      {rows.filter((r) => r.n > 0).map((r) => (
        <div key={r.label} className="py-2 flex items-start justify-between gap-3 text-xs">
          <div className="min-w-0">
            <p className="text-gray-200">{r.label}</p>
            <p className="text-gray-500 mt-0.5">
              {r.n} · {L("ניצחו את השוק", "beat the market")} {r.beat_pct ?? "—"}%
            </p>
            <Extra label={L("אחרי 90 יום", "After 90 days")} r={r.day90} />
            <Extra label={L("מול הנדחות באותו שבוע", "Against same-week refusals")} r={r.same_week} />
            <Extra label={L("קניות לפני 18.8, מול הנדחות", "Buys before Aug 18, against refusals")} r={r.before} />
            <Extra label={L("קניות מ־18.8, מול הנדחות", "Buys from Aug 18, against refusals")} r={r.after} />
          </div>
          <div className="text-end shrink-0">
            <p className={`font-bold ${tone(r)}`}><bdi dir="ltr">{pct(r.avg)}</bdi></p>
            <p className="text-gray-500 mt-0.5">
              {r.low == null ? L("מעט מדי נתונים", "too few") : <bdi dir="ltr">{pct(r.low)} … {pct(r.high)}</bdi>}
            </p>
          </div>
        </div>
      ))}
    </div>
  );
  const named = (rows: QualityRow[]) => rows.map((r) => ({ ...r, label: (he ? r.he : r.en) || r.key || "" }));
  const Title: React.FC<{ children: React.ReactNode }> = ({ children }) => (
    <p className="text-sm font-semibold text-gray-200 pt-2">{children}</p>
  );
  const calls = report?.calls;
  const pool = report?.pool;

  return (
    <div dir={he ? "rtl" : "ltr"} className="bg-gray-900 rounded-2xl p-5 border border-gray-800 space-y-3">
      <div className="flex items-start justify-between gap-3">
        <div>
          <h3 className="font-bold">{L("בדיקת איכות ההמלצות", "Recommendation quality tests")}</h3>
          <p className="text-xs text-gray-500 mt-1 leading-relaxed">
            {L("אילו סוגי המלצות עבדו, האם הבחירה של הוועדה עוזרת, והאם הדירוג שבוחר מה לנתח עוזר. חינם, ולא משנה כלום.",
               "Which kinds worked, whether the committee's choice helps, and whether the ranking that picks what to analyse does. Free; changes nothing.")}
          </p>
        </div>
        <button onClick={run} disabled={running}
                className="shrink-0 text-sm bg-blue-600 hover:bg-blue-700 disabled:opacity-50 rounded-lg px-4 py-2">
          {running ? "..." : L("הרץ", "Run")}
        </button>
      </div>
      {running && (
        <p className="text-xs text-amber-300">
          {status.step === "pool"
            ? `${L("מוריד מחירים", "Fetching prices")}: ${status.done ?? 0} / ${status.total ?? 0}`
            : L("בודק את ההמלצות...", "Testing the calls...")}
        </p>
      )}
      {(failed || status?.state === "failed") && (
        <p className="text-xs text-red-400">{L("הבדיקה נכשלה", "The test failed")} <bdi dir="ltr">{status?.error ?? ""}</bdi></p>
      )}

      {report && (
        <p className="text-[11px] text-gray-500 leading-relaxed">
          {L("כל מספר הוא הפער מול S&P 500, ומתחתיו הטווח הסביר. צבע מופיע רק כשכל הטווח בצד אחד של האפס. בלי צבע אי אפשר להסיק כלום, וגם תוצאה צבועה אחת או שתיים יכולות להיות מקרה.",
             "Each figure is the gap to the S&P 500, with its likely range below. Colour appears only when the whole range is on one side of zero. Without it nothing can be concluded, and one or two coloured rows can still be chance.")}
          {" "}
          {L("\"מול הנדחות באותו שבוע\" הוא המבחן ההוגן לבחירה עצמה: אותם ימים, אותו סוג מניות.",
             "\"Against same-week refusals\" is the fair test of the choice itself: same days, same kind of stocks.")}
        </p>
      )}
      {calls && (
        <>
          <Title>1. {L("האם הבחירה של הוועדה עוזרת? (אחרי 30 יום)", "Does the committee's choice help? (after 30 days)")}</Title>
          <p className="text-[11px] text-gray-500">{L("מה עשתה המניה עצמה אחרי ההחלטה.", "What the stock itself did after the decision.")}</p>
          <Rows rows={named(calls.verdicts)} />
          <Title>2. {L("אילו המלצות עבדו? (אחרי 30 יום)", "Which calls worked? (after 30 days)")}</Title>
          <Rows rows={named(calls.kinds)} />
          <Title>3. {L("האם עזר לחכות יותר? (אותן המלצות)", "Did waiting longer help? (same calls)")}</Title>
          <Rows rows={calls.horizons.map((h) => ({ ...h, label: L(`אחרי ${h.days} ימים`, `After ${h.days} days`) }))} />
          {!!calls.sectors?.length && (
            <>
              <Title>4. {L("לפי ענף", "By sector")}</Title>
              <Rows rows={named(calls.sectors)} />
            </>
          )}
        </>
      )}
      {report?.pool_error && <p className="text-xs text-red-400" dir="ltr">{report.pool_error}</p>}
      {pool && (
        <>
          <Title>5. {L("האם הדירוג שבוחר מה לנתח עוזר?", "Does the ranking that picks what to analyse help?")}</Title>
          <p className="text-[11px] text-gray-500 leading-relaxed">
            {L(`${pool.months} חודשים, ${pool.from} עד ${pool.to}. בכל חודש נבחרות 100 מתוך 900 המניות הנסחרות ביותר באותו זמן, כולל חברות שנמחקו מאז (${pool.left_market} יציאות מהמסחר). הפער החודשי מול ממוצע ה־900, אחרי עלות של ${pool.cost_pct}% לכל קנייה או מכירה.`,
               `${pool.months} months, ${pool.from} to ${pool.to}. Each month 100 of the 900 most traded stocks of that time, companies since delisted included (${pool.left_market} left the market). Monthly gap to the average of the 900, after ${pool.cost_pct}% on each purchase or sale.`)}
          </p>
          <p className={`text-xs font-semibold ${pool.winner ? "text-green-400" : "text-gray-300"}`}>
            {pool.winner
              ? L(`לפי הכלל שנקבע מראש, כדאי להחליף ל: ${pool.rules.find((r) => r.key === pool.winner)?.he}`,
                  `By the rule set in advance, replace it with: ${pool.rules.find((r) => r.key === pool.winner)?.en}`)
              : L("לפי הכלל שנקבע מראש, אין סיבה להחליף את הדירוג.", "By the rule set in advance, there is no reason to replace the ranking.")}
          </p>
          <div className="divide-y divide-gray-800">
            {pool.rules.map((r) => (
              <div key={r.key} className="py-2 text-xs space-y-1">
                <div className="flex items-start justify-between gap-3">
                  <p className="text-gray-200">{he ? r.he : r.en}</p>
                  <div className="text-end shrink-0">
                    <p className={`font-bold ${tone(r)}`}><bdi dir="ltr">{pct(r.avg)}</bdi></p>
                    <p className="text-gray-500"><bdi dir="ltr">{pct(r.low)} … {pct(r.high)}</bdi></p>
                  </div>
                </div>
                <p className="text-gray-500">
                  {L("חצי ראשון", "First half")} <bdi dir="ltr">{pct(r.early)}</bdi> · {L("חצי שני", "second half")} <bdi dir="ltr">{pct(r.late)}</bdi>
                  {" · "}{L("מניות שמתחלפות בחודש", "replaced each month")} {r.turnover_pct ?? "—"}%
                </p>
                <p className="text-gray-500">
                  {Object.entries(r.years).map(([y, v]) => <span key={y} className="inline-block me-3">{y}: <bdi dir="ltr">{pct(v)}</bdi></span>)}
                </p>
              </div>
            ))}
          </div>
        </>
      )}
    </div>
  );
};

export default QualityTestsPanel;
