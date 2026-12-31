"""The stocks of the month: worth a look, not a recommendation to buy.

The S&P 500 and the S&P 400, ranked by two things in equal parts: how much a
stock rose over the year up to a month ago, and how sound the company is by
its filings (services/economy.py). The first 20 of them, at most four of a
sector, one listing of a company. Chosen once a month by the closing prices of
its first session. A stock stays for as long as it is among the first 40.

The rule is the second. The first went by the rise alone. Over 2019 to 2026,
after costs, the rise alone was 2.1% a year ahead of the index and both
together 1.1%, which is no real difference; but together it was steadier
(-10% against the index in its worst year, not -19%) and held almost no
company that loses money. It was settled on 29.12.2026, before a single list
was counted, and is not to be tuned by what it would have done: 166 other
measures, and models that learned from all of them, added nothing that lasted.
Over 2012 to 2018, looked at only afterwards and on the six in ten companies
that still have data, it was some 2% a year behind the index. Whether the list
is worth anything is counted from the settling on.

  rank, blend, choose    the rule. No network.
  make        the list of the month, once
  dangers     what to know about a stock before going further
  follow_up   what its stocks have filed since, and what that did to the grade
  for_reader  what a customer sees
  results     every list of this rule against the S&P 500, month by month
  announce    tells each customer once that a new list is out
"""
from __future__ import annotations

import asyncio
import html
import time
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List, Optional, Tuple

import numpy as np
import structlog

logger = structlog.get_logger()

RULE = 2
SIZE, PER_SECTOR, STAYS = 20, 4, 40
MONTH, YEAR = 21, 252           # sessions
MIN_PRICE = 1.0
#: Below this share of the stocks with a price, the feed failed and the list
#: waits for the next morning: it is kept for a month.
MIN_PRICED = 0.95
#: And of the companies with current filings. A few file none.
MIN_GRADED = 0.85
FREE = 5                        # how many of them a free account sees
COST = 0.002                    # of the sum, for each purchase and each sale
WEAKER = 20                     # points off the grade by new filings that are worth a mark
_LOCK = "investment_ai:monthly_list:lock"


class NotYet(RuntimeError):
    """The prices are not good enough to choose by. Tried again tomorrow."""


# ── the rule ─────────────────────────────────────────────────────────────────

def rank(closes: Dict[str, Dict[str, float]], days: List[str]) -> List[Tuple[str, float]]:
    """(symbol, rise in percent), the highest first. `days`: the sessions of the
    market up to the day of choice. A stock must have traded on the three days
    it is judged by, so a company that is less than a year old is not ranked."""
    if len(days) <= YEAR:
        raise NotYet(f"only {len(days)} sessions of the index")
    today, month_ago, year_ago = days[-1], days[-1 - MONTH], days[-1 - YEAR]
    out = [(s, (c[month_ago] / c[year_ago] - 1) * 100) for s, c in closes.items()
           if c.get(today, 0) >= MIN_PRICE and c.get(month_ago) and c.get(year_ago)]
    return sorted(out, key=lambda x: (-x[1], x[0]))


def blend(risen: List[Tuple[str, float]], grade: Dict[str, float]) -> List[str]:
    """Best first: the place by the rise and the grade of the company, added.
    Without a grade, one in the middle."""
    n = len(risen)
    # `risen` is the highest first; ties go by name, as everywhere here.
    by_rise = {s: (i + 0.5) / n for i, (_, s) in enumerate(sorted((x, s) for s, x in risen))}
    return sorted(by_rise, key=lambda s: (-(by_rise[s] + grade.get(s, 0.5)), s))


def choose(ranked: List[str], sector: Dict[str, str], company: Dict[str, str], before: Iterable[str] = ()) -> List[str]:
    """`ranked`: best first. `before`: the previous list, in its order."""
    out: List[str] = []
    per: Dict[str, int] = {}
    seen: set = set()
    near = set(ranked[:STAYS])
    for s in [s for s in before if s in near] + list(ranked):
        group, issuer = sector.get(s) or "?", company.get(s) or s
        if s in out or issuer in seen or per.get(group, 0) >= PER_SECTOR:
            continue
        out.append(s)
        seen.add(issuer)
        per[group] = per.get(group, 0) + 1
        if len(out) == SIZE:
            break
    return out


# ── choosing the month's stocks ──────────────────────────────────────────────

#: The eleven sectors of the index, by the names our sources use for them.
SECTORS = {
    "technology": "Information Technology", "healthcare": "Health Care", "financial": "Financials", "financial services": "Financials",
    "communication": "Communication Services", "communications": "Communication Services", "consumer cyclical": "Consumer Discretionary",
    "consumer defensive": "Consumer Staples", "industrial": "Industrials", "basic materials": "Materials",
}


def _index_sectors() -> Dict[str, str]:
    """As the index itself files each company. Blocking. Empty if unreachable."""
    from app.workers.universe_loader import _fetch_sp400, _fetch_sp500
    return {x["symbol"]: x["sector"] for x in (*_fetch_sp400(), *_fetch_sp500()) if x["sector"] != "Other"}


def _year_elsewhere(symbol: str) -> Optional[float]:
    """The change over a year by a second source, as a fraction. Blocking."""
    from app.services.market_data import yahoo_access
    try:
        got = yahoo_access.info(symbol).get("52WeekChange")
        return float(got) if got is not None else None
    except Exception:
        return None


async def _checked(ranked: List[str], sector, company, before, closes, days) -> Tuple[List[str], List[str]]:
    """The choice, without a stock whose rise is a split that the price feed
    missed: its year by a second source must be about the same. It would lead
    the list, in front of everyone, for a month."""
    wrong: List[str] = []
    asked: Dict[str, bool] = {}
    answered = 0
    for _ in range(4):
        got = choose([s for s in ranked if s not in wrong], sector, company, before)
        new = [s for s in got if s not in asked]
        for s, theirs in zip(new, await asyncio.gather(*(asyncio.to_thread(_year_elsewhere, s) for s in new))):
            ours = closes[s][days[-1]] / closes[s][days[-1 - YEAR]]
            answered += theirs is not None
            asked[s] = theirs is None or theirs <= -1 or 0.75 <= ours / (1 + theirs) <= 1.33
        bad = [s for s in got if not asked[s]]
        if not bad:
            logger.info("[monthly list] years compared with a second source", stocks=len(asked), answered=answered)
            return got, wrong
        wrong += bad
    raise NotYet(f"prices that another source does not confirm: {', '.join(wrong)}")


async def latest(db, published: bool = False):
    from sqlalchemy import select
    from app.db.models.monthly_list import MonthlyList as M
    q = select(M).order_by(M.month.desc()).limit(1)
    return (await db.execute(q.where(M.published_at.isnot(None)) if published else q)).scalar_one_or_none()


async def make(now: Optional[datetime] = None) -> Optional[str]:
    """Chooses this month's stocks unless that was done. A list by an earlier
    rule that no customer has seen is replaced. Returns the month, or None when
    there was nothing to do. Free: prices and public filings."""
    import redis.asyncio as aioredis
    from sqlalchemy import select
    from app.core.config import settings
    from app.core.database import AsyncSessionLocal
    from app.db.models.asset import Asset, AssetType
    from app.db.models.monthly_list import MonthlyGrades, MonthlyList
    from app.services import economy
    from app.services.market_data.alpaca_service import get_alpaca_service
    from app.services.situation import session_day

    def stands(row: Optional[MonthlyList]) -> bool:
        return row is not None and (row.rule == RULE or row.published_at is not None)

    day = session_day(now)
    async with AsyncSessionLocal() as db:
        if stands(await db.get(MonthlyList, day.isoformat()[:7])):
            return None
        rows = (await db.execute(select(Asset.symbol, Asset.name, Asset.sector, Asset.cik, Asset.exchange).where(
            Asset.in_universe == True, Asset.asset_type == AssetType.STOCK, Asset.symbol.notlike("%.TA"))  # noqa: E712
            .order_by(Asset.symbol))).all()
    if not rows:
        raise NotYet("no stocks in the universe")
    r = aioredis.from_url(settings.REDIS_URL)
    if not await r.set(_LOCK, "1", nx=True, ex=3600):
        await r.aclose()
        return None
    try:
        feed = get_alpaca_service()
        spy = (await feed.get_bars_multi(["SPY"], days=400, adjustment="split")).get("SPY") or []
        days = [b["date"] for b in spy if b["date"] <= day.isoformat()]
        if not days:
            raise NotYet("no prices for the index")
        month = days[-1][:7]
        async with AsyncSessionLocal() as db:  # a holiday: the month's first session is still ahead
            if stands(await db.get(MonthlyList, month)):
                return None
            # Its stocks stay on the list if they are among the first 40, so
            # it has to be one that was chosen in the same way.
            previous = (await db.execute(select(MonthlyList).where(MonthlyList.month < month, MonthlyList.rule == RULE)
                                         .order_by(MonthlyList.month.desc()).limit(1))).scalar_one_or_none()
            seen = (await latest(db, published=True)) is not None
        about = {x.symbol: x for x in rows}
        bars = await feed.get_bars_multi(list(about), days=400, adjustment="split")
        closes = {s: {b["date"]: b["close"] for b in v if b["close"]} for s, v in bars.items()}
        priced = sum(days[-1] in c for c in closes.values())
        if priced < MIN_PRICED * len(about):
            raise NotYet(f"prices for {priced} of {len(about)} stocks")

        filed = await asyncio.to_thread(_index_sectors)
        sector = {s: filed.get(s) or SECTORS.get((x.sector or "").lower(), x.sector or "Other") for s, x in about.items()}
        risen = rank(closes, days)
        try:
            known = await economy.read([s for s, _ in risen])
        except Exception as exc:
            raise NotYet(f"the filings: {exc}")
        # As far back as a share count can be from: economy.COUNT_DAYS.
        raw = await feed.get_bars_multi([s for s, f in known.items() if f], days=400, adjustment="raw")
        value = {s: economy.worth(f, closes[s][days[-1]], closes[s], {b["date"]: b["close"] for b in raw.get(s) or []}) for s, f in known.items()}
        grade = economy.grades(known, value)
        if len(grade) < MIN_GRADED * len(risen):
            raise NotYet(f"filings for {len(grade)} of {len(risen)} companies")
        ranked = blend(risen, grade)
        before = {x["symbol"]: x for x in previous.stocks} if previous else {}
        got, wrong = await _checked(ranked, sector, {s: x.cik for s, x in about.items() if x.cik}, before, closes, days)
        if len(got) < SIZE:
            raise NotYet(f"only {len(got)} stocks could be chosen")

        place, rise = {s: i + 1 for i, s in enumerate(ranked)}, dict(risen)
        gate = asyncio.Semaphore(4)

        async def look(s: str) -> Optional[List[str]]:
            async with gate:
                return await dangers(s, about[s].exchange.value, bars[s])
        warned = dict(zip(got, await asyncio.gather(*(look(s) for s in got))))
        stocks = [{"symbol": s, "name": about[s].name, "sector": sector[s], "place": place[s], "rise": round(rise[s], 1),
                   "grade": round(grade[s] * 100) if s in grade else None, "price": round(closes[s][days[-1]], 2), "since": before[s]["since"] if s in before else month,
                   "warnings": warned[s]} for s in sorted(got, key=place.get)]
        async with AsyncSessionLocal() as db:
            old = await db.get(MonthlyList, month)
            if old is not None:
                await db.delete(old)
                await db.flush()
            db.add(MonthlyList(month=month, chosen_on=date.fromisoformat(days[-1]), rule=RULE, ranked=len(ranked), stocks=stocks,
                               published_at=datetime.now(timezone.utc) if seen else None))
            await db.commit()
        logger.info("[monthly list] chosen", month=month, by=days[-1], ranked=len(ranked), new=len(set(got) - set(before)), wrong_prices=wrong)
        try:  # for follow_up. The list stands without it.
            async with AsyncSessionLocal() as db:
                await db.merge(MonthlyGrades(month=month, companies={s: {**f, "worth": value.get(s)} for s, f in known.items() if f},
                                             filed={}, looked_on=None))
                await db.commit()
        except Exception as exc:
            logger.warning("[monthly list] the grades were not kept", month=month, error=str(exc)[:160])
        return month
    finally:
        await r.delete(_LOCK)
        await r.aclose()


async def choosing() -> Dict[str, Any]:
    """Whether a list is being chosen right now, and how many of the companies'
    filings have been read for it ("300/900")."""
    import redis.asyncio as aioredis
    from app.core.config import settings
    from app.services.economy import PROGRESS
    r = aioredis.from_url(settings.REDIS_URL)
    try:
        read = await r.get(PROGRESS)
        return {"choosing": bool(await r.exists(_LOCK)), "read": read.decode() if read else None}
    finally:
        await r.aclose()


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


async def ask_again(now: Optional[datetime] = None) -> int:
    """Filings that could not be read when the list was chosen, asked for again
    in its first days. The only thing about a list that is ever filled in."""
    from sqlalchemy import select
    from app.core.database import AsyncSessionLocal
    from app.db.models.asset import Asset
    from app.services.market_data.alpaca_service import get_alpaca_service
    async with AsyncSessionLocal() as db:
        row = await latest(db)
        missing = [x["symbol"] for x in row.stocks if x["warnings"] is None] if row else []
        if not missing or ((now or datetime.now(timezone.utc)).date() - row.chosen_on).days > 7:
            return 0
        month, day = row.month, row.chosen_on.isoformat()
        where = {s: e.value for s, e in (await db.execute(select(Asset.symbol, Asset.exchange).where(Asset.symbol.in_(missing)))).all()}
    bars = await get_alpaca_service().get_bars_multi(missing, days=420)
    found = {s: await dangers(s, where.get(s, "NYSE"), [b for b in bars.get(s) or [] if b["date"] <= day]) for s in missing}
    found = {s: w for s, w in found.items() if w is not None}
    if found:
        from app.db.models.monthly_list import MonthlyList
        async with AsyncSessionLocal() as db:
            row = await db.get(MonthlyList, month)
            row.stocks = [{**x, "warnings": found.get(x["symbol"], x["warnings"])} for x in row.stocks]
            await db.commit()
    logger.info("[monthly list] dangers asked for again", month=month, missing=len(missing), found=len(found))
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
        row = await latest(db)
        kept = await db.get(MonthlyGrades, row.month) if row else None
        if kept is None or kept.looked_on == day:
            return 0
        month, companies, filed = row.month, kept.companies, dict(kept.filed)
        names = [x["symbol"] for x in row.stocks if x["symbol"] in companies]
    worth = {s: f["worth"] for s, f in companies.items()}
    found: Dict[str, Dict[str, Any]] = {}
    failed: List[str] = []
    r = aioredis.from_url(settings.REDIS_URL)
    try:
        async with cf.client() as client:
            for s in names:
                try:
                    facts = await cf.fetch(client, r, s)
                    new = await asyncio.to_thread(economy.figures, facts) if facts else None
                except Exception as exc:
                    failed.append(s)
                    logger.info("[monthly list] filings not read", symbol=s, error=str(exc)[:120])
                    continue
                last = (filed.get(s) or {}).get("day") or companies[s]["filed"] or ""
                if new and (new["filed"] or "") > last:
                    found[s] = {"day": new["filed"], "grade": round(economy.grades({**companies, s: new}, worth)[s] * 100)}
                    # So that the explanation is written again this morning too.
                    await r.delete(cf.CACHE_KEY.format(symbol=cf._norm(s)))
                await asyncio.sleep(0.15)  # the SEC allows ten requests a second
    finally:
        await r.aclose()
    async with AsyncSessionLocal() as db:
        kept = await db.get(MonthlyGrades, month)
        kept.filed = {**filed, **found}
        kept.looked_on = None if failed else day  # those are asked for again next hour
        await db.commit()
    logger.info("[monthly list] followed up", month=month, filed=found, failed=failed)
    return len(found)


# ── reading it ───────────────────────────────────────────────────────────────

async def for_reader(db, user) -> Dict[str, Any]:
    """The newest list this person may see. An admin sees it before it is open
    to customers; a free account sees the first five of it."""
    from sqlalchemy import select
    from app.core.entitlements import entitlements_for
    from app.db.models.monthly_list import MonthlyGrades, MonthlyList as M
    row = await latest(db, published=not user.is_admin)
    if row is None:
        return {"open": False, "preview": bool(user.is_admin), "month": None, "stocks": [], "left": [], "more": 0}
    whole = entitlements_for(user).recommendation_limit is None
    shown = row.stocks if whole else row.stocks[:FREE]
    old = (await db.execute(select(M).where(M.month < row.month).order_by(M.month.desc()).limit(1))).scalar_one_or_none()
    # What a customer never saw did not leave.
    seen = old.stocks if old and (user.is_admin or old.published_at) else []
    here = {x["symbol"] for x in row.stocks}
    filed = (await db.execute(select(MonthlyGrades.filed).where(MonthlyGrades.month == row.month))).scalar_one_or_none() or {}

    def today(x: Dict[str, Any]) -> Dict[str, Any]:
        """The grade by what the company has filed since, marked if it is much weaker."""
        f, was = filed.get(x["symbol"]), x.get("grade")
        if not f or was is None:
            return x
        return {**x, "grade": f["grade"], "weaker": {"day": f["day"], "was": was, "now": f["grade"]} if was - f["grade"] >= WEAKER else None}
    return {
        "open": row.published_at is not None, "preview": row.published_at is None, "month": row.month,
        "chosen_on": row.chosen_on.isoformat(), "size": len(row.stocks), "of": row.ranked,
        "stocks": [{**today(x), "new": bool(seen) and x["since"] == row.month} for x in shown], "more": len(row.stocks) - len(shown),
        "left": [{"symbol": x["symbol"], "name": x["name"]} for x in (seen if whole else seen[:FREE]) if x["symbol"] not in here],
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
    row = await latest(db)
    if row is None:
        return {}
    q = select(User.preferred_language).where(User.is_active == True).distinct()  # noqa: E712
    if row.published_at is None:
        q = q.where(User.is_admin == True)  # noqa: E712
    languages = {normalize(x) for x in (await db.execute(q)).scalars()}
    return {x["symbol"]: set(languages) for x in row.stocks}


# ── how it does ──────────────────────────────────────────────────────────────

def month_by_month(lists: List[Dict[str, Any]], bars: Dict[str, Any]) -> Dict[str, Any]:
    """Every list bought in equal parts at the open of the morning after it was
    chosen and held until the next one's, beside the S&P 500 over the same
    days. Dividends count on both sides, costs on ours. `lists`: {month,
    chosen_on, stocks}, oldest first. `bars`: symbol -> Series, and SPY."""
    spy = bars["SPY"]
    days = [str(d) for d in spy.dates]
    starts = [int(np.searchsorted(spy.dates, x["chosen_on"], side="right")) for x in lists]
    months, line, ours_total, index_total, held, pairs = [], [], 1.0, 1.0, set(), []
    for k, x in enumerate(lists):
        a = starts[k]
        if a >= len(days):  # its first morning is still ahead
            break
        b = starts[k + 1] if k + 1 < len(lists) and starts[k + 1] < len(days) else None
        last = b if b is not None else len(days) - 1
        paths, single = [], []
        for stock in x["stocks"]:
            s = bars.get(stock["symbol"])
            i = int(np.searchsorted(s.dates, days[a])) if s is not None else 0
            if s is None or i >= len(s.dates) or not s.o[i]:
                continue
            # A stock whose trading stopped keeps its last price.
            at = np.searchsorted(s.dates, spy.dates[a:last + 1], side="right") - 1
            path = np.where(at >= i, s.c[np.maximum(at, 0)], s.o[i]) / s.o[i]
            if b is not None and s.dates[at[-1]] == days[b] and s.o[at[-1]]:
                path[-1] = s.o[at[-1]] / s.o[i]
            paths.append(path)
            single.append((stock, float(path[-1])))
        if not paths:
            continue
        names = {stock["symbol"] for stock, _ in single}
        changed = len(names - held)
        cost = 1 - COST * changed / len(names) * (2 if held else 1)
        held = names
        mine = np.mean(paths, axis=0) * cost
        index = spy.c[a:last + 1] / spy.o[a]
        if b is not None:
            index[-1] = spy.o[b] / spy.o[a]
        # The morning a list ends is the first day of the next one's line.
        for d, u, v in list(zip(days[a:last + 1], mine, index))[:-1 if b is not None else None]:
            line.append({"day": d, "ours": ours_total * u, "index": index_total * v})
        ours_total, index_total = ours_total * mine[-1], index_total * index[-1]
        pairs += [(stock.get("warnings"), (p - float(index[-1])) * 100) for stock, p in single]
        months.append({"month": x["month"], "from": days[a], "to": days[last], "closed": b is not None,
                       "ours": round((float(mine[-1]) - 1) * 100, 1), "index": round((float(index[-1]) - 1) * 100, 1),
                       "changes": changed, "unpriced": len(x["stocks"]) - len(single),
                       "stocks": sorted(({"symbol": stock["symbol"], "ours": round((p - 1) * 100, 1), "warnings": stock.get("warnings")}
                                         for stock, p in single), key=lambda z: -z["ours"])})
    step = max(1, len(line) // 120)
    keep = sorted(set(range(0, len(line), step)) | {len(line) - 1}) if line else []
    pct = lambda v: round((v - 1) * 100, 2)  # noqa: E731

    def group(gaps: List[float]) -> Optional[Dict[str, float]]:
        return {"n": len(gaps), "gap": round(float(np.mean(gaps)), 1)} if gaps else None
    closed = [m for m in months if m["closed"]]
    worst = min(months, key=lambda m: m["ours"]) if months else None
    return {
        "months": months, "line": [{"day": line[i]["day"], "ours": pct(line[i]["ours"]), "index": pct(line[i]["index"])} for i in keep],
        "ours": pct(ours_total), "index": pct(index_total), "won": sum(m["ours"] > m["index"] for m in closed), "closed": len(closed),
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
    # Gives the connection back: the prices can take a while to load.
    await db.commit()
    of = [(x.month, x.created_at) for x in rows]
    async with _counting:   # many may ask at once, and one count serves them all
        if _kept.get("of") != of or time.monotonic() - _kept["at"] >= KEEP_SECONDS:
            answer = await _count(rows)
            _kept.update(of=of, at=time.monotonic(), answer=answer)
        return _kept["answer"]


async def _count(rows) -> Dict[str, Any]:
    from app.services.duel import load_prices
    lists = [{"month": x.month, "chosen_on": max(x.chosen_on, last_missed(x.created_at)).isoformat(), "stocks": x.stocks} for x in rows]
    if not lists:
        return month_by_month([], {"SPY": _Nothing})
    names = sorted({s["symbol"] for x in lists for s in x["stocks"]})
    span = (date.today() - rows[0].chosen_on).days + 15
    # The last day on which each ticker was on a list, for one renamed since.
    asof = {s["symbol"]: x["chosen_on"] for x in lists[:-1] for s in x["stocks"]}
    bars = await load_prices(names, span)
    gone = {s: asof[s] for s in names if s not in bars and s in asof}
    if gone:
        try:
            bars = {**await load_prices(list(gone), span, asof=gone), **bars}
        except Exception as exc:  # shown as stocks without a price
            logger.info("[monthly list] no prices under the old names", symbols=list(gone), error=str(exc)[:120])
    return month_by_month(lists, bars)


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


# ── telling customers ────────────────────────────────────────────────────────

#: For each language: the first list ever, then a later one. Title and text.
SAY = {
    "en": (("⭐ New: the stocks of the month", "20 stocks worth a look, with an explanation of each."),
           ("⭐ The stocks of the month are updated", "{new} new on the list, {left} left it. With an explanation of each.")),
    "he": (("⭐ חדש: מניות החודש", "20 מניות ששווה לבדוק, עם הסבר על כל אחת."),
           ("⭐ מניות החודש התעדכנו", "{new} חדשות ברשימה, {left} יצאו ממנה. עם הסבר על כל אחת.")),
    "de": (("⭐ Neu: die Aktien des Monats", "20 Aktien, die einen Blick wert sind, mit einer Erklärung zu jeder."),
           ("⭐ Die Aktien des Monats sind aktualisiert", "{new} neu auf der Liste, {left} nicht mehr dabei. Mit einer Erklärung zu jeder.")),
    "es": (("⭐ Nuevo: las acciones del mes", "20 acciones que vale la pena mirar, con una explicación de cada una."),
           ("⭐ Las acciones del mes se han actualizado", "{new} nuevas en la lista, {left} salieron. Con una explicación de cada una.")),
    "pt-BR": (("⭐ Novidade: as ações do mês", "20 ações que vale a pena olhar, com uma explicação de cada uma."),
              ("⭐ As ações do mês foram atualizadas", "{new} novas na lista, {left} saíram. Com uma explicação de cada uma.")),
    "fr": (("⭐ Nouveau : les actions du mois", "20 actions à regarder de près, avec une explication pour chacune."),
           ("⭐ Les actions du mois sont à jour", "{new} nouvelles dans la liste, {left} en sont sorties. Avec une explication pour chacune.")),
    "ar": (("⭐ جديد: أسهم الشهر", "20 سهمًا تستحق النظر، مع شرح لكل سهم."),
           ("⭐ تم تحديث أسهم الشهر", "{new} جديدة في القائمة، و{left} خرجت منها. مع شرح لكل سهم.")),
    "it": (("⭐ Novità: i titoli del mese", "20 titoli da guardare, con una spiegazione per ciascuno."),
           ("⭐ I titoli del mese sono aggiornati", "{new} nuovi nella lista, {left} usciti. Con una spiegazione per ciascuno.")),
    "ko": (("⭐ 새로운 기능: 이달의 종목", "살펴볼 만한 20개 종목, 종목마다 설명이 있습니다."),
           ("⭐ 이달의 종목이 업데이트되었습니다", "새로 {new}개, 빠진 종목 {left}개. 종목마다 설명이 있습니다.")),
    "ja": (("⭐ 新機能：今月の銘柄", "注目したい20銘柄。それぞれに解説があります。"),
           ("⭐ 今月の銘柄が更新されました", "新しく{new}銘柄、外れたのは{left}銘柄。それぞれに解説があります。")),
}


#: For someone who follows a stock that is no longer on the list.
SAY_LEFT = {
    "en": "On your watchlist, no longer on the list: {names}.", "he": "במעקב שלך, וכבר לא ברשימה: {names}.",
    "de": "Auf Ihrer Beobachtungsliste, nicht mehr dabei: {names}.", "es": "En tu seguimiento, ya no están en la lista: {names}.",
    "pt-BR": "No seu acompanhamento, já não estão na lista: {names}.", "fr": "Dans votre suivi, plus dans la liste : {names}.",
    "ar": "في قائمة متابعتك ولم تعد في القائمة: {names}.", "it": "Tra i titoli che segui, non più nella lista: {names}.",
    "ko": "관심 종목 중 목록에서 빠진 종목: {names}.", "ja": "ウォッチリストのうち、リストから外れた銘柄：{names}。",
}


async def announce(now: Optional[datetime] = None) -> int:
    """Once a list, to every customer, in the daytime of their part of the
    world. Runs every hour; a person already told is not told again."""
    import redis.asyncio as aioredis
    from zoneinfo import ZoneInfo
    from sqlalchemy import select
    from app.core.config import settings
    from app.core.database import AsyncSessionLocal
    from app.db.models.monthly_list import MonthlyList as M
    from app.db.models.notification import NotificationType
    from app.db.models.user import User
    from app.db.models.watchlist import Watchlist
    from app.services.notifications.service import NotificationService
    from app.workers.morning_brief import ZONES, _lang
    now = now or datetime.now(timezone.utc)
    sent = 0
    async with AsyncSessionLocal() as db:
        row = await latest(db)
        opened = row.published_at if row else None
        if opened is None or now - (opened if opened.tzinfo else opened.replace(tzinfo=timezone.utc)) > timedelta(days=4):
            return 0
        old = (await db.execute(select(M).where(M.month < row.month).order_by(M.month.desc()).limit(1))).scalar_one_or_none()
        before = {x["symbol"] for x in old.stocks} if old and old.published_at else set()
        here, month = {x["symbol"] for x in row.stocks}, row.month  # a failed send rolls back and expires the row
        users = [(u.id, _lang(u.preferred_language)) for u in (await db.execute(select(User).where(
            User.is_active == True, User.is_onboarded == True))).scalars()]  # noqa: E712
        follows: Dict[int, List[str]] = {}
        for uid, symbol in (await db.execute(select(Watchlist.user_id, Watchlist.symbol).where(
                Watchlist.symbol.in_(list(before - here))).order_by(Watchlist.symbol))).all():
            follows.setdefault(uid, []).append(symbol)
        r = aioredis.from_url(settings.REDIS_URL)
        svc = NotificationService()
        try:
            for uid, lang in users:
                if not 8 <= now.astimezone(ZoneInfo(ZONES[lang])).hour < 20:
                    continue
                if not await r.set(f"investment_ai:monthly_list:told:{month}:{uid}", "1", ex=60 * 86400, nx=True):
                    continue
                head, body = SAY[lang][1 if before else 0]
                body = body.format(new=len(here - before), left=len(before - here))
                if uid in follows:
                    body += " " + SAY_LEFT[lang].format(names=", ".join(follows[uid][:5]))
                done = await svc.send_notification(
                    user_id=uid, recommendation_id=None, db=db, notification_type=NotificationType.ALERT,
                    internal_detail={"trigger": "MONTHLY_LIST", "trigger_type": "MONTHLY_LIST", "month": month, "localized": True},
                    title=f"{head}\n{body}", localized=True, external_message=body)
                if done:
                    sent += 1
                else:  # tried again next hour
                    await r.delete(f"investment_ai:monthly_list:told:{month}:{uid}")
        finally:
            await r.aclose()
    if sent:
        logger.info("[monthly list] told", month=month, users=sent)
    return sent


# ── jobs ─────────────────────────────────────────────────────────────────────

async def job_monthly_list() -> None:
    """Every morning after a session. A new list is explained right away; once
    the month has its list, its stocks are followed up."""
    import redis.asyncio as aioredis
    from app.core.config import settings
    from app.services.explanations import job_explanations
    from app.services.notifications.telegram_service import get_telegram_service
    try:
        month = await make()
    except Exception as exc:
        logger.error("[monthly list] not chosen", error=str(exc)[:200])
        r = aioredis.from_url(settings.REDIS_URL)
        try:
            if await r.set("investment_ai:monthly_list:failed", "1", ex=20 * 3600, nx=True):  # once a day
                await get_telegram_service().send_admin_alert(
                    f"⚠️ <b>מניות החודש עוד לא נבחרו</b>\n{html.escape(str(exc)[:200])}\nהמערכת תנסה שוב לבד.")
        except Exception as problem:
            logger.warning("[monthly list] admin not told", error=str(problem)[:120])
        finally:
            await r.aclose()
        return
    if month:
        await job_explanations()
        return
    for step in (ask_again, follow_up):
        try:
            await step()
        except Exception as exc:
            logger.warning("[monthly list] a morning's look failed", step=step.__name__, error=str(exc)[:160])


async def job_announce() -> None:
    try:
        await announce()
    except Exception as exc:
        logger.error("[monthly list] announcement failed", error=str(exc)[:200])
