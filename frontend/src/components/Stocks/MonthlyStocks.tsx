/**
 * The stocks of the month: which they are, what to know about each before
 * going further, and an explanation. Stocks worth a look; never "buy".
 */
import React, { useState } from "react";
import { createPortal } from "react-dom";
import { MonthlyStock, Situation } from "../../api/client";
import { TFunction, useLanguage, useDir, useLocale, useT } from "../../i18n/t";
import { useFollowsNone } from "../../services/followed";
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

export const monthName = (month: string, locale: string) =>
  new Date(Number(month.slice(0, 4)), Number(month.slice(5)) - 1, 1).toLocaleDateString(locale, { month: "long", year: "numeric" });

/** What has happened to a stock since the list was chosen. It stays on the list. */
const Since: React.FC<{ x: MonthlyStock; s?: Situation | null; chosenOn?: string }> = ({ x, s, chosenOn = "" }) => {
  const t = useT();
  const locale = useLocale();
  const fall = (s?.falls ?? []).filter((f) => f.day > chosenOn).sort((a, b) => a.pct - b.pct)[0];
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
            {x.grade != null && <> · {t("The company", "החברה")}: <b className={x.grade >= 70 ? "text-green-400" : x.grade >= 40 ? "text-gray-200" : "text-amber-300"}>
              {t("{n} of 100", "{n} מתוך 100", { n: x.grade })}</b></>}
          </p>
        </div>
        <div className="text-end shrink-0">
          <p className="font-bold text-green-400 num"><bdi dir="ltr">+{Math.round(x.rise)}%</bdi></p>
          <p className="text-[11px] text-gray-500">{t("in a year, to a month ago", "בשנה, עד לפני חודש")}</p>
        </div>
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
        <h2 className="text-lg font-bold flex items-center gap-2">{monthName(list.month, locale)}
          {list.preview && <span className="text-xs font-normal rounded-full px-2.5 py-1 bg-gray-800 text-gray-300">{t("Only you see it", "רק אתה רואה")}</span>}</h2>
        <p className="text-sm text-gray-300 mt-1">{t("{n} stocks worth a look. This is not a recommendation to buy.", "{n} מניות ששווה לבדוק. זו לא המלצה לקנות.", { n: list.size ?? list.stocks.length })}</p>
        <button onClick={() => setHow(!how)} aria-expanded={how} className="mt-1 text-sm text-blue-400 hover:text-blue-300">
          {t("How are they chosen?", "איך הן נבחרות?")} <span aria-hidden className="text-xs">{how ? "▲" : "▼"}</span>
        </button>
        {how && (
          <ul className="mt-2 space-y-2 text-sm text-gray-300 leading-relaxed list-disc ps-5">
            <li>{t("About 900 large US companies get a score. Half of it: how much the stock rose in a year, not counting the last month.", "כ־900 חברות גדולות בארה\"ב מקבלות ציון. חצי ממנו: כמה המניה עלתה בשנה, בלי החודש האחרון.")}</li>
            <li>{t("The other half: how sound the company is by its reports. Profit, growth, cash and debt, and the price next to them.", "החצי השני: כמה החברה חזקה לפי הדוחות שלה. רווח, צמיחה, מזומן וחוב, והמחיר ביחס אליהם.")}</li>
            <li>{t("The 20 highest scores are on the list, up to 4 of a sector.", "20 הציונים הגבוהים נכנסים לרשימה, עד 4 מאותו ענף.")}</li>
            <li>{t("The list is renewed at the start of every month. A stock stays on it while its score is among the 40 highest.", "הרשימה מתחדשת בתחילת כל חודש. מניה נשארת בה כל עוד הציון שלה בין 40 הגבוהים.")}</li>
            <li>{t("A stock is marked when it falls 10% or more in one day, or when new reports lower the company's score by 20 points or more. It stays on the list until the next choice.",
              "מניה מסומנת כשהיא יורדת 10% ומעלה ביום אחד, או כשדוחות חדשים מורידים את ציון החברה ב־20 נקודות ומעלה. היא נשארת ברשימה עד הבחירה הבאה.")}</li>
            <li>{t("Such stocks move more than the market, up and down. The whole list can fall 30% or more.", "מניות כאלה זזות יותר מהשוק, למעלה ולמטה. הרשימה כולה יכולה לרדת 30% ויותר.")}</li>
            <li>{t("⚠️ does not mean that a stock will fall. It means that its swings are larger, so there is more to lose.", "⚠️ לא אומר שהמניה תרד. הוא אומר שהתנודות בה חזקות יותר, ולכן אפשר להפסיד בה יותר.")}</li>
          </ul>
        )}
      </div>

      {followsNone && <NextSteps />}

      <div className="space-y-3">{list.stocks.map((x) => <Card key={x.symbol} x={x} s={situations[x.symbol]} chosenOn={list.chosen_on} />)}</div>

      {list.more > 0 && (
        <div className="rounded-2xl border border-gray-700 bg-gray-900 p-5 text-center space-y-3">
          <p className="text-sm text-gray-200">🔒 {t("{n} more stocks for subscribers", "עוד {n} מניות למנויים", { n: list.more })}</p>
          <button onClick={() => setUpgrade(true)} className="rounded-lg bg-blue-600 hover:bg-blue-700 px-5 py-2 text-sm font-medium">{t("Upgrade", "שדרג למנוי")}</button>
        </div>
      )}
      {list.left.length > 0 && (
        <div className="rounded-2xl border border-gray-800 bg-gray-900 p-4 text-sm text-gray-300 leading-relaxed">
          <b>{t("Left the list this month:", "יצאו מהרשימה החודש:")}</b> <bdi dir="ltr">{list.left.map((x) => x.symbol).join(", ")}</bdi>.{" "}
          <span className="text-gray-400">{t("Their score is no longer among the 40 highest. This does not mean to sell them.", "הציון שלהן כבר לא בין 40 הגבוהים. זה לא אומר למכור אותן.")}</span>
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
