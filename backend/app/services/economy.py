"""How sound a company is by its own filings, as one number against the others.

Six figures: what it keeps of its sales, how fast they grow, its profit and
its free cash next to its value on the market, its debt next to what it earns,
and whether it issues shares or buys them back. Each is a place among all the
companies ranked that day; the average of the places is placed once more. 1 is
the soundest of them, 0 the least.

It is half of what chooses the stocks of the month (services/monthly_list.py),
so changing anything here changes that rule.

  figures   one company, from its filings. No network.
  worth     its value on the market. No network.
  grades    all of them against each other. No network.
  read      everyone's filings, kept for a day and a half
"""
from __future__ import annotations

import asyncio
import json
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List, Optional

import structlog

logger = structlog.get_logger()

#: SIC groups whose cash flow and debt mean something else: banks, brokers,
#: insurers, holding and property companies.
MONEY = ("60", "61", "62", "63", "64", "67")
#: What a company of the two indexes can be worth, in dollars.
WORTH = (1e8, 2e13)
#: A share count that was filed longer ago says nothing of today. Some companies
#: no longer file one for all their classes of shares together.
COUNT_DAYS = 365
FRESH_HOURS = 36
AT_ONCE = 3
#: More failures than this share of the companies: the SEC did not answer, and
#: a grade against the rest would not mean the same.
MOST_FAILED = 0.05
_KEY = "investment_ai:economy:2"
PROGRESS = "investment_ai:economy:progress"


def figures(facts: dict, today: Optional[date] = None) -> Optional[Dict[str, Any]]:
    """`facts`: as company_facts.fetch returns them. None: nothing current."""
    from app.services.market_data import company_facts as cf
    out = cf.summarise(facts, today)
    if not out:
        return None
    income, sales = out["net_income_ttm"], out["revenue_ttm"]
    money = out["sic"][:2] in MONEY
    counts = cf.share_counts(facts)
    # Not the day of the last report: a yearly one does not count the shares of
    # its last quarter, so the count can be of the report before.
    counted = cf.counted_on(facts, max(counts)) if counts else None
    if counted and ((today or datetime.now(timezone.utc).date()) - date.fromisoformat(counted)).days > COUNT_DAYS:
        counted = None
    filed = max((r["filed"][:10] for tag in (*cf.REVENUE, *cf.NET_INCOME, "InterestIncomeExpenseNet", "Assets")
                 for rows in ((facts.get("us-gaap") or {}).get(tag, {}).get("units") or {}).values() for r in rows
                 # Read out of the report itself, a figure does not name its form.
                 if str(r.get("form") or "10-Q")[:4] in ("10-Q", "10-K") and r.get("filed")), default=None)
    return {
        "as_of": out["as_of"], "filed": filed, "shares": counts[max(counts)] if counted else None, "counted": counted,
        "margin": income / sales if income is not None and sales else None,
        "growth": out["quarters"][-1]["revenue_yoy_pct"], "income": income,
        "cash": None if money else out["fcf_ttm"], "debt": None if money else out["net_debt_to_ebitda"],
        "issued": out["share_count_change_pct"],
    }


def worth(f: Optional[Dict[str, Any]], price: float, split: Dict[str, float], raw: Dict[str, float]) -> Optional[float]:
    """Shares times price. `split` and `raw`: closes by day, with and without
    the splits since. Their ratio on the day on which the shares were counted
    is what a share of then has become."""
    if not f or not f["shares"] or not price:
        return None
    day = max((d for d in split if d <= f["counted"] and d in raw), default=None)
    value = f["shares"] * price * (raw[day] / split[day] if day and split[day] else 1.0)
    # Berkshire files its count in shares of another class, a few others in
    # units they do not name. Not known is better than a trillion times wrong.
    return value if WORTH[0] <= value <= WORTH[1] else None


def places(values: Dict[str, Optional[float]]) -> Dict[str, float]:
    """Each value's place among them, between 0 and 1. Those without one are left out."""
    have = sorted((v, s) for s, v in values.items() if v is not None)
    return {s: (i + 0.5) / len(have) for i, (_, s) in enumerate(have)}


def grades(known: Dict[str, Optional[Dict[str, Any]]], value: Dict[str, Optional[float]]) -> Dict[str, float]:
    """A company without any of the six gets no grade."""
    def each(get) -> Dict[str, float]:
        return places({s: get(f, value.get(s)) if f else None for s, f in known.items()})

    def over(a: Optional[float], cap: Optional[float]) -> Optional[float]:
        return a / cap if a is not None and cap else None

    def less(a: Optional[float]) -> Optional[float]:
        return -a if a is not None else None
    six = [each(lambda f, cap: f["margin"]), each(lambda f, cap: f["growth"]),
           each(lambda f, cap: over(f["income"], cap)), each(lambda f, cap: over(f["cash"], cap)),
           each(lambda f, cap: less(f["debt"])), each(lambda f, cap: less(f["issued"]))]
    mean: Dict[str, Optional[float]] = {}
    for s in known:
        got = [p[s] for p in six if s in p]
        mean[s] = sum(got) / len(got) if got else None
    return places(mean)


async def read(symbols: Iterable[str]) -> Dict[str, Optional[Dict[str, Any]]]:
    """The figures of each company. Some ten minutes for the two indexes, and
    free. Raises when the SEC does not answer."""
    import redis.asyncio as aioredis
    from app.core.config import settings
    from app.services.market_data import company_facts as cf
    names = sorted(set(symbols))
    r = aioredis.from_url(settings.REDIS_URL)
    try:
        raw = await r.get(_KEY)
        kept = json.loads(raw) if raw else {}
        if kept and datetime.now(timezone.utc) - datetime.fromisoformat(kept["at"]) < timedelta(hours=FRESH_HOURS) \
                and len(set(names) - set(kept["rows"])) <= MOST_FAILED * len(names):
            return {s: kept["rows"].get(s) for s in names}
        rows: Dict[str, Optional[Dict[str, Any]]] = {}
        failed: List[str] = []
        todo = list(names)
        loop = asyncio.get_running_loop()

        async def worker(client) -> None:
            while todo:
                s = todo.pop()
                for attempt in range(2):
                    try:
                        facts = await cf.fetch(client, r, s)
                        rows[s] = await loop.run_in_executor(None, figures, facts) if facts else None
                        break
                    except Exception as exc:
                        if attempt:
                            failed.append(s)
                            logger.info("[economy] not read", symbol=s, error=str(exc)[:120])
                        await asyncio.sleep(2)
                if len(failed) > MOST_FAILED * len(names):
                    return
                if len(rows) % 20 == 0:
                    await r.set(PROGRESS, f"{len(rows)}/{len(names)}", ex=600)
                await asyncio.sleep(0.15)  # the SEC allows ten requests a second

        async with cf.client() as client:
            await asyncio.gather(*(worker(client) for _ in range(AT_ONCE)))
        if len(failed) > MOST_FAILED * len(names):
            raise RuntimeError(f"the SEC did not answer for {len(failed)} companies")
        await r.set(_KEY, json.dumps({"at": datetime.now(timezone.utc).isoformat(), "rows": rows}), ex=FRESH_HOURS * 3600)
        logger.info("[economy] filings read", companies=len(names), current=sum(x is not None for x in rows.values()), failed=failed)
        return {s: rows.get(s) for s in names}
    finally:
        await r.delete(PROGRESS)
        await r.aclose()
