"""Stock splits: move every stored price with the stock.

On a 10-for-1 split a $200 share opens at $20. A stop kept at $180 then looks
broken and a price alert fires, though nothing happened to anyone's money.
Before the open on the day a split takes effect, everything stored in that
share's price is divided by the split, and the people following it are told.
"""
from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Optional
from zoneinfo import ZoneInfo

import structlog

logger = structlog.get_logger(__name__)

APPLIED_KEY = "investment_ai:split_applied:{symbol}:{day}"


def describe(ratio: float) -> str:
    """"10 ל־1" for a split, "1 ל־10" for a reverse split."""
    return f"{ratio:g} ל־1" if ratio >= 1 else f"1 ל־{1 / ratio:g}"


async def apply_split(db, symbol: str, ratio: float, day: date) -> set:
    """Adjust what is stored for one symbol; returns who to tell. `ratio` is
    new shares per old share. The caller commits."""
    from sqlalchemy import select
    from app.db.models.asset import Asset
    from app.db.models.portfolio import Portfolio
    from app.db.models.recommendation import Recommendation, RecommendationStatus as S
    from app.db.models.watchlist import Watchlist

    def shift(row, *fields: str) -> None:
        for f in fields:
            v = getattr(row, f)
            if v:
                setattr(row, f, round(v / ratio, 4))

    before = datetime(day.year, day.month, day.day, tzinfo=timezone.utc)
    for rec in (await db.execute(select(Recommendation).where(
            Recommendation.symbol == symbol, Recommendation.created_at < before,
            Recommendation.status.in_([S.APPROVED, S.PRESENTED_TO_USER, S.ACTIONED])))).scalars():
        shift(rec, "stop_loss", "target_price", "current_price_at_recommendation")
    people = set()
    for w in (await db.execute(select(Watchlist).where(Watchlist.symbol == symbol))).scalars():
        shift(w, "alert_price_above", "alert_price_below")
        people.add(w.user_id)
    for p in (await db.execute(select(Portfolio).where(Portfolio.symbol == symbol, Portfolio.quantity > 0))).scalars():
        shift(p, "avg_buy_price", "current_price")
        p.quantity = round(p.quantity * ratio, 6)
        people.add(p.user_id)
    for a in (await db.execute(select(Asset).where(Asset.symbol == symbol))).scalars():
        shift(a, "last_price")
    return people


async def job_apply_splits(today: Optional[date] = None) -> int:
    import redis.asyncio as aioredis
    from sqlalchemy import select, union
    from app.core.config import settings
    from app.core.database import AsyncSessionLocal
    from app.db.models.notification import NotificationType
    from app.db.models.portfolio import Portfolio
    from app.db.models.recommendation import Recommendation
    from app.db.models.watchlist import Watchlist
    from app.services.market_data.alpaca_service import get_alpaca_service
    from app.services.notifications.service import NotificationService

    today = today or datetime.now(ZoneInfo("America/New_York")).date()
    async with AsyncSessionLocal() as db:
        symbols = [s for (s,) in (await db.execute(union(
            select(Recommendation.symbol), select(Watchlist.symbol), select(Portfolio.symbol)))).all()
            if not s.endswith(".TA")]
    splits = await get_alpaca_service().get_splits(symbols, today)
    if not splits:
        return 0
    done = 0
    r = aioredis.from_url(settings.REDIS_URL)
    try:
        for symbol, ratio in splits.items():
            key = APPLIED_KEY.format(symbol=symbol, day=today)
            if not await r.set(key, str(ratio), ex=60 * 86400, nx=True):
                continue
            try:
                async with AsyncSessionLocal() as db:
                    people = await apply_split(db, symbol, ratio, today)
                    await db.commit()
            except Exception as exc:
                await r.delete(key)
                logger.error("[splits] failed", symbol=symbol, error=str(exc))
                continue
            done += 1
            logger.info("[splits] applied", symbol=symbol, ratio=ratio, people=len(people))
            title = (f"✂️ {symbol}: המניה מתפצלת היום ביחס של {describe(ratio)}. המחיר למניה ישתנה בהתאם, "
                     f"אבל השווי הכולל של ההחזקה לא. הסטופ, היעד והתראות המחיר עודכנו אוטומטית.")
            for uid in people:
                try:
                    async with AsyncSessionLocal() as db:
                        await NotificationService().send_notification(
                            user_id=uid, recommendation_id=None,
                            internal_detail={"symbol": symbol, "signal": "SPLIT", "ratio": ratio, "trigger": "SPLIT"},
                            db=db, notification_type=NotificationType.ALERT, title=title)
                except Exception as exc:
                    logger.warning("[splits] notify failed", user=uid, error=str(exc))
    finally:
        await r.aclose()
    return done
