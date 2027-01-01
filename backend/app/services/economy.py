"""How good the business of a company is by its own filings, as one number
against the others.

Three figures, each a place among all the companies of that day: what it earns
in cash on what it owns, the cash that is left for its owners next to its value
on the market, and how many fewer its shares are than a year ago. Banks,
insurers and property companies stand among themselves in the first two, by
their profit on their own money and their profit next to their value. What a
company has not filed is left out. The average of the places is placed once
more. 1 is the best business of them, 0 the worst.

It is what chooses the list of 20 (services/monthly_list.py), so changing
anything here changes that rule.

  figures   one company, from its filings. No network.
  worth     its value on the market. No network.
  settle    the same, held against another source. No network.
  grades    all of them against each other. No network.
  read      everyone's filings, kept until someone wants newer ones
"""
from __future__ import annotations

import asyncio
import json
from bisect import bisect_left, bisect_right
from datetime import date, datetime, timedelta, timezone
from statistics import median
from typing import Any, Dict, Iterable, List, Optional, Tuple

import structlog

logger = structlog.get_logger()

#: SIC groups whose cash flow and debt mean something else: banks, brokers,
#: insurers, holding and property companies.
MONEY = ("60", "61", "62", "63", "64", "67")
#: What a company of the index can be worth, in dollars.
WORTH = (1e8, 2e13)
#: A share count that was filed longer ago says nothing of today. Some companies
#: no longer file one for all their classes of shares together.
COUNT_DAYS = 365
#: Berkshire counts itself in shares of another class, each of them 1,500 of
#: these, and Visa gives no count for its classes together. By their last
#: yearly reports; both buy back a few in a hundred each year.
BY_HAND = {"BRK-B": 2157e6, "V": 1915e6}
#: Two sources that say the same are this near to each other.
NEAR = 1.25
#: How old the filings may be that a list is chosen by, and for how long they
#: are kept for whoever asks for less.
FRESH_HOURS = 36
KEEP_DAYS = 40
AT_ONCE = 3
#: More failures than this share of the companies: the SEC did not answer, and
#: a grade against the rest would not mean the same.
MOST_FAILED = 0.05
_KEY = "investment_ai:economy:3"
PROGRESS = "investment_ai:economy:progress"


def _implied(facts: dict, today: date) -> Optional[float]:
    """The shares, from the last report's profit and its profit a share."""
    def rows(names: Tuple[str, ...], unit: str) -> Dict[tuple, float]:
        return {(r["start"], r["end"], r["filed"][:10]): r["val"] for n in reversed(names)
                for r in (((facts.get("us-gaap") or {}).get(n) or {}).get("units") or {}).get(unit, []) if r.get("start") and r.get("filed")}
    each = rows(("EarningsPerShareDiluted", "EarningsPerShareBasicAndDiluted", "EarningsPerShareBasic"), "USD/shares")
    whole = rows(("NetIncomeLossAvailableToCommonStockholdersBasic", "NetIncomeLoss", "ProfitLoss"), "USD")
    recent = (today - timedelta(days=COUNT_DAYS)).isoformat()
    got = [(k[2], k[1], whole[k] / e) for k, e in each.items() if k[2] >= recent and abs(e) >= 0.1 and k in whole and whole[k] / e > 1e6]
    return median(n for f, e, n in got if (f, e) == max(got)[:2]) if got else None


def figures(facts: dict, today: Optional[date] = None) -> Optional[Dict[str, Any]]:
    """`facts`: as company_facts.fetch returns them. None: nothing current."""
    from app.services.market_data import company_facts as cf
    from app.services.market_data.cash_profit import cash_profit
    today = today or datetime.now(timezone.utc).date()
    out = cf.summarise(facts, today)
    if not out:
        return None
    money = out["sic"][:2] in MONEY
    filed = max((r["filed"][:10] for tag in (*cf.REVENUE, *cf.NET_INCOME, "InterestIncomeExpenseNet", "Assets")
                 for rows in ((facts.get("us-gaap") or {}).get(tag, {}).get("units") or {}).values() for r in rows
                 if str(r.get("form"))[:4] in ("10-Q", "10-K") and r.get("filed")), default=None)
    counts = cf.share_counts(facts)
    # Not the day of the last report: a yearly one does not count the shares of
    # its last quarter, so the count can be of the report before.
    counted = cf.counted_on(facts, max(counts)) if counts else None
    shares = counts[max(counts)] if counted and (today - date.fromisoformat(counted)).days <= COUNT_DAYS else None
    implied = _implied(facts, today)
    # A count that is 15 times what the profit a share says, or a fifteenth of
    # it, was filed in thousands.
    if shares is None or implied and not 1 / 15 < shares / implied < 15:
        shares, counted = implied, filed
    return {
        "as_of": out["as_of"], "filed": filed, "money": money, "shares": shares, "counted": counted if shares else None,
        "income": out["net_income_ttm"], "issued": out["share_count_change_pct"],
        "equity": cf._first(facts, ("StockholdersEquity", "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest"), date.fromisoformat(out["as_of"])),
        "profit": None if money else cash_profit(facts, out), "cash": None if money else out["fcf_ttm"],
        # Not graded. What else the contestants are told (services/contest.py).
        "sales": out["revenue_ttm"], "growth": out["quarters"][-1]["revenue_yoy_pct"] if out["quarters"] else None,
        "debt": None if money else out["net_debt_to_ebitda"], "dividends": out["dividends_ttm"],
    }


def worth(f: Optional[Dict[str, Any]], price: float, split: Dict[str, float], raw: Dict[str, float]) -> Optional[float]:
    """Shares times price. `split` and `raw`: closes by day, with and without
    the splits since. Their ratio on the day on which the shares were counted
    is what a share of then has become."""
    if not f or not f["shares"] or not price:
        return None
    day = max((d for d in split if d <= f["counted"] and d in raw), default=None)
    value = f["shares"] * price * (raw[day] / split[day] if day and split[day] else 1.0)
    return value if WORTH[0] <= value <= WORTH[1] else None


def settle(ours: Dict[str, Optional[float]], theirs: Dict[str, float], split: Iterable[str] = ()) -> Dict[str, float]:
    """What each company is worth: by its own count of shares, with which the
    rule was tested, or by the other source where the two are far apart. Then
    the filing counted one class of several, or not yet the new shares that
    paid for another company. `split`: whose shares were split in the last
    weeks. The other source may still count the old ones, and those that are
    counted by hand in another class of theirs."""
    ours_only = {*split, *BY_HAND}
    out: Dict[str, float] = {}
    for s in {*ours, *theirs}:
        a, b = ours.get(s), theirs.get(s)
        value = b if b and (not a or s not in ours_only and not 1 / NEAR < a / b < NEAR) else a
        if value and WORTH[0] <= value <= WORTH[1]:
            out[s] = value
    far = {s: [round(ours[s] / 1e9), round(out[s] / 1e9)] for s in out if ours.get(s) and out[s] != ours[s]}
    logger.info("[economy] worth held against a second source", companies=len(out), answered=len(theirs), not_counted=sorted(s for s in out if not ours.get(s)), far=far)
    return out


def places(values: Dict[str, Optional[float]]) -> Dict[str, float]:
    """Each value's place among them, from 0 to 1. Equal ones share a place,
    and those without one are left out."""
    have = sorted(v for v in values.values() if v is not None)
    return {s: (bisect_left(have, v) + bisect_right(have, v)) / 2 / len(have) for s, v in values.items() if v is not None}


def grades(known: Dict[str, Optional[Dict[str, Any]]], value: Dict[str, float]) -> Dict[str, float]:
    """`value`: of every one of them. Half, for one of which nothing is known."""
    def over(a: Optional[float], b: Optional[float]) -> Optional[float]:
        return a / b if a is not None and b and b > 0 else None
    firms = {s: f for s, f in known.items() if f and not f["money"]}
    banks = {s: f for s, f in known.items() if f and f["money"]}
    three = (
        {**places({s: f["profit"] for s, f in firms.items()}), **places({s: over(f["income"], f["equity"]) for s, f in banks.items()})},
        {**places({s: over(f["cash"], value[s]) for s, f in firms.items()}), **places({s: over(f["income"], value[s]) for s, f in banks.items()})},
        places({s: -f["issued"] for s, f in known.items() if f and f["issued"] is not None}),
    )
    mean: Dict[str, Optional[float]] = {}
    for s in known:
        got = [p[s] for p in three if s in p]
        mean[s] = sum(got) / len(got) if got else None
    return {**dict.fromkeys(known, 0.5), **places(mean)}


async def read(symbols: Iterable[str], hours: float = FRESH_HOURS) -> Dict[str, Optional[Dict[str, Any]]]:
    """The figures of each company, read within so many hours. Some five
    minutes for the index, and free. Raises when the SEC does not answer."""
    import redis.asyncio as aioredis
    from app.core.config import settings
    from app.services.market_data import company_facts as cf
    names = sorted(set(symbols))
    r = aioredis.from_url(settings.REDIS_URL)
    try:
        raw = await r.get(_KEY)
        kept = json.loads(raw) if raw else {}
        if kept and datetime.now(timezone.utc) - datetime.fromisoformat(kept["at"]) < timedelta(hours=hours) \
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
        await r.set(_KEY, json.dumps({"at": datetime.now(timezone.utc).isoformat(), "rows": rows}), ex=KEEP_DAYS * 86400)
        logger.info("[economy] filings read", companies=len(names), current=sum(x is not None for x in rows.values()), failed=failed)
        return {s: rows.get(s) for s in names}
    finally:
        await r.delete(PROGRESS)
        await r.aclose()
