/**
 * One comparison with the S&P 500, however the calls were made: two
 * percentages, who is ahead, the chart, a line for each month and the stocks.
 */
import React, { useState } from "react";
import { CartesianGrid, Legend, Line, LineChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { Duel } from "../../api/client";
import { useLanguage, useLocale } from "../../i18n/t";
import { monthLabel } from "../../i18n/labels";

const pct = (v: number) => `${v > 0 ? "+" : ""}${v.toFixed(1)}%`;
const tone = (v: number) => (v > 0 ? "text-green-400" : v < 0 ? "text-red-400" : "text-gray-300");

/** `note`: said instead of whether luck explains the gap, where that cannot be known. */
const DuelView: React.FC<{ result: NonNullable<Duel["result"]>; calls: Duel["calls"]; note?: string }> = ({ result: r, calls, note }) => {
  const he = useLanguage() === "he";
  const locale = useLocale();
  const L = (h: string, e: string) => (he ? h : e);
  const [listed, setListed] = useState(false);
  const day = (x: string) => new Date(x).toLocaleDateString(locale);
  const gap = r.ours - r.index;
  const clear = r.gap.clear && !note;
  return (<>
      <div className="grid grid-cols-2 gap-3">
        {([[L("המערכת", "The system"), r.ours], [L("השוק (S&P 500)", "The market (S&P 500)"), r.index]] as const).map(([name, v]) => (
          <div key={name} className="bg-gray-800/50 rounded-xl p-4 text-center">
            <p className="text-gray-400 text-sm">{name}</p>
            <p className={`text-3xl font-bold mt-1 ${tone(v)}`}><bdi dir="ltr">{pct(v)}</bdi></p>
          </div>
        ))}
      </div>
      {/* Green or red only for a gap that luck does not explain. */}
      <div className={`rounded-xl p-3 text-center border ${!clear ? "bg-amber-950/30 border-amber-800/50" : gap > 0 ? "bg-green-950/40 border-green-800/60" : "bg-red-950/40 border-red-800/60"}`}>
        <p className={`text-base font-bold ${!clear ? "text-amber-200" : gap > 0 ? "text-green-300" : "text-red-300"}`}>
          {clear
            ? gap > 0 ? L("✓ המערכת טובה יותר מהשוק ב־", "✓ The system does better than the market by ") : L("✗ השוק טוב יותר מהמערכת ב־", "✗ The market does better than the system by ")
            : gap > 0 ? L("עד עכשיו המערכת מובילה ב־", "So far the system is ahead by ") : L("עד עכשיו השוק מוביל ב־", "So far the market is ahead by ")}
          <bdi dir="ltr">{Math.abs(gap).toFixed(1)}%</bdi>
        </p>
        <p className="text-gray-300 mt-1">{L(`${r.won} מתוך ${r.calls} המלצות ניצחו את השוק.`, `${r.won} of ${r.calls} calls beat the market.`)}</p>
        <p className="text-gray-400 mt-1">
          {note ?? (clear ? L("הפער גדול מספיק כדי שזה כנראה לא מזל.", "The gap is large enough that it is probably not luck.")
            : r.gap.low != null ? L("אבל הפער קטן, ועדיין יכול להיות מזל.", "But the gap is small, and may still be luck.")
            : L("עוד מוקדם לדעת אם זה מזל. צריך המלצות מיותר חודשים.", "Too early to tell whether this is luck. It takes calls from more months."))}
        </p>
      </div>

      <div dir="ltr">
        <ResponsiveContainer width="100%" height={220}>
          <LineChart data={r.line} margin={{ top: 8, right: 8, left: 0, bottom: 0 }}>
            <CartesianGrid stroke="#1f2937" vertical={false} />
            <XAxis dataKey="day" tick={{ fill: "#6b7280", fontSize: 11 }} tickLine={false} axisLine={{ stroke: "#1f2937" }} minTickGap={40}
                   tickFormatter={(x: string) => new Date(x).toLocaleDateString(locale, { day: "numeric", month: "numeric" })} />
            <YAxis tick={{ fill: "#6b7280", fontSize: 11 }} tickLine={false} axisLine={false} width={44} tickFormatter={(v: number) => `${Math.round(v * 10) / 10}%`} />
            <ReferenceLine y={0} stroke="#4b5563" />
            <Tooltip contentStyle={{ background: "#111827", border: "1px solid #374151", borderRadius: 12, fontSize: 12 }}
                     labelFormatter={(x: string) => day(x)} formatter={(v: number) => `\u2066${pct(v)}\u2069`} />
            <Legend wrapperStyle={{ fontSize: 12 }} />
            <Line type="monotone" dataKey="ours" name={L("המערכת", "The system")} stroke="#60a5fa" strokeWidth={2} dot={false} isAnimationActive={false} />
            <Line type="monotone" dataKey="index" name="S&P 500" stroke="#9ca3af" strokeWidth={2} strokeDasharray="5 4" dot={false} isAnimationActive={false} />
          </LineChart>
        </ResponsiveContainer>
      </div>

      <table className="w-full">
        <thead><tr className="text-gray-500">
          <th className="text-start font-normal py-1">{L("המלצות מחודש", "Calls from")}</th>
          <th className="text-end font-normal">{L("המערכת", "System")}</th><th className="text-end font-normal">{L("השוק", "Market")}</th>
          <th className="text-end font-normal">{L("מי ניצח", "Ahead")}</th>
        </tr></thead>
        <tbody>{r.months.map((m) => (
          <tr key={m.month} className="border-t border-gray-800">
            <td className="py-1.5">{monthLabel(m.month, locale)} <span className="text-gray-500">({m.calls})</span></td>
            <td className={`text-end ${tone(m.ours)}`}><bdi dir="ltr">{pct(m.ours)}</bdi></td>
            <td className={`text-end ${tone(m.index)}`}><bdi dir="ltr">{pct(m.index)}</bdi></td>
            <td className="text-end">{m.ours > m.index ? L("המערכת", "System") : L("השוק", "Market")}</td>
          </tr>
        ))}</tbody>
      </table>

      <button onClick={() => setListed(!listed)} aria-expanded={listed} className="rounded-lg px-3 py-2 bg-gray-800 hover:bg-gray-700 text-gray-200">
        {listed ? L("סגור את הרשימה", "Close the list") : L(`הצג את ${r.calls} ההמלצות`, `Show the ${r.calls} calls`)}
      </button>
      {listed && (
        <table className="w-full">
          <thead><tr className="text-gray-500">
            <th className="text-start font-normal py-1">{L("מניה", "Stock")}</th><th className="text-start font-normal">{L("הומלצה ב־", "Called on")}</th>
            <th className="text-end font-normal">{L("המניה", "Stock")}</th><th className="text-end font-normal">{L("השוק", "Market")}</th>
            <th className="text-end font-normal">{L("ניצחה?", "Ahead?")}</th>
          </tr></thead>
          <tbody>{calls.map((x, i) => (
            <tr key={i} className="border-t border-gray-800">
              <td className="py-1.5 font-mono font-bold">{x.symbol}</td><td className="text-gray-400">{day(x.day)}</td>
              <td className={`text-end ${tone(x.ours)}`}><bdi dir="ltr">{pct(x.ours)}</bdi></td>
              <td className="text-end text-gray-300"><bdi dir="ltr">{pct(x.index)}</bdi></td>
              <td className={`text-end ${x.ours > x.index ? "text-green-400" : "text-red-400"}`}>{x.ours > x.index ? "✓" : "✗"}</td>
            </tr>
          ))}</tbody>
        </table>
      )}
  </>);
};

export default DuelView;
