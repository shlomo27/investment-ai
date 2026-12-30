/**
 * What opens on a stock, the same on the list and on the watchlist: where it
 * stands on its chart, then the company explained.
 */
import React, { useMemo } from "react";
import { Situation } from "../../api/client";
import { useT } from "../../i18n/t";
import { TechnicalAnalysis } from "../../types";
import CandlestickChart from "../Charts/CandlestickChart";
import ExplanationBox from "./ExplanationBox";
import SituationView, { withLevels } from "./SituationView";

const StockDetails: React.FC<{ symbol: string; s?: Situation | null; ta?: TechnicalAnalysis | null }> = ({ symbol, s, ta }) => {
  const t = useT();
  // The same object while nothing changed, or the chart is drawn anew each time.
  const chart = useMemo(() => (ta?.price_history?.length ? withLevels(ta, s) : null), [ta, s]);
  return (
    <div className="space-y-5">
      <section className="space-y-3">
        <h4 className="font-semibold text-gray-100">{t("On the chart", "על הגרף")}</h4>
        {s ? <SituationView s={s} />
          : <p className="text-sm text-gray-400">{s === undefined ? t("Loading...", "טוען...") : t("There is no year of prices for this stock.", "אין שנה של מחירים למניה הזאת.")}</p>}
        {chart && <CandlestickChart simple ta={chart} symbol={symbol} />}
      </section>
      <section className="border-t border-gray-800 pt-4 space-y-3">
        <h4 className="font-semibold text-gray-100">{t("Explanation", "הסבר")}</h4>
        <ExplanationBox symbol={symbol} />
      </section>
    </div>
  );
};

export default StockDetails;
