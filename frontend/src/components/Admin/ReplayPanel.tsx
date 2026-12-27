/**
 * The committee on past days: a few stocks analysed as if it were that day,
 * and what they did next against the market. Admin only, costs money, so it
 * asks twice. See backend app/services/replay.py.
 */
import React, { useCallback, useEffect, useState } from "react";
import { ReplayReport, performanceApi } from "../../api/client";
import { useLanguage } from "../../i18n/t";

const pct = (v: number | null | undefined) => (v == null ? "—" : `${v > 0 ? "+" : ""}${v.toFixed(1)}%`);
const color = (v: number | null | undefined) => (v == null ? "text-gray-500" : v > 0 ? "text-green-400" : "text-red-400");
const buys = (v: string | null) => v === "BUY" || v === "STRONG_BUY";
/** Enough learning before the exam is worth opening. */
const EXAM_FROM = 60;

const ReplayPanel: React.FC = () => {
  const he = useLanguage() === "he";
  const L = (h: string, e: string) => (he ? h : e);
  const [data, setData] = useState<ReplayReport | null>(null);
  const [ask, setAsk] = useState<{ count: number; part: "learn" | "exam" } | null>(null);
  const [failed, setFailed] = useState(false);
  const [open, setOpen] = useState<number | null>(null);
  const [texts, setTexts] = useState<Record<number, { why?: string; against?: string; failed?: boolean }>>({});

  const load = useCallback(async () => {
    try {
      const got = await performanceApi.replay();
      if (!Array.isArray(got?.versions)) throw new Error("unexpected answer");
      setData(got);
      setFailed(false);
    } catch { setFailed(true); }
  }, []);
  useEffect(() => { load(); }, [load]);
  const running = data?.status?.state === "running" && Date.now() - new Date(data.status.at).getTime() < 10 * 60000;
  useEffect(() => {
    if (!running) return;
    const id = setInterval(load, 10000);
    return () => clearInterval(id);
  }, [running, load]);

  const go = async () => {
    if (!ask) return;
    const job = ask;
    setAsk(null);
    try { await performanceApi.runReplay(job.count, job.part); await load(); } catch { setFailed(true); }
  };
  const show = (id: number) => {
    setOpen(open === id ? null : id);
    if (texts[id] && !texts[id].failed) return;
    performanceApi.replayReason(id).then((x) => setTexts((o) => ({ ...o, [id]: x }))).catch(() => setTexts((o) => ({ ...o, [id]: { failed: true } })));
  };
  const cost = (n: number) => `$${Math.max(1, Math.round(n * (data?.cost_each_usd ?? 0.2)))}`;
  const now = data?.versions.find((v) => v.current);

  const block = (title: string, part: NonNullable<typeof now>["learn"]) => (
    <div className="bg-gray-800/50 rounded-xl p-3 space-y-1 text-gray-300">
      <p className="font-semibold">{title} · {part.analysed} {L("ניתוחים", "analyses")}</p>
      {(["30", "60"] as const).map((a) => part[a].n > 0 && (
        <p key={a}>
          {L(`אחרי ${a} יום, מול S&P 500: שניהם היו קונים`, `After ${a} days against the S&P 500: both would buy`)}{" "}
          <bdi dir="ltr" className={color(part[a].positive)}>{pct(part[a].positive)}</bdi> ({part[a].positives}) · {L("השאר", "the rest")}{" "}
          <bdi dir="ltr" className={color(part[a].rest)}>{pct(part[a].rest)}</bdi> ({part[a].n - part[a].positives})
          {part[a].gap != null && <> · {L("ציון גבוה מול נמוך", "high score against low")}{" "}
            <bdi dir="ltr">{pct(part[a].gap)} ({pct(part[a].low)} … {pct(part[a].high)})</bdi></>}
        </p>
      ))}
    </div>
  );

  return (
    <div dir={he ? "rtl" : "ltr"} className="bg-gray-900 rounded-2xl p-5 border border-gray-800 space-y-3 text-xs">
      <div>
        <h3 className="font-bold text-base">{L("הוועדה על תאריכים מהעבר", "The committee on past days")}</h3>
        <p className="text-gray-500 mt-1 leading-relaxed">
          {L("מניות אקראיות מנותחות כאילו היום הוא יום בעבר, רק עם מה שהיה ידוע אז, ואז רואים מה קרה להן מול השוק. התאריכים הם מפברואר 2026, אחרי שה־AI סיים ללמוד, כדי שלא יזכור את התוצאה. אין כאן תחזיות אנליסטים מאותו זמן, ולכן זה קרוב לניתוח רגיל אבל לא זהה.",
             "Random stocks are analysed as if it were a day in the past, with only what was known then, and compared with the market afterwards. The days are from February 2026, after the AI's training ended, so that it cannot remember the outcome. Analysts' targets of the time are not available, so it is close to a normal analysis but not identical.")}
        </p>
      </div>

      {failed && <p className="text-red-400">{L("הפעולה נכשלה. נסה שוב.", "That failed. Try again.")}</p>}
      {data && !data.ready && <p className="text-amber-300">{L("אין תאריכים מתאימים למודל הנוכחי: הוא למד גם על התקופה הזו.", "No day suits the current model: its training covers this period.")}</p>}
      {running && data?.status && <p className="text-blue-300">{L(`רץ: ${data.status.done} מתוך ${data.status.total}. אפשר לעזוב את הדף.`, `Running: ${data.status.done} of ${data.status.total}. You can leave the page.`)}</p>}
      {data?.status?.state === "failed" && <p className="text-red-400">{L("הריצה נעצרה", "The run stopped")}: <bdi dir="ltr">{data.status.error}</bdi></p>}

      {now && now.learn.analysed > 0 && block(L("תאריכי למידה", "Learning days"), now.learn)}
      {now && now.learn.analysed > 0 && now.learn.analysed < 60 && (
        <p className="text-amber-300 leading-relaxed">
          {L("עדיין מעט מניות. ב־5 מניות, מזל לבדו יכול להזיז את הממוצע בערך 9% לכל כיוון. כרגע כדאי לקרוא את הנימוקים ולחפש טעויות, לא להסיק מהאחוזים.",
             "Still few stocks. With 5, luck alone can move the average by about 9% either way. For now read the reasoning for mistakes rather than draw conclusions from the percentages.")}
        </p>
      )}
      {now && now.excluded.analysed > 0 && now.excluded["30"].n > 0 && (
        <p className="text-gray-400">
          {L(`נפסלו בכלל קבוע, בלי עלות: ${now.excluded.analysed}. אחרי 30 יום מול השוק:`, `Excluded by a fixed rule, at no cost: ${now.excluded.analysed}. After 30 days against the market:`)}{" "}
          <bdi dir="ltr" className={color(now.excluded["30"].all)}>{pct(now.excluded["30"].all)}</bdi>
        </p>
      )}
      {now && now.exam.analysed > 0 && block(L("מבחן סופי", "Final exam"), now.exam)}

      {data && data.rows.length > 0 && (
        <div className="space-y-2">
          {data.rows.map((r) => (
            <div key={r.id} className="border border-gray-800 rounded-xl px-3 py-2">
              <div className="flex items-center gap-x-3 gap-y-1 flex-wrap">
                <span className="font-bold font-mono">{r.symbol}</span>
                <span className="text-gray-500">{new Date(r.as_of).toLocaleDateString(he ? "he-IL" : undefined)}</span>
                {r.excluded.length === 0 && r.score != null && <span className="text-gray-400">{Math.round(r.score)}%</span>}
                <span className={r.positive ? "text-green-400" : "text-gray-400"}>
                  {r.excluded.length ? L("נפסלה בכלל קבוע", "excluded by a rule")
                    : r.positive ? L("שניהם היו קונים", "both would buy")
                    : buys(r.analyst) ? L("רק האנליסט היה קונה", "only the analyst would buy")
                    : buys(r.chair) ? L("רק היו״ר היה קונה", "only the chair would buy") : L("לא היו קונים", "would not buy")}
                </span>
                <span className="flex-1" />
                <span>{L("מניה", "Stock")} <bdi dir="ltr">{pct(r.after)}</bdi> · S&P <bdi dir="ltr">{pct(r.market)}</bdi> · {L("פער", "gap")}{" "}
                  <bdi dir="ltr" className={`font-bold ${color(r.x30)}`}>{pct(r.x30)}</bdi></span>
                <button onClick={() => show(r.id)} className="border border-gray-700 rounded-lg px-2 py-1 text-gray-300">
                  {open === r.id ? L("הסתר", "Hide") : L("נימוק", "Why")}
                </button>
              </div>
              {open === r.id && (
                <div dir="auto" className="mt-2 pt-2 border-t border-gray-800 text-gray-400 leading-relaxed space-y-1">
                  {!texts[r.id] ? L("טוען...", "Loading...") : (<>
                    {r.excluded.length > 0 && <p dir="ltr">{r.excluded.join("; ")}</p>}
                    {texts[r.id].failed ? <p className="text-red-400">{L("הטקסט לא נטען. סגור ופתח שוב.", "The text did not load. Close and open it again.")}</p>
                      : r.excluded.length === 0 && <p>{texts[r.id].why || "—"}</p>}
                    {texts[r.id].against && <p><b>{L("נגד:", "Against:")}</b> {texts[r.id].against}</p>}
                  </>)}
                </div>
              )}
            </div>
          ))}
          <p className="text-gray-500">{L("הפער הוא אחרי 30 יום.", "The gap is after 30 days.")}{data.skipped > 0 && ` ${L(`דולגו מחוסר נתונים, בלי עלות: ${data.skipped}.`, `Skipped for lack of data, at no cost: ${data.skipped}.`)}`}</p>
        </div>
      )}

      {data?.ready && !running && (ask ? (
        <div className="bg-amber-950/40 border border-amber-700/50 rounded-xl p-3 space-y-3">
          <p className="text-amber-200">
            {ask.part === "exam"
              ? L(`מבחן סופי: ${ask.count} ניתוחים, כ־${cost(ask.count)}. פותחים אותו רק כשסיימנו לשנות. אם נשפר לפיו, הוא כבר לא מבחן.`, `Final exam: ${ask.count} analyses, about ${cost(ask.count)}. Open it only when we are done changing. Improving on it would end its use as an exam.`)
              : L(`להריץ ${ask.count} ניתוחים? העלות המשוערת: כ־${cost(ask.count)}.`, `Run ${ask.count} analyses? Estimated cost: about ${cost(ask.count)}.`)}
          </p>
          <div className="flex gap-2">
            <button onClick={go} className="rounded-lg px-4 py-2 text-sm bg-amber-600 hover:bg-amber-700">{L("כן, להריץ", "Yes, run")}</button>
            <button onClick={() => setAsk(null)} className="rounded-lg px-4 py-2 text-sm bg-gray-800 hover:bg-gray-700">{L("ביטול", "Cancel")}</button>
          </div>
        </div>
      ) : (
        <div className="flex gap-2 flex-wrap">
          {[5, 25, 50].map((n) => (
            <button key={n} onClick={() => setAsk({ count: n, part: "learn" })}
                    className={`rounded-lg px-4 py-2 text-sm ${n === 5 ? "bg-blue-600 hover:bg-blue-700" : "bg-gray-800 hover:bg-gray-700"}`}>
              {L(`הרץ ${n} מניות`, `Run ${n} stocks`)} ({cost(n)})
            </button>
          ))}
          {now && now.learn.analysed >= EXAM_FROM && (
            <button onClick={() => setAsk({ count: 50, part: "exam" })} className="rounded-lg px-4 py-2 text-sm bg-gray-800 hover:bg-gray-700">
              {L("מבחן סופי", "Final exam")}
            </button>
          )}
        </div>
      ))}
    </div>
  );
};

export default ReplayPanel;
