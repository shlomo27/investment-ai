/**
 * Who is using the product. Real accounts only: demo and admin accounts are
 * left out on the server, so a reviewer's demo login does not read as demand.
 *
 * "Active" means the app was opened (or someone signed in) in the window. The
 * app keeps its session, so sign-ins alone would show a daily reader as gone.
 */
import React, { useEffect, useState } from "react";
import { BarChart, Bar, XAxis, YAxis, Tooltip, ResponsiveContainer } from "recharts";
import { authApi } from "../../api/client";
import { useT, useLocale } from "../../i18n/t";

type Stats = Awaited<ReturnType<typeof authApi.userStats>>;

const UserStatsPanel: React.FC = () => {
  const t = useT();
  const locale = useLocale();
  const [s, setS] = useState<Stats | null>(null);
  const [failed, setFailed] = useState(false);
  const [more, setMore] = useState(false);

  useEffect(() => {
    authApi.userStats().then(setS).catch(() => setFailed(true));
  }, []);

  if (failed) return null;
  if (!s) return <div className="bg-gray-900 rounded-2xl p-5 border border-gray-800 text-sm text-gray-500">{t("Loading...", "טוען...")}</div>;

  const pct = (n: number) => (s.total ? `${Math.round((n / s.total) * 100)}%` : "—");
  const provider = (k: string) =>
    k === "apple" ? "Apple" : k === "google" ? "Google" : k === "email" ? t("Email", "אימייל") : k;

  const Tile: React.FC<{ label: string; value: React.ReactNode; sub?: string }> = ({ label, value, sub }) => (
    <div className="bg-gray-800/60 rounded-xl p-3">
      <p className="text-[11px] text-gray-400">{label}</p>
      <p className="text-xl font-bold text-white num">{value}</p>
      {sub && <p className="text-[11px] text-gray-500 num">{sub}</p>}
    </div>
  );

  return (
    <div className="bg-gray-900 rounded-2xl p-5 border border-gray-800 space-y-4">
      <h3 className="font-bold text-base">👥 {t("Users", "משתמשים")}</h3>

      <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
        <Tile label={t("Total users", "סך הכול משתמשים")} value={s.total} />
        <Tile label={t("Paying subscribers", "מנויים בתשלום")} value={s.pro} sub={pct(s.pro)} />
        <Tile label={t("Follow at least one stock", "עוקבים אחרי מניה אחת לפחות")} value={s.following} sub={pct(s.following)} />
        <Tile label={t("Telegram linked", "חיברו טלגרם")} value={s.telegram} sub={pct(s.telegram)} />
      </div>

      <div className="grid grid-cols-2 gap-3">
        <div className="bg-gray-800/60 rounded-xl p-3">
          <p className="text-[11px] text-gray-400 mb-1">{t("New sign-ups", "הרשמות חדשות")}</p>
          <p className="text-sm text-gray-200 num">
            {t("Today {a} · week {b} · month {c}", "היום {a} · שבוע {b} · חודש {c}",
               { a: s.signups.today, b: s.signups.week, c: s.signups.month })}
          </p>
        </div>
        <div className="bg-gray-800/60 rounded-xl p-3">
          <p className="text-[11px] text-gray-400 mb-1">{t("Active (opened the app)", "פעילים (פתחו את האפליקציה)")}</p>
          <p className="text-sm text-gray-200 num">
            {t("Today {a} · week {b} · month {c}", "היום {a} · שבוע {b} · חודש {c}",
               { a: s.active.today, b: s.active.week, c: s.active.month })}
          </p>
        </div>
      </div>

      <button onClick={() => setMore(!more)} aria-expanded={more} className="rounded-lg px-4 py-2 text-sm bg-gray-800 hover:bg-gray-700">{t("Details", "פרטים")} <span aria-hidden>{more ? "▲" : "▼"}</span></button>

      {more && (<>
      <p className="text-[11px] text-gray-500">
        {t("Real accounts only: demo and admin accounts are not counted.", "חשבונות אמיתיים בלבד: חשבונות דמו ומנהל לא נספרים.")}
      </p>
      <div>
        <p className="text-[11px] text-gray-400 mb-1">{t("Sign-ups per day, last 30 days", "הרשמות ביום, 30 הימים האחרונים")}</p>
        <div dir="ltr" className="h-28">
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={s.signups_by_day.map(([d, n]) => ({ d, n }))} margin={{ top: 4, right: 4, left: 0, bottom: 0 }}>
              <XAxis dataKey="d" tick={{ fill: "#6b7280", fontSize: 9 }} minTickGap={30}
                     tickFormatter={(d) => new Date(d).toLocaleDateString(locale, { day: "numeric", month: "numeric" })} />
              <YAxis allowDecimals={false} tick={{ fill: "#6b7280", fontSize: 9 }} width={30} />
              <Tooltip contentStyle={{ background: "#111827", border: "1px solid #374151", fontSize: 12 }}
                       labelFormatter={(d) => new Date(String(d)).toLocaleDateString(locale)} />
              <Bar dataKey="n" fill="#3b82f6" isAnimationActive={false} />
            </BarChart>
          </ResponsiveContainer>
        </div>
      </div>

      <div className="grid grid-cols-2 gap-3 text-xs">
        <div>
          <p className="text-[11px] text-gray-400 mb-1">{t("How they signed up", "איך נרשמו")}</p>
          {Object.entries(s.providers).map(([k, n]) => (
            <p key={k} className="text-gray-300 num">{provider(k)}: {n}</p>
          ))}
        </div>
        <div>
          <p className="text-[11px] text-gray-400 mb-1">{t("Language", "שפה")}</p>
          {Object.entries(s.languages).map(([k, n]) => (
            <p key={k} className="text-gray-300 num">{k}: {n}</p>
          ))}
        </div>
      </div>
      </>)}
    </div>
  );
};

export default UserStatsPanel;
