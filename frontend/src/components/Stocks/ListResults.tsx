/**
 * How every list so far did beside the S&P 500, bad months included. Counted
 * from the first list on, never from the past. `brief` is the two numbers
 * alone. See backend app/services/monthly_list.py.
 */
import React, { useEffect, useState } from "react";
import { CartesianGrid, Legend, Line, LineChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { MonthlyResults, monthlyApi } from "../../api/client";
import { useLocale, useT } from "../../i18n/t";
import { monthLabel } from "../../i18n/labels";

const pct = (v: number) => `${v > 0 ? "+" : ""}${v.toFixed(1)}%`;
const tone = (v: number) => (v > 0 ? "text-green-400" : v < 0 ? "text-red-400" : "text-gray-300");

/** `of`: anything that changes when the list does, to ask again. */
const ListResults: React.FC<{ brief?: boolean; of?: string }> = ({ brief = false, of = "" }) => {
  const t = useT();
  const locale = useLocale();
  const [res, setRes] = useState<MonthlyResults | null>(null);
  const [failed, setFailed] = useState(false);
  const [shown, setShown] = useState<string | null>(null);

  useEffect(() => {
    let alive = true;
    setFailed(false);
    monthlyApi.results().then((x) => { if (!alive) return; if (Array.isArray(x?.months)) setRes(x); else setFailed(true); })
      .catch(() => { if (alive) setFailed(true); });
    return () => { alive = false; };
  }, [of]);

  const day = (x: string) => new Date(`${x}T12:00:00`).toLocaleDateString(locale, { day: "numeric", month: "numeric", year: "2-digit" });

  if (failed) return <p className="text-gray-400">{t("The prices did not load. Refresh in a few minutes.", "המחירים לא נטענו. נסה לרענן בעוד כמה דקות.")}</p>;
  if (!res) return <p className="text-gray-400">{t("Loading...", "טוען...")}</p>;
  if (!res.months.length) return <p className="text-gray-400 leading-relaxed">{t("The count starts with the next trading day. From then on every month goes in, bad ones too.", "הספירה מתחילה ביום המסחר הבא. מכאן והלאה כל חודש ייכנס לכאן, גם החודשים הרעים.")}</p>;
  return (
    <div className="space-y-4">
      <div className="grid grid-cols-2 gap-3">
        {([[t("The list", "הרשימה"), res.ours], [t("The market (S&P 500)", "השוק (S&P 500)"), res.index]] as const).map(([name, v]) => (
          <div key={name} className="bg-gray-800/50 rounded-xl p-4 text-center">
            <p className="text-gray-400">{name}</p><p className={`text-2xl font-bold mt-1 ${tone(v)}`}><bdi dir="ltr">{pct(v)}</bdi></p>
          </div>
        ))}
      </div>
      <p className="text-gray-400 leading-relaxed">
        {t("Since {day}, after a cost of 0.2% for each purchase and sale.", "מאז {day}, אחרי עלות של 0.2% לכל קנייה ומכירה.", { day: day(res.months[0].from) })}{" "}
        {res.closed < 12 ? t("Too early to judge: it takes a year at least.", "מוקדם לשפוט: צריך לפחות שנה.")
          : t("Ahead of the market in {won} of {closed} months.", "ניצחה את השוק ב־{won} מתוך {closed} חודשים.", { won: res.won, closed: res.closed })}
      </p>
      {!brief && (<>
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
                <Line type="monotone" dataKey="ours" name={t("The list", "הרשימה")} stroke="#60a5fa" strokeWidth={2} dot={false} isAnimationActive={false} />
                <Line type="monotone" dataKey="index" name="S&P 500" stroke="#9ca3af" strokeWidth={2} strokeDasharray="5 4" dot={false} isAnimationActive={false} />
              </LineChart>
            </ResponsiveContainer>
          </div>
        )}
        <table className="w-full text-xs">
          <thead><tr className="text-gray-500">
            <th className="text-start font-normal py-1">{t("Month", "חודש")}</th><th className="text-end font-normal">{t("The list", "הרשימה")}</th>
            <th className="text-end font-normal">{t("Market", "השוק")}</th><th className="text-end font-normal">{t("Changed", "התחלפו")}</th>
          </tr></thead>
          <tbody>{[...res.months].reverse().map((m) => (
            <React.Fragment key={m.month}>
              <tr className="border-t border-gray-800">
                <td className="py-2">
                  {m.stocks.length ? <button onClick={() => setShown(shown === m.month ? null : m.month)} aria-expanded={shown === m.month} className="text-blue-300 whitespace-nowrap">
                    {monthLabel(m.month, locale)} <span aria-hidden>{shown === m.month ? "▲" : "▼"}</span></button> : monthLabel(m.month, locale)}
                  {!m.closed && <span className="text-gray-500"> {t("(so far)", "(עד עכשיו)")}</span>}</td>
                <td className={`text-end ${tone(m.ours)}`}><bdi dir="ltr">{pct(m.ours)}</bdi></td>
                <td className={`text-end ${tone(m.index)}`}><bdi dir="ltr">{pct(m.index)}</bdi></td>
                <td className="text-end text-gray-400">{m.changes}</td>
              </tr>
              {shown === m.month && (
                <tr><td colSpan={4} className="pb-3">
                  <ul className="flex flex-wrap gap-x-4 gap-y-1" dir="ltr">
                    {m.stocks.map((x) => <li key={x.symbol} className="text-gray-300">{x.symbol} <span className={tone(x.ours)}>{pct(x.ours)}</span></li>)}
                  </ul>
                  {m.unpriced > 0 && <p className="text-amber-300 mt-1">{t("{n} stocks have no price and are not counted.", "ל־{n} מניות אין מחיר, והן לא נספרו.", { n: m.unpriced })}</p>}
                </td></tr>
              )}
            </React.Fragment>
          ))}</tbody>
        </table>
      </>)}
    </div>
  );
};

export default ListResults;
