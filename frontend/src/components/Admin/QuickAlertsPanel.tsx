/**
 * The alerts that cannot wait, for the admin: is the watcher looking, what it
 * told, and how the connection to X stands. See backend workers/quick_watcher.py.
 */
import React, { useCallback, useEffect, useState } from "react";
import { QuickAlerts, XCheck, XTrouble, quickAlertsApi } from "../../api/client";
import { useLanguage, useLocale } from "../../i18n/t";

const pct = (v: number) => `${v > 0 ? "+" : ""}${(v * 100).toFixed(1)}%`;
const usd = (v: number) => `$${v.toFixed(2)}`;

const QuickAlertsPanel: React.FC = () => {
  const he = useLanguage() === "he";
  const locale = useLocale();
  const L = (h: string, e: string) => (he ? h : e);
  const [data, setData] = useState<QuickAlerts | null>(null);
  const [failed, setFailed] = useState(false);
  const [how, setHow] = useState(false);
  const [all, setAll] = useState(false);
  const [checking, setChecking] = useState(false);
  const [check, setCheck] = useState<XCheck | null>(null);
  const [checkFailed, setCheckFailed] = useState(false);

  const load = useCallback(async () => {
    try {
      const got = await quickAlertsApi.admin();
      if (!Array.isArray(got?.alerts) || !got.x) throw new Error("unexpected answer");
      setData(got);
      setFailed(false);
    } catch { setFailed(true); }
  }, []);
  useEffect(() => {
    load();
    const id = setInterval(load, 60000);
    return () => clearInterval(id);
  }, [load]);

  const checkX = async () => {
    setChecking(true);
    setCheckFailed(false);
    try { setCheck(await quickAlertsApi.checkX()); await load(); } catch { setCheckFailed(true); }
    setChecking(false);
  };

  const TROUBLE: Record<XTrouble, string> = {
    key: L("המפתח לא מתקבל. צריך ליצור Bearer Token חדש ב־X ולעדכן אותו ב־Railway.", "The key is refused. Create a new Bearer Token at X and update it in Railway."),
    credits: L("נגמר הקרדיט ב־X. צריך לטעון עוד ב־console.x.com.", "The credit at X is used up. Add more at console.x.com."),
    access: L("X לא נותן גישה לחיפוש. צריך לבדוק את האפליקציה ואת מגבלת ההוצאה ב־console.x.com.", "X does not allow the search. Check the app and the spending limit at console.x.com."),
    busy: L("X עמוס. ננסה שוב לבד בעוד כמה דקות.", "X is busy. It tries again by itself in a few minutes."),
    network: L("X לא ענה. ננסה שוב לבד בעוד כמה דקות.", "X did not answer. It tries again by itself in a few minutes."),
    query: L("X לא קיבל את החיפוש. זו תקלה במערכת, לא בחשבון שלך.", "X refused the search. That is a fault of the system, not of your account."),
    "no key": L("אין מפתח.", "There is no key."),
  };
  const when = (iso: string) => new Date(iso).toLocaleString(locale, { day: "numeric", month: "numeric", hour: "2-digit", minute: "2-digit" });
  const last = data?.last ?? null;
  const ago = last ? Math.max(0, Math.round((Date.now() - new Date(last.at).getTime()) / 60000)) : null;
  const late = ago != null && ago > (data?.every ?? 3) * 5;
  const m = last?.moves;
  const x = data?.x;
  // Accounts that closed or changed their name since the list was written.
  const gone = x?.known.length ? x.accounts.filter((a) => !x.known.some((k) => k.toLowerCase() === a.toLowerCase())) : [];
  const posted = Object.entries(x?.posted ?? {}).flatMap(([account, at]) => at ? [{ account, at,
    silent: new Date(x?.looked_up ?? Date.now()).getTime() - new Date(at).getTime() > 3 * 86400000 }] : []);
  const btn = "rounded-lg px-4 py-2 text-sm disabled:opacity-50";

  return (
    <div dir={he ? "rtl" : "ltr"} className="bg-gray-900 rounded-2xl p-5 border border-gray-800 space-y-4 text-sm">
      <h3 className="font-bold text-base">⚡ {L("התראות מהירות", "Quick alerts")}</h3>
      {failed && !data && <p className="text-blue-300">{L("השרת מתעדכן כרגע. המסך ייטען לבד.", "The server is being updated. This will load by itself.")}</p>}

      {data && (
        <div className="space-y-1.5">
          <p className="font-semibold">{L("תנועה חריגה במניה", "An unusual move of a stock")} <span className="font-normal text-gray-500">({L("חינם", "free")})</span></p>
          {!last ? <p className="text-gray-300">{L("הבדיקה הראשונה תתחיל בעוד כמה דקות.", "The first look starts in a few minutes.")}</p> : (<>
            <p className={late ? "text-amber-300" : "text-green-400"}>
              {ago === 0 ? L("נבדק עכשיו", "Checked just now") : L(`נבדק לפני ${ago} דקות`, `Checked ${ago} min ago`)}
              {late ? L(". זה אמור לקרות כל 3 דקות.", ". It should happen every 3 minutes.") : ` · ${L(`${last.stocks} מניות במעקב של לקוחות`, `${last.stocks} stocks customers follow`)}`}
            </p>
            {m?.failed ? <p className="text-red-400"><bdi dir="ltr">{m.failed}</bdi></p>
              : !m?.part ? <p className="text-gray-400">{L("אין מסחר עכשיו. זה ממשיך לבד כשהמסחר חוזר.", "Nothing trades now. It goes on by itself when trading does.")}</p>
              : last.stocks > 0 && !m.priced ? <p className="text-red-400">{L("לא מתקבלים מחירים מ־Alpaca.", "No prices arrive from Alpaca.")}</p>
              : !!m.top?.length && (
                <p className="text-gray-400 leading-relaxed">{L("הכי חריגות עכשיו:", "The most unusual now:")}{" "}
                  {m.top.map((s, i) => <React.Fragment key={s.symbol}>{i > 0 && ", "}<bdi dir="ltr" className="text-gray-200 whitespace-nowrap">{s.symbol} {pct(s.move)}</bdi> ({L(`פי ${s.times} מיום רגיל`, `${s.times} times a usual day`)})</React.Fragment>)}.{" "}
                  {L("התראה יוצאת מפי 4.", "An alert goes out from 4 times.")}</p>
              )}
          </>)}
        </div>
      )}

      {x && (
        <div className="border-t border-gray-800 pt-4 space-y-2">
          <p className="font-semibold">{L("חדשות מ־X", "News from X")} <span className="font-normal text-gray-500">({L("בתשלום ל־X", "paid to X")})</span></p>
          {!x.connected ? <p className="text-amber-300">{L("לא מחובר. חסר המפתח של חשבון המפתחים שלך ב־X.", "Not connected. The key of your developer account at X is missing.")}</p>
            : x.last && !x.last.ok ? <p className="text-red-400 leading-relaxed">{TROUBLE[x.last.why || "network"] ?? x.last.said} {x.last.said && <span className="text-gray-500"><bdi dir="ltr">({x.last.said})</bdi></span>}</p>
            : last?.x?.off === "paused" ? <p className="text-amber-300">{L("מחובר, ועצור כרגע יחד עם שאר ה־AI בתשלום.", "Connected, and paused for now with the rest of the paid AI.")}</p>
            : <p className="text-green-400">{x.last ? L("מחובר ועובד.", "Connected and working.") : L("מחובר. עוד לא נבדק.", "Connected. Not tried yet.")}</p>}
          {x.connected && <p className="text-gray-400">{L("החודש:", "This month:")} <bdi dir="ltr" className="text-gray-200">{usd(x.spent)}</bdi> {L("מתוך", "of")} <bdi dir="ltr">{usd(x.cap)}</bdi>. {L("נקראו היום", "Read today:")} {x.today} {L("פוסטים.", "posts.")}
            {x.left < 10 && ` ${L("הקריאה נעצרה עד מחר, כדי לא לעבור את התקציב.", "Reading stopped until tomorrow, to stay within the budget.")}`}</p>}
          <p className="text-gray-500 leading-relaxed">{L("נקראים רק חשבונות חדשות:", "Only news accounts are read:")}{" "}
            <bdi dir="ltr">{x.accounts.map((a) => `@${a}`).join(" ")}</bdi>
            {gone.length > 0 && <span className="text-amber-300"> {L("לא נמצאו ב־X:", "Not found on X:")} <bdi dir="ltr">{gone.join(" ")}</bdi></span>}</p>
          {posted.length > 0 && (
            <div className="text-gray-500">
              <p>{L("הפוסט האחרון של כל אחד", "Their last posts")}{x.looked_up && ` (${L("נבדק", "looked up")} ${when(x.looked_up)})`}:</p>
              <ul className="mt-1 space-y-0.5">
                {posted.map((p) => <li key={p.account} className={p.silent ? "text-amber-300" : ""}><bdi dir="ltr">@{p.account}</bdi> · <bdi dir="ltr">{when(p.at)}</bdi>{p.silent && ` · ${L("לא פרסם יותר משלושה ימים", "nothing for more than three days")}`}</li>)}
              </ul>
            </div>
          )}
          <div className="flex flex-wrap gap-2 pt-1">
            {x.connected && <button onClick={checkX} disabled={checking} className={`${btn} bg-blue-600 hover:bg-blue-700`}>{checking ? L("בודק...", "Checking...") : L("בדוק חיבור (10 סנט)", "Test the connection (10 cents)")}</button>}
            <button onClick={() => setHow(!how)} aria-expanded={how} className={`${btn} ${x.connected ? "bg-gray-800 hover:bg-gray-700" : "bg-blue-600 hover:bg-blue-700"}`}>{L("איך מחברים?", "How to connect")} <span aria-hidden>{how ? "▲" : "▼"}</span></button>
          </div>
          {how && (
            <ol className="list-decimal ps-5 space-y-1.5 text-gray-300 leading-relaxed rounded-xl bg-gray-800/50 p-3">
              <li>{L("נכנסים ל־", "Open ")}<a href="https://console.x.com" target="_blank" rel="noopener noreferrer" className="text-blue-300 underline">console.x.com</a>{L(" ופותחים את האפליקציה שלך. אם אין, יוצרים אחת עם Create App.", " and your app there. If there is none, make one with Create App.")}</li>
              <li>{L("תחת Billing טוענים קרדיט של 5 דולר, וקובעים מגבלת הוצאה חודשית של 10 דולר. לא מפעילים Auto-recharge, כדי שלא יהיו חיובים אוטומטיים.", "Under Billing add $5 of credit, and set a monthly spending limit of $10. Leave auto-recharge off, so that nothing is charged by itself.")}</li>
              <li>{L("באפליקציה, תחת Keys and tokens, יוצרים Bearer Token ומעתיקים אותו מיד: הוא מוצג פעם אחת. לא שולחים אותו לאף אחד.", "In the app, under Keys and tokens, create a Bearer Token and copy it at once: it is shown one time. Do not send it to anyone.")}</li>
              <li>{L("ב־Railway, בשרת, תחת Variables, מוסיפים משתנה בשם", "In Railway, at the server, under Variables, add one called")} <bdi dir="ltr" className="font-mono text-blue-200 break-all">TWITTER_BEARER_TOKEN</bdi> {L("ומדביקים בו את המפתח.", "and paste the key there.")}</li>
              <li>{L("אחרי כמה דקות חוזרים לכאן ולוחצים על בדוק חיבור.", "After a few minutes come back here and test the connection.")}</li>
            </ol>
          )}
          {checkFailed && <p className="text-red-400">{L("הבדיקה לא הצליחה. נסה שוב בעוד דקה.", "The test did not work. Try again in a minute.")}</p>}
          {check?.ok && (
            <div className="rounded-xl bg-gray-800/50 p-3 space-y-2">
              <p className="text-green-400">{check.posts.length ? L("עובד. אלה הפוסטים האחרונים שלהם, בכל נושא:", "It works. Their last posts, on anything:") : L("X ענה, אבל לא היו פוסטים ביומיים האחרונים.", "X answered, but there were no posts in the last two days.")}</p>
              {check.posts.slice(0, 5).map((p) => (
                <a key={p.url} href={p.url} target="_blank" rel="noopener noreferrer" dir="ltr" className="block text-left text-gray-300 hover:text-white">
                  <span className="text-gray-500">@{p.account} · {when(p.at)}</span><br />{p.text}
                </a>
              ))}
            </div>
          )}
        </div>
      )}

      {data && (
        <div className="border-t border-gray-800 pt-4 space-y-2">
          <p className="font-semibold">{L("ההתראות האחרונות שיצאו", "The last alerts that went out")}</p>
          {!data.alerts.length ? <p className="text-gray-400">{L("עוד לא יצאה התראה.", "None went out yet.")}</p> : (<>
            <ul className="space-y-3">
              {data.alerts.slice(0, all ? undefined : 4).map((a) => (
                <li key={a.at + a.symbol + a.kind} className="leading-relaxed">
                  <p className="text-gray-500 text-xs">{when(a.at)} · {a.kind === "x" ? "X" : L("תנועה חריגה", "Unusual move")} · {a.users === 1 ? L("לקוח אחד", "1 customer") : L(`${a.users} לקוחות`, `${a.users} customers`)}</p>
                  <p dir={a.kind === "x" ? "ltr" : "rtl"} className="text-gray-300 whitespace-pre-line text-start">{a.kind === "x" ? `${a.symbol}: ${a.text}` : a.text}</p>
                </li>
              ))}
            </ul>
            {data.alerts.length > 4 && <button onClick={() => setAll(!all)} className="text-blue-300">{all ? L("פחות", "Less") : L(`עוד ${data.alerts.length - 4}`, `${data.alerts.length - 4} more`)}</button>}
          </>)}
        </div>
      )}
    </div>
  );
};

export default QuickAlertsPanel;
