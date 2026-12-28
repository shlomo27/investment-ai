/**
 * Every published buy call of the period, accounted for: which were compared,
 * which were not and why, and the full list with a line for each. The parts
 * add up to the number published, so nothing can go missing quietly.
 */
import React, { useState } from "react";
import { Duel, DuelState } from "../../api/client";
import { useLanguage } from "../../i18n/t";

const pct = (v: number | null) => (v == null ? "—" : `${v > 0 ? "+" : ""}${v.toFixed(1)}%`);
const tone = (v: number | null) => (v == null ? "text-gray-500" : v > 0 ? "text-green-400" : v < 0 ? "text-red-400" : "text-gray-300");
const NOT_CHOSEN: DuelState[] = ["starting_list", "fund", "manual"];
type Filter = "all" | "counted" | "repeat" | "not_chosen";

const DuelCalls: React.FC<{ data: Duel }> = ({ data }) => {
  const he = useLanguage() === "he";
  const L = (h: string, e: string) => (he ? h : e);
  const [open, setOpen] = useState(false);
  const [filter, setFilter] = useState<Filter>("all");
  const [search, setSearch] = useState("");

  const n = (s: DuelState) => data.states[s] ?? 0;
  const handEntered = NOT_CHOSEN.reduce((sum, s) => sum + n(s), 0);
  const WHY: Record<DuelState, string> = {
    counted: L("נספרת בתוצאה", "Counted in the result"),
    repeat: L("לא נספרת שוב: אותה מניה בתוך 30 יום", "Not counted again: same stock within 30 days"),
    starting_list: L("לא נספרת בתוצאה: הוזנה ביד ברשימת ההתחלה", "Not counted in the result: entered by hand in the starting list"),
    fund: L("לא נספרת בתוצאה: קרן סל", "Not counted in the result: index fund"),
    manual: L("לא נספרת בתוצאה: בדיקה ידנית", "Not counted in the result: manual test"),
    unpriced: L("לא נספרת בתוצאה: אין מחירים", "Not counted in the result: no prices"),
    tel_aviv: L("לא נספרת בתוצאה: מניה מתל אביב", "Not counted in the result: Tel Aviv stock"),
  };
  const parts = [
    handEntered > 0 && [L("המערכת לא בחרה את המניה", "The system did not choose the stock"), handEntered,
      [n("starting_list") > 0 && L(`רשימת ההתחלה שהוזנה ביד: ${n("starting_list")}`, `the starting list entered by hand: ${n("starting_list")}`),
       n("fund") > 0 && L(`קרנות סל: ${n("fund")}`, `index funds: ${n("fund")}`),
       n("manual") > 0 && L(`בדיקות ידניות: ${n("manual")}`, `manual tests: ${n("manual")}`)].filter(Boolean).join(" · ")],
    n("repeat") > 0 && [L("אותה מניה שוב בתוך 30 יום", "The same stock again within 30 days"), n("repeat"), ""],
    n("unpriced") > 0 && [L("אין להן מחירים", "Without prices"), n("unpriced"), ""],
    n("tel_aviv") > 0 && [L("מניות מתל אביב", "Tel Aviv stocks"), n("tel_aviv"), ""],
  ].filter(Boolean) as Array<[string, number, string]>;

  const FILTERS: Array<[Filter, string, number]> = [
    ["all", L("הכול", "All"), data.list.length], ["counted", L("נספרו", "Counted"), n("counted")],
    ["repeat", L("חזרות", "Repeats"), n("repeat")], ["not_chosen", L("הוזנו ביד או קרנות", "Entered by hand or funds"), handEntered],
  ];
  const shown = data.list.map((x, i) => ({ ...x, no: i + 1 })).filter((x) =>
    (filter === "all" || (filter === "not_chosen" ? NOT_CHOSEN.includes(x.state) : x.state === filter))
    && x.symbol.startsWith(search.trim().toUpperCase()));
  const result = (name: string, r: Duel["with_repeats"]) => r && (
    <p className="text-gray-400">{name} ({L(`${r.calls} המלצות`, `${r.calls} calls`)}): <bdi dir="ltr">{pct(r.ours_pct)}</bdi> {L("מול", "against")} <bdi dir="ltr">{pct(r.index_pct)}</bdi> {L("במדד", "for the index")}</p>
  );

  return (
    <div className="bg-gray-800/50 rounded-xl p-3 space-y-2 text-gray-300 leading-relaxed">
      <p className="font-semibold text-sm">{L("אילו המלצות נכנסו לבדיקה?", "Which calls are compared?")}</p>
      <div className="space-y-1">
        <p className="flex justify-between gap-3"><span>{L("המלצות קנייה שפורסמו בתקופה", "Buy calls published in the period")}</span><b>{data.published}</b></p>
        {parts.map(([name, count, note]) => (
          <div key={name} className="flex justify-between gap-3 text-gray-400">
            <span>{name}{note && <span className="block text-gray-500">{note}</span>}</span><bdi dir="ltr">−{count}</bdi>
          </div>
        ))}
        <p className="flex justify-between gap-3 border-t border-gray-700 pt-1"><span className="font-semibold">{L("נבדקו מול המדד", "Compared with the index")}</span><b>{n("counted")}</b></p>
      </div>
      <p className="text-gray-500">
        {L("רק אלה נספרות באחוזים, בגרף ובעמוד הביצועים. ", "Only these count in the percentages, the chart and the performance page. ")}
        {L("טובות ורעות, גם אלה שבוטלו אחר כך. מה שהוצא נקבע לפי המקור של המניה, ולא לפי התוצאה שלה.",
           "Good and bad, those withdrawn later included. What is left out depends on where the stock came from, never on how it did.")}
      </p>
      {(handEntered > 0 || n("repeat") > 0) && (
        <div>
          <p className="font-semibold">{L("ומה אם סופרים אחרת?", "And counted differently?")}</p>
          {handEntered > 0 && result(L("כולל אלה שהמערכת לא בחרה", "With those the system did not choose"), data.with_not_chosen)}
          {n("repeat") > 0 && result(L("כולל כל החזרות", "With every repeat"), data.with_repeats)}
        </div>
      )}
      {data.wrong_prices.length === 0
        ? <p className="text-green-400">{L("בדיקת מחירים: המחיר שנשמר בכל המלצה תואם למסחר באותו יום.", "Price check: the price stored with every call fits that day's trading.")}</p>
        : <details><summary className="cursor-pointer text-amber-300">{L(`בדיקת מחירים: ב־${data.wrong_prices.length} המלצות המחיר שנשמר לא תואם למסחר`, `Price check: in ${data.wrong_prices.length} calls the stored price does not fit the trading`)}</summary>
            {data.wrong_prices.map((x, i) => <p key={i} dir="ltr" className="text-start"><b>{x.symbol}</b> {x.day}: ${x.stored} ({x.low}–{x.high})</p>)}
          </details>}

      <button onClick={() => setOpen(!open)} aria-expanded={open} className="rounded-lg px-3 py-1.5 bg-gray-700 hover:bg-gray-600 text-white">
        {open ? L("סגור את הרשימה", "Close the list") : L(`הצג את כל ${data.list.length} ההמלצות`, `Show all ${data.list.length} calls`)}
      </button>
      {open && (
        <div className="space-y-2">
          <div className="flex gap-2 flex-wrap items-center">
            {FILTERS.filter(([k, , count]) => k === "all" || count > 0).map(([k, name, count]) => (
              <button key={k} onClick={() => setFilter(k)} aria-pressed={filter === k}
                      className={`rounded-lg px-3 py-1 ${filter === k ? "bg-blue-600 text-white" : "bg-gray-900 text-gray-300"}`}>{name} ({count})</button>
            ))}
            <input value={search} onChange={(e) => setSearch(e.target.value)} placeholder={L("חיפוש מניה, למשל NVDA", "Find a stock, e.g. NVDA")} dir={he ? "rtl" : "ltr"}
                   aria-label={L("חיפוש מניה", "Find a stock")} className="bg-gray-900 border border-gray-700 rounded-lg px-3 py-1 text-gray-200 w-48" />
          </div>
          <p className="text-gray-500">{L(`מוצגות ${shown.length} מתוך ${data.list.length}.`, `Showing ${shown.length} of ${data.list.length}.`)}</p>
          <div>
            {shown.map((x) => (
              <div key={x.no} className="flex justify-between gap-2 border-b border-gray-700/50 py-1">
                <span className="min-w-0">
                  <span className="text-gray-500 inline-block w-8">{x.no}</span><b className="font-mono">{x.symbol}</b>{" "}
                  <span className="text-gray-500">{new Date(x.day).toLocaleDateString(he ? "he-IL" : undefined)}</span>
                  <span className={`block ps-8 ${x.state === "counted" ? "text-green-400" : "text-gray-500"}`}>{WHY[x.state]}</span>
                </span>
                <span className={`whitespace-nowrap ${x.state === "counted" ? "" : "opacity-60"}`}>
                  <bdi dir="ltr" className={tone(x.ours_pct)}>{pct(x.ours_pct)}</bdi> · S&P <bdi dir="ltr">{pct(x.index_pct)}</bdi>
                </span>
              </div>
            ))}
          </div>
          {shown.length > 20 && <button onClick={() => setOpen(false)} className="rounded-lg px-3 py-1.5 bg-gray-700 hover:bg-gray-600 text-white">{L("סגור את הרשימה", "Close the list")}</button>}
        </div>
      )}
    </div>
  );
};

export default DuelCalls;
