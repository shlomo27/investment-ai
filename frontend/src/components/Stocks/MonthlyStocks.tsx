/**
 * The List of 20: which companies they are, what to know about each before
 * going further, and an explanation. Stocks worth a look; never "buy".
 */
import React, { useState } from "react";
import { createPortal } from "react-dom";
import { MonthlyList, MonthlyStock, Situation, monthlyApi } from "../../api/client";
import { TFunction, useLanguage, useDir, useLocale, useT } from "../../i18n/t";
import { setFollowed, useFollowsNone, useNotFollowed } from "../../services/followed";
import { useMonthly, useSituations } from "../../services/monthly";
import { useAppDispatch } from "../../store";
import { fetchCurrentUser } from "../../store/slices/authSlice";
import Paywall from "../Paywall";
import FollowButton from "../Recommendations/FollowButton";
import { SituationLine, dayLabel } from "./SituationView";
import { OpenPart, Part, PartButtons } from "./StockParts";

export const warningLabel = (t: TFunction, code: string): string => {
  switch (code) {
    case "tiny": return t("Very small company", "חברה קטנה מאוד");
    case "sales_fall": return t("Sales are falling", "המכירות יורדות");
    case "burns_cash": return t("Spends more cash than it makes", "מוציאה יותר מזומן ממה שהיא מייצרת");
    case "dividend": return t("Pays more dividends than it can afford", "מחלקת דיבידנד גבוה ממה שהיא מייצרת");
    case "debt": return t("Heavy debt", "חוב כבד");
    case "analysts": return t("Analysts advise against it", "האנליסטים ממליצים נגדה");
    case "loss": return t("Loses money", "מפסידה כסף");
    case "wild": return t("Swings widely every day", "זזה חזק כל יום");
    case "fell": return t("Fell 25% or more from its high", "ירדה 25% ויותר מהשיא");
    case "pinned": return t("Hardly moves: perhaps being bought out", "כמעט לא זזה: אולי נמכרת");
    default: return code;
  }
};

export const sectorLabel = (t: TFunction, sector: string): string => {
  switch (sector) {
    case "Information Technology": return t("Technology", "טכנולוגיה");
    case "Health Care": return t("Health care", "בריאות");
    case "Financials": return t("Financials", "פיננסים");
    case "Consumer Discretionary": return t("Consumer", "צריכה");
    case "Consumer Staples": return t("Consumer staples", "מוצרי יסוד");
    case "Communication Services": return t("Communication", "תקשורת");
    case "Industrials": return t("Industrials", "תעשייה");
    case "Energy": return t("Energy", "אנרגיה");
    case "Utilities": return t("Utilities", "חשמל ומים");
    case "Real Estate": return t("Real estate", "נדל\"ן");
    case "Materials": return t("Materials", "חומרי גלם");
    default: return sector;
  }
};

/** The months that a list is for: January – June 2027. */
export const spanName = (month: string, until: string | undefined, locale: string): string => {
  const day = (m: string) => new Date(Number(m.slice(0, 4)), Number(m.slice(5)) - 1, 15);
  const f = new Intl.DateTimeFormat(locale, { month: "long", year: "numeric" });
  if (!until || until === month) return f.format(day(month));
  // Japanese has no range in words: it would be 2027/01～2027/06
  if (locale.startsWith("ja")) return `${f.format(day(month))}～${Number(until.slice(5))}月`;
  const range = (f as { formatRange?: (a: Date, b: Date) => string }).formatRange;
  return range ? range.call(f, day(month), day(until)) : `${f.format(day(month))} – ${f.format(day(until))}`;
};

/** What has happened to a stock since it is on the list. It stays there. */
const Since: React.FC<{ x: MonthlyStock; s?: Situation | null; chosenOn?: string }> = ({ x, s, chosenOn = "" }) => {
  const t = useT();
  const locale = useLocale();
  const fall = (s?.falls ?? []).filter((f) => f.day > (x.joined ?? chosenOn)).sort((a, b) => a.pct - b.pct)[0];
  if (!fall && !x.weaker) return null;
  const mark = "text-xs rounded-lg px-2 py-1 bg-rose-950/50 text-rose-200 border border-rose-800/60";
  return (
    <ul className="mt-3 flex flex-wrap gap-1.5">
      {fall && <li className={mark}>📉 {t("Fell {n}% in one day ({day})", "ירדה {n}% ביום אחד ({day})", { n: Math.round(-fall.pct), day: dayLabel(locale, fall.day) })}</li>}
      {x.weaker && <li className={mark}>📄 {t("New reports ({day}): the company's score fell from {a} to {b}", "דוחות חדשים ({day}): ציון החברה ירד מ־{a} ל־{b}",
        { day: dayLabel(locale, x.weaker.day), a: x.weaker.was, b: x.weaker.now })}</li>}
    </ul>
  );
};

const Card: React.FC<{ x: MonthlyStock; s?: Situation | null; chosenOn?: string }> = ({ x, s, chosenOn }) => {
  const t = useT();
  const [open, setOpen] = useState<Part | null>(null);
  return (
    <div className="bg-gray-900 rounded-2xl border border-gray-800 p-4 md:p-5">
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <p className="flex items-baseline gap-2 min-w-0">
            <b className="text-lg shrink-0">{x.symbol}</b><span dir="ltr" className="text-sm text-gray-400 truncate">{x.name}</span>
            {x.new && <span className="shrink-0 text-[11px] rounded-full px-2 py-0.5 bg-blue-600/25 text-blue-300">{t("New", "חדשה")}</span>}
          </p>
          <p className="text-xs text-gray-400 mt-0.5">
            {sectorLabel(t, x.sector)}
            {x.of != null && <> · {x.of === 1 ? t("One of the market's largest, so it is always on the list", "מהגדולות בשוק, ולכן היא תמיד ברשימה")
              : t("No. {k} of {n} companies its size", "מקום {k} מתוך {n} חברות בגודל שלה", { k: x.rank ?? 1, n: x.of })}</>}
          </p>
        </div>
        {x.grade != null && (
          <div className="text-end shrink-0">
            <p className={`font-bold num ${x.grade >= 70 ? "text-green-400" : "text-gray-200"}`}>{x.grade}</p>
            <p className="text-[11px] text-gray-500">{t("of 100", "מתוך 100")}</p>
          </div>
        )}
      </div>
      <Since x={x} s={s} chosenOn={chosenOn} />
      {!!x.warnings?.length && (
        <ul className="mt-3 flex flex-wrap gap-1.5">
          {x.warnings.map((w) => <li key={w} className="text-xs rounded-lg px-2 py-1 bg-amber-950/50 text-amber-200 border border-amber-800/50">⚠️ {warningLabel(t, w)}</li>)}
        </ul>
      )}
      {x.warnings === null && <p className="mt-3 text-xs text-gray-400">{t("We could not check what to watch out for here.", "לא הצלחנו לבדוק אם יש כאן אזהרות.")}</p>}
      <SituationLine s={s} className="block mt-3 text-sm" />
      <div className="mt-3 flex flex-wrap items-center gap-2">
        <PartButtons open={open} onOpen={setOpen} />
        <span className="ms-auto shrink-0"><FollowButton symbol={x.symbol} /></span>
      </div>
      {open && <div className="mt-4 pt-4 border-t border-gray-800"><OpenPart part={open} symbol={x.symbol} s={s} /></div>}
    </div>
  );
};

/** What to do with the list, until the reader follows a first stock. */
const NextSteps: React.FC = () => {
  const t = useT();
  const steps = [
    t("Read the explanation of a stock that interests you, and what to watch out for.", "קרא את ההסבר והאזהרות של מניה שמעניינת אותך."),
    t("Tap Follow. It is added to your watchlist.", "לחץ \"עקוב\". היא תתווסף למעקב שלך."),
    t("From then on we tell you every morning what happened to it, and right away when there is important news or an unusual move.", "מאותו רגע נעדכן אותך בכל בוקר מה קרה לה, ומיד כשיש חדשות חשובות או תנועה חריגה במחיר."),
  ];
  return (
    <div className="rounded-2xl border border-blue-800/60 bg-blue-950/30 p-4 text-sm">
      <b className="text-blue-200">{t("What do I do now?", "מה עושים עכשיו?")}</b>
      <ol className="mt-2 space-y-1.5 text-gray-200 leading-relaxed">
        {steps.map((x, i) => <li key={x} className="flex gap-2"><span className="shrink-0 text-blue-300 font-semibold num">{i + 1}.</span><span>{x}</span></li>)}
      </ol>
      <p className="mt-2 text-gray-400">{t("We do not say when to buy or sell. That is your decision.", "אנחנו לא אומרים מתי לקנות או למכור. ההחלטה שלך.")}</p>
    </div>
  );
};

/** The whole list onto the watchlist with one tap, and later the new ones. */
const FollowAll: React.FC<{ symbols: string[] }> = ({ symbols }) => {
  const t = useT();
  const missing = useNotFollowed(symbols);
  const [state, setState] = useState<"idle" | "busy" | "failed">("idle");
  if (!missing) return null;
  if (!missing.length) return <p className="text-sm text-green-400">✓ {t("You follow the whole list", "כל הרשימה במעקב שלך")}</p>;
  const all = missing.length === symbols.length;
  const go = async () => {
    setState("busy");
    try {
      await monthlyApi.followAll();
      symbols.forEach((s) => setFollowed(s, true));
      setState("idle");
    } catch { setState("failed"); }
  };
  return (
    <div>
      <button onClick={go} disabled={state === "busy"} className="rounded-lg bg-blue-600 hover:bg-blue-700 disabled:opacity-60 px-4 py-2 text-sm font-medium">
        {state === "busy" ? "..." : <>👁 {all ? t("Follow all {n}", "עקוב אחרי כל ה־{n}", { n: missing.length })
          : t("Follow the rest too ({n})", "עקוב גם אחרי השאר ({n})", { n: missing.length })}</>}
      </button>
      {state === "failed" && <p className="mt-1 text-sm text-red-400">{t("That failed. Try again.", "הפעולה נכשלה. נסה שוב.")}</p>}
    </div>
  );
};

/** What was replaced in the last weeks, and why. */
const Changes: React.FC<{ changes: NonNullable<MonthlyList["changes"]> }> = ({ changes }) => {
  const t = useT();
  const locale = useLocale();
  const said = (c: (typeof changes)[number]) => {
    const names = { new: c.in.symbol, old: c.out.symbol, n: Math.round(-(c.pct ?? 0)) };
    if (c.reason === "renamed") return t("{old} is now called {new}", "{old} נקראת עכשיו {new}", names);
    if (c.reason === "fell") return t("{new} took the place of {old}, which fell {n}% in one day", "{new} נכנסה במקום {old}, שנפלה ב־{n}% ביום אחד", names);
    if (c.reason === "owner") return t("{new} took the place of {old}", "{new} נכנסה במקום {old}", names);
    return t("{new} took the place of {old}, which was bought or no longer trades", "{new} נכנסה במקום {old}, שנקנתה או הפסיקה להיסחר", names);
  };
  return (
    <div className="rounded-2xl border border-blue-800/60 bg-blue-950/30 p-4 text-sm leading-relaxed">
      <b className="text-blue-200">{t("Changes on the list", "שינויים ברשימה")}</b>
      <ul className="mt-1 space-y-1 text-gray-200">{changes.map((c) => <li key={c.day + c.out.symbol}>{dayLabel(locale, c.day)}: {said(c)}</li>)}</ul>
    </div>
  );
};

const MonthlyStocks: React.FC = () => {
  const t = useT();
  const dir = useDir();
  const locale = useLocale();
  const isHe = useLanguage() === "he";
  const dispatch = useAppDispatch();
  const { list, failed, reload } = useMonthly();
  const [how, setHow] = useState(false);
  const [upgrade, setUpgrade] = useState(false);
  const situations = useSituations(list?.stocks.map((x) => x.symbol) ?? []);
  const followsNone = useFollowsNone();

  if (!list) return failed ? (
    <div className="bg-amber-950/30 border border-amber-800/40 rounded-2xl p-5 text-sm text-amber-300">
      {t("The list did not load.", "הרשימה לא נטענה.")} <button onClick={reload} className="underline">{t("Try again", "נסה שוב")}</button>
    </div>
  ) : <div className="space-y-3">{[1, 2, 3].map((i) => <div key={i} className="h-28 bg-gray-900 rounded-2xl animate-pulse" />)}</div>;
  if (!list.month) return <p className="text-gray-400">{t("The first list is not out yet.", "הרשימה הראשונה עוד לא יצאה.")}</p>;

  return (
    <div dir={dir} className="space-y-4">
      <div>
        <h2 className="text-lg font-bold flex items-center gap-2">{spanName(list.month, list.until, locale)}
          {list.preview && <span className="text-xs font-normal rounded-full px-2.5 py-1 bg-gray-800 text-gray-300">{t("Only you see it", "רק אתה רואה")}</span>}</h2>
        <p className="text-sm text-gray-300 mt-1">{t("{n} large companies worth a look. This is not a recommendation to buy.", "{n} חברות גדולות ששווה לבדוק. זו לא המלצה לקנות.", { n: list.size ?? list.stocks.length })}</p>
        <button onClick={() => setHow(!how)} aria-expanded={how} className="mt-1 text-sm text-blue-400 hover:text-blue-300">
          {t("How are they chosen?", "איך הן נבחרות?")} <span aria-hidden className="text-xs">{how ? "▲" : "▼"}</span>
        </button>
        {how && (
          <ul className="mt-2 space-y-2 text-sm text-gray-300 leading-relaxed list-disc ps-5">
            <li>{t("The 500 companies of the S&P 500 are divided by size into 20 groups of equal worth. Each of the largest is a group of its own.", "מחלקים את 500 החברות של מדד S&P 500 לפי גודל ל־20 קבוצות ששוות אותו דבר. כל אחת מהגדולות ביותר היא קבוצה בפני עצמה.")}</li>
            <li>{t("From each group comes the company with the best score by its own reports: how much cash it earns on what it owns, how much cash is left next to its price, and whether it buys back its shares.",
              "מכל קבוצה נכנסת החברה עם הציון הטוב ביותר לפי הדוחות שלה: כמה מזומן היא מרוויחה על מה שיש לה, כמה מזומן נשאר ביחס למחיר שלה, והאם היא קונה בחזרה מניות של עצמה.")}</li>
            <li>{t("The list is chosen anew every January and July. A company stays on it while it is in the better half of its group.", "הרשימה נבחרת מחדש בכל ינואר ויולי. חברה נשארת בה כל עוד היא בחצי הטוב של הקבוצה שלה.")}</li>
            <li>{t("In between, a stock is replaced only when it cannot wait: the company was bought, no longer trades, fell 25% more than the market in one day, or something serious happened to it. We tell you when that happens.",
              "בין הבחירות מחליפים מניה רק כשאי אפשר לחכות: החברה נקנתה, הפסיקה להיסחר, נפלה ביום אחד ב־25% יותר מהשוק, או שקרה לה משהו חמור. כשזה קורה אנחנו מודיעים.")}</li>
            <li>{t("A stock is marked when it falls 10% or more in one day, or when new reports lower the company's score by 20 points or more. It stays on the list until the next choice.",
              "מניה מסומנת כשהיא יורדת 10% ומעלה ביום אחד, או כשדוחות חדשים מורידים את ציון החברה ב־20 נקודות ומעלה. היא נשארת ברשימה עד הבחירה הבאה.")}</li>
            <li>{t("In a bad year the whole list can fall by a third or more. Nobody can promise that it does better than the market.", "בשנה רעה הרשימה כולה יכולה לרדת בשליש ויותר. אף אחד לא יכול להבטיח שהיא תעשה יותר מהשוק.")}</li>
            <li>{t("⚠️ does not mean that a stock will fall. It means that its swings are larger, so there is more to lose.", "⚠️ לא אומר שהמניה תרד. הוא אומר שהתנודות בה חזקות יותר, ולכן אפשר להפסיד בה יותר.")}</li>
          </ul>
        )}
      </div>

      {!!list.changes?.length && <Changes changes={list.changes} />}
      {followsNone && <NextSteps />}
      {!list.more && <FollowAll symbols={list.stocks.map((x) => x.symbol)} />}

      <div className="space-y-3">{list.stocks.map((x) => <Card key={x.symbol} x={x} s={situations[x.symbol]} chosenOn={list.chosen_on} />)}</div>

      {list.more > 0 && (
        <div className="rounded-2xl border border-gray-700 bg-gray-900 p-5 text-center space-y-3">
          <p className="text-sm text-gray-200">🔒 {t("{n} more stocks for subscribers", "עוד {n} מניות למנויים", { n: list.more })}</p>
          <button onClick={() => setUpgrade(true)} className="rounded-lg bg-blue-600 hover:bg-blue-700 px-5 py-2 text-sm font-medium">{t("Upgrade", "שדרג למנוי")}</button>
        </div>
      )}
      {list.left.length > 0 && (
        <div className="rounded-2xl border border-gray-800 bg-gray-900 p-4 text-sm text-gray-300 leading-relaxed">
          <b>{t("Left the list:", "יצאו מהרשימה:")}</b> <bdi dir="ltr">{list.left.map((x) => x.symbol).join(", ")}</bdi>.{" "}
          <span className="text-gray-400">{t("Another company their size now has a better score. This does not mean to sell them.", "לחברה אחרת בגודל שלהן יש עכשיו ציון טוב יותר. זה לא אומר למכור אותן.")}</span>
        </div>
      )}
      <p className="text-[11px] text-gray-500 leading-relaxed">
        {t("This service provides information and analysis only. It is not personal investment advice or a recommendation to trade.", "המערכת מספקת מידע וניתוח בלבד ואינה מהווה ייעוץ השקעות אישי. אין באמור המלצה לביצוע פעולה בניירות ערך.")}
      </p>
      {upgrade && createPortal(
        <Paywall isHe={isHe} reason="monthly" onClose={() => setUpgrade(false)}
                 onUpgraded={() => { setUpgrade(false); dispatch(fetchCurrentUser()); reload(); }} />, document.body)}
    </div>
  );
};

export default MonthlyStocks;
