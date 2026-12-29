import React, { useEffect, useState } from "react";
import { useT, useDir , useLocale} from "../i18n/t";
import type { TFunction } from "../i18n/t";
import { Link, useLocation } from "react-router-dom";
import { useAppDispatch, useAppSelector } from "../store";
import {
  fetchInbox,
  fetchRecommendations,
  markNotificationRead,
  acknowledgeRecommendation,
  removeNotification,
  removeReadNotifications,
} from "../store/slices/notificationsSlice";
import { fetchPortfolioSummary } from "../store/slices/portfolioSlice";
import { marketApi, recommendationsApi, watchlistApi } from "../api/client";
import { Recommendation, RecommendationType, TechnicalAnalysis, WatchlistItem } from "../types";
import RecommendationCard from "../components/Recommendations/RecommendationCard";
import SortMenu, { SortOption } from "../components/SortMenu";
import { recTypeLabel, timingLabel } from "../i18n/labels";
import OutdatedBadge from "../components/OutdatedBadge";
import MonthlyStocks from "../components/Stocks/MonthlyStocks";
import { useNewLook } from "../services/monthly";

type DirectionFilter = "ALL" | "LONG" | "ENTRY" | "TECH_BUY";

const recBadgeClass = (type: string) => {
  if (type === "STRONG_BUY") return "bg-green-500/20 text-green-300 border border-green-600/40";
  if (type === "BUY") return "bg-green-900/30 text-green-400 border border-green-700/40";
  if (type === "STRONG_SELL") return "bg-red-500/20 text-red-300 border border-red-600/40";
  if (type === "SELL") return "bg-red-900/30 text-red-400 border border-red-700/40";
  return "bg-gray-800 text-gray-400 border border-gray-700";
};

const isLong = (type: RecommendationType) =>
  type === RecommendationType.BUY || type === RecommendationType.STRONG_BUY;

const isShort = (type: RecommendationType) =>
  type === RecommendationType.SELL || type === RecommendationType.STRONG_SELL;


// ─── Sorting ─────────────────────────────────────────────────────────────────

type SortKey =
  | "rr"
  | "confidence"
  | "upside"
  | "risk_low"
  | "risk_high"
  | "newest"
  | "symbol";

/**
 * The price both sorts measure from: today's, as the card does. Measuring
 * from the price at recommendation ranked META by the 26% it had to go when
 * it was recommended, after it had already reached its target — the sort and
 * the card it was sorting disagreed about the same number.
 */
const basePriceOf = (r: Recommendation): number | null =>
  typeof r.current_price === "number" ? r.current_price : r.current_price_at_recommendation ?? null;

/** Potential gain divided by potential loss. -1 when it cannot be computed,
 *  or once the price is past the target or the stop. */
const riskRewardOf = (r: Recommendation): number => {
  const entry = basePriceOf(r);
  if (!entry || !r.target_price || !r.stop_loss) return -1;
  const short = isShort(r.recommendation_type);
  const reward = short ? entry - r.target_price : r.target_price - entry;
  const risk = short ? r.stop_loss - entry : entry - r.stop_loss;
  return reward > 0 && risk > 0 ? reward / risk : -1;
};

/** Distance to the target from today's price, in percent, in the
 *  recommendation's direction. Negative once the target is passed. */
const upsideOf = (r: Recommendation): number => {
  const entry = basePriceOf(r);
  if (!entry || !r.target_price) return -Infinity;
  const pct = ((r.target_price - entry) / entry) * 100;
  return isShort(r.recommendation_type) ? -pct : pct;
};

/**
 * Comparators, one per sort key.
 *
 * Beta is missing on some stocks, and a missing value must never be treated
 * as zero: zero is the *calmest* possible reading, so an unmeasured stock
 * would be ranked as the safest thing in the list. Unknown volatility sorts
 * LAST in both directions instead — it is not a low risk, it is an unknown
 * one, and the card already says so.
 */
/**
 * How ready a recommendation is to act on now, for the "enter now" filter.
 *   2  both analyses agree: a BUY at 60%+ confidence whose technical signal
 *      is BUY and whose stop has not broken — the card's "good entry" badge
 *   1  technical positive, but the recommendation is a weak buy (< 60%)
 *   0  everything else
 * Mirrors the card's badges, so the filter shows exactly the cards that say
 * "good entry".
 *
 * A filter, not a sort. It was a sort first, and a sort keeps every card: a
 * reader who chose "enter now" and scrolled reached AMZN at WAIT and fairly
 * asked why it was there. The question is "which ones", so the answer is a
 * list of only those, with its count on the button.
 */
const entryRankOf = (r: Recommendation): number => {
  if (!isLong(r.recommendation_type) || r.level_hit || r.archived) return 0;
  // Past the target on the live price: the move is over, not an entry.
  if (typeof r.current_price === "number" && r.target_price && r.current_price >= r.target_price) return 0;
  const sig = (r.technical_analysis?.timing_signal || "").toUpperCase();
  if (sig !== "BUY_NOW" && sig !== "STRONG_BUY") return 0;
  return r.confidence_score >= 60 ? 2 : 1;
};

const SORTERS: Record<SortKey, (a: Recommendation, b: Recommendation) => number> = {
  // Confidence breaks ties: with a spread this narrow it is a tiebreaker,
  // not a ranking.
  rr: (a, b) => riskRewardOf(b) - riskRewardOf(a) || b.confidence_score - a.confidence_score,
  confidence: (a, b) => b.confidence_score - a.confidence_score,
  upside: (a, b) => upsideOf(b) - upsideOf(a),
  risk_low: (a, b) => {
    const x = a.beta ?? Infinity;
    const y = b.beta ?? Infinity;
    return x - y || b.confidence_score - a.confidence_score;
  },
  risk_high: (a, b) => {
    const x = a.beta ?? -Infinity;
    const y = b.beta ?? -Infinity;
    return y - x || b.confidence_score - a.confidence_score;
  },
  newest: (a, b) => new Date(b.created_at).getTime() - new Date(a.created_at).getTime(),
  symbol: (a, b) => a.symbol.localeCompare(b.symbol),
};

const sortOptions = (t: TFunction): SortOption<SortKey>[] => [
  { key: "rr", label: t("Risk / reward", "סיכוי מול סיכון"),
    hint: t("Potential gain divided by potential loss", "הרווח הפוטנציאלי חלקי ההפסד הפוטנציאלי") },
  { key: "confidence", label: t("Confidence", "רמת ביטחון"),
    hint: t("How sure the analysis is", "כמה המערכת בטוחה בניתוח") },
  { key: "upside", label: t("Expected return", "תשואה צפויה"),
    hint: t("Distance to the target price, in percent", "המרחק למחיר היעד, באחוזים") },
  { key: "risk_low", label: t("Risk — lowest first", "סיכון — נמוך קודם"),
    hint: t("By volatility (beta). Unmeasured last", "לפי תנודתיות (בטא). ללא נתון — בסוף") },
  { key: "risk_high", label: t("Risk — highest first", "סיכון — גבוה קודם"),
    hint: t("Most volatile at the top", "המניות התנודתיות ביותר בראש") },
  { key: "newest", label: t("Newest", "הכי חדש"),
    hint: t("By when the analysis was made", "לפי מועד הניתוח") },
  { key: "symbol", label: t("By symbol", "לפי סימול"),
    hint: t("Alphabetical", "סדר אלפביתי") },
];

/** Sorts by figures an archive card does not show. */
const HIDDEN_SORTS: SortKey[] = ["rr", "upside", "confidence"];

const SORT_SHORT: Record<SortKey, { he: string; en: string }> = {
  rr: { he: "סיכוי/סיכון", en: "R/R" },
  confidence: { he: "ביטחון", en: "Conf" },
  upside: { he: "תשואה", en: "Upside" },
  risk_low: { he: "סיכון נמוך", en: "Low risk" },
  risk_high: { he: "סיכון גבוה", en: "High risk" },
  newest: { he: "חדש", en: "New" },
  symbol: { he: "סימול", en: "Symbol" },
};

const Recommendations: React.FC = () => {
  const t = useT();
  const locale = useLocale();
  const dir = useDir();
  const dispatch = useAppDispatch();
  const { user } = useAppSelector((s) => s.auth);
  const { notifications, recommendations, isLoading, recsLoaded, hasMoreInbox } = useAppSelector(
    (s) => s.notifications
  );
  const { summary: portfolioSummary } = useAppSelector((s) => s.portfolio);
  const isHe = user?.preferred_language === "he";

  const sigWord = (sig?: string) => (sig ? timingLabel(t, sig) : "");

  const [watch, setWatch] = useState<WatchlistItem[] | null>(null);
  useEffect(() => {
    watchlistApi.getWatchlist().then(setWatch).catch(() => setWatch([]));
  }, []);

  // While new AI analyses are paused the feed holds only older ones; say so
  // at the top rather than leave it looking frozen.
  const [analysesPaused, setAnalysesPaused] = useState(false);
  useEffect(() => {
    marketApi.getAnalysesStatus().then((s) => setAnalysesPaused(!!s.paused)).catch(() => {});
  }, []);

  // Signals first: the recommendations are the product, the inbox is a log
  // of what already happened. Landing on the log made a client read
  // history before seeing what is being recommended right now.
  // Whoever has the stocks of the month gets them in the place of the signals;
  // the old analyses and the scan log stay for the admin.
  const newLook = useNewLook();
  const old = !newLook || !!user?.is_admin;
  const [chosenView, setView] = useState<"list" | "inbox" | "signals" | "scanlog" | null>(null);
  const view = chosenView ?? (newLook ? "list" : "signals");
  // The bell and the links to the inbox open it, however often they are tapped.
  const { search, key: visit } = useLocation();
  useEffect(() => { if (new URLSearchParams(search).get("view") === "inbox") setView("inbox"); }, [search, visit]);
  const [scanLog, setScanLog] = useState<Awaited<ReturnType<typeof recommendationsApi.getScanActivity>> | null>(null);
  const [scanLogLoading, setScanLogLoading] = useState(false);
  const [expandedLog, setExpandedLog] = useState<number | null>(null);
  // Reasons are written in English and translated when opened.
  const [reasons, setReasons] = useState<Record<string, string>>({});
  const openReason = (id: number) => {
    setExpandedLog(expandedLog === id ? null : id);
    const key = `${locale}:${id}`;
    if (expandedLog === id || reasons[key]) return;
    recommendationsApi.getScanReason(id)
      .then((text) => setReasons((old) => ({ ...old, [key]: text })))
      .catch(() => setReasons((old) => ({ ...old, [key]: scanLog?.items.find((i) => i.id === id)?.reason || "" })));
  };
  const [expandedNotif, setExpandedNotif] = useState<number | null>(null);

  useEffect(() => {
    if (view !== "scanlog") return;
    // Refetch on every tab open (and repoll while open) — during an active
    // quarterly batch new rows land every few minutes and a cached snapshot
    // made the log look stuck.
    let cancelled = false;
    const load = (showSpinner: boolean) => {
      if (showSpinner) setScanLogLoading(true);
      recommendationsApi.getScanActivity(7)
        .then((d) => { if (!cancelled) setScanLog(d); })
        .catch(() => {})
        .finally(() => { if (showSpinner && !cancelled) setScanLogLoading(false); });
    };
    load(!scanLog);
    const timer = window.setInterval(() => load(false), 60_000);
    return () => { cancelled = true; window.clearInterval(timer); };
  }, [view]);
  // A recommendation excluded by the user's own display preferences simply
  // vanished from the feed — approved in the scan log, absent here, with no
  // way to tell a preference from a fault. Count them so the gap is visible.
  const [hiddenCount, setHiddenCount] = useState<{
    hidden_total: number;
    hidden_volatile: number;
  } | null>(null);

  useEffect(() => {
    if (view !== "signals") return;
    let cancelled = false;
    recommendationsApi
      .getHiddenCount()
      .then((d) => { if (!cancelled) setHiddenCount(d); })
      .catch(() => {});
    return () => { cancelled = true; };
  }, [view]);

  const [dirFilter, setDirFilter] = useState<DirectionFilter>("ALL");
  const [symbolQuery, setSymbolQuery] = useState("");
  // Default to risk/reward, not confidence. Measured over a week of live
  // signals the confidence score spans 11 points with a standard deviation of
  // 3 — it cannot rank anything, so sorting by it was close to arbitrary.
  // Risk/reward is arithmetic on the committee's own target and stop.
  const [sortBy, setSortBy] = useState<SortKey>("rr");
  const [techMap, setTechMap] = useState<Record<number, TechnicalAnalysis>>({});
  const [loadingTech, setLoadingTech] = useState<Record<number, boolean>>({});
  const [inboxType, setInboxType] = useState("");
  const [loadingMore, setLoadingMore] = useState(false);

  const applyInboxFilter = (value: string) => {
    setInboxType(value);
    dispatch(fetchInbox({ unreadOnly: false, offset: 0, notificationType: value || undefined }));
  };

  const handleLoadMore = async () => {
    setLoadingMore(true);
    await dispatch(fetchInbox({
      unreadOnly: false,
      offset: notifications.length,
      notificationType: inboxType || undefined,
    }));
    setLoadingMore(false);
  };

  const handleDeleteNotification = async (id: number) => {
    try {
      await recommendationsApi.deleteNotification(id);
      dispatch(removeNotification(id));
    } catch {}
  };

  const handleClearRead = async () => {
    const readCount = notifications.filter((n) => n.is_read).length;
    if (readCount === 0) return;
    if (!window.confirm(
      t("Delete {n} already-read messages? Unopened ones will stay.",
        "למחוק {n} הודעות שכבר נקראו? הודעות שלא נפתחו יישארו.", { n: readCount })
    )) return;
    try {
      await recommendationsApi.clearReadNotifications();
      dispatch(removeReadNotifications());
    } catch {}
  };

  useEffect(() => {
    dispatch(fetchInbox({ unreadOnly: false }));
    dispatch(fetchRecommendations({}));
    dispatch(fetchPortfolioSummary()); // needed for suggested investment amounts
  }, [dispatch]);

  const handleReadNotification = (id: number) => {
    dispatch(markNotificationRead(id));
  };

  const handleAcknowledge = (recId: number) => {
    dispatch(acknowledgeRecommendation(recId));
  };

  const handleRequestTechnical = async (recId: number) => {
    setLoadingTech((prev) => ({ ...prev, [recId]: true }));
    try {
      const result = await recommendationsApi.requestTechnicalAnalysis(recId);
      setTechMap((prev) => ({ ...prev, [recId]: result.technical_analysis }));
    } catch {
      // silently fail — tech analysis is optional
    } finally {
      setLoadingTech((prev) => ({ ...prev, [recId]: false }));
    }
  };

  // Generic position-size guidance from the committee's allocation tier —
  // deliberately NOT a personalized money amount (advisory-only product:
  // percent guidance is the same for every user).
  const getSuggestedPct = (rec: Recommendation): number => {
    const alloc = (rec.fundamental_analysis as any)?.allocation_recommendation;
    return alloc === "HIGH" ? 15 : alloc === "MEDIUM" ? 10 : 5;
  };


  // Sort all recommendations by confidence DESC.
  //
  // There used to be a "top 20 BUY / top 10 SELL" slice here. It was the last
  // place the feed was truncated: an approved stock could sit at rank 21, be
  // announced by an alert, appear in the scan log, and still be absent from
  // this list with nothing to explain it. Every live recommendation is shown;
  // the search box below is how you get to a specific one.
  const sorted = [...recommendations].sort((a, b) => b.confidence_score - a.confidence_score);

  // Current calls only: listing an archive card under LONG would say what
  // the card itself hides, beside a technical signal that may say sell.
  const topBuys = sorted.filter((r) => isLong(r.recommendation_type) && !r.archived);
  const topPicks = sorted.filter((r) => isLong(r.recommendation_type) || isShort(r.recommendation_type));

  const entryNow = topBuys.filter((r) => entryRankOf(r) === 2);
  // Every stock whose technical signal says buy, whatever its fundamental
  // call or confidence. Most of the universe sits at WAIT at any moment, and
  // finding the few buys meant scrolling through dozens of cards: sorting by
  // confidence orders by the fundamental call, not the timing.
  const techBuy = topPicks.filter((r) => {
    const sig = (r.technical_analysis?.timing_signal || "").toUpperCase();
    return sig === "BUY_NOW" || sig === "STRONG_BUY";
  });
  // And the stocks the reader follows that have no recommendation: NVDA had
  // a technical buy and a Telegram alert saying so, and was missing here
  // because this list was drawn from recommendations alone.
  const recSymbols = new Set(recommendations.map((r) => r.symbol));
  const watchTechBuy = (watch ?? []).filter((w) => {
    const sig = String(w.technical_signal || w.last_technical_analysis?.timing_signal || "").toUpperCase();
    return !recSymbols.has(w.symbol) && (sig === "BUY_NOW" || sig === "STRONG_BUY");
  });
  const _byDir =
    dirFilter === "LONG" ? topBuys :
    dirFilter === "ENTRY" ? entryNow :
    dirFilter === "TECH_BUY" ? techBuy :
    topPicks;
  const _q = symbolQuery.trim().toUpperCase();
  const _filtered = _q
    ? _byDir.filter(
        (r) =>
          r.symbol.toUpperCase().includes(_q) ||
          (r.asset_name || "").toUpperCase().includes(_q)
      )
    : _byDir;
  // One lookup rather than a chain of ternaries: adding a sort is adding a
  // row to SORTERS, and no ordering can silently fall through to "unsorted".
  // Archived cards (no target or stop shown) go after the current ones,
  // whatever the sort.
  // Archive cards hide their target and confidence, so a list of nothing else
  // is not offered a sort by them; it is in order of date.
  const archiveOnly = _filtered.length > 0 && _filtered.every((r) => r.archived);
  const shownSort: SortKey = archiveOnly && HIDDEN_SORTS.includes(sortBy) ? "newest" : sortBy;
  const filteredRecs = [..._filtered].sort(
    (a, b) => Number(!!a.archived) - Number(!!b.archived)
      // Sorting the archive by upside, risk/reward or confidence would rank it
      // by the very numbers its cards hide.
      || (a.archived && HIDDEN_SORTS.includes(sortBy)
        ? SORTERS.symbol(a, b)
        : SORTERS[sortBy](a, b)));

  // The server's count, not this page's: only the first page of the inbox is
  // loaded, so counting it capped the badge at the page size ("50").
  const unreadCount = useAppSelector((st) => st.notifications.unreadCount);
  const longCount = topBuys.length;

  const getTriggerBadge = (triggerType?: string) => {
    if (triggerType === "PRICE_ALERT") return { label: t("Price", "מחיר"), cls: "bg-orange-900/40 text-orange-300" };
    if (triggerType === "NEWS_ALERT") return { label: t("News", "חדשות"), cls: "bg-purple-900/40 text-purple-300" };
    if (triggerType === "EARNINGS") return { label: t("Earnings", "דוח"), cls: "bg-blue-900/40 text-blue-300" };
    if (triggerType === "MONTHLY_LIST") return { label: t("Stocks of the month", "מניות החודש"), cls: "bg-blue-900/40 text-blue-300" };
    if (triggerType === "MORNING_BRIEF") return { label: t("Morning update", "עדכון בוקר"), cls: "bg-amber-900/40 text-amber-300" };
    return null;
  };

  return (
    <div dir={dir} className="space-y-5">
      <div className="flex items-center justify-between">
        <h1 className="text-2xl font-bold">{newLook ? t("Stocks of the month", "מניות החודש") : t("AI analyses & signals", "ניתוחי AI וסיגנלים")}</h1>
        {user?.is_admin && (
          <Link to="/fund" className="text-xs text-gray-400 hover:text-gray-200">
            {t("Dashboard →", "לוח ניהול ←")}
          </Link>
        )}
      </div>

      {/* Main Tabs */}
      <div className="flex bg-gray-900 rounded-xl p-1 w-fit max-w-full tab-strip">
        {newLook && (
          <button
            onClick={() => setView("list")}
            className={`shrink-0 whitespace-nowrap px-3 md:px-5 py-2 rounded-lg text-sm font-medium transition-colors ${view === "list" ? "bg-blue-600 text-white" : "text-gray-400 hover:text-white"}`}
          >
            {t("The list", "הרשימה")}
          </button>
        )}
        {!newLook && (
          <button
            onClick={() => setView("signals")}
            className={`shrink-0 whitespace-nowrap px-3 md:px-5 py-2 rounded-lg text-sm font-medium transition-colors ${view === "signals" ? "bg-blue-600 text-white" : "text-gray-400 hover:text-white"}`}
          >
            {t("AI Signals", "סיגנלים AI")}
            {topPicks.length > 0 && (
              <span className="ml-2 bg-gray-700 text-gray-300 text-xs rounded-full px-1.5 py-0.5">
                {topPicks.length}
              </span>
            )}
          </button>
        )}
        <button
          onClick={() => setView("inbox")}
          className={`shrink-0 whitespace-nowrap px-3 md:px-5 py-2 rounded-lg text-sm font-medium transition-colors ${view === "inbox" ? "bg-blue-600 text-white" : "text-gray-400 hover:text-white"}`}
        >
          {t("Inbox", "תיבת דואר")}
          {unreadCount > 0 && (
            <span className="ms-2 bg-red-500 text-white text-xs rounded-full px-1.5 py-0.5">{unreadCount}</span>
          )}
        </button>
        {newLook && old && (
          <button
            onClick={() => setView("signals")}
            className={`shrink-0 whitespace-nowrap px-3 md:px-5 py-2 rounded-lg text-sm font-medium transition-colors ${view === "signals" ? "bg-blue-600 text-white" : "text-gray-400 hover:text-white"}`}
          >
            {t("AI Signals", "סיגנלים AI")}
            {topPicks.length > 0 && (
              <span className="ml-2 bg-gray-700 text-gray-300 text-xs rounded-full px-1.5 py-0.5">
                {topPicks.length}
              </span>
            )}
          </button>
        )}
        {old && (
          <button
            onClick={() => setView("scanlog")}
            className={`shrink-0 whitespace-nowrap px-3 md:px-5 py-2 rounded-lg text-sm font-medium transition-colors ${view === "scanlog" ? "bg-blue-600 text-white" : "text-gray-400 hover:text-white"}`}
          >
            {t("Scan Log", "יומן סריקות")}
          </button>
        )}
      </div>

      {view === "list" && <MonthlyStocks />}

      {view !== "list" && (isLoading || (view === "signals" && !recsLoaded)) && (
        <div className="space-y-3">
          {[1, 2, 3].map((i) => (
            <div key={i} className="h-24 bg-gray-900 rounded-2xl animate-pulse" />
          ))}
        </div>
      )}

      {/* ── Scan Log ── */}
      {view === "scanlog" && !isLoading && (
        <div className="space-y-4">
          <p className="text-sm text-gray-400">
            {t("Every analysis the system ran in the last 7 days — including stocks that were reviewed and rejected, with the committee's reasoning.", "כל ניתוח שהמערכת הריצה ב-7 הימים האחרונים — כולל מניות שנבדקו ונדחו והנימוק של ועדת ההשקעות.")}
          </p>

          {scanLogLoading && (
            <div className="h-24 bg-gray-900 rounded-2xl animate-pulse" />
          )}

          {!scanLogLoading && scanLog && (
            <>
              <div className="grid grid-cols-2 md:grid-cols-6 gap-3">
                {[
                  { key: "approved_buy", he: "חיובי", en: "Positive", cls: "text-green-400 border-green-900/50" },
                  { key: "approved_sell", he: "שלילי", en: "Negative", cls: "text-red-400 border-red-900/50" },
                  { key: "hold", he: "ניטרלי", en: "Neutral", cls: "text-yellow-400 border-yellow-900/50" },
                  { key: "rejected", he: "נדחו", en: "Rejected", cls: "text-gray-300 border-gray-700" },
                  // Counted apart from rejections: these stocks were never
                  // judged, and folding them in made an outage read as a
                  // verdict on the company.
                  { key: "not_analyzed", he: "לא נותחו", en: "Not analysed", cls: "text-orange-400 border-orange-900/50" },
                  { key: "superseded", he: "הוחלפו", en: "Superseded", cls: "text-gray-500 border-gray-800" },
                ].map((c) => (
                  <div key={c.key} className={`bg-gray-900 border rounded-xl p-3 text-center ${c.cls}`}>
                    <p className="text-2xl font-bold">{scanLog.counts[c.key] || 0}</p>
                    <p className="text-xs mt-1">{isHe ? c.he : c.en}</p>
                  </div>
                ))}
              </div>

              {scanLog.shown < scanLog.total && (
                <p className="text-xs text-gray-500">
                  {t("Showing {shown} of {total} entries in the period. The totals above cover all of them.",
                      "מוצגות {shown} מתוך {total} הרשומות בתקופה. הסיכומים למעלה מכסים את כולן.",
                      { shown: scanLog.shown, total: scanLog.total })}
                </p>
              )}

              {/* Does the confidence score actually separate anything? It is
                  shown on every card and alert and the feed is sorted by it,
                  so a narrow spread means the ranking is close to arbitrary. */}
              {scanLog.confidence_stats && scanLog.confidence_stats.count >= 5 && (
                <div className="bg-gray-900 rounded-xl border border-gray-800 p-3 text-xs">
                  <div className="flex items-center gap-3 flex-wrap text-gray-400">
                    <span className="text-gray-300">
                      {t("Confidence spread", "פיזור הביטחון")}
                    </span>
                    <span dir="ltr">
                      {scanLog.confidence_stats.min}%–{scanLog.confidence_stats.max}%
                    </span>
                    <span>
                      {t("median", "חציון")} {scanLog.confidence_stats.median}%
                    </span>
                    <span>
                      {t("stdev", "סטיית תקן")} {scanLog.confidence_stats.stdev}
                    </span>
                    <span className="text-gray-600">
                      ({scanLog.confidence_stats.count} {t("analyses", "ניתוחים")})
                    </span>
                  </div>
                  {scanLog.confidence_stats.spread < 20 && (
                    <p className="text-yellow-500/80 mt-2">
                      {t("Every analysis falls within {spread} points — the score barely separates them, so sorting by confidence is close to arbitrary.",
                          "כל הניתוחים נופלים בטווח של {spread} נקודות — הציון כמעט לא מבדיל ביניהם, והמיון לפי ביטחון כמעט שרירותי.",
                          { spread: scanLog.confidence_stats.spread })}
                    </p>
                  )}
                </div>
              )}

              {scanLog.items.length === 0 ? (
                <div className="bg-gray-900 rounded-2xl p-12 border border-gray-800 text-center text-gray-500">
                  <p className="text-4xl mb-3">🔍</p>
                  <p>{t("No analyses in this period", "לא רצו ניתוחים בתקופה זו")}</p>
                </div>
              ) : (
                <div className="space-y-2">
                  {scanLog.items.map((item) => {
                    const badge =
                      item.bucket === "approved_buy" ? { txt: t("Positive", "חיובי"), cls: "bg-green-900/40 text-green-300" } :
                      item.bucket === "approved_sell" ? { txt: t("Negative", "שלילי"), cls: "bg-red-900/40 text-red-300" } :
                      item.bucket === "hold" ? { txt: t("Neutral", "ניטרלי"), cls: "bg-yellow-900/30 text-yellow-300" } :
                      item.bucket === "superseded" ? { txt: t("Superseded", "הוחלפה"), cls: "bg-gray-800 text-gray-500" } :
                      item.bucket === "not_analyzed" ? { txt: t("Not analysed", "לא נותחה"), cls: "bg-orange-950/60 text-orange-300 border border-orange-800/50" } :
                      { txt: t("Rejected", "נדחתה"), cls: "bg-gray-800 text-gray-400 border border-gray-700" };
                    const canOpenReport = item.bucket !== "rejected" && item.bucket !== "not_analyzed";
                    return (
                      <div key={item.id} className="bg-gray-900 rounded-xl border border-gray-800 px-4 py-3">
                        <div className="flex items-center gap-3">
                          <span className="font-mono font-bold text-sm w-16">{item.symbol}</span>
                          <span className={`text-xs rounded-full px-2 py-0.5 ${badge.cls}`}>{badge.txt}</span>
                          <span className="text-xs text-gray-500">
                            {item.confidence_score ? `${Math.round(item.confidence_score)}%` : ""}
                          </span>
                          <div className="flex-1" />
                          <span className="text-xs text-gray-600">
                            {item.created_at ? new Date(item.created_at).toLocaleDateString(locale) : ""}
                          </span>
                          {item.reason && (
                            <button
                              onClick={() => openReason(item.id)}
                              className="text-xs text-gray-400 hover:text-white border border-gray-700 rounded-lg px-2 py-1"
                            >
                              {expandedLog === item.id ? (t("Hide", "הסתר")) : (t("Why", "נימוק"))}
                            </button>
                          )}
                          {canOpenReport && (
                            <Link
                              to={`/research/${item.id}`}
                              className="text-xs text-yellow-400 hover:text-yellow-300 border border-yellow-800/50 rounded-lg px-2 py-1"
                            >
                              {t("Report", "דוח")}
                            </Link>
                          )}
                        </div>
                        {expandedLog === item.id && item.reason && (
                          <p dir="auto" className="text-xs text-gray-400 mt-2 pt-2 border-t border-gray-800 leading-relaxed">
                            {reasons[`${locale}:${item.id}`] ?? t("Loading...", "טוען...")}
                          </p>
                        )}
                      </div>
                    );
                  })}
                </div>
              )}
            </>
          )}
        </div>
      )}

      {/* ── Inbox ── */}
      {view === "inbox" && !isLoading && (
        <div className="space-y-3">
          {/* Filter + bulk clear. Without these an inbox is write-only: after a
              few weeks away the newest page buries everything else. */}
          <div className="flex items-center gap-2 flex-wrap">
            {([
              ["", t("All", "הכל")],
              ["RECOMMENDATION", t("Analyses", "ניתוחים")],
              ["ALERT", t("Alerts", "התראות")],
              ["SYSTEM", t("System", "מערכת")],
            ] as [string, string][]).map(([value, label]) => (
              <button
                key={value || "all"}
                onClick={() => applyInboxFilter(value)}
                className={`text-xs px-3 py-1.5 rounded-lg ${
                  inboxType === value
                    ? "bg-blue-600 text-white"
                    : "bg-gray-800 text-gray-400 hover:text-white"
                }`}
              >
                {label}
              </button>
            ))}
            <button
              onClick={handleClearRead}
              className="text-xs px-3 py-1.5 rounded-lg bg-gray-800 text-gray-400 hover:text-red-300 ms-auto"
              title={t("Deletes only messages already read — unopened ones stay", "מוחק רק הודעות שכבר נקראו — הודעות שלא נפתחו נשארות")}
            >
              🗑 {t("Clear read", "נקה שנקראו")}
            </button>
          </div>

          {notifications.length === 0 ? (
            <div className="bg-gray-900 rounded-2xl p-12 border border-gray-800 text-center text-gray-500">
              <p className="text-4xl mb-3">📬</p>
              <p>{t("Inbox is empty", "תיבת הדואר ריקה")}</p>
            </div>
          ) : (
            notifications.map((notif) => {
              const trigger = getTriggerBadge(notif.internal_detail?.trigger_type);
              const sym = notif.internal_detail?.symbol;
              const recType = notif.internal_detail?.recommendation_type as string | undefined;
              const recId = notif.recommendation_id;

              return (
                <div
                  key={notif.id}
                  onClick={() => {
                    handleReadNotification(notif.id);
                    setExpandedNotif((prev) => (prev === notif.id ? null : notif.id));
                  }}
                  className={`bg-gray-900 rounded-2xl p-5 border cursor-pointer transition-colors ${
                    !notif.is_read ? "border-blue-700/50 hover:border-blue-600" : "border-gray-800 hover:border-gray-700"
                  }`}
                >
                  <div className="flex items-start justify-between gap-4">
                    <div className="flex-1 min-w-0">
                      <div className="flex items-center gap-2 flex-wrap mb-2">
                        {!notif.is_read && (
                          <span className="w-2 h-2 bg-blue-400 rounded-full flex-shrink-0" />
                        )}
                        {trigger && (
                          <span className={`text-xs px-1.5 py-0.5 rounded ${trigger.cls}`}>
                            {trigger.label}
                          </span>
                        )}
                        {sym && (
                          <span className="font-mono font-bold text-white">{sym}</span>
                        )}
                        {recType && (
                          <span className={`text-xs px-2 py-0.5 rounded border ${recBadgeClass(recType)}`}>
                            {recTypeLabel(t, recType)}
                          </span>
                        )}
                        <OutdatedBadge notif={notif} />
                      </div>
                      <p className={`text-sm text-gray-300 ${expandedNotif === notif.id ? "whitespace-pre-line" : "truncate"}`}>
                        {notif.title || notif.external_message}
                      </p>
                      {notif.internal_detail?.confidence_score && (
                        <p className="text-xs text-gray-500 mt-1">
                          {t("Confidence:", "ביטחון:")}{" "}
                          {notif.internal_detail.confidence_score.toFixed(0)}%
                        </p>
                      )}
                      {expandedNotif === notif.id && notif.internal_detail && (
                        <div className="mt-3 pt-3 border-t border-gray-800 space-y-2 text-xs text-gray-400">
                          {/* What to do, before the raw facts. The alert used to
                              state a label — "negative news, monitor" — and stop
                              there, leaving a holder unable to tell whether they
                              were being told to sell. A holder and someone
                              considering entry need different answers, so both
                              are spelled out. */}
                          {(notif.internal_detail.guidance_for_me || notif.internal_detail.guidance) && (
                            <div className="rounded-lg bg-gray-800/60 border border-gray-700 p-2 space-y-1">
                              {notif.internal_detail.guidance_for_me ? (
                                <p className="text-gray-300">
                                  <span className="text-gray-500 font-medium">
                                    {notif.internal_detail.i_hold
                                      ? (t("You hold this stock: ", "אתה מחזיק את המניה: "))
                                      : (t("You follow this stock: ", "אתה עוקב אחרי המניה: "))}
                                  </span>
                                  {notif.internal_detail.guidance_for_me}
                                </p>
                              ) : (
                                <>
                                  {/* Alerts sent before per-recipient guidance existed. */}
                                  <p className="text-gray-300">
                                    <span className="text-gray-500 font-medium">{t("If you hold: ", "אם אתה מחזיק: ")}</span>
                                    {notif.internal_detail.guidance.holder}
                                  </p>
                                  <p className="text-gray-300">
                                    <span className="text-gray-500 font-medium">{t("If you only follow: ", "אם אתה עוקב בלבד: ")}</span>
                                    {notif.internal_detail.guidance.watcher}
                                  </p>
                                </>
                              )}
                            </div>
                          )}
                          {notif.internal_detail.news_summary && (
                            <p>
                              <span className="text-gray-500 font-medium">{t("News summary: ", "סיכום החדשות: ")}</span>
                              {notif.internal_detail.news_summary}
                            </p>
                          )}
                          {(notif.internal_detail.signal || notif.internal_detail.ta_signal) && (
                            <p>
                              <span className="text-gray-500 font-medium">{t("Technical: ", "מצב טכני: ")}</span>
                              {sigWord(notif.internal_detail.signal || notif.internal_detail.ta_signal)}
                              {notif.internal_detail.previous_signal ? ` (${t("prev", "קודם")}: ${sigWord(notif.internal_detail.previous_signal)})` : ""}
                              {(notif.internal_detail.technical_score ?? notif.internal_detail.ta_score) != null
                                ? ` · ${t("score", "ציון")} ${Math.round(notif.internal_detail.technical_score ?? notif.internal_detail.ta_score)}/100`
                                : ""}
                              {notif.internal_detail.current_price ? ` · $${Number(notif.internal_detail.current_price).toFixed(2)}` : ""}
                            </p>
                          )}
                          {/* Size the insider activity. "An executive sold
                              shares" is not something a holder can weigh; the
                              share count, the price and what fraction of the
                              position it was are what make it a fact rather
                              than a mood. */}
                          {notif.internal_detail.insider?.filings > 0 && (
                            <div>
                              <p>
                                <span className="text-gray-500 font-medium">{t("Insider activity: ", "מסחר פנימי: ")}</span>
                                {t("{filings} filings over {months} months · ",
                                    "{filings} דיווחים ב-{months} חודשים · ",
                                    { filings: notif.internal_detail.insider.filings, months: notif.internal_detail.insider.months })}
                                <span className={notif.internal_detail.insider.net_shares >= 0 ? "text-green-400" : "text-red-400"}>
                                  {t("net ", "נטו ")}
                                  {notif.internal_detail.insider.net_shares >= 0 ? "+" : ""}
                                  {Number(notif.internal_detail.insider.net_shares).toLocaleString("en")}
                                  {t(" shares", " מניות")}
                                </span>
                              </p>
                              {/* The parameter was named `t`, which shadowed the
                                  translator: t("sold", "מכר") then called a
                                  trade object as a function and threw, taking
                                  the whole inbox down with it. */}
                              {(notif.internal_detail.insider.largest || []).map((trade: any, i: number) => (
                                <p key={i} className="text-gray-500 pr-3">
                                  {trade.name} · {trade.change < 0 ? t("sold", "מכר") : t("bought", "קנה")}{" "}
                                  {Math.abs(trade.change).toLocaleString("en")}{t(" shares", " מניות")}
                                  {trade.pct_of_holding != null
                                    ? t(" ({pct}% of holding)", " ({pct}% מהחזקתו)", { pct: trade.pct_of_holding })
                                    : ""}
                                  {trade.price ? ` · $${Number(trade.price).toFixed(2)}` : ""}
                                  {trade.date ? ` · ${trade.date}` : ""}
                                </p>
                              ))}
                            </div>
                          )}
                          {notif.internal_detail.x_buzz_posts > 0 && (
                            <p>
                              <span className="text-gray-500 font-medium">{t("X buzz: ", "רשת X: ")}</span>
                              {notif.internal_detail.x_buzz_posts} {t("posts", "פוסטים")} ·{" "}
                              {/* 🔥 in the title means positive buzz, but next to
                                  "negative news" it reads as intensity and made an
                                  alert look worse than it was. Name the direction. */}
                              {Number(notif.internal_detail.x_buzz_score) > 0
                                ? (t("positive sentiment", "סנטימנט חיובי"))
                                : (t("negative sentiment", "סנטימנט שלילי"))}{" "}
                              ({Number(notif.internal_detail.x_buzz_score).toFixed(2)})
                            </p>
                          )}
                          {notif.internal_detail.senior_notes && (
                            <p>
                              <span className="text-gray-500 font-medium">{t("Committee: ", "הערות הוועדה: ")}</span>
                              {notif.internal_detail.senior_notes}
                            </p>
                          )}
                          {Array.isArray(notif.internal_detail.articles) && notif.internal_detail.articles.length > 0 && (
                            <div>
                              <p className="text-gray-500 font-medium mb-1">{t("Articles:", "כתבות:")}</p>
                              <ul className="space-y-1">
                                {notif.internal_detail.articles.map((a: any, i: number) => (
                                  <li key={i}>
                                    {a.url ? (
                                      <a
                                        href={a.url}
                                        target="_blank"
                                        rel="noopener noreferrer"
                                        onClick={(e) => e.stopPropagation()}
                                        className="text-blue-400 hover:text-blue-300 underline"
                                      >
                                        {a.title}
                                      </a>
                                    ) : (
                                      <span>{a.title}</span>
                                    )}
                                    {a.source ? <span className="text-gray-600"> — {a.source}</span> : null}
                                  </li>
                                ))}
                              </ul>
                            </div>
                          )}
                        </div>
                      )}
                    </div>
                    <div className="flex flex-col items-end gap-2 flex-shrink-0">
                      <div className="flex items-center gap-2">
                        <p className="text-xs text-gray-500">
                          {new Date(notif.sent_at).toLocaleString(locale)}
                        </p>
                        <button
                          onClick={(e) => {
                            e.stopPropagation();  // the row itself toggles expand
                            handleDeleteNotification(notif.id);
                          }}
                          className="text-xs text-gray-600 hover:text-red-400 px-1"
                          title={t("Delete message", "מחק הודעה")}
                          aria-label={t("Delete message", "מחק הודעה")}
                        >
                          🗑
                        </button>
                      </div>
                      {/* A message outlives the recommendation it announced.
                          Saying so here answers "I got a BUY alert but the
                          stock is not in the feed" on the spot. */}
                      {recId && notif.recommendation_live === false && (
                        <span
                          className="text-xs px-2 py-0.5 rounded-lg bg-gray-800 text-gray-400 border border-gray-700"
                          title={t("Replaced by a newer analysis or withdrawn — which is why it is no longer in the feed", "הניתוח הוחלף בחדש יותר או בוטל — לכן הוא כבר לא ברשימה")}
                        >
                          {t("No longer in feed", "לא בפיד יותר")}
                          {notif.recommendation_current_type
                            ? ` · ${t("now", "כעת")} ${recTypeLabel(t, notif.recommendation_current_type)}`
                            : ""}
                        </span>
                      )}
                      {recId && (
                        <Link
                          to={`/research/${recId}`}
                          onClick={(e) => e.stopPropagation()}
                          className="text-xs text-blue-400 hover:text-blue-300 px-2 py-1 border border-blue-800 rounded-lg"
                        >
                          {t("Research →", "דוח מחקר →")}
                        </Link>
                      )}
                    </div>
                  </div>
                </div>
              );
            })
          )}

          {hasMoreInbox && (
            <button
              onClick={handleLoadMore}
              disabled={loadingMore}
              className="w-full py-3 rounded-2xl bg-gray-900 border border-gray-800 text-sm text-blue-400 hover:text-blue-300 hover:border-gray-700 disabled:text-gray-600"
            >
              {loadingMore
                ? (t("Loading...", "טוען..."))
                : (t("Load older messages", "טען הודעות ישנות יותר"))}
            </button>
          )}
        </div>
      )}

      {/* ── AI Signals ── */}
      {view === "signals" && !isLoading && recsLoaded && (
        <div className="space-y-4">
          {hiddenCount && hiddenCount.hidden_total > 0 && (
            <div className="rounded-2xl border border-amber-700/40 bg-amber-900/20 px-4 py-3 text-sm">
              <p className="text-amber-200">
                {t("{n} current analyses are hidden by your display settings",
                    "{n} ניתוחים עדכניים מוסתרים לפי הגדרות התצוגה שלך", { n: hiddenCount.hidden_total })}
              </p>
              <p className="text-amber-200/70 text-xs mt-1">
                {t("{n} high-risk", "{n} מניות בסיכון גבוה", { n: hiddenCount.hidden_volatile })}
              </p>
              <Link
                to="/settings"
                className="inline-block mt-2 text-xs text-amber-300 hover:text-amber-200 underline"
              >
                {t("Change in settings", "שנה בהגדרות")}
              </Link>
            </div>
          )}

          {analysesPaused && (
            <div className="bg-blue-950/40 border border-blue-800/50 rounded-xl px-4 py-3 text-sm text-blue-200 leading-relaxed">
              ℹ️ {t("New AI research is paused for now and will return soon. Technical signals, market status and alerts keep updating every day.",
                    "מחקרי AI חדשים מושהים כרגע ויחזרו בקרוב. הסיגנלים הטכניים, מצב השוק וההתראות ממשיכים להתעדכן כל יום.")}
            </div>
          )}

          {/* Direction Filter.
              flex-wrap, and the spacer only exists at md: on a phone this row
              is ~600px of content in a 430px viewport, so as a single line it
              pushed the sort control off the edge entirely — reachable by
              nothing, since the page itself does not scroll sideways. */}
          <div className="flex flex-wrap items-center gap-2">
            {(["ALL", "LONG", "ENTRY", "TECH_BUY"] as DirectionFilter[]).map((f) => (
              <button
                key={f}
                onClick={() => setDirFilter(f)}
                className={`px-3 md:px-4 py-1.5 rounded-lg text-xs md:text-sm font-medium transition-colors border shrink-0 ${
                  dirFilter === f
                    ? f === "LONG" ? "bg-green-900/40 text-green-300 border-green-700/40"
                    : f === "ENTRY" ? "bg-emerald-800/60 text-emerald-200 border-emerald-500/60"
                    : f === "TECH_BUY" ? "bg-cyan-900/50 text-cyan-200 border-cyan-600/60"
                    : "bg-blue-700 text-white border-blue-600"
                    : "bg-gray-900 text-gray-400 border-gray-800 hover:border-gray-600"
                }`}
              >
                {f === "LONG" ? `${t("Positive analysis", "ניתוח חיובי")} (${longCount})`
                  : f === "ENTRY" ? `🟢 ${t("Both positive", "שניהם חיוביים")} (${entryNow.length})`
                  : f === "TECH_BUY" ? `📈 ${t("Technically positive", "טכני חיובי")} (${techBuy.length + watchTechBuy.length})`
                  : `${t("All", "הכל")} (${topPicks.length})`}
              </button>
            ))}
            <div className="hidden md:block flex-1" />
            <input
              value={symbolQuery}
              onChange={(e) => setSymbolQuery(e.target.value)}
              placeholder={t("Search symbol…", "חפש סימול…")}
              // min-w keeps the field usable: with only min-w-0 it shrank to about
              // 60px beside the longer sort label, showing "חפש" and nothing
              // else. Below that width the row wraps it onto its own line
              // instead, which is what flex-wrap is there for.
              className="flex-1 min-w-[8rem] md:flex-none md:w-36 px-3 py-1.5 rounded-lg text-xs bg-gray-900 text-gray-200 border border-gray-800 placeholder-gray-600 focus:border-blue-600 focus:outline-none"
            />
            <SortMenu
              options={sortOptions(t).filter((o) => !archiveOnly || !HIDDEN_SORTS.includes(o.key))}
              value={shownSort}
              onChange={setSortBy}
              isHe={isHe}
              shortLabel={isHe ? SORT_SHORT[shownSort].he : SORT_SHORT[shownSort].en}
            />
          </div>

          {dirFilter === "TECH_BUY" && watchTechBuy.length > 0 && !_q && (
            <div className="space-y-2">
              <p className="text-xs text-gray-500">
                {t("Stocks you follow: technical signal only, no AI analysis",
                   "מניות שאתה עוקב אחריהן: סיגנל טכני בלבד, בלי ניתוח AI")}
              </p>
              {watchTechBuy.map((w) => {
                const sig = String(w.technical_signal || w.last_technical_analysis?.timing_signal || "").toUpperCase();
                const score = w.last_technical_analysis?.technical_score;
                return (
                  <Link key={w.id} to="/watchlist"
                        className="flex items-center justify-between gap-3 bg-gray-900 border border-cyan-900/50 rounded-2xl px-4 py-3 hover:border-cyan-700/60">
                    <div className="min-w-0">
                      <p className="font-bold text-white">{w.symbol}
                        <span className="ms-2 text-xs text-gray-400 font-normal">{w.asset_name}</span>
                      </p>
                      <p className="text-xs text-gray-500 mt-0.5">
                        {score != null ? t("Technical score {s}/100", "ציון טכני {s}/100", { s: Math.round(score) }) : ""}
                      </p>
                    </div>
                    <div className="text-end shrink-0">
                      <p className="text-green-400 font-bold text-sm">
                        {sig === "STRONG_BUY" ? t("Technically very positive", "טכני חיובי מאוד") : t("Technically positive", "טכני חיובי")}
                      </p>
                      {w.current_price ? <p className="text-xs text-gray-400 num" dir="ltr">${Number(w.current_price).toFixed(2)}</p> : null}
                    </div>
                  </Link>
                );
              })}
            </div>
          )}

          {filteredRecs.length === 0 && dirFilter === "TECH_BUY" && watchTechBuy.length > 0 && !_q ? null
          : filteredRecs.length === 0 ? (
            <div className="bg-gray-900 rounded-2xl p-12 border border-gray-800 text-center text-gray-500">
              <p className="text-4xl mb-3">🤖</p>
              {_q ? (
                <>
                  <p>{t("No current analysis of \"{symbol}\"", "אין ניתוח עדכני של \"{symbol}\"", { symbol: symbolQuery })}</p>
                  <p className="text-sm mt-1">
                    {t("Check the scan log — the analysis may have been rejected or superseded", "בדוק ביומן סריקה — ייתכן שהניתוח נדחה או הוחלף")}
                  </p>
                </>
              ) : dirFilter === "ENTRY" ? (
                <>
                  <p>{t("No stock is positive on both the analysis and the technical reading right now", "כרגע אין מניה שגם הניתוח וגם המצב הטכני שלה חיוביים")}</p>
                  <p className="text-sm mt-1">
                    {t("This lists stocks with a positive analysis at 60%+ confidence and a positive technical reading. It describes them; it does not tell you to buy.",
                       "כאן מופיעות מניות עם ניתוח חיובי בביטחון 60% ומעלה, שגם המצב הטכני שלהן חיובי. זה תיאור מצב, ולא הוראה לקנות.")}
                  </p>
                </>
              ) : dirFilter === "TECH_BUY" ? (
                <>
                  <p>{t("No stock is technically positive right now", "כרגע אין מניה שהמצב הטכני שלה חיובי")}</p>
                  <p className="text-sm mt-1">
                    {t("The technical reading sums up several indicators. It does not predict where the price will go.",
                       "המצב הטכני מסכם כמה אינדיקטורים. הוא לא חוזה לאן המחיר ילך.")}
                  </p>
                </>
              ) : (
                <>
                  <p>{t("No signals for this filter", "אין סיגנלים בפילטר זה")}</p>
                  <p className="text-sm mt-1">
                    {analysesPaused || recommendations.some((r) => r.archived)
                      ? t("Older analyses are in the archive, under All.", "ניתוחים ישנים נמצאים בארכיון, תחת \"הכל\".")
                      : t("New analyses appear here when they are ready.", "ניתוחים חדשים יופיעו כאן כשיהיו מוכנים.")}
                  </p>
                </>
              )}
            </div>
          ) : (
            <div className="space-y-3">
              {filteredRecs.map((rec, i) => (
                <React.Fragment key={rec.id}>
                {/* Archived cards come last; a heading marks where the
                    current recommendations end. */}
                {rec.archived && !filteredRecs[i - 1]?.archived && (
                  <div className="pt-4 pb-1 border-t border-gray-800">
                    <p className="text-sm font-medium text-gray-300">
                      📁 {t("Archive — {n} older analyses", "ארכיון — {n} ניתוחים ישנים",
                            { n: filteredRecs.filter((r) => r.archived).length })}
                    </p>
                    <p className="text-xs text-gray-500 mt-0.5">
                      {t("Kept for reference. The technical signal on each is current; the target and stop are hidden until a new analysis.",
                         "נשמרים לעיון. הסיגנל הטכני בכל כרטיס עדכני; היעד והסטופ מוסתרים עד ניתוח חדש.")}
                    </p>
                  </div>
                )}
                <RecommendationCard
                  recommendation={rec}
                  isHe={isHe}
                  technicalAnalysis={techMap[rec.id]}
                  isLoadingTechnical={!!loadingTech[rec.id]}
                  onRequestTechnical={() => handleRequestTechnical(rec.id)}
                  onDismiss={() => handleAcknowledge(rec.id)}
                  suggestedPct={getSuggestedPct(rec)}
                  approvedAt={rec.approved_at}
                />
                </React.Fragment>
              ))}
            </div>
          )}
          <p className="text-[11px] text-gray-500 text-center leading-relaxed">
            {t("This service provides information and analysis only. It is not personal investment advice or a recommendation to trade.", "המערכת מספקת מידע וניתוח בלבד ואינה מהווה ייעוץ השקעות אישי. אין באמור המלצה לביצוע פעולה בניירות ערך.")}
          </p>
        </div>
      )}

    </div>
  );
};

export default Recommendations;
