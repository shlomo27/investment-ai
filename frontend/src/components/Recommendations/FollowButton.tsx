import React, { useState } from "react";
import { createPortal } from "react-dom";
import { useLanguage, useT } from "../../i18n/t";
import { watchlistApi } from "../../api/client";
import { setFollowed, useIsFollowed } from "../../services/followed";
import { useAppDispatch } from "../../store";
import { fetchCurrentUser } from "../../store/slices/authSlice";
import Paywall from "../Paywall";

/**
 * The one action offered on a stock: follow it.
 *
 * The app does not buy, sell or record trades. A "buy" or "add to portfolio"
 * button next to an analysis reads as an instruction to transact — which is
 * investment advice, and a service the app is not licensed to provide.
 * Following puts the stock on the watchlist, and from then on its trend
 * changes, stop and target reach the reader as alerts.
 */
const FollowButton: React.FC<{ symbol: string; size?: "sm" | "lg" }> = ({ symbol, size = "sm" }) => {
  const t = useT();
  const isHe = useLanguage() === "he";
  const dispatch = useAppDispatch();
  const followed = useIsFollowed(symbol);
  const [state, setState] = useState<"idle" | "busy" | "done" | "failed">("idle");
  const [limitOpen, setLimitOpen] = useState(false);

  const follow = async () => {
    setState("busy");
    try {
      await watchlistApi.addToWatchlist({
        symbol,
        exchange: symbol.endsWith(".TA") ? "TASE" : "NASDAQ",
        alert_on_technical_signal: true,
        notes: "Followed from analysis",
      });
    } catch (e: any) {
      const status = e?.response?.status;
      // Every failure used to read as success. At the free plan's limit that
      // told the reader "we'll alert you" about a stock that was never added.
      if (status === 402) {
        setState("idle");
        setLimitOpen(true);
        return;
      }
      // Already on the watchlist is success here; anything else is not.
      if (status !== 409) {
        setState("failed");
        return;
      }
    }
    setFollowed(symbol, true);
    setState("done");
  };

  if (state === "done" || followed) {
    return (
      <span className={`text-green-400 px-2 ${size === "lg" ? "text-sm" : "text-xs"}`}>
        {state === "done"
          ? t("✓ Following — we'll alert you", "✓ במעקב — נעדכן אותך בהתראות")
          : `✓ ${t("Following", "במעקב")}`}
      </span>
    );
  }
  return (
    <>
      <button
        onClick={follow}
        disabled={state === "busy"}
        title={t("Get alerts on this stock's stop, target, news and earnings", "קבל התראות על סטופ, יעד, חדשות ודוחות של המניה הזו")}
        className={
          size === "lg"
            ? "w-full bg-blue-600 hover:bg-blue-700 disabled:opacity-60 text-white rounded-xl py-3 font-medium"
            : "bg-blue-600 hover:bg-blue-700 disabled:opacity-60 text-white rounded-lg px-4 py-1.5 text-sm font-medium"
        }
      >
        {state === "busy" ? "..."
          : state === "failed" ? t("Not added — try again", "לא נוספה — נסה שוב")
          : `👁 ${t("Follow", "עקוב")}`}
      </button>
      {limitOpen && createPortal(
        <Paywall
          isHe={isHe}
          reason="watchlist"
          onClose={() => setLimitOpen(false)}
          onUpgraded={() => { setLimitOpen(false); dispatch(fetchCurrentUser()); }}
        />,
        document.body
      )}
    </>
  );
};

export default FollowButton;
