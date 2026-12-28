/**
 * The new system on past days: what each of its steps would have bought, and
 * what became of it beside the S&P 500. The first two steps are free. The
 * committee costs money, so it asks twice. See backend app/services/replay.py.
 */
import React, { useCallback, useEffect, useRef, useState } from "react";
import { ReplayReport, performanceApi } from "../../api/client";
import { useLanguage, useLocale } from "../../i18n/t";

const pct = (v: number | null) => (v == null ? "—" : `${v > 0 ? "+" : ""}${v.toFixed(1)}%`);
const tone = (v: number | null) => (v == null ? "text-gray-500" : v > 0 ? "text-green-400" : v < 0 ? "text-red-400" : "text-gray-300");
/** A run that has said nothing for this long died with its server. */
const SILENT_MS = 10 * 60000;

const NewSystem: React.FC = () => {
  const he = useLanguage() === "he";
  const locale = useLocale();
  const L = (h: string, e: string) => (he ? h : e);
  const [data, setData] = useState<ReplayReport | null>(null);
  const [state, setState] = useState<"loading" | "ok" | "updating" | "failed">("loading");
  const [why, setWhy] = useState("");
  const [month, setMonth] = useState(false);
  const [ask, setAsk] = useState<number | null>(null);
  const [open, setOpen] = useState<number | null>(null);
  const [texts, setTexts] = useState<Record<number, { why?: string; against?: string; failed?: boolean }>>({});
  const alive = useRef(true);

  const load = useCallback(async () => {
    try {
      const got = await performanceApi.replay();
      if (!alive.current) return;
      if (!Array.isArray(got?.days)) { setState("updating"); return; } // the server before this one
      setData(got);
      setState("ok");
    } catch (e: any) {
      if (!alive.current) return;
      const status = e?.response?.status;
      setWhy(status ? `${status} ${e.response.data?.detail ?? ""}`.trim() : "");
      setState(!status || status === 502 || status === 504 ? "updating" : "failed");
    }
  }, []);
  useEffect(() => { alive.current = true; load(); return () => { alive.current = false; }; }, [load]);
  const st = data?.status;
  const running = st?.state === "running" && Date.now() - new Date(st.at).getTime() < SILENT_MS;
  useEffect(() => {
    if (!running && state !== "updating") return;
    const id = setInterval(load, running ? 5000 : 20000);
    return () => clearInterval(id);
  }, [running, state, load]);

  const start = async (count?: number) => {
    setAsk(null);
    try {
      await (count ? performanceApi.runReplay(count) : performanceApi.lookReplay());
      await load();
    } catch { setWhy(""); setState("failed"); }
  };
  const show = (id: number) => {
    setOpen(open === id ? null : id);
    if (texts[id] && !texts[id].failed) return;
    performanceApi.replayReason(id).then((x) => setTexts((o) => ({ ...o, [id]: x }))).catch(() => setTexts((o) => ({ ...o, [id]: { failed: true } })));
  };

  const day = (x: string) => new Date(x).toLocaleDateString(locale, { day: "numeric", month: "numeric", year: "2-digit" });
  const cost = (n: number) => `$${Math.max(1, Math.round(n * (data?.cost_each_usd ?? 0.2)))}`;
  const r = data?.learn;
  const blind = !!r && r.targets < r.levels.ranking.calls / 2;
  const STEPS: Array<[keyof NonNullable<typeof r>["levels"], string]> = [
    ["ranking", L("1. מה שהדירוג בחר", "1. What the ranking picked")],
    ["rules", L("2. מה שעבר את כללי המספרים", "2. What passed the numeric rules")],
    ["approved", L("3. מה שהוועדה (AI) אישרה", "3. What the committee (AI) approved")],
    ["refused", L("ומה שהוועדה דחתה", "And what it refused")],
  ];
  const chip = (on: boolean) => `rounded-lg px-3 py-1.5 ${on ? "bg-blue-600 text-white" : "bg-gray-800 text-gray-300"}`;
  const last = r && (r.judged > 0 && r.levels.approved.calls > 0 ? r.levels.approved : r.levels.rules);
  const shown = last && (month ? last.month : last);
  const gap = shown && shown.ours != null && shown.index != null ? shown.ours - shown.index : null;

  return (
    <div className="space-y-4">
      <p className="text-gray-500 leading-relaxed">
        {L("מה המערכת החדשה הייתה קונה בתאריכים מהעבר, רק לפי מה שהיה ידוע באותו יום, ומה זה שווה מול S&P 500 שנקנה באותו בוקר.",
           "What the new system would have bought on past days, going only by what was known then, and what that is worth against the S&P 500 bought on the same morning.")}
        {data && data.days.length > 0 && <> {L("התאריכים:", "The days:")} {data.days.map(day).join(" · ")}</>}
      </p>

      {state === "loading" && <p className="text-gray-500">{L("טוען...", "Loading...")}</p>}
      {state === "updating" && <p className="text-blue-300">{L("השרת מתעדכן כרגע. המסך ייטען לבד בעוד כמה דקות.", "The server is being updated. This will load by itself in a few minutes.")}</p>}
      {state === "failed" && <p className="text-red-400">{L("הפעולה נכשלה.", "That failed.")} <button onClick={load} className="underline">{L("נסה שוב", "Try again")}</button>{why && <bdi dir="ltr" className="block text-gray-500 mt-1">{why}</bdi>}</p>}
      {data && !data.ready && <p className="text-amber-300">{L("אין תאריכים מתאימים למודל הנוכחי: הוא למד גם על התקופה הזו.", "No day suits the current model: its training covers this period.")}</p>}
      {running && st && (
        <p className="text-blue-300">
          {st.job === "look" ? L(`בודק מניות: ${st.done} מתוך ${st.total || "..."}. אפשר לעזוב את הדף.`, `Checking stocks: ${st.done} of ${st.total || "..."}. You can leave the page.`)
            : L(`הוועדה עובדת: ${st.done} מתוך ${st.total}. אפשר לעזוב את הדף.`, `The committee is working: ${st.done} of ${st.total}. You can leave the page.`)}
        </p>
      )}
      {!running && st?.state === "failed" && <p className="text-red-400">{L("הריצה נעצרה:", "The run stopped:")} <bdi dir="ltr">{st.error}</bdi></p>}

      {data?.ready && !r && !running && state === "ok" && (
        <button onClick={() => start()} className="rounded-lg px-4 py-2 text-sm bg-blue-600 hover:bg-blue-700">{L("התחל בדיקה (חינם, כמה דקות)", "Start the check (free, a few minutes)")}</button>
      )}

      {r && (<>
        {!data!.current && <p className="text-amber-300">{L("הכללים השתנו מאז הבדיקה הזו. לחץ \"בדוק שוב\".", "The rules have changed since this check. Press \"Check again\".")}</p>}
        <div className="flex gap-2 flex-wrap items-center">
          <span className="text-gray-400">{L("השווי:", "Worth:")}</span>
          <button onClick={() => setMonth(false)} aria-pressed={!month} className={chip(!month)}>{L("היום", "Today")}</button>
          <button onClick={() => setMonth(true)} aria-pressed={month} className={chip(month)}>{L("30 יום אחרי הקנייה", "30 days after buying")}</button>
        </div>
        <table className="w-full">
          <thead><tr className="text-gray-500">
            <th className="text-start font-normal py-1">{L("שלב", "Step")}</th>
            <th className="text-end font-normal">{L("המערכת", "System")}</th><th className="text-end font-normal">{L("השוק", "Market")}</th>
          </tr></thead>
          <tbody>{STEPS.map(([k, name]) => {
            const v = month ? r.levels[k].month : r.levels[k];
            if (k === "refused" && !r.judged) return null;
            return (
              <tr key={k} className="border-t border-gray-800">
                <td className="py-2">{name}
                  <span className="block text-gray-500">{k === "approved" && !r.judged ? L("עוד לא נבדק", "Not tested yet") : L(`${v.calls} מניות`, `${v.calls} stocks`)}</span></td>
                <td className={`text-end text-sm font-bold ${tone(v.ours)}`}><bdi dir="ltr">{pct(v.ours)}</bdi></td>
                <td className={`text-end text-sm ${tone(v.index)}`}><bdi dir="ltr">{pct(v.index)}</bdi></td>
              </tr>
            );
          })}</tbody>
        </table>
        {gap != null && (
          <div className="rounded-xl p-3 text-center border bg-amber-950/30 border-amber-800/50">
            <p className="text-base font-bold text-amber-200">
              {gap > 0 ? L("בתאריכים האלה המערכת הובילה ב־", "On these days the system led by ") : L("בתאריכים האלה השוק היה טוב יותר ב־", "On these days the market did better by ")}<bdi dir="ltr">{Math.abs(gap).toFixed(1)}%</bdi>
            </p>
            <p className="text-gray-400 mt-1">{L("אלה מעט תאריכים מאותה שנה, ולכן זה סימן ולא הוכחה.", "These are few days of one year, so it is a sign and not proof.")}</p>
          </div>
        )}
        {blind && <p className="text-red-300">{L(`נמצאו תחזיות אנליסטים רק ל־${r.targets} מתוך ${r.levels.ranking.calls}. בלעדיהן שלב 2 לא אמין. נסה לבדוק שוב מאוחר יותר.`, `Analysts' targets were found for only ${r.targets} of ${r.levels.ranking.calls}. Without them step 2 is not reliable. Check again later.`)}</p>}

        {!running && !blind && data!.current && r.open > 0 && (ask ? (
          <div className="bg-amber-950/40 border border-amber-700/50 rounded-xl p-3 space-y-3">
            <p className="text-amber-200">{L(`להריץ את הוועדה על ${ask} מניות? העלות המשוערת: כ־${cost(ask)}.`, `Let the committee judge ${ask} stocks? Estimated cost: about ${cost(ask)}.`)}</p>
            <div className="flex gap-2">
              <button onClick={() => start(ask)} className="rounded-lg px-4 py-2 text-sm bg-amber-600 hover:bg-amber-700">{L("כן, להריץ", "Yes, run")}</button>
              <button onClick={() => setAsk(null)} className="rounded-lg px-4 py-2 text-sm bg-gray-800 hover:bg-gray-700">{L("ביטול", "Cancel")}</button>
            </div>
          </div>
        ) : (
          <div className="space-y-2">
            <p className="text-gray-400">{L(`שלב 3 עולה כסף. נשארו ${r.open} מניות שהוועדה יכולה לאשר.`, `Step 3 costs money. ${r.open} stocks are left that the committee could approve.`)}</p>
            <div className="flex gap-2 flex-wrap">
              {[25, r.open].filter((n, i) => i === 1 || n < r.open).map((n) => (
                <button key={n} onClick={() => setAsk(n)} className="rounded-lg px-3 py-2 bg-gray-800 hover:bg-gray-700">{L(`הרץ ועדה על ${n}`, `Judge ${n}`)} ({cost(n)})</button>
              ))}
            </div>
          </div>
        ))}

        {r.calls && r.calls.length > 0 && (
          <div>
            <p className="font-semibold text-sm">{L("מה הוועדה החליטה", "What the committee decided")}</p>
            {r.calls.map((x) => (
              <div key={x.id} className="border-t border-gray-800 py-2">
                <div className="flex items-center gap-x-3 gap-y-1 flex-wrap">
                  <b className="font-mono">{x.symbol}</b><span className="text-gray-500">{day(x.day)}</span>
                  <span className={x.approved ? "text-green-400" : "text-gray-400"}>{x.approved ? L("אושרה", "approved") : L("נדחתה", "refused")}</span>
                  <span className="flex-1" />
                  <span><bdi dir="ltr" className={tone(x.ours)}>{pct(x.ours)}</bdi> · {L("השוק", "market")} <bdi dir="ltr">{pct(x.index)}</bdi></span>
                  <button onClick={() => show(x.id)} aria-expanded={open === x.id} className="border border-gray-700 rounded-lg px-2 py-1 text-gray-300">{open === x.id ? L("הסתר", "Hide") : L("נימוק", "Why")}</button>
                </div>
                {open === x.id && (
                  <div dir="auto" className="mt-2 text-gray-400 leading-relaxed space-y-1">
                    {!texts[x.id] ? L("טוען...", "Loading...") : texts[x.id].failed ? L("הטקסט לא נטען. סגור ופתח שוב.", "The text did not load. Close and open it again.")
                      : <><p>{texts[x.id].why || "—"}</p>{texts[x.id].against && <p><b>{L("נגד:", "Against:")}</b> {texts[x.id].against}</p>}</>}
                  </div>
                )}
              </div>
            ))}
          </div>
        )}

        <details className="text-gray-400">
          <summary className="cursor-pointer">{L("פרטים נוספים", "More details")}</summary>
          <div className="mt-2 space-y-2 leading-relaxed">
            <p>{L("רשימת המניות של כל תאריך היא זו שהייתה ב־S&P 500 וב־S&P 400 באותו יום, כולל חברות שיצאו מאז. התאריכים הם אחרי שה־AI סיים ללמוד, כדי שלא יזכור את התוצאה.",
                  "Each day's list is the S&P 500 and 400 of that day, companies that have left since included. The days are after the AI's training ended, so that it cannot remember the outcome.")}</p>
            <p>{L("כללי המספרים: הנתונים חייבים לתמוך בעלייה מעל הנדרש. AI לא יכול לשנות את זה, ולכן אין טעם לשלם עליו כשהם לא מתקיימים. חסרים כאן נתונים שאין על העבר: עסקאות בעלי עניין, רשתות חברתיות ונתוני כלכלה.",
                  "The numeric rules: the figures must support a rise above what is required. No AI can change that, so it is not paid for when they do not. Not available for the past: insider trades, social media and economic data.")}</p>
            <p>{L(`נמצאו תחזיות אנליסטים ל־${r.targets} מתוך ${r.levels.ranking.calls}. ${r.skipped} דולגו מחוסר נתונים.`, `Analysts' targets were found for ${r.targets} of ${r.levels.ranking.calls}. ${r.skipped} were skipped for lack of data.`)}</p>
            {!running && <button onClick={() => start()} className="rounded-lg px-3 py-1.5 bg-gray-800 hover:bg-gray-700 text-gray-200">{L("בדוק שוב (חינם)", "Check again (free)")}</button>}
          </div>
        </details>
      </>)}
    </div>
  );
};

export default NewSystem;
