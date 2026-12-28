/**
 * A company explained in plain words: what it does, what it has going for it,
 * what could hurt it and what to look at next. It never says whether to buy.
 */
import React from "react";
import { StockExplanation as Explanation } from "../../api/client";
import { useLanguage, useLocale } from "../../i18n/t";

const List: React.FC<{ title: string; mark: string; tone: string; items: string[] }> = ({ title, mark, tone, items }) => items.length === 0 ? null : (
  <div>
    <p className={`font-semibold ${tone}`}>{title}</p>
    <ul className="mt-1 space-y-1.5">
      {items.map((x) => <li key={x} className="flex gap-2"><span className={`${tone} shrink-0`} aria-hidden>{mark}</span><span>{x}</span></li>)}
    </ul>
  </div>
);

const StockExplanation: React.FC<{ e: Explanation }> = ({ e }) => {
  const he = useLanguage() === "he";
  const locale = useLocale();
  const L = (h: string, en: string) => (he ? h : en);
  const day = (x: string) => new Date(x).toLocaleDateString(locale, { day: "numeric", month: "numeric", year: "numeric" });
  return (
    <div dir="auto" className="space-y-4 text-sm leading-relaxed text-gray-200">
      {e.business && <p className="text-gray-400">{e.business}</p>}
      <p className="font-medium text-gray-100">{e.summary}</p>
      <List title={L("מה טוב", "What is good")} mark="✓" tone="text-green-400" items={e.strengths} />
      <List title={L("מה מסוכן", "What could hurt")} mark="!" tone="text-red-400" items={e.risks} />
      {e.watch.length > 0 && (
        <div>
          <p className="font-semibold text-blue-300">{L("מה לבדוק", "What to look at next")}</p>
          <ul className="mt-1 space-y-1.5">
            {e.watch.map((w) => <li key={w.text} className="flex gap-2"><span className="text-blue-300 shrink-0" aria-hidden>→</span>
              <span>{w.text}{w.date && <span className="text-gray-400"> ({day(w.date)})</span>}</span></li>)}
          </ul>
        </div>
      )}
      {e.price_view && (
        <div>
          <p className="font-semibold text-gray-300">{L("המחיר", "The price")}</p>
          <p className="mt-1">{e.price_view}</p>
        </div>
      )}
      <p className="text-xs text-gray-500">
        {L("נכתב ב־", "Written ")}{day(e.written_at)}{e.price != null && <> · {L("המחיר אז", "price then")} <bdi dir="ltr">${e.price.toFixed(2)}</bdi></>}
        {e.facts.statements_to && <> · {L("דוחות עד", "statements to")} {day(e.facts.statements_to)}</>}
        {". "}{L("מידע בלבד, לא המלצה.", "Information only, not a recommendation.")}
      </p>
    </div>
  );
};

export default StockExplanation;
