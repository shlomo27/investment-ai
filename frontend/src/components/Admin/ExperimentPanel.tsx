/**
 * The quiet experiment: random stocks analysed every week and shown to nobody,
 * to learn whether the analysis can tell stocks apart. Admin only. Starting it
 * costs money, so it asks twice. See backend app/services/experiment.py.
 */
import React, { useEffect, useState } from "react";
import { ExperimentReport, performanceApi } from "../../api/client";
import { useLanguage } from "../../i18n/t";

const pct = (v: number | null | undefined) => (v == null ? "—" : `${v > 0 ? "+" : ""}${v.toFixed(1)}%`);

const ExperimentPanel: React.FC = () => {
  const he = useLanguage() === "he";
  const L = (h: string, e: string) => (he ? h : e);
  const [data, setData] = useState<ExperimentReport | null>(null);
  const [ask, setAsk] = useState<"start" | "stop" | null>(null);
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(false);

  const load = async () => {
    try { setData(await performanceApi.experiment()); setFailed(false); } catch { setFailed(true); }
  };
  useEffect(() => { load(); }, []);
  const go = async () => {
    setBusy(true);
    try {
      await (ask === "start" ? performanceApi.startExperiment() : performanceApi.stopExperiment());
      setAsk(null);
      await load();
    } catch { setFailed(true); } finally { setBusy(false); }
  };

  const e = data?.experiment;
  const p = data?.plan;
  const VERDICT = {
    waiting: [L("עוד מוקדם לדעת", "Too early to tell"), "text-gray-300"],
    works: [L("יש יתרון, לפי הכלל שנקבע מראש", "There is an edge, by the rule set in advance"), "text-green-400"],
    no_edge: [L("אין יתרון ששווה את העלות", "No edge worth its cost"), "text-red-400"],
    unclear: [L("לא חד־משמעי: כדאי להמשיך עוד 12 שבועות", "Unclear: worth another 12 weeks"), "text-amber-300"],
  } as const;

  return (
    <div dir={he ? "rtl" : "ltr"} className="bg-gray-900 rounded-2xl p-5 border border-gray-800 space-y-3 text-xs">
      <div>
        <h3 className="font-bold text-base">{L("ניסוי שקט: האם הניתוח עובד?", "Quiet experiment: does the analysis work?")}</h3>
        <p className="text-gray-500 mt-1 leading-relaxed">
          {L("כל שבוע נבחרות מניות באקראי ומנותחות כרגיל, בלי להציג לאף אחד. אם הניתוח יודע משהו, המניות שקיבלו ציון גבוה יעשו יותר מאלה שקיבלו ציון נמוך באותו שבוע.",
             "Each week stocks are drawn at random and analysed as usual, shown to nobody. If the analysis knows something, those it scores high will do better than those it scores low in the same week.")}
        </p>
      </div>

      {p && (
        <ul className="text-gray-400 leading-relaxed list-disc ps-5">
          <li>{L(`${p.per_week} מניות בשבוע, ${p.weeks} שבועות. ימי שני בבוקר.`, `${p.per_week} stocks a week for ${p.weeks} weeks, on Monday mornings.`)}</li>
          <li>{L(`עלות משוערת: כ־$${p.cost_week_usd} בשבוע, כ־$${p.cost_usd} בסך הכול.`, `Estimated cost: about $${p.cost_week_usd} a week, $${p.cost_usd} in all.`)}</li>
          <li>{L(`הצלחה: פער ברור אחרי עלויות, והניתוחים החיוביים טובים מהשאר בלפחות ${p.wanted_pct}% בחודש. נקבע מראש.`, `Success: a clear gap after costs, and positive analyses ahead of the rest by at least ${p.wanted_pct}% a month. Set in advance.`)}</li>
          <li>{L("בזמן הניסוי שאר הניתוחים בתשלום מושהים, וההוראות ל־AI לא אמורות להשתנות.", "While it runs, other paid analyses are held, and the AI's instructions should not change.")}</li>
        </ul>
      )}
      {failed && <p className="text-red-400">{L("הפעולה נכשלה. נסה שוב.", "That failed. Try again.")}</p>}

      {e && (
        <div className="bg-gray-800/50 rounded-xl p-3 space-y-1 text-gray-300">
          <p className="font-semibold">
            {e.running
              ? e.week === 0
                ? L(`יתחיל ביום שני, ${new Date(e.started_at).toLocaleDateString("he-IL")}`, `Begins on Monday, ${new Date(e.started_at).toLocaleDateString()}`)
                : L(`פועל: שבוע ${e.week} מתוך ${e.weeks}`, `Running: week ${e.week} of ${e.weeks}`)
              : e.stopped ? L("הופסק", "Stopped") : L("הבחירה הסתיימה, ממתינים לתוצאות", "Drawing finished, waiting for results")}
          </p>
          <p>{L(`נותחו ${e.analysed} מתוך ${e.planned} · חיוביים: ${e.positive} · דולגו מחוסר נתונים: ${e.skipped} · עלות משוערת: $${e.spent_usd}`,
                `Analysed ${e.analysed} of ${e.planned} · positive: ${e.positive} · skipped for lack of data: ${e.skipped} · estimated cost: $${e.spent_usd}`)}</p>
          {e.versions > 1 && (
            <p className="text-amber-300">{L("ההוראות או הכללים השתנו באמצע הניסוי, ולכן השבועות לא לגמרי ברי השוואה.", "The instructions or rules changed during the experiment, so its weeks are not fully comparable.")}</p>
          )}
        </div>
      )}

      {([["30", data?.day30], ["60", data?.day60]] as const).map(([days, r]) => r && r.weeks > 0 && (
        <div key={days} className="border-t border-gray-800 pt-2 space-y-1">
          <div className="flex justify-between gap-3">
            <p className="text-gray-200">{L(`אחרי ${days} יום: ציון גבוה מול ציון נמוך`, `After ${days} days: high score against low`)}</p>
            <p className="text-end font-bold"><bdi dir="ltr">{pct(r.spread.avg)}</bdi>
              {r.spread.low != null && <span className="block font-normal text-gray-500"><bdi dir="ltr">{pct(r.spread.low)} … {pct(r.spread.high)}</bdi></span>}</p>
          </div>
          <p className="text-gray-500">
            {L(`${r.weeks} שבועות, ${r.stocks} מניות · חיוביים מול השאר:`, `${r.weeks} weeks, ${r.stocks} stocks · positive against the rest:`)} <bdi dir="ltr">{pct(r.positive_vs_rest)}</bdi>
          </p>
          <p className={VERDICT[r.verdict][1]}>{VERDICT[r.verdict][0]}</p>
        </div>
      ))}

      {data && (ask ? (
        <div className="bg-amber-950/40 border border-amber-700/50 rounded-xl p-3 space-y-3">
          <p className="text-amber-200 leading-relaxed">
            {ask === "start"
              ? L(`להפעיל? זה יעלה כ־$${p?.cost_week_usd} בשבוע, עד כ־$${p?.cost_usd}. אפשר להפסיק בכל רגע.`, `Start? It will cost about $${p?.cost_week_usd} a week, up to about $${p?.cost_usd}. You can stop at any time.`)
              : L("להפסיק? אי אפשר להמשיך אותו אחר כך, רק להתחיל חדש. ההשהיה שהניסוי יצר תתבטל.", "Stop? It cannot be resumed, only started anew. The hold it placed will be lifted.")}
          </p>
          <div className="flex gap-2">
            <button onClick={go} disabled={busy} className="rounded-lg px-4 py-2 text-sm bg-amber-600 hover:bg-amber-700 disabled:opacity-50">
              {busy ? "..." : ask === "start" ? L("כן, להפעיל", "Yes, start") : L("כן, להפסיק", "Yes, stop")}
            </button>
            <button onClick={() => setAsk(null)} className="rounded-lg px-4 py-2 text-sm bg-gray-800 hover:bg-gray-700">{L("ביטול", "Cancel")}</button>
          </div>
        </div>
      ) : (
        <button onClick={() => setAsk(e?.running ? "stop" : "start")}
                className={`rounded-lg px-4 py-2 text-sm ${e?.running ? "bg-gray-800 hover:bg-gray-700" : "bg-blue-600 hover:bg-blue-700"}`}>
          {e?.running ? L("הפסק את הניסוי", "Stop the experiment") : L("הפעל את הניסוי", "Start the experiment")}
        </button>
      ))}
    </div>
  );
};

export default ExperimentPanel;
