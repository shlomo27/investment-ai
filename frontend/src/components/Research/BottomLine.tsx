/**
 * The answer, before the evidence.
 *
 * The report opened straight into analysis, so the reader had to assemble the
 * conclusion themselves out of several screens of prose. This states it first
 * — what the analysis found and at what prices — and leaves the
 * reasoning to the sections below for anyone who wants it.
 *
 * It deliberately does NOT repeat the hero card above it. Rendering entry,
 * target, stop and confidence a second time added a whole screen of
 * duplication before the reader reached any content — which is the problem
 * this was meant to solve, not a way to solve it. What it adds is what the
 * hero does not say: the one-sentence why and the risk/reward ratio. It
 * used to suggest how much to hold, too: a share worked out from the model's
 * own unproven estimate.
 */
import React from "react";
import { useT } from "../../i18n/t";
import { recTypeLabel } from "../../i18n/labels";
import { Recommendation } from "../../types";

type Props = { rec: Recommendation };

const COLOUR: Record<string, string> = {
  STRONG_BUY: "text-green-400", BUY: "text-green-400", HOLD: "text-yellow-400",
  SELL: "text-red-400", STRONG_SELL: "text-red-400",
};

const BottomLine: React.FC<Props> = ({ rec }) => {
  const t = useT();

  const entry = rec.current_price_at_recommendation;
  const risk = entry && rec.stop_loss ? Math.abs(entry - rec.stop_loss) : null;
  const reward = entry && rec.target_price ? Math.abs(rec.target_price - entry) : null;
  const rr = risk && reward && risk > 0 ? reward / risk : null;

  const fa = rec.fundamental_analysis;
  // The thesis is the one-sentence "why". Fall back through what exists
  // rather than showing an empty box.
  const why = fa?.thesis || rec.fundamental_notes || rec.senior_review_notes || "";

  return (
    <div className="bg-gray-900 border border-gray-700 rounded-2xl p-5 space-y-4">
      <div className="flex items-baseline justify-between gap-3 flex-wrap">
        <div className="flex items-baseline gap-2">
          <span className="text-[11px] text-gray-500">
            {t("Bottom line", "השורה התחתונה")}
          </span>
          <span className={`text-lg font-bold ${COLOUR[rec.recommendation_type] ?? "text-gray-300"}`}>
            {recTypeLabel(t, rec.recommendation_type)}
          </span>
        </div>
        {/* R/R is the one headline figure the hero card does not carry. */}
        {rr && (
          <span className="text-xs text-gray-500">
            {t("Risk / reward", "סיכוי מול סיכון")}{" "}
            <span
              className={`font-semibold font-mono ${
                rr >= 2 ? "text-green-400" : "text-gray-300"
              }`}
            >
              1 : {rr.toFixed(1)}
            </span>
          </span>
        )}
      </div>

      {why && (
        <p className="text-sm text-gray-300 leading-relaxed">{why}</p>
      )}
    </div>
  );
};

export default BottomLine;
