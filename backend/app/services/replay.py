"""The system on past days: would its purchases have beaten the market?

On each day it does what the live system does. It ranks the stocks that were in
the S&P 500 and 400 on that day, takes the hundred best, rules out what the
figures rule out, and lets the committee decide on the rest. Each purchase is
then held against the S&P 500 bought on the same morning.

A model asked about a day it was trained on may remember what followed, and no
instruction makes it forget. So only days after its training data ended are
used, and everything it reads is as it was known then: prices to that close,
statements filed by then, that week's headlines, the analysts' targets of the
four months before. Rebuilt for today those targets came within 3% of the
published average. Insider trades, social sentiment, past earnings surprises
and the economy panel are not available for the past.

The first steps are free and show what the choice of stocks is worth before
anyone pays the committee. Half the days are for learning. The other half is an
exam, to be opened once: a rule improved on the days it is then tested on only
looks better.
"""
from __future__ import annotations

import asyncio
import json
import random
from copy import copy
from datetime import date, datetime, time, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import structlog

from app.services.quality_tests import Series

logger = structlog.get_logger()

#: Last day of each model's training data, from its maker's documentation.
TRAINED_TO = {"claude-sonnet-4-6": date(2026, 1, 31)}
DAYS = {"learn": [date(2026, m, 17) for m in (2, 4, 6, 8, 10)],
        "exam": [date(2026, m, 17) for m in (3, 5, 7, 9, 11)]}
MAX_RUN = 100
AT_ONCE = 4
REDIS_STATUS = "investment_ai:replay:status"
REDIS_REPORT = "investment_ai:replay:report:v3"
#: Bump when the way a past day is rebuilt changes.
METHOD = "s1"
#: The analysts whose targets count: published in the last months, enough firms.
TARGET_DAYS, MIN_FIRMS = 122, 3
#: The free look does not fetch headlines, and does not call them missing.
LATER = [{"title": "read when the stock is analysed", "published_at": "", "sentiment": 0.0}]


def days(part: str) -> List[date]:
    from app.core.config import settings
    known = TRAINED_TO.get(settings.CLAUDE_MODEL)
    return [d for d in DAYS[part] if known and d > known]


def version() -> str:
    """Of the instructions and rules that judge, and of the way days are rebuilt."""
    from app.services.experiment import version as judges
    return f"{METHOD}-{judges()}"


@lru_cache(maxsize=1)
def lists() -> Tuple[List[str], Dict[str, Tuple[str, int, str]]]:
    """The days, and per stock its sector, SEC number and one digit a day."""
    d = json.loads((Path(__file__).parent.parent / "data" / "index_lists_2026.json").read_text())
    return d["days"], {s: (v[0], v[1], v[2]) for s, v in d["stocks"].items()}


def members(day: date) -> List[str]:
    when, stocks = lists()
    i = when.index(day.isoformat())
    return [s for s, v in stocks.items() if v[2][i] == "1"]


def last_listed(symbol: str) -> Optional[str]:
    """For a stock that has left the lists, the last day it was on them."""
    when, stocks = lists()
    mask = stocks[symbol][2]
    return None if mask[-1] == "1" else when[mask.rindex("1")]


# ── what was known on the day ────────────────────────────────────────────────

def upto(s: Optional[Series], day: date) -> int:
    return int(np.searchsorted(s.dates, day.isoformat(), side="right")) if s is not None else 0


def ranked(day: date, bars: Dict[str, Series]) -> List[str]:
    """The live ranking, on that day's members and closes."""
    import pandas as pd
    from app.workers import pre_screener as live
    rows = []
    for symbol in members(day):
        s = bars.get(symbol)
        n = upto(s, day)
        if n < 20 or (day - date.fromisoformat(str(s.dates[n - 1]))).days > 7:
            continue
        m = live._compute_metrics(symbol, pd.DataFrame({"Close": s.c[:n], "Volume": s.v[:n]}))
        m.passes_filter = live._passes(m)
        rows.append(m)
    live._score_all(rows)
    return [m.symbol for m in sorted((m for m in rows if m.passes_filter), key=lambda m: (-m.score, -m.year_rise))[:live.TOP_N]]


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


_BUY = ("buy", "outperform", "overweight", "positive", "accumulate", "add", "top pick")
_SELL = ("sell", "underperform", "underweight", "reduce", "negative")


def analysts_on(history: List[Dict[str, Any]], day: date) -> Dict[str, Any]:
    """Each firm's last target of the months before the day, averaged, and what
    most of them said."""
    first, last = (day - timedelta(days=TARGET_DAYS)).isoformat(), day.isoformat()
    latest = {x["firm"]: x for x in history if first < x["day"] <= last}
    if len(latest) < MIN_FIRMS:
        return {"target": None, "view": None, "firms": len(latest)}
    grades = [str(x.get("grade") or "").lower() for x in latest.values()]
    # "Underperform" holds "perform", and "strong sell" is no "buy": sells first.
    sells = sum(any(w in g for w in _SELL) for g in grades)
    buys = sum(any(w in g for w in _BUY) and not any(w in g for w in _SELL) for g in grades)
    view = "sell" if sells * 2 > len(grades) else "buy" if buys * 2 > len(grades) else "hold"
    return {"target": round(float(np.mean([x["target"] for x in latest.values()])), 2), "view": view, "firms": len(latest)}


def _beta(own: np.ndarray, market: np.ndarray) -> Optional[float]:
    n = min(len(own), len(market), 253)
    if n < 120:
        return None
    a, b = np.diff(np.log(own[-n:])), np.diff(np.log(market[-n:]))
    return round(float(np.cov(a, b)[0, 1] / np.var(b, ddof=1)), 2)


def state_on(symbol: str, exchange: str, sector: Optional[str], day: date, bars: Dict[str, Series],
             etf: Optional[str], facts: dict, news: List[dict], usual: Optional[dict] = None,
             analysts: Optional[dict] = None) -> Dict[str, Any]:
    """The analysts' input as it would have been after the close of `day`."""
    from app.agents.data_fetcher.agent import DataFetcherAgent
    from app.agents.evidence import apply_rules, completeness, price_stats, relative_strength
    from app.services.market_data import company_facts as cf

    own, spy, peers = bars[symbol], bars["SPY"], bars.get(etf or "")
    n, m, k = upto(own, day), upto(spy, day), upto(peers, day)
    closes = own.c[:n]
    known = filed_by(facts, day)
    f = cf.summarise(known, day) if known.get("us-gaap") else None
    # A calendar of that day would have shown the coming results.
    coming = next((x for x in facts.get("results_on") or [] if day.isoformat() < x <= (day + timedelta(days=100)).isoformat()), None)
    analysts = analysts or {}
    p: Dict[str, Any] = {"price": round(float(closes[-1]), 2), "previous_close": round(float(closes[-2]), 2),
                         "volume": float(own.v[n - 1]), "avg_volume_30d": float(own.v[max(0, n - 30):n].mean()),
                         "fifty_two_week_high": round(float(closes[-252:].max()), 2),
                         "fifty_two_week_low": round(float(closes[-252:].min()), 2),
                         "beta": _beta(closes, spy.c[:m]), "sector": sector, "currency": "USD", "country": "US",
                         "analyst_target_price": analysts.get("target"), "analyst_recommendation": analysts.get("view"),
                         "earnings_data": {"earnings_date": coming} if coming else {}}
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


# ── the free steps ───────────────────────────────────────────────────────────

async def _company(client, symbol: str) -> Tuple[dict, List[dict]]:
    """What the company filed, and every target set for it."""
    from app.services.market_data import company_facts as cf, yahoo_access
    listed = lists()[1][symbol][1]
    # The ticker of a company that is gone may belong to another by now.
    cik = (listed if last_listed(symbol) else 0) or await cf._cik(client, symbol) or listed
    facts, targets = await asyncio.gather(cf.download(client, cik) if cik else asyncio.sleep(0, {}),
                                          asyncio.to_thread(yahoo_access.target_history, symbol))
    return facts, targets


def as_then(raw: Optional[Series], adjusted: Series, day: date) -> Optional[Series]:
    """Prices to the day on the scale of that day, or None if the stock was
    split in the year before it, when its share counts and targets are partly
    on another scale. A split afterwards must not drop the stock: companies
    split when they have risen, so that would throw out the winners."""
    n = upto(adjusted, day)
    if raw is None or n == 0 or len(raw.c) != len(adjusted.c):
        return None
    scale = raw.c[:n] / adjusted.c[:n]
    if bool((np.abs(scale / scale[-1] - 1) > 0.01).any()):
        return None
    out = copy(adjusted)
    for name in ("o", "h", "l", "c"):
        setattr(out, name, getattr(adjusted, name)[:n] * float(scale[-1]))
    out.v, out.dates = adjusted.v[:n] / float(scale[-1]), adjusted.dates[:n]
    return out


def judged_free(symbol: str, day: date, bars: Dict[str, Series], raw: Dict[str, Series], facts: dict,
                targets: List[dict], usual: Optional[dict]) -> Dict[str, Any]:
    """{"skipped": why}, {"excluded": reasons} or {"open": True}."""
    from app.agents.evidence import MIN_COMPLETENESS, settled
    from app.agents.fundamental.agent import FundamentalAnalystAgent
    from app.agents.technical.shadow_indicators import SECTOR_ETF
    if symbol not in bars or upto(bars[symbol], day) < 253:
        return {"skipped": "no price history"}
    own = as_then(raw.get(symbol), bars[symbol], day)
    if own is None:
        return {"skipped": "split"}
    if not facts.get("us-gaap"):
        return {"skipped": "no filings"}
    sector = lists()[1][symbol][0]
    seen = analysts_on(targets, day)
    data = state_on(symbol, "US", sector, day, {**bars, symbol: own}, SECTOR_ETF.get(sector), facts, LATER, usual, seen)
    out = {"price": data["price"], "target": seen["target"], "firms": seen["firms"]}
    if data["completeness"]["pct"] < MIN_COMPLETENESS:
        return {**out, "skipped": "missing: " + ", ".join(data["completeness"]["missing"])}
    reasons = settled(data, FundamentalAnalystAgent._compute_financial_models(data))
    return {**out, "excluded": reasons} if reasons else {**out, "open": True}


async def look(part: str, tell) -> int:
    """Rank, and rule out what the figures rule out, for every day of a part."""
    from sqlalchemy import delete
    from app.agents.technical.shadow_indicators import SECTOR_ETF
    from app.core.database import AsyncSessionLocal
    from app.db.models.experiment import ReplayPick
    from app.services import peers
    from app.services.duel import load_prices
    from app.services.market_data import company_facts as cf

    today, when = datetime.now(timezone.utc).date(), days(part)
    span = (today - min(when)).days + 420
    names = sorted({s for d in when for s in members(d)})
    gone = {s: x for s in names if (x := last_listed(s))}
    loop = asyncio.get_running_loop()
    prices = await load_prices(names, span, asof=gone)
    pools = {d: await loop.run_in_executor(None, ranked, d, prices) for d in when}
    chosen = sorted({s for p in pools.values() for s in p})
    del prices
    funds = sorted(set(SECTOR_ETF.values()))
    bars = await load_prices(chosen + funds, span, "split", gone)
    raw = await load_prices(chosen, span, "raw", gone)

    now, rows, done = version(), [], 0
    lock = asyncio.Semaphore(AT_ONCE)

    async def one(client, symbol: str) -> None:
        nonlocal done
        async with lock:
            try:
                facts, targets = await _company(client, symbol)
            except Exception as exc:
                logger.warning("[replay] no company data", symbol=symbol, error=str(exc)[:120])
                facts, targets = {}, []
            for d in when:
                if symbol not in pools[d]:
                    continue
                usual = await peers.on(d, peers.group_of(lists()[1][symbol][0], facts.get("sic")))
                try:
                    detail = await loop.run_in_executor(None, judged_free, symbol, d, bars, raw, facts, targets, usual)
                except Exception as exc:
                    logger.warning("[replay] look failed", symbol=symbol, day=str(d), error=str(exc)[:120])
                    detail = {"skipped": "error"}
                rows.append({"version": now, "as_of": d, "symbol": symbol, "analysed": False, "score": None, "positive": False,
                             "detail": {"rank": pools[d].index(symbol) + 1, **detail}})
            done += 1
            await tell(done=done, total=len(chosen))

    async with cf.client() as client:
        await asyncio.gather(*(one(client, s) for s in chosen))
    async with AsyncSessionLocal() as db:
        # Repeated after a failure or a change of the lists: what was paid for stays.
        kept = {(r.as_of, r.symbol) for r in (await db.execute(_of(ReplayPick, now, when).where(ReplayPick.analysed == True))).scalars()}  # noqa: E712
        await db.execute(delete(ReplayPick).where(ReplayPick.version == now, ReplayPick.as_of.in_(when), ReplayPick.analysed == False))  # noqa: E712
        db.add_all([ReplayPick(**r) for r in rows if (r["as_of"], r["symbol"]) not in kept])
        await db.commit()
    return len(rows)


def _of(model, v: str, when: List[date]):
    from sqlalchemy import select
    return select(model).where(model.version == v, model.as_of.in_(when)).order_by(model.id)


# ── the committee ────────────────────────────────────────────────────────────

async def judge(symbol: str, day: date) -> Dict[str, Any]:
    """{"down": reason} when a provider failed, else what to store."""
    from app.agents.fundamental.agent import get_fundamental_agent
    from app.agents.news.agent import get_news_agent
    from app.agents.senior.agent import get_senior_agent
    from app.agents.technical.shadow_indicators import SECTOR_ETF
    from app.agents.time_context import REPLAY_NOW
    from app.services import peers
    from app.services.duel import load_prices
    from app.services.market_data import company_facts as cf
    from app.services.market_data.finnhub_service import get_finnhub_service
    from app.services.market_data.news_service import NewsService, names_company
    from app.workers.cost_guard import is_engine_down_result, record_analysis_cost

    sector = lists()[1][symbol][0]
    etf = SECTOR_ETF.get(sector)
    gone = {symbol: x} if (x := last_listed(symbol)) else {}
    span = (datetime.now(timezone.utc).date() - day).days + 420
    bars = await load_prices([symbol] + ([etf] if etf else []), span, "split", gone)
    raw = await load_prices([symbol], span, "raw", gone)
    own = as_then(raw.get(symbol), bars[symbol], day) if symbol in bars else None
    if own is None:
        return {"down": "prices"}
    bars[symbol] = own
    async with cf.client() as client:
        facts, targets = await _company(client, symbol)
    now = datetime.combine(day, time(23, 0), tzinfo=timezone.utc)
    name = await NewsService._company_name(symbol)
    news = [n for n in await get_finnhub_service().get_news(symbol, 7, until=now) if (n.get("published_at") or "")[:10] <= day.isoformat()]
    news.sort(key=lambda n: (names_company(n["title"], symbol, name), n["published_at"]), reverse=True)
    usual = await peers.on(day, peers.group_of(sector, facts.get("sic")))
    data = await asyncio.get_running_loop().run_in_executor(
        None, state_on, symbol, "US", sector, day, bars, etf, facts, news, usual, analysts_on(targets, day))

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
    return {"analysed": True, "score": float(chair.get("decision_confidence") or 0), "positive": bool(chair.get("approved")),
            "detail": {"analyst": analyst.get("recommendation_type"), "chair": chair.get("own_view"),
                       "profile": analyst.get("entry_profile"), "parts": chair.get("confidence_breakdown"),
                       "supported": analyst.get("supported_value"), "headlines": len(news),
                       "why": chair.get("approval_reasoning") or chair.get("rejection_reasoning") or chair.get("own_reasoning") or "",
                       "thesis": analyst.get("thesis"), "against": chair.get("strongest_argument_against")}}


async def committee(count: int, part: str, tell) -> int:
    """Pay for `count` more of the stocks still open, spread over the days."""
    from app.core.database import AsyncSessionLocal
    from app.db.models.experiment import ReplayPick
    now, when = version(), days(part)
    async with AsyncSessionLocal() as db:
        rows = list((await db.execute(_of(ReplayPick, now, when))).scalars())
    # In a fixed random order: the same stocks first whenever it is repeated.
    order = random.Random("replay-2")
    waiting = {d: sorted((r.id, r.symbol) for r in rows if r.as_of == d and not r.analysed and (r.detail or {}).get("open")) for d in when}
    for d in when:
        waiting[d].sort(key=lambda x: x[1])
        order.shuffle(waiting[d])
    have = {d: sum(r.analysed for r in rows if r.as_of == d) for d in when}
    done = failures = 0
    started = {d: 0 for d in when}
    reasons: List[str] = []
    lock = asyncio.Lock()

    async def worker() -> None:
        nonlocal done, failures
        while True:
            async with lock:
                left = [d for d in when if waiting[d]]
                if sum(started.values()) + done >= count or failures >= 3 or not left:
                    return
                d = min(left, key=lambda x: (have[x] + started[x], x))
                pick, symbol = waiting[d].pop(0)
                started[d] += 1
            try:
                out = await judge(symbol, d)
            except Exception as exc:
                logger.warning("[replay] failed", symbol=symbol, error=str(exc))
                out = {"down": str(exc)[:120]}
            async with lock:
                started[d] -= 1
                if "down" in out:
                    failures += 1
                    reasons.append(out["down"])
                    continue
                async with AsyncSessionLocal() as db:
                    row = await db.get(ReplayPick, pick)
                    row.analysed, row.score, row.positive = True, out["score"], out["positive"]
                    row.detail = {**(row.detail or {}), **out["detail"]}
                    await db.commit()
                failures, done, have[d] = 0, done + 1, have[d] + 1
                await tell(done=done, total=count)

    await asyncio.gather(*(worker() for _ in range(3)))
    if failures >= 3:
        raise RuntimeError("; ".join(dict.fromkeys(reasons))[:200])
    return done


async def run(job: str, count: int = 0, part: str = "learn") -> None:
    """`job`: "look" (free) or "committee" (paid). In the background."""
    import redis.asyncio as aioredis
    from app.core.config import settings
    r = aioredis.from_url(settings.REDIS_URL)
    last: Dict[str, Any] = {"done": 0, "total": count}

    async def tell(state: str = "running", **f: Any) -> None:
        last.update(f)
        await r.set(REDIS_STATUS, json.dumps({"job": job, "part": part, "state": state, **last, "at": datetime.now(timezone.utc).isoformat()}), ex=7 * 86400)

    try:
        await tell()
        await (look(part, tell) if job == "look" else committee(count, part, tell))
        await tell("done")
    except Exception as exc:
        logger.error("[replay] stopped", job=job, error=str(exc))
        await tell("failed", error=str(exc)[:200])
    finally:
        await r.aclose()


# ── reading it ───────────────────────────────────────────────────────────────

def level(trades: List[Dict[str, Any]], line: List[str], today: date) -> Dict[str, Any]:
    """One step's stocks against the index: to today, and after thirty days."""
    from app.services.duel import after
    now = [(float(t["ours"][-1]), float(t["index"][-1])) for t in trades]
    month = [(x["ours"], x["index"]) for t in trades if (x := after(t, line, 30, today))]
    mean = lambda rows, i: round(float(np.mean([r[i] for r in rows])), 1) if rows else None  # noqa: E731
    return {"calls": len(now), "ours": mean(now, 0), "index": mean(now, 1), "won": sum(a > b for a, b in now),
            "month": {"calls": len(month), "ours": mean(month, 0), "index": mean(month, 1), "won": sum(a > b for a, b in month)}}


def read(rows: List[Dict[str, Any]], bars: Dict[str, Series], today: date) -> Dict[str, Any]:
    """`rows`: id, as_of, symbol, analysed, score, positive, detail."""
    from app.services.duel import play, tally
    spy = bars["SPY"]
    line = [str(d) for d in spy.dates if d > min(r["as_of"] for r in rows).isoformat()]
    held = {r["id"]: play({"symbol": r["symbol"], "at": datetime.combine(r["as_of"], time(23, 0), tzinfo=timezone.utc)}, bars[r["symbol"]], spy)
            for r in rows if r["symbol"] in bars}
    held = {k: v for k, v in held.items() if v}
    passed = [r for r in rows if r["analysed"] or r["detail"].get("open")]
    judged = [r for r in rows if r["analysed"]]
    trades = lambda g: [held[r["id"]] for r in g if r["id"] in held]  # noqa: E731
    bought = trades([r for r in judged if r["positive"]])
    price = lambda r: held.get(r["id"])  # noqa: E731
    # Shown like the published calls: the committee's purchases once it has
    # made any, until then all that it could still approve.
    approved = [r for r in judged if r["positive"] and r["id"] in held]
    chosen = approved or passed
    listed = [{"symbol": r["symbol"], "day": r["as_of"].isoformat(), "ours": round(float(price(r)["ours"][-1]), 1),
               "index": round(float(price(r)["index"][-1]), 1)} for r in sorted(chosen, key=lambda r: (r["as_of"], r["symbol"])) if price(r)]
    return {
        "view": {"of": "approved" if approved else "rules", "result": tally(trades(chosen), line), "calls": listed},
        "levels": {"ranking": level(trades(rows), line, today), "rules": level(trades(passed), line, today),
                   "approved": level(bought, line, today), "refused": level(trades([r for r in judged if not r["positive"]]), line, today)},
        "open": len(passed) - len(judged), "judged": len(judged),
        "skipped": sum("skipped" in r["detail"] for r in rows),
        "targets": sum(r["detail"].get("target") is not None for r in rows),
        "calls": [{"id": r["id"], "symbol": r["symbol"], "day": r["as_of"].isoformat(), "score": r["score"], "approved": r["positive"],
                   "ours": round(float(price(r)["ours"][-1]), 1) if price(r) else None,
                   "index": round(float(price(r)["index"][-1]), 1) if price(r) else None}
                  for r in sorted(judged, key=lambda r: (not r["positive"], r["as_of"], r["symbol"]))]}


async def report(db) -> Dict[str, Any]:
    """The current rules' run, or the last one there is."""
    import redis.asyncio as aioredis
    from sqlalchemy import select
    from app.core.config import settings
    from app.db.models.experiment import ReplayPick
    from app.services.duel import load_prices

    now = version()
    out: Dict[str, Any] = {"cost_each_usd": settings.EST_COST_PER_FULL_ANALYSIS_USD, "ready": bool(days("learn")),
                           "days": [d.isoformat() for d in days("learn")], "current": True, "learn": None, "exam": None}
    versions = [v for v in (await db.execute(select(ReplayPick.version).where(ReplayPick.version.like(f"{METHOD}-%"))
                                             .group_by(ReplayPick.version).order_by(ReplayPick.version))).scalars()]
    if not versions:
        return out
    if now not in versions:
        latest = (await db.execute(select(ReplayPick.version).where(ReplayPick.version.in_(versions))
                                   .order_by(ReplayPick.id.desc()).limit(1))).scalar_one()
        out["current"] = False
    mine = now if out["current"] else latest
    today = datetime.now(timezone.utc).date()
    r = aioredis.from_url(settings.REDIS_URL)
    try:
        for part in ("learn", "exam"):
            rows = [{"id": x.id, "as_of": x.as_of, "symbol": x.symbol, "analysed": x.analysed, "score": x.score, "positive": x.positive,
                     "detail": x.detail or {}} for x in (await db.execute(_of(ReplayPick, mine, DAYS[part]))).scalars()]
            if not rows:
                continue
            key = f"{REDIS_REPORT}:{today}:{mine}:{part}:{max(x['id'] for x in rows)}:{sum(x['analysed'] for x in rows)}"
            raw = await r.get(key)
            if raw is None:
                names = sorted({x["symbol"] for x in rows})
                span = (today - min(x["as_of"] for x in rows)).days + 7
                bars = await load_prices(names, span, asof={s: x for s in names if (x := last_listed(s))})
                raw = json.dumps(await asyncio.get_running_loop().run_in_executor(None, read, rows, bars, today))
                await r.set(key, raw, ex=6 * 3600)
            out[part] = json.loads(raw)
            if part == "exam":  # its stocks are not for reading one by one
                out[part].pop("calls")
                out[part]["view"].pop("calls")
    finally:
        await r.aclose()
    return out
