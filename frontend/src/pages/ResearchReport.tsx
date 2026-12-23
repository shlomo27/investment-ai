import React, { useEffect, useState } from "react";
import { useT } from "../i18n/t";
import { useParams, Link, useNavigate } from "react-router-dom";
import { useAppSelector, useAppDispatch } from "../store";
import { recommendationsApi } from "../api/client";
import { Recommendation, RecommendationType, QuantitativeModels } from "../types";
import FollowButton from "../components/Recommendations/FollowButton";
import Paywall from "../components/Paywall";
import { isNative } from "../platform";
import { fetchCurrentUser } from "../store/slices/authSlice";
import Collapsible from "../components/Research/Section";
import BottomLine from "../components/Research/BottomLine";
import KeyNumbers, { extractRatios } from "../components/Research/KeyNumbers";
import type { Row as NumberRow } from "../components/Research/KeyNumbers";
import { recTypeLabel, timingLabel } from "../i18n/labels";

// ─── Helpers ────────────────────────────────────────────────────────────────────

const recColor = (type: string) => {
  if (type === "STRONG_BUY") return "bg-green-500/20 text-green-300 border-green-600/40";
  if (type === "BUY") return "bg-green-900/30 text-green-400 border-green-700/40";
  if (type === "STRONG_SELL") return "bg-red-500/20 text-red-300 border-red-600/40";
  if (type === "SELL") return "bg-red-900/30 text-red-400 border-red-700/40";
  return "bg-gray-800 text-gray-300 border-gray-700";
};

const directionBadge = (bias?: string) => {
  if (bias === "LONG") return "bg-green-900/40 text-green-300 border border-green-700/40";
  if (bias === "SHORT") return "bg-red-900/40 text-red-300 border border-red-700/40";
  return "bg-gray-800 text-gray-400 border border-gray-700";
};

const ScoreBar: React.FC<{ value: number; max?: number; color?: string }> = ({
  value, max = 100, color = "bg-blue-500",
}) => (
  <div className="flex items-center gap-2">
    <div className="flex-1 bg-gray-800 rounded-full h-1.5">
      <div className={`${color} h-1.5 rounded-full`} style={{ width: `${(value / max) * 100}%` }} />
    </div>
    <span className="text-xs text-gray-300 w-8 text-right">{value.toFixed(0)}</span>
  </div>
);

// ─── Quant model helpers ─────────────────────────────────────────────────────────

const upColor = (pct?: number) =>
  pct == null ? "text-gray-400" : pct >= 0 ? "text-green-400" : "text-red-400";

const fmtPct = (v?: number) =>
  v == null ? "—" : `${v >= 0 ? "+" : ""}${v.toFixed(1)}%`;

const fmtUsd = (v?: number) =>
  v == null ? "—" : `$${v.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;

const fmtMM = (v?: number) =>
  v == null ? "—" : `$${v.toFixed(1)}M`;

// ─── Model detail modals ────────────────────────────────────────────────────────

const ModalShell: React.FC<{ title: string; subtitle: string; accentCls: string; onClose: () => void; children: React.ReactNode }> = ({
  title, subtitle, accentCls, onClose, children,
}) => (
  <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4" onClick={onClose}>
    <div
      className="bg-gray-950 border border-gray-800 rounded-2xl w-full max-w-2xl max-h-[90vh] overflow-y-auto shadow-2xl"
      onClick={(e) => e.stopPropagation()}
    >
      <div className={`flex items-start justify-between px-6 py-4 border-b border-gray-800 sticky top-0 bg-gray-950`}>
        <div>
          <p className={`text-xs font-bold uppercase tracking-widest ${accentCls}`}>{subtitle}</p>
          <h3 className="text-lg font-bold text-gray-100 mt-0.5">{title}</h3>
        </div>
        <button onClick={onClose} className="text-gray-500 hover:text-gray-300 text-xl leading-none mt-1">✕</button>
      </div>
      <div className="px-6 py-5 space-y-5">{children}</div>
    </div>
  </div>
);

const Section: React.FC<{ title: string; children: React.ReactNode }> = ({ title, children }) => (
  <div>
    <p className="text-[10px] font-bold uppercase tracking-widest text-gray-500 mb-2">{title}</p>
    {children}
  </div>
);

const Row: React.FC<{ label: string; value: React.ReactNode; cls?: string }> = ({ label, value, cls }) => (
  <div className="flex justify-between items-center py-1 border-b border-gray-800/50 text-sm">
    <span className="text-gray-400">{label}</span>
    <span className={`font-mono font-medium ${cls ?? "text-gray-200"}`}>{value}</span>
  </div>
);

const ResultBanner: React.FC<{ label: string; value: string; upside?: number }> = ({ label, value, upside }) => (
  <div className="bg-gray-800/60 rounded-xl p-4 flex items-center justify-between mt-2">
    <div>
      <p className="text-xs text-gray-500 uppercase tracking-wide">{label}</p>
      <p className="text-2xl font-bold font-mono text-gray-100 mt-0.5">{value}</p>
    </div>
    {upside != null && (
      <p className={`text-xl font-bold font-mono ${upColor(upside)}`}>{fmtPct(upside)}</p>
    )}
  </div>
);

// Data-unavailable banner shown inside modals when calculation failed
const NoDataBanner: React.FC<{ reason?: string }> = ({ reason }) => {
  const t = useT();
  return (
  <div className="bg-gray-800/80 rounded-xl p-4 border border-gray-700 flex items-start gap-3">
    <span className="text-yellow-400 text-lg shrink-0">⚠</span>
    <div>
      <p className="text-xs font-bold text-yellow-400 uppercase tracking-wide mb-1">{t("Calculation Not Available", "החישוב לא זמין")}</p>
      <p className="text-xs text-gray-400 leading-relaxed">{reason ?? "Insufficient financial data to run this model."}</p>
      <p className="text-[10px] text-gray-600 mt-1">
        Click "Generate Models" on the research page to retry with fresh market data.
      </p>
    </div>
  </div>
  );
};

// DCF Modal
const DCFModal: React.FC<{ dcf: NonNullable<QuantitativeModels["dcf"]>; onClose: () => void }> = ({ dcf, onClose }) => {
  const t = useT();
  const hasData = dcf.intrinsic_value != null;
  return (
    <ModalShell title="Discounted Cash Flow (DCF)" subtitle="Intrinsic Valuation" accentCls="text-blue-400" onClose={onClose}>
      <Section title="Methodology">
        <p className="text-sm text-gray-400 leading-relaxed">
          DCF values a company by projecting its free cash flow forward 5 years, then adding a terminal value
          (the perpetuity value after Year 5). All future cash flows are discounted back to today using WACC
          (Weighted Average Cost of Capital). The resulting total equity value is divided by shares outstanding
          to derive intrinsic value per share.
        </p>
      </Section>

      <Section title="Required Inputs">
        <Row label="Free Cash Flow (TTM)" value={hasData ? fmtMM(dcf.fcf_base_mm) : "—"} />
        <Row label="Market Capitalization" value={hasData && dcf.shares_mm ? `${dcf.shares_mm}M shares implied` : "—"} />
        <Row label="FCF Growth Rate (Years 1–5)" value={hasData ? `${dcf.fcf_growth_pct}% / yr` : "derived from revenue growth"} />
        <Row label="WACC (Discount Rate)" value={hasData ? `${dcf.wacc_pct}%` : "= Risk-free 4.5% + Beta × 5.5%"} />
        <Row label="Terminal Growth Rate" value={hasData ? `${dcf.terminal_growth_pct}%` : "2.5% (default)"} />
        <p className="text-[10px] text-gray-600 mt-1">{t("FCF growth capped at 30%. Requires positive TTM free cash flow.", "צמיחת תזרים המזומנים החופשי מוגבלת ל־30%. דורש תזרים מזומנים חופשי חיובי ב־12 החודשים האחרונים.")}</p>
      </Section>

      {!hasData && <NoDataBanner reason={dcf.skipped ?? dcf.error} />}

      {hasData && dcf.yearly_projections && dcf.yearly_projections.length > 0 && (
        <Section title="5-Year FCF Projection">
          <div className="overflow-x-auto">
            <table className="w-full text-xs font-mono">
              <thead>
                <tr className="text-gray-500 border-b border-gray-800">
                  <th className="text-left py-1.5 pr-4">{t("Year", "שנה")}</th>
                  <th className="text-right py-1.5 pr-4">FCF ($M)</th>
                  <th className="text-right py-1.5 pr-4">PV Factor</th>
                  <th className="text-right py-1.5">PV ($M)</th>
                </tr>
              </thead>
              <tbody>
                {dcf.yearly_projections.map((yr) => (
                  <tr key={yr.year} className="border-b border-gray-800/40">
                    <td className="py-1.5 pr-4 text-gray-400">Year {yr.year}</td>
                    <td className="py-1.5 pr-4 text-right text-gray-200">{yr.fcf_mm.toFixed(1)}</td>
                    <td className="py-1.5 pr-4 text-right text-gray-500">{yr.pv_factor.toFixed(4)}</td>
                    <td className="py-1.5 text-right text-blue-400">{yr.pv_mm.toFixed(1)}</td>
                  </tr>
                ))}
                <tr className="border-t border-gray-700">
                  <td colSpan={3} className="py-1.5 pr-4 text-gray-400">PV of 5-yr FCFs</td>
                  <td className="py-1.5 text-right text-blue-300 font-bold">
                    ${((dcf.pv_5yr_fcf ?? 0) / 1e6).toFixed(1)}M
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
        </Section>
      )}

      {hasData && (
        <>
          <Section title="Terminal Value">
            <Row label="Terminal Value (Year 5 FCF × perpetuity)" value={`$${((dcf.terminal_value_total ?? 0) / 1e6).toFixed(0)}M`} />
            <Row label="PV of Terminal Value" value={`$${((dcf.pv_terminal ?? 0) / 1e6).toFixed(0)}M`} />
            <Row label="Total Equity Value" value={`$${((dcf.total_equity ?? 0) / 1e6).toFixed(0)}M`} />
          </Section>
          <ResultBanner label="Intrinsic Value per Share" value={fmtUsd(dcf.intrinsic_value)} upside={dcf.upside_pct} />
          <p className="text-[10px] text-gray-600 text-center">
            Current price {fmtUsd(dcf.current_price)} · WACC {dcf.wacc_pct}% · Terminal growth {dcf.terminal_growth_pct}%
          </p>
        </>
      )}
    </ModalShell>
  );
};

// DDM Modal
const DDMModal: React.FC<{ ddm: NonNullable<QuantitativeModels["ddm"]>; onClose: () => void }> = ({ ddm, onClose }) => {
  const t = useT();
  const hasData = ddm.intrinsic_value != null;
  const d1 = ddm.dividend_per_share != null ? ddm.dividend_per_share * (1 + (ddm.growth_rate_pct ?? 0) / 100) : undefined;
  return (
    <ModalShell title="Dividend Discount Model (DDM)" subtitle="Gordon Growth Model" accentCls="text-purple-400" onClose={onClose}>
      <Section title="Methodology">
        <p className="text-sm text-gray-400 leading-relaxed">
          The Gordon Growth Model values a stock as the present value of all future dividends growing at a constant
          rate. Applicable only to dividend-paying stocks. Assumes dividends grow perpetually at a sustainable rate
          derived from ROE × retention ratio. Formula: <span className="font-mono text-gray-300">P = D₁ / (ke − g)</span>
        </p>
      </Section>

      <Section title="Required Inputs">
        <Row label="Dividend Yield" value={hasData ? `$${ddm.dividend_per_share}/share` : "must be > 0%"} />
        <Row label="Sustainable Growth Rate (g)" value={hasData ? `${ddm.growth_rate_pct}%` : "= ROE × (1 − payout ratio)"} />
        <Row label="Cost of Equity (ke)" value={hasData ? `${ddm.cost_of_equity_pct}%` : "= 4.5% + beta × 5.5%"} />
        <p className="text-[10px] text-gray-600 mt-1">ke must exceed g, otherwise perpetuity is undefined.</p>
      </Section>

      {!hasData && <NoDataBanner reason={ddm.skipped ?? ddm.error} />}

      {hasData && (
        <>
          <Section title="Formula Application">
            <div className="bg-gray-800/50 rounded-xl p-4 font-mono text-sm text-center space-y-1">
              <p className="text-gray-400">P = D₁ / (ke − g)</p>
              <p className="text-gray-200">= {fmtUsd(d1)} ÷ ({ddm.cost_of_equity_pct}% − {ddm.growth_rate_pct}%)</p>
              <p className="text-purple-300 text-lg font-bold">= {fmtUsd(ddm.intrinsic_value)}</p>
            </div>
          </Section>
          <ResultBanner label="DDM Intrinsic Value" value={fmtUsd(ddm.intrinsic_value)} upside={ddm.upside_pct} />
          <p className="text-[10px] text-gray-600 text-center">
            {t("Sensitive to growth rate and cost of equity assumptions. Only valid for dividend-paying stocks.", "רגיש להנחות לגבי קצב הצמיחה ועלות ההון. תקף רק למניות שמחלקות דיבידנד.")}
          </p>
        </>
      )}
    </ModalShell>
  );
};

// Monte Carlo Modal
const MonteCarloModal: React.FC<{ mc: NonNullable<QuantitativeModels["monte_carlo"]>; price?: number; onClose: () => void }> = ({ mc, price, onClose }) => {
  const hasData = mc.mean != null;
  const distData = [
    { label: "P10 — Bear", value: mc.p10, cls: "bg-red-700" },
    { label: "P25", value: mc.p25, cls: "bg-orange-700" },
    { label: "P50 ≈ Mean", value: mc.mean, cls: "bg-yellow-600" },
    { label: "P75", value: mc.p75, cls: "bg-lime-700" },
    { label: "P90 — Bull", value: mc.p90, cls: "bg-green-700" },
  ];
  const lo  = (mc.p10 ?? 0) * 0.93;
  const hi  = (mc.p90 ?? 1) * 1.07;
  const rng = hi - lo;
  const barPct = (v: number) => Math.max(2, Math.min(98, (v - lo) / rng * 100));

  return (
    <ModalShell title="Monte Carlo Simulation" subtitle="1 000 Paths · 1-Year Horizon" accentCls="text-amber-400" onClose={onClose}>
      <Section title="Methodology">
        <p className="text-sm text-gray-400 leading-relaxed">
          Runs 1,000 independent price paths using Geometric Brownian Motion (GBM) — the industry-standard
          stochastic model for asset prices. Each path simulates 252 trading days. Annual volatility is
          estimated as beta × 20% (market vol proxy). Annual drift is capped at 30% from revenue growth.
          Final prices are ranked to produce the percentile distribution.
        </p>
      </Section>

      <Section title="Parameters">
        <Row label="Current Price" value={fmtUsd(mc.current_price)} />
        <Row label="Annual Volatility (σ)" value={mc.annual_vol_pct != null ? `${mc.annual_vol_pct}%` : "= beta × 20%"} />
        <Row label="Annual Drift (μ)" value={mc.annual_drift_pct != null ? `${mc.annual_drift_pct}%` : "= revenue growth"} />
        <Row label="Simulations" value={mc.simulations ? mc.simulations.toLocaleString() : "1,000"} />
        <Row label="Horizon" value={mc.horizon_days ? `${mc.horizon_days} trading days (1 year)` : "252 days"} />
        <p className="text-[10px] text-gray-600 mt-1">σ = beta × market vol 20%. μ = revenue growth (capped 30%).</p>
      </Section>

      {!hasData && <NoDataBanner reason={mc.skipped ?? mc.error} />}

      {hasData && (
        <>
          <Section title="Price Distribution at 1-Year Horizon">
            <div className="space-y-2 mt-1">
              {distData.map(({ label, value, cls }) => {
                if (value == null) return null;
                const pct = barPct(value);
                return (
                  <div key={label} className="flex items-center gap-3">
                    <span className="text-[10px] text-gray-500 w-20 shrink-0">{label}</span>
                    <div className="flex-1 bg-gray-800 rounded-full h-2 relative">
                      <div className={`${cls} h-2 rounded-full`} style={{ width: `${pct}%` }} />
                    </div>
                    <span className={`font-mono text-xs w-20 text-right ${upColor(price ? (value - price) / price * 100 : 0)}`}>
                      {fmtUsd(value)}
                    </span>
                  </div>
                );
              })}
              {price != null && (
                <div className="flex items-center gap-3">
                  <span className="text-[10px] text-white/50 w-20 shrink-0">▶ Current</span>
                  <div className="flex-1 bg-gray-800 rounded-full h-2 relative">
                    <div className="bg-white/40 h-2 rounded-full" style={{ width: `${barPct(price)}%` }} />
                  </div>
                  <span className="font-mono text-xs w-20 text-right text-white/60">{fmtUsd(price)}</span>
                </div>
              )}
            </div>
          </Section>

          <Section title="Probability Statistics">
            <Row
              label={`Probability price ends above ${fmtUsd(price ?? mc.current_price)}`}
              value={`${mc.prob_above_pct}%`}
              cls={upColor((mc.prob_above_pct ?? 50) - 50)}
            />
            <Row label="Expected mean price" value={fmtUsd(mc.mean)} cls={upColor(price ? (mc.mean ?? 0) - price : 0)} />
            {price && mc.mean != null && (
              <Row
                label="Mean implied upside"
                value={fmtPct((mc.mean - price) / price * 100)}
                cls={upColor((mc.mean - price) / price * 100)}
              />
            )}
          </Section>
        </>
      )}
    </ModalShell>
  );
};

// Comps Modal
const CompsModal: React.FC<{ comps: NonNullable<QuantitativeModels["comps"]>; onClose: () => void }> = ({ comps, onClose }) => {
  const t = useT();
  const cmp = comps.comparisons ?? {};
  const hasData = Object.keys(cmp).length > 0;
  const multiples: Array<{ key: "pe" | "pb" | "ps"; label: string; desc: string }> = [
    { key: "pe", label: "P/E Ratio", desc: "Price to Earnings — measures how much investors pay per dollar of earnings" },
    { key: "pb", label: "P/B Ratio", desc: "Price to Book — compares market value to accounting book value" },
    { key: "ps", label: "P/S Ratio", desc: "Price to Sales — useful for companies with negative earnings" },
  ];
  return (
    <ModalShell title="Comparable Company Analysis" subtitle={`Sector: ${comps.sector ?? "Unknown"}`} accentCls="text-cyan-400" onClose={onClose}>
      <Section title="Methodology">
        <p className="text-sm text-gray-400 leading-relaxed">
          Comps values a company by comparing its trading multiples to sector averages. If a stock trades at
          a discount to peers on P/E, P/B, or P/S, it may be undervalued. The implied fair value for each
          multiple is: <span className="font-mono text-gray-300">Implied Price = (Price / Company Multiple) × Sector Average Multiple</span>
        </p>
      </Section>

      {comps.sector_averages && (
        <Section title={`${comps.sector} Sector Averages`}>
          <div className="grid grid-cols-4 gap-2">
            {Object.entries(comps.sector_averages).map(([k, v]) => (
              <div key={k} className="bg-gray-800/60 rounded-lg p-2 text-center">
                <p className="text-[10px] text-gray-500 uppercase">{k.replace("_", "/")}</p>
                <p className="text-sm font-bold font-mono text-gray-200">{v}x</p>
              </div>
            ))}
          </div>
          <p className="text-[10px] text-gray-600 mt-1">{t("Source: static sector median multiples (updated periodically)", "מקור: מכפילים חציוניים קבועים לפי ענף (מתעדכנים מעת לעת)")}</p>
        </Section>
      )}

      {!hasData && <NoDataBanner reason="No P/E, P/B, or P/S data available — sector multiples cannot be compared. Try 'Generate Models' to refresh market data." />}

      {hasData && multiples.map(({ key, label, desc }) => {
        const m = cmp[key];
        if (!m) return null;
        return (
          <Section key={key} title={label}>
            <p className="text-[10px] text-gray-600 mb-2">{desc}</p>
            <Row label="Company Multiple" value={`${m.company}x`} />
            <Row label="Sector Average" value={`${m.sector_avg}x`} />
            <Row
              label="Premium / Discount to Sector"
              value={`${m.premium_pct >= 0 ? "+" : ""}${m.premium_pct.toFixed(1)}%`}
              cls={m.premium_pct >= 0 ? "text-red-400" : "text-green-400"}
            />
            <Row label="Implied Fair Value at Sector Multiple" value={fmtUsd(m.implied_price)} />
            <Row label="Implied Upside / Downside" value={fmtPct(m.upside_pct)} cls={upColor(m.upside_pct)} />
          </Section>
        );
      })}
    </ModalShell>
  );
};

// Sensitivity Modal
const SensitivityModal: React.FC<{ sens: NonNullable<QuantitativeModels["sensitivity"]>; onClose: () => void }> = ({ sens, onClose }) => {
  const t = useT();
  const hasData = sens.table != null;
  return (
  <ModalShell title="Sensitivity Analysis" subtitle="P/E × EPS Growth Scenario Grid" accentCls="text-rose-400" onClose={onClose}>
    <Section title="Methodology">
      <p className="text-sm text-gray-400 leading-relaxed">
        Tests how share price changes across different combinations of EPS growth and P/E multiple expansion
        or contraction. Each cell shows the implied price if earnings grow by the row's rate and the market
        re-rates the stock to the column's P/E multiple.
        Formula: <span className="font-mono text-gray-300">Implied Price = EPS × (1 + Growth) × P/E Multiple</span>
      </p>
    </Section>

    <Section title="Required Inputs">
      <Row label="Current EPS (TTM)" value={hasData ? `$${sens.current_eps}` : "derived from Price ÷ P/E ratio"} />
      <Row label="Current P/E Multiple" value={hasData ? `${sens.current_pe}x` : "must be available"} />
      <Row label="Current Share Price" value={hasData ? fmtUsd(sens.current_price) : "—"} />
      <p className="text-[10px] text-gray-600 mt-1">{t("Requires a positive P/E ratio to derive EPS.", "דורש מכפיל רווח חיובי כדי לגזור רווח למניה.")}</p>
    </Section>

    {!hasData && <NoDataBanner reason={sens.skipped ?? sens.error ?? "P/E ratio not available — cannot derive EPS for the grid."} />}

    {hasData && <Section title="Price Grid — EPS Growth vs P/E Multiple">
      <div className="overflow-x-auto">
        <table className="w-full text-xs font-mono border-collapse">
          <thead>
            <tr>
              <th className="text-left text-gray-500 pb-2 pr-3 whitespace-nowrap">EPS Growth ↓ / P/E →</th>
              {sens.pe_scenarios?.map((pe) => (
                <th key={pe} className="text-center text-gray-500 pb-2 px-2 whitespace-nowrap">{pe}x</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {sens.growth_scenarios?.map((g) => {
              const row = sens.table?.[g];
              if (!row) return null;
              return (
                <tr key={g} className="border-t border-gray-800/60">
                  <td className="pr-3 py-2 text-gray-400 whitespace-nowrap">{g}</td>
                  {sens.pe_scenarios?.map((pe) => {
                    const v = row[String(pe)];
                    const current = sens.current_price ?? 0;
                    const diff = current > 0 ? (v - current) / current : 0;
                    const isCurrent = Math.abs(diff) < 0.02;
                    return (
                      <td key={pe} className={`text-center py-2 px-2 rounded ${
                        isCurrent
                          ? "ring-1 ring-white/30 text-white font-bold"
                          : diff > 0.20 ? "text-green-300 bg-green-900/20"
                          : diff > 0.05 ? "text-green-500"
                          : diff < -0.20 ? "text-red-300 bg-red-900/20"
                          : diff < -0.05 ? "text-red-500"
                          : "text-gray-400"
                      }`}>
                        ${v?.toFixed(0)}
                      </td>
                    );
                  })}
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      <div className="flex flex-wrap gap-3 mt-2 text-[10px] text-gray-600">
        <span><span className="text-green-300">■</span> &gt;20% upside</span>
        <span><span className="text-green-500">■</span> &gt;5% upside</span>
        <span><span className="text-white">■</span> ≈ current</span>
        <span><span className="text-red-500">■</span> &gt;5% downside</span>
        <span><span className="text-red-300">■</span> &gt;20% downside</span>
      </div>
    </Section>}
  </ModalShell>
  );
};

// ─── Summary cards + modal controller ────────────────────────────────────────────

type ModelKey = "dcf" | "ddm" | "monte_carlo" | "comps" | "sensitivity";

const QuantModels: React.FC<{
  qm: QuantitativeModels;
  price?: number;
  onRerun?: () => void;
  rerunLoading?: boolean;
}> = ({ qm, price, onRerun, rerunLoading }) => {
  const t = useT();
  const [open, setOpen] = useState<ModelKey | null>(null);

  const dcf  = qm.dcf;
  const ddm  = qm.ddm;
  const mc   = qm.monte_carlo;
  const sens = qm.sensitivity;
  const comp = qm.comps;

  const anyModel = dcf || ddm || mc || sens || comp;
  if (!anyModel) return null;

  interface ModelCard {
    key: ModelKey;
    label: string;
    sublabel: string;
    accentCls: string;
    borderCls: string;
    headline?: string;
    sub?: string;
    upside?: number;
    available: boolean;
    unavailMsg?: string;
  }

  const cards: ModelCard[] = [
    {
      key: "dcf",
      label: "DCF",
      sublabel: "Discounted Cash Flow",
      accentCls: "text-blue-400",
      borderCls: "hover:border-blue-700/60",
      headline: dcf?.intrinsic_value != null ? fmtUsd(dcf.intrinsic_value) : undefined,
      sub: dcf?.intrinsic_value != null ? "Intrinsic value / share" : undefined,
      upside: dcf?.upside_pct,
      available: dcf?.intrinsic_value != null,
      unavailMsg: dcf?.skipped ?? dcf?.error,
    },
    {
      key: "ddm",
      label: "DDM",
      sublabel: "Gordon Growth Model",
      accentCls: "text-purple-400",
      borderCls: "hover:border-purple-700/60",
      headline: ddm?.intrinsic_value != null ? fmtUsd(ddm.intrinsic_value) : undefined,
      sub: ddm?.intrinsic_value != null ? "Intrinsic value / share" : undefined,
      upside: ddm?.upside_pct,
      available: ddm?.intrinsic_value != null,
      unavailMsg: ddm?.skipped ?? ddm?.error,
    },
    {
      key: "monte_carlo",
      label: "Monte Carlo",
      sublabel: "1 000 Simulations · 1yr",
      accentCls: "text-amber-400",
      borderCls: "hover:border-amber-700/60",
      headline: mc?.mean != null ? fmtUsd(mc.mean) : undefined,
      sub: mc?.mean != null ? `${mc.prob_above_pct}% prob above current` : undefined,
      upside: mc?.mean != null && price ? (mc.mean - price) / price * 100 : undefined,
      available: mc?.mean != null,
      unavailMsg: mc?.skipped ?? mc?.error,
    },
    {
      key: "comps",
      label: "Comps",
      sublabel: comp?.sector ? `${comp.sector} sector` : "Sector Multiples",
      accentCls: "text-cyan-400",
      borderCls: "hover:border-cyan-700/60",
      headline: comp?.comparisons?.pe?.implied_price != null ? fmtUsd(comp.comparisons.pe.implied_price) : undefined,
      sub: comp?.comparisons?.pe ? "Implied by P/E comp" : undefined,
      upside: comp?.comparisons?.pe?.upside_pct,
      available: (comp?.comparisons && Object.keys(comp.comparisons).length > 0) ?? false,
      unavailMsg: comp?.error,
    },
    {
      key: "sensitivity",
      label: "Sensitivity",
      sublabel: "EPS × P/E Grid",
      accentCls: "text-rose-400",
      borderCls: "hover:border-rose-700/60",
      headline: sens?.current_eps != null ? `EPS $${sens.current_eps}` : undefined,
      sub: sens?.current_eps != null ? `${(sens.growth_scenarios?.length ?? 0)} growth × ${(sens.pe_scenarios?.length ?? 0)} P/E scenarios` : undefined,
      upside: undefined,
      available: sens?.table != null,
      unavailMsg: sens?.skipped ?? sens?.error,
    },
  ];

  return (
    <>
      {/* Active modal — always render when open, pass availability so modal can show "no data" section */}
      {open === "dcf" && <DCFModal dcf={dcf ?? {}} onClose={() => setOpen(null)} />}
      {open === "ddm" && <DDMModal ddm={ddm ?? {}} onClose={() => setOpen(null)} />}
      {open === "monte_carlo" && <MonteCarloModal mc={mc ?? {}} price={price} onClose={() => setOpen(null)} />}
      {open === "comps" && <CompsModal comps={comp ?? {}} onClose={() => setOpen(null)} />}
      {open === "sensitivity" && <SensitivityModal sens={sens ?? {}} onClose={() => setOpen(null)} />}

      <div className="bg-gray-900 rounded-2xl p-6 border border-gray-800 space-y-4">
        <div className="flex items-center justify-between">
          <h2 className="font-bold text-sm uppercase tracking-wide text-gray-300">
            {t("Quantitative Valuation Models", "מודלי שווי כמותיים")}
          </h2>
          {onRerun && (
            <button
              onClick={onRerun}
              disabled={rerunLoading}
              className="flex items-center gap-1.5 text-xs text-gray-500 hover:text-blue-400 disabled:opacity-40 disabled:cursor-not-allowed transition-colors px-2 py-1 rounded-lg hover:bg-gray-800"
            >
              <span className={rerunLoading ? "animate-spin inline-block" : ""}>↻</span>
              {rerunLoading ? "Computing..." : "Re-run models"}
            </button>
          )}
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3">
          {cards.map((c) => (
            <button
              key={c.key}
              onClick={() => setOpen(c.key)}
              className={`text-left rounded-xl p-4 border transition-all group cursor-pointer ${
                c.available
                  ? `bg-gray-800/50 border-gray-700/50 ${c.borderCls} hover:bg-gray-800`
                  : "bg-gray-800/20 border-gray-700/30 hover:border-gray-600 hover:bg-gray-800/40"
              }`}
            >
              <div className="flex items-start justify-between mb-2">
                <div>
                  <p className={`text-xs font-bold uppercase tracking-widest ${c.available ? c.accentCls : "text-gray-500"}`}>
                    {c.label}
                  </p>
                  <p className="text-[10px] text-gray-600 mt-0.5">{c.sublabel}</p>
                </div>
                <span className="text-gray-600 group-hover:text-gray-300 text-xs transition-colors">→</span>
              </div>

              {c.available && c.headline ? (
                <div className="mt-3">
                  <p className="text-lg font-bold font-mono text-gray-100">{c.headline}</p>
                  {c.sub && <p className="text-[10px] text-gray-500 mt-0.5">{c.sub}</p>}
                  {c.upside != null && (
                    <p className={`text-sm font-bold font-mono mt-1 ${upColor(c.upside)}`}>
                      {fmtPct(c.upside)} implied upside
                    </p>
                  )}
                </div>
              ) : (
                <p className="text-[10px] text-gray-500 mt-3 italic leading-relaxed">{c.unavailMsg ?? "N/A"}</p>
              )}

              <p className={`text-[10px] mt-3 font-medium ${c.available ? c.accentCls : "text-gray-500"} group-hover:brightness-125 transition-all`}>
                {c.available ? "Click to view full model →" : "Click to view methodology →"}
              </p>
            </button>
          ))}
        </div>
      </div>
    </>
  );
};

// ─── Signal colour helper (used in technical preview card) ───────────────────────

const SIG_TEXT: Record<string, string> = {
  STRONG_BUY: "text-green-300",
  BUY_NOW: "text-green-400",
  WAIT: "text-yellow-300",
  SELL_NOW: "text-red-400",
  STRONG_SELL: "text-red-300",
};


// ─── Component ───────────────────────────────────────────────────────────────────

const ResearchReport: React.FC = () => {
  const t = useT();
  const { id } = useParams<{ id: string }>();
  const navigate = useNavigate();
  const dispatch = useAppDispatch();
  const { user } = useAppSelector((s) => s.auth);
  const isHe = user?.preferred_language === "he";

  const [rec, setRec] = useState<Recommendation | null>(null);
  const [loading, setLoading] = useState(true);
  const [quantLoading, setQuantLoading] = useState(false);
  const [paywallOpen, setPaywallOpen] = useState(false);

  const reloadRec = async () => {
    if (!id) return;
    try {
      setRec(await recommendationsApi.getRecommendation(Number(id)));
    } catch {
      /* leave the current view in place rather than bouncing the user out */
    }
  };

  useEffect(() => {
    if (!id) return;
    (async () => {
      try {
        const data = await recommendationsApi.getRecommendation(Number(id));
        setRec(data);
      } catch {
        navigate("/recommendations");
      }
      setLoading(false);
    })();
  }, [id]);

  const handleGenerateQuantModels = async () => {
    if (!rec) return;
    setQuantLoading(true);
    try {
      const result = await recommendationsApi.recomputeQuantModels(rec.id);
      if (result.quantitative_models && rec.fundamental_analysis) {
        setRec({
          ...rec,
          fundamental_analysis: {
            ...rec.fundamental_analysis,
            quantitative_models: result.quantitative_models,
          },
        });
      }
    } catch (e: any) {
      alert(e.response?.data?.detail || "Failed to compute models");
    }
    setQuantLoading(false);
  };


  if (loading) {
    return (
      <div className="flex items-center justify-center h-64">
        <div className="animate-spin rounded-full h-10 w-10 border-b-2 border-blue-500" />
      </div>
    );
  }

  if (!rec) return null;

  const fa = rec.fundamental_analysis;

  // Two sources, kept apart on purpose (see KeyNumbers): these are values the
  // system computed and stores as numbers, so they are always right.
  const structuredNumbers: NumberRow[] = [];
  {
    const push = (label: string, value?: string | null) => {
      if (value) structuredNumbers.push({ label, value });
    };
    const entry = rec.current_price_at_recommendation;
    push(t("Price at recommendation", "מחיר בעת ההמלצה"), entry ? `$${entry.toFixed(2)}` : null);
    push(t("Target price", "מחיר יעד"), rec.target_price ? `$${rec.target_price.toFixed(2)}` : null);
    push(t("Stop loss", "סטופ לוס"), rec.stop_loss ? `$${rec.stop_loss.toFixed(2)}` : null);
    push(
      t("Expected return", "תשואה צפויה"),
      rec.expected_return_pct != null ? `${rec.expected_return_pct.toFixed(1)}%` : null
    );
    // Beta may be genuinely absent. Saying so beats printing a number that
    // was never measured — a blank here is information, not a gap.
    push(
      t("Volatility (beta)", "תנודתיות (בטא)"),
      rec.beta != null ? rec.beta.toFixed(2) : (t("not measured", "לא נמדד"))
    );
    push(
      t("Expected value", "שווי צפוי (EV)"),
      fa?.expected_value != null ? `$${Number(fa.expected_value).toFixed(2)}` : null
    );
    push(t("Horizon", "אופק השקעה"), fa?.investment_horizon?.replace("_", " ") ?? null);
  }

  // Ratios as the data fetch measured them. These win over anything read out
  // of the prose: pattern-matching put META's revenue growth (27.6%) under
  // Debt/Equity, because the two sat in the same sentence.
  const mr = rec.measured_ratios ?? {};
  const fmt = (v: number | undefined, suffix = "") =>
    v == null ? null : `${Number(v.toFixed(2))}${suffix}`;
  const measuredRows: NumberRow[] = [];
  {
    const push = (label: string, value: string | null) => {
      if (value) measuredRows.push({ label, value });
    };
    push("P/E", fmt(mr.pe, "x"));
    push("P/B", fmt(mr.pb, "x"));
    push("Debt/Equity", fmt(mr.debt_to_equity_pct, "%"));
    push("Current Ratio", fmt(mr.current_ratio));
    push("ROE", fmt(mr.roe_pct, "%"));
    push("ROA", fmt(mr.roa_pct, "%"));
    push(t("Revenue growth", "צמיחה בהכנסות"), fmt(mr.revenue_growth_pct, "%"));
  }
  structuredNumbers.push(...measuredRows);

  // Read out of the committee's prose by pattern — labelled as such in the UI,
  // and only for ratios the data fetch did not measure.
  const measuredLabels = new Set(measuredRows.map((r) => r.label));
  const ratioRows: NumberRow[] = extractRatios(
    [fa?.analyst_notes, rec.senior_notes, rec.senior_review_notes].filter(Boolean).join("\n")
  ).filter((r) => !measuredLabels.has(r.label));

  const isShort = rec.recommendation_type === RecommendationType.SELL || rec.recommendation_type === RecommendationType.STRONG_SELL;
  // Infer direction from recommendation type when direction_bias is absent or NEUTRAL
  const rawBias = fa?.direction_bias;
  const bias = rawBias && rawBias !== "NEUTRAL"
    ? rawBias
    : isShort ? "SHORT" : "LONG";
  const currentPrice = rec.current_price_at_recommendation;

  const returnPct = rec.expected_return_pct ?? fa?.expected_return_pct;
  const returnPositive = (returnPct || 0) >= 0;

  const triggerBadgeText = () => {
    if (rec.trigger_type === "PRICE_ALERT") return { text: t("Price Alert", "תנועת מחיר"), cls: "bg-orange-900/30 text-orange-300" };
    if (rec.trigger_type === "NEWS_ALERT") return { text: t("News Alert", "חדשות"), cls: "bg-purple-900/30 text-purple-300" };
    if (rec.trigger_type === "EARNINGS") return { text: t("Earnings", "דוח רבעוני"), cls: "bg-blue-900/30 text-blue-300" };
    return null;
  };
  const trigger = triggerBadgeText();

  return (
    <div dir={isHe ? "rtl" : "ltr"} className="max-w-4xl mx-auto space-y-6">
      {paywallOpen && (
        <Paywall
          isHe={isHe}
          reason="research"
          onClose={() => setPaywallOpen(false)}
          onUpgraded={() => {
            setPaywallOpen(false);
            dispatch(fetchCurrentUser());
            // Re-fetch: the reasoning fields came back null under the old tier,
            // so the page has to ask again to actually receive them.
            reloadRec();
          }}
        />
      )}

      {/* Back */}
      <Link to="/recommendations" className="text-sm text-gray-400 hover:text-gray-200 flex items-center gap-1">
        ← {t("Back to Recommendations", "חזור להמלצות")}
      </Link>

      {rec.archived && (
        <div className="bg-gray-900 border border-gray-700 rounded-xl px-4 py-3 text-sm text-gray-300 leading-relaxed">
          📁 {t("Archived research from {d}. The recommendation, target and stop below are from that day and are not current.",
                "מחקר מהארכיון, מ־{d}. ההמלצה, היעד והסטופ שכאן נכונים לאותו יום ואינם עדכניים.",
                { d: new Date(rec.approved_at || rec.created_at).toLocaleDateString(undefined, { day: "numeric", month: "numeric", year: "2-digit" }) })}
        </div>
      )}

      {/* Hero Header */}
      <div className="bg-gray-900 rounded-2xl p-6 border border-gray-800">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div>
            <div className="flex items-center gap-3 flex-wrap mb-2">
              <h1 className="text-3xl font-bold font-mono">{rec.symbol}</h1>
              <span className={`px-3 py-1 rounded-lg text-sm font-bold border ${recColor(rec.recommendation_type)}`}>
                {recTypeLabel(t, rec.recommendation_type)}
              </span>
              <span className={`px-2 py-0.5 rounded text-xs font-medium ${directionBadge(bias)}`}>
                {bias}
              </span>
              {trigger && (
                <span className={`px-2 py-0.5 rounded text-xs ${trigger.cls}`}>{trigger.text}</span>
              )}
            </div>
            {rec.asset_name && <p className="text-gray-400 text-sm">{rec.asset_name}</p>}
            {rec.sector && <p className="text-xs text-gray-500 mt-0.5">{rec.sector}</p>}
          </div>
          <div className="text-right">
            <p className="text-xs text-gray-500">{t("Price at analysis", "מחיר בעת ניתוח")}</p>
            <p className="text-2xl font-bold">{currentPrice ? `$${currentPrice.toFixed(2)}` : "—"}</p>
            <p className="text-xs text-gray-500 mt-1">
              {new Date(rec.created_at).toLocaleString(isHe ? "he-IL" : "en-US")}
            </p>
          </div>
        </div>

        {/* Key Numbers Row */}
        <div className="grid grid-cols-2 md:grid-cols-4 gap-4 mt-6">
          <div>
            <p className="text-xs text-gray-500">{t("Confidence", "ביטחון")}</p>
            <ScoreBar value={rec.confidence_score} color={isShort ? "bg-red-500" : "bg-green-500"} />
            <p className="text-sm font-bold mt-0.5">{rec.confidence_score.toFixed(0)}%</p>
          </div>
          <div>
            <p className="text-xs text-gray-500">{isShort ? (t("Short Target", "יעד שורט")) : (t("Target Price", "מחיר יעד"))}</p>
            <p className="text-sm font-bold">{rec.target_price ? `$${rec.target_price.toFixed(2)}` : "—"}</p>
            {currentPrice && rec.target_price && (
              <p className={`num text-xs ${isShort ? "text-red-400" : "text-green-400"}`}>
                {(((rec.target_price - currentPrice) / currentPrice) * 100).toFixed(1)}%
              </p>
            )}
          </div>
          <div>
            <p className="text-xs text-gray-500">{t("Stop Loss", "סטופ לוס")}</p>
            <p className="text-sm font-bold">{rec.stop_loss ? `$${rec.stop_loss.toFixed(2)}` : "—"}</p>
            {/* .num: this is almost always negative, and without LTR
                isolation "-11.7%" renders as "11.7%-" in the RTL layout. */}
            {currentPrice && rec.stop_loss && (
              <p className="num text-xs text-gray-400">
                {(((rec.stop_loss - currentPrice) / currentPrice) * 100).toFixed(1)}%
              </p>
            )}
          </div>
          <div>
            <p className="text-xs text-gray-500">{t("Expected Return", "תשואה צפויה")}</p>
            <p className={`num text-sm font-bold ${returnPositive ? "text-green-400" : "text-red-400"}`}>
              {returnPct != null ? `${returnPct >= 0 ? "+" : ""}${returnPct.toFixed(1)}%` : "—"}
            </p>
          </div>
        </div>

        {/* Action Buttons */}
        <div className="flex gap-3 mt-6">
          <div className="flex-1"><FollowButton symbol={rec.symbol} size="lg" /></div>
          <Link
            to={`/technical/${rec.id}`}
            className="flex-1 border border-blue-700 text-blue-400 hover:text-blue-300 rounded-xl py-3 text-sm font-medium text-center transition-colors"
          >
            {t("Technical Analysis →", "ניתוח טכני ←")}
          </Link>
        </div>
      </div>

      {/* Reasoning withheld for this tier. Shown INSTEAD of the analysis
          sections below, which the server returned as null — rendering
          nothing there would read as "the analysis failed", which is worse
          than a paywall and generates support mail. */}
      {rec.reasoning_locked && (
        <div className="bg-gray-900 border border-blue-900/40 rounded-2xl p-6 space-y-4">
          <div className="flex items-center gap-2">
            <span className="text-blue-400 text-lg">🔒</span>
            <h2 className="font-bold text-sm uppercase tracking-wide text-gray-300">
              {t("Full analysis", "הניתוח המלא")}
            </h2>
          </div>
          <p className="text-sm text-gray-400 leading-relaxed">
            {t("The signal, target prices and technical analysis are shown above. The full fundamental analysis, investment committee reasoning and news analysis are available to subscribers — or on any stock you follow.", "הסיגנל, מחירי היעד והניתוח הטכני מוצגים למעלה. הניתוח הכלכלי המלא, נימוקי ועדת ההשקעות וניתוח החדשות זמינים למנויים — או לכל מניה שאתה עוקב אחריה.")}
          </p>
          {isNative() ? (
            <button
              onClick={() => setPaywallOpen(true)}
              className="bg-blue-600 hover:bg-blue-700 text-white font-medium px-5 py-2.5 rounded-xl text-sm"
            >
              {t("Upgrade", "שדרג למנוי")}
            </button>
          ) : (
            <p className="text-xs text-gray-500">
              {t("Upgrading is available in the iOS and Android app.", "שדרוג זמין באפליקציה לאייפון ולאנדרואיד.")}
            </p>
          )}
        </div>
      )}

      {/* The answer first. Everything below is the evidence for it, and is
          collapsed so the page reads as a list of headings rather than
          several screens of undifferentiated prose. */}
      {!rec.reasoning_locked && <BottomLine rec={rec} isHe={isHe} />}

      {/* The numbers that decide the case, lifted out of the notes. */}
      {!rec.reasoning_locked && (structuredNumbers.length > 0 || ratioRows.length > 0) && (
        <Collapsible
          title={t("Key numbers", "מספרי מפתח")}
          summary={
            t("Valuation, leverage and returns — as figures", "הערכת שווי, מינוף ותשואה — במספרים")
          }
          defaultOpen
          isHe={isHe}
        >
          <KeyNumbers isHe={isHe} structured={structuredNumbers} extracted={ratioRows} />
        </Collapsible>
      )}

      {/* Short Catalysts */}
      {isShort && fa?.short_catalysts && fa.short_catalysts.length > 0 && (
        <Collapsible
          title={t("Downside Catalysts", "קטליזטורים לירידה")}
          summary={`${fa.short_catalysts.length} ${t("factors that could push the stock down", "גורמים שעשויים להוריד את המניה")}`}
          tone="warn"
          isHe={isHe}
        >
          <ul className="space-y-2">
            {fa.short_catalysts.map((c, i) => (
              <li key={i} className="flex items-start gap-2 text-sm text-gray-300">
                <span className="text-red-400 mt-0.5">▼</span>
                {c}
              </li>
            ))}
          </ul>
        </Collapsible>
      )}

      {/* Fundamental Analysis */}
      {fa && (
        <Collapsible
          title={t("Fundamental Analysis", "ניתוח פונדמנטלי")}
          summary={
            t("Valuation, financial health, growth and cash flow", "הערכת שווי, בריאות פיננסית, צמיחה ותזרים")
          }
          badge={
            fa.valuation_assessment ? (
              <span className="text-[10px] px-2 py-0.5 rounded-full bg-gray-800 text-gray-400">
                {fa.valuation_assessment.replace("_", " ")}
              </span>
            ) : undefined
          }
          isHe={isHe}
        >
          <div className="space-y-5">

          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            {/* Assessment Badges */}
            <div className="space-y-2">
              <div className="flex items-center justify-between text-sm">
                <span className="text-gray-400">{t("Valuation", "הערכת שווי")}</span>
                <span className={`px-2 py-0.5 rounded text-xs font-medium ${
                  fa.valuation_assessment === "UNDERVALUED" ? "bg-green-900/40 text-green-400" :
                  fa.valuation_assessment === "OVERVALUED" ? "bg-red-900/40 text-red-400" :
                  "bg-gray-800 text-gray-400"
                }`}>
                  {fa.valuation_assessment}
                </span>
              </div>
              <div className="flex items-center justify-between text-sm">
                <span className="text-gray-400">{t("Financial Health", "בריאות פיננסית")}</span>
                <span className={`px-2 py-0.5 rounded text-xs font-medium ${
                  fa.financial_health === "EXCELLENT" || fa.financial_health === "GOOD" ? "bg-green-900/40 text-green-400" :
                  fa.financial_health === "POOR" ? "bg-red-900/40 text-red-400" :
                  "bg-yellow-900/40 text-yellow-400"
                }`}>
                  {fa.financial_health}
                </span>
              </div>
              <div className="flex items-center justify-between text-sm">
                <span className="text-gray-400">{t("Horizon", "אופק השקעה")}</span>
                <span className="text-xs text-gray-300 bg-gray-800 px-2 py-0.5 rounded">
                  {fa.investment_horizon?.replace("_", " ")}
                </span>
              </div>
            </div>

            {/* Key Metrics */}
            {fa.key_metrics_summary && (
              <div className="space-y-1.5 text-xs text-gray-300">
                {Object.entries(fa.key_metrics_summary).map(([k, v]) => v && (
                  <div key={k}>
                    <span className="text-gray-500">{k.replace(/_/g, " ")}: </span>
                    {v as string}
                  </div>
                ))}
              </div>
            )}
          </div>

          {/* Bull / Bear */}
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            <div className="bg-green-950/20 rounded-xl p-4 border border-green-900/20">
              <p className="text-xs font-bold text-green-400 mb-2">{t("Bull Case", "תרחיש חיובי")}</p>
              <p className="text-sm text-gray-300">{fa.bull_case}</p>
            </div>
            <div className="bg-red-950/20 rounded-xl p-4 border border-red-900/20">
              <p className="text-xs font-bold text-red-400 mb-2">{t("Bear Case", "תרחיש שלילי")}</p>
              <p className="text-sm text-gray-300">{fa.bear_case}</p>
            </div>
          </div>

          {/* Catalysts & Risk Factors */}
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            {fa.catalysts && fa.catalysts.length > 0 && (
              <div>
                <p className="text-xs font-bold text-gray-400 mb-2">{t("Positive Catalysts", "קטליזטורים חיוביים")}</p>
                <ul className="space-y-1">
                  {fa.catalysts.map((c, i) => (
                    <li key={i} className="text-xs text-gray-300 flex items-start gap-1.5">
                      <span className="text-green-400 mt-0.5">+</span>{c}
                    </li>
                  ))}
                </ul>
              </div>
            )}
            {fa.risk_factors && fa.risk_factors.length > 0 && (
              <div>
                <p className="text-xs font-bold text-gray-400 mb-2">{t("Risk Factors", "גורמי סיכון")}</p>
                <ul className="space-y-1">
                  {fa.risk_factors.map((r, i) => (
                    <li key={i} className="text-xs text-gray-300 flex items-start gap-1.5">
                      <span className="text-red-400 mt-0.5">!</span>{r}
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </div>

          {/* Analyst notes — the longest single block on the page. Its
              figures are lifted into "Key numbers" above; the full text stays
              here, closed, for anyone who wants the argument itself. */}
          {fa.analyst_notes && (
            <details className="group">
              <summary className="cursor-pointer text-xs font-bold text-gray-400 mb-2 list-none flex items-center gap-2">
                <span className="text-gray-600 group-open:rotate-90 transition-transform">▶</span>
                {t("Analyst notes — full text", "הערות אנליסט — הנוסח המלא")}
              </summary>
              <p className="text-sm text-gray-300 leading-relaxed whitespace-pre-line">
                {fa.analyst_notes}
              </p>
            </details>
          )}

          {fa.sector_comparison && (
            <div>
              <p className="text-xs font-bold text-gray-400 mb-1">{t("Sector Comparison", "השוואה לסקטור")}</p>
              <p className="text-sm text-gray-300">{fa.sector_comparison}</p>
            </div>
          )}

          {/* Hard-exclusion rule checks — CONFIRMED / UNCERTAIN / CLEARED */}
          {fa.hard_exclusions_triggered && fa.hard_exclusions_triggered.length > 0 && (() => {
            const items = (fa.hard_exclusions_triggered as string[]).map((flag) => {
              const up = flag.toUpperCase();
              if (up.startsWith("CLEARED")) return { flag, icon: "✓", cls: "text-green-400" };
              if (up.startsWith("UNCERTAIN")) return { flag, icon: "⚠", cls: "text-yellow-300" };
              return { flag, icon: "✗", cls: "text-red-300" };
            });
            const hasConfirmed = items.some((it) => it.icon === "✗");
            return (
              <div className={`rounded-xl p-4 border ${hasConfirmed ? "bg-red-950/30 border-red-700/40" : "bg-gray-800/40 border-gray-700/40"}`}>
                <p className={`text-xs font-bold mb-2 ${hasConfirmed ? "text-red-400" : "text-gray-300"}`}>
                  {hasConfirmed
                    ? `⚠️ ${t("Hard Exclusion Flags", "חריגות קריטיות")}`
                    : `🛡️ ${t("Exclusion Rule Checks (✓ passed · ⚠ unverifiable)", "בדיקת כללי פסילה (✓ עבר · ⚠ לא ניתן לאמת)")}`}
                </p>
                <ul className="space-y-1">
                  {items.map((it, i) => (
                    <li key={i} className={`text-xs flex items-start gap-1.5 ${it.cls}`}>
                      <span className="mt-0.5 shrink-0">{it.icon}</span>{it.flag}
                    </li>
                  ))}
                </ul>
              </div>
            );
          })()}

          {/* Moat + Catalyst Validation */}
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            {fa.moat_classification && (
              <div className="bg-gray-800/50 rounded-xl p-4">
                <p className="text-xs font-bold text-gray-400 mb-2">{t("Economic Moat", "חפיר תחרותי")}</p>
                <span className={`text-sm font-bold px-2 py-1 rounded ${
                  fa.moat_classification === "NONE" ? "bg-gray-700 text-gray-400" : "bg-blue-900/40 text-blue-300"
                }`}>{fa.moat_classification?.replace(/_/g, " ")}</span>
                {fa.moat_evidence && <p className="text-xs text-gray-400 mt-2">{fa.moat_evidence}</p>}
              </div>
            )}
            {fa.catalyst_validation && (
              <div className="bg-gray-800/50 rounded-xl p-4">
                <p className="text-xs font-bold text-gray-400 mb-2">{t("Catalyst Validation", "אימות קטליזטור")}</p>
                <div className="flex items-center gap-2 mb-2">
                  <div className="flex gap-1">
                    {[1,2,3,4,5].map(n => (
                      <div key={n} className={`w-4 h-4 rounded-sm ${n <= (fa.catalyst_validation?.catalyst_score || 0) ? "bg-blue-500" : "bg-gray-700"}`} />
                    ))}
                  </div>
                  <span className="text-sm font-bold text-blue-400">{fa.catalyst_validation?.catalyst_score ?? 0}/5</span>
                </div>
                {fa.catalyst_validation?.primary_catalyst && (
                  <p className="text-xs text-gray-300">{fa.catalyst_validation.primary_catalyst}</p>
                )}
                {fa.catalyst_validation?.expected_date && (
                  <p className="text-xs text-gray-500 mt-1">{t("Expected:", "תאריך צפוי:")} {fa.catalyst_validation.expected_date}</p>
                )}
              </div>
            )}
          </div>
          </div>
        </Collapsible>
      )}

      {/* Scenario Analysis + EV */}
      {fa?.scenario_analysis && (
        <Collapsible
          title={t("Scenario Analysis", "ניתוח תרחישים")}
          summary={t("The bull, base and bear cases", "מה קורה במקרה הטוב, הסביר והרע")}
          isHe={isHe}
        >
          <div className="flex items-center justify-between mb-4">
            {fa.expected_value != null && (
              <div className="text-right">
                <p className="text-xs text-gray-500">{t("Expected Value", "ערך מצופה (EV)")}</p>
                <p className="text-lg font-bold text-blue-400">${fa.expected_value.toFixed(2)}</p>
                {fa.expected_value_vs_current_pct != null && (
                  <p className={`text-xs font-medium ${fa.expected_value_vs_current_pct >= 0 ? "text-green-400" : "text-red-400"}`}>
                    {fa.expected_value_vs_current_pct >= 0 ? "+" : ""}{fa.expected_value_vs_current_pct.toFixed(1)}% {t("vs current", "מהמחיר הנוכחי")}
                  </p>
                )}
              </div>
            )}
          </div>

          <div className="space-y-3">
            {(["bull", "base", "bear"] as const).map((key) => {
              const s = fa.scenario_analysis?.[key];
              if (!s) return null;
              const colors = {
                bull: { bar: "bg-green-500", text: "text-green-400", bg: "bg-green-950/20 border-green-900/30" },
                base: { bar: "bg-blue-500", text: "text-blue-400", bg: "bg-blue-950/20 border-blue-900/30" },
                bear: { bar: "bg-red-500", text: "text-red-400", bg: "bg-red-950/20 border-red-900/30" },
              };
              const c = colors[key];
              const label = { bull: t("Bull Case", "תרחיש שורי"), base: t("Base Case", "תרחיש בסיס"), bear: t("Bear Case", "תרחיש דובי") }[key];
              return (
                <div key={key} className={`rounded-xl p-4 border ${c.bg}`}>
                  <div className="flex items-center justify-between mb-2">
                    <span className={`text-xs font-bold ${c.text}`}>{label}</span>
                    <div className="flex items-center gap-3 text-sm">
                      <span className="text-gray-400">{t("P", "הסתברות")}:</span>
                      <span className={`font-bold ${c.text}`}>{s.probability_pct}%</span>
                      {s.price_target && <span className="text-gray-300 font-mono">${s.price_target.toFixed(2)}</span>}
                      {(() => {
                        const pct = s.upside_pct ?? s.downside_pct;
                        if (pct == null) return null;
                        return (
                          <span className={`font-bold ${c.text}`}>
                            {pct >= 0 ? "+" : ""}{pct.toFixed(1)}%
                          </span>
                        );
                      })()}
                    </div>
                  </div>
                  <div className="w-full bg-gray-800 rounded-full h-1.5 mb-2">
                    <div className={`${c.bar} h-1.5 rounded-full transition-all`} style={{ width: `${s.probability_pct}%` }} />
                  </div>
                  {s.trigger && <p className="text-xs text-gray-400">{s.trigger}</p>}
                  {s.timeline_months && (
                    <p className="text-xs text-gray-500 mt-1">{t("Timeline", "טווח זמן")}: {s.timeline_months}M</p>
                  )}
                </div>
              );
            })}
          </div>

          {/* Allocation Recommendation */}
          {fa.allocation_recommendation && fa.allocation_recommendation !== "NONE" && (
            <div className="mt-4 pt-4 border-t border-gray-800 flex items-center justify-between">
              <div>
                <p className="text-xs text-gray-500">{t("Allocation Recommendation", "המלצת הקצאה")}</p>
                <p className="text-xs text-gray-400">{fa.suggested_weight_range && `${t("Suggested weight", "משקל מוצע")}: ${fa.suggested_weight_range}`}</p>
              </div>
              <span className={`text-sm font-bold px-3 py-1.5 rounded-lg border ${
                fa.allocation_recommendation === "HIGH" ? "bg-green-900/40 text-green-300 border-green-700/40" :
                fa.allocation_recommendation === "MEDIUM" ? "bg-blue-900/40 text-blue-300 border-blue-700/40" :
                fa.allocation_recommendation === "LOW" ? "bg-yellow-900/40 text-yellow-300 border-yellow-700/40" :
                "bg-gray-800 text-gray-400 border-gray-700"
              }`}>
                {(() => {
                  // Without this every non-Hebrew reader saw the raw enum —
                  // "MEDIUM" is a database token, not a label.
                  const ALLOCATION: Record<string, [string, string]> = {
                    HIGH: ["High allocation", "הקצאה גבוהה"],
                    MEDIUM: ["Medium allocation", "הקצאה בינונית"],
                    LOW: ["Low allocation", "הקצאה נמוכה"],
                    HOLD: ["Hold", "המתן"],
                  };
                  const pair = ALLOCATION[fa.allocation_recommendation];
                  return pair ? t(pair[0], pair[1]) : fa.allocation_recommendation;
                })()}
              </span>
            </div>
          )}
        </Collapsible>
      )}

      {/* Thesis Breakers */}
      {fa?.thesis_breakers && fa.thesis_breakers.length > 0 && (
        <Collapsible
          title={t("Thesis Breakers — Critical Risks", "שוברי התזה — סיכונים קריטיים")}
          summary={`${fa.thesis_breakers.length} ${t("events that would invalidate this call", "אירועים שיבטלו את ההמלצה אם יקרו")}`}
          tone="warn"
          isHe={isHe}
        >
          <div className="space-y-3">
            {fa.thesis_breakers.map((tb: any, i: number) => (
              <div key={i} className="flex items-start gap-3 bg-gray-800/40 rounded-xl p-4">
                <span className="text-red-400 font-bold text-sm shrink-0">#{tb.rank}</span>
                <div className="flex-1">
                  <p className="text-sm text-gray-200 font-medium">{tb.risk}</p>
                  <div className="flex gap-4 mt-1.5 text-xs text-gray-500">
                    <span>{t("Probability", "הסתברות")}: <span className="text-orange-400 font-medium">{tb.probability_pct}%</span></span>
                    <span>{t("Impact", "השפעה")}: <span className="text-red-400 font-medium">{tb.impact_pct}%</span></span>
                    {tb.risk_adjusted_cost_pct && (
                      <span>{t("Adj. Cost", "עלות מתואמת")}: <span className="text-gray-300 font-medium">{tb.risk_adjusted_cost_pct.toFixed(1)}%</span></span>
                    )}
                  </div>
                </div>
              </div>
            ))}
          </div>
        </Collapsible>
      )}

      {/* Quantitative Models */}
      {fa && !fa.quantitative_models && (
        <div className="bg-gray-900 rounded-2xl p-5 border border-gray-800 flex items-center justify-between gap-4">
          <div>
            <p className="text-sm font-bold text-gray-300">
              {t("Quantitative Models — DCF · DDM · Monte Carlo · Comps · Sensitivity", "מודלים כמותיים — DCF · DDM · Monte Carlo · Comps · Sensitivity")}
            </p>
            <p className="text-xs text-gray-500 mt-0.5">
              {t("Not yet computed for this recommendation. Click to generate.", "לא חושבו עבור המלצה זו. לחץ להרצה.")}
            </p>
          </div>
          <button
            onClick={handleGenerateQuantModels}
            disabled={quantLoading}
            className="shrink-0 bg-blue-700 hover:bg-blue-600 disabled:bg-gray-700 disabled:cursor-not-allowed text-white text-sm font-medium px-4 py-2 rounded-xl transition-colors flex items-center gap-2"
          >
            {quantLoading ? (
              <><span className="animate-spin inline-block w-3 h-3 border-2 border-white/30 border-t-white rounded-full" />{t("Computing...", "מחשב...")}</>
            ) : (
              t("Generate Models →", "הרץ מודלים ←")
            )}
          </button>
        </div>
      )}
      {fa?.quantitative_models && (
        <QuantModels qm={fa.quantitative_models} price={currentPrice ?? undefined} onRerun={handleGenerateQuantModels} rerunLoading={quantLoading} />
      )}

      {/* Senior Committee Decision */}
      {(rec.senior_notes || rec.senior_review_notes) && (
        <Collapsible
          title={t("Senior Committee — Final Decision", "ועדת הבכיר — החלטה סופית")}
          summary={t("The approval reasoning and full notes", "הנימוק לאישור וההערות המלאות")}
          isHe={isHe}
        >
          {rec.senior_review_notes && (
            <div className="mb-3">
              <p className="text-xs text-gray-500 mb-1">{t("Approval Reasoning", "אישור")}</p>
              <p className="text-sm text-gray-300">{rec.senior_review_notes}</p>
            </div>
          )}
          {rec.senior_notes && (
            <div>
              <p className="text-xs text-gray-500 mb-1">{t("Committee Notes", "הערות ועדה")}</p>
              <p className="text-sm text-gray-300 leading-relaxed whitespace-pre-line">{rec.senior_notes}</p>
            </div>
          )}
        </Collapsible>
      )}

      {/* Technical Analysis — Preview Card */}
      <Link
        to={`/technical/${rec.id}`}
        className="block bg-gray-900 rounded-2xl border border-gray-800 hover:border-blue-700/50 transition-colors overflow-hidden group"
      >
        <div className="flex items-center justify-between px-5 py-3 border-b border-gray-800 bg-gray-900/80">
          <span className="text-xs text-gray-500 tracking-widest font-mono">{t("TECHNICAL ANALYSIS", "ניתוח טכני")}</span>
          <span className="text-xs text-blue-500 group-hover:text-blue-400 font-mono tracking-wider">
            {t("OPEN TERMINAL →", "פתח טרמינל ←")}
          </span>
        </div>
        {rec.technical_analysis ? (
          <div dir="ltr" className="px-5 py-4 flex items-center gap-6 font-mono">
            <div>
              <p className={`text-xl font-black tracking-widest ${SIG_TEXT[rec.technical_analysis.timing_signal] ?? "text-yellow-300"}`}>
                {timingLabel(t, rec.technical_analysis.timing_signal)}
              </p>
              <p className="text-xs text-gray-600 mt-0.5">{rec.technical_analysis.signal_strength}</p>
              {/* When this reading was taken. The technical page re-runs the
                  analysis when it is opened, so without the time the two
                  screens looked like they disagreed about the same moment. */}
              {rec.technical_analysis.analysis_timestamp && (
                <p className="text-[10px] text-gray-500 mt-0.5">
                  {t("as of {time}", "נכון ל־{time}", {
                    time: new Date(rec.technical_analysis.analysis_timestamp).toLocaleString(undefined, {
                      day: "numeric", month: "numeric", hour: "2-digit", minute: "2-digit" }),
                  })}
                </p>
              )}
            </div>
            <div className="flex-1 bg-gray-800 rounded-full h-1.5">
              <div
                className={`h-1.5 rounded-full ${
                  (rec.technical_analysis.technical_score ?? 50) >= 60 ? "bg-green-500" :
                  (rec.technical_analysis.technical_score ?? 50) <= 40 ? "bg-red-500" : "bg-yellow-500"
                }`}
                style={{ width: `${rec.technical_analysis.technical_score ?? 50}%` }}
              />
            </div>
            <span className="text-sm text-gray-300 w-12 text-right">
              {(rec.technical_analysis.technical_score ?? 50).toFixed(0)}/100
            </span>
          </div>
        ) : (
          <div className="px-5 py-6 flex flex-col items-center gap-2">
            <p className="text-gray-500 text-sm">{t("Technical analysis not yet run — click to open", "ניתוח טכני טרם בוצע — לחץ להרצה")}</p>
          </div>
        )}
      </Link>

    </div>
  );
};

export default ResearchReport;
