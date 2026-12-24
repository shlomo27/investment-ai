"""Which recommendations worked, and does choosing them this way help?

Three read-only tests, prices only, no AI:

  1. Kinds. The published calls (performance_service.scored_calls) split by
     when, what and how they were chosen.
  2. The committee. What stocks did after it said buy, hold or no. If the
     refused ones did as well as the bought ones, the choice adds nothing.
  3. The pool. The ranking that decides which stocks get analysed at all,
     replayed monthly over years of prices beside a few simple alternatives.

Measured against the S&P 500 over the same days. Every average carries a
range (90%, resampling whole weeks or months, because calls made together
move together). A group whose range spans zero has shown nothing, and among
many groups one or two will look good or bad by luck alone.
"""
from __future__ import annotations

import asyncio
import json
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

import numpy as np
import structlog

logger = structlog.get_logger()

REDIS_RESULT = "investment_ai:quality_tests:result"
REDIS_STATUS = "investment_ai:quality_tests:status"

HORIZONS = (30, 60, 90)
#: The day the committee began approving momentum entries (commit 416a732);
#: larger daily batches and short calls followed within a day.
CHANGE = datetime(2026, 8, 18, 6, tzinfo=timezone.utc)
STEP = 21          # trading days between rankings, and held
MIN_GROUP = 12
MIN_PERIODS = 4


def _utc(d: datetime) -> datetime:
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def summary(values: List[float], periods: List[str], seed: int = 7) -> Dict[str, Any]:
    """Average with a 90% range from resampling whole periods."""
    v = np.asarray(values, dtype=float)
    out: Dict[str, Any] = {"n": len(v), "avg": None, "low": None, "high": None,
                           "beat_pct": None, "clear": False}
    if not len(v):
        return out
    out["avg"] = round(float(v.mean()), 2)
    out["beat_pct"] = round(float((v > 0).mean() * 100), 0)
    keys, idx = np.unique(np.asarray(periods), return_inverse=True)
    out["periods"] = len(keys)
    if len(v) < MIN_GROUP or len(keys) < MIN_PERIODS:
        return out
    sums, counts = np.bincount(idx, weights=v), np.bincount(idx)
    pick = np.random.default_rng(seed).integers(0, len(keys), size=(4000, len(keys)))
    means = sums[pick].sum(axis=1) / counts[pick].sum(axis=1)
    lo, hi = np.percentile(means, [5, 95])
    out.update(low=round(float(lo), 2), high=round(float(hi), 2), clear=bool(lo > 0 or hi < 0))
    return out


def blocks(rows: List[Dict[str, Any]], days: int) -> List[str]:
    """The period each call is resampled in. Results over 90 days of calls made
    a week apart share twelve weeks of prices: treated as separate, they made
    the range far too narrow. A block is as long as the horizon."""
    size = max(1, days // 7) if days > 30 else 1
    return [r["week"] if size == 1 else str(r["at"].toordinal() // 7 // size) for r in rows]


class Series:
    """One stock's daily bars as arrays."""
    __slots__ = ("dates", "o", "h", "l", "c", "v")

    def __init__(self, bars: List[dict]):
        self.dates = np.array([b["date"] for b in bars])
        for name, key in (("o", "open"), ("h", "high"), ("l", "low"), ("c", "close"), ("v", "volume")):
            setattr(self, name, np.array([b[key] or 0 for b in bars], dtype=np.float64))

    def at(self, day: str) -> Optional[float]:
        """Last close on or before a day, within a week."""
        i = int(np.searchsorted(self.dates, day, side="right")) - 1
        if i < 0 or (datetime.fromisoformat(day) - datetime.fromisoformat(str(self.dates[i]))).days > 7:
            return None
        return float(self.c[i])


async def _load(symbols: List[str], days: int, on=None) -> Dict[str, Series]:
    """Bars in small batches, each reduced to arrays before the next: years of
    prices for the whole universe as dicts would not fit in memory."""
    from app.services.market_data.alpaca_service import get_alpaca_service
    out: Dict[str, Series] = {}
    for i in range(0, len(symbols), 60):
        got = await get_alpaca_service().get_bars_multi(symbols[i:i + 60], days=days)
        for s in list(got):
            out[s] = Series(got.pop(s))
        if on:
            await on(min(i + 60, len(symbols)), len(symbols))
    return out


# ── 1 and 2: calls already made ──────────────────────────────────────────────

def features_before(s: Series, day: str) -> Dict[str, Any]:
    """What the chart showed on the evening before a call. Nothing later."""
    n = int(np.searchsorted(s.dates, day, side="left"))
    f: Dict[str, Any] = {}
    if n < 210:
        return f
    c, px = s.c[:n], s.c[n - 1]
    ma50, ma200 = c[-50:].mean(), c[-200:].mean()
    f["trend"] = "up" if px > ma50 and px > ma200 else "down" if px < ma50 and px < ma200 else "mixed"
    f["mom3"] = (px / c[-63] - 1) * 100
    f["ext"] = (px / ma50 - 1) * 100
    r = np.diff(np.log(np.maximum(c[-61:], 1e-9)))
    f["vol"] = float(r.std() * np.sqrt(252) * 100)
    try:
        import pandas as pd
        from app.agents.technical.agent import TechnicalAnalystAgent
        k = max(0, n - 252)
        df = pd.DataFrame({"Open": s.o[k:n], "High": s.h[k:n], "Low": s.l[k:n], "Close": s.c[k:n],
                           "Volume": s.v[k:n]}, index=pd.to_datetime(s.dates[k:n]))
        sig = TechnicalAnalystAgent().signal_for_window(df, None)["signal"]
        f["tech"] = "buy" if "BUY" in sig else "sell" if "SELL" in sig else "wait"
    except Exception:
        pass
    return f


def forward(s: Series, spy: Series, start: datetime, entry: Optional[float], days: int) -> Optional[float]:
    """The stock's move minus the index's from a call to `days` later, or None
    while that day has not come or has no price."""
    due = start + timedelta(days=days)
    if due > datetime.now(timezone.utc) - timedelta(days=1):
        return None
    a, b = start.strftime("%Y-%m-%d"), due.strftime("%Y-%m-%d")
    first, last, m0, m1 = s.at(a), s.at(b), spy.at(a), spy.at(b)
    if not (first and last and m0 and m1):
        return None
    # Bars are split-adjusted and the stored entry is not.
    if not entry or not 0.7 < first / entry < 1.4:
        entry = first
    return (last / entry - m1 / m0) * 100


#: section, key, Hebrew, English, test on a row
GROUPS = [
    ("when", "before", "לפני 18 באוגוסט", "Before 18 August", lambda r: r["at"] < CHANGE),
    ("when", "after", "מ־18 באוגוסט", "From 18 August", lambda r: r["at"] >= CHANGE),
    ("side", "buy", "קנייה", "Buy", lambda r: not r["sell"]),
    ("side", "sell", "מכירה", "Sell", lambda r: r["sell"]),
    ("trend", "up", "קנייה, המניה במגמת עלייה", "Buy, stock in an uptrend", lambda r: not r["sell"] and r.get("trend") == "up"),
    ("trend", "mixed", "קנייה, מגמה לא ברורה", "Buy, mixed trend", lambda r: not r["sell"] and r.get("trend") == "mixed"),
    ("trend", "down", "קנייה, המניה במגמת ירידה", "Buy, stock in a downtrend", lambda r: not r["sell"] and r.get("trend") == "down"),
    ("run", "hot", "קנייה אחרי עלייה של 20%+ ב־3 חודשים", "Buy after a rise of 20%+ in 3 months", lambda r: not r["sell"] and r.get("mom3", -999) >= 20),
    ("run", "flat", "קנייה אחרי תנועה מתונה (0% עד 20%)", "Buy after a moderate rise (0% to 20%)", lambda r: not r["sell"] and 0 <= r.get("mom3", -999) < 20),
    ("run", "fell", "קנייה אחרי ירידה ב־3 חודשים", "Buy after a fall over 3 months", lambda r: not r["sell"] and -900 < r.get("mom3", -999) < 0),
    ("tech", "agree", "קנייה, הסיגנל הטכני הסכים", "Buy, technical signal agreed", lambda r: not r["sell"] and r.get("tech") == "buy"),
    ("tech", "wait", "קנייה, הסיגנל הטכני: המתנה", "Buy, technical signal: wait", lambda r: not r["sell"] and r.get("tech") == "wait"),
    ("tech", "against", "קנייה, הסיגנל הטכני התנגד", "Buy, technical signal against", lambda r: not r["sell"] and r.get("tech") == "sell"),
    ("vol", "calm", "קנייה, מניה רגועה (תנודתיות עד 30%)", "Buy, calm stock (volatility to 30%)", lambda r: not r["sell"] and r.get("vol", 999) < 30),
    ("vol", "wild", "קנייה, מניה תנודתית (מעל 45%)", "Buy, volatile stock (above 45%)", lambda r: not r["sell"] and r.get("vol", 0) > 45),
    ("conf", "low", "ביטחון מתחת ל־60%", "Confidence below 60%", lambda r: r["conf"] < 60),
    ("conf", "mid", "ביטחון 60% עד 69%", "Confidence 60% to 69%", lambda r: 60 <= r["conf"] < 70),
    ("conf", "high", "ביטחון 70% ומעלה", "Confidence 70% and up", lambda r: r["conf"] >= 70),
    ("value", "cheap", "הוגדרה זולה", "Judged undervalued", lambda r: r.get("valuation") == "UNDERVALUED"),
    ("value", "fair", "הוגדרה במחיר הוגן או יקרה", "Judged fair or expensive", lambda r: r.get("valuation") in ("FAIRLY_VALUED", "OVERVALUED")),
    ("data", "full", "נתונים מלאים (80%+)", "Complete data (80%+)", lambda r: (r.get("complete") or -1) >= 80),
    ("data", "part", "נתונים חלקיים", "Partial data", lambda r: 0 <= (r.get("complete") if r.get("complete") is not None else -1) < 80),
]


def split_calls(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    out = []
    for section, key, he, en, test in GROUPS:
        g = [r for r in rows if r.get("x30") is not None and test(r)]
        out.append({"section": section, "key": key, "he": he, "en": en,
                    **summary([r["x30"] for r in g], [r["week"] for r in g]),
                    "same_week": same_week(g, 30)})
    return out


def same_week(rows: List[Dict[str, Any]], days: int) -> Dict[str, Any]:
    g = [r for r in rows if r.get(f"p{days}") is not None]
    return summary([r[f"p{days}"] for r in g], blocks(g, days))


def against_refused(calls: List[Dict[str, Any]], judged: List[Dict[str, Any]], least: int = 8) -> None:
    """Set p30/p60/p90 on each call: its result minus that of the stocks the
    committee refused in the same week, in the call's direction.

    The index is the wrong yardstick for asking whether the CHOICE was good.
    These are mostly mid-sized companies, and in a month when those trail the
    index every pick looks bad, chosen well or not. The refused ones were
    drawn from the same pool in the same days."""
    for h in HORIZONS:
        week: Dict[str, List[float]] = {}
        for j in judged:
            if j["verdict"] == "refused" and j.get(f"x{h}") is not None:
                week.setdefault(j["week"], []).append(j[f"x{h}"])
        for c in calls:
            ref, own = week.get(c["week"], []), c.get(f"raw{h}")
            c[f"p{h}"] = None if own is None or len(ref) < least else \
                (own - float(np.mean(ref))) * (-1 if c["sell"] else 1)


async def test_calls(db) -> Dict[str, Any]:
    from sqlalchemy import select
    from app.db.models.asset import Asset
    from app.db.models.recommendation import Recommendation as R, RecommendationStatus as S, RecommendationType as T
    from app.services.performance_service import count_once, scored_calls

    fa, raw = R.fundamental_analysis, R.data_fetcher_raw
    published = {c.id for c in await scored_calls(db)}
    rows = (await db.execute(select(
        R.id, R.symbol, R.status, R.recommendation_type, R.confidence_score, R.created_at, R.approved_at,
        R.current_price_at_recommendation.label("price"), raw["price"].as_string().label("raw_price"),
        raw["abort_reason"].as_string().label("aborted"),
        raw["below_bar"].as_string().label("below_bar"), R.senior_review_notes.label("notes"), fa["confidence_score"].as_string().label("analyst"),
        fa["valuation_assessment"].as_string().label("valuation"), fa["data_completeness"].as_string().label("complete"),
        Asset.sector,
    ).join(Asset, Asset.id == R.asset_id, isouter=True).where(
        R.created_at <= datetime.now(timezone.utc) - timedelta(days=HORIZONS[0] + 1))
        .order_by(R.created_at))).all()

    def num(x):
        try:
            return float(x)
        except (TypeError, ValueError):
            return None

    calls, judged = [], []
    for r in rows:
        base = {"id": r.id, "symbol": r.symbol, "at": _utc(r.approved_at or r.created_at),
                "entry": num(r.price) or num(r.raw_price), "sell": r.recommendation_type in (T.SELL, T.STRONG_SELL),
                "conf": r.confidence_score or 0, "valuation": r.valuation, "complete": num(r.complete),
                "sector": r.sector}
        base["week"] = base["at"].strftime("%G-%V")
        if r.id in published:
            calls.append(dict(base))
        # A run that stopped before anyone judged the stock is not a refusal.
        if r.status == S.REJECTED:
            # Nor is an approval that fell short of the confidence to publish.
            # Older rows carry that only in the text.
            below = r.below_bar == "true" or "מתחת לרף הפרסום" in (r.notes or "")
            if not r.aborted and not below and (num(r.analyst) or 0) > 0:
                judged.append({**base, "verdict": "refused"})
        elif r.approved_at:
            judged.append({**base, "verdict": "sell" if base["sell"] else
                           "hold" if r.recommendation_type == T.HOLD else "bought"})

    # Each stock once per 30 days within a verdict, as in the published record.
    from types import SimpleNamespace as NS
    kept = []
    for v in ("bought", "hold", "sell", "refused"):
        g = [j for j in judged if j["verdict"] == v]
        keep = {n.i for n in count_once([NS(symbol=j["symbol"], recommendation_type=None, approved_at=j["at"], i=i)
                                         for i, j in enumerate(g)])}
        kept += [j for i, j in enumerate(g) if i in keep]
    judged = kept

    first = min((c["at"] for c in calls + judged), default=None)
    if first is None:
        return {"kinds": [], "horizons": [], "verdicts": []}
    span = (datetime.now(timezone.utc) - first).days + 320   # a year of chart before the first call
    series = await _load(sorted({c["symbol"] for c in calls + judged} | {"SPY"}), span)
    spy = series.get("SPY")
    if spy is None:
        raise RuntimeError("no S&P 500 history")

    def fill():
        for c in calls:
            s = series.get(c["symbol"])
            if s is None:
                continue
            c.update(features_before(s, c["at"].strftime("%Y-%m-%d")))
            for h in HORIZONS:
                x = forward(s, spy, c["at"], c["entry"], h)
                c[f"raw{h}"] = x
                if x is not None and c["sell"]:
                    # In the call's direction, against holding the index.
                    a, b = c["at"].strftime("%Y-%m-%d"), (c["at"] + timedelta(days=h)).strftime("%Y-%m-%d")
                    x = -x - 2 * (spy.at(b) / spy.at(a) - 1) * 100
                c[f"x{h}"] = x
        for j in judged:
            s = series.get(j["symbol"])
            if s is not None:
                for h in HORIZONS:
                    j[f"x{h}"] = forward(s, spy, j["at"], j["entry"], h)
    await asyncio.get_running_loop().run_in_executor(None, fill)
    against_refused(calls, judged)

    # The same calls at every horizon, so a longer one is not a different set.
    full = [c for c in calls if all(c.get(f"x{h}") is not None for h in HORIZONS)]
    buys = [c for c in full if not c["sell"]]
    horizons = [{"days": h, **summary([c[f"x{h}"] for c in full], blocks(full, h)),
                 "same_week": same_week(full, h),
                 "before": same_week([c for c in buys if c["at"] < CHANGE], h),
                 "after": same_week([c for c in buys if c["at"] >= CHANGE], h)} for h in HORIZONS]
    names = {"bought": ("הוועדה אישרה קנייה", "Committee said buy"), "hold": ("הוועדה אמרה להחזיק", "Committee said hold"),
             "refused": ("הוועדה דחתה", "Committee refused"), "sell": ("הוועדה אמרה למכור", "Committee said sell")}
    verdicts = []
    for v, (he, en) in names.items():
        g = [j for j in judged if j["verdict"] == v and j.get("x30") is not None]
        later = [j for j in g if j.get("x90") is not None]
        verdicts.append({"key": v, "he": he, "en": en, **summary([j["x30"] for j in g], [j["week"] for j in g]),
                         "day90": summary([j["x90"] for j in later], blocks(later, 90))})
    sectors: Dict[str, List[dict]] = {}
    for c in calls:
        if c.get("x30") is not None and c.get("sector"):
            sectors.setdefault(c["sector"], []).append(c)
    by_sector = sorted(({"key": k, "he": k, "en": k, **summary([c["x30"] for c in g], [c["week"] for c in g])}
                        for k, g in sectors.items() if len(g) >= 8), key=lambda x: x["avg"])
    return {"kinds": split_calls(calls), "horizons": horizons, "verdicts": verdicts, "sectors": by_sector,
            "calls": len([c for c in calls if c.get("x30") is not None])}


# ── 3: the ranking that fills the pool ───────────────────────────────────────

def _rank(x: np.ndarray) -> np.ndarray:
    """Percentile among the finite values; missing stays missing."""
    out = np.full(len(x), np.nan)
    ok = np.isfinite(x)
    n = int(ok.sum())
    if n:
        out[ok] = np.argsort(np.argsort(x[ok])) / n * 100
    return out


RULES = [
    ("now", "הדירוג של היום (עלייה ב־3 וב־6 חודשים + מחזור)", "Today's ranking (3- and 6-month rise + volume)"),
    ("calm_now", "הדירוג של היום, בלי מניות שברחו מעל הממוצע", "Today's ranking, without overstretched stocks"),
    ("mom12", "עלייה בשנה, בלי החודש האחרון", "One-year rise, skipping the last month"),
    ("smooth", "עלייה בשנה ביחס לתנודתיות", "One-year rise relative to volatility"),
    ("dip", "ירידה בחודש האחרון בתוך מגמת עלייה ארוכה", "Last month's fall within a long uptrend"),
    ("lowvol", "המניות הרגועות ביותר", "The calmest stocks"),
]


def scores_at(C: np.ndarray, V: np.ndarray, i: int) -> Dict[str, np.ndarray]:
    """Every rule's score for every stock at the close of day i. Uses rows up
    to and including i only."""
    with np.errstate(all="ignore"):
        px = C[i]
        m3, m6 = px / C[i - 62] - 1, px / C[i - 125] - 1
        vt = np.nanmean(V[i - 19:i + 1], axis=0) / np.nanmean(V[i - 59:i - 19], axis=0)
        now = _rank(m3) * .5 + _rank(m6) * .3 + _rank(vt) * .2
        ma50, ma200 = np.nanmean(C[i - 49:i + 1], axis=0), np.nanmean(C[i - 199:i + 1], axis=0)
        vol = np.nanstd(np.diff(np.log(C[i - 60:i + 1]), axis=0), axis=0)
        m12 = C[i - 21] / C[i - 251] - 1
        up = (px > ma200) & (ma50 > ma200)
        return {
            "now": now, "calm_now": np.where(px / ma50 - 1 <= .10, now, np.nan),
            "mom12": m12, "smooth": m12 / vol,
            "dip": np.where(up, -(px / C[i - 21] - 1), np.nan), "lowvol": -vol,
        }


def replay_pool(dates: np.ndarray, O: np.ndarray, C: np.ndarray, V: np.ndarray, spy: np.ndarray,
                min_price: float, min_volume: float, top: float = 0.10) -> Dict[str, Any]:
    """Each month: rank, take the top tenth, enter at the next open, hold a
    month. Compared with the average of all eligible stocks, which cancels
    most of the flattery of using today's list of companies."""
    got: Dict[str, List[float]] = {k: [] for k, *_ in RULES}
    when: List[str] = []
    market: List[bool] = []
    pool: List[float] = []
    for i in range(252, len(dates) - STEP - 1, STEP):
        with np.errstate(all="ignore"):
            fwd = C[i + STEP] / O[i + 1] - 1
            liquid = (C[i] >= min_price) & (np.nanmean(V[i - 19:i + 1], axis=0) >= min_volume)
        ok = liquid & np.isfinite(fwd) & (O[i + 1] > 0) & np.isfinite(C[i - 251])
        if ok.sum() < 50:
            continue
        # Ranked among eligible stocks, as the live screener does.
        Ci, Vi = np.where(ok, C[i - 252:i + 1], np.nan), np.where(ok, V[i - 252:i + 1], np.nan)
        sc = scores_at(Ci, Vi, 252)
        base = float(fwd[ok].mean() * 100)
        k = max(10, int(ok.sum() * top))
        for name in got:
            s = np.where(ok, sc[name], np.nan)
            order = np.argsort(np.where(np.isfinite(s), -s, np.inf))[:k]
            order = order[np.isfinite(s[order])]
            got[name].append(float(fwd[order].mean() * 100) - base if len(order) else np.nan)
        when.append(str(dates[i]))
        market.append(bool(spy[i] > spy[max(0, i - 199):i + 1].mean()))
        pool.append(base)
    up = np.array(market)
    rules = []
    for name, he, en in RULES:
        x = np.array(got[name])
        ok = np.isfinite(x)
        half = len(x) // 2
        mean = lambda m: round(float(x[m & ok].mean()), 2) if (m & ok).any() else None  # noqa: E731
        early = np.arange(len(x)) < half
        years = sorted({w[:4] for w in when})
        rules.append({"key": name, "he": he, "en": en,
                      **summary(x[ok].tolist(), np.array(when)[ok].tolist()),
                      "early": mean(early), "late": mean(~early),
                      "market_up": mean(up) if len(up) else None, "market_down": mean(~up) if len(up) else None,
                      "years": {y: mean(np.array([w.startswith(y) for w in when])) for y in years}})
    return {"rules": rules, "months": len(when), "from": when[0] if when else None,
            "to": when[-1] if when else None, "stocks": int(C.shape[1])}


async def test_pool(symbols: List[str], years: int, on) -> Dict[str, Any]:
    from app.workers.pre_screener import MIN_AVG_VOLUME, MIN_PRICE
    symbols = [s for s in symbols if not s.endswith(".TA") and s != "SPY"]
    series = await _load(["SPY"] + symbols, years * 365 + 400, on)
    spy = series.pop("SPY", None)
    if spy is None or len(spy.dates) < 400:
        raise RuntimeError("no S&P 500 history")

    def run():
        dates, names = spy.dates, sorted(series)
        O, C, V = (np.full((len(dates), len(names)), np.nan) for _ in range(3))
        for j, name in enumerate(names):
            s = series[name]
            pos = np.searchsorted(dates, s.dates)
            keep = (pos < len(dates)) & (dates[np.minimum(pos, len(dates) - 1)] == s.dates)
            O[pos[keep], j], C[pos[keep], j], V[pos[keep], j] = s.o[keep], s.c[keep], s.v[keep]
        C[C <= 0] = np.nan
        return replay_pool(dates, O, C, V, spy.c, MIN_PRICE, MIN_AVG_VOLUME)
    return await asyncio.get_running_loop().run_in_executor(None, run)


async def _status(r, **f) -> None:
    await r.set(REDIS_STATUS, json.dumps({**f, "at": datetime.now(timezone.utc).isoformat()}), ex=7 * 86400)


async def run_all(years: int = 5) -> None:
    """Runs in the background and stores one report. Changes nothing else."""
    import redis.asyncio as aioredis
    from sqlalchemy import select
    from app.core.config import settings
    from app.core.database import AsyncSessionLocal
    from app.db.models.asset import Asset

    r = aioredis.from_url(settings.REDIS_URL)
    try:
        await _status(r, state="running", step="calls")
        async with AsyncSessionLocal() as db:
            calls = await test_calls(db)
            symbols = sorted((await db.execute(select(Asset.symbol).where(Asset.in_universe == True))).scalars().all())  # noqa: E712
        report: Dict[str, Any] = {"calls": calls, "pool": None}

        async def on(done, total):
            await _status(r, state="running", step="pool", done=done, total=total)
        try:
            report["pool"] = await test_pool(symbols, years, on)
        except Exception as exc:
            logger.warning("[quality] pool test failed", error=str(exc))
            report["pool_error"] = str(exc)[:200]
        report["finished_at"] = datetime.now(timezone.utc).isoformat()
        await r.set(REDIS_RESULT, json.dumps(report), ex=180 * 86400)
        await _status(r, state="done")
    except Exception as exc:
        logger.error("[quality] failed", error=str(exc))
        await _status(r, state="failed", error=str(exc)[:200])
    finally:
        await r.aclose()
