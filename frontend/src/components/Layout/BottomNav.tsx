/**
 * Bottom tab bar — the phone's navigation.
 *
 * The sidebar collapses to a 64px icon strip below `md`, which on a 390px
 * screen spends a sixth of the width on permanent chrome and still leaves
 * the icons unlabelled. Phones navigate from the bottom: it is where the
 * thumb is, it is what every native app does, and it frees the full width
 * for content.
 *
 * Five tabs is the practical maximum before labels stop fitting, so the
 * less-used destinations live behind "More" rather than being dropped —
 * a screen with no route to it is a screen that does not exist.
 *
 * Hidden at `md` and up, where the sidebar takes over.
 */
import React, { useState } from "react";
import { useT, useDir } from "../../i18n/t";
import { NavLink, useNavigate } from "react-router-dom";
import { useAppSelector, useAppDispatch } from "../../store";
import { logoutUser } from "../../store/slices/authSlice";
import { useNewLook } from "../../services/monthly";

type Tab = { to: string; icon: string; he: string; en: string };

const TABS: Tab[] = [
  { to: "/recommendations", icon: "🤖", he: "סיגנלים", en: "Signals" },
  { to: "/watchlist", icon: "👁", he: "מעקב", en: "Watchlist" },
  { to: "/dashboard", icon: "🏠", he: "סקירה", en: "Overview" },
  // The market as a whole is worth a daily look; past results less so, and
  // five tabs is the most a phone fits, so Results moved to More.
  { to: "/market", icon: "🌡️", he: "שוק", en: "Market" },
];

/** In the place of the signals, for whoever has the stocks of the month. */
const STOCKS: Tab = { to: "/recommendations", icon: "⭐", he: "מניות", en: "Stocks" };

const MORE: Tab[] = [
  { to: "/performance", icon: "📈", he: "ביצועים", en: "Results" },
  { to: "/settings", icon: "⚙️", he: "הגדרות", en: "Settings" },
];

const BottomNav: React.FC = () => {
  const t = useT();
  const dir = useDir();
  const dispatch = useAppDispatch();
  const navigate = useNavigate();
  const { user } = useAppSelector((s) => s.auth);
  const { unreadCount } = useAppSelector((s) => s.notifications);
  const isHe = user?.preferred_language === "he";
  const isAdmin = user?.is_admin ?? false;

  const [moreOpen, setMoreOpen] = useState(false);
  const tabs = useNewLook() ? [STOCKS, ...TABS.slice(1)] : TABS;

  const more: Tab[] = isAdmin
    ? [{ to: "/fund", icon: "🎯", he: "לוח ניהול", en: "Admin" }, ...MORE]
    : MORE;

  const handleLogout = async () => {
    setMoreOpen(false);
    await dispatch(logoutUser());
    navigate("/login");
  };

  return (
    <>
      {/* ── More sheet ── */}
      {moreOpen && (
        <div
          className="md:hidden fixed inset-0 z-40 bg-black/60"
          onClick={() => setMoreOpen(false)}
        >
          <div
            dir={dir}
            className="absolute bottom-0 inset-x-0 bg-gray-900 border-t border-gray-800 rounded-t-2xl p-3"
            // Clears the home indicator, plus room for the bar itself.
            style={{ paddingBottom: "calc(env(safe-area-inset-bottom) + 5rem)" }}
            onClick={(e) => e.stopPropagation()}
          >
            <div className="w-10 h-1 bg-gray-700 rounded-full mx-auto mb-3" />
            {more.map((tab) => (
              <button
                key={tab.to}
                onClick={() => {
                  setMoreOpen(false);
                  navigate(tab.to);
                }}
                className="w-full flex items-center gap-3 px-3 py-3 rounded-xl text-gray-300 hover:bg-gray-800 text-start"
              >
                <span className="text-lg w-6 text-center">{tab.icon}</span>
                <span className="text-sm">{t(tab.en, tab.he)}</span>
              </button>
            ))}
            <div className="border-t border-gray-800 my-2" />
            <button
              onClick={handleLogout}
              className="w-full flex items-center gap-3 px-3 py-3 rounded-xl text-red-400 hover:bg-gray-800 text-start"
            >
              <span className="text-lg w-6 text-center">⏻</span>
              <span className="text-sm">{t("Log out", "יציאה")}</span>
            </button>
          </div>
        </div>
      )}

      {/* ── Tab bar ── */}
      <nav
        dir={dir}
        className="md:hidden fixed bottom-0 inset-x-0 z-50 bg-gray-900/95 backdrop-blur border-t border-gray-800 flex"
        // Without this the bar sits under the iPhone home indicator and the
        // last tab is unreachable.
        style={{ paddingBottom: "env(safe-area-inset-bottom)" }}
      >
        {tabs.map((tab) => (
          <NavLink
            key={tab.to}
            to={tab.to}
            onClick={() => setMoreOpen(false)}
            className={({ isActive }) =>
              `flex-1 flex flex-col items-center justify-center gap-0.5 py-2 min-h-[3.25rem] relative ${
                isActive ? "text-blue-400" : "text-gray-500"
              }`
            }
          >
            <span className="text-lg leading-none">{tab.icon}</span>
            <span className="text-[10px] leading-none">{t(tab.en, tab.he)}</span>
            {tab.to === "/recommendations" && unreadCount > 0 && (
              <span dir="ltr" className="absolute top-1 end-[22%] bg-red-500 text-white text-[9px] rounded-full min-w-[15px] h-[15px] px-1 flex items-center justify-center">
                {unreadCount > 99 ? "99+" : unreadCount}
              </span>
            )}
          </NavLink>
        ))}

        <button
          onClick={() => setMoreOpen((v) => !v)}
          className={`flex-1 flex flex-col items-center justify-center gap-0.5 py-2 min-h-[3.25rem] ${
            moreOpen ? "text-blue-400" : "text-gray-500"
          }`}
        >
          <span className="text-lg leading-none">☰</span>
          <span className="text-[10px] leading-none">{t("More", "עוד")}</span>
        </button>
      </nav>
    </>
  );
};

export default BottomNav;
