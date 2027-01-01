/**
 * The contest between AI models, which only the admin sees: how far each one's
 * 20 stocks are above or below the index, and which they are. Customers and
 * their list have nothing to do with it. See backend app/services/contest.py.
 */
import React, { useCallback, useEffect, useState } from "react";
import { Contest, monthlyApi } from "../../api/client";
import { useLanguage, useLocale } from "../../i18n/t";
import { monthLabel } from "../../i18n/labels";

const pct = (v: number) => `${v > 0 ? "+" : ""}${v.toFixed(1)}%`;
/** The models write in Hebrew, and may begin with a ticker. */
const dirOf = (x: string) => (/[\u0590-\u05FF]/.test(x) ? "rtl" : "ltr");
const tone = (v: number) => (v > 0 ? "text-green-400" : v < 0 ? "text-red-400" : "text-gray-300");

const ContestPanel: React.FC = () => {
  const he = useLanguage() === "he";
  const locale = useLocale();
  const L = (h: string, e: string) => (he ? h : e);
  const [data, setData] = useState<Contest | null>(null);
  const [failed, setFailed] = useState(false);
  const [shown, setShown] = useState<string | null>(null);
  const [asked, setAsked] = useState(false);

  const load = useCallback(async () => {
    try {
      const got = await monthlyApi.contest();
      if (!Array.isArray(got?.players)) throw new Error("unexpected answer");
      setData(got);
      setFailed(false);
      if (got.choosing) setAsked(false);
    } catch { setFailed(true); }
  }, []);
  useEffect(() => { load(); }, [load]);
  const busy = asked || !!data?.choosing;
  useEffect(() => {
    if (!busy && !(failed && !data)) return;
    const id = setInterval(load, asked ? 5000 : 30000);
    return () => clearInterval(id);
  }, [busy, asked, failed, data, load]);
  useEffect(() => {
    if (!asked) return;
    const id = window.setTimeout(() => setAsked(false), 60000);
    return () => window.clearTimeout(id);
  }, [asked]);

  const again = async () => {
    setAsked(true);
    try { await monthlyApi.contestAgain(); } catch { setAsked(false); setFailed(true); }
  };

  const nameOf = (x: { key: string; name?: string }) => (x.key === "list" ? L("רשימת ה־20", "List of 20") : x.name || L("אלגוריתם שלומד", "Learning algorithm"));
  const day = (x: string) => new Date(`${x}T12:00:00`).toLocaleDateString(locale, { day: "numeric", month: "numeric", year: "2-digit" });
  const why = (x: string | null) => (x === "no key" ? L("אין מפתח.", "there is no key.") : x === "budget" ? L("תקציב ה־AI של החודש נגמר.", "this month's AI budget is spent.") : x);
  const rows = data ? [...data.players, ...(data.list && data.players.length ? [data.list] : [])].sort((a, b) => b.lead - a.lead) : [];
  const late = data?.waiting.filter((x) => !x.can || x.why) ?? [];
  const stuck = data?.waiting.some((x) => !x.can && x.why !== "no key" && x.why !== "budget");
  const spent = data?.players.filter((x) => x.month === data.month).reduce((s, x) => s + x.usd, 0) ?? 0;
  const closed = Math.max(0, ...rows.map((x) => x.closed));
  const btn = "rounded-lg px-4 py-2 text-sm bg-gray-800 hover:bg-gray-700";

  return (
    <div dir={he ? "rtl" : "ltr"} className="bg-gray-900 rounded-2xl p-5 border border-gray-800 space-y-4 text-sm">
      <div className="flex items-start justify-between gap-3">
        <h3 className="font-bold text-base">🏁 {L("תחרות ה־AI", "AI contest")}</h3>
        <span className="shrink-0 text-xs rounded-full px-2.5 py-1 bg-gray-800 text-gray-300">{L("רק אתה רואה", "Only you see it")}</span>
      </div>
      <p className="text-gray-400 leading-relaxed">{L("בכל חודש ארבעה מודלים של AI, ואלגוריתם שלומד מהעבר, בוחרים 20 מניות לפי אותם נתונים. זה לא משפיע על הרשימה של הלקוחות.",
        "Every month four AI models, and an algorithm that learns from the past, choose 20 stocks from the same figures. The customers' list does not depend on it.")}</p>
      {failed && !data && <p className="text-blue-300">{L("השרת מתעדכן כרגע. המסך ייטען לבד.", "The server is being updated. This will load by itself.")}</p>}
      {failed && data && <p className="text-red-400">{L("הפעולה נכשלה. נסה שוב.", "That failed. Try again.")}</p>}

      {!!rows.length && (
        <table className="w-full">
          <thead><tr className="text-gray-500 text-xs">
            <th className="text-start font-normal px-1 py-1">{data!.since ? L(`מאז ${day(data!.since)}`, `Since ${day(data!.since)}`) : ""}</th>
            {[L("המניות", "Stocks"), L("המדד", "Index"), L("הפער", "Gap")].map((x) => <th key={x} className="text-end font-normal px-1">{x}</th>)}
          </tr></thead>
          <tbody>{rows.map((x) => {
            const p = data!.players.find((z) => z.key === x.key);
            const open = shown === x.key;
            const first = !!p && p.stocks.every((z) => z.new);
            return (
              <React.Fragment key={x.key}>
                <tr className={`border-t border-gray-800 ${p ? "" : "bg-blue-950/40"}`}>
                  <td className="px-1 py-2">
                    {p ? <button onClick={() => setShown(open ? null : x.key)} aria-expanded={open} className="text-blue-300 text-start">{nameOf(p)} <span aria-hidden>{open ? "▲" : "▼"}</span></button>
                      : <span className="font-semibold">{nameOf(x)}</span>}
                    {x.since && x.since !== data!.since && <span className="text-gray-500 text-xs"> {L(`מאז ${day(x.since)}`, `since ${day(x.since)}`)}</span>}
                  </td>
                  {x.since ? [x.ours, x.index, x.lead].map((v, i) => <td key={i} className={`px-1 text-end ${i === 1 ? "text-gray-300" : tone(v)} ${i === 2 ? "font-semibold" : ""}`}><bdi dir="ltr">{pct(v)}</bdi></td>)
                    : <td colSpan={3} className="px-1 text-end text-gray-500">{L("נספר מהמסחר הבא", "counted from the next session")}</td>}
                </tr>
                {p && open && (
                  <tr><td colSpan={4} className="px-1 pb-4 space-y-2">
                    {p.market && <p dir={dirOf(p.market)} className="text-gray-300 leading-relaxed text-start">{p.market}</p>}
                    <ul className="space-y-1.5">{p.stocks.map((z) => (
                      <li key={z.symbol} className="leading-relaxed">
                        <bdi dir="ltr" className="font-semibold text-gray-200">{z.symbol}</bdi>{" "}
                        {z.made != null && <bdi dir="ltr" className={tone(z.made)}>{pct(z.made)}</bdi>}{" "}
                        {z.new && !first && <span className="text-xs rounded-full px-2 py-0.5 bg-blue-900/50 text-blue-300">{L("חדשה", "New")}</span>}{" "}
                        <bdi dir={dirOf(z.why)} className="text-gray-400">{z.why || z.name}</bdi>
                      </li>
                    ))}</ul>
                    <p className="text-gray-500 text-xs">{L(`הבחירה לחודש ${monthLabel(p.month, locale)}.`, `The choice for ${monthLabel(p.month, locale)}.`)}{" "}
                      {p.model && <bdi dir="ltr">{p.model}, ${p.usd.toFixed(2)}</bdi>}</p>
                  </td></tr>
                )}
              </React.Fragment>
            );
          })}</tbody>
        </table>
      )}
      {!!rows.length && closed < 12 && <p className="text-gray-400">{L("מוקדם לשפוט: צריך לפחות שנה כדי לדעת מי באמת טוב יותר.", "Too early to judge: it takes a year at least to know who is really better.")}</p>}

      {data && busy && <p className="text-blue-300 leading-relaxed">{L("המודלים בוחרים עכשיו. זה לוקח כ־20 דקות, ואפשר לעזוב את הדף.", "The models are choosing now. It takes about 20 minutes, and you can leave the page.")}</p>}
      {data && !busy && !rows.length && (<>
        <p className="text-gray-300 leading-relaxed">{L("התחרות מתחילה לבד בבוקר הקרוב, בשעה 7:50. אפשר גם עכשיו: זה לוקח כ־20 דקות.", "It begins by itself next morning at 7:50 Israel time. Or now: it takes about 20 minutes.")}</p>
        <button onClick={again} className={btn}>{L("התחל עכשיו (עד $3)", "Begin now (up to $3)")}</button>
      </>)}
      {data && !busy && !!rows.length && late.length < data.waiting.length && (
        <p className="text-gray-400">{L("הבחירה לחודש הבא נעשית לבד באחד הבקרים הקרובים.", "The choice for the next month is made by itself on one of the next mornings.")}</p>
      )}
      {data && !busy && !!rows.length && !!late.length && (
        <div className="space-y-2">
          {late.map((x) => (
            <p key={x.key} className="text-amber-300 leading-relaxed">{L(`${nameOf(x)} עוד לא בחר לחודש הזה`, `${nameOf(x)} has not chosen for this month`)}{x.why ? <>: <bdi>{why(x.why)}</bdi></> : "."}
              {x.can && <br />}{x.can && L("המערכת תנסה שוב לבד.", "It is asked again by itself.")}</p>
          ))}
          {stuck && <button onClick={again} className={btn}>{L("בקש שוב (עד $1 למודל)", "Ask again (up to $1 a model)")}</button>}
        </div>
      )}
      {spent > 0 && <p className="text-gray-500 text-xs">{L("עלות הבחירה החודש:", "What choosing cost this month:")} <bdi dir="ltr">${spent.toFixed(2)}</bdi></p>}
    </div>
  );
};

export default ContestPanel;
