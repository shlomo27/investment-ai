/**
 * The stocks of the month, for the admin: whether customers see them, and how
 * every list so far did beside the S&P 500, bad months included. Counted from
 * the first list on, never from the past. See backend app/services/monthly_list.py.
 */
import React, { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { CartesianGrid, Legend, Line, LineChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { MonthlyAdmin, MonthlyResults, monthlyApi } from "../../api/client";
import { useLanguage, useLocale } from "../../i18n/t";
import { monthLabel } from "../../i18n/labels";
import { useMonthly } from "../../services/monthly";
import { monthName } from "../Stocks/MonthlyStocks";

const pct = (v: number) => `${v > 0 ? "+" : ""}${v.toFixed(1)}%`;
const tone = (v: number) => (v > 0 ? "text-green-400" : v < 0 ? "text-red-400" : "text-gray-300");

const MonthlyListPanel: React.FC = () => {
  const he = useLanguage() === "he";
  const locale = useLocale();
  const L = (h: string, e: string) => (he ? h : e);
  const [data, setData] = useState<MonthlyAdmin | null>(null);
  const [res, setRes] = useState<MonthlyResults | null>(null);
  const [resFailed, setResFailed] = useState(false);
  const [failed, setFailed] = useState<"load" | "act" | null>(null);
  const [ask, setAsk] = useState<"make" | "open" | "close" | null>(null);
  const [waiting, setWaiting] = useState(false);
  const [shown, setShown] = useState<string | null>(null);
  const { reload } = useMonthly();

  const load = useCallback(async () => {
    try {
      const got = await monthlyApi.admin();
      if (typeof got?.choosing !== "boolean") throw new Error("unexpected answer");
      setData(got);
      setFailed(null);
      return got;
    } catch { setFailed("load"); return null; }
  }, []);
  const month = data?.month ?? null;
  useEffect(() => { load(); }, [load]);
  useEffect(() => {
    if (!month) return;
    setResFailed(false);
    monthlyApi.results().then((x) => setRes(Array.isArray(x?.months) ? x : null)).catch(() => setResFailed(true));
  }, [month, data?.old_rule]);
  // While a list is being chosen or explained, and while the server restarts.
  const busy = waiting || !!data?.choosing || (!!month && (data?.explained ?? 0) < (data?.size ?? 0));
  useEffect(() => {
    if (!busy && failed !== "load") return;
    const id = setInterval(async () => {
      const got = await load();
      if (got?.month && !got.old_rule && waiting) { setWaiting(false); reload(); }
    }, waiting ? 5000 : 20000);
    return () => clearInterval(id);
  }, [busy, failed, waiting, load, reload]);
  useEffect(() => {
    if (!waiting) return;
    const id = window.setTimeout(() => setWaiting(false), 25 * 60000);
    return () => window.clearTimeout(id);
  }, [waiting]);

  const act = async () => {
    const what = ask;
    setAsk(null);
    try {
      if (what === "make") { await monthlyApi.make(); setWaiting(true); }
      else { await monthlyApi.open(what === "open"); reload(); }
      await load();
    } catch { setFailed("act"); }
  };

  const busyText = L(`בוחר את המניות${data?.read ? `: נקראו הדוחות של ${data.read.replace("/", " מתוך ")} חברות` : ""}. זה לוקח כ־10 דקות, ואפשר לעזוב את הדף.`,
    `Choosing the stocks${data?.read ? `: read the filings of ${data.read.replace("/", " of ")} companies` : ""}. It takes about 10 minutes, and you can leave the page.`);
  const day = (x: string) => new Date(`${x}T12:00:00`).toLocaleDateString(locale, { day: "numeric", month: "numeric", year: "2-digit" });
  const btn = "rounded-lg px-4 py-2 text-sm";
  const ASK = {
    make: L("לבחור עכשיו את 20 המניות? זה לוקח כ־10 דקות, כי המערכת קוראת את הדוחות של כל 900 החברות. הבחירה חינם. ההסברים עליהן יעלו עד $1, ונכתבים לבד.",
            "Choose the 20 stocks now? It takes about 10 minutes: the filings of all 900 companies are read. Choosing is free. Explaining them costs up to $1 and happens by itself."),
    open: L("לפתוח ללקוחות? הם יראו את הרשימה ואת הניתוח הטכני החדש, ויקבלו התראה אחת. בטלפון זה מופיע רק בגרסה חדשה של האפליקציה, לכן כדאי לפתוח אחרי שהיא יוצאת.",
            "Open it to customers? They will see the list and the new chart reading, and get one alert. On phones it takes a new version of the app, so it is better to open after that is out."),
    close: L("להסתיר מהלקוחות? הם יחזרו לראות את המסך הישן.", "Hide it from customers? They go back to the old screen."),
  };

  return (
    <div dir={he ? "rtl" : "ltr"} className="bg-gray-900 rounded-2xl p-5 border border-gray-800 space-y-4 text-sm">
      <div className="flex items-start justify-between gap-3">
        <h3 className="font-bold text-base">⭐ {L("מניות החודש", "Stocks of the month")}</h3>
        {month && <span className={`shrink-0 text-xs rounded-full px-2.5 py-1 ${data?.open ? "bg-green-900/50 text-green-300" : "bg-gray-800 text-gray-300"}`}>
          {data?.open ? L("פתוח ללקוחות", "Open to customers") : L("רק אתה רואה", "Only you see it")}</span>}
      </div>
      {failed === "load" && !data && <p className="text-blue-300">{L("השרת מתעדכן כרגע. המסך ייטען לבד.", "The server is being updated. This will load by itself.")}</p>}
      {failed === "act" && <p className="text-red-400">{L("הפעולה נכשלה. נסה שוב.", "That failed. Try again.")}</p>}

      {data && !month && (
        <p className="text-gray-300 leading-relaxed">{waiting || data.choosing ? busyText
          : L("הרשימה הראשונה עוד לא נבחרה. היא תיבחר לבד בבוקר, או עכשיו בלחיצה.", "The first list is not chosen yet. It is chosen by itself in the morning, or now with a click.")}</p>
      )}
      {data && month && data.old_rule && (
        <p className="rounded-xl bg-blue-950/40 border border-blue-800/60 px-3 py-2 text-blue-200 leading-relaxed">
          {waiting || data.choosing ? busyText : L("הרשימה הזאת נבחרה לפי הכלל הקודם, רק לפי עלייה. היא תוחלף לבד מחר בבוקר לפי הכלל החדש: חצי עלייה, חצי ניתוח כלכלי. אפשר גם עכשיו.",
            "This list was chosen by the rule before, by the rise alone. It is replaced by itself tomorrow morning by the new one: half rise, half economic analysis. Or now.")}
        </p>
      )}
      {data && month && (
        <p className="text-gray-300 leading-relaxed">
          {monthName(month, locale)}: {L(`${data.size} מניות מתוך ${data.of}, לפי המחירים של ${day(data.chosen_on!)}.`, `${data.size} stocks of ${data.of}, by the prices of ${day(data.chosen_on!)}.`)}{" "}
          {data.explained! < data.size! ? L(`הסברים: ${data.explained} מתוך ${data.size}, השאר נכתבים.`, `Explanations: ${data.explained} of ${data.size}, the rest are being written.`) : L("לכולן יש הסבר.", "All are explained.")}
        </p>
      )}

      {ask ? (
        <div className="bg-amber-950/40 border border-amber-700/50 rounded-xl p-3 space-y-3">
          <p className="text-amber-200 leading-relaxed">{ASK[ask]}</p>
          <div className="flex gap-2">
            <button onClick={act} className={`${btn} bg-amber-600 hover:bg-amber-700`}>{L("כן", "Yes")}</button>
            <button onClick={() => setAsk(null)} className={`${btn} bg-gray-800 hover:bg-gray-700`}>{L("ביטול", "Cancel")}</button>
          </div>
        </div>
      ) : data && !waiting && !data.choosing && (
        <div className="flex flex-wrap gap-2">
          {(!month || data.old_rule) && <button onClick={() => setAsk("make")} className={`${btn} bg-blue-600 hover:bg-blue-700`}>{L("בחר עכשיו", "Choose now")}</button>}
          {month && <Link to="/recommendations" className={`${btn} bg-blue-600 hover:bg-blue-700`}>{L("לרשימה", "See the list")}</Link>}
          {month && !data.old_rule && (data.open ? <button onClick={() => setAsk("close")} className={`${btn} bg-gray-800 hover:bg-gray-700`}>{L("הסתר מהלקוחות", "Hide from customers")}</button>
            : <button onClick={() => setAsk("open")} className={`${btn} bg-gray-800 hover:bg-gray-700`}>{L("פתח ללקוחות", "Open to customers")}</button>)}
        </div>
      )}

      {month && (
        <div className="border-t border-gray-800 pt-4 space-y-4">
          <p className="font-semibold">{L("הרשימה מול השוק", "The list against the market")}</p>
          {resFailed ? <p className="text-gray-400">{L("המחירים לא נטענו. נסה לרענן בעוד כמה דקות.", "The prices did not load. Refresh in a few minutes.")}</p>
            : !res ? <p className="text-gray-400">{L("טוען מחירים...", "Loading prices...")}</p>
            : res.months.length === 0 ? <p className="text-gray-400 leading-relaxed">{L("הספירה מתחילה מהמסחר הבא. מכאן והלאה כל חודש ייכנס לכאן, גם החודשים הרעים.", "The count starts with the next session. From here on every month goes in, bad ones too.")}</p>
            : (<>
              <div className="grid grid-cols-2 gap-3">
                {([[L("הרשימה", "The list"), res.ours], [L("השוק (S&P 500)", "The market (S&P 500)"), res.index]] as const).map(([name, v]) => (
                  <div key={name} className="bg-gray-800/50 rounded-xl p-4 text-center">
                    <p className="text-gray-400">{name}</p><p className={`text-2xl font-bold mt-1 ${tone(v)}`}><bdi dir="ltr">{pct(v)}</bdi></p>
                  </div>
                ))}
              </div>
              <p className="text-gray-400 leading-relaxed">
                {L(`מאז ${day(res.months[0].from)}, אחרי עלות של 0.2% לכל קנייה ומכירה.`, `Since ${day(res.months[0].from)}, after a cost of 0.2% for each purchase and sale.`)}{" "}
                {res.closed < 12 ? L("מוקדם לשפוט: צריך לפחות שנה.", "Too early to judge: it takes a year at least.") : L(`ניצחה את השוק ב־${res.won} מתוך ${res.closed} חודשים.`, `Ahead of the market in ${res.won} of ${res.closed} months.`)}
              </p>
              {res.line.length > 2 && (
                <div dir="ltr">
                  <ResponsiveContainer width="100%" height={210}>
                    <LineChart data={res.line} margin={{ top: 8, right: 8, left: 0, bottom: 0 }}>
                      <CartesianGrid stroke="#1f2937" vertical={false} />
                      <XAxis dataKey="day" tick={{ fill: "#6b7280", fontSize: 11 }} tickLine={false} axisLine={{ stroke: "#1f2937" }} minTickGap={40}
                             tickFormatter={(x: string) => new Date(`${x}T12:00:00`).toLocaleDateString(locale, { day: "numeric", month: "numeric" })} />
                      <YAxis tick={{ fill: "#6b7280", fontSize: 11 }} tickLine={false} axisLine={false} width={44} tickFormatter={(v: number) => `${Math.round(v * 10) / 10}%`} />
                      <ReferenceLine y={0} stroke="#4b5563" />
                      <Tooltip contentStyle={{ background: "#111827", border: "1px solid #374151", borderRadius: 12, fontSize: 12 }}
                               labelFormatter={(x: string) => day(x)} formatter={(v: number) => `\u2066${pct(v)}\u2069`} />
                      <Legend wrapperStyle={{ fontSize: 12 }} />
                      <Line type="monotone" dataKey="ours" name={L("הרשימה", "The list")} stroke="#60a5fa" strokeWidth={2} dot={false} isAnimationActive={false} />
                      <Line type="monotone" dataKey="index" name="S&P 500" stroke="#9ca3af" strokeWidth={2} strokeDasharray="5 4" dot={false} isAnimationActive={false} />
                    </LineChart>
                  </ResponsiveContainer>
                </div>
              )}
              <table className="w-full text-xs">
                <thead><tr className="text-gray-500">
                  <th className="text-start font-normal py-1">{L("חודש", "Month")}</th><th className="text-end font-normal">{L("הרשימה", "List")}</th>
                  <th className="text-end font-normal">{L("השוק", "Market")}</th><th className="text-end font-normal">{L("התחלפו", "Changed")}</th>
                </tr></thead>
                <tbody>{[...res.months].reverse().map((m) => (
                  <React.Fragment key={m.month}>
                    <tr className="border-t border-gray-800">
                      <td className="py-2"><button onClick={() => setShown(shown === m.month ? null : m.month)} aria-expanded={shown === m.month} className="text-blue-300 whitespace-nowrap">
                        {monthLabel(m.month, locale)} <span aria-hidden>{shown === m.month ? "▲" : "▼"}</span></button>
                        {!m.closed && <span className="text-gray-500"> {L("(עד עכשיו)", "(so far)")}</span>}</td>
                      <td className={`text-end ${tone(m.ours)}`}><bdi dir="ltr">{pct(m.ours)}</bdi></td>
                      <td className={`text-end ${tone(m.index)}`}><bdi dir="ltr">{pct(m.index)}</bdi></td>
                      <td className="text-end text-gray-400">{m.changes}</td>
                    </tr>
                    {shown === m.month && (
                      <tr><td colSpan={4} className="pb-3">
                        <ul className="flex flex-wrap gap-x-4 gap-y-1" dir="ltr">
                          {m.stocks.map((x) => <li key={x.symbol} className="text-gray-300">{x.symbol} <span className={tone(x.ours)}>{pct(x.ours)}</span>{x.warnings?.length ? " ⚠️" : ""}</li>)}
                        </ul>
                        {m.unpriced > 0 && <p className="text-amber-300 mt-1">{L(`ל־${m.unpriced} מניות אין מחיר, והן לא נספרו.`, `${m.unpriced} stocks have no price and are not counted.`)}</p>}
                      </td></tr>
                    )}
                  </React.Fragment>
                ))}</tbody>
              </table>
              {res.worst && res.months.length > 1 && (
                <p className="text-gray-300">{L("החודש הגרוע ביותר:", "The worst month:")} {monthLabel(res.worst.month, locale)}, <bdi dir="ltr" className={tone(res.worst.ours)}>{pct(res.worst.ours)}</bdi> {L("מול", "against")} <bdi dir="ltr">{pct(res.worst.index)}</bdi> {L("בשוק", "in the market")}.</p>
              )}
              {res.warned && res.clear && (
                <p className="text-gray-300 leading-relaxed">{L("מניה עם אזהרה מול השוק, בממוצע לחודש:", "A stock with a warning against the market, on average a month:")} <bdi dir="ltr" className={tone(res.warned.gap)}>{pct(res.warned.gap)}</bdi> <span className="text-gray-500">({L(`${res.warned.n} מקרים`, `${res.warned.n} cases`)})</span>. {L("בלי אזהרה:", "Without one:")} <bdi dir="ltr" className={tone(res.clear.gap)}>{pct(res.clear.gap)}</bdi> <span className="text-gray-500">({L(`${res.clear.n} מקרים`, `${res.clear.n} cases`)})</span>.</p>
              )}
            </>)}
        </div>
      )}
    </div>
  );
};

export default MonthlyListPanel;
