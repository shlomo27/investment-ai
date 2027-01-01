"""The List of 20: companies worth a look, not a recommendation to buy.

The companies of the S&P 500, in line by what they are worth and cut into 20
parts of equal worth. Each of the largest is a part of its own; the last part
holds some 180. The list is the best business of each part, by its filings
(services/economy.py). So it weighs large and small about as the index does,
and what it does better or worse comes from which companies were chosen.

It is chosen twice a year, by the last closing prices before January and before
July. A stock stays for as long as it is in the better half of its part. In
between, one is replaced only by what cannot wait: the company was bought, no
longer trades, or lost 25 points more than the index in one day. Or the owner
replaces it. The best of the same part that is not on the list takes its place.

The rule is the third, settled on 1.1.2027, before a single list was counted.
Over 2011 to 2026, after costs, it was 2.9% a year ahead of the index, give or
take 1.4: 6.0 in the first four years, 1.0 in the last four, and behind it in
2025 and 2026. It was the best of 72 that were tried, so less is to be expected,
and on middle-sized companies it failed. 4.8 million other mixes, models that
learned and the state of the market added nothing that lasted, and replacing
more often cost more than it brought. It is not to be tuned by what it would
have done; whether it is worth anything is counted from here on.

  parts, choose, successor    the rule. No network.
  make        the list of the half-year, once
  watch       after every session: does one of the 20 have to be replaced?
  replace     one stock by the best of its part
  dangers     what to know about a stock before going further
  follow_up   what its stocks have filed since, and what that did to the grade
  for_reader  what a customer sees
  results     every list of this rule against the S&P 500, month by month

What customers are told of it is in services/monthly_list_messages.py.
"""
from __future__ import annotations

import asyncio
import html
import time
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List, Optional, Tuple

import numpy as np
import structlog

logger = structlog.get_logger()

RULE = 3
SIZE = 20                       # parts, and as many stocks
STAYS = 0.5                     # of its part, from the best
YEAR = 252                      # sessions
#: Below this share of the companies with a price, or with a known worth, a
#: source failed and the list waits for the next morning: it is kept for half a year.
MIN_KNOWN = 0.95
#: What a stock loses in one day beside the index before it cannot wait.
FELL = 0.25
#: Sessions without a single trade, when nobody said that the company was bought.
SILENT = 3
FREE = 5                        # how many of them a free account sees
COST = 0.002                    # of the sum, for each purchase and each sale
WEAKER = 20                     # points off the grade by new filings that are worth a mark
FRESH_DAYS = 45                 # for how long a stock is new, or said to have left
_LOCK = "investment_ai:monthly_list:lock"
_MEMBERS = "investment_ai:monthly_list:members"
_FIELD = "investment_ai:monthly_list:field"
_PREPARING = "investment_ai:monthly_list:preparing"


class NotYet(RuntimeError):
    """What it is chosen by is not good enough. Tried again tomorrow."""


# ── the rule ─────────────────────────────────────────────────────────────────

def parts(worth: Dict[str, float], n: int = SIZE) -> List[List[str]]:
    """In line by what they are worth, cut into parts of equal worth. A company
    counts for one part at most, and the others share what that leaves."""
    line = sorted(worth, key=lambda s: (-worth[s], s))
    whole = sum(worth.values())
    share = {s: worth[s] / whole for s in line}
    while max(share.values()) > 1 / n + 1e-9:
        full = {s for s in line if share[s] >= 1 / n - 1e-9}
        rest = sum(share[s] for s in line if s not in full)
        share = {s: 1 / n if s in full else share[s] * (1 - len(full) / n) / rest for s in line}
    out: List[List[str]] = [[] for _ in range(n)]
    before = 0.0
    for s in line:
        out[min(int((before + share[s] / 2) * n + 1e-9), n - 1)].append(s)
        before += share[s]
    return out


def choose(worth: Dict[str, float], grade: Dict[str, float], held: Iterable[str] = ()) -> List[Tuple[str, int]]:
    """The best of each part, with the number of the part. `held`: the list
    until now."""
    held, got = set(held), []
    for k, part in enumerate(parts(worth)):
        best = sorted(part, key=lambda s: (-grade[s], s))
        stays = [s for s in best[:max(1, -int(-STAYS * len(best) // 1))] if s in held]
        got += [(s, k) for s in (stays or best)[:1]]
    return got


def successor(worth: Dict[str, float], grade: Dict[str, float], part: int, not_these: Iterable[str]) -> Optional[Tuple[str, int]]:
    """The best of a part that may be chosen; where there is none, of the part
    nearest to it, the one with the smaller companies first."""
    cut, no = parts(worth), set(not_these)
    for k in sorted(range(len(cut)), key=lambda k: (abs(k - part), -k)):
        free = [s for s in cut[k] if s not in no]
        if free:
            return min(free, key=lambda s: (-grade[s], s)), k
    return None


def half_year(day: date) -> str:
    """The half-year that a day is in, by its first month: 2027-01 or 2027-07."""
    return f"{day.year}-{'01' if day.month < 7 else '07'}"


def until(month: str) -> str:
    """The last month of the half-year that begins with this one."""
    return f"{month[:5]}{int(month[5:]) + 5:02d}"


def next_session(day: date) -> date:
    """The first weekday after a day, and not New Year's. Near enough to know
    which half-year a list is for."""
    day += timedelta(days=1)
    while day.weekday() > 4 or (day.month, day.day) == (1, 1):
        day += timedelta(days=1)
    return day


def as_it_stands(stocks: List[Dict[str, Any]], changes: Iterable[Any] = ()) -> List[Dict[str, Any]]:
    """The stocks of a list with its replacements in their places. `changes`:
    rows of ListChange, the earliest first."""
    out = list(stocks)
    for c in changes:
        out = [c.stock if x["symbol"] == c.symbol else x for x in out]
    return out


# ── what it is chosen from ───────────────────────────────────────────────────

#: The eleven sectors of the index, by the names our sources use for them.
SECTORS = {
    "technology": "Information Technology", "healthcare": "Health Care", "financial": "Financials", "financial services": "Financials",
    "communication": "Communication Services", "communications": "Communication Services", "consumer cyclical": "Consumer Discretionary",
    "consumer defensive": "Consumer Staples", "industrial": "Industrials", "basic materials": "Materials",
}
#: Two listings of one company, and the one that stands for it.
TWINS = {"GOOG": "GOOGL", "FOX": "FOXA", "NWS": "NWSA"}


async def members(r) -> Dict[str, Dict[str, str]]:
    """The companies of the index, one listing of each: symbol -> name, sector
    and the day on which it was added. When they cannot be read, those of the
    last time within two months."""
    import json
    from app.workers.universe_loader import _fetch_sp500
    got = {x["symbol"]: {"name": x["name"], "sector": x["sector"], "added": x.get("added")} for x in await asyncio.to_thread(_fetch_sp500)}
    if not 480 <= len(got) <= 520:
        raw = await r.get(_MEMBERS)
        if not raw:
            raise NotYet(f"the companies of the index could not be read ({len(got)})")
        got = json.loads(raw)
    else:
        await r.set(_MEMBERS, json.dumps(got), ex=60 * 86400)
    return {s: x for s, x in got.items() if TWINS.get(s) not in got}


@dataclass
class Field:
    """The companies of the index as they stood at the end of a session."""
    day: str
    about: Dict[str, Dict[str, Any]]                # name, sector, exchange, added
    price: Dict[str, float]
    known: Dict[str, Optional[Dict[str, Any]]]      # what each has filed (services/economy.py)
    worth: Dict[str, float]
    grade: Dict[str, float]

    def stock(self, s: str, part: int, warnings: Optional[List[str]], since: str) -> Dict[str, Any]:
        """A stock as it is kept with its list. `rank`: its place by the grade
        among the `of` companies of its part."""
        among = parts(self.worth)[part]
        return {"symbol": s, "name": self.about[s]["name"], "sector": self.about[s]["sector"], "part": part, "of": len(among),
                "rank": 1 + sum(self.grade[x] > self.grade[s] for x in among),
                "grade": round(self.grade[s] * 100), "worth": round(self.worth[s]), "price": round(self.price[s], 2), "since": since, "warnings": warnings}


async def field(now: Optional[datetime] = None, days_old: float = 1.5) -> Field:
    """Everything the rule goes by, after the last session. Free, and some five
    minutes unless the filings were read within `days_old`."""
    import redis.asyncio as aioredis
    from sqlalchemy import select
    from app.core.config import settings
    from app.core.database import AsyncSessionLocal
    from app.db.models.asset import Asset, AssetType
    from app.services import economy
    from app.services.market_data import yahoo_access
    from app.services.market_data.alpaca_service import get_alpaca_service
    from app.services.situation import session_day
    day, feed = session_day(now).isoformat(), get_alpaca_service()
    days = [b["date"] for b in (await feed.get_bars_multi(["SPY"], days=15)).get("SPY") or [] if b["date"] <= day]
    if not days:
        raise NotYet("no prices for the index")
    r = aioredis.from_url(settings.REDIS_URL)
    try:
        index = await members(r)
    finally:
        await r.aclose()
    async with AsyncSessionLocal() as db:
        ours = {s: (sector, exchange) for s, sector, exchange in (await db.execute(select(Asset.symbol, Asset.sector, Asset.exchange).where(
            Asset.symbol.in_(list(index)), Asset.asset_type == AssetType.STOCK))).all()}
    about = {s: {"name": x["name"], "exchange": ours[s][1].value, "added": x.get("added"),
                 "sector": x["sector"] if x["sector"] != "Other" else SECTORS.get((ours[s][0] or "").lower(), ours[s][0] or "Other")}
             for s, x in index.items() if s in ours}
    # As far back as a share count can be from: economy.COUNT_DAYS.
    bars = await feed.get_bars_multi(list(about), days=400, adjustment="split")
    closes = {s: {b["date"]: b["close"] for b in v if b["close"] and b["date"] <= days[-1]} for s, v in bars.items()}
    price = {s: c[days[-1]] for s, c in closes.items() if days[-1] in c}
    if len(price) < MIN_KNOWN * len(index):
        raise NotYet(f"prices for {len(price)} of {len(index)} companies")
    try:
        known = await economy.read(price, days_old * 24)
    except Exception as exc:
        raise NotYet(f"the filings: {exc}")
    raw = await feed.get_bars_multi([s for s, f in known.items() if f], days=400, adjustment="raw")
    counted = {s: economy.BY_HAND[s] * price[s] if s in economy.BY_HAND
               else economy.worth(f, price[s], closes[s], {b["date"]: b["close"] for b in raw.get(s) or []}) for s, f in known.items()}
    lately = (date.fromisoformat(days[-1]) - timedelta(days=45)).isoformat()
    split = {s for s, v in raw.items() if any(b["date"] >= lately and b["close"] and abs(b["close"] / closes[s].get(b["date"], b["close"]) - 1) > 0.01 for b in v)}
    worth = economy.settle(counted, await asyncio.to_thread(yahoo_access.market_caps, list(price)), split)
    if len(worth) < MIN_KNOWN * len(index):
        raise NotYet(f"the worth of {len(worth)} of {len(index)} companies")
    if sum(known.get(s) is not None for s in worth) < MIN_KNOWN * len(worth):
        raise NotYet(f"filings for {sum(known.get(s) is not None for s in worth)} of {len(worth)} companies")
    return Field(days[-1], about, price, known, worth, economy.grades({s: known.get(s) for s in worth}, worth))


# ── choosing, once in half a year ────────────────────────────────────────────

async def latest(db, published: bool = False):
    from sqlalchemy import select
    from app.db.models.monthly_list import MonthlyList as M
    q = select(M).order_by(M.month.desc()).limit(1)
    return (await db.execute(q.where(M.published_at.isnot(None)) if published else q)).scalar_one_or_none()


async def changes_of(db, *months: str) -> List[Any]:
    """What was replaced in these lists, the earliest first."""
    from sqlalchemy import select
    from app.db.models.monthly_list import ListChange
    return list((await db.execute(select(ListChange).where(ListChange.month.in_(months)).order_by(ListChange.id))).scalars())


async def current(db, published: bool = False) -> Tuple[Any, List[Dict[str, Any]], List[Any]]:
    """The newest list, its stocks as it stands, and what was replaced in it."""
    row = await latest(db, published)
    if row is None:
        return None, [], []
    changes = await changes_of(db, row.month)
    return row, as_it_stands(row.stocks, changes), changes


async def _previous(db, month: str) -> Tuple[Any, List[Dict[str, Any]]]:
    """The list before this one, as it ended. Only one that was chosen in the
    same way: of another rule's stocks nothing stays and nothing left."""
    from sqlalchemy import select
    from app.db.models.monthly_list import MonthlyList as M
    row = (await db.execute(select(M).where(M.month < month, M.rule == RULE).order_by(M.month.desc()).limit(1))).scalar_one_or_none()
    return row, as_it_stands(row.stocks, await changes_of(db, row.month)) if row else []


async def _look(names: List[str], exchange: Dict[str, str]) -> Dict[str, Optional[List[str]]]:
    """The dangers of each, as of now."""
    from app.services.market_data.alpaca_service import get_alpaca_service
    bars, gate = await get_alpaca_service().get_bars_multi(names, days=400), asyncio.Semaphore(4)

    async def one(s: str) -> Optional[List[str]]:
        async with gate:
            return await dangers(s, exchange.get(s) or "NYSE", bars.get(s) or [])
    return dict(zip(names, await asyncio.gather(*(one(s) for s in names))))


async def make(now: Optional[datetime] = None) -> Optional[str]:
    """Chooses the list of the half-year that the next session is in, unless
    that was done. A list by an earlier rule that no customer has seen is
    replaced. Returns its month, or None when there was nothing to do. Free:
    prices and public filings."""
    import redis.asyncio as aioredis
    from app.core.config import settings
    from app.core.database import AsyncSessionLocal
    from app.db.models.monthly_list import MonthlyGrades, MonthlyList
    from app.services.situation import session_day
    month = half_year(next_session(session_day(now)))

    def stands(row: Optional[MonthlyList]) -> bool:
        return row is not None and (row.rule == RULE or row.published_at is not None)

    async with AsyncSessionLocal() as db:
        if stands(await db.get(MonthlyList, month)):
            return None
    r = aioredis.from_url(settings.REDIS_URL)
    if not await r.set(_LOCK, "1", nx=True, ex=3600):
        await r.aclose()
        return None
    try:
        f = await field(now)
        async with AsyncSessionLocal() as db:
            _, old = await _previous(db, month)
            seen = (await latest(db, published=True)) is not None
        before = {x["symbol"]: x for x in old}
        got = choose(f.worth, f.grade, before)
        if len(got) < SIZE:
            raise NotYet(f"only {len(got)} stocks could be chosen")
        got.sort(key=lambda x: (-f.grade[x[0]], x[0]))
        warned = await _look([s for s, _ in got], {s: x["exchange"] for s, x in f.about.items()})
        stocks = [{**f.stock(s, part, warned[s], before[s]["since"] if s in before else month), "place": k + 1} for k, (s, part) in enumerate(got)]
        async with AsyncSessionLocal() as db:
            old_row = await db.get(MonthlyList, month)
            if old_row is not None:
                await db.delete(old_row)
                await db.flush()
            db.add(MonthlyList(month=month, chosen_on=date.fromisoformat(f.day), rule=RULE, ranked=len(f.worth), stocks=stocks,
                               published_at=datetime.now(timezone.utc) if seen else None))
            await db.commit()
        logger.info("[monthly list] chosen", month=month, by=f.day, ranked=len(f.worth), new=len({s for s, _ in got} - set(before)))
        try:  # for follow_up. The list stands without it.
            async with AsyncSessionLocal() as db:
                await db.merge(MonthlyGrades(month=month, companies={s: {**x, "worth": f.worth[s]} for s, x in f.known.items() if x and s in f.worth},
                                             filed={}, looked_on=None))
                await db.commit()
        except Exception as exc:
            logger.warning("[monthly list] the grades were not kept", month=month, error=str(exc)[:160])
        return month
    finally:
        await r.delete(_LOCK)
        await r.aclose()


async def choosing() -> Dict[str, Any]:
    """Whether a list or a replacement is being chosen right now, and how many
    of the companies' filings have been read for it ("300/500")."""
    import redis.asyncio as aioredis
    from app.core.config import settings
    from app.services.economy import PROGRESS
    r = aioredis.from_url(settings.REDIS_URL)
    try:
        read = await r.get(PROGRESS)
        return {"choosing": bool(await r.exists(_LOCK)), "read": read.decode() if read else None}
    finally:
        await r.aclose()


# ── replacing one in between ─────────────────────────────────────────────────

class CannotReplace(RuntimeError):
    """Said to the owner as it is."""


async def _candidate(symbol: str, f: Field) -> Tuple[str, Dict[str, Any], Tuple[str, int]]:
    """(the list, the stock that leaves, the one in its place and its part)"""
    from app.core.database import AsyncSessionLocal
    async with AsyncSessionLocal() as db:
        row, stocks, changes = await current(db)
    out = next((x for x in stocks if x["symbol"] == symbol), None)
    if row is None or row.rule != RULE or out is None:
        raise CannotReplace(f"{symbol} is not on the list")
    # What left since the list was chosen does not come back before the next.
    got = successor(f.worth, f.grade, out["part"], {*(x["symbol"] for x in stocks), *(c.symbol for c in changes)})
    if got is None:
        raise CannotReplace("there is no other company to choose")
    return row.month, out, got


async def _kept_field(r, now: Optional[datetime] = None) -> Optional[Field]:
    """What `prepare` has put together since the last session."""
    import json
    from app.services.situation import session_day
    raw = await r.get(_FIELD)
    got = json.loads(raw) if raw else None
    return Field(known={}, **got["field"]) if got and got["for"] == session_day(now).isoformat() else None


async def prepare(now: Optional[datetime] = None) -> None:
    """Everything that `propose` needs, by the filings as last read, if that was
    within ten days. About a minute, so it does not run while someone waits."""
    import json
    import redis.asyncio as aioredis
    from app.core.config import settings
    from app.services.situation import session_day
    r = aioredis.from_url(settings.REDIS_URL)
    try:
        if not await r.set(_PREPARING, "1", nx=True, ex=900):
            return
        try:
            f = await field(now, days_old=10)
            kept = {k: getattr(f, k) for k in ("day", "about", "price", "worth", "grade")}
            await r.set(_FIELD, json.dumps({"for": session_day(now).isoformat(), "field": kept}), ex=3 * 86400)
            await r.delete(_PREPARING)
        except Exception as exc:
            logger.warning("[monthly list] not prepared", error=str(exc)[:200])
            await r.set(_PREPARING, "!" + (str(exc) or type(exc).__name__)[:200], ex=30)  # said once, then it can be tried again
    finally:
        await r.aclose()


async def propose(symbol: str, now: Optional[datetime] = None) -> Optional[Dict[str, Any]]:
    """Which stock would take the place of this one, for the owner to see
    first. None while `prepare` has not put everything together."""
    import redis.asyncio as aioredis
    from app.core.config import settings
    r = aioredis.from_url(settings.REDIS_URL)
    try:
        f = await _kept_field(r, now)
        if f is None:
            said = (await r.get(_PREPARING) or b"").decode()
            if said.startswith("!"):
                raise CannotReplace(said[1:])
            return None
    finally:
        await r.aclose()
    _, out, (s, part) = await _candidate(symbol, f)
    return {"out": {k: out[k] for k in ("symbol", "name", "grade")},
            "in": {"symbol": s, "name": f.about[s]["name"], "grade": round(f.grade[s] * 100), "of": len(parts(f.worth)[part])}}


async def replace(symbol: str, reason: str, detail: Optional[Dict[str, Any]] = None, by: Optional[str] = None,
                  now: Optional[datetime] = None) -> Dict[str, Any]:
    """Takes a stock off the list and puts the best of its part in its place,
    from the next morning on. `by`: the one that the owner was shown; another
    is not taken instead, and its dangers are looked for afterwards
    (look_again). Returns the new stock."""
    import redis.asyncio as aioredis
    from app.core.config import settings
    from app.core.database import AsyncSessionLocal
    from app.db.models.monthly_list import ListChange
    r = aioredis.from_url(settings.REDIS_URL)
    if not await r.set(_LOCK, "1", nx=True, ex=3600):
        await r.aclose()
        raise CannotReplace("a list is being chosen right now")
    try:
        f = await _kept_field(r, now) if by else await field(now)
        if f is None:
            raise CannotReplace("there are newer prices; look again which stock would take its place")
        month, out, (s, part) = await _candidate(symbol, f)
        if by and by != s:
            raise CannotReplace(f"{s} would take its place now, not {by}")
        day = date.fromisoformat(f.day)
        warned = {s: None} if by else await _look([s], {s: f.about[s]["exchange"]})
        stock = {**f.stock(s, part, warned[s], next_session(day).isoformat()[:7]), "place": out["place"], "joined": f.day}
        async with AsyncSessionLocal() as db:
            db.add(ListChange(month=month, day=day, symbol=symbol, stock=stock, reason=reason, detail=detail))
            await db.commit()
        logger.info("[monthly list] replaced", month=month, left=symbol, joined=s, reason=reason, detail=detail)
        return stock
    finally:
        await r.delete(_LOCK)
        await r.aclose()


async def _renamed(stock: Dict[str, Any], ticker: str, month: str, day: str) -> None:
    """The same company under another ticker. Nothing is bought or sold."""
    from app.core.database import AsyncSessionLocal
    from app.db.models.monthly_list import ListChange
    async with AsyncSessionLocal() as db:
        db.add(ListChange(month=month, day=date.fromisoformat(day), symbol=stock["symbol"], stock={**stock, "symbol": ticker}, reason="renamed", detail=None))
        await db.commit()


async def _fell_elsewhere(symbol: str, day: str, before: str) -> Optional[float]:
    """The change of a stock on a day by a second source, as a fraction. None:
    it did not answer."""
    from app.services.market_data.yahoo_service import get_yahoo_service
    try:
        got = await asyncio.wait_for(get_yahoo_service().get_historical_prices(symbol, "1mo"), timeout=60)
        close = {str(d)[:10]: float(v) for d, v in got["Close"].items()}
        return close[day] / close[before] - 1
    except Exception:
        return None


def troubles(stocks: List[Dict[str, Any]], chosen_on: str, closes: Dict[str, Dict[str, float]], days: List[str]) -> Dict[str, Dict[str, Any]]:
    """What may not be able to wait, by the prices alone: {symbol: {"fell": {day,
    before, pct, index}} or {"silent": sessions without a price, "last": its
    last day}}. `closes`: with dividends and splits taken out, and of SPY too.
    `days`: the last sessions. No network."""
    out: Dict[str, Dict[str, Any]] = {}
    for x in stocks:
        c, start = closes.get(x["symbol"]) or {}, x.get("joined") or chosen_on
        for a, b in zip(days, days[1:]):
            if b > start and a in c and b in c:
                own, index = c[b] / c[a] - 1, closes["SPY"][b] / closes["SPY"][a] - 1
                if own - index <= -FELL:
                    out[x["symbol"]] = {"fell": {"day": b, "before": a, "pct": round(own * 100, 1), "index": round(index * 100, 1)}}
                    break
        traded = [d for d in days if d in c]
        if x["symbol"] not in out and traded and traded[-1] != days[-1]:
            out[x["symbol"]] = {"silent": len(days) - 1 - days.index(traded[-1]), "last": traded[-1]}
    return out


async def watch(now: Optional[datetime] = None) -> List[Dict[str, Any]]:
    """After every session: has something happened to one of the 20 that cannot
    wait for the next list? Returns what was done about it. Free."""
    from app.core.database import AsyncSessionLocal
    from app.services.market_data.alpaca_service import get_alpaca_service
    from app.services.situation import session_day
    async with AsyncSessionLocal() as db:
        row, stocks, _ = await current(db)
    if row is None or row.rule != RULE:
        return []
    month, chosen_on, feed = row.month, row.chosen_on.isoformat(), get_alpaca_service()
    bars = await feed.get_bars_multi([*(x["symbol"] for x in stocks), "SPY"], days=20, adjustment="all")
    closes = {s: {b["date"]: b["close"] for b in v if b["close"]} for s, v in bars.items()}
    days = sorted(d for d in closes.get("SPY") or {} if d <= session_day(now).isoformat())
    if len(days) < 5:
        return []
    done: List[Dict[str, Any]] = []
    for s, what in troubles(stocks, chosen_on, closes, days).items():
        fell = what.get("fell")
        if fell:
            if s in await feed.get_splits([s], fell["day"]) or s in await feed.get_spinoffs([s], fell["day"]):
                continue  # nobody lost anything by it
            theirs = await _fell_elsewhere(s, fell["day"], fell["before"])
            if theirs is None or theirs * 100 - fell["index"] > -FELL * 100 * 0.8:
                done.append({"out": s, "unsure": fell, "theirs": theirs})
                continue
            done.append({"out": s, "in": await replace(s, "fell", fell, now=now), "reason": "fell", "detail": fell})
            continue
        fate, ticker = await feed.fate(s, what["last"], days[-1])
        if fate == "renamed" and ticker:
            await _renamed(next(x for x in stocks if x["symbol"] == s), ticker, month, what["last"])
            done.append({"out": s, "in": {"symbol": ticker}, "reason": "renamed", "detail": None})
        elif fate or what["silent"] >= SILENT:
            reason = "bought" if fate == "bought" else "stopped"
            done.append({"out": s, "in": await replace(s, reason, now=now), "reason": reason, "detail": None})
    return done


# ── what to know before going further ────────────────────────────────────────

#: The rules of app/agents/evidence.py, by the names the screens use.
RULES = {
    "Market cap below $500M": "tiny", "Revenue down year on year 3 quarters running": "sales_fall",
    "Three-year average free cash flow negative": "burns_cash", "Dividends above free cash flow": "dividend",
    "Net debt above 4.5x EBITDA": "debt", "Analyst consensus is to sell": "analysts",
}
DANGERS = (*RULES.values(), "loss", "wild", "fell", "pinned")


def price_dangers(bars: List[Dict[str, Any]]) -> List[str]:
    c, h = (np.array([b[k] for b in bars[-YEAR:]], dtype=float) for k in ("close", "high"))
    if len(c) < 70 or not (c > 0).all():
        return []
    move = np.abs(np.diff(np.log(c)))
    out = []
    if move[-60:].mean() >= 0.035:          # on an ordinary day
        out.append("wild")
    if c[-1] <= h.max() * 0.75:
        out.append("fell")
    if np.std(np.diff(np.log(c[-16:]))) < 0.0035:  # as when a price for the whole company was agreed
        out.append("pinned")
    return out


async def dangers(symbol: str, exchange: str, bars: List[Dict[str, Any]]) -> Optional[List[str]]:
    """Computed, not written by a model. None: the filings could not be read,
    which is not the same as nothing to warn of."""
    from app.agents.data_fetcher.agent import get_data_fetcher_agent
    try:
        data = await asyncio.wait_for(get_data_fetcher_agent().fetch_all_data(symbol, exchange), timeout=120)
        if not data.get("rules"):
            return None
        out = [RULES[x["rule"]] for x in data["rules"] if x["status"] == "VIOLATED" and x["rule"] in RULES]
        if ((data.get("company_facts") or {}).get("net_income_ttm") or 0) < 0:
            out.append("loss")
        return out + price_dangers(bars)
    except Exception as exc:
        logger.warning("[monthly list] could not look for dangers", symbol=symbol, error=str(exc)[:160] or type(exc).__name__)
        return None


async def look_again(now: Optional[datetime] = None) -> int:
    """The dangers of the stocks on the list as of now: once in every calendar
    month, and every morning for those whose filings could not be read. Kept
    beside the list, which is not changed. Returns how many were looked at."""
    from sqlalchemy import select
    from app.core.database import AsyncSessionLocal
    from app.db.models.asset import Asset
    from app.db.models.monthly_list import MonthlyGrades
    from app.services.situation import session_day
    day = session_day(now).isoformat()
    async with AsyncSessionLocal() as db:
        row, stocks, _ = await current(db)
        kept = await db.get(MonthlyGrades, row.month) if row else None
        if kept is None:
            return 0
        month, notes, chosen_on = row.month, dict(kept.filed), row.chosen_on.isoformat()

        def due(x: Dict[str, Any]) -> bool:
            at, said = (notes.get(x["symbol"]) or {}).get("warned"), (notes.get(x["symbol"]) or {}).get("warnings", x["warnings"])
            return said is None or (at or x.get("joined") or chosen_on)[:7] != day[:7]
        names = [x["symbol"] for x in stocks if due(x)]
        where = {s: e.value for s, e in (await db.execute(select(Asset.symbol, Asset.exchange).where(Asset.symbol.in_(names)))).all()}
    if not names:
        return 0
    found = {s: w for s, w in (await _look(names, where)).items() if w is not None}
    async with AsyncSessionLocal() as db:
        kept = await db.get(MonthlyGrades, month)
        kept.filed = {**kept.filed, **{s: {**(kept.filed.get(s) or {}), "warnings": w, "warned": day} for s, w in found.items()}}
        await db.commit()
    logger.info("[monthly list] dangers looked at again", month=month, asked=len(names), found=len(found))
    return len(found)


async def follow_up(now: Optional[datetime] = None) -> int:
    """After every session: the stocks of the newest list that have filed since
    it was chosen, graded again. Only what this one company filed is new; the
    other companies and all the prices are those of the day of the choice, so
    that nothing but the filings moves the grade. The list stays as it is.
    Returns how many have filed. Free."""
    import redis.asyncio as aioredis
    from app.core.config import settings
    from app.core.database import AsyncSessionLocal
    from app.db.models.monthly_list import MonthlyGrades
    from app.services import economy
    from app.services.market_data import company_facts as cf
    from app.services.situation import session_day
    day = session_day(now)
    async with AsyncSessionLocal() as db:
        row, stocks, _ = await current(db)
        kept = await db.get(MonthlyGrades, row.month) if row else None
        if kept is None or kept.looked_on == day or row.rule != RULE:
            return 0
        month, companies, filed = row.month, kept.companies, dict(kept.filed)
        # One that joined later was graded by all that it had filed by then.
        since = {x["symbol"]: x.get("joined") or "" for x in stocks if x["symbol"] in companies}
    worth = {s: f["worth"] for s, f in companies.items()}
    found: Dict[str, Dict[str, Any]] = {}
    failed: List[str] = []
    r = aioredis.from_url(settings.REDIS_URL)
    try:
        async with cf.client() as client:
            for s in since:
                try:
                    facts = await cf.fetch(client, r, s)
                    new = await asyncio.to_thread(economy.figures, facts) if facts else None
                except Exception as exc:
                    failed.append(s)
                    logger.info("[monthly list] filings not read", symbol=s, error=str(exc)[:120])
                    continue
                last = (filed.get(s) or {}).get("day") or max(companies[s]["filed"] or "", since[s])
                if new and (new["filed"] or "") > last:
                    found[s] = {"day": new["filed"], "grade": round(economy.grades({**companies, s: new}, worth)[s] * 100)}
                    # So that the explanation is written again this morning too.
                    await r.delete(cf.CACHE_KEY.format(symbol=cf._norm(s)))
                await asyncio.sleep(0.15)  # the SEC allows ten requests a second
    finally:
        await r.aclose()
    async with AsyncSessionLocal() as db:
        kept = await db.get(MonthlyGrades, month)
        kept.filed = {**kept.filed, **{s: {**(kept.filed.get(s) or {}), **x} for s, x in found.items()}}
        kept.looked_on = None if failed else day  # those are asked for again next hour
        await db.commit()
    logger.info("[monthly list] followed up", month=month, filed=found, failed=failed)
    return len(found)


# ── reading it ───────────────────────────────────────────────────────────────

def as_of_now(stocks: List[Dict[str, Any]], notes: Dict[str, Dict[str, Any]]) -> List[Dict[str, Any]]:
    """The stocks with their grade by what the companies have filed since,
    marked where it is much weaker, and their dangers as last looked at."""
    out = []
    for x in stocks:
        f, was = notes.get(x["symbol"]) or {}, x.get("grade")
        x = {**x, "warnings": f.get("warnings", x["warnings"])}
        if "grade" in f and was is not None and f["day"] > (x.get("joined") or ""):
            x |= {"grade": f["grade"], "weaker": {"day": f["day"], "was": was, "now": f["grade"]} if was - f["grade"] >= WEAKER else None}
        out.append(x)
    return out


async def for_reader(db, user, now: Optional[datetime] = None) -> Dict[str, Any]:
    """The newest list this person may see, as it stands. An admin sees it
    before it is open to customers; a free account sees the first five of it."""
    from sqlalchemy import select
    from app.core.entitlements import entitlements_for
    from app.db.models.monthly_list import MonthlyGrades
    row, stocks, changes = await current(db, published=not user.is_admin)
    if row is None:
        return {"open": False, "preview": bool(user.is_admin), "month": None, "stocks": [], "left": [], "changes": [], "more": 0}
    recent = ((now or datetime.now(timezone.utc)).date() - timedelta(days=FRESH_DAYS)).isoformat()
    whole = entitlements_for(user).recommendation_limit is None
    limit = len(stocks) if whole else FREE
    old, seen = await _previous(db, row.month)
    # What a customer never saw did not leave, and after a while it is no news.
    if old is None or not (user.is_admin or old.published_at) or row.chosen_on.isoformat() < recent:
        seen = []
    here = {x["symbol"] for x in stocks}
    notes = (await db.execute(select(MonthlyGrades.filed).where(MonthlyGrades.month == row.month))).scalar_one_or_none() or {}
    # Who was where: the places of the first five stay the first five.
    told, standing = [], list(row.stocks)
    for c in changes:
        k = next((i for i, x in enumerate(standing) if x["symbol"] == c.symbol), None)
        if k is None:
            continue
        if k < limit and c.day.isoformat() >= recent:
            told.append({"day": c.day.isoformat(), "reason": c.reason, "pct": (c.detail or {}).get("pct"),
                         "out": {"symbol": c.symbol, "name": standing[k]["name"]}, "in": {"symbol": c.stock["symbol"], "name": c.stock["name"]}})
        standing[k] = c.stock
    return {
        "open": row.published_at is not None, "preview": row.published_at is None, "month": row.month, "until": until(row.month) if row.rule == RULE else row.month,
        "chosen_on": row.chosen_on.isoformat(), "size": len(stocks), "of": row.ranked,
        "stocks": [{**x, "new": x["joined"] >= recent if x.get("joined") else bool(seen) and x["since"] == row.month}
                   for x in as_of_now(stocks[:limit], notes)],
        "more": len(stocks) - min(limit, len(stocks)), "changes": told[::-1],
        "left": [{"symbol": x["symbol"], "name": x["name"]} for x in seen[:len(seen) if whole else FREE] if x["symbol"] not in here],
    }


async def visible(db, user) -> set:
    """The stocks of the list this person sees."""
    return {x["symbol"] for x in (await for_reader(db, user))["stocks"]}


async def to_explain(db) -> Dict[str, set]:
    """The stocks of the newest list and the languages to explain them in: of
    all customers, or while it is not open to them, of the admins."""
    from sqlalchemy import select
    from app.core.languages import normalize
    from app.db.models.user import User
    row, stocks, _ = await current(db)
    if row is None:
        return {}
    q = select(User.preferred_language).where(User.is_active == True).distinct()  # noqa: E712
    if row.published_at is None:
        q = q.where(User.is_admin == True)  # noqa: E712
    languages = {normalize(x) for x in (await db.execute(q)).scalars()}
    return {x["symbol"]: set(languages) for x in stocks}


# ── how it does ──────────────────────────────────────────────────────────────

def month_by_month(lists: List[Dict[str, Any]], bars: Dict[str, Any], today: Optional[date] = None) -> Dict[str, Any]:
    """Every list bought in equal parts at the open of the morning after it was
    chosen and held until the next one's, beside the S&P 500 over the same
    days, told by calendar months. In between the parts go where their prices
    take them. One that is replaced is sold at the next open and the other
    bought with that money. Dividends count on both sides, costs on ours.
    `lists`: {month, after, stocks, changes: [{after, symbol, stock, costs}]},
    the oldest first. `bars`: symbol -> Series, and SPY."""
    spy = bars["SPY"]
    days = [str(d) for d in spy.dates]
    ahead = lambda day: int(np.searchsorted(spy.dates, day, side="right"))  # noqa: E731  the first session after a day

    def at_open(s: Any, k: int) -> Optional[float]:
        """Of session k; where it did not open, the last price before."""
        i = int(np.searchsorted(s.dates, days[k]))
        if i < len(s.dates) and s.dates[i] == days[k] and s.o[i]:
            return float(s.o[i])
        return float(s.c[i - 1]) if i else None

    def path(s: Any, a: int, b: int) -> np.ndarray:
        """The closes of sessions a to b - 1. A stock whose trading stopped
        keeps its last price."""
        return s.c[np.maximum(np.searchsorted(s.dates, spy.dates[a:b], side="right") - 1, 0)]

    first = next((ahead(x["after"]) for x in lists if ahead(x["after"]) < len(days)), None)
    if first is None:
        return {"months": [], "line": [], "ours": 0.0, "index": 0.0, "won": 0, "closed": 0, "worst": None, "warned": None, "clear": None}
    money, line = 1.0, np.full(len(days), np.nan)
    held: Dict[str, float] = {}         # what each is worth at the open of the day on which a list ends
    legs: List[Dict[str, Any]] = []     # one stock from a day to another: {stock, a, b, buy, sell}
    new, unpriced, begun = {}, {}, {}
    for n, x in enumerate(lists):
        a = ahead(x["after"])
        if a >= len(days):              # its first morning is still ahead
            break
        b = min(ahead(lists[n + 1]["after"]) if n + 1 < len(lists) else len(days), len(days))
        month = days[a][:7]
        stocks = [s for s in x["stocks"] if s["symbol"] in bars and at_open(bars[s["symbol"]], a)]
        if not stocks or b <= a:
            continue
        whole = sum(held.values()) or money
        now = {s["symbol"]: 1 / len(stocks) for s in stocks}
        traded = sum(abs(now.get(s, 0) - held.get(s, 0) / whole) for s in {*now, *held})
        money = whole * (1 - COST * traded)
        new[month] = new.get(month, 0) + len(set(now) - set(held))
        unpriced[month] = unpriced.get(month, 0) + len(x["stocks"]) - len(stocks)
        begun[month] = a
        places = [{"stock": s, "a": a, "money": money / len(stocks)} for s in stocks]
        value, done = np.zeros(b - a), []
        for c in sorted(x.get("changes") or [], key=lambda c: c["after"]):
            k, p = ahead(c["after"]), next((p for p in places if p["stock"]["symbol"] == c["symbol"]), None)
            s = bars.get(c["stock"]["symbol"])
            if p is None or s is None or not p["a"] <= k < b or not at_open(s, k):
                continue
            places.remove(p)
            sold = at_open(bars[p["stock"]["symbol"]], k)
            done.append({**p, "b": k, "sell": sold})
            kept = p["money"] * sold / at_open(bars[p["stock"]["symbol"]], p["a"])
            places.append({"stock": c["stock"], "a": k, "money": kept * ((1 - COST) ** 2 if c.get("costs", True) else 1)})
            if c.get("costs", True):
                new[days[k][:7]] = new.get(days[k][:7], 0) + 1
        held = {}
        for p in (*done, *places):
            s, end = bars[p["stock"]["symbol"]], p.get("b", b)
            buy = at_open(s, p["a"])
            value[p["a"] - a:end - a] += p["money"] * path(s, p["a"], end) / buy
            if "b" not in p:
                last = at_open(s, b) if b < len(days) else float(path(s, b - 1, b)[0])
                held[p["stock"]["symbol"]] = p["money"] * last / buy
            legs.append({"stock": p["stock"], "a": p["a"], "b": end, "buy": buy, "sell": p.get("sell") or (at_open(s, b) if b < len(days) else None)})
        line[a:b] = value
    index = spy.c / spy.o[first]
    months, pairs = [], []
    for month in sorted({d[:7] for d in days[first:]}):
        i = [k for k in range(first, len(days)) if days[k][:7] == month]
        a, z = i[0], i[-1]
        if np.isnan(line[z]):
            continue
        was, index_was = (line[a - 1], index[a - 1]) if a > first else (1.0, 1.0)
        single = []
        for x in legs:
            # A list that ended with the month before still held the night.
            if x["a"] > z or x["b"] <= a or x["b"] == a + 1 and x["a"] < a and begun.get(month) == x["b"]:
                continue
            s = bars[x["stock"]["symbol"]]
            start = x["buy"] if x["a"] >= a else float(path(s, a - 1, a)[0])
            single.append((x["stock"], (x["sell"] if x["b"] <= z and x["sell"] else float(path(s, z, z + 1)[0])) / start, x["b"] <= z))
        gained, market = line[z] / was - 1, index[z] / index_was - 1
        closed = z < len(days) - 1 or bool(today) and today.isoformat()[:7] > month
        pairs += [(stock.get("warnings"), (v - 1 - market) * 100) for stock, v, _ in single]
        months.append({"month": month, "from": days[a], "to": days[z], "closed": closed, "ours": round(float(gained) * 100, 1), "index": round(float(market) * 100, 1),
                       "changes": new.get(month, 0), "unpriced": unpriced.get(month, 0), "renewed": month in begun,
                       "stocks": sorted(({"symbol": stock["symbol"], "ours": round((v - 1) * 100, 1), "warnings": stock.get("warnings"), "left": left}
                                         for stock, v, left in single), key=lambda z: -z["ours"])})
    good = [k for k in range(first, len(days)) if not np.isnan(line[k])]
    step = max(1, len(good) // 120)
    pct = lambda v: round((float(v) - 1) * 100, 2)  # noqa: E731

    def group(gaps: List[float]) -> Optional[Dict[str, float]]:
        return {"n": len(gaps), "gap": round(float(np.mean(gaps)), 1)} if gaps else None
    over = [m for m in months if m["closed"]]
    worst = min(months, key=lambda m: m["ours"]) if months else None
    return {
        "months": months, "line": [{"day": days[k], "ours": pct(line[k]), "index": pct(index[k])} for k in sorted({*good[::step], *good[-1:]})],
        "ours": pct(line[good[-1]]), "index": pct(index[good[-1]]), "won": sum(m["ours"] > m["index"] for m in over), "closed": len(over),
        "worst": {k: worst[k] for k in ("month", "ours", "index")} if worst else None,
        "warned": group([g for w, g in pairs if w]), "clear": group([g for w, g in pairs if w == []]),
    }


def last_missed(created: datetime) -> date:
    """The last day whose opening was over when a list was made. Made in the
    middle of a session, it must not be credited with that morning's prices."""
    from zoneinfo import ZoneInfo
    ny = (created if created.tzinfo else created.replace(tzinfo=timezone.utc)).astimezone(ZoneInfo("America/New_York"))
    return ny.date() if (ny.hour, ny.minute) >= (9, 30) else ny.date() - timedelta(days=1)


#: The last answer of results(), what it was made of, and when. Every reader
#: gets the same numbers, and the prices behind them change slowly.
_kept: Dict[str, Any] = {}
KEEP_SECONDS = 600
_counting = asyncio.Lock()


async def results(db) -> Dict[str, Any]:
    from sqlalchemy import select
    from app.db.models.monthly_list import MonthlyList as M
    rows = (await db.execute(select(M).where(M.rule == RULE).order_by(M.month))).scalars().all()
    changes = await changes_of(db, *(x.month for x in rows))
    # Gives the connection back: the prices can take a while to load.
    await db.commit()
    of = [*((x.month, x.created_at) for x in rows), *(c.id for c in changes)]
    async with _counting:   # many may ask at once, and one count serves them all
        if _kept.get("of") != of or time.monotonic() - _kept["at"] >= KEEP_SECONDS:
            answer = await _count(rows, changes)
            _kept.update(of=of, at=time.monotonic(), answer=answer)
        return _kept["answer"]


def as_lists(rows, changes=()) -> List[Dict[str, Any]]:
    """What was stored, as month_by_month takes it."""
    after = lambda x, day: max(day, last_missed(x.created_at)).isoformat()  # noqa: E731
    return [{"month": x.month, "after": after(x, x.chosen_on), "stocks": x.stocks,
             "changes": [{"after": after(c, c.day), "symbol": c.symbol, "stock": c.stock, "costs": c.reason != "renamed"} for c in changes if c.month == x.month]}
            for x in rows]


async def bars_of(several: Iterable[List[Dict[str, Any]]]) -> Dict[str, Any]:
    """The prices of every stock that was ever on one of these lists, and the
    index, from before the first of them on."""
    from app.services.duel import load_prices
    # The last day on which its ticker was its own there, and "" for one that is still held.
    asof: Dict[str, str] = {}
    for lists in several:
        for n, x in enumerate(lists):
            until = lists[n + 1]["after"] if n + 1 < len(lists) else ""
            for stock in (*x["stocks"], *(c["stock"] for c in x["changes"])):
                s, left = stock["symbol"], next((c["after"] for c in x["changes"] if c["symbol"] == stock["symbol"]), until)
                asof[s] = max(left, asof.get(s, left)) if left and asof.get(s, left) else ""
    first = min(x["after"] for lists in several for x in lists[:1])
    span = (date.today() - date.fromisoformat(first)).days + 20
    bars = await load_prices(sorted(asof), span)
    gone = {s: day for s, day in asof.items() if s not in bars and day}
    if gone:
        try:
            bars = {**await load_prices(list(gone), span, asof=gone), **bars}
        except Exception as exc:  # shown as stocks without a price
            logger.info("[monthly list] no prices under the old names", symbols=list(gone), error=str(exc)[:120])
    return bars


async def _count(rows, changes=()) -> Dict[str, Any]:
    lists = as_lists(rows, changes)
    return month_by_month(lists, await bars_of([lists]) if lists else {"SPY": _Nothing}, datetime.now(timezone.utc).date())


async def results_for(db, user) -> Optional[Dict[str, Any]]:
    """The results for someone who has the list; None for one who has not. A
    free account is not told which stocks: it sees five of them."""
    from app.core.entitlements import entitlements_for
    if await latest(db, published=not user.is_admin) is None:
        return None
    got = await results(db)
    if entitlements_for(user).recommendation_limit is None:
        return got
    return {**got, "months": [{**m, "stocks": []} for m in got["months"]]}


class _Nothing:
    dates = np.array([], dtype=str)


# ── the morning's round ──────────────────────────────────────────────────────

async def _tell_admin(r, once: str, text: str, hours: int = 20) -> None:
    from app.services.notifications.telegram_service import get_telegram_service
    try:
        if await r.set(f"investment_ai:monthly_list:{once}", "1", ex=hours * 3600, nx=True):
            await get_telegram_service().send_admin_alert(text)
    except Exception as exc:
        logger.warning("[monthly list] admin not told", error=str(exc)[:120])


#: Why a stock was replaced, for the admin.
WHY = {"bought": "החברה נקנתה", "stopped": "המניה הפסיקה להיסחר", "fell": "נפילה חדה ביום אחד", "renamed": "החברה שינתה סימול", "owner": "לבקשתך"}


def said_of(x: Dict[str, Any]) -> str:
    """One thing that `watch` did, for the admin."""
    if x.get("unsure"):
        f = x["unsure"]
        return (f"⚠️ <b>{x['out']} ירדה {abs(f['pct'])}% ב־{f['day'][8:]}.{f['day'][5:7]}, ומקור שני לא אישר את זה</b>\n"
                "היא נשארה ברשימת ה־20. אפשר להחליף אותה בלוח הניהול.")
    if x["reason"] == "renamed":
        return f"🔤 <b>{x['out']} נקראת עכשיו {x['in']['symbol']}</b>\nהיא נשארה ברשימת ה־20 בסימול החדש."
    fell = f": {abs(x['detail']['pct'])}%, כשהמדד {x['detail']['index']:+}%" if x.get("detail") else ""
    return f"🔁 <b>הוחלפה מניה ברשימת ה־20</b>\n{x['in']['symbol']} ({html.escape(x['in']['name'])}) נכנסה במקום {x['out']}. הסיבה: {WHY[x['reason']]}{fell}."


async def job_monthly_list() -> None:
    """Every morning after a session. A new list is explained right away, and
    the owner hears of one that is still closed. Once the half-year has its
    list, its stocks are watched and followed up."""
    import redis.asyncio as aioredis
    from app.core.config import settings
    from app.core.database import AsyncSessionLocal
    from app.db.models.monthly_list import MonthlyList
    from app.services.explanations import job_explanations
    r = aioredis.from_url(settings.REDIS_URL)
    try:
        try:
            month = await make()
        except Exception as exc:
            logger.error("[monthly list] not chosen", error=str(exc)[:200])
            await _tell_admin(r, "failed", f"⚠️ <b>רשימת ה־20 החדשה עוד לא נבחרה</b>\n{html.escape(str(exc)[:200])}\nהמערכת תנסה שוב לבד.")
            return
        if month:
            async with AsyncSessionLocal() as db:
                new = await db.get(MonthlyList, month)
            if new is not None and new.published_at is None:
                await _tell_admin(r, f"chosen:{month}", "⭐ <b>רשימת ה־20 החדשה נבחרה</b>\nכרגע רק אתה רואה אותה. בלוח הניהול יש כפתור ״פתח ללקוחות״.", hours=30 * 24)
            await job_explanations()
            return
        joined = False
        try:
            for x in await watch():
                joined |= bool(x.get("in")) and x.get("reason") != "renamed"
                once = f"watch:{x['out']}:{x['unsure']['day'] if x.get('unsure') else x['in']['symbol']}"
                await _tell_admin(r, once, said_of(x), hours=30 * 24)
        except Exception as exc:
            logger.error("[monthly list] the stocks were not watched", error=str(exc)[:200])
            await _tell_admin(r, "watch_failed", f"⚠️ <b>בדיקת החירום של רשימת ה־20 נכשלה</b>\n{html.escape(str(exc)[:200])}\nהמערכת תנסה שוב לבד.")
        for step in (follow_up, look_again):
            try:
                await step()
            except Exception as exc:
                logger.warning("[monthly list] a morning's look failed", step=step.__name__, error=str(exc)[:160])
        if joined:
            await job_explanations()
    finally:
        await r.aclose()


async def after_replacing() -> None:
    """What the owner does not wait for: the dangers and the explanation of a
    stock that has just joined."""
    from app.services.explanations import job_explanations
    try:
        await look_again()
    except Exception as exc:
        logger.warning("[monthly list] the new stock was not looked at", error=str(exc)[:160])
    await job_explanations()


async def job_weekly_filings() -> None:
    """What every company of the index has filed, read once a week, so that the
    owner sees at once who would take a stock's place. Free."""
    import redis.asyncio as aioredis
    from app.core.config import settings
    from app.services import economy
    r = aioredis.from_url(settings.REDIS_URL)
    try:
        await economy.read(await members(r), hours=24)
    except Exception as exc:
        logger.warning("[monthly list] the week's filings were not read", error=str(exc)[:200])
    finally:
        await r.aclose()
