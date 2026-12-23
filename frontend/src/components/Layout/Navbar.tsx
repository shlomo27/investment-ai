import React from "react";
import { useT } from "../../i18n/t";
import { Link, useNavigate } from "react-router-dom";
import { useAppDispatch, useAppSelector } from "../../store";
import { logoutUser } from "../../store/slices/authSlice";

const Navbar: React.FC = () => {
  const t = useT();
  const dispatch = useAppDispatch();
  const navigate = useNavigate();
  const { user } = useAppSelector((state) => state.auth);
  const { unreadCount } = useAppSelector((state) => state.notifications);
  const isHe = user?.preferred_language === "he";

  const handleLogout = async () => {
    await dispatch(logoutUser());
    navigate("/login");
  };

  return (
    // sticky + safe-area top: on a phone the header scrolls away otherwise,
    // and under viewport-fit=cover the first row would sit beneath the notch.
    <header
      className="bg-gray-900 border-b border-gray-800 px-3 md:px-6 py-2 md:py-3 flex items-center justify-between gap-2 sticky top-0 z-30"
      style={{ paddingTop: "calc(0.5rem + env(safe-area-inset-top))" }}
    >
      <div className="flex items-center gap-4 min-w-0">
        {/* The full title took the entire top row on a phone for no
            information — the app name is already on the icon they tapped. */}
        <h2 className="font-semibold text-sm text-gray-300 truncate">
          <span className="md:hidden">Investment AI</span>
          <span className="hidden md:inline">
            {t("Investment AI Platform", "מערכת ניתוח השקעות AI")}
          </span>
        </h2>
      </div>

      <div className="flex items-center gap-2 md:gap-4 shrink-0">
        <Link
          to="/recommendations"
          className="relative p-2 text-gray-400 hover:text-white"
        >
          <svg className="w-5 h-5" fill="none" viewBox="0 0 24 24" stroke="currentColor">
            <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M15 17h5l-1.405-1.405A2.032 2.032 0 0118 14.158V11a6.002 6.002 0 00-4-5.659V5a2 2 0 10-4 0v.341C7.67 6.165 6 8.388 6 11v3.159c0 .538-.214 1.055-.595 1.436L4 17h5m6 0v1a3 3 0 11-6 0v-1m6 0H9" />
          </svg>
          {unreadCount > 0 && (
            <span dir="ltr" className="absolute -top-1 -right-1 bg-red-500 text-white text-[10px] leading-none rounded-full min-w-[1rem] h-4 px-1 flex items-center justify-center">
              {unreadCount > 99 ? "99+" : unreadCount}
            </span>
          )}
        </Link>

        {/* Avatar and logout are desktop-only: on a phone both live in the
            bottom bar's More sheet, and repeating them here costs width the
            content needs. */}
        <div className="hidden md:flex items-center gap-2">
          <div className="w-8 h-8 bg-blue-600 rounded-full flex items-center justify-center text-sm font-bold">
            {user?.full_name?.[0]?.toUpperCase()}
          </div>
          <span className="text-sm text-gray-300">{user?.full_name}</span>
        </div>

        <button
          onClick={handleLogout}
          className="hidden md:block text-gray-400 hover:text-white text-sm border border-gray-700 rounded-lg px-3 py-1.5"
        >
          {t("Logout", "יציאה")}
        </button>
      </div>
    </header>
  );
};

export default Navbar;
