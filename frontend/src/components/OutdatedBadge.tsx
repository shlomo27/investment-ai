/**
 * Marks an alert that no longer describes the present: a day old, or the
 * stock's technical reading has changed since. The server decides which.
 */
import React from "react";
import { useLocale, useT } from "../i18n/t";
import { timingLabel } from "../i18n/labels";
import { Notification } from "../types";

const OutdatedBadge: React.FC<{ notif: Notification }> = ({ notif }) => {
  const t = useT();
  const locale = useLocale();
  if (!notif.outdated) return null;
  const day = new Date(notif.sent_at).toLocaleDateString(locale, { day: "numeric", month: "numeric" });
  return (
    <span className="text-xs px-2 py-0.5 rounded bg-gray-800 text-gray-400 border border-gray-700">
      🕘 {t("Past alert from {d}, not current", "היסטורי מ־{d}, לא עדכני", { d: day })}
      {notif.signal_now ? ` · ${t("now", "כעת")}: ${timingLabel(t, notif.signal_now)}` : ""}
    </span>
  );
};

export default OutdatedBadge;
