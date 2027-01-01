/**
 * The List of 20, for the admin: whether customers see it, how the lists so far
 * did beside the S&P 500, and replacing a stock between two lists. Month by
 * month is on /performance.
 */
import React, { useCallback, useEffect, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { MonthlyAdmin, Replacement, monthlyApi } from "../../api/client";
import { useLanguage, useLocale } from "../../i18n/t";
import { useMonthly } from "../../services/monthly";
import ListResults from "../Stocks/ListResults";
import { spanName } from "../Stocks/MonthlyStocks";

/** One stock off the list, and the best company of its size in its place. An
 * alert about a stock opens this with the stock chosen: /fund?replace=MU */
const ReplaceOne: React.FC<{ stocks: NonNullable<MonthlyAdmin["stocks"]>; open: boolean; onDone: () => void }> = ({ stocks, open, onDone }) => {
  const he = useLanguage() === "he";
  const L = (h: string, e: string) => (he ? h : e);
  const [asked] = useSearchParams();
  const wanted = asked.get("replace")?.toUpperCase() ?? "";
  const known = stocks.some((x) => x.symbol === wanted);
  const [symbol, setSymbol] = useState(known ? wanted : "");
  const [shown, setShown] = useState(known);
  const [offer, setOffer] = useState<Replacement | null>(null);
  const [state, setState] = useState<"idle" | "looking" | "replacing">("idle");
  const [said, setSaid] = useState<{ ok: boolean; text: string } | null>(null);
  const box = useRef<HTMLDetailsElement>(null);
  const alive = useRef(true);
  useEffect(() => { alive.current = true; return () => { alive.current = false; }; }, []);
  useEffect(() => { if (known) box.current?.scrollIntoView({ block: "center" }); }, [known]);

  const why = (e: any) => (typeof e?.response?.data?.detail === "string" && e.response.status === 409 ? ` (${e.response.data.detail})` : "");
  const look = async () => {
    setState("looking"); setOffer(null); setSaid(null);
    try {
      for (let i = 0; i < 90 && alive.current; i++) {
        const got = await monthlyApi.replacement(symbol);
        if ("in" in got) { setOffer(got); setState("idle"); return; }
        await new Promise((r) => setTimeout(r, 4000));
      }
      throw new Error("too long");
    } catch (e) { if (alive.current) { setState("idle"); setSaid({ ok: false, text: L("לא הצלחנו לבדוק. נסה שוב.", "Could not look it up. Try again.") + why(e) }); } }
  };
  const replace = async () => {
    if (!offer) return;
    setState("replacing");
    try {
      await monthlyApi.replace(offer.out.symbol, offer.in.symbol);
      setSaid({ ok: true, text: L(`${offer.in.symbol} נכנסה במקום ${offer.out.symbol}.`, `${offer.in.symbol} took the place of ${offer.out.symbol}.`) });
      setSymbol("");
      onDone();
    } catch (e) { setSaid({ ok: false, text: L("ההחלפה נכשלה. נסה שוב.", "It was not replaced. Try again.") + why(e) }); }
    setOffer(null);
    setState("idle");
  };

  const btn = "rounded-lg px-4 py-2 text-sm disabled:opacity-50";
  return (
    <details ref={box} open={shown} onToggle={(e) => setShown(e.currentTarget.open)} className="border-t border-gray-800 pt-4">
      <summary className="cursor-pointer font-semibold">{L("החלפת מניה", "Replace a stock")}</summary>
      <div className="mt-3 space-y-3">
        <p className="text-gray-400 leading-relaxed">{L("רק כשקרה לחברה משהו חמור ואי אפשר לחכות לבחירה הבאה. במקומה נכנסת החברה הטובה ביותר בגודל שלה.",
          "Only when something serious happened to the company and the next choice is too far. The best company its size takes its place.")}</p>
        <div className="flex flex-wrap gap-2">
          <select value={symbol} onChange={(e) => { setSymbol(e.target.value); setOffer(null); setSaid(null); }} disabled={state !== "idle"} aria-label={L("איזו מניה יוצאת", "Which stock leaves")}
                  className="min-w-0 flex-1 bg-gray-800 border border-gray-700 rounded-lg px-3 py-2">
            <option value="">{L("איזו מניה יוצאת?", "Which stock leaves?")}</option>
            {stocks.map((x) => <option key={x.symbol} value={x.symbol}>{x.symbol} · {x.name}</option>)}
          </select>
          {!offer && <button onClick={look} disabled={!symbol || state !== "idle"} className={`${btn} bg-blue-600 hover:bg-blue-700`}>{L("מי תיכנס במקומה?", "Who would take its place?")}</button>}
        </div>
        {state === "looking" && <p className="text-gray-300">{L("בודק את כל 500 החברות. זה לוקח עד דקה.", "Looking at all 500 companies. It takes up to a minute.")}</p>}
        {offer && (
          <div className="bg-amber-950/40 border border-amber-700/50 rounded-xl p-3 space-y-3">
            <p className="text-amber-200 leading-relaxed">
              {L(`${offer.out.symbol} (ציון ${offer.out.grade}) תצא. במקומה תיכנס ${offer.in.symbol}, `, `${offer.out.symbol} (score ${offer.out.grade}) leaves. In its place comes ${offer.in.symbol}, `)}
              <bdi dir="ltr">{offer.in.name}</bdi>{L(`: ציון ${offer.in.grade}, מתוך ${offer.in.of} חברות בגודל שלה.`, `: score ${offer.in.grade}, of ${offer.in.of} companies its size.`)}
              {open && <> {L("הלקוחות יקבלו על זה הודעה.", "Customers are told.")}</>}
            </p>
            <div className="flex gap-2">
              <button onClick={replace} disabled={state !== "idle"} className={`${btn} bg-amber-600 hover:bg-amber-700`}>{state === "replacing" ? "..." : L("החלף", "Replace")}</button>
              <button onClick={() => setOffer(null)} disabled={state !== "idle"} className={`${btn} bg-gray-800 hover:bg-gray-700`}>{L("ביטול", "Cancel")}</button>
            </div>
          </div>
        )}
        {said && <p className={said.ok ? "text-green-400" : "text-red-400"}>{said.text}</p>}
      </div>
    </details>
  );
};

const MonthlyListPanel: React.FC = () => {
  const he = useLanguage() === "he";
  const locale = useLocale();
  const L = (h: string, e: string) => (he ? h : e);
  const [data, setData] = useState<MonthlyAdmin | null>(null);
  const [failed, setFailed] = useState<"load" | "act" | null>(null);
  const [ask, setAsk] = useState<"make" | "open" | "close" | null>(null);
  const [waiting, setWaiting] = useState(false);
  const { reload } = useMonthly();

  const load = useCallback(async () => {
    try {
      const got = await monthlyApi.admin();
      if (typeof got?.choosing !== "boolean") throw new Error("unexpected answer");
      setData(got);
      setFailed(null);
      return got;
    } catch { setFailed("load"); return null; }
  }, []);
  const month = data?.month ?? null;
  useEffect(() => { load(); }, [load]);
  // While a list is being chosen or explained, and while the server restarts.
  const busy = waiting || !!data?.choosing || (!!month && (data?.explained ?? 0) < (data?.size ?? 0));
  useEffect(() => {
    if (!busy && failed !== "load") return;
    const id = setInterval(async () => {
      const got = await load();
      if (got?.month && !got.old_rule && waiting) { setWaiting(false); reload(); }
    }, waiting ? 5000 : 20000);
    return () => clearInterval(id);
  }, [busy, failed, waiting, load, reload]);
  useEffect(() => {
    if (!waiting) return;
    const id = window.setTimeout(() => setWaiting(false), 25 * 60000);
    return () => window.clearTimeout(id);
  }, [waiting]);

  const act = async () => {
    const what = ask;
    setAsk(null);
    try {
      if (what === "make") { await monthlyApi.make(); setWaiting(true); }
      else { await monthlyApi.open(what === "open"); reload(); }
      await load();
    } catch { setFailed("act"); }
  };

  const busyText = L(`בוחר את המניות${data?.read ? `: נקראו הדוחות של ${data.read.replace("/", " מתוך ")} חברות` : ""}. זה לוקח כ־5 דקות, ואפשר לעזוב את הדף.`,
    `Choosing the stocks${data?.read ? `: read the filings of ${data.read.replace("/", " of ")} companies` : ""}. It takes about 5 minutes, and you can leave the page.`);
  const day = (x: string) => new Date(`${x}T12:00:00`).toLocaleDateString(locale, { day: "numeric", month: "numeric", year: "2-digit" });
  const btn = "rounded-lg px-4 py-2 text-sm";
  const ASK = {
    make: L("לבחור עכשיו את 20 המניות? זה לוקח כ־5 דקות, כי המערכת קוראת את הדוחות של כל 500 החברות. הבחירה חינם. ההסברים עליהן יעלו עד $1, ונכתבים לבד.",
            "Choose the 20 stocks now? It takes about 5 minutes: the filings of all 500 companies are read. Choosing is free. Explaining them costs up to $1 and happens by itself."),
    open: L("לפתוח ללקוחות? הם יראו את הרשימה, את התוצאות שלה מול השוק ואת הניתוח הטכני החדש, ויקבלו התראה אחת. בטלפון זה מופיע רק בגרסה חדשה של האפליקציה, לכן כדאי לפתוח אחרי שהיא יוצאת.",
            "Open it to customers? They will see the list, how it does against the market and the new chart reading, and get one alert. On phones it takes a new version of the app, so it is better to open after that is out."),
    close: L("להסתיר מהלקוחות? הם יחזרו לראות את המסך הישן.", "Hide it from customers? They go back to the old screen."),
  };

  return (
    <div dir={he ? "rtl" : "ltr"} className="bg-gray-900 rounded-2xl p-5 border border-gray-800 space-y-4 text-sm">
      <div className="flex items-start justify-between gap-3">
        <h3 className="font-bold text-base">⭐ {L("רשימת ה־20", "List of 20")}</h3>
        {month && <span className={`shrink-0 text-xs rounded-full px-2.5 py-1 ${data?.open ? "bg-green-900/50 text-green-300" : "bg-gray-800 text-gray-300"}`}>
          {data?.open ? L("פתוח ללקוחות", "Open to customers") : L("רק אתה רואה", "Only you see it")}</span>}
      </div>
      {failed === "load" && !data && <p className="text-blue-300">{L("השרת מתעדכן כרגע. המסך ייטען לבד.", "The server is being updated. This will load by itself.")}</p>}
      {failed === "act" && <p className="text-red-400">{L("הפעולה נכשלה. נסה שוב.", "That failed. Try again.")}</p>}

      {data && !month && (
        <p className="text-gray-300 leading-relaxed">{waiting || data.choosing ? busyText
          : L("הרשימה עוד לא נבחרה. היא תיבחר לבד בבוקר הקרוב שאחרי יום מסחר, או עכשיו בלחיצה.", "The list is not chosen yet. It is chosen by itself on the next morning after a trading day, or now with a click.")}</p>
      )}
      {data && month && data.old_rule && (
        <p className="rounded-xl bg-blue-950/40 border border-blue-800/60 px-3 py-2 text-blue-200 leading-relaxed">
          {waiting || data.choosing ? busyText : L("הרשימה הזאת נבחרה לפי הכלל הקודם. היא תוחלף לבד בבוקר הקרוב שאחרי יום מסחר ברשימה לפי הכלל החדש: 20 חברות גדולות, לפי הדוחות שלהן. אפשר גם עכשיו.",
            "This list was chosen by the rule before. On the next morning after a trading day it is replaced by itself by one of the new rule: 20 large companies, by their reports. Or now.")}
        </p>
      )}
      {data && month && (
        <p className="text-gray-300 leading-relaxed">
          {spanName(month, data.old_rule ? undefined : data.until, locale)}: {L(`${data.size} מניות מתוך ${data.of}, נבחרו לפי הסגירה של ${day(data.chosen_on!)}.`, `${data.size} stocks of ${data.of}, chosen by the close of ${day(data.chosen_on!)}.`)}{" "}
          {!!data.replaced && <>{L(`הוחלפו מאז: ${data.replaced}.`, `Replaced since: ${data.replaced}.`)}{" "}</>}
          {data.explained! < data.size! ? L(`הסברים: ${data.explained} מתוך ${data.size}, השאר נכתבים.`, `Explanations: ${data.explained} of ${data.size}, the rest are being written.`) : L("לכולן יש הסבר.", "All are explained.")}
        </p>
      )}

      {ask ? (
        <div className="bg-amber-950/40 border border-amber-700/50 rounded-xl p-3 space-y-3">
          <p className="text-amber-200 leading-relaxed">{ASK[ask]}</p>
          <div className="flex gap-2">
            <button onClick={act} className={`${btn} bg-amber-600 hover:bg-amber-700`}>{L("כן", "Yes")}</button>
            <button onClick={() => setAsk(null)} className={`${btn} bg-gray-800 hover:bg-gray-700`}>{L("ביטול", "Cancel")}</button>
          </div>
        </div>
      ) : data && !waiting && !data.choosing && (
        <div className="flex flex-wrap gap-2">
          {(!month || data.old_rule) && <button onClick={() => setAsk("make")} className={`${btn} bg-blue-600 hover:bg-blue-700`}>{L("בחר עכשיו", "Choose now")}</button>}
          {month && <Link to="/recommendations" className={`${btn} bg-blue-600 hover:bg-blue-700`}>{L("לרשימה", "See the list")}</Link>}
          {month && !data.old_rule && (data.open ? <button onClick={() => setAsk("close")} className={`${btn} bg-gray-800 hover:bg-gray-700`}>{L("הסתר מהלקוחות", "Hide from customers")}</button>
            : <button onClick={() => setAsk("open")} className={`${btn} bg-gray-800 hover:bg-gray-700`}>{L("פתח ללקוחות", "Open to customers")}</button>)}
        </div>
      )}

      {!!data?.stocks?.length && <ReplaceOne stocks={data.stocks} open={!!data.open} onDone={() => { load(); reload(); }} />}

      {month && (
        <div className="border-t border-gray-800 pt-4 space-y-3">
          <p className="font-semibold">{L("הרשימה מול השוק", "The list against the market")}</p>
          <ListResults brief of={`${month} ${data?.old_rule}`} />
          <Link to="/performance" className="inline-block text-blue-300">{L("חודש אחרי חודש", "Month by month")}</Link>
        </div>
      )}
    </div>
  );
};

export default MonthlyListPanel;
