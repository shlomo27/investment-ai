import React, { useEffect, useRef, useState } from "react";
import { useParams, Link, useNavigate } from "react-router-dom";
import {
  BarChart, Bar, XAxis, YAxis, Tooltip, ResponsiveContainer,
  ReferenceLine, Cell,
} from "recharts";
import { useAppSelector } from "../store";
import { useDir, useLocale, useT } from "../i18n/t";
import { gateText, stateLabel, timingLabel } from "../i18n/labels";
import { recommendationsApi } from "../api/client";
import {
  Recommendation, RecommendationType, TechnicalAnalysis,
  AnalysisModule, FibonacciLevels,
} from "../types";
import FollowButton from "../components/Recommendations/FollowButton";
import CandlestickChart from "../components/Charts/CandlestickChart";
import SituationView, { withLevels } from "../components/Stocks/SituationView";
import { useNewLook, useSituations } from "../services/monthly";

// ─── Signal colours ─────────────────────────────────────────────────────────

const SIG: Record<string, { bar: string; text: string; bg: string; border: string }> = {
  STRONG_BUY:  { bar: "bg-green-500",  text: "text-green-300",  bg: "bg-green-900/20",  border: "border-green-700/40" },
  BUY_NOW:     { bar: "bg-green-600",  text: "text-green-400",  bg: "bg-green-950/30",  border: "border-green-800/30" },
  WAIT:        { bar: "bg-yellow-500", text: "text-yellow-300", bg: "bg-yellow-900/10", border: "border-yellow-800/30" },
  SELL_NOW:    { bar: "bg-red-600",    text: "text-red-400",    bg: "bg-red-950/30",    border: "border-red-800/30" },
  STRONG_SELL: { bar: "bg-red-500",    text: "text-red-300",    bg: "bg-red-900/20",    border: "border-red-700/40" },
};

const MOD_SIGNAL: Record<string, { dot: string; text: string; badge: string }> = {
  BULLISH: { dot: "bg-green-500", text: "text-green-300", badge: "bg-green-900/40 text-green-400 border-green-700/40" },
  BEARISH: { dot: "bg-red-500",   text: "text-red-300",   badge: "bg-red-900/40 text-red-400 border-red-700/40" },
  NEUTRAL: { dot: "bg-gray-500",  text: "text-gray-400",  badge: "bg-gray-800 text-gray-400 border-gray-700" },
};

const CAT_ICON: Record<string, string> = {
  TREND: "↗", MOMENTUM: "⚡", VOLATILITY: "◈", VOLUME: "▮", PATTERN: "⬡", STRUCTURE: "⊞",
};

const WYCKOFF_LABEL: Record<string, { label: string; color: string; desc: string }> = {
  ACCUMULATION: { label: "ACCUMULATION", color: "text-blue-400 border-blue-700/40 bg-blue-900/20", desc: "Smart money building positions — potential markup ahead" },
  MARKUP:       { label: "MARKUP",       color: "text-green-400 border-green-700/40 bg-green-900/20", desc: "Uptrend phase — trend followers entering" },
  DISTRIBUTION: { label: "DISTRIBUTION", color: "text-orange-400 border-orange-700/40 bg-orange-900/20", desc: "Smart money distributing — potential markdown ahead" },
  MARKDOWN:     { label: "MARKDOWN",     color: "text-red-400 border-red-700/40 bg-red-900/20", desc: "Downtrend phase — selling pressure dominant" },
  UNKNOWN:      { label: "UNKNOWN",      color: "text-gray-500 border-gray-700 bg-gray-800/40", desc: "Phase not determinable from available data" },
};

// ─── 52-Week range bar ───────────────────────────────────────────────────────

const RangeBar: React.FC<{ ta: TechnicalAnalysis }> = ({ ta }) => {
  // Never stand in support/resistance for the 52-week extremes: the nearest
  // levels sit a dollar either side of the price, and the bar then labelled
  // that sliver "52-week range". An analysis without the range says so.
  const low52  = ta.week52_low;
  const high52 = ta.week52_high;
  const current = ta.current_price;
  if (!low52 || !high52 || high52 <= low52 || !current) return (
    <p className="text-xs text-gray-700 text-center py-4">No range data available</p>
  );

  const pct = (v: number) => Math.min(Math.max(((v - low52) / (high52 - low52)) * 100, 0), 100);
  const curPct  = pct(current);
  const ma50Pct  = ta.ma_50  ? pct(ta.ma_50)  : null;
  const ma200Pct = ta.ma_200 ? pct(ta.ma_200) : null;

  return (
    <div className="space-y-3">
      <div className="flex justify-between text-xs text-gray-600 font-mono">
        <span>52W LOW  ${low52.toFixed(2)}</span>
        <span className="text-gray-500">52-WEEK RANGE</span>
        <span>52W HIGH ${high52.toFixed(2)}</span>
      </div>
      <div className="relative h-5 bg-gray-800 rounded-full overflow-visible">
        <div className="absolute inset-0 rounded-full bg-gradient-to-r from-red-800/60 via-yellow-800/30 to-green-800/60" />
        {ma200Pct != null && (
          <div className="absolute top-0 w-0.5 h-5 bg-orange-500/80 z-10" style={{ left: `${ma200Pct}%` }} title={`MA200 $${ta.ma_200?.toFixed(2)}`} />
        )}
        {ma50Pct != null && (
          <div className="absolute top-0 w-0.5 h-5 bg-blue-400/80 z-10" style={{ left: `${ma50Pct}%` }} title={`MA50 $${ta.ma_50?.toFixed(2)}`} />
        )}
        <div
          className="absolute top-1/2 -translate-y-1/2 -translate-x-1/2 w-4 h-4 bg-white rounded-full shadow-lg shadow-white/40 z-20 border-2 border-gray-900"
          style={{ left: `${curPct}%` }}
        />
      </div>
      <div className="flex justify-between text-xs font-mono">
        {ma200Pct != null ? <span className="text-orange-400/70">MA200 ${ta.ma_200?.toFixed(0)}</span> : <span />}
        <span className="text-white font-bold">${current.toFixed(2)}</span>
        {ma50Pct != null ? <span className="text-blue-400/70">MA50 ${ta.ma_50?.toFixed(0)}</span> : <span />}
      </div>
    </div>
  );
};

// ─── Chart patterns ───────────────────────────────────────────────────────────

// By name, not by a word inside it: DOUBLE_TOP and HEAD_AND_SHOULDERS matched
// nothing and were marked neutral beside a text calling them bearish.
const REVERSAL_UP = ["DOUBLE_BOTTOM", "INVERSE_HEAD_AND_SHOULDERS"];
const REVERSAL_DOWN = ["DOUBLE_TOP", "HEAD_AND_SHOULDERS"];
const BULL_PATTERNS = new Set([...REVERSAL_UP, "UPTREND_20D", "GOLDEN_CROSS", "NEAR_52W_LOW", "OVERSOLD",
  "BREAKOUT_HIGH", "ASCENDING_TRIANGLE", "BULL_FLAG"]);
const BEAR_PATTERNS = new Set([...REVERSAL_DOWN, "DOWNTREND_20D", "DEATH_CROSS", "NEAR_52W_HIGH", "OVERBOUGHT",
  "BREAKDOWN_LOW", "DESCENDING_TRIANGLE", "BEAR_FLAG"]);

// ─── Fibonacci levels ────────────────────────────────────────────────────────

const FibPanel: React.FC<{ fib: FibonacciLevels; current: number }> = ({ fib, current }) => {
  const levels: { key: keyof FibonacciLevels; label: string; color: string }[] = [
    { key: "level_786", label: "78.6%", color: "text-purple-400" },
    { key: "level_618", label: "61.8%", color: "text-blue-400" },
    { key: "level_500", label: "50.0%", color: "text-cyan-400" },
    { key: "level_382", label: "38.2%", color: "text-green-400" },
    { key: "level_236", label: "23.6%", color: "text-yellow-400" },
  ];
  const isNear = (v: number) => Math.abs((current - v) / current) < 0.015;

  return (
    <div className="space-y-1">
      <div className="text-xs text-gray-700 font-mono mb-2">
        HIGH ${fib.swing_high.toFixed(2)} · LOW ${fib.swing_low.toFixed(2)}
      </div>
      {levels.map(l => {
        const val = fib[l.key] as number;
        if (!val) return null;
        const near = isNear(val);
        return (
          <div key={l.key} className={`flex items-center gap-3 text-xs font-mono px-3 py-1.5 rounded ${near ? "bg-yellow-900/30 border border-yellow-700/40" : ""}`}>
            <span className={`${l.color} w-12`}>{l.label}</span>
            <span className="text-gray-300 font-bold">${val.toFixed(2)}</span>
            <span className="text-gray-600 ml-auto">{((val - current) / current * 100).toFixed(1)}%</span>
            {near && <span className="text-yellow-400 text-xs">← HERE</span>}
          </div>
        );
      })}
    </div>
  );
};

// ─── Score breakdown chart ────────────────────────────────────────────────────

const BreakdownChart: React.FC<{ items: AnalysisModule[] }> = ({ items }) => {
  // The parts that make up the score. The rest are listed below as context.
  const counted = items.filter(m => m.score_impact);
  const data = counted.map(m => ({
    name: m.name.length > 16 ? m.name.slice(0, 15) + "…" : m.name,
    score: m.score_impact,
  }));

  return (
    <ResponsiveContainer width="100%" height={counted.length * 34 + 20}>
      <BarChart data={data} layout="vertical" margin={{ top: 0, right: 36, left: 0, bottom: 0 }} barSize={12}>
        <XAxis type="number" domain={[-26, 26]} hide />
        <YAxis type="category" dataKey="name" width={130} tick={{ fill: "#6b7280", fontSize: 10, fontFamily: "monospace" }} />
        <ReferenceLine x={0} stroke="#374151" strokeWidth={1} />
        <Tooltip
          cursor={{ fill: "#1f293720" }}
          contentStyle={{ background: "#0f172a", border: "1px solid #374151", borderRadius: 8, fontSize: 11, fontFamily: "monospace" }}
          formatter={(v: number) => [`${v > 0 ? "+" : ""}${v}`, "score impact"]}
        />
        <Bar dataKey="score" radius={[0, 4, 4, 0]} minPointSize={3}>
          {data.map((d, i) => (
            <Cell key={i} fill={d.score > 0 ? "#22c55e" : "#ef4444"} />
          ))}
        </Bar>
      </BarChart>
    </ResponsiveContainer>
  );
};

// ─── Analysis module row ──────────────────────────────────────────────────────

const ModuleCard: React.FC<{ mod: AnalysisModule }> = ({ mod }) => {
  const t = useT();
  const s = MOD_SIGNAL[mod.signal] ?? MOD_SIGNAL.NEUTRAL;
  const icon = CAT_ICON[mod.category] ?? "·";
  return (
    <div className="flex items-start gap-3 px-4 py-3 border-b border-gray-800/50 last:border-0">
      <div className={`w-2 h-2 rounded-full mt-1.5 flex-shrink-0 ${s.dot}`} />
      <div className="flex-1 min-w-0">
        <div className="flex items-center gap-2 mb-0.5">
          <span className="text-gray-600 text-xs">{icon}</span>
          <span className="text-xs font-bold text-gray-300 tracking-wide">{mod.name.toUpperCase()}</span>
          <span className={`ml-auto text-xs px-1.5 py-0.5 rounded border font-bold flex-shrink-0 ${s.badge}`}>
            {stateLabel(t, mod.signal)}
          </span>
        </div>
        <p className="text-xs text-gray-500 leading-relaxed">{mod.detail}</p>
      </div>
      <div className={`text-xs font-bold flex-shrink-0 w-10 text-right ${
        mod.score_impact > 0 ? "text-green-400" : mod.score_impact < 0 ? "text-red-400" : "text-gray-600"
      }`}>
        {mod.score_impact ? `${mod.score_impact > 0 ? "+" : ""}${mod.score_impact}` : <span title={t("Not part of the score", "לא חלק מהציון")}>·</span>}
      </div>
    </div>
  );
};

// ─── Price levels ────────────────────────────────────────────────────────────

const PriceLevels: React.FC<{ ta: TechnicalAnalysis }> = ({ ta }) => {
  const t = useT();
  const current = ta.current_price;
  if (!current) return null;
  const supports = (ta.support_levels ?? []).slice(0, 3);
  const resistances = (ta.resistance_levels ?? []).slice(0, 3);
  if (!supports.length && !resistances.length) return null;

  return (
    <div className="space-y-1 font-mono">
      {resistances.map(r => (
        <div key={r} className="flex items-center gap-3 text-xs">
          <span className="text-red-400 font-bold w-20">${r.toFixed(2)}</span>
          <div className="flex-1 h-1 bg-gray-800 rounded-full">
            <div className="h-1 bg-red-700/60 rounded-full" style={{ width: `${Math.min(Math.abs(r - current) / current * 200 + 30, 92)}%` }} />
          </div>
          <span className="text-red-600 w-16 text-right">+{((r - current) / current * 100).toFixed(1)}% R</span>
        </div>
      ))}
      <div className="flex items-center gap-3 text-xs py-0.5">
        <span className="text-white font-bold w-20">${current.toFixed(2)}</span>
        <div className="flex-1 h-0.5 bg-white/20 rounded-full" />
        <span className="text-gray-500 w-16 text-right">{t("CURRENT", "נוכחי")}</span>
      </div>
      {supports.map(s => (
        <div key={s} className="flex items-center gap-3 text-xs">
          <span className="text-green-400 font-bold w-20">${s.toFixed(2)}</span>
          <div className="flex-1 h-1 bg-gray-800 rounded-full">
            <div className="h-1 bg-green-700/60 rounded-full" style={{ width: `${Math.min(Math.abs(current - s) / current * 200 + 30, 92)}%` }} />
          </div>
          <span className="text-green-600 w-16 text-right">-{((current - s) / current * 100).toFixed(1)}% S</span>
        </div>
      ))}
    </div>
  );
};

// ─── Main component ──────────────────────────────────────────────────────────

// ─── Indicators being tested ─────────────────────────────────────────────────
// Recorded with every analysis and every alert, with no weight in the signal
// yet: they earn weight only if the alert outcomes show they would help.
const ShadowPanel: React.FC<{ ta: TechnicalAnalysis }> = ({ ta }) => {
  const t = useT();
  const s = (ta as any).shadow;
  if (!s) return null;
  const pct = (v?: number | null) => (v == null ? "—" : `${v > 0 ? "+" : ""}${v.toFixed(1)}%`);
  const color = (v?: number | null) => (v == null ? "text-gray-500" : v >= 0 ? "text-green-400" : "text-red-400");
  const rows: { label: string; value: string; cls: string; hint: string }[] = [
    { label: t("vs S&P 500 (3 months)", "מול S&P 500 (3 חודשים)"), value: pct(s.rs_spy_3m), cls: color(s.rs_spy_3m),
      hint: t("How much better or worse than the market the stock did", "בכמה המניה הצליחה יותר או פחות מהשוק") },
    { label: t("vs its sector ({etf})", "מול הסקטור ({etf})", { etf: s.sector_etf ?? "—" }), value: pct(s.rs_sector_3m), cls: color(s.rs_sector_3m),
      hint: t("Compared with the sector's ETF over 3 months", "בהשוואה לתעודת הסל של הסקטור, 3 חודשים") },
    { label: t("Trend strength (ADX)", "עוצמת מגמה (ADX)"), value: s.adx_14 == null ? "—" : String(s.adx_14),
      cls: s.adx_14 >= 25 ? "text-white" : "text-gray-400",
      hint: t("Above 25: a real trend. Below 20: no clear trend", "מעל 25: יש מגמה. מתחת ל-20: אין מגמה ברורה") },
    { label: t("Money flow (CMF)", "זרימת כסף (CMF)"), value: s.cmf_20 == null ? "—" : s.cmf_20.toFixed(2), cls: color(s.cmf_20),
      hint: t("Positive: volume coming in on up days. Negative: going out", "חיובי: כסף נכנס בימי עלייה. שלילי: יוצא") },
    { label: t("Weekly trend", "מגמה שבועית"),
      value: s.weekly_trend === "UP" ? t("Up", "עולה") : s.weekly_trend === "DOWN" ? t("Down", "יורדת") : s.weekly_trend === "MIXED" ? t("Mixed", "מעורבת") : "—",
      cls: s.weekly_trend === "UP" ? "text-green-400" : s.weekly_trend === "DOWN" ? "text-red-400" : "text-gray-400",
      hint: t("The weekly chart against its 10- and 30-week averages", "הגרף השבועי מול ממוצעי 10 ו-30 שבועות") },
  ];
  return (
    <div className="bg-gray-900 rounded-2xl border border-gray-800 p-5">
      <p className="text-xs text-gray-600 tracking-widest mb-1">{t("ADDITIONAL INDICATORS", "מדדים נוספים")}</p>
      <p className="text-[11px] text-gray-600 mb-3">
        {t("Being tested: shown for information, not yet part of the signal.", "בבדיקה: מוצגים לידיעה, עדיין לא חלק מהסיגנל.")}
      </p>
      <div className="divide-y divide-gray-800/70">
        {rows.map((r) => (
          <div key={r.label} className="flex items-baseline justify-between gap-3 py-2" title={r.hint}>
            <span className="text-xs text-gray-400">{r.label}</span>
            <span className={`text-sm font-semibold num ${r.cls}`} dir="ltr">{r.value}</span>
          </div>
        ))}
      </div>
    </div>
  );
};

const TechnicalAnalysisPage: React.FC = () => {
  const { id } = useParams<{ id: string }>();
  const navigate = useNavigate();
  const locale = useLocale();
  const dir = useDir();
  const t = useT();
  const { user } = useAppSelector(s => s.auth);
  const isHe = user?.preferred_language === "he";

  const [rec, setRec]         = useState<Recommendation | null>(null);
  const newLook = useNewLook();
  const [details, setDetails] = useState(false);
  const us = rec && !rec.symbol.endsWith(".TA") ? rec.symbol : null;
  const situations = useSituations(us ? [us] : [], newLook);
  const situation = us ? situations[us] : null;
  const [loading, setLoading] = useState(true);
  const [running, setRunning] = useState(false);
  // Both attempts failed: say so and offer a retry, instead of leaving the
  // old snapshot on screen with nothing to say it could not be refreshed.
  const [runFailed, setRunFailed] = useState(false);

  // Refresh bookkeeping lives in refs, not state, because every path that
  // refreshes — the 5-minute tick, returning to the tab, the bfcache restore —
  // must read the CURRENT value, not the one captured when it was created.
  const recRef = useRef<Recommendation | null>(null);
  const inFlightSince = useRef<number | null>(null);
  useEffect(() => { recRef.current = rec; }, [rec]);

  const runAnalysis = async (r: Recommendation, attempt = 1) => {
    inFlightSince.current = Date.now();
    setRunning(true);
    setRunFailed(false);
    try {
      const result = await recommendationsApi.requestTechnicalAnalysis(r.id);
      setRec(prev => prev ? { ...prev, technical_analysis: result.technical_analysis } : prev);
    } catch {
      if (attempt > 1) setRunFailed(true);
      // Coming back to a phone that slept, the network is often not up yet
      // for the first request. One retry a few seconds later instead of
      // leaving the old snapshot on screen until the next 5-minute tick.
      if (attempt === 1) {
        inFlightSince.current = null;
        setRunning(false);
        window.setTimeout(() => {
          const cur = recRef.current;
          if (cur) runAnalysis(cur, 2);
        }, 4000);
        return;
      }
    }
    inFlightSince.current = null;
    setRunning(false);
  };

  // Is a refresh both wanted and allowed right now?
  //
  // "Allowed" used to be `!running`. That locked the page permanently: open
  // it, let the phone lock while a refresh is in flight, and iOS freezes the
  // request — and with it the timer behind the 30-second timeout. `running`
  // stayed true, and both the 5-minute tick and the return-to-tab handler
  // checked it and did nothing, for as long as the page stayed open. A user
  // who opened GOOGL at 13:00 and looked again at 17:00 saw the 13:00
  // analysis. Now an in-flight request older than 45 seconds of wall-clock
  // time is treated as dead, which a frozen timer cannot fake.
  const refreshIfStale = (maxAgeMs: number) => {
    const cur = recRef.current;
    if (!cur) return;
    const since = inFlightSince.current;
    if (since !== null && Date.now() - since < 45_000) return;
    const ta = cur.technical_analysis as TechnicalAnalysis | null;
    const age = ta?.analysis_timestamp
      ? Date.now() - new Date(ta.analysis_timestamp).getTime()
      : Infinity;
    if (age > maxAgeMs) runAnalysis(cur);
  };

  useEffect(() => {
    if (!id) return;
    setLoading(true);
    recommendationsApi.getRecommendation(Number(id)).then(data => {
      setRec(data);
      setLoading(false);
      const ta = data.technical_analysis as TechnicalAnalysis | null;
      const hasFailed = ta?.error || ta?.signal_reasoning?.includes("Analysis failed") || ta?.signal_reasoning?.includes("No current price");
      const hasNoData = ta && (!ta.analysis_breakdown || ta.analysis_breakdown.length === 0) && ta.technical_score === 50;
      const isStaticOnly = ta && (ta as any).data_source === "info_derived";
      const missingChart = ta && (!(ta as any).price_history || (ta as any).price_history.length === 0);
      // Stale: technical state moves fast — auto-refresh if the stored
      // snapshot is older than 5 minutes (TA is free; the signal on screen
      // should never lag a flip the scanner already alerted about)
      const STALE_MS = 5 * 60 * 1000;
      const isStale = ta?.analysis_timestamp
        ? Date.now() - new Date(ta.analysis_timestamp).getTime() > STALE_MS
        : false;
      if (!ta || hasFailed || hasNoData || isStaticOnly || missingChart || isStale) runAnalysis(data);
    }).catch(() => navigate("/recommendations"));
  }, [id]);

  // Live view: every 5 minutes while open. The age check makes the tick
  // cheap when nothing is stale.
  useEffect(() => {
    const timer = window.setInterval(() => refreshIfStale(4.5 * 60 * 1000), 5 * 60 * 1000);
    return () => window.clearInterval(timer);
  }, []);

  // Coming back. Mobile browsers freeze timers in background tabs, so the
  // tick above cannot be relied on after the phone has slept; refresh the
  // moment the page is visible again. pageshow covers the back-forward cache,
  // where Safari restores a page without firing visibilitychange.
  useEffect(() => {
    const onReturn = () => {
      if (document.visibilityState === "visible") refreshIfStale(5 * 60 * 1000);
    };
    document.addEventListener("visibilitychange", onReturn);
    window.addEventListener("focus", onReturn);
    window.addEventListener("pageshow", onReturn);
    return () => {
      document.removeEventListener("visibilitychange", onReturn);
      window.removeEventListener("focus", onReturn);
      window.removeEventListener("pageshow", onReturn);
    };
  }, []);


  if (loading) {
    return (
      <div className="flex items-center justify-center h-64">
        <div className="animate-spin rounded-full h-10 w-10 border-b-2 border-blue-500" />
      </div>
    );
  }
  if (!rec) return null;

  const ta      = rec.technical_analysis as TechnicalAnalysis | null;
  const isShort = rec.recommendation_type === RecommendationType.SELL || rec.recommendation_type === RecommendationType.STRONG_SELL;
  const signal  = ta?.timing_signal ?? "WAIT";
  const ss      = SIG[signal] ?? SIG.WAIT;
  const score   = ta?.technical_score ?? 50;
  const entry   = rec.current_price_at_recommendation ?? ta?.current_price ?? 0;
  // "Price at analysis" is the price when THIS analysis ran, not when the
  // recommendation was approved. The header showed GOOGL at $344.72 — its
  // price on 1 September — beside an analysis stamped 5 October, and the
  // risk/reward beside it (1.7×) was computed from that September price
  // rather than from what a buyer pays today. Same correction as the feed
  // card: measure from the analysed price, say "near the stop" when it is
  // within 3%, and cap the figure where it stops meaning anything.
  const analysedPrice = ta?.current_price ?? entry;
  // An archived call: its direction, target, stop and confidence are not
  // shown, as on its card. The technical reading itself is current.
  const archived = !!rec.archived;
  const rrRatio = (() => {
    if (archived) return null;
    const tgt = rec.target_price, stp = rec.stop_loss, px = analysedPrice;
    if (!tgt || !stp || !px) return null;
    const hitTarget = isShort ? px <= tgt : px >= tgt;
    const hitStop   = isShort ? px >= stp : px <= stp;
    if (hitTarget) return "TARGET";
    if (hitStop) return "STOP";
    const risk = Math.abs(px - stp);
    if (risk / px < 0.03) return "AT_STOP";
    const r = Math.abs(tgt - px) / risk;
    return r > 10 ? "10+" : r.toFixed(1);
  })();

  const breakdown     = ta?.analysis_breakdown ?? [];
  const fib           = ta?.fibonacci_levels;
  const wyckoff       = ta?.wyckoff_phase ? (WYCKOFF_LABEL[ta.wyckoff_phase] ?? WYCKOFF_LABEL.UNKNOWN) : null;
  const candlesticks  = ta?.candlestick_patterns ?? [];
  const chartPatterns = ta?.chart_patterns ?? [];

  return (
    <div dir="ltr" className="max-w-7xl mx-auto space-y-4 font-mono">

      {/* Breadcrumb */}
      <div className="flex items-center justify-between">
        <Link to={`/research/${rec.id}`} className="text-xs text-gray-500 hover:text-gray-300 tracking-widest">
          ← RESEARCH · {rec.symbol}
        </Link>
        <span className="text-xs text-gray-700">
          {ta?.analysis_timestamp ? (() => {
            // The age, not only the clock time. A bare timestamp left the
            // reader to notice that 1:05 PM was four hours ago; the age says
            // it, and turns orange once the snapshot is older than a scan
            // cycle.
            const mins = Math.max(0, Math.round((Date.now() - new Date(ta.analysis_timestamp).getTime()) / 60000));
            const age = mins < 1 ? "just now" : mins < 60 ? `${mins} min ago` : `${Math.round(mins / 60)} h ago`;
            return (
              <>
                {new Date(ta.analysis_timestamp).toLocaleString(locale)}
                <span className={mins > 35 ? "text-orange-400" : ""}> · {running ? "updating…" : age}</span>
              </>
            );
          })() : ""}
        </span>
      </div>

      {archived && (
        <div dir="auto" className="bg-gray-900 border border-gray-700 rounded-xl px-4 py-3 text-sm text-gray-300 leading-relaxed font-sans">
          📁 {t("The technical analysis here is current. The older research on this stock is archived, so its conclusion, target and stop are not shown.",
                "הניתוח הטכני כאן עדכני. המחקר הישן על המניה נמצא בארכיון, ולכן המסקנה, היעד והסטופ שלו לא מוצגים.")}
        </div>
      )}

      {/* Where the stock stands, in the place of a signal and a score. */}
      {newLook && (
        <div className="bg-gray-900 rounded-2xl border border-gray-800 p-5 font-sans">
          <p className="text-lg font-bold mb-3 text-start" dir="ltr">{rec.symbol} <span className="text-sm font-normal text-gray-400">{rec.asset_name ?? ""}</span></p>
          {situation ? <SituationView s={situation} />
            : <p dir="auto" className="text-sm text-gray-400">{situation === undefined ? t("Loading...", "טוען...") : t("There is no year of prices for this stock.", "אין שנה של מחירים למניה הזאת.")}</p>}
        </div>
      )}

      {!newLook && (<>
      {/* Signal Banner */}
      <div className={`rounded-2xl border ${ss.border} ${ss.bg} overflow-hidden`}>
        <div className="flex items-center justify-between px-5 py-2.5 bg-black/20 border-b border-white/5">
          <span className="text-xs text-gray-500 tracking-widest">
            TECHNICAL ANALYSIS · {rec.symbol} · {rec.asset_name ?? ""}
          </span>
          <span className={`text-xs px-2 py-0.5 rounded border font-bold ${ss.border} ${ss.text}`}>
            {timingLabel(t, signal)}
          </span>
        </div>
        <div className="px-5 py-4 flex flex-wrap items-center gap-6">
          <div className="flex items-center gap-4">
            <div className={`w-1.5 h-12 rounded-full ${ss.bar}`} />
            <div>
              <p className={`text-4xl font-black tracking-widest ${ss.text}`}>{timingLabel(t, signal)}</p>
              <p className="text-xs text-gray-500 mt-0.5 tracking-wider">
                {ta?.signal_strength ?? "—"} · {ta?.data_source === "info_derived" ? "STATIC ANALYSIS" : ta?.data_bars ? `${ta.data_bars} BARS` : "PENDING"}
              </p>
            </div>
          </div>
          <div className="flex gap-8 ml-auto">
            {rrRatio && (
              <div className="text-center">
                <p className="text-xs text-gray-600 tracking-widest">{t("RISK / REWARD", "סיכוי מול סיכון")}</p>
                {rrRatio === "TARGET" || rrRatio === "STOP" || rrRatio === "AT_STOP" ? (
                  <p className="text-sm font-bold text-orange-400 mt-1">
                    {rrRatio === "TARGET" ? "TARGET HIT" : rrRatio === "STOP" ? "PAST STOP" : "NEAR STOP"}
                  </p>
                ) : (
                  <p className="text-2xl font-bold text-white">{rrRatio}<span className="text-gray-500 text-base">×</span></p>
                )}
              </div>
            )}
            <div className="text-center">
              <p className="text-xs text-gray-600 tracking-widest">{t("TECH SCORE", "ציון טכני")}</p>
              <p className={`text-2xl font-bold ${score >= 62 ? "text-green-400" : score <= 38 ? "text-red-400" : "text-yellow-400"}`}>
                {score.toFixed(0)}<span className="text-gray-600 text-sm">/100</span>
              </p>
            </div>
            {analysedPrice > 0 && (
              <div className="text-center">
                <p className="text-xs text-gray-600 tracking-widest">{t("PRICE AT ANALYSIS", "מחיר בעת הניתוח")}</p>
                <p className="text-2xl font-bold text-white">${analysedPrice.toFixed(2)}</p>
              </div>
            )}
          </div>
        </div>
        <div className="px-5 pb-4">
          <div className="h-1 bg-gray-800/60 rounded-full overflow-hidden">
            <div className={`h-1 rounded-full ${ss.bar}`} style={{ width: `${score}%` }} />
          </div>
        </div>
      </div>

      {/* Why the signal is not what the score alone would say. The score
          and the label can disagree on purpose (gates.py on the server):
          without this line a reader sees "60/100 · WAIT" and assumes a bug. */}
      {/* The signal goes against a clear trend. It used to be held at WAIT;
          a month of outcomes showed that block was wrong, so it is said
          rather than enforced. */}
      {ta?.trend_warning && (
        <div className="rounded-xl border border-orange-800/40 bg-orange-950/30 px-4 py-3 text-sm text-orange-200">
          {ta.trend_warning.rule === "DOWNTREND"
            ? t("Technically positive against the main trend: the stock is in a downtrend, so the risk is higher.",
                "המצב הטכני חיובי, אבל המניה במגמת ירידה, ולכן הסיכון גבוה יותר.")
            : t("Technically negative against the main trend: the stock is in an uptrend.",
                "המצב הטכני שלילי, אבל המניה במגמת עלייה.")}
        </div>
      )}
      {ta?.signal_gate && (() => {
        const text = gateText(t, ta.signal_gate);
        if (!text) return null;
        return (
          <div className="bg-orange-950/20 border border-orange-800/30 rounded-xl px-5 py-3 text-xs text-orange-300 leading-relaxed font-sans" dir="auto">
            {text}
          </div>
        );
      })()}
      </>)}

      {running && (
        <div className="bg-blue-950/30 border border-blue-800/30 rounded-xl px-5 py-3 text-xs text-blue-400 tracking-wider flex items-center gap-3">
          <div className="animate-spin w-3 h-3 border border-blue-400 border-t-transparent rounded-full" />
          {t("Updating the technical analysis…", "מעדכן את הניתוח הטכני…")}
        </div>
      )}

      {!running && runFailed && (
        <div className="bg-amber-950/30 border border-amber-800/40 rounded-xl px-5 py-3 text-xs text-amber-300 flex items-center justify-between gap-3">
          <span>{t("Could not refresh the analysis. What is shown may be out of date.", "לא ניתן היה לעדכן את הניתוח. ייתכן שהמוצג אינו עדכני.")}</span>
          <button onClick={() => rec && runAnalysis(rec)} className="text-amber-200 hover:text-white underline shrink-0">{t("Try again", "נסה שוב")}</button>
        </div>
      )}

      {!running && ta?.error && (
        <div className="bg-red-950/20 border border-red-800/30 rounded-xl px-5 py-3 text-xs text-red-400 tracking-wider flex items-center justify-between">
          <span>⚠ {t("The previous analysis failed: {error}", "הניתוח הקודם נכשל: {error}", { error: ta.error })}</span>
          <button onClick={() => rec && runAnalysis(rec)} className="ml-4 text-red-300 hover:text-white underline">{t("RE-RUN", "הרץ שוב")}</button>
        </div>
      )}

      {/* Candlestick chart — full width above grid */}
      {ta && <CandlestickChart ta={newLook ? withLevels(ta, situation) : ta} symbol={rec.symbol} />}

      {newLook && (
        <div dir={dir} className="font-sans text-start">
          <button onClick={() => setDetails(!details)} aria-expanded={details} className="text-sm text-blue-400 hover:text-blue-300">
            {t("All the indicators", "כל המדדים")} <span aria-hidden className="text-xs">{details ? "▲" : "▼"}</span>
          </button>
          {details && (
            <p className="mt-2 text-sm text-gray-400 leading-relaxed">
              {t("Tested over eight years, these did not tell which stocks would rise. They are here for whoever wants to see them.",
                 "בבדיקה על שמונה שנים המדדים האלה לא ידעו להגיד אילו מניות יעלו. הם כאן למי שרוצה לראות אותם.")}
            </p>
          )}
        </div>
      )}

      {(!newLook || details) && (<>
      {/* Main grid */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">

        {/* LEFT: range bar + chart + module list */}
        <div className="lg:col-span-2 space-y-4">

          {/* 52-week range */}
          <div className="bg-gray-900 rounded-2xl border border-gray-800 p-5">
            <p className="text-xs text-gray-600 tracking-widest mb-4">52-WEEK RANGE POSITION</p>
            {ta ? <RangeBar ta={ta} /> : <p className="text-xs text-gray-700 text-center py-4">Awaiting analysis…</p>}
          </div>

          {ta && <ShadowPanel ta={ta} />}

          {/* Score breakdown chart */}
          {breakdown.length > 0 && (
            <div className="bg-gray-900 rounded-2xl border border-gray-800 p-5">
              <p className="text-xs text-gray-600 tracking-widest mb-4">SIGNAL BREAKDOWN · SCORE IMPACT PER MODULE</p>
              <BreakdownChart items={breakdown} />
            </div>
          )}

          {/* Module list */}
          {breakdown.length > 0 ? (
            <div className="bg-gray-900 rounded-2xl border border-gray-800 overflow-hidden">
              <div className="px-5 py-3 border-b border-gray-800">
                <p className="text-xs text-gray-500 tracking-widest">{breakdown.length} ANALYSIS MODULES RUN</p>
              </div>
              {breakdown.map((mod, i) => <ModuleCard key={i} mod={mod} />)}
            </div>
          ) : ta && (
            <div className="bg-gray-900 rounded-2xl border border-gray-800 p-5">
              <p className="text-xs text-gray-600 tracking-widest mb-3">{t("REASONING", "נימוק")}</p>
              <p className="text-xs text-gray-400 leading-relaxed">{ta.signal_reasoning || "No reasoning available"}</p>
            </div>
          )}
        </div>

        {/* RIGHT: trade params + patterns + fib + levels */}
        <div className="space-y-4">

          {/* Trade parameters */}
          {!archived && <div className="bg-gray-900 rounded-2xl border border-gray-800 overflow-hidden">
            <div className="px-4 py-2.5 border-b border-gray-800">
              <p className="text-xs text-gray-600 tracking-widest">{t("TRADE PARAMETERS", "פרמטרי עסקה")}</p>
            </div>
            <div className="divide-y divide-gray-800/50">
              {[
                { label: t("DIRECTION", "כיוון"),  value: isShort ? t("Short", "שורט") : t("Long", "לונג"),                        cls: isShort ? "text-red-400" : "text-green-400" },
                { label: t("ENTRY", "כניסה"),      value: entry > 0 ? `$${entry.toFixed(2)}` : "—",          cls: "text-white" },
                { label: t("TARGET", "יעד"),     value: rec.target_price ? `$${rec.target_price.toFixed(2)}` : "—", cls: "text-green-400" },
                { label: t("STOP", "סטופ"),       value: rec.stop_loss ? `$${rec.stop_loss.toFixed(2)}` : "—",       cls: "text-red-400" },
                { label: "R:R",        value: rrRatio ? `${rrRatio}×` : "—",                     cls: "text-white" },
                { label: t("CONFIDENCE", "ביטחון"), value: `${rec.confidence_score.toFixed(0)}%`,              cls: "text-blue-400" },
              ].map(r => (
                <div key={r.label} className="flex items-center justify-between px-4 py-2.5 text-xs">
                  <span className="text-gray-600 tracking-wider">{r.label}</span>
                  <span className={`font-bold ${r.cls}`}>{r.value}</span>
                </div>
              ))}
            </div>
          </div>}

          {/* Wyckoff */}
          {wyckoff && ta && (
            <div className={`rounded-2xl border p-4 ${wyckoff.color}`}>
              <p className="text-xs tracking-widest mb-2 opacity-60">WYCKOFF METHOD · MARKET PHASE</p>
              {/* Phase cycle indicator */}
              <div className="flex items-center gap-1 mb-3">
                {(["ACCUMULATION","MARKUP","DISTRIBUTION","MARKDOWN"] as const).map(ph => (
                  <div key={ph} className="flex-1 flex flex-col items-center gap-1">
                    <div className={`h-2 w-full rounded-full transition-all ${
                      ph === ta.wyckoff_phase
                        ? (ph === "ACCUMULATION" || ph === "MARKUP" ? "bg-green-400" : "bg-red-400")
                        : "bg-white/10"
                    }`} />
                    <span className={`text-[9px] tracking-widest ${ph === ta.wyckoff_phase ? "opacity-80" : "opacity-20"}`}>
                      {ph.slice(0, 4)}
                    </span>
                  </div>
                ))}
              </div>
              <p className="font-black text-base tracking-widest mb-2">{wyckoff.label}</p>
              <p className="text-xs opacity-60 leading-relaxed mb-3">{wyckoff.desc}</p>
              {/* Key metrics */}
              <div className="grid grid-cols-2 gap-2 text-xs border-t border-white/10 pt-3">
                {ta.ma_trend && (
                  <div>
                    <p className="opacity-40 tracking-wider mb-0.5">{t("MA ALIGNMENT", "מצב הממוצעים הנעים")}</p>
                    <p className={`font-bold ${ta.ma_trend === "BULLISH" ? "text-green-400" : "text-red-400"}`}>{stateLabel(t, ta.ma_trend)}</p>
                  </div>
                )}
                {ta.ma_50 && ta.current_price && (
                  <div>
                    <p className="opacity-40 tracking-wider mb-0.5">PRICE vs MA50</p>
                    <p className={`font-bold ${ta.current_price > ta.ma_50 ? "text-green-400" : "text-red-400"}`}>
                      {ta.current_price > ta.ma_50 ? `+${((ta.current_price/ta.ma_50-1)*100).toFixed(1)}% ABOVE` : `-${((1-ta.current_price/ta.ma_50)*100).toFixed(1)}% BELOW`}
                    </p>
                  </div>
                )}
                {ta.golden_cross && <div><p className="opacity-40 tracking-wider mb-0.5">{t("CROSS", "חצייה")}</p><p className="font-bold text-green-400">{t("GOLDEN ✓", "צלב זהב ✓")}</p></div>}
                {ta.death_cross  && <div><p className="opacity-40 tracking-wider mb-0.5">{t("CROSS", "חצייה")}</p><p className="font-bold text-red-400">{t("DEATH ✓", "צלב מוות ✓")}</p></div>}
                {ta.volume_ratio != null && (
                  <div>
                    <p className="opacity-40 tracking-wider mb-0.5">{t("VOLUME RATIO", "יחס מחזור")}</p>
                    <p className={`font-bold ${ta.volume_ratio > 1.2 ? "text-green-400" : ta.volume_ratio < 0.8 ? "text-red-400" : "opacity-70"}`}>
                      {ta.volume_ratio.toFixed(2)}× avg
                    </p>
                  </div>
                )}
              </div>
            </div>
          )}

          {/* Elliott Wave */}
          {ta?.elliott_wave && ta.elliott_wave.wave_label !== "UNKNOWN" && (() => {
            const ew = ta.elliott_wave!;
            const isBull = ew.score_hint === "BULLISH" || ew.wave_label === "WAVE_3" || ew.wave_label === "WAVE_C";
            const isBear = ew.score_hint === "BEARISH" || ew.wave_label === "WAVE_A" || ew.wave_label === "WAVE_B" || ew.wave_label === "WAVE_5";
            const color = isBull ? "border-green-700/40 bg-green-900/15 text-green-300" : isBear ? "border-red-700/40 bg-red-900/15 text-red-300" : "border-gray-700 bg-gray-800/30 text-gray-400";
            const waveLabels = ["WAVE_1","WAVE_2_or_4","WAVE_3","WAVE_5","WAVE_A","WAVE_B","WAVE_C"];
            return (
              <div className={`rounded-2xl border p-4 ${color}`}>
                <p className="text-xs tracking-widest mb-2 opacity-60">ELLIOTT WAVE THEORY · SIMPLIFIED</p>
                {/* Wave position pills */}
                <div className="flex items-center gap-1 mb-3">
                  {(["W1","W2/4","W3","W5"] as const).map((w, i) => {
                    const active = (i === 0 && ew.wave_label === "WAVE_1") || (i === 1 && ew.wave_label === "WAVE_2_or_4") || (i === 2 && ew.wave_label === "WAVE_3") || (i === 3 && ew.wave_label === "WAVE_5");
                    return <div key={w} className={`flex-1 flex flex-col items-center gap-1`}>
                      <div className={`h-2 w-full rounded-full ${active ? "bg-current opacity-90" : "opacity-15 bg-white"}`} />
                      <span className={`text-[9px] tracking-widest ${active ? "opacity-80" : "opacity-20"}`}>{w}</span>
                    </div>;
                  })}
                  <div className="w-px h-6 bg-white/10 mx-1" />
                  {(["A","B","C"] as const).map(w => {
                    const active = ew.wave_label === `WAVE_${w}`;
                    return <div key={w} className="flex-1 flex flex-col items-center gap-1">
                      <div className={`h-2 w-full rounded-full ${active ? "bg-current opacity-90" : "opacity-15 bg-white"}`} />
                      <span className={`text-[9px] tracking-widest ${active ? "opacity-80" : "opacity-20"}`}>{w}</span>
                    </div>;
                  })}
                </div>
                <p className="font-black text-base tracking-widest mb-1">{ew.wave_label.replace(/_/g, " ")}</p>
                <p className="text-xs opacity-70 leading-relaxed mb-3">{ew.detail}</p>
                <div className="flex items-center justify-between text-xs border-t border-white/10 pt-2 opacity-60">
                  <span>Phase: <span className="font-bold">{ew.phase.replace(/_/g, " ")}</span></span>
                  <span>Confidence: <span className={`font-bold ${ew.confidence === "MODERATE" ? "text-yellow-400" : "text-gray-500"}`}>{ew.confidence}</span></span>
                  {ew.pivot_count && <span>{ew.pivot_count} pivots</span>}
                </div>
              </div>
            );
          })()}

          {/* Candlestick patterns */}
          {candlesticks.length > 0 && (
            <div className="bg-gray-900 rounded-2xl border border-gray-800 p-4">
              <p className="text-xs text-gray-600 tracking-widest mb-3">{t("CANDLESTICK PATTERNS", "תבניות נרות")}</p>
              <div className="flex flex-wrap gap-1.5">
                {candlesticks.map(p => (
                  <span key={p} className={`text-xs px-2 py-1 rounded border font-bold tracking-wider ${
                    p.includes("BULL") || p.includes("HAMMER") || p.includes("MORNING") || p.includes("WHITE")
                      ? "bg-green-950/40 text-green-400 border-green-900/40"
                      : p.includes("BEAR") || p.includes("SHOOTING") || p.includes("EVENING") || p.includes("CROW")
                      ? "bg-red-950/40 text-red-400 border-red-900/40"
                      : "bg-gray-800/60 text-gray-400 border-gray-700/40"
                  }`}>
                    {p.replace(/_/g, " ")}
                  </span>
                ))}
              </div>
            </div>
          )}

          {/* Chart patterns */}
          {chartPatterns.length > 0 && (
            <div className="bg-gray-900 rounded-2xl border border-gray-800 p-4">
              <p className="text-xs text-gray-600 tracking-widest mb-3">CHART PATTERNS · {chartPatterns.length} DETECTED</p>
              <div className="space-y-2">
                {REVERSAL_UP.some((x) => chartPatterns.includes(x)) && REVERSAL_DOWN.some((x) => chartPatterns.includes(x)) && (
                  <p dir="auto" className="text-xs text-amber-300 font-sans leading-relaxed">
                    {t("Patterns pointing in opposite directions were found, so together they give no clear direction.",
                       "נמצאו תבניות סותרות, ולכן יחד הן לא מצביעות על כיוון ברור.")}
                  </p>
                )}
                {chartPatterns.map(p => {
                  const isBull = BULL_PATTERNS.has(p);
                  const isBear = BEAR_PATTERNS.has(p);
                  const desc: Record<string, string> = {
                    UPTREND_20D:       "Price rising consistently over 20 sessions",
                    DOWNTREND_20D:     "Sustained selling pressure over 20 sessions",
                    CONSOLIDATION_20D: "Price coiling in a tight range — breakout imminent",
                    GOLDEN_CROSS:      "MA50 crossed above MA200 — major bull signal",
                    DEATH_CROSS:       "MA50 crossed below MA200 — major bear signal",
                    NEAR_52W_HIGH:     "Extended near yearly high — momentum but watch for exhaustion",
                    NEAR_52W_LOW:      "Near yearly low — potential reversal / value zone",
                    OVERBOUGHT:        "RSI > 70 — pullback risk increasing",
                    OVERSOLD:          "RSI < 30 — bounce zone, potential reversal",
                    HIGH_VOLUME_DAY:   "Volume spike detected — institutional activity",
                    BREAKOUT_HIGH:     "Broke above resistance on elevated volume",
                    BREAKDOWN_LOW:     "Broke below support — momentum turning bearish",
                    HEAD_AND_SHOULDERS: "Three peaks, the middle one highest — bearish reversal",
                    INVERSE_HEAD_AND_SHOULDERS: "Three lows, the middle one lowest — bullish reversal",
                    DOUBLE_TOP:        "Two similar peaks — bearish reversal",
                    DOUBLE_BOTTOM:     "Two similar lows — bullish reversal",
                  };
                  return (
                    <div key={p} className={`flex items-start gap-3 px-3 py-2.5 rounded-lg border ${
                      isBull ? "bg-green-950/20 border-green-900/30" : isBear ? "bg-red-950/20 border-red-900/30" : "bg-gray-800/40 border-gray-700/30"
                    }`}>
                      <span className={`text-lg leading-none mt-0.5 ${isBull ? "text-green-500" : isBear ? "text-red-500" : "text-gray-500"}`}>
                        {isBull ? "▲" : isBear ? "▼" : "◆"}
                      </span>
                      <div>
                        <p className={`text-xs font-bold tracking-wider mb-0.5 ${isBull ? "text-green-400" : isBear ? "text-red-400" : "text-gray-400"}`}>
                          {p.replace(/_/g, " ")}
                        </p>
                        <p className="text-xs text-gray-600 leading-relaxed">{desc[p] ?? "Pattern detected in recent price action"}</p>
                      </div>
                      <span className={`ml-auto text-xs font-bold flex-shrink-0 ${isBull ? "text-green-600" : isBear ? "text-red-600" : "text-gray-600"}`}>
                        {stateLabel(t, isBull ? "BULLISH" : isBear ? "BEARISH" : "NEUTRAL")}
                      </span>
                    </div>
                  );
                })}
              </div>
            </div>
          )}

          {/* Price levels */}
          {ta && (ta.support_levels?.length > 0 || ta.resistance_levels?.length > 0) && (
            <div className="bg-gray-900 rounded-2xl border border-gray-800 p-4">
              <p className="text-xs text-gray-600 tracking-widest mb-3">{t("KEY LEVELS", "רמות מפתח")}</p>
              <PriceLevels ta={ta} />
            </div>
          )}

          {/* Fibonacci */}
          {fib && (
            <div className="bg-gray-900 rounded-2xl border border-gray-800 p-4">
              <p className="text-xs text-gray-600 tracking-widest mb-3">{t("FIBONACCI RETRACEMENT", "תיקון פיבונאצ'י")}</p>
              <FibPanel fib={fib} current={ta?.current_price ?? entry} />
            </div>
          )}

          {/* Re-run */}
          <button
            onClick={() => rec && runAnalysis(rec)}
            disabled={running}
            className="w-full border border-gray-700 hover:border-gray-500 text-gray-400 hover:text-gray-200 rounded-xl py-3 text-xs tracking-widest disabled:opacity-40 transition-colors"
          >
            ⟳ {running ? t("Analyzing...", "מנתח...") : t("RE-RUN", "הרץ שוב")}
          </button>
        </div>
      </div>
      </>)}

      {/* Action buttons */}
      <div className="grid grid-cols-2 gap-4">
        <div className="flex items-stretch [&>button]:w-full [&>button]:py-4 [&>button]:rounded-2xl [&>span]:self-center">
          <FollowButton symbol={rec.symbol} size="lg" />
        </div>
        <Link
          to={`/research/${rec.id}`}
          className="py-4 rounded-2xl border border-gray-700 hover:border-gray-500 text-gray-300 text-sm tracking-widest text-center font-bold transition-colors flex items-center justify-center"
        >
          {t("RESEARCH →", "מחקר ←")}
        </Link>
      </div>

      <p dir="auto" className="text-[11px] text-gray-500 text-center leading-relaxed font-sans">
        {t("This service provides information and analysis only. It is not personal investment advice or a recommendation to trade.", "המערכת מספקת מידע וניתוח בלבד ואינה מהווה ייעוץ השקעות אישי. אין באמור המלצה לביצוע פעולה בניירות ערך.")}
      </p>

    </div>
  );
};

export default TechnicalAnalysisPage;
