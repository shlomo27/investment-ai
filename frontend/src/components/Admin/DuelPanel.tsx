/**
 * The system against the market: for a period, what the system's own buy
 * calls are worth today beside the same money in the S&P 500, and who won.
 * Everything else is one click away under "more". Admin only, free.
 * See backend app/services/duel.py.
 */
import React, { useCallback, useEffect, useRef, useState } from "react";
import { Duel, performanceApi } from "../../api/client";
import { useLanguage, useLocale } from "../../i18n/t";
import DuelView from "./DuelView";
import NewSystem from "./NewSystem";
import RankingDuel from "./RankingDuel";

const pct = (v: number) => `${v > 0 ? "+" : ""}${v.toFixed(1)}%`;
type Period = "1m" | "3m" | "6m" | "ytd" | "12m" | "all" | "own";
const iso = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const back = (months: number) => {
  const d = new Date();
  const day = d.getDate();
  d.setDate(1);
  d.setMonth(d.getMonth() - months);
  d.setDate(Math.min(day, new Date(d.getFullYear(), d.getMonth() + 1, 0).getDate()));
  return iso(d);
};

/** The screen and the server are deployed apart, and the screen comes first:
 *  for a few minutes it meets the server before it. Tried again by itself. */
const RETRY_SECONDS = 20, RETRIES = 30;

const DuelPanel: React.FC = () => {
  const he = useLanguage() === "he";
  const locale = useLocale();
  const L = useCallback((h: string, e: string) => (he ? h : e), [he]);
  const [data, setData] = useState<Duel | null>(null);
  const [state, setState] = useState<"idle" | "loading" | "updating" | "failed">("loading");
  const [why, setWhy] = useState("");
  const [tries, setTries] = useState(0);
  const [period, setPeriod] = useState<Period>("all");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [tab, setTab] = useState<"published" | "new">("published");
  const latest = useRef(0);
  const asked = useRef<[string?, string?]>([]);

  const load = useCallback(async (start?: string, end?: string, quietly = false) => {
    const mine = ++latest.current;
    asked.current = [start, end];
    if (!quietly) { setState("loading"); setTries(0); }
    try {
      const got = await performanceApi.duel(start, end);
      if (mine !== latest.current) return; // another period was chosen meanwhile
      if (!Array.isArray(got?.calls)) { setState("updating"); setTries((n) => n + 1); return; }
      setData(got);
      setState("idle");
    } catch (e: any) {
      if (mine !== latest.current) return;
      const status = e?.response?.status;
      if (!status || status === 502 || status === 504) { setState("updating"); setTries((n) => n + 1); return; }
      setWhy(`${status} ${e.response.data?.detail ?? ""}`.trim());
      setState("failed");
    }
  }, []);
  useEffect(() => { load(); }, [load]);
  useEffect(() => {
    if (state !== "updating" || tries > RETRIES) return;
    const id = setTimeout(() => load(...asked.current, true), RETRY_SECONDS * 1000);
    return () => clearTimeout(id);
  }, [state, tries, load]);
  const choose = (p: Period) => {
    setPeriod(p);
    if (p !== "own") load({ "1m": back(1), "3m": back(3), "6m": back(6), ytd: `${new Date().getFullYear()}-01-01`, "12m": back(12), all: undefined }[p]);
  };

  const day = (x: string) => new Date(x).toLocaleDateString(locale);
  const r = data?.result;
  const n = (s: keyof Duel["states"]) => data?.states[s] ?? 0;
  const PERIODS: Array<[Period, string]> = [
    ["1m", L("חודש", "1 month")], ["3m", L("3 חודשים", "3 months")], ["6m", L("חצי שנה", "6 months")], ["ytd", L("מתחילת השנה", "This year")],
    ["12m", L("שנה", "1 year")], ["all", L("הכול", "All")], ["own", L("תאריכים", "Dates")],
  ];
  const chip = (on: boolean) => `rounded-lg px-3 py-1.5 ${on ? "bg-blue-600 text-white" : "bg-gray-800 text-gray-300"}`;

  return (
    <div dir={he ? "rtl" : "ltr"} className="bg-gray-900 rounded-2xl p-5 border border-gray-800 space-y-4 text-xs">
      <div>
        <h3 className="font-bold text-base">{L("המערכת מול השוק", "The system against the market")}</h3>
        <div className="flex gap-2 flex-wrap mt-3">
          {([["published", L("ההמלצות שפורסמו", "The published calls")], ["new", L("המערכת החדשה (בדיקה על העבר)", "The new system (tested on the past)")]] as const).map(([k, name]) => (
            <button key={k} onClick={() => setTab(k)} aria-pressed={tab === k} className={chip(tab === k)}>{name}</button>
          ))}
        </div>
      </div>
      {tab === "new" && <NewSystem />}
      {tab === "published" && (<>
      <p className="text-gray-500 leading-relaxed">
        {L("כל מניה שהמערכת בחרה והמליצה לקנות, מיום ההמלצה ועד היום, מול S&P 500 באותם ימים.",
           "Every stock the system chose and recommended buying, from the day of the call to today, against the S&P 500 over the same days.")}
      </p>

      <div className="flex gap-2 flex-wrap items-center">
        <span className="text-gray-400">{L("המלצות מהתקופה:", "Calls from:")}</span>
        {PERIODS.map(([k, name]) => <button key={k} onClick={() => choose(k)} aria-pressed={period === k} className={chip(period === k)}>{name}</button>)}
      </div>
      {period === "own" && (
        <div className="flex gap-2 flex-wrap items-center">
          {([[L("מתאריך", "From"), from, setFrom], [L("עד", "To"), to, setTo]] as const).map(([name, v, set]) => (
            <label key={name} className="flex items-center gap-1 text-gray-400">{name}
              <input type="date" value={v} onChange={(e) => set(e.target.value)} className="bg-gray-800 border border-gray-700 rounded-lg px-2 py-1 text-gray-200" />
            </label>
          ))}
          <button onClick={() => load(from || undefined, to || undefined)} disabled={!from && !to} className="rounded-lg px-3 py-1.5 bg-blue-600 disabled:opacity-50">{L("הצג", "Show")}</button>
        </div>
      )}

      {state === "loading" && <p className="text-gray-500">{L("טוען...", "Loading...")}</p>}
      {(state === "failed" || state === "updating") && (
        <p className={state === "failed" ? "text-red-400" : "text-blue-300"}>
          {state === "updating" ? L("השרת מתעדכן כרגע. התוצאה תופיע כאן לבד בעוד כמה דקות.", "The server is being updated. The result will appear here by itself in a few minutes.")
            : why.startsWith("503") ? L("ספק המחירים לא החזיר מספיק נתונים, ולכן אין תוצאה. נסה שוב בעוד דקה.", "The price provider did not return enough data, so there is no result. Try again in a minute.")
            : L("הטעינה נכשלה.", "Loading failed.")}{" "}
          <button onClick={() => load(...asked.current)} className="underline">{L("נסה עכשיו", "Try now")}</button>
          {state === "failed" && <bdi dir="ltr" className="block text-gray-500 mt-1">{why}</bdi>}
        </p>
      )}
      {state === "idle" && data && !r && (
        <p className="text-gray-300">
          {L("בתקופה הזו המערכת לא המליצה לקנות אף מניה. בחר תקופה ארוכה יותר.", "In this period the system recommended buying nothing. Choose a longer one.")}
          {data.first_call && ` ${L(`ההמלצה הראשונה שלה: ${day(data.first_call)}.`, `Its first call: ${day(data.first_call)}.`)}`}
        </p>
      )}

      {state === "idle" && data && r && <DuelView result={r} calls={data.calls} />}

      <details className="text-gray-400">
        <summary className="cursor-pointer">{L("פרטים נוספים", "More details")}</summary>
        <div className="mt-3 space-y-4 leading-relaxed">
          {data && r && (
            <div className="space-y-1">
              <p className="font-semibold text-gray-300">{L("איך נספר", "How it is counted")}</p>
              <p>
                {L(`פורסמו ${data.published} המלצות קנייה, ונספרו ${r.calls}.`, `${data.published} buy calls were published, and ${r.calls} count.`)}{" "}
                {n("repeat") > 0 && L(`${n("repeat")} הן אותה מניה שוב בתוך 30 יום.`, `${n("repeat")} repeat a stock within 30 days.`)}{" "}
                {n("starting_list") + n("fund") + n("manual") > 0 && L(`${n("starting_list") + n("fund") + n("manual")} הן מניות שהוזנו ביד או קרנות סל, ולא בחירה של המערכת.`, `${n("starting_list") + n("fund") + n("manual")} were entered by hand or are index funds, not the system's choice.`)}{" "}
                {n("unpriced") + n("tel_aviv") > 0 && L(`ל־${n("unpriced") + n("tel_aviv")} אין מחירים להשוואה.`, `${n("unpriced") + n("tel_aviv")} have no prices to compare.`)}{" "}
                {L("המלצה שבוטלה אחר כך עדיין נספרת. כולל דיבידנדים ועלות קנייה של 0.1%.", "A call withdrawn later still counts. Dividends and a purchase cost of 0.1% are included.")}
              </p>
              {([[L("אם סופרים גם את החזרות", "With the repeats"), data.with_repeats, n("repeat")],
                 [L("אם סופרים גם את מה שהוזן ביד", "With those entered by hand"), data.with_not_chosen, n("starting_list") + n("fund") + n("manual")]] as const).map(([name, x, any]) => any > 0 && x && (
                <p key={name}>{name}: {L("המערכת", "system")} <bdi dir="ltr">{pct(x.ours)}</bdi>, {L("השוק", "market")} <bdi dir="ltr">{pct(x.index)}</bdi></p>
              ))}
              {data.wrong_prices.length > 0 && (
                <p className="text-amber-300">{L("המחיר שנשמר לא תואם למסחר באותו יום:", "The stored price does not fit that day's trading:")}{" "}
                  <bdi dir="ltr">{data.wrong_prices.map((x) => `${x.symbol} ${x.day} $${x.stored} (${x.low}–${x.high})`).join(", ")}</bdi></p>
              )}
            </div>
          )}
          <details>
            <summary className="cursor-pointer">{L("הדירוג שבוחר מניות, בלי AI, עד 7 שנים אחורה", "The ranking that picks stocks, without AI, up to 7 years back")}</summary>
            <div className="mt-3"><RankingDuel /></div>
          </details>
        </div>
      </details>
      </>)}
    </div>
  );
};

export default DuelPanel;
