"""Which figures the committee reads have been worth reading?

For every month of seven years and every stock of the universe: the figures as
filed by that month, and the return over the next three months against the
average stock of the same month. No AI, and nothing it could remember.

Fixed before the first run: a figure "holds" only when the top third beat the
bottom third in both halves of the period and the 98% range, from redrawing
half-years, leaves out zero. Testing many figures, a looser bar would name
some by luck.

Not perfect: the stocks are today's universe, so companies that failed or were
bought are missing. That flatters every group alike more than it favours one,
but a figure that warns of failure looks weaker here than it is.
"""
from __future__ import annotations

import asyncio
import calendar
import json
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import structlog

logger = structlog.get_logger()

REDIS_STATUS = "investment_ai:evidence_test:status"
REDIS_RESULT = "investment_ai:evidence_test:result"
YEARS, AHEAD, MIN_STOCKS = 7, 3, 100

#: key, Hebrew, English. Higher is supposed to be better.
FIGURES: List[Tuple[str, str, str]] = [
    ("cheap_pe", "זולה מול הקבוצה שלה (מכפיל רווח)", "Cheap against its group (P/E)"),
    ("cheap_ps", "זולה מול הקבוצה שלה (מכפיל הכנסות)", "Cheap against its group (P/S)"),
    ("dcf", "זולה לפי מודל תזרים המזומנים", "Cheap by the cash-flow model"),
    ("fcf_yield", "תזרים מזומנים גבוה ביחס למחיר", "High free cash flow for the price"),
    ("growth", "צמיחה בהכנסות", "Revenue growth"),
    ("speeding", "הצמיחה מאיצה", "Growth is speeding up"),
    ("profit_growth", "הרווח גדל", "Net income is growing"),
    ("profitable", "רווחיות גבוהה (רווח גולמי לנכסים)", "Profitable (gross profit / assets)"),
    ("margin", "שולי רווח גבוהים", "High net margin"),
    ("cash_backed", "הרווח מגובה במזומן", "Earnings backed by cash"),
    ("fewer_shares", "מספר המניות יורד", "Fewer shares"),
    ("low_debt", "חוב נמוך", "Low debt"),
    ("momentum", "עלתה בשנה, בלי החודש האחרון", "Up over a year, skipping the last month"),
    ("trend", "מעל הממוצע של 10 חודשים", "Above its 10-month average"),
    ("calm", "מניה רגועה", "Calm stock"),
]
KEYS = [k for k, *_ in FIGURES]


def month_end(m: str) -> date:
    y, n = int(m[:4]), int(m[5:7])
    return date(y, n, calendar.monthrange(y, n)[1])


def one_company(facts: dict, sector: Optional[str], months: List[str], raw: np.ndarray, split: np.ndarray,
                total: np.ndarray) -> Dict[int, Dict[str, Any]]:
    """{month index: {"group", "m": multiples, "x": figures, "rules": [...]}}.
    `raw` prices as they were, `split` adjusted for splits, `total` for all."""
    from app.agents.evidence import CLEAR, VIOLATED, apply_rules
    from app.services import peers
    from app.services.market_data import company_facts as cf
    from app.services.replay import filed_by

    out: Dict[int, Dict[str, Any]] = {}
    factor = raw / split
    place = {m: i for i, m in enumerate(months)}
    last_seen: Optional[str] = None
    kept: Any = None
    filings = sorted({r["filed"][:10] for n in (facts.get("us-gaap") or {}).values() for u in (n.get("units") or {}).values()
                      for r in u if r.get("filed")})
    for i, m in enumerate(months):
        if i < 12 or not np.isfinite(raw[i]) or raw[i] < 1:
            continue
        day = month_end(m)
        known_to = next((f for f in reversed(filings) if f <= day.isoformat()), None)
        if known_to is None:
            continue
        if known_to != last_seen:
            known = filed_by(facts, day)
            f = cf.summarise(known, day)
            shares = cf.share_counts(known) if f else {}
            equity = cf._first(known, ("StockholdersEquity",), date.fromisoformat(f["as_of"])) if f else None
            last_seen, kept = known_to, (f, shares, equity)
        f, shares, equity = kept
        # A statement goes stale between filings too.
        if not f or not shares or (day - date.fromisoformat(f["as_of"])).days > 200:
            continue
        counted = max(shares)
        j = place.get(counted.strftime("%Y-%m"))
        if j is None or not np.isfinite(factor[j]) or not np.isfinite(factor[i]):
            continue
        cap = float(raw[i] * shares[counted] * factor[j] / factor[i])   # shares counted before a later split
        growth = [q.get("revenue_yoy_pct") for q in f.get("quarters") or []]
        ni = [q.get("net_income") for q in f.get("quarters") or []][-8:]
        x: Dict[str, Optional[float]] = {
            "growth": growth[-1] if growth else None,
            "speeding": growth[-1] - growth[-3] if len(growth) >= 3 and None not in (growth[-1], growth[-3]) else None,
            "profit_growth": (sum(ni[4:]) - sum(ni[:4])) / cap if len(ni) == 8 and None not in ni else None,
            "profitable": f.get("gross_profit_to_assets_pct"),
            "margin": f["net_income_ttm"] / f["revenue_ttm"] if f.get("net_income_ttm") is not None and (f.get("revenue_ttm") or 0) > 0 else None,
            "cash_backed": -f["accruals_to_assets_pct"] if f.get("accruals_to_assets_pct") is not None else None,
            "fewer_shares": -f["share_count_change_pct"] if f.get("share_count_change_pct") is not None else None,
            "fcf_yield": f["fcf_ttm"] / cap if f.get("fcf_ttm") is not None else None,
            "low_debt": -f["net_debt_to_ebitda"] if f.get("net_debt_to_ebitda") is not None else None,
        }
        c = total[:i + 1]
        if np.isfinite(c[i - 12:]).all():
            moves = c[i - 11:] / c[i - 12:-1] - 1
            x.update(momentum=c[i - 1] / c[i - 12] - 1, trend=c[i] / c[i - 9:].mean() - 1, calm=-float(np.std(moves)))
        rules = {r["rule"]: r["status"] == VIOLATED for r in apply_rules({"company_facts": f, "market_cap": cap, "sector": sector})
                 if r["status"] in (VIOLATED, CLEAR)}
        out[i] = {"group": peers.group_of(sector, facts.get("sic")), "m": peers.measures(f, cap, equity, None),
                  "x": {k: float(v) for k, v in x.items() if v is not None and np.isfinite(v)}, "rules": rules}
    return out


def _range(values: np.ndarray, months: List[str], tail: float = 1.0) -> Tuple[Optional[float], Optional[float]]:
    """From redrawing half-years: three-month returns of neighbouring months
    share most of their prices, and counting them apart narrows the range."""
    if len(values) < 24:
        return None, None
    blocks = np.array([f"{m[:4]}-{int(m[5:7]) > 6}" for m in months])
    names = np.unique(blocks)
    parts = [values[blocks == b] for b in names]
    rng = np.random.default_rng(3)
    draws = [np.concatenate([parts[k] for k in rng.integers(0, len(parts), len(parts))]).mean() for _ in range(3000)]
    lo, hi = np.percentile(draws, [tail, 100 - tail])
    return round(float(lo), 2), round(float(hi), 2)


def read(rows: Dict[int, List[Dict[str, Any]]], months: List[str]) -> Dict[str, Any]:
    """`rows[i]`: the stocks of month i with "fwd", the percent that followed."""
    from app.services import peers
    held: Dict[str, List[Tuple[int, float]]] = {k: [] for k in KEYS}
    rules: Dict[str, List[Tuple[int, float, int]]] = {}
    usual: Dict[str, Dict[str, Dict[str, float]]] = {}
    shares_dear: List[float] = []
    for i, g in sorted(rows.items()):
        if len(g) < MIN_STOCKS:
            continue
        med = peers.medians((r["group"], r["m"]) for r in g)
        usual[months[i]] = med
        for r in g:
            own, everyone = med.get(r["group"]) or {}, med["all"]
            for key, name in (("cheap_pe", "pe"), ("cheap_ps", "ps")):
                # A property trust by its funds from operations.
                name = "ffo" if r["group"] == "real estate" and name == "pe" else name
                fair = own.get(name) or everyone.get(name)
                if fair and r["m"].get(name):
                    r["x"][key] = float(np.log(fair / r["m"][name]))
            if r["m"].get("dcf"):
                r["x"]["dcf"] = r["m"]["dcf"]
        shares_dear += [r["m"]["dcf"] for r in g if r["m"].get("dcf")]
        g = [r for r in g if r.get("fwd") is not None]
        if len(g) < MIN_STOCKS:
            continue
        mean = float(np.mean([r["fwd"] for r in g]))
        for k in KEYS:
            v = [(r["x"][k], r["fwd"]) for r in g if k in r["x"]]
            if len(v) < MIN_STOCKS:
                continue
            a = np.array(v)
            o = np.argsort(a[:, 0], kind="stable")
            t = len(o) // 3
            held[k].append((i, float(a[o[-t:], 1].mean() - a[o[:t], 1].mean())))
        for name in {n for r in g for n in r["rules"]}:
            hit = [r["fwd"] for r in g if r["rules"].get(name)]
            if hit:
                rules.setdefault(name, []).append((i, float(np.mean(hit)) - mean, len(hit)))

    out: List[Dict[str, Any]] = []
    for k, he, en in FIGURES:
        x = np.array([v for _, v in held[k]])
        when = [months[i] for i, _ in held[k]]
        half = len(x) // 2
        lo, hi = _range(x, when)
        early, late = (float(x[:half].mean()), float(x[half:].mean())) if half else (None, None)
        out.append({"key": k, "he": he, "en": en, "months": len(x), "avg": round(float(x.mean()), 2) if len(x) else None,
                    "low": lo, "high": hi, "early": round(early, 2) if half else None, "late": round(late, 2) if half else None,
                    "holds": bool(half and lo is not None and early * late > 0 and (lo > 0 or hi < 0))})
    ruled = []
    for name, v in sorted(rules.items()):
        x = np.array([a for _, a, _ in v])
        lo, hi = _range(x, [months[i] for i, *_ in v])
        ruled.append({"rule": name, "avg": round(float(x.mean()), 2), "low": lo, "high": hi, "months": len(x),
                      "stocks": round(float(np.mean([n for *_, n in v])))})
    return {"figures": out, "rules": ruled, "months": len({i for v in held.values() for i, _ in v}),
            "from": min(usual) if usual else None, "to": max(usual) if usual else None,
            "dear_pct": round(float(np.mean(np.array(shares_dear) < 1)) * 100) if shares_dear else None, "usual": usual}


async def run() -> None:
    import httpx
    import redis.asyncio as aioredis
    from sqlalchemy import select
    from app.core.config import settings
    from app.core.database import AsyncSessionLocal
    from app.db.models.asset import Asset
    from app.services import peers
    from app.services.market_data import company_facts as cf
    from app.services.market_data.alpaca_service import get_alpaca_service
    from app.services.ranking_test import _monthly

    r = aioredis.from_url(settings.REDIS_URL)

    async def status(**f: Any) -> None:
        await r.set(REDIS_STATUS, json.dumps({**f, "at": datetime.now(timezone.utc).isoformat()}), ex=7 * 86400)

    try:
        await status(state="running", done=0, total=0)
        async with AsyncSessionLocal() as db:
            stocks = {s: sec for s, sec in (await db.execute(select(Asset.symbol, Asset.sector).where(
                Asset.in_universe == True))).all() if not s.endswith(".TA")}  # noqa: E712
        now = datetime.now(timezone.utc)
        start, end = (now - timedelta(days=YEARS * 365 + 400)).strftime("%Y-%m-01"), (now - timedelta(days=1)).strftime("%Y-%m-%d")
        names = {s.replace("-", "."): s for s in stocks}
        series: Dict[str, Dict[str, Dict[str, float]]] = {}
        async with httpx.AsyncClient(timeout=90, headers=get_alpaca_service()._headers()) as client:
            for kind in ("raw", "split", "all"):
                got: Dict[str, Dict[str, float]] = {}
                for i in range(0, len(names), 200):
                    part = await _monthly(client, list(names)[i:i + 200], start, end, kind)
                    got.update({names[s]: {b["t"][:7]: float(b["c"]) for b in bars} for s, bars in part.items() if s in names})
                    await asyncio.sleep(0.4)
                series[kind] = got
        this_month = now.strftime("%Y-%m")
        months = sorted({m for x in series["raw"].values() for m in x if m < this_month})
        if len(months) < 36:
            raise RuntimeError("not enough price history")
        rows: Dict[int, List[Dict[str, Any]]] = {}
        loop, used, streak = asyncio.get_running_loop(), 0, 0
        order = [s for s in sorted(stocks) if all(s in series[k] for k in series)]
        async with cf.client() as client:
            for n, symbol in enumerate(order):
                if n % 10 == 0:
                    await status(state="running", done=n, total=len(order))
                try:
                    facts = await cf.fetch(client, r, symbol)
                    streak = 0
                except Exception as exc:
                    streak += 1
                    if streak >= 10:
                        raise RuntimeError(f"the SEC is not answering: {exc}")
                    await asyncio.sleep(2)
                    continue
                if not facts:
                    continue
                raw, split, total = (np.array([series[k][symbol].get(m, np.nan) for m in months]) for k in ("raw", "split", "all"))
                try:
                    found = await loop.run_in_executor(None, one_company, facts, stocks[symbol], months, raw, split, total)
                except Exception as exc:
                    logger.warning("[evidence test] skipped", symbol=symbol, error=str(exc))
                    continue
                used += bool(found)
                for i, row in found.items():
                    after = total[i + AHEAD] / total[i] - 1 if i + AHEAD < len(months) else np.nan
                    row["fwd"] = float(after) * 100 if np.isfinite(after) else None
                    rows.setdefault(i, []).append(row)
                del facts
                await asyncio.sleep(0.15)  # the SEC allows ten requests a second
        report = await loop.run_in_executor(None, read, rows, months)
        await peers.save(report.pop("usual"))
        report.update(stocks=used, finished_at=datetime.now(timezone.utc).isoformat())
        await r.set(REDIS_RESULT, json.dumps(report), ex=365 * 86400)
        await status(state="done")
    except Exception as exc:
        logger.error("[evidence test] failed", error=str(exc))
        await status(state="failed", error=str(exc)[:200])
    finally:
        await r.aclose()
