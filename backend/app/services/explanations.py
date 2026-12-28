"""An explanation of every stock that someone follows or holds.

One explanation of a stock serves everybody who follows it. A new one is
written when there is none, when the company has filed newer statements, when
the price has moved far since, or after a month. The computed facts cost
nothing, the text is one call to a model.
"""
from __future__ import annotations

import asyncio
import json
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

import structlog

from app.core.config import settings

logger = structlog.get_logger()

MAX_AGE_DAYS = 30
#: A move this large makes the text read as if nothing had happened. Not more
#: often than every few days, whatever the price does.
MOVE_PCT, MOVE_AFTER_DAYS = 15.0, 5
#: A stock with too little reported is looked at again after this long.
RETRY_DAYS = 7
AT_ONCE = 3
#: Nobody can run up the bill by following stock after stock.
PER_USER_DAY, PER_DAY = 10, 100
#: About what one costs, for the estimate shown before a run.
EST_COST_USD = 0.03
REDIS_STATUS = "investment_ai:explanations:status"
_LOCK = "investment_ai:explanations:lock:"


def _utc(d: datetime) -> datetime:
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def due(last, now: datetime, price: Optional[float], statements_to: Optional[date]) -> Optional[str]:
    """Why a stock needs a new explanation, or None. `last`: its newest row."""
    if last is None:
        return "new"
    age = now - _utc(last.created_at)
    if last.status != "ok":
        return "new" if age >= timedelta(days=RETRY_DAYS) else None
    if statements_to and (last.statements_to is None or statements_to > last.statements_to):
        return "results"
    if price and last.price and age >= timedelta(days=MOVE_AFTER_DAYS) and abs(price / last.price - 1) * 100 >= MOVE_PCT:
        return "moved"
    return "month" if age >= timedelta(days=MAX_AGE_DAYS) else None


async def followed(db) -> Dict[str, Dict[str, Any]]:
    """US companies that someone follows or holds: {symbol: exchange, name, price}."""
    from sqlalchemy import select, union
    from app.db.models.asset import Asset, AssetType
    from app.db.models.portfolio import Portfolio
    from app.db.models.watchlist import Watchlist
    from app.db.seed import FUNDS
    names = {s for (s,) in (await db.execute(union(
        select(Watchlist.symbol), select(Portfolio.symbol).where(Portfolio.quantity > 0)))).all()}
    rows = (await db.execute(select(Asset.symbol, Asset.exchange, Asset.name, Asset.last_price, Asset.asset_type)
                             .where(Asset.symbol.in_(names)))).all()
    return {r.symbol: {"exchange": r.exchange.value, "name": r.name, "price": r.last_price} for r in rows
            if not r.symbol.endswith(".TA") and r.asset_type != AssetType.ETF and r.symbol not in FUNDS}


async def newest(db, symbols, ok_only: bool = False) -> Dict[str, Any]:
    """The last row of each symbol."""
    from sqlalchemy import func, select
    from app.db.models.explanation import StockExplanation as E
    last = select(func.max(E.id)).where(E.symbol.in_(list(symbols))).group_by(E.symbol)
    if ok_only:
        last = last.where(E.status == "ok")
    return {e.symbol: e for e in (await db.execute(select(E).where(E.id.in_(last)))).scalars()}


def facts_of(data: Dict[str, Any]) -> Dict[str, Any]:
    """The part of an explanation that no model writes."""
    p, f, r, usual = (data.get(k) or {} for k in ("price_stats", "company_facts", "relative_strength", "peers"))
    price, target = data.get("price"), data.get("analyst_target_price")
    own_group = usual.get("group") != "all"
    return {
        "statements_to": f.get("as_of"), "next_results": (data.get("earnings_data") or {}).get("earnings_date"),
        "trend": {"vs_ma50": p.get("vs_ma50_pct"), "vs_ma200": p.get("vs_ma200_pct"), "year": p.get("return_12m_pct"),
                  "below_high": p.get("below_52w_high_pct"), "vs_market_year": r.get("vs_market_12m_pct")},
        "pe": data.get("pe_ratio"), "group_pe": usual.get("pe") if own_group else None, "group": usual.get("group") if own_group else None,
        "sales_growth": round(data["revenue_growth"] * 100, 1) if data.get("revenue_growth") is not None else None,
        "profit_margin": round(data["profit_margin"] * 100, 1) if data.get("profit_margin") is not None else None,
        "target": target, "target_pct": round((target / price - 1) * 100, 1) if target and price else None,
        "warnings": [x["rule"] for x in data.get("rules") or [] if x["status"] == "VIOLATED"],
        "completeness": (data.get("completeness") or {}).get("pct"),
    }


async def _feed_works() -> bool:
    """No price: is it this stock, or the price feed? The index fund tells.
    Otherwise three stocks that left the market would stop every run."""
    from app.agents.data_fetcher.agent import get_data_fetcher_agent
    try:
        return bool((await get_data_fetcher_agent()._fetch_price_and_fundamentals("SPY", False) or {}).get("price"))
    except Exception:
        return False


async def explain(symbol: str, exchange: str, reason: str) -> Optional[str]:
    """Write and store one. "ok", "no_data", "busy", or None if a provider failed."""
    import redis.asyncio as aioredis
    from app.agents.data_fetcher.agent import get_data_fetcher_agent
    from app.agents.evidence import MIN_COMPLETENESS
    from app.agents.explainer.agent import get_explainer_agent
    from app.core.database import AsyncSessionLocal
    from app.db.models.explanation import StockExplanation
    from app.services.market_data import yahoo_access

    r = aioredis.from_url(settings.REDIS_URL)
    try:
        # Two people following the same stock at the same moment: one text.
        if not await r.set(_LOCK + symbol, "1", nx=True, ex=300):
            return "busy"
        try:
            data = await get_data_fetcher_agent().fetch_all_data(symbol, exchange)
            if not data.get("price") and not await _feed_works():
                return None
            facts = facts_of(data)
            row = StockExplanation(symbol=symbol, reason=reason, price=data.get("price") or None, facts=facts, status="no_data",
                                   statements_to=date.fromisoformat(facts["statements_to"]) if facts["statements_to"] else None)
            if data.get("price") and (facts["completeness"] or 0) >= MIN_COMPLETENESS and data.get("company_facts"):
                about = await asyncio.to_thread(yahoo_access.info, symbol)
                out = await get_explainer_agent().explain(data, about)
                row.status, row.text, row.model, row.cost_usd = "ok", out["text"], settings.CLAUDE_MODEL, out["cost_usd"]
            async with AsyncSessionLocal() as db:
                db.add(row)
                await db.commit()
            return row.status
        finally:
            await r.delete(_LOCK + symbol)
    except Exception as exc:
        logger.warning("[explanations] failed", symbol=symbol, error=str(exc)[:200])
        return None
    finally:
        await r.aclose()


async def _statements_to(symbol: str) -> Optional[date]:
    """The end of the last quarter filed. Free, and cached for three days."""
    from app.services.market_data.company_facts import get_company_facts
    try:
        f = await get_company_facts(symbol)
        return date.fromisoformat(f["as_of"]) if f else None
    except Exception:
        return None


async def waiting(db) -> List[Dict[str, Any]]:
    """Followed stocks that need a new explanation, those without any first."""
    stocks = await followed(db)
    last, now = await newest(db, stocks), datetime.now(timezone.utc)
    out = []
    for symbol, s in sorted(stocks.items()):
        e = last.get(symbol)
        filed = await _statements_to(symbol) if e is not None and e.status == "ok" else None
        why = due(e, now, s["price"], filed)
        if why:
            out.append({"symbol": symbol, "exchange": s["exchange"], "reason": why})
    return sorted(out, key=lambda x: x["reason"] != "new")


async def run(limit: Optional[int] = None) -> int:
    """Write what is waiting. Stops at the pause, the month's cap, or when a
    provider fails again and again. Returns how many were written."""
    import redis.asyncio as aioredis
    from app.core.database import AsyncSessionLocal
    from app.workers.cost_guard import budget_exceeded

    r = aioredis.from_url(settings.REDIS_URL)
    seen: Dict[str, Any] = {"done": 0, "total": 0, "no_data": 0}

    async def tell(state: str, **f: Any) -> None:
        seen.update(f)
        await r.set(REDIS_STATUS, json.dumps({"state": state, **seen, "at": datetime.now(timezone.utc).isoformat()}), ex=30 * 86400)

    try:
        await tell("running")
        async with AsyncSessionLocal() as db:
            todo = (await waiting(db))[:limit]
        await tell("running", total=len(todo))
        failures, stopped = 0, None
        lock = asyncio.Lock()

        async def worker() -> None:
            nonlocal failures, stopped
            while True:
                async with lock:
                    if not todo or stopped:
                        return
                    if await budget_exceeded():
                        stopped = "paused or at the month's cap"
                        return
                    x = todo.pop(0)
                got = await explain(x["symbol"], x["exchange"], x["reason"])
                async with lock:
                    if got is None:
                        failures += 1
                        if failures >= 3:
                            stopped = "a provider keeps failing"
                    elif got != "busy":
                        failures = 0
                        await tell("running", done=seen["done"] + (got == "ok"), no_data=seen["no_data"] + (got == "no_data"))

        await asyncio.gather(*(worker() for _ in range(AT_ONCE)))
        await tell("stopped" if stopped else "done", **({"error": stopped} if stopped else {}))
    except Exception as exc:
        logger.error("[explanations] run stopped", error=str(exc))
        await tell("stopped", error=str(exc)[:200])
    finally:
        await r.aclose()
    return seen["done"]


async def on_follow(symbol: str, user_id: int) -> None:
    """Someone started following a stock: explain it, unless it already is.
    After a person's tenth new one in a day the rest wait for the morning."""
    import redis.asyncio as aioredis
    from app.core.database import AsyncSessionLocal
    from app.workers.cost_guard import budget_exceeded
    if await budget_exceeded():
        return
    async with AsyncSessionLocal() as db:
        stock = (await followed(db)).get(symbol)
        last = (await newest(db, [symbol])).get(symbol)
    now = datetime.now(timezone.utc)
    why = due(last, now, stock["price"], None) if stock else None
    if not why:
        return
    r = aioredis.from_url(settings.REDIS_URL)
    try:
        key = f"investment_ai:explanations:asked:{now:%Y-%m-%d}:{user_id}"
        asked = await r.incr(key)
        await r.expire(key, 2 * 86400)
    finally:
        await r.aclose()
    if asked <= PER_USER_DAY:
        await explain(symbol, stock["exchange"], why)


async def job_explanations() -> None:
    from app.workers.cost_guard import budget_exceeded
    if await budget_exceeded():
        logger.info("[explanations] skipped: paused, or the month's cap is reached")
        return
    logger.info("[explanations] written", count=await run(PER_DAY))


# ── reading it ───────────────────────────────────────────────────────────────

async def for_reader(db, e, language: Optional[str], name: Optional[str] = None) -> Dict[str, Any]:
    """One explanation in the reader's language; in English where that fails."""
    from app.core.languages import normalize
    from app.services.translation.service import translate_texts
    text = dict(e.text or {})
    flat = {k: text.get(k) for k in ("business", "summary", "price") if text.get(k)}
    for k in ("strengths", "risks"):
        flat.update({f"{k}.{i}": t for i, t in enumerate(text.get(k) or [])})
    flat.update({f"watch.{i}": w["text"] for i, w in enumerate(text.get("watch") or [])})
    target = normalize(language)
    if flat and target != "en":
        try:
            flat = {**flat, **{k: v for k, v in (await asyncio.wait_for(
                translate_texts(flat, target, db, company=name, symbol=e.symbol), timeout=40)).items() if v}}
        except Exception as exc:
            logger.warning("[explanations] not translated", symbol=e.symbol, error=str(exc) or type(exc).__name__)
    return {"symbol": e.symbol, "name": name, "written_at": _utc(e.created_at).isoformat(), "price": e.price, "facts": e.facts,
            "business": flat.get("business"), "summary": flat.get("summary"), "price_view": flat.get("price"),
            "strengths": [flat[f"strengths.{i}"] for i in range(len(text.get("strengths") or []))],
            "risks": [flat[f"risks.{i}"] for i in range(len(text.get("risks") or []))],
            "watch": [{"text": flat[f"watch.{i}"], "date": w.get("date")} for i, w in enumerate(text.get("watch") or [])]}
