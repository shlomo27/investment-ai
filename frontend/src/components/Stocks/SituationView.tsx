/**
 * Where a stock stands on its chart, in words: its zone, the nearest support
 * and resistance, what it has just done there, and what became of others that
 * did the same. No score and no signal: eight years of tests showed that
 * those told nothing.
 */
import React from "react";
import { Situation } from "../../api/client";
import { TFunction, useDir, useLocale, useT } from "../../i18n/t";
import { ChartReading } from "../../types";

export const zoneLabel = (t: TFunction, s: Situation) => (s.zone === "bull" ? t("Bull zone", "אזור שורי") : t("Bear zone", "אזור דובי"));

export const eventLabel = (t: TFunction, s: Situation): string | null => {
  switch (s.event) {
    case "breaks_support": return t("fell below its support", "ירדה מתחת לתמיכה");
    case "back_above_support": return t("fell below its support and came back above it", "ירדה מתחת לתמיכה וחזרה מעליה");
    case "touches_support": return t("touched its support", "נגעה בתמיכה");
    case "breaks_resistance": return t("rose above its resistance", "עלתה מעל ההתנגדות");
    case "back_below_resistance": return t("rose above its resistance and came back below it", "עלתה מעל ההתנגדות וחזרה מתחתיה");
    case "touches_resistance": return t("touched its resistance", "נגעה בהתנגדות");
    case "enters_bull": return t("entered the bull zone", "נכנסה לאזור שורי");
    case "enters_bear": return t("entered the bear zone", "נכנסה לאזור דובי");
    default: return null;
  }
};

const money = (v: number) => `$${v.toLocaleString("en", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
const pct = (v: number) => `${v > 0 ? "+" : ""}${v.toFixed(1)}%`;
export const dayLabel = (locale: string, x: string) => new Date(`${x}T12:00:00`).toLocaleDateString(locale, { day: "numeric", month: "numeric" });

/** One short line, for a row in a list. */
export const SituationLine: React.FC<{ s?: Situation | null; className?: string }> = ({ s, className = "" }) => {
  const t = useT();
  if (!s) return <span className={`text-gray-500 ${className}`}>{s === undefined ? "…" : "—"}</span>;
  const event = s.event === "enters_bull" || s.event === "enters_bear" ? null : eventLabel(t, s);
  return (
    <span className={className}>
      <span className={s.zone === "bull" ? "text-green-400" : "text-red-400"}>{zoneLabel(t, s)}</span>
      {event && <span className="text-gray-300"> · {event}</span>}
    </span>
  );
};

/** Kept on one line: a bracket was left alone at the end of the line before. */
const InBrackets: React.FC<{ v: number }> = ({ v }) => <span className="whitespace-nowrap">(<bdi dir="ltr" className="num">{money(v)}</bdi>)</span>;

/** Support on the left, resistance on the right, and where the price is between them. */
const Between: React.FC<{ s: Situation }> = ({ s }) => {
  const t = useT();
  const { support: a, resistance: b } = s;
  const at = a && b ? Math.min(96, Math.max(4, ((s.price - a.price) / (b.price - a.price)) * 100)) : null;
  const End: React.FC<{ name: string; level: Situation["support"]; none: string; tone: string; end?: boolean }> = ({ name, level, none, tone, end }) => (
    <div className={end ? "text-right" : "text-left"}>
      <p className="text-xs text-gray-400" dir="auto">{name}</p>
      {level ? <p className={`font-semibold ${tone}`}><span className="num">{money(level.price)}</span> <span className="text-xs font-normal text-gray-400 num">{pct(level.away_pct)}</span></p>
        : <p className="text-xs text-gray-400 mt-0.5" dir="auto">{none}</p>}
    </div>
  );
  return (
    <div dir="ltr">
      <div className="flex justify-between gap-4">
        <End name={t("Support", "תמיכה")} level={a} none={t("a new low for the year", "שפל חדש בשנה")} tone="text-green-300" />
        <End name={t("Resistance", "התנגדות")} level={b} none={t("a new high for the year", "שיא חדש בשנה")} tone="text-red-300" end />
      </div>
      {at !== null && (
        <div className="relative h-1.5 rounded-full bg-gray-700 mt-2" aria-hidden>
          <span className="absolute top-1/2 -translate-y-1/2 -translate-x-1/2 w-3 h-3 rounded-full bg-white border-2 border-gray-900" style={{ left: `${at}%` }} />
        </div>
      )}
    </div>
  );
};

/** The same levels on the chart as in the words beside it. */
export const withLevels = (ta: ChartReading, s?: Situation | null): ChartReading =>
  s ? { ...ta, support_levels: s.support ? [s.support.price] : [], resistance_levels: s.resistance ? [s.resistance.price] : [] } : ta;

const SituationView: React.FC<{ s: Situation }> = ({ s }) => {
  const t = useT();
  const dir = useDir();
  const locale = useLocale();
  const day = (x: string) => dayLabel(locale, x);
  const event = eventLabel(t, s);
  const more = s.past ? s.past.rose - s.past.any : 0;
  return (
    <div dir={dir} className="space-y-3 text-sm leading-relaxed text-gray-200 text-start">
      <p>
        <b className={s.zone === "bull" ? "text-green-400" : "text-red-400"}>{zoneLabel(t, s)}</b>{". "}
        {t("Price at the close of {day}:", "המחיר בסגירה של {day}:", { day: day(s.as_of) })} <bdi dir="ltr" className="num font-semibold">{money(s.price)}</bdi>
        {s.average && <>{", "}{s.zone === "bull" ? t("above its average of the last 200 days", "מעל הממוצע של 200 הימים האחרונים")
          : t("below its average of the last 200 days", "מתחת לממוצע של 200 הימים האחרונים")}
          {" "}<InBrackets v={s.average.price} /></>}.
      </p>
      <Between s={s} />
      {event && s.event_day && (
        <p>{t("What happened", "מה קרה")}: {t("on {day} it {event}", "ב־{day} היא {event}", { day: day(s.event_day), event })}
          {s.event_level != null && !s.event?.startsWith("enters") && <> <InBrackets v={s.event_level} /></>}.</p>
      )}
      {s.past && (
        <p className="rounded-xl bg-gray-800/60 px-3 py-2">
          {t("In the past, {n} of 100 stocks in this situation were higher after 3 months. Of any 100 stocks: {any}.",
             "בעבר, {n} מתוך 100 מניות במצב כזה היו גבוהות יותר אחרי 3 חודשים. מתוך 100 מניות כלשהן: {any}.", { n: s.past.rose, any: s.past.any })}{" "}
          <span className="text-gray-400">{more >= 4 ? t("A little more than usual. It does not say what will happen this time.", "קצת יותר מהרגיל. זה לא אומר מה יקרה הפעם.")
            : more <= -4 ? t("Less than usual. It does not say what will happen this time.", "פחות מהרגיל. זה לא אומר מה יקרה הפעם.")
            : t("So the situation alone says almost nothing.", "כלומר, המצב הזה לבדו כמעט לא אומר דבר.")}</span>
        </p>
      )}
      <p className="text-xs text-gray-500">
        {t("Support and resistance: the lowest and highest price of the last three months.", "תמיכה והתנגדות: המחיר הנמוך והגבוה של שלושת החודשים האחרונים.")}
      </p>
    </div>
  );
};

export default SituationView;
