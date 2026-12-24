/**
 * Historical test of the technical signals ("time machine"). Replays the
 * live signal rules over past prices and shows what followed each signal,
 * against the S&P 500 and against an ordinary day for the same stocks.
 * Admin only; free (prices, no AI). See backend app/services/signal_backtest.py.
 */
import React, { useEffect, useRef, useState } from "react";
import { performanceApi, BacktestBlock, BacktestCompare, BacktestReport, BacktestStat } from "../../api/client";
import { useT } from "../../i18n/t";

const fmt = (v: number | null | undefined, sign = true) =>
  v == null ? "—" : `${sign && v > 0 ? "+" : ""}${v.toFixed(1)}%`;

const SignalBacktestPanel: React.FC = () => {
  const t = useT();
  const [report, setReport] = useState<BacktestReport | null>(null);
  const [compare, setCompare] = useState<BacktestCompare | null>(null);
  const [status, setStatus] = useState<any>(null);
  const [years, setYears] = useState(5);
  const [symbols, setSymbols] = useState("");
  const [busy, setBusy] = useState(false);
  const timer = useRef<number | null>(null);

  const load = async () => {
    try {
      const r = await performanceApi.signalBacktest();
      setReport(r.result);
      setCompare(r.compare ?? null);
      setStatus(r.status);
      return r.status;
    } catch {
      return null;
    }
  };

  const poll = () => {
    if (timer.current) window.clearInterval(timer.current);
    timer.current = window.setInterval(async () => {
      const st = await load();
      if (!st || st.state !== "running") {
        if (timer.current) window.clearInterval(timer.current);
        timer.current = null;
      }
    }, 5000);
  };

  useEffect(() => {
    load().then((st) => st?.state === "running" && poll());
    return () => { if (timer.current) window.clearInterval(timer.current); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const run = async (withCompare = false) => {
    setBusy(true);
    try {
      const list = symbols.split(/[\s,]+/).map((s) => s.trim().toUpperCase()).filter(Boolean);
      await performanceApi.runSignalBacktest({ years, symbols: list.length ? list : undefined, compare: withCompare });
      await load();
      poll();
    } finally {
      setBusy(false);
    }
  };

  const running = status?.state === "running";

  const Row: React.FC<{ label: string; b?: BacktestBlock; sell?: boolean }> = ({ label, b, sell }) => {
    const h: BacktestStat | undefined = b?.h20;
    if (!b || !h) return null;
    const good = (v: number | null | undefined) =>
      v == null ? "text-gray-300" : (sell ? v < 0 : v > 0) ? "text-green-400" : "text-red-400";
    return (
      <tr className="border-t border-gray-800">
        {/* .num is inline-block, which on a <td> itself breaks the table
            layout — so it goes on a span inside each cell. */}
        <td className="py-1.5 pe-2 text-xs text-gray-300">{label}</td>
        <td className="py-1.5 px-2 text-xs text-gray-400"><span className="num">{h.n}</span></td>
        <td className="py-1.5 px-2 text-xs text-gray-200"><span className="num">{h.hit_pct.toFixed(0)}%</span></td>
        <td className={`py-1.5 px-2 text-xs ${good(h.avg)}`}><span className="num">{fmt(h.avg)}</span></td>
        <td className={`py-1.5 px-2 text-xs ${good(h.avg_vs_spy)}`}><span className="num">{fmt(h.avg_vs_spy)}</span></td>
        <td className="py-1.5 ps-2 text-xs text-gray-200"><span className="num">{h.beat_spy_pct != null ? `${h.beat_spy_pct.toFixed(0)}%` : "—"}</span></td>
      </tr>
    );
  };

  const Table: React.FC<{ sell?: boolean; rows: [string, BacktestBlock | undefined][] }> = ({ sell, rows }) => (
    <div className="overflow-x-auto">
      <table className="w-full text-xs">
        <thead>
          <tr className="text-gray-500">
            <th className="text-start font-normal normal-case tracking-normal text-[11px] pb-1 pe-2"></th>
            <th className="text-start font-normal normal-case tracking-normal text-[11px] pb-1 px-2">{t("Signals", "סיגנלים")}</th>
            <th className="text-start font-normal normal-case tracking-normal text-[11px] pb-1 px-2">{sell ? t("Fell", "ירדו") : t("Rose", "עלו")}</th>
            <th className="text-start font-normal normal-case tracking-normal text-[11px] pb-1 px-2">{t("Avg. return", "תשואה ממוצעת")}</th>
            <th className="text-start font-normal normal-case tracking-normal text-[11px] pb-1 px-2">{t("vs S&P 500", "מול S&P 500")}</th>
            <th className="text-start font-normal normal-case tracking-normal text-[11px] pb-1 ps-2">{t("Right vs S&P", "צדקו מול S&P")}</th>
          </tr>
        </thead>
        <tbody>
          {rows.map(([label, b]) => <Row key={label} label={label} b={b} sell={sell} />)}
        </tbody>
      </table>
    </div>
  );

  const buy = report?.buy;
  const sell = report?.sell;
  const dd = buy?.all.drawdown20;
  const rec = buy?.all.stopped_then_recovered;

  return (
    <div className="bg-gray-900 rounded-2xl p-5 border border-gray-800 space-y-4">
      <div>
        <p className="text-sm font-semibold text-gray-200">⏳ {t("Historical signal test", "בדיקה היסטורית של הסיגנלים")}</p>
        <p className="text-[11px] text-gray-500">
          {t("Replays today's technical signal rules over past prices and measures what followed each buy and sell signal, against the S&P 500. Free — prices only, no AI.",
             "מריץ את כללי הסיגנל הטכני של היום על מחירי העבר, ובודק מה קרה אחרי כל סיגנל קנייה ומכירה, מול S&P 500. חינם — מחירים בלבד, בלי AI.")}
        </p>
      </div>

      <div className="flex flex-wrap items-end gap-2">
        <label className="text-[11px] text-gray-400">
          {t("Years", "שנים")}
          <select value={years} onChange={(e) => setYears(Number(e.target.value))}
                  className="block mt-1 bg-gray-800 border border-gray-700 rounded-lg px-2 py-1.5 text-sm text-gray-200">
            {[2, 3, 5, 7, 10].map((y) => <option key={y} value={y}>{y}</option>)}
          </select>
        </label>
        <label className="text-[11px] text-gray-400 flex-1 min-w-[180px]">
          {t("Stocks (optional, comma-separated)", "מניות (רשות, מופרדות בפסיק)")}
          <input value={symbols} onChange={(e) => setSymbols(e.target.value)} dir="ltr"
                 placeholder={t("Empty = feed, watchlists and master list", "ריק = הפיד, רשימות המעקב והרשימה הראשית")}
                 className="block w-full mt-1 bg-gray-800 border border-gray-700 rounded-lg px-2 py-1.5 text-sm text-gray-200" />
        </label>
        <button onClick={() => run()} disabled={busy || running}
                className="bg-purple-700 hover:bg-purple-600 disabled:opacity-50 text-white text-sm px-4 py-2 rounded-lg">
          {running ? t("Running...", "רץ...") : t("Run", "הרץ")}
        </button>
      </div>

      <div className="bg-gray-800/60 rounded-xl p-3 space-y-3">
        <div className="flex items-start justify-between gap-3">
          <div>
            <p className="text-xs font-semibold text-gray-200">{t("Compare indicators", "השוואת אינדיקטורים")}</p>
            <p className="text-[11px] text-gray-500 leading-relaxed">
              {t("Runs the same test twice: with today's rules, and with Bollinger bands, MACD crossovers and the 50/200-day trend added. Live signals are not changed.",
                 "מריץ את אותה בדיקה פעמיים: עם הכללים של היום, ועם תוספת של רצועות בולינגר, חציית MACD ומגמת הממוצעים 50/200. הסיגנלים החיים לא משתנים.")}
            </p>
          </div>
          <button onClick={() => run(true)} disabled={busy || running}
                  className="shrink-0 bg-purple-700 hover:bg-purple-600 disabled:opacity-50 text-white text-sm px-4 py-2 rounded-lg">
            {running ? t("Running...", "רץ...") : t("Compare", "השווה")}
          </button>
        </div>
        {compare && (
          <div className="space-y-3">
            <p className="text-[11px] text-gray-400 leading-relaxed">
              {t("{n} stocks, {from} to {to}. The two showed a different signal on {d} of days, and opposite ones on {o}.",
                 "{n} מניות, {from} עד {to}. הסיגנל היה שונה ב־{d} מהימים, והפוך ב־{o}.",
                 { n: compare.meta.symbols.length, from: compare.meta.from ?? "—", to: compare.meta.to ?? "—",
                   d: compare.differ_pct != null ? `${compare.differ_pct}%` : "—",
                   o: compare.opposite_pct != null ? `${compare.opposite_pct}%` : "—" })}
            </p>
            {(["buy", "sell"] as const).map((side) => (
              <div key={side}>
                <p className={`text-xs font-semibold mb-1 ${side === "buy" ? "text-green-400" : "text-red-400"}`}>
                  {side === "buy" ? t("Buy signals", "סיגנלי קנייה") : t("Sell signals", "סיגנלי מכירה")}
                </p>
                <Table sell={side === "sell"} rows={[
                  [t("Today", "היום"), compare.current[side].all],
                  [t("With all indicators", "עם כל האינדיקטורים"), compare.full[side].all],
                ]} />
              </div>
            ))}
            <div>
              <p className="text-xs font-semibold text-gray-300 mb-1">{t("Buy signals by year", "סיגנלי קנייה לפי שנה")}</p>
              <Table rows={Object.keys(compare.current.buy.by_year).flatMap((y) => [
                [`${y} · ${t("Today", "היום")}`, compare.current.buy.by_year[y]],
                [`${y} · ${t("With all indicators", "עם כל האינדיקטורים")}`, compare.full.buy.by_year[y]],
              ] as [string, BacktestBlock | undefined][])} />
            </div>
            <p className="text-[11px] text-gray-500 leading-relaxed">
              {t("A change is worth making only if it is better in most years, not just on average.",
                 "כדאי לשנות רק אם התוצאה טובה יותר ברוב השנים, ולא רק בממוצע.")}
            </p>
          </div>
        )}
      </div>

      {running && (
        <p className="text-xs text-amber-300">
          {status?.step === "prices"
            ? t("Fetching prices...", "מוריד מחירים...")
            : t("Replaying signals: {d} of {n} stocks", "מריץ סיגנלים: {d} מתוך {n} מניות",
                { d: status?.done ?? 0, n: status?.total ?? 0 })}
        </p>
      )}
      {status?.state === "failed" && (
        <p className="text-xs text-red-400" dir="ltr">{t("Failed", "נכשל")}: {status.error}</p>
      )}

      {report && (
        <div className="space-y-4">
          <p className="text-[11px] text-gray-500">
            {t("{n} stocks · {from} to {to} · entry at the next day's open · results 20 trading days later",
               "{n} מניות · {from} עד {to} · כניסה בפתיחה של היום הבא · תוצאה אחרי 20 ימי מסחר",
               { n: report.meta.symbols.length, from: report.meta.from ?? "—", to: report.meta.to ?? "—" })}
          </p>

          <div className="bg-gray-800/60 rounded-xl p-3 text-xs text-gray-300">
            {t("Baseline — an ordinary day in the same stocks: {up} rose after 20 days, average {avg}, {spy} vs S&P 500. A signal is useful only if it beats this.",
               "בסיס להשוואה — יום רגיל באותן מניות: {up} עלו אחרי 20 יום, ממוצע {avg}, {spy} מול S&P 500. סיגנל שווה משהו רק אם הוא עוקף את זה.",
               { up: report.baseline.h20_up_pct != null ? `${report.baseline.h20_up_pct.toFixed(0)}%` : "—",
                 avg: fmt(report.baseline.h20_avg), spy: fmt(report.baseline.h20_vs_spy) })}
          </div>

          <div>
            <p className="text-xs font-semibold text-green-400 mb-1">{t("Buy signals", "סיגנלי קנייה")}</p>
            <Table rows={[
              [t("All", "הכול"), buy?.all],
              [t("Strong", "חזקים"), buy?.by_strength?.STRONG],
              [t("Moderate", "רגילים"), buy?.by_strength?.MODERATE],
              [t("With the trend", "עם המגמה"), buy?.by_trend?.with_trend],
              [t("Against the trend", "נגד המגמה"), buy?.by_trend?.against_trend],
              [t("S&P above 200-day avg.", "S&P מעל ממוצע 200"), buy?.by_market?.spy_above_200],
              [t("S&P below 200-day avg.", "S&P מתחת לממוצע 200"), buy?.by_market?.spy_below_200],
            ]} />
          </div>

          <div>
            <p className="text-xs font-semibold text-red-400 mb-1">{t("Sell signals", "סיגנלי מכירה")}</p>
            <Table sell rows={[
              [t("All", "הכול"), sell?.all],
              [t("Strong", "חזקים"), sell?.by_strength?.STRONG],
              [t("Moderate", "רגילים"), sell?.by_strength?.MODERATE],
              [t("With the trend", "עם המגמה"), sell?.by_trend?.with_trend],
              [t("Against the trend", "נגד המגמה"), sell?.by_trend?.against_trend],
            ]} />
          </div>

          {dd && (
            <div className="bg-gray-800/60 rounded-xl p-3 text-xs text-gray-300 space-y-1">
              <p className="font-semibold text-gray-200">{t("Stop distance (buy signals, first 20 days)", "מרחק סטופ (סיגנלי קנייה, 20 הימים הראשונים)")}</p>
              {[5, 8, 10, 15].map((d) => (
                <p key={d}>
                  {t("Fell {d}% at some point: {p} · of those, ended the month up: {r}",
                     "ירדו {d}% בשלב כלשהו: {p} · מתוכן, סיימו את החודש בעלייה: {r}",
                     { d, p: dd[`fell_${d}`] != null ? `${dd[`fell_${d}`].toFixed(0)}%` : "—",
                       r: rec?.[`stop_${d}`] != null ? `${rec[`stop_${d}`].toFixed(0)}%` : "—" })}
                </p>
              ))}
              <p className="text-gray-500">
                {t("A high 'ended up' share means a stop at that distance would often have sold right before a recovery.",
                   "אחוז גבוה של 'סיימו בעלייה' אומר שסטופ במרחק הזה היה מוכר לעתים קרובות רגע לפני התאוששות.")}
              </p>
            </div>
          )}

          {buy?.by_year && Object.keys(buy.by_year).length > 1 && (
            <div>
              <p className="text-xs font-semibold text-gray-300 mb-1">{t("Buy signals by year", "סיגנלי קנייה לפי שנה")}</p>
              <Table rows={Object.entries(buy.by_year).map(([y, b]) => [y, b] as [string, BacktestBlock])} />
            </div>
          )}

          <p className="text-[11px] text-gray-500">
            {t("Limits: the stocks are today's list, so companies that collapsed or were delisted are missing, which flatters the results. No fees or slippage. Dividend and short-interest adjustments are not replayed.",
               "מגבלות: המניות הן הרשימה של היום, ולכן חברות שקרסו או נמחקו מהמסחר חסרות, וזה מייפה את התוצאות. בלי עמלות ופערי מחיר. התאמות דיבידנד ושורט לא נכללות.")}
          </p>
        </div>
      )}
    </div>
  );
};

export default SignalBacktestPanel;
