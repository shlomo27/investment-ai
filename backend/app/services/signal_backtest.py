"""Historical test of the technical signals ("time machine").

Replays the live signal rules day by day over past prices — the same scoring,
candlestick adjustment, labels and gates, through
TechnicalAnalystAgent.signal_for_window — and measures what happened after
every signal change a watcher would have been alerted to.

Free: prices only (one batched Alpaca request), no AI.

Measured honestly:
  * Entry at the NEXT day's open, not the close the signal was computed on.
  * Every result is also compared with the S&P 500 (SPY) over the same days,
    and with a baseline: the same stocks' return from an ordinary day. A buy
    signal is only worth something if it beats that baseline.
  * Known limits are written into the report: the stocks are today's list
    (companies that collapsed or were delisted are missing, which flatters
    results), no fees or slippage, and no dividend or short-interest data,
    which the live signal uses on the few days they apply.
"""
from __future__ import annotations

import asyncio
import json
import statistics
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

import structlog

logger = structlog.get_logger()

REDIS_RESULT = "investment_ai:signal_backtest:result"
REDIS_STATUS = "investment_ai:signal_backtest:status"
REDIS_COMPARE = "investment_ai:signal_backtest:compare"

HORIZONS = (5, 20, 60)          # trading days after entry
WINDOW = 252                     # bars the live analysis looks at (about a year)
BUY = ("BUY_NOW", "STRONG_BUY")
SELL = ("SELL_NOW", "STRONG_SELL")
DRAWDOWN_LEVELS = (5, 8, 10, 15)  # % falls before the 20-day mark, for buys


def _side(signal: Optional[str]) -> str:
    return "BUY" if signal in BUY else "SELL" if signal in SELL else "WAIT"


def _to_df(bars: List[dict]):
    import pandas as pd

    df = pd.DataFrame(bars)
    df["Date"] = pd.to_datetime(df["date"])
    df = df.set_index("Date").rename(columns={
        "open": "Open", "high": "High", "low": "Low", "close": "Close", "volume": "Volume"})
    return df[["Open", "High", "Low", "Close", "Volume"]].dropna(subset=["Close"])


def replay_symbol(symbol: str, df, spy: Dict[str, Dict[str, float]],
                  full_indicators: bool = False) -> Dict[str, Any]:
    """Every signal change for one stock, with what followed it, plus the
    baseline forward returns of every day. Synchronous: runs in a thread.
    `sides` is the standing signal of each day, to compare two rule sets."""
    from app.agents.technical.agent import TechnicalAnalystAgent

    agent = TechnicalAnalystAgent(full_indicators=full_indicators)
    sides: Dict[str, str] = {}
    dates = [d.strftime("%Y-%m-%d") for d in df.index]
    opens = df["Open"].tolist()
    closes = df["Close"].tolist()
    lows = df["Low"].tolist()
    highs = df["High"].tolist()

    events: List[Dict[str, Any]] = []
    baseline: List[Dict[str, Optional[float]]] = []
    prev_signal: Optional[str] = None
    prev_side = "WAIT"

    def forward(t: int) -> Dict[str, Any]:
        """Returns from the next day's open, against SPY over the same days."""
        e = t + 1
        if e >= len(df) or not opens[e]:
            return {}
        out: Dict[str, Any] = {}
        spy_in = spy.get(dates[e], {}).get("open")
        for h in HORIZONS:
            x = e + h - 1
            if x >= len(df):
                continue
            ret = (closes[x] / opens[e] - 1) * 100
            out[f"r{h}"] = ret
            spy_out = spy.get(dates[x], {}).get("close")
            if spy_in and spy_out:
                out[f"x{h}"] = ret - (spy_out / spy_in - 1) * 100
        x20 = min(e + 19, len(df) - 1)
        out["low20"] = (min(lows[e:x20 + 1]) / opens[e] - 1) * 100
        out["high20"] = (max(highs[e:x20 + 1]) / opens[e] - 1) * 100
        return out

    for t in range(WINDOW - 1, len(df) - 1):
        window = df.iloc[t - WINDOW + 1:t + 1]
        try:
            r = agent.signal_for_window(window, prev_signal)
        except Exception:
            continue
        side = _side(r["signal"])
        sides[dates[t]] = side
        f = forward(t)
        if f:
            baseline.append({k: f.get(k) for k in ("r20", "x20")})
        # What a watcher hears: a change of direction into BUY or SELL.
        if side != "WAIT" and side != prev_side and f:
            spy_row = spy.get(dates[t], {})
            events.append({
                "symbol": symbol, "date": dates[t], "side": side,
                "strength": r["strength"], "score": r["score"],
                "against_trend": bool(r["trend_warning"]),
                "spy_above_200": spy_row.get("above_200"),
                **f,
            })
        prev_signal = r["signal"]
        prev_side = side
    return {"events": events, "baseline": baseline, "sides": sides}


def compare_report(base: Dict[str, Any], full: Dict[str, Any],
                   days: int, differ: int, opposite: int) -> Dict[str, Any]:
    """Today's rules beside the same rules with the missing indicators."""
    pick = lambda rep: {  # noqa: E731
        side: {"all": rep[side]["all"], "by_year": rep[side]["by_year"]} for side in ("buy", "sell")}
    return {
        "meta": base["meta"], "baseline": base["baseline"],
        "current": pick(base), "full": pick(full),
        # How often the two would have shown a different signal on the same
        # day, and how often one said buy while the other said sell.
        "days": days,
        "differ_pct": round(100 * differ / days, 1) if days else None,
        "opposite_pct": round(100 * opposite / days, 1) if days else None,
    }


def _summary(rows: List[Dict[str, Any]], side: str) -> Dict[str, Any]:
    """Count, hit rate, average and median per horizon. For a SELL a 'hit' is
    a fall, and the excess return is reported with its sign kept (negative
    is good for a sell)."""
    out: Dict[str, Any] = {"n": len(rows)}
    for h in HORIZONS:
        rs = [r[f"r{h}"] for r in rows if r.get(f"r{h}") is not None]
        xs = [r[f"x{h}"] for r in rows if r.get(f"x{h}") is not None]
        if not rs:
            continue
        good = (lambda v: v > 0) if side != "SELL" else (lambda v: v < 0)
        out[f"h{h}"] = {
            "n": len(rs),
            "hit_pct": round(100 * sum(1 for v in rs if good(v)) / len(rs), 1),
            "avg": round(statistics.fmean(rs), 2),
            "median": round(statistics.median(rs), 2),
            "avg_vs_spy": round(statistics.fmean(xs), 2) if xs else None,
            "beat_spy_pct": round(100 * sum(1 for v in xs if good(v)) / len(xs), 1) if xs else None,
        }
    if side == "BUY":
        lows = [r["low20"] for r in rows if r.get("low20") is not None]
        if lows:
            out["drawdown20"] = {
                f"fell_{d}": round(100 * sum(1 for v in lows if v <= -d) / len(lows), 1)
                for d in DRAWDOWN_LEVELS}
            # Of the buys that fell this far, how many still ended the month up:
            # a stop at that distance would have sold these at a loss.
            out["stopped_then_recovered"] = {}
            for d in DRAWDOWN_LEVELS:
                hit = [r for r in rows if r.get("low20") is not None and r["low20"] <= -d
                       and r.get("r20") is not None]
                if hit:
                    out["stopped_then_recovered"][f"stop_{d}"] = round(
                        100 * sum(1 for r in hit if r["r20"] > 0) / len(hit), 1)
    return out


def summarize(events: List[Dict[str, Any]], baseline: List[Dict[str, Any]],
              meta: Dict[str, Any]) -> Dict[str, Any]:
    report: Dict[str, Any] = {"meta": meta}
    base = [b for b in baseline if b.get("r20") is not None]
    report["baseline"] = {
        "n": len(base),
        "h20_avg": round(statistics.fmean(b["r20"] for b in base), 2) if base else None,
        "h20_up_pct": round(100 * sum(1 for b in base if b["r20"] > 0) / len(base), 1) if base else None,
        "h20_vs_spy": round(statistics.fmean(b["x20"] for b in base if b.get("x20") is not None), 2)
        if any(b.get("x20") is not None for b in base) else None,
    }
    for side in ("BUY", "SELL"):
        rows = [e for e in events if e["side"] == side]
        block: Dict[str, Any] = {"all": _summary(rows, side)}
        block["by_strength"] = {s: _summary([e for e in rows if e["strength"] == s], side)
                                for s in ("STRONG", "MODERATE")}
        block["by_trend"] = {
            "with_trend": _summary([e for e in rows if not e["against_trend"]], side),
            "against_trend": _summary([e for e in rows if e["against_trend"]], side),
        }
        block["by_market"] = {
            "spy_above_200": _summary([e for e in rows if e.get("spy_above_200") is True], side),
            "spy_below_200": _summary([e for e in rows if e.get("spy_above_200") is False], side),
        }
        years = sorted({e["date"][:4] for e in rows})
        block["by_year"] = {y: _summary([e for e in rows if e["date"].startswith(y)], side) for y in years}
        report[side.lower()] = block
    by_sym: Dict[str, Dict[str, Any]] = {}
    for e in events:
        if e["side"] == "BUY" and e.get("x20") is not None:
            s = by_sym.setdefault(e["symbol"], {"n": 0, "sum": 0.0})
            s["n"] += 1
            s["sum"] += e["x20"]
    ranked = sorted(((k, v["n"], v["sum"] / v["n"]) for k, v in by_sym.items() if v["n"] >= 3),
                    key=lambda x: -x[2])
    report["buy_by_symbol"] = {
        "best": [{"symbol": k, "n": n, "avg_vs_spy_20d": round(a, 2)} for k, n, a in ranked[:5]],
        "worst": [{"symbol": k, "n": n, "avg_vs_spy_20d": round(a, 2)}
                  for k, n, a in ranked[max(5, len(ranked) - 5):][::-1]],
    }
    return report


def _spy_table(bars: List[dict]) -> Dict[str, Dict[str, float]]:
    closes = [b["close"] for b in bars]
    out: Dict[str, Dict[str, float]] = {}
    for i, b in enumerate(bars):
        ma200 = sum(closes[i - 199:i + 1]) / 200 if i >= 199 else None
        out[b["date"]] = {"open": b["open"], "close": b["close"],
                          "above_200": (b["close"] > ma200) if ma200 else None}
    return out


async def default_symbols(limit: int) -> List[str]:
    """What users actually see: live recommendations and watchlists first,
    then the master list, up to `limit`."""
    from sqlalchemy import select

    from app.core.database import AsyncSessionLocal
    from app.db.models.master_list import MasterListEntry
    from app.db.models.recommendation import Recommendation, RecommendationStatus
    from app.db.models.watchlist import Watchlist

    seen: List[str] = []

    def add(rows):
        for s in rows:
            if s and s not in seen and len(seen) < limit:
                seen.append(s)

    async with AsyncSessionLocal() as db:
        add((await db.execute(select(Recommendation.symbol).where(
            Recommendation.status.in_([RecommendationStatus.APPROVED,
                                       RecommendationStatus.PRESENTED_TO_USER,
                                       RecommendationStatus.ACTIONED])).distinct())).scalars().all())
        add((await db.execute(select(Watchlist.symbol).distinct())).scalars().all())
        try:
            add((await db.execute(select(MasterListEntry.symbol).limit(limit * 2))).scalars().all())
        except Exception:
            pass
    return seen


async def _status(r, **fields) -> None:
    await r.set(REDIS_STATUS, json.dumps({**fields, "at": datetime.now(timezone.utc).isoformat()}),
                ex=7 * 86400)


async def run_backtest(years: int = 5, symbols: Optional[List[str]] = None,
                       max_symbols: int = 60, compare: bool = False) -> Dict[str, Any]:
    import redis.asyncio as aioredis

    from app.core.config import settings
    from app.services.market_data.alpaca_service import get_alpaca_service

    r = aioredis.from_url(settings.REDIS_URL)
    try:
        years = max(1, min(int(years), 10))
        syms = [s.upper().strip() for s in (symbols or []) if s and s.strip()][:max_symbols]
        if not syms:
            syms = await default_symbols(max_symbols)
        syms = [s for s in syms if s != "SPY"]
        await _status(r, state="running", step="prices", done=0, total=len(syms))

        days = years * 365 + 420  # a year of warm-up and room for the 60-day horizon
        bars = await get_alpaca_service().get_bars_multi(syms + ["SPY"], days=days)
        spy_bars = bars.get("SPY") or []
        if len(spy_bars) < WINDOW + 60:
            await _status(r, state="failed", error="no S&P 500 history from the price source")
            return {"error": "no SPY history"}
        spy = _spy_table(spy_bars)

        loop = asyncio.get_running_loop()
        events: List[Dict[str, Any]] = []
        baseline: List[Dict[str, Any]] = []
        full_events: List[Dict[str, Any]] = []
        days_seen = differ = opposite = 0
        used, skipped = [], []
        for i, sym in enumerate(syms, 1):
            b = bars.get(sym) or []
            if len(b) < WINDOW + 40:
                skipped.append(sym)
                continue
            try:
                df = _to_df(b)
                res = await loop.run_in_executor(None, replay_symbol, sym, df, spy)
                if compare:
                    # Both before either is counted, so a stock that fails in
                    # one is missing from both.
                    alt = await loop.run_in_executor(None, replay_symbol, sym, df, spy, True)
                    full_events += alt["events"]
                    for d in res["sides"].keys() & alt["sides"].keys():
                        a, c = res["sides"][d], alt["sides"][d]
                        days_seen += 1
                        differ += a != c
                        opposite += {a, c} == {"BUY", "SELL"}
                events += res["events"]
                baseline += res["baseline"]
                used.append(sym)
            except Exception as exc:
                logger.warning("[backtest] symbol failed", symbol=sym, error=str(exc))
                skipped.append(sym)
            await _status(r, state="running", step="signals", done=i, total=len(syms))

        first = min((e["date"] for e in events), default=None)
        last = max((e["date"] for e in events), default=None)
        report = summarize(events, baseline, {
            "years": years, "symbols": used, "skipped": skipped,
            "from": first, "to": last,
            "finished_at": datetime.now(timezone.utc).isoformat(),
            "entry": "next day's open", "horizons": list(HORIZONS),
        })
        if compare:
            full = summarize(full_events, baseline, report["meta"])
            await r.set(REDIS_COMPARE, json.dumps(
                compare_report(report, full, days_seen, differ, opposite)), ex=90 * 86400)
        await r.set(REDIS_RESULT, json.dumps(report), ex=90 * 86400)
        await _status(r, state="done", done=len(syms), total=len(syms))
        logger.info("[backtest] done", symbols=len(used), events=len(events))
        return report
    except Exception as exc:
        logger.error("[backtest] failed", error=str(exc))
        await _status(r, state="failed", error=str(exc)[:200])
        raise
    finally:
        await r.aclose()
