/**
 * A company explained in plain words: what it does, what it has going for it,
 * what could hurt it and what to look at next. It never says whether to buy.
 */
import React from "react";
import { StockExplanation as Explanation } from "../../api/client";
import { useLocale, useT } from "../../i18n/t";

const List: React.FC<{ title: string; mark: string; tone: string; items: string[] }> = ({ title, mark, tone, items }) => items.length === 0 ? null : (
  <div>
    <p className={`font-semibold ${tone}`}>{title}</p>
    <ul className="mt-1 space-y-1.5">
      {items.map((x) => <li key={x} className="flex gap-2"><span className={`${tone} shrink-0`} aria-hidden>{mark}</span><span>{x}</span></li>)}
    </ul>
  </div>
);

/** By the text and not by its first letter: "Apple ..." opens many a Hebrew
 *  sentence, and turned the whole page around. */
export const textDir = (text: string) => (/[\u0590-\u08FF]/.test(text) ? "rtl" : "ltr");

const pct = (v: number) => `${v > 0 ? "+" : ""}${v.toFixed(0)}%`;

const StockExplanation: React.FC<{ e: Explanation }> = ({ e }) => {
  const t = useT();
  const locale = useLocale();
  const day = (x: string) => new Date(x).toLocaleDateString(locale, { day: "numeric", month: "numeric", year: "numeric" });
  return (
    <div dir={textDir(e.summary)} className="space-y-4 text-sm leading-relaxed text-gray-200 text-start">
      {e.business && <p className="text-gray-400">{e.business}</p>}
      <p className="font-medium text-gray-100">{e.summary}</p>
      <List title={t("What is good", "מה טוב")} mark="✓" tone="text-green-400" items={e.strengths} />
      <List title={t("What could hurt", "מה מסוכן")} mark="!" tone="text-red-400" items={e.risks} />
      {e.watch.length > 0 && (
        <div>
          <p className="font-semibold text-blue-300">{t("What to look at next", "מה לבדוק")}</p>
          <ul className="mt-1 space-y-1.5">
            {e.watch.map((w) => <li key={w.text} className="flex gap-2"><span className="text-blue-300 shrink-0" aria-hidden>•</span>
              <span>{w.date && <b className="text-blue-200">{day(w.date)}: </b>}{w.text}</span></li>)}
          </ul>
        </div>
      )}
      {e.price_view && (
        <div>
          <p className="font-semibold text-gray-300">{t("The price", "המחיר")}</p>
          <p className="mt-1">{e.price_view}</p>
          {e.facts.trend?.year != null && (
            <p className="mt-1 text-gray-400">{t("Over the last year: the stock", "בשנה האחרונה: המניה")} <bdi dir="ltr">{pct(e.facts.trend.year)}</bdi>
              {e.facts.trend.market_year != null && <>, S&P 500 <bdi dir="ltr">{pct(e.facts.trend.market_year)}</bdi></>}.</p>
          )}
        </div>
      )}
      <p className="text-xs text-gray-500">
        {t("Written {day}", "נכתב ב־{day}", { day: day(e.written_at) })}{e.price != null && <> · {t("price then", "המחיר אז")} <bdi dir="ltr">${e.price.toFixed(2)}</bdi></>}
        {e.facts.statements_to && <> · {t("reports up to {day}", "דוחות עד {day}", { day: day(e.facts.statements_to) })}</>}
        {". "}{t("Information only, not a recommendation.", "מידע בלבד, לא המלצה.")}
      </p>
    </div>
  );
};

export default StockExplanation;
