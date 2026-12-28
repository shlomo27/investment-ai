"""Which figures the committee reads have been worth reading?

For every month of seven years and every stock of the universe: the figures as
filed by that month, and the return over the next three months against the
average stock of the same month. No AI, and nothing it could remember.

Fixed before the first run: a figure "holds" only when the top third beat the
bottom third in both halves of the period and the 98% range, from redrawing
half-years, leaves out zero. Testing many figures, a looser bar would name
some by luck.

Each month has its own 900 most traded stocks, companies that later left the
market included. The first version took today's list, on the thought that this
flatters every group alike. It does not: a small, loss-making, wildly moving
company of 2020 is on today's list only if it did well, so exactly those looked
best. Burning cash "earned" 6% a quarter.
"""
from __future__ import annotations

import asyncio
import calendar
import json
import re
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import structlog

logger = structlog.get_logger()

REDIS_STATUS = "investment_ai:evidence_test:status"
REDIS_RESULT = "investment_ai:evidence_test:result:v2"
YEARS, AHEAD, MIN_STOCKS, UNIVERSE = 7, 3, 100, 900
FRAMES_URL = "https://data.sec.gov/api/xbrl/frames/us-gaap/Assets/USD/CY{year}Q4I.json"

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

#: Weak signs can add up. Every figure above is in one of these, the ones that
#: did badly alone included: choosing the winners after seeing them would only
#: describe the past. Within a group and between groups all count the same.
TOGETHER: List[Tuple[str, str, str, List[str]]] = [
    ("value", "מחיר זול (4 נתונים)", "Cheap (4 figures)", ["cheap_pe", "cheap_ps", "dcf", "fcf_yield"]),
    ("quality", "איכות (5 נתונים)", "Quality (5 figures)", ["profitable", "margin", "cash_backed", "fewer_shares", "low_debt"]),
    ("growing", "צמיחה (3 נתונים)", "Growth (3 figures)", ["growth", "speeding", "profit_growth"]),
    ("rising", "מגמה (2 נתונים)", "Trend (2 figures)", ["momentum", "trend"]),
    ("steady", "רוגע (נתון 1)", "Calm (1 figure)", ["calm"]),
]


def add_together(g: List[Dict[str, Any]]) -> None:
    """Each group's average rank within the month, and "all" of them."""
    ranks: Dict[str, Dict[int, float]] = {}
    for k in KEYS:
        have = [(r["x"][k], n) for n, r in enumerate(g) if k in r["x"]]
        if len(have) >= MIN_STOCKS:
            order = np.argsort(np.argsort([v for v, _ in have], kind="stable"), kind="stable")
            ranks[k] = {n: float(o) / (len(have) - 1) - 0.5 for (_, n), o in zip(have, order)}
    for n, r in enumerate(g):
        found = []
        for name, _, _, keys in TOGETHER:
            v = [ranks[k][n] for k in keys if n in ranks.get(k, {})]
            if len(v) * 2 >= len(keys):
                r["x"][name] = float(np.mean(v))
                found.append(r["x"][name])
        if len(found) >= 4:
            r["x"]["all"] = float(np.mean(found))


_NOT_NAME = {"inc", "incorporated", "corp", "corporation", "co", "company", "ltd", "limited", "plc", "the", "class", "a", "b", "c",
             "common", "stock", "shares", "share", "ordinary", "sa", "nv", "ag", "lp", "llc", "new", "de", "md", "american",
             "depositary", "of", "beneficial", "interest", "and", "par", "value"}


def plain_name(name: str) -> str:
    """"Twitter, Inc. Common Stock" and "TWITTER, INC." → "twitter"."""
    words = re.findall(r"[a-z0-9]+", name.lower().replace("'", "").replace("’", ""))
    return " ".join(w for w in words if w not in _NOT_NAME)


def match_names(filers: List[Tuple[int, str]]) -> Dict[str, int]:
    """Plain name → SEC number, only where the name belongs to one filer."""
    found: Dict[str, set] = {}
    for cik, name in filers:
        found.setdefault(plain_name(name), set()).add(cik)
    return {n: next(iter(c)) for n, c in found.items() if n and len(c) == 1}


def members_by_month(close: np.ndarray, money: np.ndarray, top: int = UNIVERSE) -> np.ndarray:
    """True where a stock (column) was among the most traded of a month (row),
    judged on that month and the two before, with a year of history."""
    out = np.zeros(close.shape, dtype=bool)
    for i in range(12, close.shape[0]):
        with np.errstate(all="ignore"):
            whole = np.isfinite(close[i - 12:i + 1]).all(axis=0) & (close[i] >= 1)
            m = np.where(whole, money[i - 2:i + 1].mean(axis=0), -1.0)
        best = np.argsort(-m, kind="stable")[:top]
        out[i, best[m[best] > 0]] = True
    return out


def followed(total: np.ndarray, i: int) -> Optional[float]:
    """Percent over the next months. A stock that left the market keeps its
    last price: nearly always it was bought at about that price. For the few
    that collapsed overnight this is too kind."""
    if i + AHEAD >= len(total):
        return None
    after = [x for x in total[i + 1:i + AHEAD + 1] if np.isfinite(x)]
    return float(np.clip(((after[-1] if after else total[i]) / total[i] - 1) * 100, -100, 200))


def month_end(m: str) -> date:
    y, n = int(m[:4]), int(m[5:7])
    return date(y, n, calendar.monthrange(y, n)[1])


def one_company(facts: dict, sector: Optional[str], months: List[str], raw: np.ndarray, split: np.ndarray,
                total: np.ndarray, member: Optional[np.ndarray] = None) -> Dict[int, Dict[str, Any]]:
    """{month index: {"group", "m": multiples, "x": figures, "rules": [...]}}.
    `raw` prices as they were, `split` adjusted for splits, `total` for all."""
    from app.agents.evidence import CLEAR, VIOLATED, apply_rules
    from app.services import peers
    from app.services.market_data import company_facts as cf
    from app.services.replay import filed_by

    out: Dict[int, Dict[str, Any]] = {}
    sector = sector or peers.sector_of(facts.get("sic"))
    factor = raw / split
    place = {m: i for i, m in enumerate(months)}
    last_seen: Optional[str] = None
    kept: Any = None
    filings = sorted({r["filed"][:10] for n in (facts.get("us-gaap") or {}).values() for u in (n.get("units") or {}).values()
                      for r in u if r.get("filed")})
    for i, m in enumerate(months):
        if i < 12 or not np.isfinite(raw[i]) or raw[i] < 1 or (member is not None and not member[i]):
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
    joint = [(k, he, en) for k, he, en, _ in TOGETHER] + [("all", "כל 15 הנתונים ביחד", "All 15 figures together")]
    held: Dict[str, List[Tuple[int, float]]] = {k: [] for k in KEYS + [j[0] for j in joint]}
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
        add_together(g)
        shares_dear += [r["m"]["dcf"] for r in g if r["m"].get("dcf")]
        g = [r for r in g if r.get("fwd") is not None]
        if len(g) < MIN_STOCKS:
            continue
        mean = float(np.mean([r["fwd"] for r in g]))
        for k in held:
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

    def summary(k: str, he: str, en: str) -> Dict[str, Any]:
        x = np.array([v for _, v in held[k]])
        when = [months[i] for i, _ in held[k]]
        half = len(x) // 2
        lo, hi = _range(x, when)
        early, late = (float(x[:half].mean()), float(x[half:].mean())) if half else (None, None)
        return {"key": k, "he": he, "en": en, "months": len(x), "avg": round(float(x.mean()), 2) if len(x) else None,
                    "low": lo, "high": hi, "early": round(early, 2) if half else None, "late": round(late, 2) if half else None,
                    "holds": bool(half and lo is not None and early * late > 0 and (lo > 0 or hi < 0))}

    ruled = []
    for name, v in sorted(rules.items()):
        x = np.array([a for _, a, _ in v])
        lo, hi = _range(x, [months[i] for i, *_ in v])
        ruled.append({"rule": name, "avg": round(float(x.mean()), 2), "low": lo, "high": hi, "months": len(x),
                      "stocks": round(float(np.mean([n for *_, n in v])))})
    return {"figures": [summary(*f) for f in FIGURES], "together": [summary(*j) for j in joint], "rules": ruled, "months": len({i for v in held.values() for i, _ in v}),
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
    from app.services.ranking_test import _monthly, listed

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
        this_month = now.strftime("%Y-%m")
        service = get_alpaca_service()

        async def monthly(client, symbols: List[str], kind: str, step: str) -> Dict[str, Dict[str, tuple]]:
            got: Dict[str, Dict[str, tuple]] = {}
            for i in range(0, len(symbols), 200):
                for s, bars in (await _monthly(client, symbols[i:i + 200], start, end, kind)).items():
                    got[s] = {b["t"][:7]: (float(b["c"]), float(b["v"]) * float(b.get("vw") or b["c"]))
                              for b in bars if b["t"][:7] < this_month}
                await status(state="running", step=step, done=min(i + 200, len(symbols)), total=len(symbols))
                await asyncio.sleep(0.4)
            return got

        async with httpx.AsyncClient(timeout=90, headers=service._headers()) as client:
            names = await listed(client, service._trade_base())
            every = await monthly(client, sorted(names), "all", "prices")
            months = sorted({m for x in every.values() for m in x})
            if len(months) < 36:
                raise RuntimeError("not enough price history")
            symbols = [s for s in every if len(every[s]) >= 13]
            total = np.array([[every[s].get(m, (np.nan, np.nan))[0] for s in symbols] for m in months])
            money = np.array([[every[s].get(m, (np.nan, np.nan))[1] for s in symbols] for m in months])
            member = members_by_month(total, money)
            chosen = [j for j in range(len(symbols)) if member[:, j].any()]
            del every, money
            picked = [symbols[j] for j in chosen]
            raw = await monthly(client, picked, "raw", "prices")
            split = await monthly(client, picked, "split", "prices")

        rows: Dict[int, List[Dict[str, Any]]] = {}
        loop, used, streak = asyncio.get_running_loop(), 0, 0
        gone = found_gone = 0
        covered = np.zeros(2)
        async with cf.client() as client:
            filers: List[Tuple[int, str]] = []
            for year in range(now.year - YEARS - 1, now.year):
                body = await cf._get(client, FRAMES_URL.format(year=year))
                if body:
                    filers += [(int(x["cik"]), x["entityName"]) for x in json.loads(body).get("data") or []]
            by_name = match_names(list(set(filers)))
            for n, j in enumerate(chosen):
                symbol = symbols[j]
                name, trading = names[symbol]
                if n % 10 == 0:
                    await status(state="running", step="filings", done=n, total=len(chosen))
                gone += not trading
                covered[1] += member[:, j].sum()
                try:
                    # A ticker that left may belong to someone else today.
                    cik = await cf._cik(client, symbol) if trading else None
                    cik = cik or by_name.get(plain_name(name))
                    facts = await cf.download(client, cik) if cik else {}
                    streak = 0
                except Exception as exc:
                    streak += 1
                    if streak >= 10:
                        raise RuntimeError(f"the SEC is not answering: {exc}")
                    await asyncio.sleep(2)
                    continue
                if not facts:
                    continue
                r_, s_ = (np.array([x.get(symbol, {}).get(m, (np.nan,))[0] for m in months]) for x in (raw, split))
                try:
                    found = await loop.run_in_executor(None, one_company, facts, stocks.get(symbol.replace(".", "-")), months, r_, s_,
                                                       total[:, j], member[:, j])
                except Exception as exc:
                    logger.warning("[evidence test] skipped", symbol=symbol, error=str(exc))
                    continue
                used += bool(found)
                found_gone += bool(found) and not trading
                covered[0] += len(found)
                for i, row in found.items():
                    row["fwd"] = followed(total[:, j], i)
                    rows.setdefault(i, []).append(row)
                del facts
                await asyncio.sleep(0.15)  # the SEC allows ten requests a second
        report = await loop.run_in_executor(None, read, rows, months)
        await peers.save(report.pop("usual"))
        report.update(stocks=used, left=gone, left_found=found_gone,
                      covered_pct=round(float(covered[0] / covered[1]) * 100) if covered[1] else None, finished_at=datetime.now(timezone.utc).isoformat())
        await r.set(REDIS_RESULT, json.dumps(report), ex=365 * 86400)
        await status(state="done")
    except Exception as exc:
        logger.error("[evidence test] failed", error=str(exc))
        await status(state="failed", error=str(exc)[:200])
    finally:
        await r.aclose()
