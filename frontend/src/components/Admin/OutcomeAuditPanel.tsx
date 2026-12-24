/**
 * How the track record was measured, month by month: the stored figures
 * beside the real S&P 500 and beside the close of day 30. Admin only, free,
 * and read-only — it changes no result.
 */
import React, { useState } from "react";
import { performanceApi, OutcomeAudit } from "../../api/client";
import { useLocale, useT } from "../../i18n/t";
import { monthLabel } from "../../i18n/labels";

const p = (v: number | null) => (v == null ? "—" : `${v > 0 ? "+" : ""}${v}%`);
const rate = (v: number | null) => (v == null ? "—" : `${v}%`);

const OutcomeAuditPanel: React.FC = () => {
  const t = useT();
  const locale = useLocale();
  const [data, setData] = useState<{ months: OutcomeAudit[]; total: OutcomeAudit | null } | null>(null);
  const [state, setState] = useState<"idle" | "busy" | "failed">("idle");

  const run = async () => {
    setState("busy");
    try { setData(await performanceApi.audit()); setState("idle"); }
    catch { setState("failed"); }
  };

  const blocks = data ? [...data.months, ...(data.total ? [data.total] : [])] : [];
  return (
    <div className="bg-gray-900 rounded-2xl p-5 border border-gray-800 space-y-3">
      <div className="flex items-start justify-between gap-3">
        <div>
          <h3 className="font-bold">{t("Track record check", "בדיקת מדידת הביצועים")}</h3>
          <p className="text-xs text-gray-500 mt-1">
            {t("Compares the stored results with the real S&P 500 and with prices at day 30. Changes nothing.",
               "משווה את התוצאות השמורות ל־S&P 500 האמיתי ולמחירים ביום ה־30. לא משנה כלום.")}
          </p>
        </div>
        <button onClick={run} disabled={state === "busy"}
                className="shrink-0 text-sm bg-blue-600 hover:bg-blue-700 disabled:opacity-50 rounded-lg px-4 py-2">
          {state === "busy" ? "..." : t("Check", "בדוק")}
        </button>
      </div>
      {state === "failed" && (
        <p className="text-xs text-amber-400">{t("Something went wrong. Check your connection and try again.", "משהו השתבש. בדוק את החיבור ונסה שוב.")}</p>
      )}
      {blocks.map((r) => (
        <div key={r.month} className="border-t border-gray-800 pt-3 text-xs space-y-1.5">
          <p className="font-bold text-sm">{r.month === "all" ? t("Whole period", "כל התקופה") : monthLabel(r.month, locale)}</p>
          <p className="text-gray-400">
            {t("{calls} calls on {stocks} stocks, {sells} of them sells. Measured after {min} to {max} days (median {med}).",
               "{calls} המלצות על {stocks} מניות, מהן {sells} מכירה. נמדדו אחרי {min} עד {max} ימים (חציון {med}).",
               { calls: r.calls, stocks: r.stocks, sells: r.sells, min: r.days_min, max: r.days_max, med: r.days_median })}
          </p>
          <table className="w-full">
            <thead><tr className="text-gray-500">
              <th />
              <th className="text-start font-normal">{t("Win Rate", "אחוז הצלחה")}</th>
              <th className="text-start font-normal">{t("Return", "תשואה")}</th>
              <th className="text-start font-normal">S&P 500</th>
            </tr></thead>
            <tbody>
              {([
                [t("Stored", "שמור"), rate(r.win_rate), p(r.avg_return), p(r.avg_market)],
                [t("Real S&P, same days", "S&P אמיתי, אותם ימים"), "", "", p(r.real_market)],
                [t("At day 30", "ביום ה־30"), rate(r.win_rate_30), p(r.avg_return_30), p(r.avg_market_30)],
                [t("Shown on the site ({n})", "מוצג באתר ({n})", { n: r.once_n }), rate(r.once_win_rate), p(r.once_return), p(r.once_market)],
              ]).map(([name, ...vals]) => (
                <tr key={name}>
                  <td className="py-1 pe-2 text-gray-400">{name}</td>
                  {vals.map((v, i) => <td key={i}><bdi dir="ltr">{v}</bdi></td>)}
                </tr>
              ))}
            </tbody>
          </table>
          {r.assumed_market > 0 && (
            <p className="text-amber-400">
              {t("{n} results were compared with an assumed market, not the real one.", "{n} תוצאות הושוו לשוק משוער, לא לאמיתי.", { n: r.assumed_market })}
            </p>
          )}
        </div>
      ))}
    </div>
  );
};

export default OutcomeAuditPanel;
