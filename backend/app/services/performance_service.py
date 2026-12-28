"""
Performance Tracking Service
Automatically tracks recommendation outcomes by comparing entry price to
current price after 30, 60, and 90-day intervals.
"""
import asyncio
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional
import structlog
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, and_
from sqlalchemy.orm import load_only

from app.db.models.recommendation import Recommendation, RecommendationType

logger = structlog.get_logger(__name__)

OUTCOME_CHECK_DAYS = 30  # Check outcome after 30 days
WIN_THRESHOLD_PCT = 5.0  # +5% = WIN
LOSS_THRESHOLD_PCT = -5.0  # -5% = LOSS
SPY_ANNUAL_RETURN = 0.10  # fallback only — when SPY's actual closes are unavailable


_SPY_MEMO: Dict[str, Any] = {"at": 0.0, "data": {}}
_SPY_KEY = "investment_ai:spy_closes"


async def spy_closes() -> Dict[str, float]:
    """SPY's daily closes, cached: an hour in Redis, ten minutes in memory.

    It is called per symbol by the technical scan and on every admin report.
    Uncached, each call went to Yahoo first — which answers slowly or not at
    all from Railway — before Alpaca, so the alert-outcome report took longer
    than the app's 30-second timeout and the panel said "no alerts recorded".
    """
    import json as _json
    import time as _time

    if _SPY_MEMO["data"] and _time.time() - _SPY_MEMO["at"] < 600:
        return _SPY_MEMO["data"]
    r = None
    try:
        import redis.asyncio as aioredis
        from app.core.config import settings as _settings
        r = aioredis.from_url(_settings.REDIS_URL)
        raw = await r.get(_SPY_KEY)
        if raw:
            data = _json.loads(raw)
            _SPY_MEMO.update(at=_time.time(), data=data)
            await r.aclose()
            return data
    except Exception:
        pass
    data = await _spy_closes_uncached()
    if data:
        _SPY_MEMO.update(at=_time.time(), data=data)
        try:
            if r is not None:
                await r.set(_SPY_KEY, _json.dumps(data), ex=3600)
        except Exception:
            pass
    try:
        if r is not None:
            await r.aclose()
    except Exception:
        pass
    return data


async def _spy_closes_uncached() -> Dict[str, float]:
    """SPY's daily closes for about the last two years, as {"YYYY-MM-DD": close}.

    "vs S&P 500" used to subtract an ASSUMED 10% a year, prorated by day, from
    each recommendation's return — the same 0.82% a month whatever the market
    actually did. In a month the index fell 5% a recommendation that fell 2%
    beat the market by 3% and was reported as losing to it. This is what the
    index really did.
    """
    try:
        import httpx
        from app.services.market_data.alpaca_service import DATA_BASE, get_alpaca_service
        headers = get_alpaca_service()._headers()
        if headers:
            start = (datetime.now(timezone.utc) - timedelta(days=730)).strftime("%Y-%m-%d")
            async with httpx.AsyncClient(timeout=20, headers=headers) as client:
                resp = await client.get(f"{DATA_BASE}/stocks/SPY/bars",
                                        params={"timeframe": "1Day", "start": start, "limit": 1000})
                bars = resp.json().get("bars", []) if resp.status_code == 200 else []
            if bars:
                return {b["t"][:10]: float(b["c"]) for b in bars}
    except Exception as exc:
        logger.warning("SPY history from Alpaca failed", error=str(exc))
    try:
        from app.services.market_data.yahoo_service import YahooFinanceService
        df = await YahooFinanceService().get_historical_prices("SPY", "2y")
        if df is not None and not df.empty:
            return {idx.strftime("%Y-%m-%d"): float(v) for idx, v in df["Close"].items()}
    except Exception as exc:
        logger.warning("SPY history from Yahoo failed", error=str(exc))
    return {}


def _traded_types():
    from app.db.models.recommendation import RecommendationType as _RT
    return (_RT.BUY, _RT.STRONG_BUY, _RT.SELL, _RT.STRONG_SELL)


def _scored_filter():
    """Every buy and sell approval with a recorded outcome, repeats included.
    For the audit; the published numbers use scored_calls()."""
    return and_(
        Recommendation.recommendation_type.in_(_traded_types()),
        Recommendation.outcome_result.isnot(None),
        Recommendation.outcome_result != "PENDING",
        Recommendation.outcome_return_pct.isnot(None),
        Recommendation.approved_at.isnot(None),
    )


def directional_return(rec) -> float:
    """Return in the call's direction: a short that fell 6% earned 6%."""
    from app.db.models.recommendation import RecommendationType as _RT
    r = rec.outcome_return_pct or 0.0
    return -r if rec.recommendation_type in (_RT.SELL, _RT.STRONG_SELL) else r


def market_return(rec) -> Optional[float]:
    """What the S&P 500 did over the call's own days, recovered from the
    stored comparison (vs_market() stores market - return for a sell)."""
    from app.db.models.recommendation import RecommendationType as _RT
    if rec.outcome_vs_market_pct is None or rec.outcome_return_pct is None:
        return None
    if rec.recommendation_type in (_RT.SELL, _RT.STRONG_SELL):
        return rec.outcome_vs_market_pct + rec.outcome_return_pct
    return rec.outcome_return_pct - rec.outcome_vs_market_pct


def excess_return(rec) -> Optional[float]:
    """What the call earned beyond simply holding the index for those days.
    The same question for a buy and for a sell, and the same market the chart
    draws: a short that lost 1% while the index rose 3% did not beat it."""
    m = market_return(rec)
    return None if m is None else directional_return(rec) - m


def close_on_or_before(closes: Dict[str, float], when: datetime) -> Optional[float]:
    """The last close at or before a moment (weekends and holidays fall back)."""
    if not closes:
        return None
    key = when.strftime("%Y-%m-%d")
    earlier = [d for d in closes if d <= key]
    if not earlier or (when - datetime.fromisoformat(max(earlier)).replace(tzinfo=when.tzinfo)).days > 7:
        return None
    return closes[max(earlier)]


def priced_day(when: datetime) -> datetime:
    """The session whose close was the market's last price at a moment.

    A call is priced when it is made, and most are made in the morning, before
    New York opens. The index was taken at the close of that same day, so the
    stock was measured from yesterday's close and the index from tonight's:
    one day of the market was missing on one side."""
    from zoneinfo import ZoneInfo
    ny = _utc(when).astimezone(ZoneInfo("America/New_York"))
    # During the session, whichever close is nearer.
    day = ny if (ny.hour, ny.minute) >= (13, 0) else ny - timedelta(days=1)
    return datetime(day.year, day.month, day.day, tzinfo=timezone.utc)


def vs_market(return_pct: float, market_pct: float, is_sell: bool) -> float:
    """Excess return in the recommendation's direction. A short beat the
    market when the stock did worse than the index; it was reported as
    return minus market for every call, so a short that worked counted
    against the record."""
    return (market_pct - return_pct) if is_sell else (return_pct - market_pct)


def _utc(d: datetime) -> datetime:
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def _result(directional_pct: float) -> str:
    return ("WIN" if directional_pct >= WIN_THRESHOLD_PCT
            else "LOSS" if directional_pct <= LOSS_THRESHOLD_PCT else "NEUTRAL")


@dataclass(frozen=True)
class ScoredCall:
    """One counted recommendation, at day 30. Named like the model's outcome
    fields so directional_return() and the rest read either."""
    id: int
    symbol: str
    recommendation_type: Any
    confidence_score: Optional[float]
    created_at: datetime
    approved_at: datetime
    current_price_at_recommendation: Optional[float]
    outcome_price: Optional[float]
    outcome_return_pct: float
    outcome_vs_market_pct: Optional[float]
    outcome_date: datetime
    outcome_result: str


def _is_sell(rec) -> bool:
    from app.db.models.recommendation import RecommendationType as _RT
    return rec.recommendation_type in (_RT.SELL, _RT.STRONG_SELL)


def count_once(recs) -> list:
    """Drop repeats: the same call on the same stock while an earlier one is
    still inside its 30 days. `recs` sorted by approval, oldest first.

    In June 2026 re-analysis approved 26 stocks 209 times. Counting each
    approval gave a good month eight votes per stock, and the page said
    +2.1% a call when a holder following each stock once lost money. A call
    in the other direction is a new decision and counts."""
    last: Dict[tuple, datetime] = {}
    out = []
    for r in recs:
        key, at = (r.symbol, _is_sell(r)), _utc(r.approved_at)
        if key in last and at < last[key] + timedelta(days=OUTCOME_CHECK_DAYS):
            continue
        last[key] = at
        out.append(r)
    return out


#: Until this moment only the hand-made starting list was being scanned: every
#: call before it is on that list, and the first call on any other stock came
#: later the same day. From then on stocks were drawn from the S&P 500 and 400.
SELECTION_SINCE = datetime(2026, 6, 22, 13, 30, tzinfo=timezone.utc)

#: Why a call is not the system's own recommendation.
NOT_CHOSEN = ("fund", "manual", "starting_list")


async def fund_symbols(db: AsyncSession) -> frozenset:
    from app.db.models.asset import Asset, AssetType
    from app.db.seed import FUNDS
    return FUNDS | set((await db.execute(select(Asset.symbol).where(Asset.asset_type == AssetType.ETF))).scalars())


def not_chosen(symbol: str, at: datetime, trigger: Optional[str], funds) -> Optional[str]:
    """Why the system did not choose this stock itself, or None if it did. By
    where the stock came from, never by how it did afterwards."""
    from app.db.seed import STARTING_LIST
    if symbol in funds:
        return "fund"
    if trigger == "MANUAL":
        return "manual"          # an admin typed the ticker to test the engines
    if symbol in STARTING_LIST and _utc(at) < SELECTION_SINCE:
        return "starting_list"
    return None


def settle(recs, funds) -> Dict[int, str]:
    """id -> "counted", "repeat" or one of NOT_CHOSEN, for calls sorted by
    approval, oldest first. Every call gets exactly one.

    A stock of the starting list was approved again and again in the days
    after: those are the same call, not a new choice of the system, for as
    long as any repeat is (30 days)."""
    out: Dict[int, str] = {}
    last: Dict[tuple, tuple] = {}
    for r in recs:
        at = _utc(r.approved_at)
        why = not_chosen(r.symbol, at, getattr(r, "trigger_type", None), funds)
        if why in ("fund", "manual"):
            out[r.id] = why
            continue
        key = (r.symbol, _is_sell(r))
        if key in last and at < last[key][0] + timedelta(days=OUTCOME_CHECK_DAYS):
            out[r.id] = "repeat" if last[key][1] == "counted" else last[key][1]
            continue
        out[r.id] = why or "counted"
        last[key] = (at, out[r.id])
    return out


async def scored_calls(db: AsyncSession, stats: Optional[dict] = None) -> List[ScoredCall]:
    """The one set every published number is computed over: buy and sell calls
    on stocks the system chose, each counted once per 30 days, each measured
    at day 30."""
    rows = (await db.execute(
        select(Recommendation).where(
            Recommendation.recommendation_type.in_(_traded_types()),
            Recommendation.approved_at.isnot(None),
            Recommendation.approved_at <= datetime.now(timezone.utc) - timedelta(days=OUTCOME_CHECK_DAYS),
        ).order_by(Recommendation.approved_at, Recommendation.id)
        # The feed asks for this on every load; the analyses are not needed.
        .options(load_only(
            Recommendation.id, Recommendation.symbol, Recommendation.recommendation_type,
            Recommendation.confidence_score, Recommendation.created_at, Recommendation.approved_at,
            Recommendation.trigger_type,
            Recommendation.current_price_at_recommendation, Recommendation.day30_price,
            Recommendation.day30_return_pct, Recommendation.day30_market_pct))
    )).scalars().all()
    # Repeats go first: a first call that could not be measured must not be
    # replaced by a later one that could.
    state = settle(rows, await fund_symbols(db))
    once = [r for r in rows if state[r.id] == "counted"]
    out = []
    for r in once:
        if r.day30_return_pct is None:
            continue
        sell, ret, m = _is_sell(r), r.day30_return_pct, r.day30_market_pct
        out.append(ScoredCall(
            id=r.id, symbol=r.symbol, recommendation_type=r.recommendation_type,
            confidence_score=r.confidence_score, created_at=r.created_at, approved_at=r.approved_at,
            current_price_at_recommendation=r.current_price_at_recommendation,
            outcome_price=r.day30_price, outcome_return_pct=ret,
            outcome_vs_market_pct=None if m is None else vs_market(ret, m, sell),
            outcome_date=_utc(r.approved_at) + timedelta(days=OUTCOME_CHECK_DAYS),
            outcome_result=_result(-ret if sell else ret)))
    if stats is not None:
        stats.update(repeats=sum(s == "repeat" for s in state.values()), unmeasured=len(once) - len(out),
                     not_chosen=len(count_once([r for r in rows if state[r.id] in NOT_CHOSEN])))
    return out


async def measure_day30(db: AsyncSession, again: bool = False) -> Dict[str, Any]:
    """Fill day30_* for calls that passed day 30 without it, or for all of
    them `again`. Never touches outcome_*. Free: one batched price request."""
    from app.services.market_data.alpaca_service import get_alpaca_service

    # A day's grace, so day 30's own close exists.
    recs = (await db.execute(
        select(Recommendation).where(
            Recommendation.recommendation_type.in_(_traded_types()),
            Recommendation.approved_at.isnot(None),
            Recommendation.approved_at <= datetime.now(timezone.utc) - timedelta(days=OUTCOME_CHECK_DAYS + 1),
            Recommendation.current_price_at_recommendation.isnot(None),
            *([] if again else [Recommendation.day30_return_pct.is_(None)]),
        ).order_by(Recommendation.approved_at)
    )).scalars().all()
    if not recs:
        return {"measured": 0, "left": 0}
    spy = await spy_closes()
    if not spy:
        return {"measured": 0, "left": len(recs), "reason": "no S&P 500 history"}
    span = (datetime.now(timezone.utc) - _utc(recs[0].approved_at)).days + 10
    bars = await get_alpaca_service().get_bars_multi(sorted({r.symbol for r in recs}), days=span)
    closes = {s: {b["date"]: float(b["close"]) for b in bs} for s, bs in bars.items()}

    measured = 0
    for r in recs:
        start = _utc(r.approved_at)
        due = start + timedelta(days=OUTCOME_CHECK_DAYS)
        c = closes.get(r.symbol) or {}
        entry, at_start, price = (r.current_price_at_recommendation,
                                  close_on_or_before(c, start), close_on_or_before(c, due))
        if not entry or entry <= 0:
            continue
        # Bars are split-adjusted and the stored entry is not.
        if at_start and not 0.7 < at_start / entry < 1.4:
            entry = at_start
        a, b = close_on_or_before(spy, priced_day(start)), close_on_or_before(spy, due)
        market = (b - a) / a * 100 if a and b else None
        if price:
            ret = (price - entry) / entry * 100
        else:
            # No bars (Tel Aviv): the recorded result, if it was taken on time.
            end = r.outcome_date or r.outcome_tracked_at
            if r.outcome_return_pct is None or not end or (_utc(end) - due).days > 3:
                continue
            ret, price, market = r.outcome_return_pct, r.outcome_price, market_return(r)
        r.day30_price, r.day30_return_pct = round(price, 4) if price else None, round(ret, 2)
        r.day30_market_pct = None if market is None else round(market, 2)
        measured += 1
    await db.flush()
    return {"measured": measured, "left": len(recs) - measured}


async def _daily_closes(symbol: str, since: datetime) -> Dict[str, float]:
    """A stock's daily closes from shortly before a date, {} when unavailable."""
    try:
        from app.services.market_data.alpaca_service import get_alpaca_service
        days = (datetime.now(timezone.utc) - since).days + 10
        bars = (await get_alpaca_service().get_bars_multi([symbol], days=days)).get(symbol) or []
        return {b["date"]: float(b["close"]) for b in bars}
    except Exception:
        return {}


class PerformanceService:

    async def track_pending_outcomes(self, db: AsyncSession) -> Dict[str, Any]:
        """
        Scan all approved recommendations older than 30 days that haven't been
        outcome-tracked yet, fetch current prices, and record results.
        """
        cutoff = datetime.now(timezone.utc) - timedelta(days=OUTCOME_CHECK_DAYS)

        # Every call that reached thirty days gets scored, whatever became of
        # it since. Restricting this to status APPROVED silently dropped two
        # groups from the track record: recommendations a user engaged with
        # (PRESENTED_TO_USER, ACTIONED) and, more damagingly, any that a
        # re-analysis superseded before day thirty. Supersession is not random
        # — the committee revisits a stock precisely when something changed —
        # so discarding those calls flatters the win rate with survivorship
        # bias. approved_at is set only on the approval path, so it identifies
        # a genuine call without needing the current status at all.
        result = await db.execute(
            select(Recommendation).where(
                and_(
                    Recommendation.approved_at.isnot(None),
                    Recommendation.approved_at <= cutoff,
                    Recommendation.outcome_tracked_at.is_(None),
                    Recommendation.current_price_at_recommendation.isnot(None),
                )
            )
        )
        recs = result.scalars().all()

        tracked = 0
        errors = 0
        closes = await spy_closes() if recs else {}
        spy_now = close_on_or_before(closes, datetime.now(timezone.utc))

        for rec in recs:
            try:
                current_price = await self._fetch_current_price(rec.symbol)
                if current_price is None or current_price <= 0:
                    continue

                entry_price = rec.current_price_at_recommendation
                if not entry_price or entry_price <= 0:
                    continue

                approved = rec.approved_at if rec.approved_at.tzinfo else rec.approved_at.replace(tzinfo=timezone.utc)
                # Measured late (the job was down): use the close of day 30,
                # not whatever the price is by now.
                measured_at = datetime.now(timezone.utc)
                spy_end = spy_now
                if (measured_at - approved).days > OUTCOME_CHECK_DAYS + 3:
                    due = approved + timedelta(days=OUTCOME_CHECK_DAYS)
                    due_close = close_on_or_before(await _daily_closes(rec.symbol, approved), due)
                    if due_close:
                        current_price, measured_at = due_close, due
                        spy_end = close_on_or_before(closes, due)

                return_pct = (current_price - entry_price) / entry_price * 100

                # What the S&P 500 actually did over the same days; the old
                # prorated 10% a year only when SPY's closes are unavailable.
                spy_then = close_on_or_before(closes, priced_day(approved))
                if spy_then and spy_end:
                    market_return_pct = (spy_end - spy_then) / spy_then * 100
                else:
                    days_held = (measured_at - approved).days
                    market_return_pct = (SPY_ANNUAL_RETURN / 365) * days_held * 100

                # Determine result considering recommendation direction
                rec_type = rec.recommendation_type
                is_buy = rec_type in (RecommendationType.BUY, RecommendationType.STRONG_BUY)
                is_sell = rec_type in (RecommendationType.SELL, RecommendationType.STRONG_SELL)

                if is_buy:
                    if return_pct >= WIN_THRESHOLD_PCT:
                        outcome = "WIN"
                    elif return_pct <= LOSS_THRESHOLD_PCT:
                        outcome = "LOSS"
                    else:
                        outcome = "NEUTRAL"
                elif is_sell:
                    # For SELL: stock going down is a WIN
                    if return_pct <= LOSS_THRESHOLD_PCT:
                        outcome = "WIN"
                    elif return_pct >= WIN_THRESHOLD_PCT:
                        outcome = "LOSS"
                    else:
                        outcome = "NEUTRAL"
                else:
                    outcome = "NEUTRAL"

                rec.outcome_price = round(current_price, 4)
                rec.outcome_return_pct = round(return_pct, 2)
                rec.outcome_vs_market_pct = round(vs_market(return_pct, market_return_pct, is_sell), 2)
                rec.outcome_date = measured_at
                rec.outcome_tracked_at = datetime.now(timezone.utc)
                rec.outcome_result = outcome
                tracked += 1

            except Exception as e:
                logger.warning("Failed to track outcome", rec_id=rec.id, symbol=rec.symbol, error=str(e))
                errors += 1

        await db.flush()
        logger.info("Outcome tracking complete", tracked=tracked, errors=errors)
        return {"tracked": tracked, "errors": errors}

    async def get_performance_summary(self, db: AsyncSession) -> Dict[str, Any]:
        """
        Returns overall recommendation performance statistics.
        """
        # HOLD is not a position. Counting it as a trade put a stock nobody was
        # told to buy at the top of the results as the "best trade" — there was
        # no entry, so there is no return to attribute to a decision.
        from app.db.models.recommendation import RecommendationType as _RT

        stats: Dict[str, int] = {}
        tracked = await scored_calls(db, stats)

        if not tracked:
            return {
                "total_tracked": 0,
                "win_count": 0,
                "loss_count": 0,
                "neutral_count": 0,
                "win_rate_pct": 0.0,
                "avg_return_pct": 0.0,
                "avg_vs_market_pct": 0.0,
                "best_trade": None,
                "worst_trade": None,
                "recent_outcomes": [],
            }

        wins = [r for r in tracked if r.outcome_result == "WIN"]
        losses = [r for r in tracked if r.outcome_result == "LOSS"]
        neutrals = [r for r in tracked if r.outcome_result == "NEUTRAL"]

        # In the recommendation's direction: a short that fell 6% earned 6%.
        # Averaging the raw stock move counted every successful short as a loss.
        _SELLS = (_RT.SELL, _RT.STRONG_SELL)
        returns = [directional_return(r) for r in tracked]
        vs_market = [x for x in (excess_return(r) for r in tracked) if x is not None]

        # The newest month measured, beside the all-time figure: one busy good
        # month can hold the total up long after results have turned.
        last_key = max(r.approved_at.strftime("%Y-%m") for r in tracked)
        last = [r for r in tracked if r.approved_at.strftime("%Y-%m") == last_key]
        last_w = sum(1 for r in last if r.outcome_result == "WIN")
        last_l = sum(1 for r in last if r.outcome_result == "LOSS")

        best = max(tracked, key=directional_return)
        worst = min(tracked, key=directional_return)

        recent = sorted(tracked, key=lambda r: r.outcome_date or datetime.min, reverse=True)[:10]

        return {
            "total_tracked": len(tracked),
            "win_count": len(wins),
            "loss_count": len(losses),
            "neutral_count": len(neutrals),
            # Not counted: repeats of a call still inside its 30 days, and
            # calls whose day-30 price could not be found.
            "repeats_excluded": stats.get("repeats", 0),
            "unmeasured": stats.get("unmeasured", 0),
            "not_chosen": stats.get("not_chosen", 0),
            # Among calls that actually moved. A NEUTRAL is a stock that went
            # nowhere in thirty days, not a failed call, and counting it as one
            # put 18.1% on screen directly above "13W / 3L" — a subtitle from
            # which the reader computes 81%. Both numbers are reported, each
            # with the denominator it is measured against.
            "win_rate_pct": (
                round(len(wins) / (len(wins) + len(losses)) * 100, 1)
                if (len(wins) + len(losses)) else 0.0
            ),
            "decided_count": len(wins) + len(losses),
            "win_rate_of_all_pct": round(len(wins) / len(tracked) * 100, 1),
            "avg_return_pct": round(sum(returns) / len(returns), 2) if returns else 0.0,
            "avg_vs_market_pct": round(sum(vs_market) / len(vs_market), 2) if vs_market else 0.0,
            "latest_month": {
                "month": last_key,
                "total": len(last),
                "win_rate_pct": round(last_w / (last_w + last_l) * 100, 1) if last_w + last_l else None,
                "avg_return_pct": round(sum(directional_return(r) for r in last) / len(last), 2),
            },
            "best_trade": {
                "symbol": best.symbol,
                "return_pct": round(directional_return(best), 2),
                "type": best.recommendation_type.value,
                "date": best.approved_at.isoformat() if best.approved_at else None,
            } if best else None,
            "worst_trade": {
                "symbol": worst.symbol,
                "return_pct": round(directional_return(worst), 2),
                "type": worst.recommendation_type.value,
                "date": worst.approved_at.isoformat() if worst.approved_at else None,
            } if worst else None,
            "recent_outcomes": [
                {
                    "id": r.id,
                    "symbol": r.symbol,
                    "type": r.recommendation_type.value,
                    "entry_price": r.current_price_at_recommendation,
                    "outcome_price": r.outcome_price,
                    "return_pct": round(directional_return(r), 2),
                    "vs_market_pct": round(excess_return(r), 2) if excess_return(r) is not None else None,
                    "result": r.outcome_result,
                    "date": r.approved_at.isoformat() if r.approved_at else None,
                }
                for r in recent
            ],
        }

    async def get_comparison_chart(self, db: AsyncSession) -> Dict[str, Any]:
        """
        Build AI vs S&P 500 comparison chart.
        Groups tracked recommendations by month, computes cumulative returns
        for both the AI portfolio and a buy-and-hold SPY strategy.
        """
        from collections import defaultdict

        recs = await scored_calls(db)

        if not recs:
            return {
                "data_points": [],
                "total_ai_return": 0.0,
                "total_spy_return": 0.0,
                "alpha": 0.0,
                "using_real_spy": False,
            }

        # Group by month
        monthly: Dict[str, list] = defaultdict(list)
        for rec in recs:
            month_key = rec.approved_at.strftime("%Y-%m")
            ai_return = directional_return(rec)
            # The market over the same days. It was derived as the call's return
            # minus its excess, which for a sell gives MINUS the market.
            m = market_return(rec)
            spy_est = m if m is not None else ai_return
            monthly[month_key].append({"ai": ai_return, "spy_est": spy_est})


        ai_cum = 100.0
        spy_cum = 100.0
        data_points = []

        for month in sorted(monthly.keys()):
            trades = monthly[month]
            avg_ai = sum(t["ai"] for t in trades) / len(trades)
            # Same trades, same days: the market the summary compares with.
            # A calendar month of SPY is a different window from the trades
            # opened in it, and the two disagreed in sign.
            avg_spy = sum(t["spy_est"] for t in trades) / len(trades)

            ai_cum *= (1 + avg_ai / 100)
            spy_cum *= (1 + avg_spy / 100)

            data_points.append({
                "month": month,
                "ai_value": round(ai_cum, 2),
                "spy_value": round(spy_cum, 2),
                "ai_month_return": round(avg_ai, 2),
                "spy_month_return": round(avg_spy, 2),
                "trade_count": len(trades),
            })

        total_ai = round(ai_cum - 100, 2)
        total_spy = round(spy_cum - 100, 2)

        return {
            "data_points": data_points,
            "total_ai_return": total_ai,
            "total_spy_return": total_spy,
            "alpha": round(total_ai - total_spy, 2),
            "start_value": 100,
            "end_ai_value": round(ai_cum, 2),
            "end_spy_value": round(spy_cum, 2),
            "using_real_spy": True,
            "total_trades": len(recs),
        }

    async def _fetch_spy_monthly_returns(self, start, end) -> Dict[str, float]:
        """Fetch real SPY monthly returns from Yahoo Finance."""
        try:
            import yfinance as yf
            from datetime import date, timedelta

            fetch_start = start.replace(day=1)
            fetch_end = end + timedelta(days=35)

            ticker = yf.Ticker("SPY")
            hist = ticker.history(
                start=fetch_start.isoformat(),
                end=fetch_end.isoformat(),
                interval="1mo",
            )
            monthly: Dict[str, float] = {}
            for idx, row in hist.iterrows():
                if row.get("Open", 0) > 0:
                    monthly[idx.strftime("%Y-%m")] = round(
                        ((row["Close"] - row["Open"]) / row["Open"]) * 100, 2
                    )
            return monthly
        except Exception as e:
            logger.warning("SPY monthly fetch failed", error=str(e))
            return {}

    async def get_performance_timeline(self, db: AsyncSession) -> List[Dict[str, Any]]:
        """Monthly aggregated win rate, avg return, vs market — for the timeline bar chart."""
        from collections import defaultdict

        recs = await scored_calls(db)

        monthly: Dict[str, Any] = defaultdict(lambda: {
            "wins": 0, "losses": 0, "neutral": 0,
            "returns": [], "vs_market": [],
        })

        for rec in recs:
            m = monthly[rec.approved_at.strftime("%Y-%m")]
            if rec.outcome_result == "WIN":
                m["wins"] += 1
            elif rec.outcome_result == "LOSS":
                m["losses"] += 1
            else:
                m["neutral"] += 1
            m["returns"].append(directional_return(rec))
            if excess_return(rec) is not None:
                m["vs_market"].append(excess_return(rec))

        timeline = []
        for month in sorted(monthly.keys()):
            m = monthly[month]
            total = m["wins"] + m["losses"] + m["neutral"]
            decided = m["wins"] + m["losses"]
            # Same definition as the summary: among calls that moved.
            win_rate = round(m["wins"] / decided * 100, 1) if decided else 0.0
            avg_ret = round(sum(m["returns"]) / len(m["returns"]), 2) if m["returns"] else 0.0
            avg_vs = round(sum(m["vs_market"]) / len(m["vs_market"]), 2) if m["vs_market"] else 0.0
            timeline.append({
                "month": month,
                "win_rate": win_rate,
                "avg_return": avg_ret,
                "avg_vs_market": avg_vs,
                "total": total,
                "wins": m["wins"],
                "losses": m["losses"],
                "neutral": m["neutral"],
            })

        return timeline

    async def take_portfolio_snapshot(self, db: AsyncSession) -> Dict[str, Any]:
        """Take a daily snapshot of every active user's portfolio value."""
        from app.db.models.user import User
        from app.db.models.portfolio import Portfolio
        from app.db.models.portfolio_history import PortfolioHistory
        from sqlalchemy.dialects.postgresql import insert as pg_insert
        from datetime import date

        now = datetime.now(timezone.utc)
        today = now.replace(hour=0, minute=0, second=0, microsecond=0)

        users_result = await db.execute(select(User).where(User.is_active == True))
        users = users_result.scalars().all()

        snapped = 0
        for user in users:
            port_result = await db.execute(
                select(Portfolio).where(Portfolio.user_id == user.id)
            )
            positions = port_result.scalars().all()

            market_value = sum(p.current_value or 0 for p in positions)
            total_value = market_value + user.cash_balance
            total_pnl = sum(p.pnl or 0 for p in positions)
            total_pnl_pct = (total_pnl / (total_value - total_pnl) * 100) if (total_value - total_pnl) > 0 else 0.0

            stmt = pg_insert(PortfolioHistory).values(
                user_id=user.id,
                snapshot_date=today,
                total_value=round(total_value, 2),
                cash_balance=round(user.cash_balance, 2),
                market_value=round(market_value, 2),
                total_pnl=round(total_pnl, 2),
                total_pnl_pct=round(total_pnl_pct, 2),
            ).on_conflict_do_update(
                constraint="uq_portfolio_history_user_date",
                set_={
                    "total_value": round(total_value, 2),
                    "cash_balance": round(user.cash_balance, 2),
                    "market_value": round(market_value, 2),
                    "total_pnl": round(total_pnl, 2),
                    "total_pnl_pct": round(total_pnl_pct, 2),
                }
            )
            await db.execute(stmt)
            snapped += 1

        await db.flush()
        logger.info("Portfolio snapshot taken", users=snapped, date=today.isoformat())
        return {"snapped": snapped, "date": today.isoformat()}

    async def run_backtest(
        self, db: AsyncSession, initial_capital: float = 100000.0
    ) -> Dict[str, Any]:
        """
        Simulate equal-weight portfolio using all tracked recommendations.
        Each recommendation receives initial_capital / n_trades allocation.
        Returns equity curve + risk metrics (max drawdown, Sharpe ratio).
        """
        import math
        from collections import defaultdict

        recs = await scored_calls(db)

        if not initial_capital or initial_capital <= 0:
            initial_capital = 100000.0

        if len(recs) < 2:
            return {
                "data_points": [],
                "initial_capital": initial_capital,
                "final_value": initial_capital,
                "total_return_pct": 0.0,
                "max_drawdown_pct": 0.0,
                "sharpe_ratio": 0.0,
                "win_rate_pct": 0.0,
                "total_trades": len(recs),
                "message": "At least 2 completed recommendations required for backtesting",
            }

        n_trades = len(recs)
        position_size = initial_capital / n_trades

        # Build chronological entry/exit events
        events: list = []
        for rec in recs:
            events.append({
                "date": rec.approved_at.date(),
                "type": "entry",
                "amount": position_size,
            })
            pnl = position_size * (directional_return(rec) / 100)
            events.append({
                "date": rec.outcome_date.date(),
                "type": "exit",
                "amount": position_size,
                "pnl": pnl,
            })
        events.sort(key=lambda e: (e["date"], 0 if e["type"] == "exit" else 1))

        # Simulate portfolio through events
        cash = initial_capital
        invested = 0.0
        peak = initial_capital
        max_drawdown = 0.0
        monthly_snapshots: dict = {}

        for ev in events:
            if ev["type"] == "entry":
                cash -= ev["amount"]
                invested += ev["amount"]
            else:
                cash += ev["amount"] + ev["pnl"]
                invested -= ev["amount"]

            portfolio_value = cash + invested
            if portfolio_value > peak:
                peak = portfolio_value
            drawdown = (peak - portfolio_value) / peak * 100 if peak > 0 else 0.0
            if drawdown > max_drawdown:
                max_drawdown = drawdown

            month_key = ev["date"].strftime("%Y-%m")
            monthly_snapshots[month_key] = round(portfolio_value, 2)

        # Build monthly data points
        data_points = []
        monthly_returns_list: list = []
        prev_val = initial_capital
        for month in sorted(monthly_snapshots.keys()):
            val = monthly_snapshots[month]
            month_ret = (val - prev_val) / prev_val * 100 if prev_val > 0 else 0.0
            monthly_returns_list.append(month_ret)
            data_points.append({
                "month": month,
                "value": val,
                "return_pct": round(month_ret, 2),
            })
            prev_val = val

        final_value = data_points[-1]["value"] if data_points else initial_capital
        total_return = (final_value - initial_capital) / initial_capital * 100

        # Annualized Sharpe (risk-free ≈ 0 for simplicity)
        sharpe = 0.0
        if len(monthly_returns_list) > 1:
            avg = sum(monthly_returns_list) / len(monthly_returns_list)
            variance = sum((r - avg) ** 2 for r in monthly_returns_list) / (len(monthly_returns_list) - 1)
            std = math.sqrt(variance) if variance > 0 else 0.0
            if std > 0:
                sharpe = round((avg / std) * (12 ** 0.5), 2)

        wins = sum(1 for r in recs if r.outcome_result == "WIN")
        decided = sum(1 for r in recs if r.outcome_result in ("WIN", "LOSS"))

        return {
            "initial_capital": initial_capital,
            "final_value": round(final_value, 2),
            "total_return_pct": round(total_return, 2),
            "max_drawdown_pct": round(max_drawdown, 2),
            "sharpe_ratio": sharpe,
            "win_rate_pct": round(wins / decided * 100, 1) if decided else 0.0,
            "total_trades": n_trades,
            "data_points": data_points,
        }

    async def check_price_alerts(self, db: AsyncSession) -> List[Dict[str, Any]]:
        """
        Check watchlist items for price alert triggers and send notifications.
        Returns list of triggered alerts.
        """
        from app.db.models.watchlist import Watchlist
        from sqlalchemy import or_

        result = await db.execute(
            select(Watchlist).where(
                or_(
                    Watchlist.alert_price_above.isnot(None),
                    Watchlist.alert_price_below.isnot(None),
                )
            )
        )
        items = result.scalars().all()

        triggered = []
        for item in items:
            try:
                current_price = await self._fetch_current_price(item.symbol)
                if current_price is None or current_price <= 0:
                    continue

                alert_fired = False
                direction = None

                if item.alert_price_above and current_price >= item.alert_price_above:
                    alert_fired = True
                    direction = "ABOVE"
                elif item.alert_price_below and current_price <= item.alert_price_below:
                    alert_fired = True
                    direction = "BELOW"

                if alert_fired:
                    item.alert_triggered_at = datetime.now(timezone.utc)
                    # Clear the alert so it doesn't re-fire
                    if direction == "ABOVE":
                        item.alert_price_above = None
                    else:
                        item.alert_price_below = None

                    triggered.append({
                        "symbol": item.symbol,
                        "user_id": item.user_id,
                        "current_price": current_price,
                        "direction": direction,
                        "watchlist_id": item.id,
                    })
            except Exception as e:
                logger.warning("Price alert check failed", symbol=item.symbol, error=str(e))

        await db.flush()
        return triggered

    @staticmethod
    async def _fetch_current_price(symbol: str) -> Optional[float]:
        """Fetch current price using the data fallback chain."""
        try:
            from app.services.market_data.yahoo_service import YahooFinanceService
            result = await YahooFinanceService().get_stock_info(symbol)
            if result and result.get("price", 0) > 0:
                return float(result["price"])
        except Exception:
            pass

        try:
            from app.services.market_data.finnhub_service import get_finnhub_service
            quote = await get_finnhub_service().get_quote(symbol)
            if quote and quote.get("c", 0) > 0:
                return float(quote["c"])
        except Exception:
            pass

        return None


_performance_service: Optional[PerformanceService] = None


def get_performance_service() -> PerformanceService:
    global _performance_service
    if _performance_service is None:
        _performance_service = PerformanceService()
    return _performance_service


async def recompute_vs_market(db: AsyncSession) -> Dict[str, Any]:
    """Re-measure every tracked recommendation against what SPY actually did
    between its approval and its outcome date (one-shot repair; see spy_closes).
    Rows whose dates fall outside the available SPY history keep their value."""
    closes = await spy_closes()
    if not closes:
        return {"updated": 0, "reason": "SPY history unavailable"}
    rows = (await db.execute(
        select(Recommendation).where(
            Recommendation.outcome_tracked_at.isnot(None),
            Recommendation.outcome_return_pct.isnot(None),
            Recommendation.approved_at.isnot(None),
        )
    )).scalars().all()
    updated = skipped = 0
    for rec in rows:
        approved = rec.approved_at if rec.approved_at.tzinfo else rec.approved_at.replace(tzinfo=timezone.utc)
        end = rec.outcome_date or rec.outcome_tracked_at
        end = end if end.tzinfo else end.replace(tzinfo=timezone.utc)
        a, b = close_on_or_before(closes, approved), close_on_or_before(closes, end)
        if not a or not b:
            skipped += 1
            continue
        market = (b - a) / a * 100
        is_sell = rec.recommendation_type in (RecommendationType.SELL, RecommendationType.STRONG_SELL)
        rec.outcome_vs_market_pct = round(vs_market(rec.outcome_return_pct, market, is_sell), 2)
        updated += 1
    await db.flush()
    return {"updated": updated, "skipped": skipped, "spy_days": len(closes)}


async def audit_outcomes(db: AsyncSession) -> Dict[str, Any]:
    """How the track record was measured, by month of approval. Read-only.

    Sets what is stored beside two independent readings: what SPY really did
    over the same days, and what each call would show at the close of day 30.
    The page says calls are measured after 30 days; nothing recorded whether
    they were, or whether the market figure is SPY's or the 10%-a-year
    stand-in used when its history was unavailable."""
    from collections import defaultdict
    from statistics import median
    from app.db.models.recommendation import RecommendationType as _RT
    from app.services.market_data.alpaca_service import get_alpaca_service

    recs = (await db.execute(
        select(Recommendation).where(_scored_filter()).order_by(Recommendation.approved_at)
    )).scalars().all()
    if not recs:
        return {"months": [], "total": None}

    def utc(d):
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)

    spy = await spy_closes()
    span = (datetime.now(timezone.utc) - utc(recs[0].approved_at)).days + 10
    bars = await get_alpaca_service().get_bars_multi(sorted({r.symbol for r in recs}), days=span)
    closes = {s: {b["date"]: float(b["close"]) for b in bs} for s, bs in bars.items()}

    def pct(a, b):
        return (b - a) / a * 100 if a and b else None

    rows = []
    for r in recs:
        sell = r.recommendation_type in (_RT.SELL, _RT.STRONG_SELL)
        start = utc(r.approved_at)
        end = utc(r.outcome_date or r.outcome_tracked_at or r.approved_at)
        due = start + timedelta(days=OUTCOME_CHECK_DAYS)
        c = closes.get(r.symbol) or {}
        entry, at_start = r.current_price_at_recommendation, close_on_or_before(c, start)
        # Bars are split-adjusted and the stored entry is not.
        if entry and at_start and abs(at_start / entry - 1) > 0.15:
            entry = at_start
        raw30 = pct(entry, close_on_or_before(c, due))
        held = (end - start).days
        rows.append({
            "month": start.strftime("%Y-%m"), "symbol": r.symbol, "sell": sell, "held": held,
            "ret": directional_return(r), "market": market_return(r),
            "real": pct(close_on_or_before(spy, priced_day(start)), close_on_or_before(spy, end)),
            "assumed": SPY_ANNUAL_RETURN / 365 * held * 100,
            "ret30": None if raw30 is None else (-raw30 if sell else raw30),
            "market30": pct(close_on_or_before(spy, priced_day(start)), close_on_or_before(spy, due)),
            "result": r.outcome_result,
        })

    def avg(xs):
        xs = [x for x in xs if x is not None]
        return round(sum(xs) / len(xs), 2) if xs else None

    published = await scored_calls(db)

    def once_block(name):
        """What the page shows: each stock once per 30 days, at day 30."""
        g = [r for r in published if name == "all" or _utc(r.approved_at).strftime("%Y-%m") == name]
        w = sum(1 for r in g if r.outcome_result == "WIN")
        l = sum(1 for r in g if r.outcome_result == "LOSS")
        return {"once_n": len(g), "once_win_rate": round(w / (w + l) * 100, 1) if w + l else None,
                "once_return": avg(directional_return(r) for r in g),
                "once_market": avg(market_return(r) for r in g)}

    def block(name, g):
        w = sum(1 for x in g if x["result"] == "WIN")
        l = sum(1 for x in g if x["result"] == "LOSS")
        w30 = sum(1 for x in g if x["ret30"] is not None and x["ret30"] >= WIN_THRESHOLD_PCT)
        l30 = sum(1 for x in g if x["ret30"] is not None and x["ret30"] <= LOSS_THRESHOLD_PCT)
        both = [x for x in g if x["ret30"] is not None and x["market30"] is not None]
        return {
            "month": name, "calls": len(g), "stocks": len({x["symbol"] for x in g}),
            "sells": sum(1 for x in g if x["sell"]),
            "days_min": min(x["held"] for x in g), "days_median": median(x["held"] for x in g),
            "days_max": max(x["held"] for x in g),
            "win_rate": round(w / (w + l) * 100, 1) if w + l else None,
            "avg_return": avg(x["ret"] for x in g), "avg_market": avg(x["market"] for x in g),
            "real_market": avg(x["real"] for x in g),
            # Stored figures that equal the stand-in rather than the index.
            "assumed_market": sum(1 for x in g if x["market"] is not None
                                  and abs(x["market"] - x["assumed"]) < 0.02
                                  and (x["real"] is None or abs(x["market"] - x["real"]) > 0.05)),
            "win_rate_30": round(w30 / (w30 + l30) * 100, 1) if w30 + l30 else None,
            "avg_return_30": avg(x["ret30"] for x in both),
            "avg_market_30": avg(x["market30"] for x in both),
            "measured_30": len(both),
            **once_block(name),
        }

    months = defaultdict(list)
    for x in rows:
        months[x["month"]].append(x)
    return {"months": [block(m, months[m]) for m in sorted(months)], "total": block("all", rows)}
