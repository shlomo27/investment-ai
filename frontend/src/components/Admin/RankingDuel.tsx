/**
 * The ranking that picks stocks, without AI, against the S&P 500: $10,000 in
 * each over a chosen period. Built from the monthly figures the quality test
 * stores (backend app/services/ranking_test.py), so it needs that test's run.
 */
import React, { useEffect, useState } from "react";
import { CartesianGrid, Legend, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { performanceApi } from "../../api/client";
import { useLanguage } from "../../i18n/t";

type Month = { month: string; ours: number; index: number };
const START = 10000;
const usd = (v: number) => `$${Math.round(v).toLocaleString("en")}`;
const pct = (v: number) => `${v > 0 ? "+" : ""}${v.toFixed(1)}%`;

const RankingDuel: React.FC = () => {
  const he = useLanguage() === "he";
  const L = (h: string, e: string) => (he ? h : e);
  const [months, setMonths] = useState<Month[] | null>(null);
  const [failed, setFailed] = useState(false);
  const [span, setSpan] = useState<"ytd" | 12 | 36 | 60 | 999>(12);
  useEffect(() => {
    performanceApi.qualityTests().then((x) => setMonths(x.result?.pool?.live ?? [])).catch(() => setFailed(true));
  }, []);
  if (failed) return <p className="text-red-400">{L("הטעינה נכשלה.", "Loading failed.")}</p>;
  if (!months) return <p className="text-gray-500">{L("טוען...", "Loading...")}</p>;
  if (!months.length) {
    return <p className="text-amber-300 leading-relaxed">{L("הרץ פעם אחת את \"בדיקת איכות ההמלצות\" בהמשך העמוד (חינם), ואז ההשוואה תופיע כאן.", "Run \"Quality tests\" further down this page once (free), and the comparison will appear here.")}</p>;
  }
  const last = months[months.length - 1].month;
  const chosen = span === "ytd" ? months.filter((m) => m.month.slice(0, 4) === last.slice(0, 4)) : months.slice(-span);
  let ours = START, index = START, peak = START, fall = 0, peakI = START, fallI = 0;
  const line = [{ month: "", ours, index }].concat(chosen.map((m) => {
    ours *= 1 + m.ours / 100;
    index *= 1 + m.index / 100;
    peak = Math.max(peak, ours); fall = Math.min(fall, ours / peak - 1);
    peakI = Math.max(peakI, index); fallI = Math.min(fallI, index / peakI - 1);
    return { month: m.month, ours: Math.round(ours), index: Math.round(index) };
  }));
  const won = chosen.filter((m) => m.ours > m.index).length;
  const SPAN = [["ytd", L("השנה", "This year")], [12, L("שנה", "1 year")], [36, L("3 שנים", "3 years")], [60, L("5 שנים", "5 years")], [999, L("כל התקופה", "All of it")]] as const;

  return (
    <div className="space-y-4">
      <div className="flex gap-2 flex-wrap items-center">
        <span className="text-gray-400">{L("תקופה:", "Period:")}</span>
        {SPAN.map(([k, name]) => (
          <button key={k} onClick={() => setSpan(k)} aria-pressed={span === k}
                  className={`rounded-lg px-3 py-1.5 ${span === k ? "bg-blue-600 text-white" : "bg-gray-800 text-gray-300"}`}>{name}</button>
        ))}
      </div>
      <div className="grid grid-cols-2 gap-3">
        {([[L("הדירוג", "The ranking"), ours, fall], ["S&P 500", index, fallI]] as const).map(([name, v, f]) => (
          <div key={name} className="bg-gray-800/50 rounded-xl p-3">
            <p className="text-gray-400">{name}</p>
            <p className="text-xl font-bold"><bdi dir="ltr">{usd(v)}</bdi></p>
            <p className="text-gray-500"><bdi dir="ltr">{pct((v / START - 1) * 100)}</bdi> · {L("הירידה הגדולה", "largest fall")} <bdi dir="ltr">{pct(f * 100)}</bdi></p>
          </div>
        ))}
      </div>
      <p className="text-gray-300 leading-relaxed">
        {L(`$10,000 בכל אחד, מ־${chosen[0].month} עד ${last}. הדירוג ניצח את המדד ב־${won} מתוך ${chosen.length} חודשים. בכל חודש 100 המניות המובילות בדירוג, אחרי עלויות.`,
           `$10,000 in each, from ${chosen[0].month} to ${last}. The ranking beat the index in ${won} of ${chosen.length} months. Each month, the ranking's top 100 stocks, after costs.`)}
      </p>
      <div dir="ltr">
        <ResponsiveContainer width="100%" height={240}>
          <LineChart data={line} margin={{ top: 8, right: 8, left: 0, bottom: 0 }}>
            <CartesianGrid stroke="#1f2937" vertical={false} />
            <XAxis dataKey="month" tick={{ fill: "#6b7280", fontSize: 11 }} tickLine={false} axisLine={{ stroke: "#1f2937" }} minTickGap={36} />
            <YAxis domain={["auto", "auto"]} tick={{ fill: "#6b7280", fontSize: 11 }} tickLine={false} axisLine={false} width={58} tickFormatter={usd} />
            <Tooltip contentStyle={{ background: "#111827", border: "1px solid #374151", borderRadius: 12, fontSize: 12 }} formatter={(v: number) => usd(v)} />
            <Legend wrapperStyle={{ fontSize: 12 }} />
            <Line type="linear" dataKey="ours" name={L("הדירוג", "The ranking")} stroke="#60a5fa" strokeWidth={2} dot={false} isAnimationActive={false} />
            <Line type="linear" dataKey="index" name="S&P 500" stroke="#9ca3af" strokeWidth={2} strokeDasharray="5 4" dot={false} isAnimationActive={false} />
          </LineChart>
        </ResponsiveContainer>
      </div>
      <p className="text-amber-300 leading-relaxed">
        {L("זה רק הדירוג שבוחר אילו מניות לנתח, בלי דעת ה־AI. בחרנו בו אחרי שראינו את אותן שנים, ולכן הוא ייראה כאן טוב יותר ממה שסביר לצפות בעתיד.",
           "This is only the ranking that chooses which stocks to analyse, without the AI's opinion. We picked it after seeing these same years, so it looks better here than it is likely to do in the future.")}
      </p>
    </div>
  );
};

export default RankingDuel;
