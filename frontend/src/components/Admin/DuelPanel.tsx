/**
 * The recommendations against the S&P 500: the same sum on the same days.
 * Admin only, free. See backend app/services/duel.py.
 */
import React, { useRef, useState } from "react";
import { CartesianGrid, Legend, Line, LineChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { Duel, performanceApi } from "../../api/client";
import { useLanguage } from "../../i18n/t";
import RankingDuel from "./RankingDuel";

const money = (v: number) => `${v < 0 ? "-" : "+"}$${Math.abs(Math.round(v)).toLocaleString("en")}`;
const pct = (v: number | null) => (v == null ? "—" : `${v > 0 ? "+" : ""}${v.toFixed(1)}%`);
const tone = (v: number) => (v > 0 ? "text-green-400" : v < 0 ? "text-red-400" : "text-gray-300");
const BLUE = "#60a5fa", GRAY = "#9ca3af";
type How = "now" | "30" | "90" | "levels";
type Period = "all" | "ytd" | "12m" | "6m" | "3m" | "1m" | "own";
const iso = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const back = (months: number) => {
  const d = new Date();
  const day = d.getDate();
  d.setDate(1);
  d.setMonth(d.getMonth() - months);
  d.setDate(Math.min(day, new Date(d.getFullYear(), d.getMonth() + 1, 0).getDate()));
  return iso(d);
};

const DuelPanel: React.FC = () => {
  const he = useLanguage() === "he";
  const L = (h: string, e: string) => (he ? h : e);
  const [data, setData] = useState<Duel | null>(null);
  const [state, setState] = useState<"idle" | "loading" | "failed">("idle");
  const [how, setHow] = useState<How>("now");
  const [source, setSource] = useState<"calls" | "ranking">("calls");
  const [period, setPeriod] = useState<Period>("all");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const latest = useRef(0);
  const run = async (p: Period = period) => {
    const start = { all: undefined, ytd: `${new Date().getFullYear()}-01-01`, "12m": back(12), "6m": back(6), "3m": back(3), "1m": back(1), own: from || undefined }[p];
    const mine = ++latest.current;
    setState("loading");
    try {
      const got = await performanceApi.duel(start, p === "own" ? to || undefined : undefined);
      if (!got?.exits) throw new Error("unexpected answer");
      if (mine !== latest.current) return; // another period was chosen meanwhile
      setData(got);
      setState("idle");
    } catch { if (mine === latest.current) setState("failed"); }
  };
  const PERIOD: Record<Period, string> = {
    all: L("מההמלצה הראשונה", "Since the first call"), ytd: L("מתחילת השנה", "This year"), "12m": L("שנה", "1 year"), "6m": L("חצי שנה", "6 months"), "3m": L("3 חודשים", "3 months"),
    "1m": L("חודש", "1 month"), own: L("בחירה", "Custom"),
  };
  const d = data?.exits[how];
  const HOW: Record<How, string> = {
    now: L("לא מוכרים, השווי היום", "Not sold, worth today"),
    "30": L("נמכר אחרי 30 יום", "Sold after 30 days"), "90": L("נמכר אחרי 90 יום", "Sold after 90 days"), levels: L("נמכר ביעד או בסטופ", "Sold at target or stop"),
  };
  const WHY = { time: "", open: L("עדיין פתוח", "still open"), stop: L("סטופ", "stop"), target: L("יעד", "target") };
  const day = (x: string) => new Date(x).toLocaleDateString(he ? "he-IL" : undefined);
  const share = (v: number) => (d && d.invested ? (v / d.invested) * 100 : null);

  return (
    <div dir={he ? "rtl" : "ltr"} className="bg-gray-900 rounded-2xl p-5 border border-gray-800 space-y-4 text-xs">
      <div className="flex justify-between items-start gap-3">
        <div>
          <h3 className="font-bold text-base">{L("ההמלצות מול S&P 500", "The recommendations against the S&P 500")}</h3>
          {source === "calls" && <p className="text-gray-500 mt-1 leading-relaxed">
            {L("1,000 דולר בכל המלצת קנייה, ובאותו יום בדיוק 1,000 דולר ב־S&P 500. כמה כל אחד שווה היום? בחר תקופה. כולל דיבידנדים ועלות קנייה של 0.1%. חינם.",
               "$1,000 in every buy call, and on the same day $1,000 in the S&P 500. What is each worth today? Choose a period. Dividends included, and a purchase cost of 0.1%. Free.")}
          </p>}
        </div>
        {source === "calls" && <button onClick={() => run()} disabled={state === "loading"} className="rounded-lg px-4 py-2 text-sm bg-blue-600 hover:bg-blue-700 disabled:opacity-50 shrink-0">
          {state === "loading" ? "..." : L("השווה", "Compare")}
        </button>}
      </div>
      <div className="flex gap-2 flex-wrap">
        {([["calls", L("ההמלצות שפורסמו", "The published calls")], ["ranking", L("הדירוג בלי AI, עד 7 שנים", "The ranking without AI, up to 7 years")]] as const).map(([k, name]) => (
          <button key={k} onClick={() => setSource(k)} aria-pressed={source === k}
                  className={`rounded-lg px-3 py-1.5 ${source === k ? "bg-blue-600 text-white" : "bg-gray-800 text-gray-300"}`}>{name}</button>
        ))}
      </div>
      {source === "ranking" && <RankingDuel />}
      {source === "calls" && (<>
      <div className="flex gap-2 flex-wrap items-center">
        <span className="text-gray-400">{L("המלצות מתקופה:", "Calls made in:")}</span>
        {(["1m", "3m", "6m", "12m", "ytd", "all", "own"] as const).map((k) => (
          <button key={k} onClick={() => { setPeriod(k); if (k !== "own") run(k); }} aria-pressed={period === k}
                  className={`rounded-lg px-3 py-1.5 ${period === k ? "bg-blue-600 text-white" : "bg-gray-800 text-gray-300"}`}>{PERIOD[k]}</button>
        ))}
      </div>
      {period === "own" && (
        <div className="flex gap-2 flex-wrap items-center">
          {([[L("מתאריך", "From"), from, setFrom], [L("עד", "To"), to, setTo]] as const).map(([name, v, set]) => (
            <label key={name} className="flex items-center gap-1 text-gray-400">{name}
              <input type="date" value={v} onChange={(e) => set(e.target.value)} className="bg-gray-800 border border-gray-700 rounded-lg px-2 py-1 text-gray-200" />
            </label>
          ))}
          <button onClick={() => run("own")} disabled={!from && !to} className="rounded-lg px-3 py-1.5 bg-blue-600 disabled:opacity-50">{L("הצג", "Show")}</button>
        </div>
      )}
      {data?.first_call && <p className="text-gray-500">{L(`ההמלצה הראשונה פורסמה ב־${new Date(data.first_call).toLocaleDateString("he-IL")}, ולכן אין המלצות מוקדמות יותר.`, `The first call was published on ${new Date(data.first_call).toLocaleDateString()}, so there are none before it.`)}</p>}
      {state === "failed" && <p className="text-red-400">{L("הפעולה נכשלה. נסה שוב.", "That failed. Try again.")}</p>}
      {data && (!d || d.trades === 0) && <p className="text-gray-400">{L("לא פורסמו המלצות קנייה בתקופה הזו. בחר תקופה ארוכה יותר.", "No buy calls were published in this period. Choose a longer one.")}</p>}
      {d && d.trades > 0 && (<>
        <p className="font-semibold text-sm">
          {L("התקופה בבדיקה:", "Period compared:")} {day(d.line[0].day)} – {day(d.line[d.line.length - 1].day)}
          {how !== "now" && <span className="text-amber-300"> · {HOW[how]}</span>}
        </p>
        <div className="grid grid-cols-2 gap-3">
          {([[L("ההמלצות", "Recommendations"), d.ours], ["S&P 500", d.index]] as const).map(([name, v]) => (
            <div key={name} className="bg-gray-800/50 rounded-xl p-3">
              <p className="text-gray-400">{name}</p>
              <p className={`text-2xl font-bold ${tone(v)}`}><bdi dir="ltr">{pct(share(v))}</bdi></p>
              <p className="text-gray-500"><bdi dir="ltr">{money(v)}</bdi> {L(`על $${d.invested.toLocaleString("en")}`, `on $${d.invested.toLocaleString("en")}`)}</p>
            </div>
          ))}
        </div>
        <p className="text-gray-300 leading-relaxed">
          {d.ours > d.index ? L("ההמלצות היו טובות מהמדד ב־", "The recommendations did better than the index by ") : L("המדד היה טוב מההמלצות ב־", "The index did better than the recommendations by ")}
          <b><bdi dir="ltr">{(Math.abs(d.ours - d.index) / d.invested * 100).toFixed(1)}%</bdi></b>.{" "}
          {L(`${d.won} מתוך ${d.trades} המלצות ניצחו את המדד, ו־${d.made_money} הרוויחו כסף.`, `${d.won} of ${d.trades} calls beat the index, and ${d.made_money} made money.`)}
          {how !== "now" && d.open > 0 && ` ${L(`${d.open} עדיין פתוחות, לפי המחיר האחרון.`, `${d.open} are still open, at the last price.`)}`}
        </p>
        <p className="text-gray-500 leading-relaxed">
          {L("הפער הממוצע להמלצה:", "Average gap per call:")} <bdi dir="ltr">{pct(d.gap.avg)}</bdi>
          {d.gap.low != null && <> (<bdi dir="ltr">{pct(d.gap.low)} … {pct(d.gap.high)}</bdi>)</>}.{" "}
          {d.gap.low == null ? L("יש מעט מדי תקופות נפרדות כדי לדעת אם זה מזל.", "There are too few separate periods to tell whether this is luck.")
            : d.gap.clear ? L("הטווח כולו בצד אחד של האפס.", "The whole range is on one side of zero.") : L("הטווח כולל אפס, ולכן הפער יכול להיות מזל.", "The range includes zero, so the gap may be luck.")}
        </p>
        <div dir="ltr">
          <ResponsiveContainer width="100%" height={240}>
            <LineChart data={d.line.map((x) => ({ day: x.day, ours: (x.ours / d.invested) * 100, index: (x.index / d.invested) * 100 }))} margin={{ top: 8, right: 8, left: 0, bottom: 0 }}>
              <CartesianGrid stroke="#1f2937" vertical={false} />
              <XAxis dataKey="day" tick={{ fill: "#6b7280", fontSize: 11 }} tickLine={false} axisLine={{ stroke: "#1f2937" }} minTickGap={40}
                     tickFormatter={(x: string) => new Date(x).toLocaleDateString(he ? "he-IL" : undefined, { day: "numeric", month: "numeric" })} />
              <YAxis tick={{ fill: "#6b7280", fontSize: 11 }} tickLine={false} axisLine={false} width={54} tickFormatter={(v: number) => `${Math.round(v * 10) / 10}%`} />
              <ReferenceLine y={0} stroke="#4b5563" />
              <Tooltip contentStyle={{ background: "#111827", border: "1px solid #374151", borderRadius: 12, fontSize: 12 }}
                       formatter={(v: number) => pct(v)} />
              <Legend wrapperStyle={{ fontSize: 12 }} />
              <Line type="monotone" dataKey="ours" name={L("ההמלצות", "Recommendations")} stroke={BLUE} strokeWidth={2} dot={false} isAnimationActive={false} />
              <Line type="monotone" dataKey="index" name="S&P 500" stroke={GRAY} strokeWidth={2} strokeDasharray="5 4" dot={false} isAnimationActive={false} />
            </LineChart>
          </ResponsiveContainer>
        </div>
        <div className="space-y-1">
          <p className="font-semibold text-sm">{L("לפי חודש ההמלצה", "By month of the call")}</p>
          {d.months.map((m) => (
            <div key={m.month} className="flex justify-between gap-2 border-b border-gray-800/60 pb-1">
              <span>{m.month} · {m.trades} {L("המלצות", "calls")}</span>
              <span>{L("המלצות", "Calls")} <bdi dir="ltr" className={tone(m.ours)}>{pct(m.ours / (m.trades * data!.stake) * 100)}</bdi> · S&P <bdi dir="ltr" className={tone(m.index)}>{pct(m.index / (m.trades * data!.stake) * 100)}</bdi></span>
            </div>
          ))}
        </div>
        <div className="grid sm:grid-cols-2 gap-4">
          {([[L("הכי טובות מול המדד", "Best against the index"), d.best], [L("הכי חלשות מול המדד", "Weakest against the index"), d.worst]] as const).map(([name, list]) => list.length > 0 && (
            <div key={name} className="space-y-1">
              <p className="font-semibold">{name}</p>
              {list.map((x) => (
                <p key={x.symbol + x.from} className="flex justify-between gap-2">
                  <span><b className="font-mono">{x.symbol}</b> <span className="text-gray-500">{x.from.slice(5)}{how !== "now" && WHY[x.why] && ` · ${WHY[x.why]}`}</span></span>
                  <span><bdi dir="ltr" className={tone(x.ours)}>{pct(x.ours / data!.stake * 100)}</bdi> · S&P <bdi dir="ltr">{pct(x.index / data!.stake * 100)}</bdi></span>
                </p>
              ))}
            </div>
          ))}
        </div>
        <div className="bg-gray-800/50 rounded-xl p-3 space-y-1 text-gray-300 leading-relaxed">
          <p className="font-semibold">{L("אילו המלצות נכנסו?", "Which calls are included?")}</p>
          <p>
            {L(`כל ${data!.published} המלצות הקנייה שפורסמו בתקופה, טובות ורעות, גם אלה שבוטלו אחר כך.`, `All ${data!.published} buy calls published in the period, good and bad, including those withdrawn later.`)}{" "}
            {data!.repeats > 0 && L(`${data!.repeats} מהן הן אותה מניה שוב בתוך 30 יום, ולכן נספרו פעם אחת.`, `${data!.repeats} of them repeat a stock within 30 days, so it counts once.`)}{" "}
            {data!.unpriced > 0 && L(`ל־${data!.unpriced} אין מחירים.`, `${data!.unpriced} have no prices.`)}{" "}
            {data!.other_market > 0 && L(`${data!.other_market} מתל אביב לא נכללו.`, `${data!.other_market} from Tel Aviv are left out.`)}{" "}
            {L(`נבדקו ${d.trades}.`, `${d.trades} were compared.`)}
          </p>
          {data!.with_repeats && data!.repeats > 0 && (
            <p className="text-gray-400">{L("גם אם סופרים כל חזרה:", "Counting every repeat too:")} {L("ההמלצות", "calls")} <bdi dir="ltr">{pct(data!.with_repeats.ours_pct)}</bdi> · S&P <bdi dir="ltr">{pct(data!.with_repeats.index_pct)}</bdi></p>
          )}
          {data!.wrong_prices && (data!.wrong_prices.length === 0
            ? <p className="text-green-400">{L("בדיקת מחירים: המחיר שנשמר בכל המלצה תואם למסחר באותו יום.", "Price check: the price stored with every call fits that day's trading.")}</p>
            : <details><summary className="cursor-pointer text-amber-300">{L(`בדיקת מחירים: ב־${data!.wrong_prices.length} המלצות המחיר שנשמר לא תואם למסחר`, `Price check: in ${data!.wrong_prices.length} calls the stored price does not fit the trading`)}</summary>
                {data!.wrong_prices.map((x) => <p key={x.symbol + x.day} dir="ltr" className="text-start"><b>{x.symbol}</b> {x.day}: ${x.stored} ({x.low}–{x.high})</p>)}
              </details>)}
          {data!.list && (
            <details>
              <summary className="cursor-pointer text-blue-400">{L("הצג את כל ההמלצות", "Show every call")}</summary>
              <div className="mt-2 max-h-80 overflow-y-auto">
                {data!.list.map((x) => (
                  <p key={x.symbol + x.from} className="flex justify-between gap-2 border-b border-gray-800/60 py-1">
                    <span><b className="font-mono">{x.symbol}</b> <span className="text-gray-500">{day(x.from)}</span></span>
                    <span><bdi dir="ltr" className={tone(x.ours_pct)}>{pct(x.ours_pct)}</bdi> · S&P <bdi dir="ltr">{pct(x.index_pct)}</bdi></span>
                  </p>
                ))}
              </div>
            </details>
          )}
        </div>
        <details className="text-gray-400">
          <summary className="cursor-pointer">{L("אפשרויות נוספות: מה אם היינו מוכרים?", "More: what if they had been sold?")}</summary>
          <div className="flex gap-2 flex-wrap mt-2">
            {(["now", "30", "90", "levels"] as const).map((k) => (
              <button key={k} onClick={() => setHow(k)} aria-pressed={how === k}
                      className={`rounded-lg px-3 py-1.5 ${how === k ? "bg-blue-600 text-white" : "bg-gray-800 text-gray-300"}`}>{HOW[k]}</button>
            ))}
          </div>
        </details>
        <p className="text-gray-500 leading-relaxed">
          {L("אלה ההמלצות שפורסמו בפועל, ורובן מלפני התיקונים בוועדה. הן מראות מה היה, ולא בהכרח מה תעשה הוועדה החדשה.",
             "These are the calls that were published, most of them from before the committee was fixed. They show what happened, not necessarily what the new committee will do.")}
        </p>
      </>)}
      </>)}
    </div>
  );
};

export default DuelPanel;
