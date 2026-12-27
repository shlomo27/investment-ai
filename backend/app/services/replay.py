"""The committee on past days: would its analyses have beaten the market?

A model asked about a day it was trained on may remember what followed, and no
instruction makes it forget. So only days after its training data ended are
used, and it is given only what was public on the day: prices to that close,
statements filed by then, that week's headlines.

Not the same as a live analysis. Analysts' price targets of the past are not
available, and neither are social sentiment, insider trades and the economy
panel. So what is tested is the score and whether both would buy, not the
publishing rules that need a consensus.

Half the days are for learning. The other half is an exam, whose stocks are not
listed one by one: a rule improved on the days it is then tested on only looks
better.
"""
from __future__ import annotations

import asyncio
import json
import random
from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Dict, List, Optional

import numpy as np
import structlog

from app.services.quality_tests import Series

logger = structlog.get_logger()

#: Last day of each model's training data, from its maker's documentation.
TRAINED_TO = {"claude-sonnet-4-6": date(2026, 1, 31)}
DAYS = {"learn": [date(2026, m, 17) for m in (2, 4, 6, 8, 10)],
        "exam": [date(2026, m, 17) for m in (3, 5, 7, 9, 11)]}
AHEAD = (30, 60)
MAX_RUN = 100
AT_ONCE = 3
REDIS_STATUS = "investment_ai:replay:status"


def days(part: str) -> List[date]:
    from app.core.config import settings
    known = TRAINED_TO.get(settings.CLAUDE_MODEL)
    return [d for d in DAYS[part] if known and d > known]


# ── what was known on the day ────────────────────────────────────────────────

def filed_by(facts: dict, day: date) -> dict:
    """The figures as they stood: nothing filed or restated later."""
    last = day.isoformat()
    tags = {}
    for tag, node in (facts.get("us-gaap") or {}).items():
        units = {u: kept for u, rows in (node.get("units") or {}).items()
                 if (kept := [r for r in rows if r.get("filed") and r["filed"][:10] <= last])}
        if units:
            tags[tag] = {**node, "units": units}
    return {**facts, "us-gaap": tags}


def _beta(own: np.ndarray, market: np.ndarray) -> Optional[float]:
    n = min(len(own), len(market), 253)
    if n < 120:
        return None
    a, b = np.diff(np.log(own[-n:])), np.diff(np.log(market[-n:]))
    return round(float(np.cov(a, b)[0, 1] / np.var(b, ddof=1)), 2)


def state_on(symbol: str, exchange: str, sector: Optional[str], day: date, bars: Dict[str, Series],
             etf: Optional[str], facts: dict, news: List[dict], usual: Optional[dict] = None) -> Dict[str, Any]:
    """The analysts' input as it would have been after the close of `day`."""
    from app.agents.data_fetcher.agent import DataFetcherAgent
    from app.agents.evidence import apply_rules, completeness, price_stats, relative_strength
    from app.services.market_data import company_facts as cf

    def upto(s: Optional[Series]) -> int:
        return int(np.searchsorted(s.dates, day.isoformat(), side="right")) if s is not None else 0

    own, spy, peers = bars[symbol], bars["SPY"], bars.get(etf or "")
    n, m, k = upto(own), upto(spy), upto(peers)
    closes = own.c[:n]
    known = filed_by(facts, day)
    f = cf.summarise(known, day) if known.get("us-gaap") else None
    p: Dict[str, Any] = {"price": round(float(closes[-1]), 2), "previous_close": round(float(closes[-2]), 2),
                         "volume": float(own.v[n - 1]), "avg_volume_30d": float(own.v[max(0, n - 30):n].mean()),
                         "fifty_two_week_high": round(float(closes[-252:].max()), 2),
                         "fifty_two_week_low": round(float(closes[-252:].min()), 2),
                         "beta": _beta(closes, spy.c[:m]), "sector": sector, "currency": "USD", "country": "US",
                         "earnings_data": {}}
    if f:
        shares = cf.share_counts(known)
        equity = cf._first(known, ("StockholdersEquity",), date.fromisoformat(f["as_of"]))
        cap = p["price"] * shares[max(shares)] if shares else None
        profit, sales = f.get("net_income_ttm"), f.get("revenue_ttm")
        ratio = lambda a, b: round(a / b, 4) if a is not None and b and b > 0 else None  # noqa: E731
        growth = (f.get("quarters") or [{}])[-1].get("revenue_yoy_pct")
        p.update(market_cap=cap, pe_ratio=ratio(cap, profit), price_to_book=ratio(cap, equity), price_to_sales=ratio(cap, sales),
                 profit_margin=ratio(profit, sales), roe=ratio(profit, equity), free_cash_flow=f.get("fcf_ttm"),
                 dividend_yield=ratio(f.get("dividends_ttm"), cap), revenue_growth=growth / 100 if growth is not None else None,
                 debt_to_equity=ratio(f["debt"] * 100, equity) if f.get("debt") is not None else None)
    seen = {**p, "price_stats": price_stats(closes.tolist()), "company_facts": f, "news_items": news}
    evidence = {"price_stats": seen["price_stats"], "company_facts": f, "rules": apply_rules(seen),
                "relative_strength": relative_strength(closes.tolist(), spy.c[:m].tolist(),
                                                       peers.c[:k].tolist() if peers is not None else [], etf),
                "completeness": completeness(seen), "peers": usual}
    out = DataFetcherAgent._state(symbol, exchange, p, {"score": 0, "mentions": 0}, news, None, None, None, [], evidence)
    out["fetch_timestamp"] = day.isoformat()
    return out


def followed(s: Series, day: date, ahead: int, today: date) -> Optional[float]:
    """Percent from the next session's open to the close `ahead` days later."""
    i = int(np.searchsorted(s.dates, day.isoformat(), side="right"))
    if i >= len(s.dates) or not s.o[i]:
        return None
    due = date.fromisoformat(str(s.dates[i])) + timedelta(days=ahead)
    if due >= today:
        return None
    j = int(np.searchsorted(s.dates, due.isoformat(), side="right")) - 1
    return round(float(s.c[j] / s.o[i] - 1) * 100, 2)


# ── running it ───────────────────────────────────────────────────────────────

async def one(symbol: str, exchange: str, sector: Optional[str], day: date, version: str) -> Dict[str, Any]:
    """{"down": reason} when a provider failed, else the row to keep."""
    from app.agents.evidence import MIN_COMPLETENESS
    from app.agents.fundamental.agent import get_fundamental_agent
    from app.agents.news.agent import get_news_agent
    from app.agents.senior.agent import get_senior_agent
    from app.agents.technical.shadow_indicators import SECTOR_ETF
    from app.agents.time_context import REPLAY_NOW
    from app.services.market_data import company_facts as cf
    from app.services.market_data.alpaca_service import get_alpaca_service
    from app.services.market_data.finnhub_service import get_finnhub_service
    from app.services.market_data.news_service import NewsService, names_company
    from app.workers.cost_guard import is_engine_down_result, record_analysis_cost

    today = datetime.now(timezone.utc).date()
    row: Dict[str, Any] = {"version": version, "as_of": day, "symbol": symbol, "analysed": False, "score": None,
                           "positive": False, "detail": {}}

    def skip(why: str) -> Dict[str, Any]:
        row["detail"] = {"skipped": why}
        return row

    etf = SECTOR_ETF.get(sector or "")
    span = (today - day).days + 420
    names = list(dict.fromkeys([symbol, "SPY"] + ([etf] if etf else [])))
    alpaca = get_alpaca_service()
    got, raw = await asyncio.gather(alpaca.get_bars_multi(names, days=span),
                                    alpaca.get_bars_multi([symbol], days=span, adjustment="raw"))
    if not got.get("SPY"):
        return {"down": "prices"}
    bars = {s: Series(b) for s, b in got.items() if b}
    if symbol not in bars or int(np.searchsorted(bars[symbol].dates, day.isoformat(), side="right")) < 253:
        return skip("no price history")
    # A split changes prices and share counts at different times.
    if len(raw.get(symbol) or []) != len(got[symbol]) or any(
            abs(a["close"] / b["close"] - 1) > 0.01 for a, b in zip(raw[symbol], got[symbol])):
        return skip("split")

    async with cf.client() as c:
        cik = await cf._cik(c, symbol)
        facts = await cf.download(c, cik) if cik else {}
    now = datetime.combine(day, time(23, 0), tzinfo=timezone.utc)
    name = await NewsService._company_name(symbol)
    news = await get_finnhub_service().get_news(symbol, 7, until=now)
    news = [n for n in news if (n.get("published_at") or "")[:10] <= day.isoformat()]
    news.sort(key=lambda n: (names_company(n["title"], symbol, name), n["published_at"]), reverse=True)
    from app.services import peers
    usual = await peers.on(day, peers.group_of(sector, facts.get("sic")))
    data = await asyncio.get_running_loop().run_in_executor(
        None, state_on, symbol, exchange, sector, day, bars, etf, facts, news, usual)
    if data["completeness"]["pct"] < MIN_COMPLETENESS:
        return skip("missing: " + ", ".join(data["completeness"]["missing"]))

    row["detail"] = {"price": data["price"], "price_stats": data["price_stats"],
                     "after": {str(a): followed(bars[symbol], day, a, today) for a in AHEAD},
                     "market": {str(a): followed(bars["SPY"], day, a, today) for a in AHEAD}}
    broken = [f"{x['rule']} ({x['detail']})" for x in data["rules"] if x["status"] == "VIOLATED"]
    if broken:  # a fixed rule decided: free, and kept to see whether the rules help
        row["detail"].update(excluded=broken, skipped="rule")
        return row

    token = REPLAY_NOW.set(now)
    try:
        digest = await get_news_agent().analyze(data)
        analyst = await get_fundamental_agent().analyze(data, news_analysis=digest)
        chair = await get_senior_agent().review(data, analyst, news_analysis=digest)
    finally:
        REPLAY_NOW.reset(token)
    if is_engine_down_result({"fundamental_analysis": analyst, "senior_decision": chair}):
        return {"down": "ai"}
    await record_analysis_cost()

    buys = ("BUY", "STRONG_BUY")
    why = chair.get("own_reasoning") or chair.get("rejection_reasoning") or ""
    row.update(analysed=True, score=float(chair.get("decision_confidence") or 0),
               positive=analyst.get("recommendation_type") in buys and chair.get("own_view") in buys)
    row["detail"] |= {
        "analyst": analyst.get("recommendation_type"), "chair": chair.get("own_view"), "profile": analyst.get("entry_profile"),
        "parts": chair.get("confidence_breakdown"), "excluded": analyst.get("hard_exclusions_triggered"),
        "supported": analyst.get("supported_value"), "headlines": len(news),
        "completeness": data["completeness"], "why": why, "thesis": analyst.get("thesis"),
        "against": chair.get("strongest_argument_against")}
    return row


def deal(symbols: List[str], part: str) -> Dict[date, List[str]]:
    """Which stocks each day gets, in a fixed random order: a new version of
    the committee is tried on the same stocks and days as the one before."""
    order = sorted(symbols)
    random.Random("replay-1").shuffle(order)
    slots = DAYS["learn"] + DAYS["exam"]
    return {d: order[slots.index(d)::len(slots)] for d in days(part)}


async def run(count: int, part: str = "learn") -> None:
    """Analyse `count` more stocks, spread over the days. In the background."""
    import redis.asyncio as aioredis
    from sqlalchemy import select
    from app.core.config import settings
    from app.core.database import AsyncSessionLocal
    from app.db.models.asset import Asset
    from app.db.models.experiment import ReplayPick
    from app.services.experiment import version as current

    r = aioredis.from_url(settings.REDIS_URL)

    async def status(**f: Any) -> None:
        await r.set(REDIS_STATUS, json.dumps({**f, "at": datetime.now(timezone.utc).isoformat()}), ex=7 * 86400)

    done = failures = 0
    try:
        await status(state="running", done=0, total=count)
        version = current()
        async with AsyncSessionLocal() as db:
            stocks = {s: (x.value, sec) for s, x, sec in (await db.execute(
                select(Asset.symbol, Asset.exchange, Asset.sector).where(Asset.in_universe == True))).all()  # noqa: E712
                if not s.endswith(".TA")}
            seen = (await db.execute(select(ReplayPick.as_of, ReplayPick.symbol, ReplayPick.analysed)
                                     .where(ReplayPick.version == version))).all()
        # Order fixed by the stock list: a stock added later moves few others.
        waiting = {d: [s for s in names if (d, s) not in {(a, b) for a, b, _ in seen}]
                   for d, names in deal(list(stocks), part).items()}
        have = {d: sum(1 for a, _, ok in seen if a == d and ok) for d in waiting}
        lock = asyncio.Lock()

        async def worker() -> None:
            nonlocal done, failures
            while True:
                async with lock:
                    open_days = [d for d in waiting if waiting[d]]
                    if sum(started.values()) + done >= count or failures >= 3 or not open_days:
                        return
                    d = min(open_days, key=lambda x: (have[x] + started[x], x))
                    symbol = waiting[d].pop(0)
                    started[d] += 1
                try:
                    row = await one(symbol, *stocks[symbol], d, version)
                except Exception as exc:
                    logger.warning("[replay] failed", symbol=symbol, error=str(exc))
                    row = {"down": str(exc)[:120]}
                async with lock:
                    started[d] -= 1
                    if "down" in row:
                        failures += 1
                        reasons.append(row["down"])
                        continue
                    async with AsyncSessionLocal() as db:
                        db.add(ReplayPick(**row))
                        await db.commit()
                    if row["analysed"]:
                        failures = 0
                        done += 1
                        have[d] += 1
                    await status(state="running", done=done, total=count)

        started = {d: 0 for d in waiting}
        reasons: List[str] = []
        await asyncio.gather(*(worker() for _ in range(AT_ONCE)))
        if failures >= 3:
            await status(state="failed", done=done, total=count, error="; ".join(dict.fromkeys(reasons))[:200])
        else:
            await status(state="done", done=done, total=count)
    except Exception as exc:
        logger.error("[replay] stopped", error=str(exc))
        await status(state="failed", done=done, total=count, error=str(exc)[:200])
    finally:
        await r.aclose()


# ── reading it ───────────────────────────────────────────────────────────────

def measure(rows: List[Dict[str, Any]], ahead: int) -> Dict[str, Any]:
    """`rows`: as_of, score, positive, x (against the market). High scores
    against low within each day, with a range from redrawing the stocks."""
    rows = [r for r in rows if r["x"] is not None]
    out: Dict[str, Any] = {"n": len(rows), "all": None, "positive": None, "rest": None, "positives": 0,
                           "gap": None, "low": None, "high": None}
    if not rows:
        return out
    mean = lambda v: round(float(np.mean(v)), 2) if len(v) else None  # noqa: E731
    pos, rest = [r["x"] for r in rows if r["positive"]], [r["x"] for r in rows if not r["positive"]]
    out.update(all=mean([r["x"] for r in rows]), positive=mean(pos), rest=mean(rest), positives=len(pos))
    groups = []
    for d in sorted({r["as_of"] for r in rows}):
        g = [r for r in rows if r["as_of"] == d]
        if len(g) >= 6 and len({r["score"] for r in g}) > 1:
            groups.append((np.array([r["score"] for r in g]), np.array([r["x"] for r in g])))
    if len(groups) >= 3:
        rng = np.random.default_rng(5)

        def gap(pairs) -> float:
            found = []
            for s, x in pairs:
                o = np.argsort(s, kind="stable")
                k = len(s) // 3
                found.append(x[o[-k:]].mean() - x[o[:k]].mean())
            return float(np.mean(found))
        draws = [gap([(s[i], x[i]) for s, x in groups for i in [rng.integers(0, len(s), len(s))]]) for _ in range(2000)]
        lo, hi = np.percentile(draws, [5, 95])
        out.update(gap=round(gap(groups), 2), low=round(float(lo), 2), high=round(float(hi), 2))
    return out


async def report(db) -> Dict[str, Any]:
    from sqlalchemy import select
    from app.core.config import settings
    from app.db.models.experiment import ReplayPick
    from app.services.experiment import version as current
    each, now = settings.EST_COST_PER_FULL_ANALYSIS_USD, current()
    rows = (await db.execute(select(ReplayPick).order_by(ReplayPick.id))).scalars().all()
    versions = list(dict.fromkeys(r.version for r in rows))
    learn = set(DAYS["learn"])

    def flat(r) -> Dict[str, Any]:
        d = r.detail or {}
        after, market = d.get("after") or {}, d.get("market") or {}
        return {"id": r.id, "as_of": r.as_of, "symbol": r.symbol, "score": r.score, "positive": r.positive,
                "analyst": d.get("analyst"), "chair": d.get("chair"), "excluded": d.get("excluded") or [],
                "after": after.get("30"), "market": market.get("30"),
                "x30": after["30"] - market["30"] if None not in (after.get("30"), market.get("30")) else None,
                "x60": after["60"] - market["60"] if None not in (after.get("60"), market.get("60")) else None}

    out: Dict[str, Any] = {"cost_each_usd": each, "ready": bool(days("learn")), "model": settings.CLAUDE_MODEL,
                           "current": now, "versions": [], "rows": [], "skipped": 0}
    for v in versions:
        mine = [r for r in rows if r.version == v]
        done = [(r, flat(r)) for r in mine if r.analysed]
        entry: Dict[str, Any] = {"version": v, "current": v == now}
        for part in ("learn", "exam"):
            g = [f for r, f in done if (r.as_of in learn) == (part == "learn") and not f["excluded"]]
            entry[part] = {str(a): measure([{**f, "x": f[f"x{a}"]} for f in g], a) for a in AHEAD} | {"analysed": len(g)}
        ruled = [f for r, f in ((r, flat(r)) for r in mine) if f["excluded"] and r.as_of in learn]
        entry["excluded"] = {str(a): measure([{**f, "x": f[f"x{a}"]} for f in ruled], a) for a in AHEAD} | {"analysed": len(ruled)}
        out["versions"].append(entry)
        if v == (now if now in versions else versions[-1]):
            out["rows"] = [f | {"as_of": f["as_of"].isoformat()} for f in map(flat, mine)
                           if f["as_of"] in learn and (f["score"] is not None or f["excluded"])]
            out["skipped"] = sum(not r.analysed and not (r.detail or {}).get("excluded") for r in mine)
    return out
