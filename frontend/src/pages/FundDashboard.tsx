import React, { useEffect, useState, useCallback, useRef } from "react";
import UserStatsPanel from "../components/Admin/UserStatsPanel";
import SignalBacktestPanel from "../components/Admin/SignalBacktestPanel";
import EvidencePanel from "../components/Admin/EvidencePanel";
import ExperimentPanel from "../components/Admin/ExperimentPanel";
import DuelPanel from "../components/Admin/DuelPanel";
import ExplanationsPanel from "../components/Admin/ExplanationsPanel";
import MonthlyListPanel from "../components/Admin/MonthlyListPanel";
import EvidenceTestPanel from "../components/Admin/EvidenceTestPanel";
import QualityTestsPanel from "../components/Admin/QualityTestsPanel";
import OutcomeAuditPanel from "../components/Admin/OutcomeAuditPanel";
import { useT, useLocale } from "../i18n/t";
import { Link } from "react-router-dom";
import { useAppDispatch, useAppSelector } from "../store";
import { fetchRecommendations } from "../store/slices/notificationsSlice";
import { marketApi, authApi } from "../api/client";
import { UniverseStats, UniversePool, ScreenerStatus, RecommendationType } from "../types";
import PerformanceDashboard from "../components/Performance/PerformanceDashboard";
import EarningsCalendar from "../components/EarningsCalendar";
import SectorDashboard from "../components/SectorDashboard";
import StockComparison from "../components/StockComparison";
import PerformanceComparisonChart from "../components/Charts/PerformanceComparisonChart";
import PerformanceTimelineChart from "../components/Charts/PerformanceTimelineChart";

/** The live positive analyses, three at first. */
const SignalSummaryCard: React.FC<{
  title: string;
  recs: any[];
  subtitle: string;
  isHe: boolean;
}> = ({ title, recs, subtitle, isHe }) => {
  const t = useT();
  const locale = useLocale();
  const [expanded, setExpanded] = useState(false);
  const COLLAPSED = 3;
  const visible = expanded ? recs : recs.slice(0, COLLAPSED);
  const c = { border: "border-green-900/40", dot: "bg-green-400", label: "text-green-300", num: "text-green-400", pct: "text-green-400" };

  return (
    <div className={`bg-gray-900 rounded-2xl p-5 border ${c.border}`}>
      <div className="flex items-center gap-2 mb-3">
        <span className={`w-2.5 h-2.5 ${c.dot} rounded-full`} />
        <p className={`text-sm font-medium ${c.label}`}>{title}</p>
      </div>
      <p className={`text-3xl font-bold ${c.num}`}>{recs.length}</p>
      <p className="text-xs text-gray-400 mt-1">{subtitle}</p>

      <div className={expanded ? "max-h-72 overflow-y-auto pe-1" : ""}>
        {visible.map((r) => (
          <Link
            key={r.id}
            to={`/research/${r.id}`}
            className="flex items-center justify-between mt-2 text-xs text-gray-300 hover:text-white"
          >
            <span className="font-mono font-bold">{r.symbol}</span>
            <span className={c.pct}>{r.confidence_score.toFixed(0)}%</span>
          </Link>
        ))}
      </div>

      {recs.length > COLLAPSED && (
        <button
          onClick={() => setExpanded((v) => !v)}
          className="mt-2 text-xs text-blue-400 hover:text-blue-300 underline"
        >
          {expanded
            ? (t("Show less", "הצג פחות"))
            : t("Show all {n}", "הצג את כל {n} ההמלצות", { n: recs.length })}
        </button>
      )}
    </div>
  );
};

const FundDashboard: React.FC = () => {
  const t = useT();
  const locale = useLocale();
  const dispatch = useAppDispatch();
  const { recommendations } = useAppSelector((s) => s.notifications);
  const { user } = useAppSelector((s) => s.auth);
  const isHe = user?.preferred_language === "he";

  const [universeStats, setUniverseStats] = useState<UniverseStats | null>(null);
  const [screenerRunning, setScreenerRunning] = useState(false);
  const [screenerResult, setScreenerResult] = useState<any>(null);
  const [screenerStatus, setScreenerStatus] = useState<ScreenerStatus | null>(null);
  const screenerWasRunning = useRef(false);
  const [pool, setPool] = useState<UniversePool | null>(null);
  const [poolOpen, setPoolOpen] = useState(false);
  const [poolLoading, setPoolLoading] = useState(false);
  const [universeLoading, setUniverseLoading] = useState(false);
  const [universeResult, setUniverseResult] = useState<any>(null);
  const [scanRunning, setScanRunning] = useState(false);
  const [scanResult, setScanResult] = useState<any>(null);
  const [scanStatus, setScanStatus] = useState<any>(null);
  const [earningsStatus, setEarningsStatus] = useState<any>(null);
  const [earningsChecking, setEarningsChecking] = useState(false);
  const [earningsCheckResult, setEarningsCheckResult] = useState<any>(null);
  const [batchResult, setBatchResult] = useState<any>(null);
  const [batchStarting, setBatchStarting] = useState(false);
  const [betaResult, setBetaResult] = useState<string | null>(null);
  const [demoAccount, setDemoAccount] = useState<{ email: string; password: string; label: string; already_existed: boolean } | null>(null);
  const [demoBusy, setDemoBusy] = useState(false);
  const [demoLabel, setDemoLabel] = useState("");
  const [demoCopied, setDemoCopied] = useState(false);
  const [staleResult, setStaleResult] = useState<string | null>(null);
  const [pause, setPause] = useState<Awaited<ReturnType<typeof marketApi.getAnalysesPause>> | null>(null);
  const [pauseBusy, setPauseBusy] = useState(false);
  const [taScan, setTaScan] = useState<Awaited<ReturnType<typeof marketApi.getTaScanDiagnostics>> | null>(null);
  const [schedState, setSchedState] = useState<any>(null);
  const [sigSymbol, setSigSymbol] = useState("");
  const [sigState, setSigState] = useState<any>(null);
  const [outcomes, setOutcomes] = useState<any>(null);
  const [tgDiag, setTgDiag] = useState<any>(null);
  useEffect(() => {
    marketApi.getAlertOutcomes().then(setOutcomes).catch(() => setOutcomes({ load_error: true }));
  }, []);
  const checkSignalState = async () => {
    if (!sigSymbol.trim()) return;
    try { setSigState(await marketApi.getSignalState(sigSymbol.trim().toUpperCase())); }
    catch (e: any) { setSigState({ error: e?.response?.data?.detail || "Failed" }); }
  };
  useEffect(() => {
    let cancelled = false;
    const tick = async () => {
      try {
        const d = await marketApi.getTaScanDiagnostics();
        if (!cancelled) setTaScan(d);
        // Fetched alongside, because the scan's own heartbeat cannot explain
        // its own absence: a scan that has never completed has nothing to say
        // about why.
        const sched = await marketApi
          .getSchedulerState()
          .catch(() => ({ unreachable: true }));
        if (!cancelled) setSchedState(sched);
      } catch { /* admin only */ }
    };
    tick();
    const timer = window.setInterval(tick, 60_000);
    return () => { cancelled = true; window.clearInterval(timer); };
  }, []);

  const loadPause = async () => {
    try { setPause(await marketApi.getAnalysesPause()); } catch { /* admin only */ }
  };
  useEffect(() => { loadPause(); }, []);

  const handlePause = async (hours: number) => {
    setPauseBusy(true);
    try { await marketApi.pauseAnalyses(hours); await loadPause(); }
    catch (e: any) { alert(e?.response?.data?.detail || "Failed"); }
    setPauseBusy(false);
  };

  const handleResume = async () => {
    setPauseBusy(true);
    try { await marketApi.resumeAnalyses(); await loadPause(); }
    catch (e: any) { alert(e?.response?.data?.detail || "Failed"); }
    setPauseBusy(false);
  };
  const [staleBusy, setStaleBusy] = useState(false);
  const [cikBusy, setCikBusy] = useState(false);
  const [cikResult, setCikResult] = useState<string>("");
  const [diagSymbol, setDiagSymbol] = useState("GOOGL");
  const [diagResult, setDiagResult] = useState<any>(null);

  // The retirement runs daily at 06:00; this clears a card that has outlived
  // the 45-day policy now rather than leaving it in the feed until morning.

  const handleBackfillCiks = async () => {
    setCikBusy(true);
    setCikResult("");
    try {
      const r = await marketApi.backfillCiks();
      // Coverage, not just a count: "updated 0" at 100% means everything was
      // already filled, and at 0% means the SEC fetch failed. The same number
      // with opposite meanings is exactly what a status line must not hide.
      setCikResult(
        t("Updated {updated} · coverage {pct}% ({withCik}/{assets})",
          "עודכנו {updated} · כיסוי {pct}% ({withCik}/{assets})",
          { updated: r.updated ?? 0, pct: r.coverage_pct, withCik: r.with_cik, assets: r.assets }) +
          (r.reason === "sec_unavailable"
            ? t(" — the SEC fetch failed", " — ההורדה מה-SEC נכשלה")
            : "")
      );
    } catch (e: any) {
      setCikResult(e?.response?.data?.detail || (t("Failed", "נכשל")));
    }
    setCikBusy(false);
  };

  const handleDiagnose = async () => {
    setDiagResult(null);
    try {
      setDiagResult(await marketApi.diagnoseShareClasses(diagSymbol.trim().toUpperCase()));
    } catch (e: any) {
      setDiagResult({ error: e?.response?.data?.detail || "failed" });
    }
  };

  const handleRetireStale = async () => {
    setStaleBusy(true);
    try {
      const r = await marketApi.retireStaleRecommendations();
      // Say why nothing happened. A run that removes nothing because the
      // engine is down looks identical to one that found nothing to remove,
      // and the reader is left pressing the button again.
      const why = r.engine_down
        ? (t(" Nothing was retired because the analysis engine is down — a deliberate guard so an outage cannot empty the feed.", " לא הוסרו המלצות כי מנוע הניתוח למטה — זו הגנה מכוונת, כדי שתקלה לא תרוקן את הפיד."))
        : r.reason
          ? ` (${r.reason})`
          : "";
      setStaleResult(
        t("{expired} retired, {requeued} re-queued (of {stale} stale).",
          "{expired} המלצות הוסרו, {requeued} נשלחו לניתוח מחדש (מתוך {stale} ישנות).",
          { expired: r.expired ?? 0, requeued: r.requeued ?? 0, stale: r.stale ?? 0 }) + why
      );
      dispatch(fetchRecommendations({}));
    } catch (e: any) {
      setStaleResult(e?.response?.data?.detail || "Failed");
    }
    setStaleBusy(false);
  };
  const [demoList, setDemoList] = useState<Awaited<ReturnType<typeof authApi.listDemoAccounts>>>([]);

  // Handing a prospect the admin login would give them the diagnostics, the
  // scan triggers that cost real money, and a full export of every user's
  // data. This mints a plain client account instead.
  const loadDemoAccounts = async () => {
    try {
      setDemoList(await authApi.listDemoAccounts());
    } catch {
      /* admin-only; ignore for non-admins */
    }
  };

  useEffect(() => { loadDemoAccounts(); }, []);

  const handleCreateDemo = async () => {
    if (!demoLabel.trim()) return;
    setDemoBusy(true);
    try {
      setDemoCopied(false);
      setDemoAccount(await authApi.createDemoAccount(demoLabel.trim()));
      setDemoLabel("");
      await loadDemoAccounts();
    } catch (e: any) {
      alert(e?.response?.data?.detail || "Failed");
    }
    setDemoBusy(false);
  };

  const handleRevokeDemo = async (id: number, email: string) => {
    if (!window.confirm(t("Revoke access for {email}?", "לבטל את הגישה של {email}?", { email }))) return;
    try {
      await authApi.revokeDemoAccount(id);
      await loadDemoAccounts();
    } catch (e: any) {
      alert(e?.response?.data?.detail || "Failed");
    }
  };
  const [qStatus, setQStatus] = useState<Awaited<ReturnType<typeof marketApi.getQuarterlyStatus>> | null>(null);

  // Poll the sweep so progress is visible without pressing Refresh, and faster
  // while a batch is actually consuming the queue.
  useEffect(() => {
    let cancelled = false;
    const tick = async () => {
      try {
        const s = await marketApi.getQuarterlyStatus();
        if (!cancelled) setQStatus(s);
      } catch {
        /* keep the last known state */
      }
    };
    tick();
    const timer = window.setInterval(tick, 20_000);
    return () => { cancelled = true; window.clearInterval(timer); };
  }, []);
  const [betaStatus, setBetaStatus] = useState<{ running: boolean; done?: number; total?: number } | null>(null);
  const betaRunning = !!betaStatus?.running;

  const handleRequeueReporters = async () => {
    setBatchStarting(true);
    setBatchResult(null);
    try {
      const res = await marketApi.requeueReporters();
      setBatchResult({
        started: false,
        reason: res.requeued
          ? t("{requeued} reporting companies re-queued for analysis (of {needed} found). Queue: {queue}.",
              "{requeued} חברות שדיווחו הוחזרו לתור לניתוח מחדש (מתוך {needed} שנמצאו). התור: {queue}.",
              { requeued: res.requeued, needed: res.needed, queue: res.queue_len })
          : (res.reason || t("No companies need re-analysis", "לא נמצאו חברות שדורשות ניתוח מחדש")),
      });
      await loadEarningsStatus();
    } catch (e: any) {
      setBatchResult({ error: e?.response?.data?.detail || "Failed" });
    }
    setBatchStarting(false);
  };

  const handleRunQuarterlyBatch = async () => {
    setBatchStarting(true);
    setBatchResult(null);
    try {
      const res = await marketApi.runQuarterlyBatch();
      setBatchResult(res);
    } catch (e: any) {
      setBatchResult({ error: e?.response?.data?.detail || "Failed" });
    }
    setBatchStarting(false);
  };

  // Dashboard tab state
  const [activeTab, setActiveTab] = useState<"fund" | "performance" | "sectors" | "earnings" | "compare">("fund");
  const [archive, setArchive] = useState(false);

  // Paper trading state

  // Simulation state
  const [simSymbol, setSimSymbol] = useState("MU");
  const [simStep, setSimStep] = useState<Record<string, any>>({});
  const [simLoading, setSimLoading] = useState<Record<string, boolean>>({});

  useEffect(() => {
    dispatch(fetchRecommendations({}));
    loadUniverseStats();
    loadEarningsStatus();
    loadScreenerStatus();
  }, [dispatch]);

  // The screener runs for minutes in the background. Poll while it is running
  // so the panel shows live progress instead of an unexplained failure.
  useEffect(() => {
    if (!screenerStatus?.running) return;
    const id = setInterval(loadScreenerStatus, 5000);
    return () => clearInterval(id);
  }, [screenerStatus?.running]);

  const loadUniverseStats = async () => {
    try {
      const stats = await marketApi.getUniverseStats();
      setUniverseStats(stats);
    } catch {}
  };

  // Fetched on demand — the full pool is ~140 rows with a per-symbol analysis
  // lookup, not worth loading for everyone who opens the dashboard.
  const openPool = async () => {
    setPoolOpen(true);
    if (pool) return;
    setPoolLoading(true);
    try {
      setPool(await marketApi.getUniversePool());
    } catch {}
    setPoolLoading(false);
  };

  const loadScreenerStatus = async () => {
    try {
      const status = await marketApi.getScreenerStatus();
      setScreenerStatus(status);
      setScreenerRunning(status.running);
      if (!status.running) {
        if (status.error) setScreenerResult({ error: status.error });
        else if (status.result) setScreenerResult(status.result);
        // Only refresh the pool numbers on the run→done transition, so the
        // idle poll doesn't refetch stats on every mount.
        if (screenerWasRunning.current) await loadUniverseStats();
      }
      screenerWasRunning.current = status.running;
    } catch {}
  };

  const loadEarningsStatus = async () => {
    try {
      const status = await marketApi.getEarningsStatus();
      setEarningsStatus(status);
    } catch {}
  };

  const handleCheckEarningsNow = async () => {
    setEarningsChecking(true);
    setEarningsCheckResult(null);
    try {
      const result = await marketApi.checkEarningsNow();
      setEarningsCheckResult(result);
      await loadEarningsStatus();
    } catch (e: any) {
      setEarningsCheckResult({ error: e?.response?.data?.detail || "Failed" });
    }
    setEarningsChecking(false);
  };

  const handleResetEarnings = async () => {
    try {
      await marketApi.resetEarnings();
      setEarningsCheckResult({ reset: true });
      await loadEarningsStatus();
    } catch (e: any) {
      setEarningsCheckResult({ error: e?.response?.data?.detail || "Reset failed" });
    }
  };

  const handleRunScreener = async () => {
    setScreenerResult(null);
    try {
      // Returns immediately — the run itself happens in the background and is
      // followed via loadScreenerStatus polling.
      const res = await marketApi.runScreener();
      if (res?.started || res?.already_running) {
        setScreenerRunning(true);
        screenerWasRunning.current = true;
        setScreenerStatus({ running: true, phase: res.phase || t("starting", "מתחיל") });
      } else {
        setScreenerResult({ error: res?.message || t("The run did not start", "ההרצה לא התחילה") });
      }
    } catch (e: any) {
      setScreenerResult({
        error:
          e?.response?.data?.detail ||
          (e?.code === "ECONNABORTED"
            ? t("The request timed out", "הבקשה עברה את זמן ההמתנה")
            : e?.message || t("The run failed", "ההרצה נכשלה")),
      });
    }
  };

  const handleLoadUniverse = async () => {
    setUniverseLoading(true);
    setUniverseResult(null);
    try {
      const result = await marketApi.loadUniverse();
      setUniverseResult(result);
      await loadUniverseStats();
    } catch (e: any) {
      setUniverseResult({ error: e?.response?.data?.detail || "Failed" });
    }
    setUniverseLoading(false);
  };

  const handleBackfillBeta = async () => {
    setBetaResult(null);
    try {
      const res = await marketApi.backfillBeta();
      if (res.already_running) {
        setBetaResult(t("A run is already in progress.", "כבר רצה מדידה — תן לה לסיים."));
      }
      setBetaStatus({ running: true });
    } catch (e: any) {
      setBetaResult(e?.response?.data?.detail || (t("Failed", "נכשל")));
    }
  };

  // Poll while a backfill is in flight. The run survives page reloads — it
  // lives in the server process, not the browser — so the panel picks a live
  // run back up on mount instead of implying a refresh interrupted it.
  useEffect(() => {
    let cancelled = false;
    const tick = async () => {
      try {
        const s = await marketApi.getBackfillBetaStatus();
        if (cancelled) return;
        setBetaStatus(s);
        if (!s.running) loadUniverseStats();
      } catch {
        /* leave the last known state on screen */
      }
    };
    tick();
    const timer = window.setInterval(tick, 5_000);
    return () => { cancelled = true; window.clearInterval(timer); };
  }, []);

  const handleScanNow = async () => {
    setScanRunning(true);
    setScanResult(null);
    setScanStatus(null);
    try {
      // Start scan — returns immediately (runs in background on server)
      const startResult = await marketApi.scanPoolNow();
      if (!startResult.started) {
        setScanResult({ error: startResult.error || startResult.message });
        setScanRunning(false);
        return;
      }

      // Poll /scan-status every 4 seconds until done
      const poll = async () => {
        try {
          const status = await marketApi.getScanStatus();
          setScanStatus(status);
          if (status.running) {
            setTimeout(poll, 4000);
          } else {
            setScanResult({ done: true });
            setScanRunning(false);
            dispatch(fetchRecommendations({}));
          }
        } catch {
          setScanResult({ error: "Lost connection to server — check results page" });
          setScanRunning(false);
        }
      };
      setTimeout(poll, 3000); // first poll after 3s
    } catch (e: any) {
      setScanResult({ error: e?.response?.data?.detail || "Failed to start scan" });
      setScanRunning(false);
    }
  };

  // Compute approved recommendation breakdown
  // ACTIONED = the user marked it as bought at their broker — the
  // recommendation is still live and must count in the signal summary.
  const approvedRecs = recommendations.filter(
    (r) => r.status === "APPROVED" || r.status === "PRESENTED_TO_USER" || r.status === "ACTIONED"
  );
  const longRecs = approvedRecs.filter(
    (r) => r.recommendation_type === RecommendationType.BUY || r.recommendation_type === RecommendationType.STRONG_BUY
  );

  return (
    <div dir={isHe ? "rtl" : "ltr"} className="space-y-6">
      {/* Header */}
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-bold">{t("System Control Panel", "לוח ניהול מערכת")}</h1>
          <p className="text-gray-400 text-sm mt-1">
            {t("Scans, engines and signal status", "מצב הסריקות, המנועים וההמלצות")}
          </p>
        </div>
      </div>

      {/* Tab Navigation */}
      {/* tab-strip (index.css): five Hebrew labels measure ~550px, which on a
          430px phone pushed "השוואת מניות" off the edge with no way to reach
          it. The strip scrolls inside its own box instead. */}
      <div className="flex gap-2 border-b border-gray-800 pb-0 tab-strip">
        {[
          { key: "fund", he: "ניהול תיק", en: "Portfolio Ops" },
          { key: "performance", he: "ביצועים", en: "Performance" },
          { key: "sectors", he: "סקטורים", en: "Sectors" },
          { key: "earnings", he: "דוחות קרובים", en: "Earnings" },
          { key: "compare", he: "השוואת מניות", en: "Compare" },
        ].map((tab) => (
          <button
            key={tab.key}
            onClick={() => setActiveTab(tab.key as any)}
            className={`shrink-0 whitespace-nowrap px-3 md:px-4 py-2 text-sm font-medium rounded-t-lg border-b-2 transition-colors ${
              activeTab === tab.key
                ? "border-blue-500 text-blue-400 bg-blue-900/10"
                : "border-transparent text-gray-400 hover:text-gray-200"
            }`}
          >
            {isHe ? tab.he : tab.en}
          </button>
        ))}
      </div>

      {/* Non-Fund Tabs */}
      {activeTab === "performance" && (
        <div className="space-y-6">
          <PerformanceComparisonChart isHe={isHe} />
          <PerformanceTimelineChart isHe={isHe} />
          <div className="bg-gray-900 rounded-2xl border border-gray-800 overflow-hidden">
            <PerformanceDashboard isHebrew={isHe} />
          </div>
        </div>
      )}
      {activeTab === "sectors" && (
        <div className="bg-gray-900 rounded-2xl border border-gray-800 p-6">
          <h2 className="font-bold mb-4">{t("Sector Performance", "ביצועי סקטורים")}</h2>
          <SectorDashboard isHebrew={isHe} />
        </div>
      )}
      {activeTab === "earnings" && (
        <div className="bg-gray-900 rounded-2xl border border-gray-800 p-6">
          <h2 className="font-bold mb-4">{t("Upcoming Earnings", "דוחות רווחים קרובים")}</h2>
          <EarningsCalendar isHebrew={isHe} daysAhead={30} />
        </div>
      )}
      {activeTab === "compare" && (
        <div className="bg-gray-900 rounded-2xl border border-gray-800 p-6">
          <h2 className="font-bold mb-4">{t("Stock Comparison", "השוואת מניות")}</h2>
          <StockComparison isHebrew={isHe} />
        </div>
      )}

      {/* Fund Operations Tab Content */}
      {activeTab === "fund" && (<>

      {/* Demand first: who signed up and who keeps coming back. */}
      <UserStatsPanel />
      <MonthlyListPanel />
      <ExplanationsPanel />

      {/* The tests of the system as it was before the monthly list. Kept, out
          of the way: each loads only when the archive is opened. */}
      <div>
        <button onClick={() => setArchive(!archive)} aria-expanded={archive} className="text-sm text-gray-400 hover:text-gray-200">
          🗄 {isHe ? "ארכיון: הבדיקות של המערכת הישנה" : "Archive: tests of the old system"} <span aria-hidden className="text-xs">{archive ? "▲" : "▼"}</span>
        </button>
      </div>
      {archive && (<>
        <DuelPanel />
        <EvidencePanel />
        <OutcomeAuditPanel />
        <QualityTestsPanel />
        <EvidenceTestPanel />
        <ExperimentPanel />
        <SignalBacktestPanel />
      </>)}

      {/* Operational status — what an operator actually needs at a glance */}
      <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
        <div className="bg-gray-900 rounded-2xl p-5 border border-gray-800">
          <p className="text-xs text-gray-400 mb-1">{t("Active Signals", "המלצות פעילות")}</p>
          <p className="text-2xl font-bold text-blue-400">{approvedRecs.length}</p>
          <p className="text-xs text-gray-500">{t("in the signals feed", "בפיד הסיגנלים")}</p>
        </div>
        <div className="bg-gray-900 rounded-2xl p-5 border border-gray-800">
          <p className="text-xs text-gray-400 mb-1">{t("Universe", "מניות ביקום")}</p>
          <p className="text-2xl font-bold">{universeStats?.universe_total ?? "—"}</p>
          <p className="text-xs text-gray-500">
            {universeStats?.active_pool ?? "—"} {t("in scan pool", "במאגר הסריקה")}
          </p>
        </div>
        <div className="bg-gray-900 rounded-2xl p-5 border border-gray-800">
          <p className="text-xs text-gray-400 mb-1">{t("Scan Queue", "בתור לסריקה")}</p>
          <p className="text-2xl font-bold text-purple-300">{scanStatus?.remaining ?? "—"}</p>
          <p className="text-xs text-gray-500">
            {t("remaining this sweep", "נותרו בסריקה הרבעונית")}
          </p>
        </div>
        <div className="bg-gray-900 rounded-2xl p-5 border border-gray-800">
          <p className="text-xs text-gray-400 mb-1">{t("Earnings Collected", "דוחות שנאספו")}</p>
          <p className="text-2xl font-bold text-amber-300">{earningsStatus?.queue_count ?? "—"}</p>
          <p className="text-xs text-gray-500">
            {earningsStatus?.analyzed_count != null && earningsStatus?.companies?.length
              ? `${earningsStatus.analyzed_count}/${earningsStatus.companies.length} ${t("analyzed", "נותחו")}`
              : (t("from reporters", "מחברות שדיווחו"))}
          </p>
        </div>
      </div>

      {/* AI Signal Summary */}
      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        <SignalSummaryCard
          title={t("LONG Signals", "המלצות LONG")}
          recs={longRecs}
          subtitle={t("Active BUY/STRONG_BUY", "המלצות BUY/STRONG_BUY פעילות")}
          isHe={isHe}
        />
      </div>

      {/* Universe & Pre-Screener */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        {/* Universe Stats */}
        <div className="bg-gray-900 rounded-2xl p-6 border border-gray-800">
          <div className="flex items-center justify-between mb-4">
            <h2 className="font-bold">{t("Stock Universe", "יקום המניות")}</h2>
            <button
              onClick={handleLoadUniverse}
              disabled={universeLoading}
              className="text-xs text-blue-400 hover:text-blue-300 disabled:text-gray-600"
            >
              {universeLoading ? (t("Loading...", "טוען...")) : (t("Refresh Universe", "רענן יקום"))}
            </button>
          </div>

          {universeStats ? (
            <div className="space-y-3">
              <div className="grid grid-cols-2 gap-3">
                <div className="bg-gray-800 rounded-xl p-3">
                  <p className="text-xs text-gray-400">{t("In Universe", "סה\"כ ביקום")}</p>
                  <p className="text-xl font-bold text-white">{(universeStats.universe_total ?? 0).toLocaleString()}</p>
                  <p className="text-xs text-gray-500">S&P 500 + S&P 400</p>
                </div>
                <div className="bg-blue-900/20 border border-blue-900/40 rounded-xl p-3">
                  <p className="text-xs text-blue-400">{t("Today's Scan Pool", "ממתינות לסריקה היום")}</p>
                  <p className="text-xl font-bold text-blue-400">{universeStats.active_pool}</p>
                  <p className="text-xs text-gray-500">{t("stocks for AI analysis", "מניות לניתוח AI")}</p>
                </div>
              </div>
            </div>
          ) : (
            <div className="text-center py-8 text-gray-500 text-sm">
              {t("No universe data — load universe first", "אין נתוני יקום — טען יקום תחילה")}
            </div>
          )}

          {/* Volatility measurement. Beta is filled in for a stock only when
              the pipeline re-analyses it, which for anything outside the pool
              can be a quarter away — until then its card shows no volatility
              band at all. This measures the whole universe in one pass. */}
          <div className="mt-4 pt-4 border-t border-gray-800">
            <div className="flex items-center justify-between gap-3">
              <div className="min-w-0">
                <p className="text-sm text-gray-300">
                  {t("Measure volatility (beta)", "מדידת תנודתיות (בטא)")}
                </p>
                <p className="text-xs text-gray-500">
                  {t("Runs automatically every Sunday 07:40 — the button is only to avoid waiting", "רץ אוטומטית כל יום ראשון 07:40 — הכפתור רק כדי לא לחכות")}
                </p>
                {universeStats && typeof universeStats.beta_measured === "number" && (
                  <p className="text-xs mt-1">
                    <span className={
                      universeStats.beta_measured >= universeStats.universe_total * 0.9
                        ? "text-green-400"
                        : universeStats.beta_measured > 0
                        ? "text-yellow-400"
                        : "text-gray-500"
                    }>
                      {t("{done} of {total} measured", "נמדדו {done} מתוך {total}",
                          { done: (universeStats.beta_measured ?? 0).toLocaleString(),
                            total: (universeStats.universe_total ?? 0).toLocaleString() })}
                    </span>
                  </p>
                )}
              </div>
              <button
                onClick={handleBackfillBeta}
                disabled={betaRunning}
                className="shrink-0 px-3 py-1.5 rounded-lg text-xs bg-gray-800 text-blue-300 border border-gray-700 hover:border-blue-700 disabled:text-gray-600"
              >
                {betaRunning ? (t("Running...", "רצה...")) : (t("Run", "הפעל מדידה"))}
              </button>
            </div>
            {betaRunning && (
              <p className="text-xs text-blue-300 mt-2">
                {betaStatus?.total
                  ? t("Measuring — {done} of {total}. You can leave the page; the run continues on the server.",
                      "מודד כעת — {done} מתוך {total}. אפשר לעזוב את הדף, הריצה ממשיכה בשרת.",
                      { done: betaStatus.done ?? 0, total: betaStatus.total ?? 0 })
                  : (t("Starting...", "מתחיל..."))}
              </p>
            )}
            {betaResult && <p className="text-xs text-gray-400 mt-2">{betaResult}</p>}
          </div>

          {/* Demo accounts for prospects. One per company: a single shared
              account cannot work, since rotating its password to close out one
              evaluation would lock out every other prospect still looking. */}
          <div className="mt-4 pt-4 border-t border-gray-800">
            <p className="text-sm text-gray-300">
              {t("Demo accounts", "חשבונות הדגמה")}
            </p>
            <p className="text-xs text-gray-500 mb-3">
              {t("One per company. A plain client account, not an admin, no notifications, no Telegram", "חשבון נפרד לכל חברה. לקוח רגיל, לא אדמין, בלי התראות ובלי טלגרם")}
            </p>

            <div className="flex items-center gap-2">
              <input
                value={demoLabel}
                onChange={(e) => setDemoLabel(e.target.value)}
                onKeyDown={(e) => { if (e.key === "Enter") handleCreateDemo(); }}
                placeholder={t("Company name (e.g. ibi)", "שם החברה (למשל ibi)")}
                className="flex-1 px-3 py-1.5 rounded-lg text-xs bg-gray-900 text-gray-200 border border-gray-800 placeholder-gray-600 focus:border-blue-600 focus:outline-none"
              />
              <button
                onClick={handleCreateDemo}
                disabled={demoBusy || !demoLabel.trim()}
                className="shrink-0 px-3 py-1.5 rounded-lg text-xs bg-gray-800 text-blue-300 border border-gray-700 hover:border-blue-700 disabled:text-gray-600"
              >
                {demoBusy ? (t("Creating...", "יוצר...")) : (t("Create", "צור"))}
              </button>
            </div>

            {demoAccount && (
              <div className="mt-3 p-3 rounded-xl bg-gray-800/60 border border-gray-700 text-xs">
                <p className="text-gray-400 mb-1">
                  {demoAccount.already_existed
                    ? t("New password for {label}. The old one no longer works:",
                        "סיסמה חדשה עבור {label}. הישנה כבר לא עובדת:", { label: demoAccount.label })
                    : t("Account created for {label}:", "נוצר חשבון עבור {label}:", { label: demoAccount.label })}
                </p>
                {/* dir="ltr" is required: this is a right-to-left page, and a
                    Latin credential rendered inside it gets reordered by the
                    bidi algorithm, so what is read off the screen is not what
                    was generated. */}
                <p dir="ltr" className="font-mono text-gray-200 select-all text-left">{demoAccount.email}</p>
                <p dir="ltr" className="font-mono text-gray-200 select-all text-left">{demoAccount.password}</p>
                <button
                  onClick={() => {
                    navigator.clipboard
                      ?.writeText(`${demoAccount.email}\n${demoAccount.password}`)
                      .then(() => setDemoCopied(true))
                      .catch(() => {});
                  }}
                  className="mt-2 px-2 py-1 rounded border border-gray-700 text-blue-300 hover:border-blue-700"
                >
                  {demoCopied
                    ? (t("Copied", "הועתק"))
                    : (t("Copy email and password", "העתק אימייל וסיסמה"))}
                </button>
                <p className="text-gray-500 mt-2">
                  {t("Copy it now — the password is shown only once.", "העתק עכשיו — הסיסמה מוצגת פעם אחת בלבד.")}
                </p>
              </div>
            )}

            {/* Whether the free half of the product is actually running.
                The scan already wrote a heartbeat after every pass and nothing
                displayed it, so "no alerts" could mean the job is dead, or
                failing on every symbol, or working with nothing to report. */}
            <div className="mt-4 pt-4 border-t border-gray-800">
              <p className="text-sm text-gray-300">
                {t("Technical scan (free, every 30 min)", "סריקה טכנית (חינם, רצה כל 30 דקות)")}
              </p>
              {taScan === null ? (
                <p className="text-xs text-gray-500 mt-1">{t("Loading...", "טוען...")}</p>
              ) : !taScan.ran ? (
                <>
                  <p className="text-xs text-red-400 mt-1">
                    {t("No completed pass recorded — the scan has not finished a run.", "לא נרשמה אף ריצה מוצלחת — הסריקה לא השלימה מעבר.")}
                  </p>
                  {/* Why. The sentence above had three possible causes and
                      named none of them: no scheduler running at all, a
                      scheduler without this job, or a job whose next run is
                      still minutes away after a restart. The scan's own
                      heartbeat cannot explain its own absence — a run that has
                      never completed has nothing to say about why. */}
                  {/* The payload, verbatim.
                      Three versions of this line in a row hid the thing they
                      were added to show: one rendered nothing when the fetch
                      failed, one let three idle workers overwrite the one
                      that had the answer, and one matched on `stage` and
                      threw away the `detail` carrying the lock holder's pid
                      and idle time. Each was a small piece of presentation
                      logic standing between a reader and a fact. There is no
                      presentation logic here now. */}
                  <p className={`text-xs mt-1 ${
                    schedState?.scheduler_running ? "text-gray-400" : "text-red-400"
                  }`}>
                    {schedState === null
                      ? t("Checking the scheduler...", "בודק את המתזמן...")
                      : schedState.unreachable
                        ? t("The scheduler check could not be reached — the server may still be deploying.",
                            "לא הצלחתי להגיע לבדיקת המתזמן — ייתכן שהשרת עדיין בתהליך פריסה.")
                        : schedState.scheduler_running
                          ? t("Scheduler is up · next scan in {n} min — it has not completed one yet.",
                              "המתזמן פעיל · הסריקה הבאה בעוד {n} דקות — עדיין לא הושלמה אף אחת.",
                              { n: Math.max(0, Math.round((schedState.ta_scan_in_seconds ?? 0) / 60)) })
                          : t("Scheduler not running — {stage}: {detail}",
                              "המתזמן לא רץ — {stage}: {detail}",
                              { stage: schedState.stage ?? "?", detail: schedState.detail ?? "?" })}
                  </p>
                  {schedState && !schedState.unreachable && !schedState.scheduler_running && (
                    <pre dir="ltr" className="mt-1 text-[10px] text-gray-500 bg-gray-950 border border-gray-800 rounded-lg p-2 overflow-x-auto max-h-40">
                      {JSON.stringify(schedState, null, 2)}
                    </pre>
                  )}
                </>
              ) : (
                <>
                  <p className={`text-xs mt-1 ${
                    (taScan.minutes_ago ?? 999) <= 45 ? "text-green-400"
                    : (taScan.minutes_ago ?? 999) <= 180 ? "text-yellow-400"
                    : "text-red-400"
                  }`}>
                    {t("Last run: ", "ריצה אחרונה: לפני ")}
                    {taScan.minutes_ago != null ? `${taScan.minutes_ago} ${t("min ago", "דקות")}` : "—"}
                  </p>
                  <p className="text-xs text-gray-500 mt-1">
                    {t("{scanned} scanned · {ok} ok · {errors} errors · {alerts} alerts",
                        "נסרקו {scanned} · הצליחו {ok} · שגיאות {errors} · התראות שנשלחו {alerts}",
                        { scanned: taScan.scanned ?? 0, ok: taScan.success ?? 0,
                          errors: taScan.errors ?? 0, alerts: taScan.alerted ?? 0 })}
                  </p>
                  {/* What the pass found. "Everything says WAIT" is either a
                      quiet market or a gate that is too strict; these counts
                      tell the two apart. */}
                  {typeof (taScan as any).wait === "number" && (
                    <p className="text-xs text-gray-400 mt-1">
                      {t("Signals now: {buy} buy · {sell} sell · {wait} wait. Against the trend: {down} buys in a downtrend · {up} sells in an uptrend.",
                         "סיגנלים כרגע: {buy} קנייה · {sell} מכירה · {wait} המתנה. נגד המגמה: {down} קניות במגמת ירידה · {up} מכירות במגמת עלייה.",
                         { buy: (taScan as any).buy ?? 0, sell: (taScan as any).sell ?? 0, wait: (taScan as any).wait ?? 0,
                           down: (taScan as any).against_downtrend ?? 0, up: (taScan as any).against_uptrend ?? 0 })}
                    </p>
                  )}
                  {(taScan.errors ?? 0) > 0 && (taScan.errors ?? 0) >= (taScan.success ?? 0) && (
                    <p className="text-xs text-red-400 mt-1">
                      {t("Most scans are failing — this is a price-data problem, not an alerting one.", "רוב הסריקות נכשלות — כנראה בעיית נתוני מחיר, לא בעיית התראות.")}
                    </p>
                  )}
                  {(taScan.errors ?? 0) === 0 && (taScan.alerted ?? 0) === 0 && (
                    <p className="text-xs text-gray-500 mt-1">
                      {t("The scan is working and no confirmed signal changes occurred — nothing to alert on.", "הסריקה עובדת ולא היו שינויי סיגנל מאומתים — כלומר אין על מה להתריע.")}
                    </p>
                  )}
                </>
              )}
            </div>

            {/* The news and social pass. It bills per call, so the pause
                stops it deliberately — say that, rather than letting "no
                social alerts" read as a fault. */}
            <div className="mt-4 pt-4 border-t border-gray-800">
              <p className="text-sm text-gray-300">
                {t("News and social scan (paid)", "סריקת חדשות ורשתות חברתיות (בתשלום)")}
              </p>
              {taScan?.analyses_paused ? (
                <p className="text-xs text-yellow-400 mt-1">
                  {t("Currently paused — it runs paid X searches, so it stops with the other analyses.", "מושהית כרגע — היא מבצעת חיפושי X בתשלום, ולכן נעצרת יחד עם שאר הניתוחים.")}
                </p>
              ) : !taScan?.news_scan ? (
                <p className="text-xs text-gray-500 mt-1">
                  {t("No pass recorded yet.", "טרם נרשמה ריצה.")}
                </p>
              ) : (
                <>
                  <p className={`text-xs mt-1 ${
                    (taScan.news_scan.minutes_ago ?? 999) <= 45 ? "text-green-400" : "text-yellow-400"
                  }`}>
                    {t("Last run: ", "ריצה אחרונה: לפני ")}
                    {taScan.news_scan.minutes_ago != null
                      ? `${taScan.news_scan.minutes_ago} ${t("min ago", "דקות")}`
                      : "—"}
                  </p>
                  <p className="text-xs text-gray-500 mt-1">
                    {t("{symbols} symbols · {news} news alerts · {buzz} X buzz alerts",
                        "{symbols} מניות · {news} התראות חדשות · {buzz} התראות באז ב-X",
                        { symbols: taScan.news_scan.symbols ?? 0,
                          news: taScan.news_scan.news_alerts ?? 0,
                          buzz: taScan.news_scan.buzz_alerts ?? 0 })}
                  </p>
                </>
              )}
            </div>

            {/* Why one symbol did or did not alert. The four possible causes
                look identical from outside, so show all four instead of
                reasoning about which it might be. */}
            <div className="mt-4 pt-4 border-t border-gray-800">
              <p className="text-sm text-gray-300">
                {t("Alert state for one symbol", "בדיקת מצב התראות למניה")}
              </p>
              <div className="flex items-center gap-2 mt-2">
                <input
                  value={sigSymbol}
                  onChange={(e) => setSigSymbol(e.target.value)}
                  onKeyDown={(e) => { if (e.key === "Enter") checkSignalState(); }}
                  placeholder={t("Symbol (e.g. GOOGL)", "סימול (למשל GOOGL)")}
                  className="flex-1 px-3 py-1.5 rounded-lg text-xs bg-gray-900 text-gray-200 border border-gray-800 placeholder-gray-600 focus:border-blue-600 focus:outline-none"
                />
                <button
                  onClick={checkSignalState}
                  disabled={!sigSymbol.trim()}
                  className="shrink-0 px-3 py-1.5 rounded-lg text-xs bg-gray-800 text-blue-300 border border-gray-700 hover:border-blue-700 disabled:text-gray-600"
                >
                  {t("Check", "בדוק")}
                </button>
              </div>
              {sigState && (
                <div className="mt-2 p-2 rounded-lg bg-gray-800/60 border border-gray-700 text-xs space-y-1">
                  {sigState.error ? (
                    <p className="text-red-400">{sigState.error}</p>
                  ) : (
                    <>
                      {/* First, because it decides whether the rest means
                          anything: a confirmed signal from a scan that has not
                          run in days is a record of the past, not a state. */}
                      <p className={sigState.scan_is_covering_this_symbol ? "text-gray-300" : "text-red-400"}>
                        <span className="text-gray-500">{t("Last scanned: ", "נסרקה לאחרונה: ")}</span>
                        <span dir="ltr">
                          {sigState.last_scanned_seconds_ago == null
                            ? t("never — nothing is scanning this symbol", "אף פעם — שום דבר לא סורק את המניה")
                            : sigState.last_scanned_seconds_ago < 3600
                              ? t("{n} min ago", "לפני {n} דקות", { n: Math.round(sigState.last_scanned_seconds_ago / 60) })
                              : t("{n} hours ago — the scan is not reaching it", "לפני {n} שעות — הסריקה לא מגיעה אליה", { n: Math.round(sigState.last_scanned_seconds_ago / 3600) })}
                        </span>
                      </p>
                      <p className="text-gray-300">
                        <span className="text-gray-500">{t("Confirmed signal: ", "סיגנל מאושר אחרון: ")}</span>
                        <span dir="ltr">{sigState.confirmed_signal || (t("— none", "— אין"))}</span>
                      </p>
                      <p className="text-gray-300">
                        <span className="text-gray-500">{t("Pending change: ", "שינוי ממתין לאימות: ")}</span>
                        <span dir="ltr">
                          {sigState.pending_change
                            ? `${sigState.pending_change.signal} (×${sigState.pending_change.count ?? 1})`
                            : (t("none", "אין"))}
                        </span>
                      </p>
                      <p className="text-gray-300">
                        <span className="text-gray-500">{t("Last change: ", "שינוי אחרון: ")}</span>
                        <span dir="ltr">
                          {sigState.last_change
                            ? `${sigState.last_change.from ?? "—"} → ${sigState.last_change.to} · ${new Date(sigState.last_change.at).toLocaleString()}`
                            : (t("none", "אין"))}
                        </span>
                      </p>
                      <p className={sigState.recipients?.holders + sigState.recipients?.watchers_with_alerts_on > 0 ? "text-gray-300" : "text-red-400"}>
                        <span className="text-gray-500">{t("Recipients: ", "נמענים: ")}</span>
                        {t("{holders} holders · {watchers} watchers with alerts on (of {total} watching)",
                            "{holders} מחזיקים · {watchers} עוקבים עם התראות (מתוך {total} ברשימת מעקב)",
                            { holders: sigState.recipients?.holders ?? 0,
                              watchers: sigState.recipients?.watchers_with_alerts_on ?? 0,
                              total: sigState.recipients?.on_watchlist_total ?? 0 })}
                      </p>
                      {/* Why a card is or is not in the feed: the symbol's
                          recommendations as stored, newest first. Shown raw —
                          the status column is the answer. */}
                      <div className="pt-1 mt-1 border-t border-gray-700">
                        <p className="text-gray-500">{t("Recommendations (newest first):", "המלצות (החדשה ראשונה):")}</p>
                        {(sigState.recommendations ?? []).length === 0 ? (
                          <p className="text-gray-400">{t("none", "אין")}</p>
                        ) : (
                          <div dir="ltr" className="font-mono text-gray-300">
                            {sigState.recommendations.map((r: any) => (
                              <p key={r.id} className={["APPROVED", "PRESENTED_TO_USER", "ACTIONED"].includes(r.status) ? "text-green-400" : ""}>
                                #{r.id} · {r.type} · {r.status} · {r.created_at?.slice(0, 10)} · {r.age_days}d
                              </p>
                            ))}
                          </div>
                        )}
                        <p className="text-gray-500 mt-1">
                          {t("Analyses paused: ", "ניתוחים מושהים: ")}
                          <span dir="ltr" className="text-gray-300">
                            {sigState.analyses_pause?.paused
                              ? `${t("yes", "כן")} · ${String(sigState.analyses_pause.until ?? "").slice(0, 10)}`
                              : t("no", "לא")}
                          </span>
                        </p>
                        <p className="text-gray-500">
                          {t("Pause-expiry restore: ", "שחזור המלצות שירדו בהשהיה: ")}
                          <span dir="ltr" className="text-gray-300">
                            {sigState.pause_expiry_restore
                              ? JSON.stringify(sigState.pause_expiry_restore)
                              : t("has not run", "לא רץ")}
                          </span>
                        </p>
                      </div>
                    </>
                  )}
                </div>
              )}
            </div>

            {/* Telegram bot: which bot the server holds, whether its messages
                reach the server. Raw on purpose — the fields are the answer. */}
            <div className="mt-4 pt-4 border-t border-gray-800">
              <div className="flex items-center justify-between">
                <p className="text-sm text-gray-300">{t("Telegram bot check", "בדיקת בוט טלגרם")}</p>
                <button
                  onClick={() => marketApi.getTelegramDiagnostics().then(setTgDiag).catch((e: any) => setTgDiag({ error: e?.response?.data?.detail || "Failed" }))}
                  className="px-3 py-1.5 rounded-lg text-xs bg-gray-800 text-blue-300 border border-gray-700 hover:border-blue-700"
                >
                  {t("Check", "בדוק")}
                </button>
              </div>
              {tgDiag && (
                <pre dir="ltr" className="mt-2 p-2 rounded-lg bg-gray-800/60 border border-gray-700 text-[11px] text-gray-300 whitespace-pre-wrap break-all">
                  {JSON.stringify(tgDiag, null, 2)}
                </pre>
              )}
            </div>

            {/* Whether the alerts are any good, in numbers. One stock that
                fell after a buy alert is an anecdote; this is the rate. */}
            <div className="mt-4 pt-4 border-t border-gray-800">
              <p className="text-sm text-gray-300">{t("Alert track record", "מעקב תוצאות התראות")}</p>
              <p className="text-xs text-gray-500 mt-1">
                {t("Right = the price then moved the way the alert implied. Measured a week and a month after each alert.",
                   "צדקה = המחיר זז אחר כך בכיוון שההתראה אמרה. נמדד שבוע וחודש אחרי כל התראה.")}
              </p>
              {outcomes?.load_error ? (
                <p className="text-xs text-amber-400 mt-2">
                  {t("The report could not be loaded. Try again in a minute.",
                     "לא ניתן היה לטעון את הדוח. נסה שוב בעוד דקה.")}
                </p>
              ) : !outcomes || !outcomes.total_alerts ? (
                <p className="text-xs text-gray-500 mt-2">
                  {t("No alerts recorded yet — results appear a week after the first alerts.",
                     "עוד אין התראות רשומות — תוצאות יופיעו שבוע אחרי ההתראות הראשונות.")}
                </p>
              ) : (
                <div className="mt-2 space-y-2">
                  {/* Cards, not a table: on a phone the four columns collapsed
                      and the week figures landed under the count, where they
                      read as part of it. */}
                  {Object.entries(outcomes.groups as Record<string, any>).map(([k, g]) => {
                    // Direct t() calls: the string scanner only sees literals passed to t().
                    const label =
                      k === "ENTRY_BUY" ? t("Entry point (buy)", "נקודת כניסה (קנייה)")
                      : k === "TA_BUY" ? t("Technical buy", "קנייה טכנית")
                      : k === "TA_SELL" ? t("Technical sell", "מכירה טכנית")
                      : k === "TA_WAIT" ? t("Wait (not scored)", "המתנה (לא נמדד)")
                      : k === "STOP" ? t("Stop broken", "סטופ נשבר")
                      : k === "TARGET" ? t("Target reached", "יעד הושג")
                      // Shadow rows: scored for the trend filter, so
                      // "right" here means the filter was right.
                      : k === "GATED_BUY" ? t("Filter held back a buy (right = it then fell)", "המסנן חסם קנייה (צדק = המניה ירדה)")
                      : k === "GATED_SELL" ? t("Filter held back a sell (right = it then rose)", "המסנן חסם מכירה (צדק = המניה עלתה)")
                      // Market-regime changes, scored on SPY.
                      : k === "MARKET_BUY" ? t("Market turned healthy (right = S&P 500 then rose)", "השוק חזר לבריא (צדק = S&P 500 עלה)")
                      : k === "MARKET_SELL" ? t("Market turned weaker (right = S&P 500 then fell)", "השוק נחלש (צדק = S&P 500 ירד)")
                      : k;
                    const cell = (st: any) => !st?.measured ? (
                      <span className="text-gray-600">—</span>
                    ) : (
                      <span dir="ltr" className="num">
                        <span className={st.hit_rate_pct >= 50 ? "text-green-400 font-bold" : "text-orange-400 font-bold"}>{st.hit_rate_pct}%</span>
                        <span className="text-gray-500"> ({st.measured}) · </span>
                        <span className={st.avg_move_pct >= 0 ? "text-green-400" : "text-red-400"}>
                          {st.avg_move_pct > 0 ? "+" : ""}{st.avg_move_pct}%
                        </span>
                        {st.vs_market_measured > 0 && (
                          // Against the S&P 500 over the same days: did the
                          // alert do better than simply holding the index?
                          <span className="block text-[11px] text-gray-400 mt-0.5">
                            {t("vs S&P 500", "מול S&P 500")}:{" "}
                            <span className={st.avg_vs_market_pct >= 0 ? "text-green-400" : "text-red-400"}>
                              {st.avg_vs_market_pct > 0 ? "+" : ""}{st.avg_vs_market_pct}%
                            </span>
                            <span className="text-gray-500"> · {t("beat it {p}%", "ניצחה {p}%", { p: st.beat_market_pct })}</span>
                          </span>
                        )}
                      </span>
                    );
                    // Which condition at the alert would have made it better.
                    const splitLabel = (key: string) => {
                      const [cond, val] = key.split("=");
                      const yes = val === "true";
                      const name =
                        cond === "beats_market_3m" ? t("Stock beating the market (3m)", "המניה חזקה מהשוק (3 ח׳)")
                        : cond === "beats_sector_3m" ? t("Stock beating its sector (3m)", "המניה חזקה מהסקטור (3 ח׳)")
                        : cond === "strong_trend_adx25" ? t("Strong trend (ADX>25)", "מגמה חזקה (ADX>25)")
                        : cond === "money_flowing_in" ? t("Money flowing in", "כסף נכנס")
                        : cond === "weekly_uptrend" ? t("Weekly uptrend", "מגמה שבועית עולה")
                        : cond === "squeeze_risk" ? t("Short-squeeze risk", "סיכון לשורט סקוויז")
                        : cond === "trend_gate" ? t("Trend gate", "מסנן מגמה")
                        : cond === "against_trend" ? t("Against the trend", "נגד המגמה")
                        : cond === "market_regime" ? t("Market", "השוק")
                        : cond;
                      if (cond === "market_regime") {
                        const r = val === "healthy" ? t("healthy", "בריא") : val === "correction" ? t("correction", "תיקון") : val === "stress" ? t("stress", "לחץ") : val;
                        return `${name}: ${r}`;
                      }
                      if (cond === "trend_gate") return `${name}: ${val}`;
                      return `${name}: ${yes ? t("yes", "כן") : t("no", "לא")}`;
                    };
                    const splits = Object.entries((g.splits ?? {}) as Record<string, any>)
                      .filter(([, v]) => v["1w"]?.measured >= 5);
                    return (
                      <div key={k} className="rounded-lg border border-gray-800 bg-gray-800/40 p-3">
                        <div className="flex items-start justify-between gap-3">
                          <p className="text-xs text-gray-200">{label}</p>
                          <p className="text-xs text-gray-400 shrink-0">
                            {t("Count", "כמות")}: <span className="num text-gray-200">{g.alerts}</span>
                          </p>
                        </div>
                        <div className="grid grid-cols-2 gap-2 mt-2 text-xs">
                          <div>
                            <p className="text-gray-500">{t("Right after a week", "צדקה אחרי שבוע")}</p>
                            {cell(g["1w"])}
                          </div>
                          <div>
                            <p className="text-gray-500">{t("Right after a month", "צדקה אחרי חודש")}</p>
                            {cell(g["1m"])}
                          </div>
                        </div>
                        {splits.length > 0 && (
                          <details className="mt-2">
                            <summary className="text-[11px] text-blue-400 cursor-pointer">
                              {t("By condition at the alert", "לפי תנאים בזמן ההתראה")}
                            </summary>
                            <div className="mt-1 space-y-1">
                              {splits.map(([sk, sv]) => (
                                <div key={sk} className="grid grid-cols-3 gap-2 text-[11px]">
                                  <span className="text-gray-400">{splitLabel(sk)}</span>
                                  <span>{cell(sv["1w"])}</span>
                                  <span>{cell(sv["1m"])}</span>
                                </div>
                              ))}
                            </div>
                          </details>
                        )}
                      </div>
                    );
                  })}
                  <p className="text-[11px] text-gray-500 mt-1">
                    {t("Format: % right (alerts measured) · average move in the alert's direction.",
                       "מבנה: אחוז צדקה (מספר התראות שנמדדו) · תזוזה ממוצעת בכיוון ההתראה.")}
                  </p>
                </div>
              )}
            </div>

            {/* Deliberate spend stop. Bounded on purpose: a kill switch with no
                deadline gets forgotten, and a system silently dead for a
                fortnight is worse than one that costs money. */}
            <div className="mt-4 pt-4 border-t border-gray-800">
              <p className="text-sm text-gray-300">
                {isHe ? "עצירת AI בתשלום" : "Pause paid AI"}
              </p>
              <p className="text-xs text-gray-500 mb-2">
                {isHe ? "עוצר את מה שעולה כסף: ההסברים על המניות והתראות החדשות. בחירת 20 המניות, הניתוח הטכני ועדכון הבוקר ממשיכים, כי הם חינם."
                  : "Stops what costs money: the explanations of stocks and the news alerts. Choosing the 20 stocks, the technical analysis and the morning update go on, because they are free."}
              </p>
              {pause?.paused ? (
                <div className="rounded-lg bg-yellow-900/20 border border-yellow-700/40 p-2">
                  <p className="text-xs text-yellow-300">
                    {isHe ? "ה־AI מושהה" : "Paid AI is paused"}
                    {pause.until
                      ? ` · ${t("until", "עד")} ${new Date(pause.until).toLocaleString(locale)}`
                      : ""}
                  </p>
                  {/* Moves the end date without resuming in between: the only way
                      to extend used to be ending the pause first, which lets
                      waiting paid work start. */}
                  <button
                    onClick={() => handlePause(720)}
                    disabled={pauseBusy}
                    className="mt-2 me-2 px-3 py-1.5 rounded-lg text-xs bg-gray-800 text-yellow-300 border border-gray-700 hover:border-yellow-700 disabled:text-gray-600"
                  >
                    {t("Extend to 30 days from now", "הארך ל־30 יום מהיום")}
                  </button>
                  <button
                    onClick={handleResume}
                    disabled={pauseBusy}
                    className="mt-2 px-3 py-1.5 rounded-lg text-xs bg-gray-800 text-green-300 border border-gray-700 hover:border-green-700 disabled:text-gray-600"
                  >
                    {isHe ? "בטל השהיה" : "End the pause"}
                  </button>
                </div>
              ) : (
                <div className="flex items-center gap-2 flex-wrap">
                  {[
                    { h: 24, he: "24 שעות", en: "24 hours" },
                    { h: 72, he: "3 ימים", en: "3 days" },
                    { h: 168, he: "שבוע", en: "1 week" },
                    { h: 720, he: "30 יום", en: "30 days" },
                  ].map((o) => (
                    <button
                      key={o.h}
                      onClick={() => handlePause(o.h)}
                      disabled={pauseBusy}
                      className="px-3 py-1.5 rounded-lg text-xs bg-gray-800 text-yellow-300 border border-gray-700 hover:border-yellow-700 disabled:text-gray-600"
                    >
                      {isHe ? o.he : o.en}
                    </button>
                  ))}
                </div>
              )}
            </div>

            <div className="mt-4 pt-4 border-t border-gray-800">
              <div className="flex items-center justify-between gap-3">
                <div className="min-w-0">
                  <p className="text-sm text-gray-300">
                    {t("Retire stale recommendations", "הסרת המלצות ישנות")}
                  </p>
                  <p className="text-xs text-gray-500">
                    {t("Runs daily at 06:00 — past 30 days re-analysed, past 45 days removed from the feed", "רץ אוטומטית כל יום ב-06:00 — מעל 30 יום לניתוח מחדש, מעל 45 יום יורד מהפיד")}
                  </p>
                </div>
                <button
                  onClick={handleRetireStale}
                  disabled={staleBusy}
                  className="shrink-0 px-3 py-1.5 rounded-lg text-xs bg-gray-800 text-blue-300 border border-gray-700 hover:border-blue-700 disabled:text-gray-600"
                >
                  {staleBusy ? (t("Running...", "מריץ...")) : (t("Run now", "הרץ עכשיו"))}
                </button>
              </div>
              {staleResult && <p className="text-xs text-gray-400 mt-2">{staleResult}</p>}
            </div>

            {/* Share classes. Grouping fails silently by design, so without a
                way to ask, "no note on GOOGL" and "the backfill never ran"
                look identical from the outside. */}
            <div className="mt-4 pt-4 border-t border-gray-800">
              <div className="flex items-center justify-between gap-3">
                <div className="min-w-0">
                  <p className="text-sm text-gray-300">
                    {t("Share classes (GOOGL/GOOG)", "סוגי מניות (GOOGL/GOOG)")}
                  </p>
                  <p className="text-xs text-gray-500">
                    {t("Fetches SEC issuer ids. Without them the system cannot tell two tickers are one company", "מושך מזהי חברה מה-SEC. בלעדיהם המערכת לא יודעת ששתי מניות הן אותה חברה")}
                  </p>
                </div>
                <button
                  onClick={handleBackfillCiks}
                  disabled={cikBusy}
                  className="shrink-0 px-3 py-1.5 rounded-lg text-xs bg-gray-800 text-blue-300 border border-gray-700 hover:border-blue-700 disabled:text-gray-600"
                >
                  {cikBusy ? (t("Running...", "מריץ...")) : (t("Run now", "הרץ עכשיו"))}
                </button>
              </div>
              {cikResult && <p className="text-xs text-gray-400 mt-2">{cikResult}</p>}

              <div className="flex items-center gap-2 mt-3">
                <input
                  value={diagSymbol}
                  onChange={(e) => setDiagSymbol(e.target.value)}
                  placeholder="GOOGL"
                  dir="ltr"
                  className="w-28 px-2 py-1 rounded-lg text-xs bg-gray-900 text-gray-200 border border-gray-800 font-mono"
                />
                <button
                  onClick={handleDiagnose}
                  className="px-3 py-1.5 rounded-lg text-xs bg-gray-800 text-gray-300 border border-gray-700 hover:border-gray-500"
                >
                  {t("Check symbol", "בדוק סימבול")}
                </button>
              </div>
              {diagResult && (
                <pre
                  dir="ltr"
                  className="mt-2 text-[10px] text-gray-400 bg-gray-950 border border-gray-800 rounded-lg p-2 overflow-x-auto max-h-56"
                >
                  {JSON.stringify(diagResult, null, 2)}
                </pre>
              )}
            </div>

            {demoList.length > 0 && (
              <div className="mt-3 space-y-1">
                {demoList.map((d) => (
                  <div key={d.id} className="flex items-center gap-2 text-xs py-1">
                    <span className={d.is_active ? "text-gray-300" : "text-gray-600 line-through"}>
                      {d.label}
                    </span>
                    {/* Whether the prospect actually opened it. Without this,
                        "we sent credentials" and "they tried it" look the
                        same — and they call for completely different
                        follow-ups. */}
                    {d.login_count > 0 ? (
                      <span className="text-green-400" title={`${d.login_count} ${t("logins", "כניסות")}`}>
                        {t("used ", "נכנס ")}
                        {new Date(d.last_login_at!).toLocaleDateString(locale)}
                        {d.login_count > 1 ? ` ×${d.login_count}` : ""}
                      </span>
                    ) : (
                      <span className="text-gray-600">{t("not used yet", "טרם נכנס")}</span>
                    )}
                    <div className="flex-1" />
                    {d.is_active ? (
                      <button
                        onClick={() => handleRevokeDemo(d.id, d.email)}
                        className="text-red-400 hover:text-red-300 border border-gray-800 rounded px-2 py-0.5"
                      >
                        {t("Revoke", "בטל גישה")}
                      </button>
                    ) : (
                      <span className="text-gray-600">{t("revoked", "בוטל")}</span>
                    )}
                  </div>
                ))}
              </div>
            )}
          </div>

          {universeResult && (
            <div className={`mt-3 p-3 rounded-xl text-xs ${universeResult.error ? "bg-red-900/20 text-red-400" : "bg-green-900/20 text-green-400"}`}>
              {universeResult.error
                ? universeResult.error
                : `${t("Inserted", "נוספו")} ${universeResult.inserted} | ${t("Updated", "עודכנו")} ${universeResult.updated ?? 0} | ${t("Total", "סה\"כ")} ${universeResult.total ?? ""}`}
            </div>
          )}
        </div>

        {/* Pre-Screener Control */}
        <div className="bg-gray-900 rounded-2xl p-6 border border-gray-800">
          <div className="flex items-center justify-between mb-4">
            <h2 className="font-bold">{t("Pre-Screener", "פרה-סקרינר")}</h2>
            <button
              onClick={handleRunScreener}
              disabled={screenerRunning}
              className="text-xs bg-blue-600 hover:bg-blue-700 disabled:bg-gray-700 text-white px-3 py-1.5 rounded-lg"
            >
              {screenerRunning ? (t("Running...", "מריץ...")) : (t("Run Now", "הרץ עכשיו"))}
            </button>
          </div>

          {screenerStatus?.running && (
            <div className="mb-4 p-3 rounded-xl bg-blue-900/20 border border-blue-900/40">
              <div className="flex items-center gap-2">
                <span className="inline-block w-2 h-2 rounded-full bg-blue-400 animate-pulse" />
                <p className="text-xs text-blue-300">
                  {screenerStatus.phase || (t("Running...", "רץ..."))}
                </p>
              </div>
              {screenerStatus.downloaded != null && screenerStatus.universe_size ? (
                <div className="mt-2 h-1.5 bg-gray-800 rounded-full overflow-hidden">
                  <div
                    className="h-full bg-blue-500 transition-all"
                    style={{
                      width: `${Math.round(
                        (screenerStatus.downloaded / screenerStatus.universe_size) * 100
                      )}%`,
                    }}
                  />
                </div>
              ) : null}
              <p className="text-xs text-gray-500 mt-2">
                {t("The run takes a few minutes on the server — you can leave the page and come back.", "ההרצה לוקחת כמה דקות ורצה בשרת — אפשר לעזוב את הדף ולחזור.")}
              </p>
            </div>
          )}
          <p className="text-xs text-gray-400 mb-4">
            {isHe ? "רץ כל יום שלישי, יום לפני הסריקה השבועית, ומדרג את כ־900 המניות לפי העלייה שלהן בשנה, בלי החודש האחרון. 100 הראשונות הן המאגר הפעיל. מניה שנכנסה נשארת לפחות שבוע, כדי שתיכלל בסריקה השבועית." : "Runs every Tuesday, the day before the weekly scan, and ranks the ~900 stocks by their rise over a year, leaving out the last month. The top 100 are the active pool. A stock that enters stays at least a week, so the weekly scan covers it."}
          </p>

          {universeStats?.pool_changes?.ran_at && (
            <div className="mb-4 bg-gray-800/50 rounded-xl p-3 space-y-2">
              <p className="text-xs text-gray-500 uppercase tracking-wide">
                {t("Last run changes", "שינויים בהרצה האחרונה")}
                {" · "}
                {new Date(universeStats.pool_changes.ran_at).toLocaleString(locale)}
              </p>

              {(() => {
                const fetched = universeStats.pool_changes.data_fetched;
                const size = universeStats.pool_changes.universe_size;
                if (fetched == null || !size) return null;
                const pct = Math.round((fetched / size) * 100);
                const tone =
                  pct >= 90 ? "text-green-400" : pct >= 70 ? "text-yellow-400" : "text-red-400";
                return (
                  <div className="border-b border-gray-700/60 pb-2">
                    <p className="text-xs text-gray-400">
                      {t("Price data fetched for", "נתוני מחיר נמשכו עבור")}{" "}
                      <span className={`font-bold ${tone}`}>
                        {fetched}/{size} ({pct}%)
                      </span>
                    </p>
                    {universeStats.pool_changes.aborted ? (
                      <p className="text-xs text-yellow-400 mt-0.5">
                        {universeStats.pool_changes.abort_reason ||
                          (t("Not enough data to rank — the pool was left unchanged.", "לא היו מספיק נתונים לדירוג — המאגר נשאר ללא שינוי."))}
                      </p>
                    ) : pct < 90 ? (
                      <div className="mt-0.5 space-y-1">
                        <p className="text-xs text-gray-500">
                          {t("The data provider throttled some requests — the ranking was decided on partial data. A stock without price data is not activated into the pool.", "ספק הנתונים הגביל חלק מהבקשות — הדירוג נקבע על בסיס חלקי. מניה בלי נתוני מחיר לא נכנסת למאגר.")}
                        </p>
                        {(universeStats.pool_changes.no_data_sample?.length ?? 0) > 0 && (
                          <details className="text-xs">
                            <summary className="cursor-pointer text-gray-500 hover:text-gray-400">
                              {t("Which stocks are missing? ({n})", "אילו מניות חסרות? ({n})",
                                  { n: universeStats.pool_changes.no_data_count ?? 0 })}
                            </summary>
                            <div className="mt-1 flex flex-wrap gap-1">
                              {universeStats.pool_changes.no_data_sample!.map((s) => (
                                <span key={s} className="font-mono bg-gray-800 text-gray-400 rounded px-1.5 py-0.5">
                                  {s}
                                </span>
                              ))}
                            </div>
                          </details>
                        )}
                      </div>
                    ) : null}
                  </div>
                );
              })()}

              <div>
                <p className="text-xs text-green-400 mb-1">
                  {t("Entered", "נכנסו")} ({universeStats.pool_changes.entered.length})
                </p>
                {universeStats.pool_changes.entered.length > 0 ? (
                  <div className="flex flex-wrap gap-1">
                    {universeStats.pool_changes.entered.map((s) => (
                      <span key={s} className="font-mono text-xs bg-green-900/25 text-green-300 rounded px-1.5 py-0.5">
                        {s}
                      </span>
                    ))}
                  </div>
                ) : (
                  <p className="text-xs text-gray-600">{t("None", "אין")}</p>
                )}
              </div>

              <div>
                <p className="text-xs text-red-400 mb-1">
                  {t("Exited", "יצאו")} ({universeStats.pool_changes.exited.length})
                </p>
                {universeStats.pool_changes.exited.length > 0 ? (
                  <div className="flex flex-wrap gap-1">
                    {universeStats.pool_changes.exited.map((s) => (
                      <span key={s} className="font-mono text-xs bg-red-900/25 text-red-300 rounded px-1.5 py-0.5">
                        {s}
                      </span>
                    ))}
                  </div>
                ) : (
                  <p className="text-xs text-gray-600">{t("None", "אין")}</p>
                )}
              </div>

              {universeStats.pool_changes.held_sticky > 0 && (
                <p className="text-xs text-gray-500">
                  {t("{n} stocks dropped out of the ranking but are held until their deep analysis completes",
                      "{n} מניות ירדו מהדירוג אך מוחזקות במאגר עד שיושלם עליהן ניתוח מעמיק",
                      { n: universeStats.pool_changes.held_sticky })}
                </p>
              )}

              <p className="text-xs text-gray-500 border-t border-gray-700/60 pt-2">
                {t("⚠️ This list is a scanning budget only — it decides which stocks get deep AI analysis this week. Leaving it is NOT a sell signal. A stock a user holds, or one with a live recommendation, keeps being analyzed even outside the pool; a sell only ever comes from an actual analysis.", "⚠️ הרשימה הזאת היא תקציב סריקה בלבד — היא קובעת על אילו מניות מושקע ניתוח AI מעמיק השבוע. יציאה מהרשימה אינה המלצת מכירה. מניה שמשתמש מחזיק או שיש עליה המלצה פעילה ממשיכה להיות מנותחת גם מחוץ למאגר, והמלצת מכירה מגיעה רק מניתוח בפועל.")}
              </p>
            </div>
          )}

          {universeStats && universeStats.top_candidates?.length > 0 ? (
            <div className="space-y-2 mb-4">
              <p className="text-xs text-gray-500 uppercase tracking-wide">
                {t("Today's Scan Queue ({n} selected)", "מניות לסריקת היום ({n} נבחרו)", { n: universeStats.active_pool })}
              </p>
              {!poolOpen ? (
                <>
                  <div className="grid grid-cols-5 gap-1">
                    {universeStats.top_candidates.map((c) => (
                      <span key={c.symbol} className="font-mono font-bold text-white text-xs bg-gray-800 rounded px-1.5 py-1 text-center">
                        {c.symbol}
                      </span>
                    ))}
                  </div>
                  {universeStats.active_pool > universeStats.top_candidates.length && (
                    <button
                      onClick={openPool}
                      className="text-xs text-blue-400 hover:text-blue-300 underline"
                    >
                      {t("+ {n} more — show all", "+ {n} מניות נוספות — הצג את כולן",
                          { n: universeStats.active_pool - universeStats.top_candidates.length })}
                    </button>
                  )}
                </>
              ) : (
                <div className="space-y-2">
                  <div className="flex items-center justify-between">
                    <p className="text-xs text-gray-500">
                      {poolLoading
                        ? (t("Loading...", "טוען..."))
                        : t("{done} of {total} already analyzed", "{done} מתוך {total} כבר נותחו",
                            { done: pool?.analyzed ?? 0, total: pool?.count ?? 0 })}
                    </p>
                    <button
                      onClick={() => setPoolOpen(false)}
                      className="text-xs text-gray-400 hover:text-gray-300"
                    >
                      {t("Collapse", "סגור")}
                    </button>
                  </div>

                  <div className="max-h-96 overflow-y-auto space-y-1 pe-1">
                    {(pool?.stocks || []).map((s) => {
                      const a = s.analysis;
                      const buySide = a && ["BUY", "STRONG_BUY"].includes(a.recommendation_type);
                      const sellSide = a && ["SELL", "STRONG_SELL"].includes(a.recommendation_type);
                      const verdict = !a
                        ? (t("not analyzed yet", "טרם נותחה"))
                        : a.status === "REJECTED"
                        ? (t("rejected", "נדחתה בוועדה"))
                        : a.recommendation_type;
                      return (
                        <div
                          key={s.symbol}
                          className="flex items-center gap-2 text-xs bg-gray-800/50 rounded px-2 py-1.5"
                        >
                          <span className="font-mono font-bold text-white w-16 shrink-0">{s.symbol}</span>
                          <span className="text-gray-500 truncate flex-1 min-w-0">{s.name}</span>
                          <span
                            className={`shrink-0 ${
                              buySide ? "text-green-400" : sellSide ? "text-red-400" : "text-gray-500"
                            }`}
                          >
                            {verdict}
                          </span>
                          {a ? (
                            <div className="flex gap-1 shrink-0">
                              <Link
                                to={`/research/${a.recommendation_id}`}
                                className="px-1.5 py-0.5 rounded bg-blue-900/40 text-blue-300 hover:bg-blue-900/70"
                              >
                                {t("Fundamental", "כלכלי")}
                              </Link>
                              <Link
                                to={`/technical/${a.recommendation_id}`}
                                className="px-1.5 py-0.5 rounded bg-purple-900/40 text-purple-300 hover:bg-purple-900/70"
                              >
                                {t("Technical", "טכני")}
                              </Link>
                            </div>
                          ) : (
                            <span className="text-gray-600 shrink-0">
                              {t("queued", "בתור לסריקה")}
                            </span>
                          )}
                        </div>
                      );
                    })}
                  </div>
                </div>
              )}
            </div>
          ) : universeStats ? (
            <div className="flex flex-col items-center justify-center py-6 text-center mb-4">
              <p className="text-2xl mb-2">📭</p>
              <p className="text-sm text-gray-400 font-medium">
                {t("Screener hasn't run yet", "הסקרינר טרם רץ")}
              </p>
              <p className="text-xs text-gray-600 mt-1">
                {t("Click 'Run Now' to score the universe", "לחץ 'הרץ עכשיו' לבצע סינון ראשוני")}
              </p>
            </div>
          ) : null}

          {screenerResult && (
            <div className={`p-3 rounded-xl text-xs ${screenerResult.error ? "bg-red-900/20 text-red-400" : "bg-blue-900/20 text-blue-300"}`}>
              {screenerResult.error ? screenerResult.error : (
                <span>
                  {t("Scored", "דורגו")} {screenerResult.passed_filter ?? 0} |{" "}
                  <span className="text-blue-300">
                    {t("In pool", "במאגר")}: {screenerResult.pool_size ?? screenerResult.selected ?? 0}
                  </span>{" "}
                  | <span className="text-green-400">+{screenerResult.entered ?? 0}</span>{" "}
                  <span className="text-red-400">−{screenerResult.exited ?? 0}</span>
                </span>
              )}
            </div>
          )}
        </div>
      </div>

      {/* Earnings Monitoring */}
      <div className="bg-gray-900 rounded-2xl p-6 border border-gray-800">
        <div className="flex items-center justify-between mb-4">
          <div>
            <h2 className="font-bold">{t("Earnings Monitoring", "מעקב דוחות כספיים")}</h2>
            <p className="text-xs text-gray-400 mt-0.5">
              {t("Checks daily at 07:30. Every company that reports is analyzed immediately — that's the primary engine. A full-universe sweep runs as a safety net every ~80 days.", "בודק כל יום ב-07:30. כל חברה שמפרסמת דוח מנותחת מיד — זה המנוע העיקרי. סריקה מלאה על כל היקום רצה כרשת ביטחון כל ~80 יום.")}
            </p>
          </div>
          <div className="flex items-center gap-2">
            <button
              onClick={handleCheckEarningsNow}
              disabled={earningsChecking}
              className="text-xs bg-blue-600 hover:bg-blue-700 disabled:bg-gray-700 text-white px-3 py-1.5 rounded-lg"
            >
              {earningsChecking ? (t("Checking...", "בודק...")) : (t("Check Now", "בדוק עכשיו"))}
            </button>
            <button
              onClick={handleRequeueReporters}
              disabled={batchStarting}
              className="text-xs bg-amber-700 hover:bg-amber-600 disabled:bg-gray-700 text-white px-3 py-1.5 rounded-lg"
              title={t("Re-queue reporters that never got a real analysis", "מחזיר לתור כל חברה שדיווחה ולא נותחה באמת (למשל בזמן נפילת מנוע)")}
            >
              {batchStarting ? (t("Checking...", "בודק...")) : (t("Re-queue reporters", "נתח דוחות שלא נותחו"))}
            </button>
            <button
              onClick={handleRunQuarterlyBatch}
              disabled={batchStarting}
              className="text-xs bg-purple-700 hover:bg-purple-600 disabled:bg-gray-700 text-white px-3 py-1.5 rounded-lg"
              title={t("Resume today's quarterly batch (if a deploy killed it)", "המשך את אצוות הסריקה הרבעונית של היום (אם נעצרה בפריסה)")}
            >
              {batchStarting ? (t("Starting...", "מפעיל...")) : (t("Resume Quarterly Batch", "המשך סריקה רבעונית"))}
            </button>
            <button
              onClick={handleResetEarnings}
              className="text-xs text-red-400 hover:text-red-300 border border-red-900/40 px-2 py-1.5 rounded-lg"
              title={t("Clear all earnings data from Redis", "מחק את כל נתוני הדוחות מ-Redis")}
            >
              {t("Reset", "איפוס")}
            </button>
            <button
              onClick={loadEarningsStatus}
              className="text-xs text-gray-400 hover:text-gray-200"
            >
              {t("Refresh", "רענן")}
            </button>
          </div>
        </div>

        {/* Live sweep progress. The bar below counts earnings reporters and
            barely moves while the sweep runs, so a working batch and a stalled
            one looked identical — and "already running" read as a failure. */}
        {qStatus?.active && (
          <div className="mb-4 p-3 rounded-xl bg-gray-800/60 border border-gray-700">
            <div className="flex items-center justify-between text-xs mb-2">
              <span className="text-gray-300">
                {t("Quarterly sweep {quarter}", "סריקה רבעונית {quarter}", { quarter: qStatus.quarter })}
                {qStatus.batch_running && (
                  <span className="ml-2 text-purple-300">
                    {t("· batch running now", "· אצווה רצה כעת")}
                  </span>
                )}
              </span>
              <span className="text-gray-400 font-mono">
                {qStatus.done}/{qStatus.total} ({qStatus.progress_pct}%)
              </span>
            </div>
            <div className="h-2 bg-gray-900 rounded-full overflow-hidden">
              <div
                className="h-full bg-purple-500 transition-all"
                style={{ width: `${Math.min(100, qStatus.progress_pct)}%` }}
              />
            </div>
            <p className="text-xs text-gray-500 mt-2">
              {t("{n} remaining. Each analysis takes 1-3 minutes and a batch does up to 75, so one to three hours.",
                  "נותרו {n} מניות. כל ניתוח לוקח 1-3 דקות, ואצווה אחת מנתחת עד 75 מניות — כלומר שעה עד שלוש.",
                  { n: qStatus.remaining })}
            </p>
          </div>
        )}

        {batchResult && (
          <div className={`mb-4 p-3 rounded-xl text-xs ${batchResult.error ? "bg-red-900/20 text-red-400" : "bg-purple-900/20 text-purple-300"}`}>
            {batchResult.error
              ? batchResult.error
              : batchResult.started
                ? t("Batch running — {n} in queue. Watch the scan log.",
                      "האצווה רצה ברקע — {n} מניות בתור. עקוב ביומן הסריקות.", { n: batchResult.remaining_before })
                : batchResult.reason === "batch already running"
                  ? (t("A batch is already running — this is not an error. Watch the bar above.", "אצווה כבר רצה — זו אינה שגיאה. עקוב אחרי הפס למעלה."))
                  : t("Not started: {reason}{queue}", "לא הופעל: {reason}{queue}", {
                      reason: batchResult.reason,
                      queue: batchResult.remaining != null
                        ? t(" (queued: {n})", " (בתור: {n})", { n: batchResult.remaining })
                        : "",
                    })}
          </div>
        )}

        {/* Check result */}
        {earningsCheckResult && (
          <div className={`mb-4 p-3 rounded-xl text-xs ${earningsCheckResult.error ? "bg-red-900/20 text-red-400" : "bg-blue-900/20 text-blue-300"}`}>
            {earningsCheckResult.error ? earningsCheckResult.error : (
              earningsCheckResult.skipped
                ? t("Skipped: {reason}", "דולג: {reason}", { reason: earningsCheckResult.reason })
                : t("Found {found} new | Reporters this quarter: {total}",
                    'נמצאו {found} דוחות חדשים | סה"כ חברות שדיווחו הרבעון: {total}',
                    { found: earningsCheckResult.past_confirmed ?? earningsCheckResult.fresh_this_run ?? 0,
                      total: earningsCheckResult.queued_total })
                  + (earningsCheckResult.demoted
                      ? t(" | {n} moved back to upcoming (no results published)",
                          ' | {n} הוחזרו ל"עתידיים" (טרם פרסמו תוצאות)', { n: earningsCheckResult.demoted })
                      : "")
            )}
          </div>
        )}

        {earningsStatus ? (
          <>
            {/* FMP not configured warning */}
            {!earningsStatus.fmp_configured && (
              <div className="mb-4 p-3 rounded-xl bg-yellow-900/20 border border-yellow-800/40 text-xs text-yellow-300">
                {t("FMP_API_KEY not set — add it in Railway to enable earnings tracking", "FMP_API_KEY לא מוגדר — הוסף ב-Railway כדי להפעיל מעקב דוחות")}
              </div>
            )}

            {/* Analysis progress. Previously this tracked reports collected
                against a 20-report trigger threshold — but that threshold was
                removed when earnings-driven analysis became the primary engine,
                so the bar measured progress toward something that no longer
                happens. What matters now is how many reporters were analysed. */}
            {(() => {
              const total = earningsStatus.queue_count ?? 0;
              const done = earningsStatus.analyzed_count ?? 0;
              const pct = total > 0 ? Math.round((done / total) * 100) : 0;
              return (
                <div className="mb-4">
                  <div className="flex items-center justify-between mb-1.5">
                    <span className="text-sm font-medium">
                      {t("Reporters analyzed", "דוחות שנותחו")}
                    </span>
                    <span className="text-sm font-bold">
                      {done}
                      <span className="text-gray-500 font-normal"> / {total}</span>
                      <span className="text-gray-500 font-normal"> ({pct}%)</span>
                    </span>
                  </div>
                  <div className="w-full bg-gray-800 rounded-full h-2.5">
                    <div
                      className={`h-2.5 rounded-full transition-all ${
                        pct >= 95 ? "bg-green-500" : pct >= 60 ? "bg-blue-500" : "bg-amber-500"
                      }`}
                      style={{ width: `${Math.min(100, pct)}%` }}
                    />
                  </div>
                  {total > done && (
                    <p className="text-xs text-gray-500 mt-1">
                      {t("{n} reporters still waiting for analysis",
                          "{n} חברות שדיווחו עדיין ממתינות לניתוח", { n: total - done })}
                    </p>
                  )}
                </div>
              );
            })()}

            {/* Status badge */}
            <div className="mb-4">
              {earningsStatus.scan_triggered ? (
                <div className="inline-flex items-center gap-2 bg-green-900/30 border border-green-800/50 rounded-lg px-3 py-1.5 text-xs text-green-300">
                  <span className="w-2 h-2 bg-green-400 rounded-full" />
                  {t("Quarterly scan triggered — {when}", "סריקה רבעונית הושקה — {when}",
                      { when: earningsStatus.scan_triggered })}
                </div>
              ) : (
                <div className="inline-flex items-center gap-2 bg-gray-800 rounded-lg px-3 py-1.5 text-xs text-gray-400">
                  <span className="w-2 h-2 bg-gray-500 rounded-full" />
                  {t("No full sweep running — new reports are analyzed as they arrive", "אין סריקה מלאה פעילה — דוחות חדשים מנותחים מיד עם פרסומם")}
                </div>
              )}
            </div>

            {/* Confirmed — already reported, with analysis status */}
            {earningsStatus.companies?.length > 0 && (
              <div className="mb-3">
                <div className="flex items-center justify-between mb-2">
                  <p className="text-xs text-gray-500 uppercase tracking-wide">
                    {t("Reported — analysis status", "פרסמו דוחות — סטטוס ניתוח")}
                  </p>
                  <p className="text-xs text-gray-400">
                    {t("{done}/{total} analyzed", "{done}/{total} נותחו",
                        { done: earningsStatus.analyzed_count ?? 0, total: earningsStatus.companies.length })}
                  </p>
                </div>
                <div className="grid grid-cols-1 md:grid-cols-2 gap-1.5 max-h-56 overflow-y-auto pr-1">
                  {earningsStatus.companies.map((c: any) => {
                    const done = c.analyzed;
                    const badge = done
                      ? { txt: t("✓ analyzed", "✓ נותחה"), cls: "text-green-300 bg-green-900/30 border-green-800/40" }
                      : c.queued
                        ? { txt: t("⏳ queued", "⏳ בתור"), cls: "text-yellow-300 bg-yellow-900/20 border-yellow-800/40" }
                        : { txt: t("• pending", "• ממתינה"), cls: "text-gray-400 bg-gray-800/40 border-gray-700" };
                    return (
                      <div key={c.symbol} className={`flex items-center gap-2 rounded-lg px-2.5 py-1.5 border ${done ? "bg-green-900/10 border-green-900/30" : "bg-gray-800/30 border-gray-800"}`}>
                        <span className="font-mono font-bold text-xs text-white w-14">{c.symbol}</span>
                        <span className="text-xs text-gray-500" title={t("report date", "תאריך הדוח")}>
                          {c.earnings_date}
                        </span>
                        {/* The analysis date makes the claim checkable: it has
                            to fall on or after the report date to count. */}
                        {c.analyzed_at && (
                          <span
                            className="text-[10px] text-gray-600"
                            title={t("analysis date", "תאריך הניתוח")}
                          >
                            ← {c.analyzed_at}
                          </span>
                        )}
                        <span className={`text-[10px] px-1.5 py-0.5 rounded border ml-auto ${badge.cls}`}>{badge.txt}</span>
                      </div>
                    );
                  })}
                </div>
                <p className="text-[11px] text-gray-600 mt-1.5">
                  {t("Every reporter is analyzed eventually; reporters get queue priority. 'queued' = awaiting analysis in an upcoming batch.", "כל חברה שדיווחה מנותחת בסופו של דבר; המדווחות מקבלות עדיפות בתור. 'בתור' = ממתינה לניתוח בסבב הקרוב.")}
                </p>
              </div>
            )}

            {/* Pending — upcoming (not yet reported) */}
            {earningsStatus.pending?.length > 0 && (
              <div>
                <p className="text-xs text-gray-500 uppercase tracking-wide mb-2">
                  {t("Upcoming — not yet reported", "עתידיים — ממתינים לפרסום")}
                </p>
                <div className="grid grid-cols-2 gap-1.5 max-h-36 overflow-y-auto pr-1">
                  {earningsStatus.pending.map((c: any) => (
                    <div key={c.symbol} className="flex items-center justify-between bg-gray-800/40 border border-gray-700/40 rounded-lg px-2.5 py-1.5">
                      <span className="font-mono font-bold text-xs text-gray-300">{c.symbol}</span>
                      <span className="text-xs text-gray-500">{c.earnings_date}</span>
                    </div>
                  ))}
                </div>
              </div>
            )}

            {/* Last check */}
            {earningsStatus.last_check && (
              <p className="text-xs text-gray-600 mt-3">
                {t("Last check:", "בדיקה אחרונה:")}{" "}
                {new Date(earningsStatus.last_check).toLocaleString(locale)}
              </p>
            )}
          </>
        ) : (
          <div className="text-center py-6 text-gray-500 text-sm">
            {t("Loading earnings data...", "טוען נתוני דוחות...")}
          </div>
        )}
      </div>

      {/* AI Full Scan Trigger */}
      <div className="bg-gray-900 rounded-2xl p-6 border border-gray-800">
        <div className="flex items-start justify-between gap-4">
          <div className="flex-1">
            <h2 className="font-bold mb-1">{t("Run Full AI Scan", "סריקת AI מלאה")}</h2>
            <p className="text-xs text-gray-400 mb-2">
              {t("Runs full AI analysis on the stocks in the scan pool (80 LONG + 20 SHORT, up to 140 with sticky holds) — 3 concurrent until done. A stock analyzed in the last 14 days is skipped unless it has reported since. Full-universe coverage comes from the quarterly sweep, not from here.", "מריץ ניתוח AI מלא על המניות שבמאגר הסריקה (80 LONG + 20 SHORT, ועד 140 עם המניות המוחזקות) — 3 במקביל עד סיום. מניה שנותחה ב-14 הימים האחרונים מדולגת, אלא אם פרסמה דוח מאז. כיסוי כל היקום נעשה בסריקה הרבעונית, לא כאן.")}
            </p>
            <div className="flex items-center gap-2 text-xs text-gray-500 bg-gray-800/50 rounded-lg px-3 py-2 w-fit flex-wrap">
              <span className="text-blue-400">1.</span>
              <span>{t("Refresh Universe", "רענן יקום")}</span>
              <span className="text-gray-700">→</span>
              <span className="text-blue-400">2.</span>
              <span>{t("Run Screener", "הרץ סקרינר")}</span>
              <span className="text-gray-700">→</span>
              <span className="text-green-400">3.</span>
              <span className="text-green-400 font-medium">{t("Scan Now", "סרוק עכשיו")}</span>
            </div>

            {/* Live progress during scan */}
            {scanRunning && scanStatus && scanStatus.scanned > 0 && (
              <div className="mt-3 p-3 rounded-xl bg-blue-900/20 border border-blue-900/30 text-xs text-blue-300 space-y-1">
                <p className="font-medium">
                  {t("Scanning...", "סורק...")} ({scanStatus.scanned}/{scanStatus.total})
                </p>
                <p>
                  <span className="text-green-400">{t("Approved", "אושרו")}: {scanStatus.approved}</span>{" "}|{" "}
                  <span className="text-red-400">{t("Rejected", "נדחו")}: {scanStatus.rejected}</span>
                  {scanStatus.errors > 0 && <span className="text-yellow-400"> | {t("Errors", "שגיאות")}: {scanStatus.errors}</span>}
                </p>
                {scanStatus.symbols_done?.length > 0 && (
                  <p className="font-mono text-gray-400 break-all">{scanStatus.symbols_done.slice(-10).join(", ")}</p>
                )}
              </div>
            )}

            {/* Final result */}
            {!scanRunning && scanResult?.done && scanStatus && (
              <div className="mt-3 p-3 rounded-xl bg-green-900/20 border border-green-900/30 text-xs text-green-300 space-y-1">
                <p className="font-medium text-green-400">✓ {t("Scan complete!", "הסריקה הושלמה!")}</p>
                <p>
                  {t("Scanned", "נסרקו")}: <strong>{scanStatus.scanned}</strong> |{" "}
                  <span className="text-green-400">{t("Approved", "אושרו")}: {scanStatus.approved}</span> |{" "}
                  <span className="text-red-400">{t("Rejected", "נדחו")}: {scanStatus.rejected}</span>
                </p>
              </div>
            )}

            {scanResult?.error && (
              <div className="mt-3 p-3 rounded-xl bg-red-900/20 text-red-400 text-xs">
                {scanResult.error}
              </div>
            )}

            {!scanRunning && !scanResult && (
              <p className="text-xs text-gray-600 mt-3">
                {t("Scan runs automatically every Wednesday at 09:00 Israel time", "הסריקה רצה אוטומטית כל יום רביעי ב-09:00 שעון ישראל")}
              </p>
            )}

          </div>
          <button
            onClick={handleScanNow}
            disabled={scanRunning}
            className="shrink-0 flex items-center gap-2 bg-green-700 hover:bg-green-600 disabled:bg-gray-700 disabled:cursor-not-allowed text-white text-sm font-semibold px-5 py-3 rounded-xl transition-colors"
          >
            {scanRunning ? (
              <>
                <span className="animate-spin">⟳</span>
                {t("Scanning...", "סורק...")}
              </>
            ) : (
              <>
                <span>⚡</span>
                {t("Scan Now", "סרוק עכשיו")}
              </>
            )}
          </button>
        </div>
      </div>



      {/* Simulation Panel */}
      <div className="bg-gray-900 rounded-2xl p-6 border border-purple-900/40">
        <h2 className="font-bold mb-1 text-purple-300">
          {t("🧪 Simulation Panel — Full Flow Test", "🧪 לוח סימולציה — בדיקת זרימה מלאה")}
        </h2>
        <p className="text-xs text-gray-400 mb-5">
          {t("Test the full system: stock scan → master list → position → TA alert → notification", "בדוק את כל המערכת מקצה לקצה: סריקת מניה → רשימת מאסטר → פוזיציה → TA Alert → התראה")}
        </p>

        {/* Symbol input */}
        <div className="mb-5 flex items-center gap-3">
          <label className="text-xs text-gray-400 w-24">{t("Test symbol:", "מניה לבדיקה:")}</label>
          <input
            value={simSymbol}
            onChange={e => setSimSymbol(e.target.value.toUpperCase())}
            className="bg-gray-800 border border-gray-700 rounded-lg px-3 py-1.5 text-sm font-mono w-28 text-white"
            placeholder="e.g. MU"
          />
        </div>

        <div className="space-y-3">
          {[
            {
              step: 1,
              icon: "⚡",
              title: t("Run Full AI Scan", "הרץ סריקת AI מלאה"),
              desc: t("Claude analyzes {symbol} and decides BUY/SELL/HOLD",
                       "Claude מנתח את {symbol} ומחליט BUY/SELL/HOLD", { symbol: simSymbol }),
              action: async () => {
                const r = await marketApi.scanPoolNow();
                return r;
              },
            },
            {
              step: 3,
              icon: "💼",
              title: t("Create Test Position ({symbol})", "צור פוזיציית בדיקה ({symbol})", { symbol: simSymbol }),
              desc: t("Adds {symbol} to your portfolio (10 units) so TA scan alerts fire to you",
                      "מוסיף {symbol} לתיק שלך (10 יחידות) כדי שה-TA scan ישלח לך התראות", { symbol: simSymbol }),
              action: async () => marketApi.simulateCreatePosition(simSymbol),
              removeAction: async () => marketApi.simulateRemovePosition(simSymbol),
            },
            {
              step: 4,
              icon: "📊",
              title: t("Run TA Scan Now", "הפעל TA Scan עכשיו"),
              desc: t("Immediate technical analysis — if BUY/SELL signal, you get an alert", "ניתוח טכני מיידי — אם יש סיגנל BUY/SELL תקבל התראה"),
              action: async () => marketApi.simulateTaScan(),
            },
            {
              step: 5,
              icon: "🔔",
              title: t("Send Test Notification", "שלח התראת בדיקה"),
              desc: t("Sends alert to all channels (Push + SMS + Email + Inbox)", "שולח התראה ישירה לכל הערוצים (Push + SMS + Email + תיבת דואר)"),
              action: async () => marketApi.simulateTestNotification(),
            },
            {
              step: 6,
              icon: "🧠",
              title: t("AI Engines Check", "בדיקת 3 מנועי ה-AI"),
              desc: t("Real full analysis of {symbol} — verifies Claude, GPT (news) and Gemini (macro) all fire. Takes 1-3 min, costs ~$0.10-0.25",
                      "ניתוח אמיתי מלא של {symbol} — מוודא ש-Claude, GPT (חדשות) ו-Gemini (מאקרו) כולם פועלים. לוקח 1-3 דקות ועולה ~10-25 סנט",
                      { symbol: simSymbol }) + (isHe ? ". בדיקה בלבד: לא מתפרסם ללקוחות." : ". A test only: nothing is published."),
              action: async () => marketApi.simulateAiEnginesCheck(simSymbol),
            },
            {
              step: 7,
              icon: "🛠️",
              title: t("Admin Channel + Budget Check", "בדיקת ערוץ אדמין + תקציב"),
              desc: t("Sends a test message to the admin channel and shows today's estimated spend + cap", "שולח הודעת בדיקה לערוץ האדמין ומציג את ההוצאה היומית המוערכת והתקרה"),
              action: async () => marketApi.simulateTestAdminAlert(),
            },
            {
              step: 8,
              icon: "📡",
              title: t("Price Sources Check", "בדיקת מקורות מחיר"),
              desc: t("Probes Yahoo, Alpaca, FMP, Finnhub and Polygon one by one on {symbol} and shows which return a price. Free and instant — no AI.",
                      "בודק אחד-אחד את Yahoo, Alpaca, FMP, Finnhub ו-Polygon על {symbol} ומראה מי מחזיר מחיר. חינם ומיידי — בלי AI.",
                      { symbol: simSymbol }),
              action: async () => marketApi.checkPriceSources(simSymbol),
            },
            {
              step: 9,
              icon: "💾",
              title: t("Download Full Backup", "הורד גיבוי מלא"),
              desc: t("Downloads all data (one CSV per table, zipped) to your machine. Railway only offers backups on the Pro plan — this is the actual safety net. Run it before any database change.", "מוריד את כל הנתונים (קובץ CSV לכל טבלה, בתוך ZIP) למחשב שלך. Railway מספקת גיבויים רק במסלול Pro — זו רשת הביטחון בפועל. הרץ לפני כל שינוי במסד הנתונים."),
              action: async () => marketApi.downloadBackup(),
            },
            {
              step: 10,
              icon: "🔎",
              title: t("Earnings Check for a Symbol", "בדיקת דוח לחברה"),
              desc: t("Shows what every earnings calendar says about {symbol} — what we stored, what Finnhub says about past and future, what Nasdaq says — and the verdict the watcher reaches. Free and instant.",
                      'מראה מה כל לוח הדוחות אומר על {symbol} — מה רשום אצלנו, מה Finnhub אומר על העבר ועל העתיד, ומה נאסד"ק אומר — ואיזו מסקנה המערכת מסיקה. חינם ומיידי.',
                      { symbol: simSymbol }),
              action: async () => marketApi.checkEarningsForSymbol(simSymbol),
            },
            {
              step: 11,
              icon: "☀️",
              title: t("Send Me the Morning Brief", "שלח לי את עדכון הבוקר"),
              desc: t("Sends you, now, the morning update users receive: the last US session and the stocks you follow. Free — no AI.",
                      "שולח לך עכשיו את עדכון הבוקר שמשתמשים מקבלים: יום המסחר האחרון בארה\"ב והמניות שאתה עוקב אחריהן. חינם — בלי AI."),
              action: async () => marketApi.simulateMorningBrief(),
            },
            {
              step: 12,
              icon: "🩺",
              title: t("Send the Admin Status Report", "שלח את דוח המערכת"),
              desc: t("Sends the daily system status message to the admin channel now. Free.",
                      "שולח עכשיו לערוץ האדמין את דוח מצב המערכת היומי. חינם."),
              action: async () => marketApi.simulateDailyStatus(),
            },
          ].map(({ step, icon, title, desc, action, removeAction }: any) => (
            <div key={step} className="flex items-start gap-4 bg-gray-800/40 rounded-xl p-4 border border-gray-700/40">
              <div className="flex flex-col items-center gap-1 shrink-0">
                <span className="w-7 h-7 rounded-full bg-purple-900/60 border border-purple-700/50 flex items-center justify-center text-xs font-bold text-purple-300">
                  {step}
                </span>
                <span className="text-lg">{icon}</span>
              </div>
              <div className="flex-1 min-w-0">
                <p className="text-sm font-medium text-white">{title}</p>
                <p className="text-xs text-gray-500 mt-0.5">{desc}</p>
                {simStep[step] && (
                  step === 10 && simStep[step].verdict ? (
                    <div className="mt-2 space-y-1 text-xs">
                      <p className="text-sm font-medium text-white">{simStep[step].verdict}</p>
                      {[
                        [t("stored as reported", "רשום אצלנו כדיווחה"),
                         String(simStep[step].stored?.in_reported_set)],
                        [t("recorded report date", "תאריך הדוח שרשום אצלנו"),
                         simStep[step].recorded_date || "—"],
                        [t("Finnhub — upcoming", "Finnhub — עתידי"),
                         simStep[step].finnhub_upcoming],
                        [t("Finnhub — already reported", "Finnhub — כבר דיווחה"),
                         simStep[step].finnhub_reported],
                        [t("Nasdaq on recorded date", "נאסד\"ק בתאריך הרשום"),
                         simStep[step].nasdaq_on_recorded_date || "—"],
                      ].map(([label, value]) => (
                        <div key={label} className="flex gap-2 px-2 py-1 rounded bg-gray-800/40">
                          <span className="text-gray-400 whitespace-nowrap">{label}:</span>
                          <span className="text-gray-300 break-all">{value}</span>
                        </div>
                      ))}
                    </div>
                  ) : step === 8 && simStep[step].sources ? (
                    <div className="mt-2 space-y-1.5">
                      <p className="text-sm font-medium text-white">{simStep[step].verdict}</p>
                      {(simStep[step].sources as any[]).map((s) => (
                        <div
                          key={s.source}
                          className={`flex items-center gap-2 text-xs px-2 py-1 rounded ${
                            s.ok
                              ? "bg-green-900/20 text-green-300"
                              : s.configured
                              ? "bg-red-900/20 text-red-300"
                              : "bg-gray-800/60 text-gray-500"
                          }`}
                        >
                          <span>{s.ok ? "✅" : s.configured ? "❌" : "⚪"}</span>
                          <span className="font-medium whitespace-nowrap">{s.source}</span>
                          <span className="truncate">{s.detail}</span>
                          {!s.ok && s.hint && (
                            <span className="text-gray-500 whitespace-nowrap">· {s.hint}</span>
                          )}
                        </div>
                      ))}
                      <div
                        className={`text-xs px-2 py-1 rounded ${
                          simStep[step].batch_quotes?.ok
                            ? "bg-green-900/20 text-green-300"
                            : "bg-yellow-900/20 text-yellow-300"
                        }`}
                      >
                        {simStep[step].batch_quotes?.ok ? "✅" : "⚠️"}{" "}
                        {t("Batch quotes (screener): ", "ציטוטים מרובים (פרה-סקרינר): ")}
                        {simStep[step].batch_quotes?.detail}
                      </div>

                      {/* A probe says whether a provider answers right now; this
                          says how each has behaved across every real analysis
                          this week, and whether the breaker is skipping it. */}
                      {simStep[step].health && !simStep[step].health.error && (
                        <div className="mt-3">
                          <p className="text-xs text-gray-400 font-medium mb-1">
                            {t("Provider health — last 7 days, from real analyses", "בריאות הספקים — 7 ימים אחרונים, מתוך ניתוחים אמיתיים")}
                          </p>
                          <div className="overflow-x-auto">
                            <table className="text-xs w-full">
                              <thead className="text-gray-500">
                                <tr>
                                  <th className="text-right py-1 pr-2">{t("Provider", "ספק")}</th>
                                  <th className="text-right py-1 pr-2">{t("OK", "הצליח")}</th>
                                  <th className="text-right py-1 pr-2">{t("Fail", "נכשל")}</th>
                                  <th className="text-right py-1 pr-2">%</th>
                                  <th className="text-right py-1">{t("State", "מצב")}</th>
                                </tr>
                              </thead>
                              <tbody>
                                {Object.entries(simStep[step].health as Record<string, any>).map(([name, h]) => {
                                  const pct = h.success_pct;
                                  const tone =
                                    pct === null || pct === undefined ? "text-gray-500"
                                    : pct >= 80 ? "text-green-300"
                                    : pct >= 40 ? "text-yellow-300"
                                    : "text-red-300";
                                  return (
                                    <tr key={name} className="border-t border-gray-800">
                                      <td className="py-1 pr-2 font-mono text-gray-200">{name}</td>
                                      <td className="py-1 pr-2 text-gray-300">{h.ok}</td>
                                      <td className="py-1 pr-2 text-gray-300">{h.fail}</td>
                                      <td className={`py-1 pr-2 font-medium ${tone}`}>{pct ?? "—"}</td>
                                      <td className="py-1 text-gray-400">
                                        {h.skipped_now
                                          ? t("skipped {n}m", "מדולג {n} דק׳", { n: Math.ceil(h.skipped_for_seconds / 60) })
                                          : h.consecutive_failures > 0
                                            ? t("{n} in a row", "{n} כשלונות ברצף", { n: h.consecutive_failures })
                                            : (t("active", "פעיל"))}
                                      </td>
                                    </tr>
                                  );
                                })}
                              </tbody>
                            </table>
                          </div>
                        </div>
                      )}

                      {/* Which of the figures a verdict rests on actually arrive,
                          and from which layer. "FCF missing for FISV" is an
                          anecdote; "FCF missing in 38% of analyses and FMP filled
                          none" names the fix. */}
                      {simStep[step].fundamentals && !simStep[step].fundamentals.error && (
                        <div className="mt-3">
                          <p className="text-xs text-gray-400 font-medium mb-1">
                            {t("Fundamentals coverage — how often each figure arrived, and from where", "כיסוי נתוני יסוד — כמה מהניתוחים קיבלו כל נתון, ומאיזה מקור")}
                          </p>
                          <div className="overflow-x-auto">
                            <table className="text-xs w-full">
                              <thead className="text-gray-500">
                                <tr>
                                  <th className="text-right py-1 pr-2">{t("Field", "נתון")}</th>
                                  <th className="text-right py-1 pr-2">{t("Got", "התקבל")}</th>
                                  <th className="text-right py-1 pr-2">{t("Missing", "חסר")}</th>
                                  <th className="text-right py-1 pr-2">%</th>
                                  <th className="text-right py-1">{t("Filled by", "מקור")}</th>
                                </tr>
                              </thead>
                              <tbody>
                                {Object.entries(simStep[step].fundamentals as Record<string, any>).map(([field, f]) => {
                                  const pct = f.coverage_pct;
                                  const tone =
                                    pct === null || pct === undefined ? "text-gray-500"
                                    : pct >= 90 ? "text-green-300"
                                    : pct >= 60 ? "text-yellow-300"
                                    : "text-red-300";
                                  const by = Object.entries(f.filled_by || {}) as [string, number][];
                                  return (
                                    <tr key={field} className="border-t border-gray-800">
                                      <td className="py-1 pr-2 font-mono text-gray-200">{field}</td>
                                      <td className="py-1 pr-2 text-gray-300">{f.present}</td>
                                      <td className="py-1 pr-2 text-gray-300">{f.missing}</td>
                                      <td className={`py-1 pr-2 font-medium ${tone}`}>{pct ?? "—"}</td>
                                      <td className="py-1 text-gray-400">
                                        {by.length ? by.map(([src, n]) => `${src} ${n}`).join(" · ") : "—"}
                                      </td>
                                    </tr>
                                  );
                                })}
                              </tbody>
                            </table>
                          </div>
                          <p className="text-xs text-gray-600 mt-1">
                            {t("Counting starts from this deploy and fills in with each analysis.", "הספירה מתחילה מהפריסה הזאת ומתמלאת עם כל ניתוח.")}
                          </p>
                        </div>
                      )}
                    </div>
                  ) : step === 6 && simStep[step].engines ? (
                    <div className="mt-2 space-y-1.5">
                      {Object.entries(simStep[step].engines as Record<string, { ok: boolean; detail: string }>).map(([engine, res]) => {
                        const labels: Record<string, string> = {
                          claude: t("Claude — fundamental + senior", "Claude — פונדמנטלי + ועדה"),
                          openai_news: t("GPT — news analysis", "GPT — ניתוח חדשות"),
                          gemini_macro: t("Gemini — macro", "Gemini — מאקרו"),
                        };
                        return (
                          <div key={engine} className={`flex items-start gap-2 text-xs px-2 py-1 rounded ${res.ok ? "bg-green-900/20 text-green-300" : "bg-red-900/20 text-red-300"}`}>
                            <span>{res.ok ? "✅" : "❌"}</span>
                            <span className="font-medium whitespace-nowrap">{labels[engine] || engine}</span>
                            <span dir="ltr" className="text-gray-400 break-words min-w-0 text-start">{res.detail}</span>
                          </div>
                        );
                      })}
                      {simStep[step].news_sources && Object.keys(simStep[step].news_sources).length > 0 && (
                        <p className="text-xs text-cyan-400/80">
                          📰 {t("News sources:", "מקורות חדשות:")}{" "}
                          {Object.entries(simStep[step].news_sources as Record<string, number>)
                            .map(([src, n]) => `${src} (${n})`).join(" · ")}
                          {" — "}{simStep[step].news_articles_total} {t("articles", "כתבות")}
                        </p>
                      )}
                      {simStep[step].data_sources && (
                        <div className="mt-1 space-y-1">
                          <p className="text-xs text-gray-400 font-medium">{t("Data sources:", "מקורות נתונים:")}</p>
                          {Object.entries(simStep[step].data_sources as Record<string, { ok: boolean; detail: string }>).map(([src, res]) => {
                            const srcLabels: Record<string, string> = {
                              price_fundamentals: t("Price + fundamentals", "מחיר + פונדמנטלס (Yahoo/TASE)"),
                              social_sentiment: t("Social sentiment", "סנטימנט רשתות"),
                              news: t("News", "חדשות"),
                              grok_x: t("Grok — X/Twitter scan", "Grok — סריקת X/טוויטר"),
                              insider_activity: t("Insider activity", "עסקאות בעלי עניין"),
                              sec_filings: t("SEC filings", "דוחות SEC"),
                            };
                            return (
                              <div key={src} className="flex items-center gap-2 text-xs px-2 py-0.5 rounded bg-gray-800/40 text-gray-300">
                                <span>{res.ok ? "✅" : "⚠️"}</span>
                                <span className="whitespace-nowrap">{srcLabels[src] || src}</span>
                                <span className="text-gray-500 truncate">{res.detail}</span>
                              </div>
                            );
                          })}
                          {simStep[step].fetch_errors?.length > 0 && (
                            <p className="text-xs text-red-400/80">⚠ {simStep[step].fetch_errors.join(" | ")}</p>
                          )}
                        </div>
                      )}
                      <p className="text-xs text-gray-500">
                        {simStep[step].workflow_status === "saved"
                          ? t("New recommendation saved (#{id})", "נשמרה המלצה חדשה (#{id})",
                              { id: simStep[step].recommendation_id })
                          : t("Status: {status}{error}", "סטטוס: {status}{error}", {
                              status: simStep[step].workflow_status || "?",
                              error: simStep[step].error ? " — " + simStep[step].error : "",
                            })}
                      </p>
                    </div>
                  ) : step === 5 && simStep[step].diagnostics ? (
                    <div className="mt-2 space-y-1.5">
                      {/* Channel status */}
                      {["push", "sms", "email", "telegram"].map((ch) => {
                        const d = simStep[step].diagnostics[ch];
                        const sent = simStep[step].channels?.includes(ch) || (ch === "telegram" && d?.test_sent);
                        const icon = sent ? "✅" : d?.will_send === false || d?.configured === false ? "❌" : "⚠️";
                        const issues = [];
                        if (ch === "telegram") {
                          if (!d?.has_bot_token) issues.push(t("no BOT_TOKEN", "אין BOT_TOKEN"));
                          else if (!d?.has_chat_id) issues.push(t("no CHAT_ID", "אין CHAT_ID"));
                        } else if (!d?.enabled) issues.push(t("disabled in settings", "כבוי בהגדרות"));
                        else if (ch === "push" && !d?.has_token) issues.push(t("no push token", "אין push token"));
                        else if (ch === "sms" && !d?.has_phone) issues.push(t("no phone", "אין טלפון"));
                        else if (ch === "sms" && !d?.twilio_configured) issues.push(t("Twilio not configured", "Twilio לא מוגדר"));
                        else if (ch === "email" && !d?.sendgrid_configured) issues.push(t("SendGrid not configured", "SendGrid לא מוגדר"));
                        return (
                          <div key={ch} className={`flex items-center gap-2 text-xs px-2 py-1 rounded ${sent ? "bg-green-900/20 text-green-300" : "bg-gray-800/60 text-gray-400"}`}>
                            <span>{icon}</span>
                            <span className="uppercase font-mono w-10">{ch}</span>
                            <span>{sent ? (t("Sent!", "נשלח!")) : issues.join(", ") || (t("failed", "נכשל"))}</span>
                          </div>
                        );
                      })}
                      {simStep[step].channels?.length === 0 && (
                        <p className="text-xs text-yellow-500 mt-1">
                          {t("No channels sent — see explanation below", "אף ערוץ לא נשלח — ראה הסבר למטה")}
                        </p>
                      )}
                    </div>
                  ) : (
                    <div className={`mt-2 p-2 rounded-lg text-xs ${simStep[step].error ? "bg-red-900/20 text-red-400" : "bg-green-900/20 text-green-300"}`}>
                      {simStep[step].error
                        ? simStep[step].error
                        : JSON.stringify(simStep[step]).slice(0, 120)}
                    </div>
                  )
                )}
              </div>
              <div className="flex flex-col gap-1 shrink-0">
                <button
                  disabled={simLoading[step]}
                  onClick={async () => {
                    setSimLoading(l => ({ ...l, [step]: true }));
                    setSimStep(s => ({ ...s, [step]: null }));
                    try {
                      const r = await action();
                      setSimStep(s => ({ ...s, [step]: r }));
                    } catch (e: any) {
                      setSimStep(s => ({ ...s, [step]: { error: e?.response?.data?.detail || String(e) } }));
                    }
                    setSimLoading(l => ({ ...l, [step]: false }));
                  }}
                  className="text-xs bg-purple-700 hover:bg-purple-600 disabled:bg-gray-700 text-white px-3 py-1.5 rounded-lg"
                >
                  {simLoading[step] ? "..." : (t("Run", "הרץ"))}
                </button>
                {removeAction && (
                  <button
                    disabled={simLoading[`${step}_rm`]}
                    onClick={async () => {
                      setSimLoading(l => ({ ...l, [`${step}_rm`]: true }));
                      try {
                        const r = await removeAction();
                        setSimStep(s => ({ ...s, [step]: r }));
                      } catch (e: any) {
                        setSimStep(s => ({ ...s, [step]: { error: e?.response?.data?.detail || String(e) } }));
                      }
                      setSimLoading(l => ({ ...l, [`${step}_rm`]: false }));
                    }}
                    className="text-xs bg-red-900/60 hover:bg-red-800/60 disabled:bg-gray-700 text-red-300 px-3 py-1.5 rounded-lg"
                  >
                    {simLoading[`${step}_rm`] ? "..." : (t("Remove", "מחק"))}
                  </button>
                )}
              </div>
            </div>
          ))}
        </div>

        <div className="mt-4 text-xs text-gray-500 space-y-1 border-t border-gray-800 pt-4">
          <p className="font-medium text-gray-400">{t("What each channel needs:", "מה נדרש לכל ערוץ?")}</p>
          <p>📧 <strong>Email</strong> — {t("Set real SENDGRID_API_KEY in Railway (not SG.xxxxx). Free up to 100 emails/day. Verify sender at sendgrid.com", "הגדר SENDGRID_API_KEY אמיתי ב-Railway (לא SG.xxxxx). חינם עד 100 מיילים/יום. אימות שולח ב-sendgrid.com")}</p>
          <p>📱 <strong>SMS</strong> — {t("Set real TWILIO_ACCOUNT_SID, AUTH_TOKEN, FROM_NUMBER in Railway. User phone must be +972XXXXXXXXX format", "הגדר TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN, TWILIO_FROM_NUMBER אמיתיים ב-Railway. טלפון משתמש חייב להיות בפורמט +972XXXXXXXXX")}</p>
          <p>✈️ <strong>Telegram</strong> — {t("Create Bot via @BotFather → set TELEGRAM_BOT_TOKEN + TELEGRAM_CHAT_ID in Railway. Send /start to bot to get Chat ID", "צור Bot ב-@BotFather → הגדר TELEGRAM_BOT_TOKEN + TELEGRAM_CHAT_ID ב-Railway. שלח /start לבוט כדי לקבל את ה-Chat ID")}</p>
          <p>🔔 <strong>Push</strong> — {t("Requires Firebase FCM + browser permission. Browser must grant notifications and register push_token", "דורש Firebase FCM + הרשאת דפדפן. הדפדפן חייב לאשר התראות ולשמור push_token")}</p>
          <p className="mt-2 text-gray-600">{t("After simulation — click 'Remove' in Step 3 to delete the test position", "אחרי הסימולציה — לחץ 'מחק' בשלב 3 להסרת הפוזיציה")}</p>
        </div>
      </div>

      {/* Quick Actions */}
      <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
        {[
          { to: "/recommendations", icon: "🎯", he: "המלצות AI", en: "AI Signals" },
          { to: "/watchlist", icon: "👁", he: "מעקב", en: "Watchlist" },
        ].map((a) => (
          <Link
            key={a.to}
            to={a.to}
            className="bg-gray-900 hover:bg-gray-800 border border-gray-800 rounded-2xl p-4 flex items-center gap-3 transition-colors"
          >
            <span className="text-2xl">{a.icon}</span>
            <span className="text-sm font-medium">{isHe ? a.he : a.en}</span>
          </Link>
        ))}
      </div>
      </>)}
    </div>
  );
};

export default FundDashboard;
