/**
 * Accounts to show the system to companies: one for each, since closing one
 * must not lock out the others. A plain customer account, never an admin.
 */
import React, { useCallback, useEffect, useState } from "react";
import { authApi } from "../../api/client";
import { useLanguage } from "../../i18n/t";

type Account = Awaited<ReturnType<typeof authApi.listDemoAccounts>>[number];
type Made = Awaited<ReturnType<typeof authApi.createDemoAccount>>;

const DemoAccountsPanel: React.FC = () => {
  const he = useLanguage() === "he";
  const L = (h: string, e: string) => (he ? h : e);
  const [list, setList] = useState<Account[] | null>(null);
  const [open, setOpen] = useState(false);
  const [label, setLabel] = useState("");
  const [made, setMade] = useState<Made | null>(null);
  const [copied, setCopied] = useState(false);
  const [ask, setAsk] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState<string | null>(null);

  const load = useCallback(async () => {
    try { const got = await authApi.listDemoAccounts(); if (Array.isArray(got)) setList(got); } catch { /* the last known list stays */ }
  }, []);
  useEffect(() => { load(); }, [load]);

  const act = async (what: () => Promise<void>) => {
    setBusy(true);
    setFailed(null);
    try { await what(); await load(); } catch (e: any) {
      const said = e?.response?.data?.detail;
      setFailed(typeof said === "string" ? said : L("הפעולה נכשלה. נסה שוב.", "That failed. Try again."));
    }
    setBusy(false);
  };
  const create = () => act(async () => { setCopied(false); setMade(await authApi.createDemoAccount(label.trim())); setLabel(""); });
  const revoke = (id: number) => act(async () => { setAsk(null); await authApi.revokeDemoAccount(id); });

  const live = list?.filter((a) => a.is_active) ?? [];
  const btn = "shrink-0 rounded-lg px-4 py-2 text-sm bg-gray-800 hover:bg-gray-700 disabled:opacity-50";

  return (
    <div dir={he ? "rtl" : "ltr"} className="bg-gray-900 rounded-2xl p-5 border border-gray-800 space-y-4 text-sm">
      <button onClick={() => setOpen(!open)} aria-expanded={open} className="w-full flex items-center justify-between gap-3 text-start">
        <span className="font-bold text-base">🏢 {L("חשבונות הדגמה", "Demo accounts")}{list && <span className="font-normal text-gray-500"> ({live.length})</span>}</span>
        <span aria-hidden className="text-gray-400">{open ? "▲" : "▼"}</span>
      </button>

      {open && (<>
        <p className="text-gray-500">{L("חשבון נפרד לכל חברה. לקוח רגיל, בלי גישה לניהול ובלי התראות.", "One for each company. A plain customer, with no admin access and no alerts.")}</p>
        <form className="flex gap-2" onSubmit={(e) => { e.preventDefault(); if (label.trim() && !busy) create(); }}>
          <input value={label} onChange={(e) => setLabel(e.target.value)} aria-label={L("שם החברה", "Company name")} placeholder={L("שם החברה", "Company name")}
                 className="min-w-0 flex-1 rounded-lg bg-gray-800 border border-gray-700 px-3 py-2 focus:border-blue-600 focus:outline-none" />
          <button type="submit" disabled={!label.trim() || busy} className={btn}>{L("צור", "Create")}</button>
        </form>
        {failed && <p className="text-red-400">{failed}</p>}

        {made && (
          <div className="rounded-xl bg-gray-800/60 p-3 space-y-2">
            <p className="text-gray-300">{made.already_existed ? L(`סיסמה חדשה עבור ${made.label}. הישנה כבר לא עובדת.`, `A new password for ${made.label}. The old one no longer works.`) : L(`נוצר חשבון עבור ${made.label}.`, `An account for ${made.label}.`)}</p>
            <p dir="ltr" className="font-mono text-left break-all select-all">{made.email}</p>
            <p dir="ltr" className="font-mono text-left break-all select-all">{made.password}</p>
            <button onClick={() => navigator.clipboard?.writeText(`${made.email}\n${made.password}`).then(() => setCopied(true)).catch(() => {})} className={btn}>{copied ? L("הועתק", "Copied") : L("העתק", "Copy")}</button>
            <p className="text-amber-300">{L("העתק עכשיו. הסיסמה מוצגת פעם אחת.", "Copy it now. The password is shown once.")}</p>
          </div>
        )}

        {!!live.length && (
          <ul>
            {live.map((a) => (
              <li key={a.id} className="border-t border-gray-800 py-2 flex items-center justify-between gap-3">
                <div className="min-w-0">
                  <p className="truncate"><bdi>{a.label}</bdi></p>
                  <p className="text-gray-500 text-xs">{a.last_login_at ? L(`נכנסו ${a.login_count} פעמים, לאחרונה ${new Date(a.last_login_at).toLocaleDateString("he-IL")}`, `Signed in ${a.login_count} times, last on ${new Date(a.last_login_at).toLocaleDateString()}`) : L("עוד לא נכנסו", "Not used yet")}</p>
                </div>
                {ask === a.id
                  ? <span className="flex gap-2 shrink-0"><button onClick={() => revoke(a.id)} disabled={busy} className="rounded-lg px-3 py-2 bg-red-900/60 hover:bg-red-900 text-red-200">{L("כן, סגור", "Yes, close")}</button><button onClick={() => setAsk(null)} className={btn}>{L("לא", "No")}</button></span>
                  : <button onClick={() => setAsk(a.id)} className={btn}>{L("סגור גישה", "Close")}</button>}
              </li>
            ))}
          </ul>
        )}
      </>)}
    </div>
  );
};

export default DemoAccountsPanel;
