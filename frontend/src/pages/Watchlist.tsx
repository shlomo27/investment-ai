import React, { useEffect, useRef, useState } from "react";
import { useT, useDir } from "../i18n/t";
import { Link } from "react-router-dom";
import { useAppSelector } from "../store";
import { watchlistApi, marketApi } from "../api/client";
import { WatchlistItem, TechnicalAnalysis } from "../types";
import PriceChart from "../components/Charts/PriceChart";
import Paywall from "../components/Paywall";
import { fetchCurrentUser } from "../store/slices/authSlice";
import { useAppDispatch } from "../store";
import { setFollowed } from "../services/followed";
import { gateText, stateLabel } from "../i18n/labels";
import { useNewLook, useSituations } from "../services/monthly";
import SituationView, { SituationLine, withLevels } from "../components/Stocks/SituationView";
import ExplanationBox from "../components/Stocks/ExplanationBox";
import CandlestickChart from "../components/Charts/CandlestickChart";

const Watchlist: React.FC = () => {
  const t = useT();
  const dir = useDir();
  const dispatch = useAppDispatch();
  const { user } = useAppSelector((state) => state.auth);
  const isHe = user?.preferred_language === "he";

  const [items, setItems] = useState<WatchlistItem[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [searchQuery, setSearchQuery] = useState("");
  const [searchResults, setSearchResults] = useState<any[]>([]);
  const [searchLoading, setSearchLoading] = useState(false);
  const [technicalLoading, setTechnicalLoading] = useState<number | null>(null);
  const [expandedItem, setExpandedItem] = useState<number | null>(null);
  const [alertEditing, setAlertEditing] = useState<number | null>(null);
  const [alertAbove, setAlertAbove] = useState<string>("");
  const [alertBelow, setAlertBelow] = useState<string>("");
  const [alertSaving, setAlertSaving] = useState(false);
  const [paywallOpen, setPaywallOpen] = useState(false);
  const newLook = useNewLook();
  const situations = useSituations(items.map((i) => i.symbol).filter((s) => !s.endsWith(".TA")), newLook);
  const [explained, setExplained] = useState<number | null>(null);

  useEffect(() => {
    fetchWatchlist();
  }, []);

  const fetchWatchlist = async () => {
    setIsLoading(true);
    try {
      const data = await watchlistApi.getWatchlist();
      setItems(data);
    } catch (e) {
      console.error(e);
    }
    setIsLoading(false);
  };

  // Only the newest query may write results. Replies arrive out of order, so
  // the slow answer to "Sp" could land after "Spcx" and show Columbia
  // Sportswear and Simon Property as the matches for "Spcx". A short pause
  // before searching also stops one request per keystroke.
  const latestQuery = useRef("");
  const searchTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const handleSearch = (q: string) => {
    setSearchQuery(q);
    latestQuery.current = q;
    if (searchTimer.current) clearTimeout(searchTimer.current);
    if (q.trim().length < 2) {
      setSearchResults([]);
      setSearchLoading(false);
      return;
    }
    setSearchLoading(true);
    searchTimer.current = setTimeout(async () => {
      try {
        const [global, tase] = await Promise.all([
          marketApi.search(q),
          marketApi.searchTASE(q).catch(() => []),
        ]);
        if (latestQuery.current !== q) return;
        setSearchResults([...global, ...tase].slice(0, 10));
      } catch (e) {
        console.error(e);
        if (latestQuery.current === q) setSearchResults([]);
      }
      if (latestQuery.current === q) setSearchLoading(false);
    }, 300);
  };

  // Prices were rendered with a hardcoded shekel sign. GOOGL showed ₪353.65
  // for a $353.65 stock: not a cosmetic slip but a price misstated by the
  // exchange rate, on a screen someone uses to decide what to buy. TASE
  // symbols carry the .TA suffix; everything else is dollars.
  const cur = (symbol: string) => (symbol.endsWith(".TA") ? "₪" : "$");

  // A short confirmation after adding: the list refreshes below the fold,
  // so without it nothing on screen said the tap had worked.
  const [flash, setFlash] = useState<string | null>(null);
  const showFlash = (msg: string) => {
    setFlash(msg);
    window.setTimeout(() => setFlash(null), 3500);
  };
  // Removal asks in place (tap × then "Remove?"): window.confirm is blocked
  // or invisible in some embedded browsers, which left the × doing nothing.
  const [confirmRemove, setConfirmRemove] = useState<number | null>(null);

  const handleAdd = async (symbol: string, exchange: string) => {
    try {
      await watchlistApi.addToWatchlist({ symbol, exchange });
      setSearchQuery("");
      setSearchResults([]);
      fetchWatchlist();
      setFollowed(symbol, true);
      showFlash(t("✓ {symbol} added — you'll get alerts on it", "✓ {symbol} נוספה למעקב — נעדכן אותך בהתראות", { symbol }));
    } catch (e: any) {
      // 402 is the tier limit, not a fault. The detail is an object, so the
      // old alert(detail) would have rendered "[object Object]".
      if (e.response?.status === 402) {
        setPaywallOpen(true);
        return;
      }
      const detail = e.response?.data?.detail;
      alert(typeof detail === "string" ? detail : t("Failed to add", "ההוספה נכשלה"));
    }
  };

  const handleRemove = async (id: number) => {
    setConfirmRemove(null);
    try {
      await watchlistApi.removeFromWatchlist(id);
      const sym = items.find((i) => i.id === id)?.symbol || "";
      setItems(items.filter((i) => i.id !== id));
      if (sym) setFollowed(sym, false);
      showFlash(t("{symbol} removed from your watchlist", "{symbol} הוסרה מהמעקב", { symbol: sym }));
    } catch (e: any) {
      const detail = e.response?.data?.detail;
      showFlash(typeof detail === "string" ? detail : t("Failed to remove", "ההסרה נכשלה"));
    }
  };

  const handleRunTechnical = async (id: number) => {
    setTechnicalLoading(id);
    try {
      const result = await watchlistApi.runTechnicalAnalysis(id);
      setItems(items.map((item) =>
        item.id === id
          ? { ...item, last_technical_analysis: result.technical_analysis, technical_signal: result.technical_analysis?.timing_signal as any }
          : item
      ));
      setExpandedItem(id);
    } catch (e: any) {
      alert(e.response?.data?.detail || "Analysis failed");
    }
    setTechnicalLoading(null);
  };

  const handleSaveAlert = async (itemId: number) => {
    setAlertSaving(true);
    try {
      await watchlistApi.setPriceAlert(
        itemId,
        alertAbove ? parseFloat(alertAbove) : undefined,
        alertBelow ? parseFloat(alertBelow) : undefined,
      );
      setAlertEditing(null);
      fetchWatchlist();
    } catch (e: any) {
      alert(e.response?.data?.detail || "Failed to save alert");
    }
    setAlertSaving(false);
  };

  const signalColor = (signal?: string) => {
    if (!signal || signal === "WAIT") return "text-yellow-400";
    if (signal.includes("BUY")) return "text-green-400";
    if (signal.includes("SELL")) return "text-red-400";
    return "text-gray-400";
  };

  const signalLabel = (signal?: string) => {
    // Direct t() calls: the string scanner only sees literals passed to t().
    const labels: Record<string, string> = {
      STRONG_BUY: `🟢 ${t("Technically very positive", "טכני חיובי מאוד")}`,
      BUY_NOW: `🟢 ${t("Technically positive", "טכני חיובי")}`,
      WAIT: `🟡 ${t("Neutral", "ניטרלי")}`,
      SELL_NOW: `🔴 ${t("Technically negative", "טכני שלילי")}`,
      STRONG_SELL: `🔴 ${t("Technically very negative", "טכני שלילי מאוד")}`,
    };
    return labels[signal || ""] || signal || "—";
  };

  return (
    <div dir={dir} className="space-y-6">
      {flash && (
        <div className="fixed left-1/2 -translate-x-1/2 z-50 bg-gray-800 border border-gray-600 text-white text-sm rounded-xl px-4 py-2.5 shadow-lg"
             style={{ bottom: "calc(env(safe-area-inset-bottom) + 5.5rem)" }} role="status">
          {flash}
        </div>
      )}
      {paywallOpen && (
        <Paywall
          isHe={isHe}
          reason="watchlist"
          onClose={() => setPaywallOpen(false)}
          onUpgraded={() => {
            setPaywallOpen(false);
            // Refresh the user so the tier the rest of the UI reads is the
            // upgraded one, then reload the list under the new limit.
            dispatch(fetchCurrentUser());
            fetchWatchlist();
          }}
        />
      )}

      <h1 className="text-2xl font-bold">{t("Watchlist", "רשימת מעקב")}</h1>

      {/* Search & Add */}
      <div className="relative">
        <div className="flex gap-3">
          <div className="relative flex-1">
            <input
              type="text"
              value={searchQuery}
              onChange={(e) => handleSearch(e.target.value)}
              className="w-full bg-gray-900 border border-gray-700 rounded-xl px-4 py-3 text-white focus:outline-none focus:border-blue-500"
              placeholder={t("Search stock (AAPL, MSFT, NVDA...)", "חפש מניה (AAPL, MSFT, NVDA...)")}
            />
            {searchLoading && (
              <div className="absolute right-3 top-3">
                <div className="animate-spin h-5 w-5 border-2 border-blue-500 border-t-transparent rounded-full" />
              </div>
            )}
          </div>
        </div>

        {searchResults.length === 0 && !searchLoading && searchQuery.trim().length >= 2 && (
          <div className="absolute top-14 left-0 right-0 bg-gray-800 border border-gray-700 rounded-xl z-10 shadow-xl px-4 py-3 text-sm text-gray-400">
            {t("No US or Israeli listed stock matches \"{q}\"", "לא נמצאה מניה אמריקאית או ישראלית בשם \"{q}\"", { q: searchQuery.trim() })}
          </div>
        )}

        {searchResults.length > 0 && (
          <div className="absolute top-14 left-0 right-0 bg-gray-800 border border-gray-700 rounded-xl overflow-hidden z-10 shadow-xl">
            {searchResults.map((result, i) => (
              <div
                key={i}
                className="flex items-center justify-between px-4 py-3 hover:bg-gray-700 cursor-pointer border-b border-gray-700 last:border-0"
                onClick={() => handleAdd(result.symbol, result.exchange || "NASDAQ")}
              >
                <div>
                  <span className="font-bold">{result.symbol}</span>
                  <span className="text-gray-400 text-sm ml-2">{result.name}</span>
                </div>
                <span className="text-xs text-gray-500 bg-gray-900 px-2 py-1 rounded">{result.exchange}</span>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Watchlist Items */}
      {isLoading ? (
        <div className="space-y-3">
          {[1, 2, 3].map((i) => (
            <div key={i} className="h-24 bg-gray-900 rounded-2xl animate-pulse" />
          ))}
        </div>
      ) : items.length === 0 ? (
        <div className="bg-gray-900 rounded-2xl p-12 border border-gray-800 text-center text-gray-500">
          <p className="text-4xl mb-3">👁</p>
          <p>{t("Watchlist is empty", "רשימת המעקב ריקה")}</p>
          <p className="text-sm mt-1">{t("Search stocks to add", "חפש מניות להוסיף")}</p>
          {newLook && (
            <Link to="/recommendations" className="inline-block mt-4 rounded-lg bg-blue-600 hover:bg-blue-700 text-white text-sm px-4 py-2">
              {t("Choose from the stocks of the month", "בחר מתוך מניות החודש")}
            </Link>
          )}
        </div>
      ) : (
        <div className="space-y-3">
          {items.map((item) => {
            const tech = item.last_technical_analysis;
            const isExpanded = expandedItem === item.id;

            return (
              <div key={item.id} className="bg-gray-900 rounded-2xl border border-gray-800 overflow-hidden">
                <div className="p-5">
                  {/* Two lines on a phone: on one, a long reading pushed the
                      last buttons, Remove among them, past the edge. */}
                  <div className="flex flex-col gap-3 md:flex-row md:items-center md:justify-between">
                    <div className="flex items-start justify-between gap-3 min-w-0 md:flex-1">
                      <div className="min-w-0">
                        <div className="flex items-baseline gap-2 min-w-0">
                          <span className="font-bold text-lg shrink-0">{item.symbol}</span>
                          {item.asset_name && (
                            <span dir="ltr" className="text-gray-400 text-sm truncate">{item.asset_name}</span>
                          )}
                        </div>
                        {item.current_price && (
                          <span className="text-sm text-gray-400">
                            {cur(item.symbol)}{item.current_price.toLocaleString("en", { minimumFractionDigits: 2 })}
                          </span>
                        )}
                      </div>
                      {newLook ? !item.symbol.endsWith(".TA") && (
                        <SituationLine s={situations[item.symbol]} className="text-sm text-end shrink-0 max-w-[60%]" />
                      ) : tech?.timing_signal && (
                        <span className={`text-sm font-bold text-end shrink-0 max-w-[55%] ${signalColor(tech.timing_signal)}`}>
                          {signalLabel(tech.timing_signal)}
                        </span>
                      )}
                    </div>

                    <div className="flex flex-wrap items-center justify-end gap-3">
                      <button
                        onClick={() => {
                          setAlertEditing(alertEditing === item.id ? null : item.id);
                          setAlertAbove(item.alert_price_above ? String(item.alert_price_above) : "");
                          setAlertBelow(item.alert_price_below ? String(item.alert_price_below) : "");
                        }}
                        className="text-xs bg-yellow-600/20 border border-yellow-600/50 text-yellow-400 px-3 py-1.5 rounded-lg hover:bg-yellow-600/30"
                        title={t("Set price alert", "הגדר התראת מחיר")}
                      >
                        🔔
                      </button>
                      {newLook && !item.symbol.endsWith(".TA") && (
                        <button
                          onClick={() => setExplained(explained === item.id ? null : item.id)}
                          aria-expanded={explained === item.id}
                          className="text-xs bg-blue-600/20 border border-blue-600/50 text-blue-400 px-3 py-1.5 rounded-lg hover:bg-blue-600/30"
                        >
                          {t("Explanation", "הסבר")}
                        </button>
                      )}
                      <button
                        onClick={() => handleRunTechnical(item.id)}
                        disabled={technicalLoading === item.id}
                        className="text-xs bg-blue-600/20 border border-blue-600/50 text-blue-400 px-3 py-1.5 rounded-lg hover:bg-blue-600/30 disabled:opacity-50"
                      >
                        {technicalLoading === item.id
                          ? (t("Analyzing...", "מנתח..."))
                          : (t("Technical", "ניתוח טכני"))}
                      </button>
                      <button
                        onClick={() => tech && setExpandedItem(isExpanded ? null : item.id)}
                        className={`text-gray-400 hover:text-white ${!tech && "opacity-30 cursor-not-allowed"}`}
                        disabled={!tech}
                      >
                        {isExpanded ? "▲" : "▼"}
                      </button>
                      {confirmRemove === item.id ? (
                        <span className="flex items-center gap-1">
                          <button onClick={() => handleRemove(item.id)}
                                  className="text-xs bg-red-700 hover:bg-red-600 text-white rounded px-2 py-0.5">
                            {t("Remove", "הסר")}
                          </button>
                          <button onClick={() => setConfirmRemove(null)}
                                  className="text-xs text-gray-400 hover:text-white px-1">
                            {t("Cancel", "ביטול")}
                          </button>
                        </span>
                      ) : (
                        <button
                          onClick={() => setConfirmRemove(item.id)}
                          aria-label={t("Remove from watchlist?", "להסיר מרשימת המעקב?")}
                          className="text-red-500 hover:text-red-400 text-sm"
                        >
                          ×
                        </button>
                      )}
                    </div>
                  </div>
                </div>

                {/* Price Alert Panel */}
                {alertEditing === item.id && (
                  <div className="border-t border-gray-800 p-4 bg-yellow-900/10">
                    <p className="text-xs font-medium text-yellow-400 mb-3">
                      🔔 {t("Price Alert", "התראת מחיר")}
                    </p>
                    <div className="flex gap-3 items-end flex-wrap">
                      <div>
                        <label className="text-xs text-gray-400 block mb-1">{t("Alert above", "התראה מעל")}</label>
                        <input
                          type="number"
                          value={alertAbove}
                          onChange={e => setAlertAbove(e.target.value)}
                          placeholder="e.g. 200"
                          className="bg-gray-800 border border-gray-700 rounded-lg px-3 py-1.5 text-sm text-white w-28"
                        />
                      </div>
                      <div>
                        <label className="text-xs text-gray-400 block mb-1">{t("Alert below", "התראה מתחת")}</label>
                        <input
                          type="number"
                          value={alertBelow}
                          onChange={e => setAlertBelow(e.target.value)}
                          placeholder="e.g. 150"
                          className="bg-gray-800 border border-gray-700 rounded-lg px-3 py-1.5 text-sm text-white w-28"
                        />
                      </div>
                      <button
                        onClick={() => handleSaveAlert(item.id)}
                        disabled={alertSaving}
                        className="text-xs bg-yellow-600 hover:bg-yellow-500 disabled:bg-gray-700 text-white px-3 py-1.5 rounded-lg"
                      >
                        {alertSaving ? (t("Saving...", "שומר...")) : (t("Save", "שמור"))}
                      </button>
                      <button
                        onClick={() => setAlertEditing(null)}
                        className="text-xs text-gray-400 hover:text-gray-200 px-2 py-1.5"
                      >
                        {t("Cancel", "ביטול")}
                      </button>
                    </div>
                    {(item.alert_price_above || item.alert_price_below) && (
                      <p className="text-xs text-gray-500 mt-2">
                        {t("Active alerts: ", "התראות פעילות: ")}
                        {item.alert_price_above ? `▲$${item.alert_price_above.toFixed(2)}` : ""}
                        {item.alert_price_above && item.alert_price_below ? " / " : ""}
                        {item.alert_price_below ? `▼$${item.alert_price_below.toFixed(2)}` : ""}
                      </p>
                    )}
                  </div>
                )}

                {explained === item.id && (
                  <div className="border-t border-gray-800 p-5 bg-gray-800/30"><ExplanationBox symbol={item.symbol} /></div>
                )}

                {/* Technical Details */}
                {isExpanded && tech && (
                  <div className="border-t border-gray-800 p-5 bg-gray-800/30">
                    {newLook && situations[item.symbol] && <div className="mb-5"><SituationView s={situations[item.symbol]!} /></div>}
                    {newLook && !!tech.price_history?.length && <div className="mb-4 -mx-2"><CandlestickChart ta={withLevels(tech, situations[item.symbol])} symbol={item.symbol} /></div>}
                    <div className="grid grid-cols-2 md:grid-cols-4 gap-4 mb-4">
                      {[
                        { label: "RSI (14)", value: tech.rsi_14?.toFixed(1) || "N/A", signal: tech.rsi_signal },
                        { label: "MACD", value: tech.macd?.toFixed(2) || "N/A", signal: tech.macd_crossover },
                        { label: "MA 50", value: tech.ma_50 ? `${cur(item.symbol)}${tech.ma_50.toFixed(2)}` : "N/A" },
                        { label: "MA 200", value: tech.ma_200 ? `${cur(item.symbol)}${tech.ma_200.toFixed(2)}` : "N/A" },
                      ].map((ind) => (
                        <div key={ind.label} className="bg-gray-900 rounded-xl p-3">
                          <p className="text-xs text-gray-500 mb-1">{ind.label}</p>
                          <p className="font-bold"><bdi dir="ltr">{ind.value}</bdi></p>
                          {ind.signal && <p className="text-xs text-gray-400">{stateLabel(t, ind.signal)}</p>}
                        </div>
                      ))}
                    </div>

                    {(!newLook || item.symbol.endsWith(".TA")) && <div className="space-y-2">
                      <div className="flex justify-between text-sm">
                        <span className="text-gray-400">{t("Technical Score", "ציון טכני")}</span>
                        <span className="font-bold">{tech.technical_score}/100</span>
                      </div>
                      {tech.analysis_timestamp && (
                        <p className="text-[11px] text-gray-500">
                          {t("as of {time}", "נכון ל־{time}", {
                            time: new Date(tech.analysis_timestamp).toLocaleString(undefined, {
                              day: "numeric", month: "numeric", hour: "2-digit", minute: "2-digit" }) })}
                        </p>
                      )}
                      {/* A held signal explains itself. Under "Buy" the line used to
                          read "No strong technical signals", about the score only. */}
                      {gateText(t, tech.signal_gate) && (
                        <p className="text-xs text-orange-300 mt-2">{gateText(t, tech.signal_gate)}</p>
                      )}
                      {tech.signal_reasoning === "No strong technical signals" ? (
                        !gateText(t, tech.signal_gate) && (
                          <p className="text-xs text-gray-400 mt-2">
                            {t("No single strong factor. The score adds up several small ones.", "אין גורם אחד חזק. הציון מורכב מכמה גורמים קטנים.")}
                          </p>
                        )
                      ) : tech.signal_reasoning && (
                        <p dir="auto" className="text-xs text-gray-400 mt-2">{tech.signal_reasoning}</p>
                      )}
                      {tech.support_levels?.length > 0 && (
                        <div className="text-xs text-gray-400">
                          <span>{t("Support: ", "תמיכה: ")}</span>
                          {tech.support_levels.map((s) => `${cur(item.symbol)}${s.toFixed(2)}`).join(", ")}
                        </div>
                      )}
                      {tech.resistance_levels?.length > 0 && (
                        <div className="text-xs text-gray-400">
                          <span>{t("Resistance: ", "התנגדות: ")}</span>
                          {tech.resistance_levels.map((r) => `${cur(item.symbol)}${r.toFixed(2)}`).join(", ")}
                        </div>
                      )}
                    </div>}
                  </div>
                )}
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
};

export default Watchlist;
