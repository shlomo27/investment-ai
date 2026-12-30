/**
 * Is it working, for the admin: when stocks and news were last looked at, a
 * copy of the data, and a few checks for when something seems wrong, kept
 * closed until then. Anything that stops is also told on Telegram.
 */
import React, { useCallback, useEffect, useState } from "react";
import { marketApi } from "../../api/client";
import { useLanguage } from "../../i18n/t";

type Scan = Awaited<ReturnType<typeof marketApi.getTaScanDiagnostics>>;
type Line = { ok: boolean | null; text: string };
type Check = "alert" | "brief" | "prices" | "stock";

const TONE = (ok: boolean | null) => (ok ? "text-green-400" : ok === null ? "text-gray-300" : "text-red-400");

const SystemPanel: React.FC = () => {
  const he = useLanguage() === "he";
  const L = (h: string, e: string) => (he ? h : e);
  const [scan, setScan] = useState<Scan | null>(null);
  const [failed, setFailed] = useState(false);
  const [why, setWhy] = useState<string | null>(null);
  const [open, setOpen] = useState(false);
  const [symbol, setSymbol] = useState("");
  const [busy, setBusy] = useState<Check | "backup" | null>(null);
  const [got, setGot] = useState<Partial<Record<Check | "backup", Line[]>>>({});

  const load = useCallback(async () => {
    try {
      const s = await marketApi.getTaScanDiagnostics();
      if (typeof s?.ran !== "boolean") throw new Error("unexpected answer");
      setScan(s);
      setFailed(false);
      if (s.ran && (s.minutes_ago ?? 0) <= 180) { setWhy(null); return; }
      const j = await marketApi.getSchedulerState();
      setWhy(j?.scheduler_running ? null : String(j?.detail ?? j?.stage ?? "?"));
    } catch { setFailed(true); }
  }, []);
  useEffect(() => {
    load();
    const id = setInterval(load, 60000);
    return () => clearInterval(id);
  }, [load]);

  const ago = (m: number) => (m < 1 ? L("עכשיו", "just now") : m < 1.5 ? L("לפני דקה", "a minute ago") : m < 90 ? L(`לפני ${Math.round(m)} דקות`, `${Math.round(m)} min ago`) : L(`לפני ${Math.round(m / 60)} שעות`, `${Math.round(m / 60)} hours ago`));
  const late = (m?: number | null) => m == null || m > 90;
  const news = scan?.news_scan;

  const run = async (what: Check | "backup", ask: () => Promise<Line[]>) => {
    setBusy(what);
    setGot((o) => ({ ...o, [what]: undefined }));
    let lines: Line[];
    try { lines = await ask(); } catch (e: any) {
      const said = e?.response?.data?.detail;
      lines = [{ ok: false, text: typeof said === "string" ? said : L("לא הצליח. נסה שוב בעוד דקה.", "That did not work. Try again in a minute.") }];
    }
    setGot((o) => ({ ...o, [what]: lines }));
    setBusy(null);
  };

  const testAlert = async (): Promise<Line[]> => {
    const r = await marketApi.simulateTestNotification();
    const sent: string[] = r?.channels ?? [];
    const d = r?.diagnostics ?? {};
    const off = L("כבוי בהגדרות שלך", "off in your settings");
    const rows = [
      { name: L("טלפון", "Phone"), ok: sent.includes("push"), no: !d.push?.enabled ? off : !d.push?.has_token ? L("האפליקציה בטלפון לא מחוברת להתראות", "no phone is connected") : null },
      { name: L("אימייל", "Email"), ok: sent.includes("email"), no: !d.email?.enabled ? off : null },
      { name: L("טלגרם", "Telegram"), ok: sent.includes("telegram_personal") || !!d.telegram?.test_sent, no: !d.telegram?.configured ? L("לא מחובר", "not connected") : null },
    ];
    return rows.map((x) => ({ ok: x.ok ? true : x.no ? null : false, text: `${x.name}: ${x.ok ? L("נשלח", "sent") : x.no ?? L("לא נשלח", "not sent")}` }));
  };
  const testBrief = async (): Promise<Line[]> => {
    const r = await marketApi.simulateMorningBrief();
    if (r?.sent) return [{ ok: true, text: L("נשלח אליך.", "Sent to you.") }];
    return [{ ok: false, text: r?.reason === "no data" || r?.reason === "stale" ? L("לא נשלח: אין מחירים של יום המסחר האחרון.", "Not sent: there are no prices of the last session.") : L("לא נשלח. ייתכן שהוא כבוי בהגדרות שלך.", "Not sent. It may be off in your settings.") }];
  };
  const testPrices = async (): Promise<Line[]> => {
    const r = await marketApi.checkPriceSources("AAPL");
    const rows: any[] = r?.sources ?? [];
    return rows.map((s) => ({ ok: s.ok ? true : s.configured ? false : null,
      text: `${s.source}: ${s.ok ? L("עובד", "works") : !s.configured ? L("לא מחובר", "not connected") : L("לא עונה", "does not answer")}` }));
  };
  const testStock = async (): Promise<Line[]> => {
    const r = await marketApi.getSignalState(symbol.trim().toUpperCase());
    const seen = r?.last_scanned_seconds_ago;
    const to = (r?.recipients?.holders ?? 0) + (r?.recipients?.watchers_with_alerts_on ?? 0);
    return [
      { ok: !!r?.scan_is_covering_this_symbol, text: seen == null ? L("אף פעם לא נבדקה. היא נבדקת רק אם מישהו עוקב אחריה.", "Never checked. A stock is checked only if someone follows it.") : `${L("נבדקה", "Checked")} ${ago(seen / 60)}` },
      { ok: to > 0, text: to === 1 ? L("לקוח אחד מקבל עליה התראות", "1 customer gets alerts on it") : L(`${to} לקוחות מקבלים עליה התראות`, `${to} customers get alerts on it`) },
    ];
  };
  const backup = async (): Promise<Line[]> => {
    const r = await marketApi.downloadBackup();
    return [{ ok: true, text: L(`הקובץ ירד (${r.size_mb} MB). שמור אותו במקום בטוח: יש בו פרטים של לקוחות.`, `Downloaded (${r.size_mb} MB). Keep it safe: it holds customers' details.`) }];
  };

  const btn = "shrink-0 rounded-lg px-4 py-2 text-sm bg-gray-800 hover:bg-gray-700 disabled:opacity-50";
  const result = (what: Check | "backup") => got[what]?.map((l) => <p key={l.text} className={TONE(l.ok)}><bdi>{l.text}</bdi></p>);
  const CHECKS: { id: Check; name: string; about: string; go: () => Promise<Line[]> }[] = [
    { id: "alert", name: L("שלח לי התראת בדיקה", "Send me a test alert"), about: L("לטלפון, לאימייל ולטלגרם שלך.", "To your phone, email and Telegram."), go: testAlert },
    { id: "brief", name: L("שלח לי את עדכון הבוקר", "Send me the morning update"), about: L("כמו שהלקוחות מקבלים אותו.", "As customers get it."), go: testBrief },
    { id: "prices", name: L("מקורות המחירים", "Where prices come from"), about: L("מי מהם עונה עכשיו.", "Which of them answer now."), go: testPrices },
  ];

  return (
    <div dir={he ? "rtl" : "ltr"} className="bg-gray-900 rounded-2xl p-5 border border-gray-800 space-y-4 text-sm">
      <h3 className="font-bold text-base">🩺 {L("האם הכול עובד", "Is it working")}</h3>
      {failed && !scan && <p className="text-blue-300">{L("השרת מתעדכן כרגע. המסך ייטען לבד.", "The server is being updated. This will load by itself.")}</p>}
      {!failed && !scan && <p className="text-gray-400">{L("טוען...", "Loading...")}</p>}
      {scan && (
        <div className="space-y-1.5">
          <p className={!scan.ran || late(scan.minutes_ago) ? "text-red-400" : "text-green-400"}>
            {L("ניתוח טכני:", "Technical analysis:")} {scan.ran && scan.minutes_ago != null ? ago(scan.minutes_ago) : L("עוד לא רץ מאז שהשרת עלה", "not yet, since the server started")}
            {scan.ran && <span className="text-gray-400"> · {L(`${scan.success ?? 0} מניות`, `${scan.success ?? 0} stocks`)}{!!scan.errors && L(`, ${scan.errors} לא הצליחו`, `, ${scan.errors} failed`)}</span>}
          </p>
          {why && <p className="text-red-400">{L("העבודות האוטומטיות בשרת לא רצות:", "The server's automatic jobs are not running:")} <bdi dir="ltr" className="text-gray-400">{why}</bdi></p>}
          <p className={scan.analyses_paused ? "text-amber-300" : late(news?.minutes_ago) ? "text-red-400" : "text-green-400"}>
            {L("קריאת חדשות:", "News reading:")} {scan.analyses_paused ? L("מושהית, יחד עם ה־AI בתשלום", "paused, with the rest of the paid AI") : news?.minutes_ago != null ? ago(news.minutes_ago) : L("עוד לא רצה מאז שהשרת עלה", "not yet, since the server started")}
            {!scan.analyses_paused && news && <span className="text-gray-400"> · {L(`${news.symbols ?? 0} מניות`, `${news.symbols ?? 0} stocks`)}</span>}
          </p>
          <p className="text-gray-500">{L("אם משהו נעצר, תגיע אליך הודעה בטלגרם.", "If something stops, you get a message on Telegram.")}</p>
        </div>
      )}

      <div className="flex flex-wrap gap-2">
        <button onClick={() => run("backup", backup)} disabled={busy !== null} className={btn}>{busy === "backup" ? L("מכין...", "Preparing...") : L("הורד גיבוי", "Download a backup")}</button>
        <button onClick={() => setOpen(!open)} aria-expanded={open} className={btn}>{L("בדיקות", "Checks")} <span aria-hidden>{open ? "▲" : "▼"}</span></button>
      </div>
      {result("backup")}

      {open && (
        <div className="space-y-4 border-t border-gray-800 pt-4">
          {CHECKS.map((c) => (
            <div key={c.id} className="space-y-1.5">
              <div className="flex items-center justify-between gap-3">
                <p className="min-w-0">{c.name}<br /><span className="text-gray-500">{c.about}</span></p>
                <button onClick={() => run(c.id, c.go)} disabled={busy !== null} className={btn}>{busy === c.id ? "..." : L("הפעל", "Run")}</button>
              </div>
              {result(c.id)}
            </div>
          ))}
          <form className="space-y-1.5" onSubmit={(e) => { e.preventDefault(); if (symbol.trim() && !busy) run("stock", testStock); }}>
            <label htmlFor="system-stock">{L("למה לא הגיעה התראה על מניה?", "Why was there no alert on a stock?")}</label>
            <div className="flex gap-2">
              <input id="system-stock" value={symbol} onChange={(e) => setSymbol(e.target.value)} dir="ltr" autoCapitalize="characters" autoCorrect="off" placeholder="AAPL"
                     className="min-w-0 flex-1 rounded-lg bg-gray-800 border border-gray-700 px-3 py-2 focus:border-blue-600 focus:outline-none" />
              <button type="submit" disabled={!symbol.trim() || busy !== null} className={btn}>{busy === "stock" ? "..." : L("בדוק", "Check")}</button>
            </div>
            {result("stock")}
          </form>
        </div>
      )}
    </div>
  );
};

export default SystemPanel;
