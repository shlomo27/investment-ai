/**
 * The technical analysis of a stock, the same on the list and on the
 * watchlist: where it stands, its chart, and what the indicators read.
 */
import React, { useCallback, useEffect, useMemo, useState } from "react";
import { Situation, monthlyApi } from "../../api/client";
import { stateLabel } from "../../i18n/labels";
import { useLocale, useT } from "../../i18n/t";
import { ChartReading } from "../../types";
import CandlestickChart from "../Charts/CandlestickChart";
import SituationView, { dayLabel, withLevels } from "./SituationView";

const Indicators: React.FC<{ ta: ChartReading }> = ({ ta }) => {
  const t = useT();
  const locale = useLocale();
  const { rsi_14: rsi, macd, macd_histogram: gap, current_price: price } = ta;
  const average = (n: number, v?: number | null) => ({
    name: t("{n}-day average", "ממוצע {n} יום", { n }),
    value: v != null ? `$${v.toLocaleString("en", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}` : null,
    says: v && price ? (price >= v ? t("The price is {n}% above it", "המחיר מעליו ב־{n}%", { n: ((price / v - 1) * 100).toFixed(1) })
      : t("The price is {n}% below it", "המחיר מתחתיו ב־{n}%", { n: ((1 - price / v) * 100).toFixed(1) })) : null,
  });
  const all = [
    { name: "RSI (14)", value: rsi?.toFixed(1), says: rsi != null ? stateLabel(t, rsi >= 70 ? "OVERBOUGHT" : rsi <= 30 ? "OVERSOLD" : "NEUTRAL") : null },
    { name: "MACD", value: macd?.toFixed(2), says: gap != null ? (gap >= 0 ? t("Above its signal line", "מעל קו האות") : t("Below its signal line", "מתחת לקו האות")) : null },
    average(50, ta.ma_50),
    average(200, ta.ma_200),
  ];
  return (
    <div>
      <div className="grid grid-cols-2 md:grid-cols-4 gap-2">
        {all.map((x) => (
          <div key={x.name} className="bg-gray-900 rounded-xl border border-gray-800 p-3">
            <p className="text-xs text-gray-400 mb-0.5">{x.name}</p>
            <p className="font-bold num"><bdi dir="ltr">{x.value ?? "—"}</bdi></p>
            {x.says && <p className="text-xs text-gray-400">{x.says}</p>}
          </div>
        ))}
      </div>
      {/* The chart above goes on to this moment; these do not. */}
      {ta.as_of && <p className="mt-2 text-xs text-gray-500">{t("At the close of {day}.", "נכון לסגירה של {day}.", { day: dayLabel(locale, ta.as_of) })}</p>}
    </div>
  );
};

const TechnicalView: React.FC<{ symbol: string; s?: Situation | null }> = ({ symbol, s }) => {
  const t = useT();
  const [got, setGot] = useState<ChartReading | null | undefined>(undefined);  // null: it did not come
  const load = useCallback(() => {
    let alive = true;
    setGot(undefined);
    monthlyApi.chart(symbol).then((x) => { if (alive) setGot(x); }).catch(() => { if (alive) setGot(null); });
    return () => { alive = false; };
  }, [symbol]);
  useEffect(load, [load]);
  // The same object while nothing changed, or the chart is drawn anew each time.
  const chart = useMemo(() => (got ? withLevels(got, s) : null), [got, s]);
  return (
    <div className="space-y-4">
      {s ? <SituationView s={s} />
        : <p className="text-sm text-gray-400">{s === undefined ? t("Loading...", "טוען...") : t("There is no year of prices for this stock.", "אין שנה של מחירים למניה הזאת.")}</p>}
      {chart ? <><CandlestickChart ta={chart} /><Indicators ta={chart} /></>
        : got === null ? <p className="text-sm text-gray-400">{t("The chart did not load.", "הגרף לא נטען.")} <button onClick={load} className="underline">{t("Try again", "נסה שוב")}</button></p>
        : <div className="h-80 rounded-2xl bg-gray-900 border border-gray-800 animate-pulse" />}
    </div>
  );
};

export default TechnicalView;
