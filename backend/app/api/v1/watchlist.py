"""
Watchlist API routes
GET /watchlist, POST /watchlist, DELETE /watchlist/{id}, POST /watchlist/{id}/technical-analysis,
GET /watchlist/technical/{symbol}, GET /watchlist/explanations/{symbol}
"""
import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
import structlog
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func

from app.core.database import get_db
from app.core.security import get_current_active_user
from app.core.entitlements import entitlements_for
from app.core.background import detach
from app.db.models.user import User
from app.db.models.watchlist import Watchlist
from app.db.models.asset import Asset, Exchange

logger = structlog.get_logger(__name__)
router = APIRouter(prefix="/watchlist", tags=["Watchlist"])


class AddToWatchlistRequest(BaseModel):
    symbol: str
    exchange: str = "NASDAQ"
    alert_on_technical_signal: bool = True
    notes: Optional[str] = None


class WatchlistItemResponse(BaseModel):
    id: int
    symbol: str
    asset_id: Optional[int]
    alert_on_technical_signal: bool
    alert_price_above: Optional[float] = None
    alert_price_below: Optional[float] = None
    alert_triggered_at: Optional[datetime] = None
    last_technical_analysis: Optional[Dict[str, Any]]
    last_signal_sent_at: Optional[datetime]
    notes: Optional[str]
    created_at: datetime
    asset_name: Optional[str] = None
    asset_risk_level: Optional[str] = None
    current_price: Optional[float] = None
    technical_signal: Optional[str] = None

    class Config:
        from_attributes = True


async def _known_technical(db: AsyncSession, symbols: List[str]) -> Dict[str, dict]:
    """The newest technical reading the system already holds for each symbol,
    from its recommendation or from anyone else following it.

    A stock just added has no reading of its own until the next scan, and the
    dashboard showed that gap as "Wait" while the feed said "Sell"."""
    if not symbols:
        return {}
    from app.db.models.recommendation import Recommendation
    best: Dict[str, dict] = {}
    rows = (await db.execute(
        select(Watchlist.symbol, Watchlist.last_technical_analysis).where(
            Watchlist.symbol.in_(symbols))
    )).all() + (await db.execute(
        select(Recommendation.symbol, Recommendation.technical_analysis).where(
            Recommendation.symbol.in_(symbols))
        .order_by(Recommendation.created_at.desc()).limit(20 * len(symbols))
    )).all()
    for sym, ta in rows:
        if not isinstance(ta, dict) or not ta.get("timing_signal"):
            continue
        if sym not in best or str(ta.get("analysis_timestamp") or "") > str(
                best[sym].get("analysis_timestamp") or ""):
            best[sym] = ta
    return best


@router.get("/", response_model=List[WatchlistItemResponse])
async def get_watchlist(
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """Get all watchlist items for the current user."""
    result = await db.execute(
        select(Watchlist).where(Watchlist.user_id == current_user.id)
    )
    items = result.scalars().all()

    # Enrich with asset data
    symbols = [item.symbol for item in items]
    assets_result = await db.execute(select(Asset).where(Asset.symbol.in_(symbols)))
    assets = {a.symbol: a for a in assets_result.scalars().all()}

    known = await _known_technical(
        db, [i.symbol for i in items if not i.last_technical_analysis])

    response = []
    for item in items:
        asset = assets.get(item.symbol)
        tech = item.last_technical_analysis or known.get(item.symbol) or {}
        response.append(WatchlistItemResponse(
            id=item.id,
            symbol=item.symbol,
            asset_id=item.asset_id,
            alert_on_technical_signal=item.alert_on_technical_signal,
            alert_price_above=item.alert_price_above,
            alert_price_below=item.alert_price_below,
            alert_triggered_at=item.alert_triggered_at,
            last_technical_analysis=tech or None,
            last_signal_sent_at=item.last_signal_sent_at,
            notes=item.notes,
            created_at=item.created_at,
            asset_name=asset.name if asset else None,
            asset_risk_level=asset.risk_level.value if asset else None,
            current_price=asset.last_price if asset else tech.get("current_price"),
            technical_signal=tech.get("timing_signal"),
        ))

    return response


async def _may_read(db: AsyncSession, user: User, symbol: str) -> bool:
    """Whether it is a stock of theirs: they follow it, hold it or see it on the
    month's list. A subscriber may read about any other too; a free account is
    refused here."""
    from app.db.models.portfolio import Portfolio
    from app.services import monthly_list
    mine = (await db.execute(select(Watchlist.id).where(
        Watchlist.user_id == user.id, Watchlist.symbol == symbol))).first() or (await db.execute(
            select(Portfolio.id).where(Portfolio.user_id == user.id, Portfolio.symbol == symbol, Portfolio.quantity > 0))).first() \
        or symbol in await monthly_list.visible(db, user)
    if not mine and not entitlements_for(user).full_research:
        raise HTTPException(status_code=status.HTTP_402_PAYMENT_REQUIRED, detail={"error": "research_locked"})
    return bool(mine)


@router.get("/technical/{symbol}")
async def get_technical(
    symbol: str,
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    """The chart of a US stock and its indicators, for a reader who does not
    follow it yet. For the same stocks as its explanation."""
    from app.services import chart_reading
    symbol = symbol.upper()
    if not re.fullmatch(r"[A-Z][A-Z0-9.\-]{0,9}", symbol) or symbol.endswith(".TA"):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="not a US stock")
    await _may_read(db, current_user, symbol)
    await db.commit()  # the connection is not held while the prices come
    got = await chart_reading.of(symbol)
    if got is None:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="no prices")
    return got


@router.get("/explanations/{symbol}")
async def get_explanation(
    symbol: str,
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    """What the company has going for it, what could hurt it and what to look at
    next, in the reader's language. For the stocks they follow or hold or see on
    the month's list, and for subscribers any stock that was explained."""
    from app.services import explanations
    from app.workers.cost_guard import budget_exceeded
    symbol = symbol.upper()
    mine = await _may_read(db, current_user, symbol)
    row = (await explanations.newest(db, [symbol], ok_only=True)).get(symbol)
    if row is not None:
        name = (await db.execute(select(Asset.name).where(Asset.symbol == symbol))).scalar_one_or_none()
        return {"status": "ready", **await explanations.for_reader(db, row, getattr(current_user, "preferred_language", None), name)}
    if mine and symbol not in await explanations.followed(db):
        return {"status": "not_covered"}  # a fund, or listed outside the US
    if (await explanations.newest(db, [symbol])).get(symbol) is not None:
        return {"status": "no_data"}
    return {"status": "paused" if await budget_exceeded() else "preparing"}


@router.post("/", response_model=WatchlistItemResponse, status_code=status.HTTP_201_CREATED)
async def add_to_watchlist(
    request: AddToWatchlistRequest,
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """Add a symbol to the user's watchlist."""
    symbol = request.symbol.upper()

    # Check if already in watchlist
    existing_result = await db.execute(
        select(Watchlist).where(
            Watchlist.user_id == current_user.id,
            Watchlist.symbol == symbol,
        )
    )
    if existing_result.scalar_one_or_none():
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"{symbol} is already in your watchlist",
        )

    # Tier limit. Checked after the duplicate check on purpose: re-adding a
    # stock already followed should say "already there", not "upgrade".
    ent = entitlements_for(current_user)
    if ent.watchlist_limit is not None:
        count = (await db.execute(
            select(func.count()).select_from(Watchlist).where(
                Watchlist.user_id == current_user.id
            )
        )).scalar_one()
        if count >= ent.watchlist_limit:
            # 402 rather than 403: this is not a permission error to argue
            # with, it is a priced limit, and the app keys its upgrade prompt
            # off this status.
            raise HTTPException(
                status_code=status.HTTP_402_PAYMENT_REQUIRED,
                detail={
                    "error": "watchlist_limit_reached",
                    "limit": ent.watchlist_limit,
                    "tier": ent.tier,
                    "message_he": (
                        f"בתוכנית החינמית אפשר לעקוב אחרי {ent.watchlist_limit} מניות. "
                        "לשדרוג למעקב ללא הגבלה, עבור למנוי."
                    ),
                    "message_en": (
                        f"The free plan follows up to {ent.watchlist_limit} stocks. "
                        "Upgrade for unlimited tracking."
                    ),
                },
            )

    # Try to find or create asset record
    asset_result = await db.execute(select(Asset).where(Asset.symbol == symbol))
    asset = asset_result.scalar_one_or_none()

    if not asset:
        try:
            exchange_enum = Exchange(request.exchange.upper())
        except ValueError:
            exchange_enum = Exchange.NASDAQ

        # Fetch basic info to create asset record
        if exchange_enum == Exchange.TASE:
            from app.services.market_data.tase_service import TASEService
            svc = TASEService()
            info = await svc.get_tase_stock_info(symbol)
        else:
            from app.services.market_data.yahoo_service import YahooFinanceService
            svc = YahooFinanceService()
            info = await svc.get_stock_info(symbol)

        name = info.get("name") or symbol
        if name == symbol and exchange_enum != Exchange.TASE:
            from app.services.market_data.alpaca_service import get_alpaca_service
            name = await get_alpaca_service().get_company_name(symbol) or symbol

        from app.db.models.asset import AssetType, RiskLevel
        asset = Asset(
            symbol=symbol,
            name=name,
            exchange=exchange_enum,
            asset_type=AssetType.STOCK,
            # The stocks of the month are chosen from the members of the two
            # indexes, which the weekly loader marks; not from what someone follows.
            in_universe=False,
            is_active_in_pool=False,
            risk_level=RiskLevel.MEDIUM,
            sector=info.get("sector"),
            country=info.get("country", "US"),
            last_price=info.get("price"),
        )
        db.add(asset)
        await db.flush()

    known = (await _known_technical(db, [symbol])).get(symbol)
    watchlist_item = Watchlist(
        user_id=current_user.id,
        symbol=symbol,
        asset_id=asset.id if asset else None,
        alert_on_technical_signal=request.alert_on_technical_signal,
        last_technical_analysis=known,
        notes=request.notes,
    )
    db.add(watchlist_item)
    await db.flush()

    # Both run behind the answer, and must find the new row.
    await db.commit()
    from app.services import explanations
    from app.workers.in_process_scheduler import refresh_signal_on_follow
    detach(refresh_signal_on_follow(current_user.id, symbol))
    detach(explanations.on_follow(symbol, current_user.id))

    return WatchlistItemResponse(
        id=watchlist_item.id,
        symbol=watchlist_item.symbol,
        asset_id=watchlist_item.asset_id,
        alert_on_technical_signal=watchlist_item.alert_on_technical_signal,
        last_technical_analysis=known,
        last_signal_sent_at=None,
        notes=watchlist_item.notes,
        created_at=watchlist_item.created_at,
        asset_name=asset.name if asset else None,
        asset_risk_level=asset.risk_level.value if asset else None,
        current_price=asset.last_price if asset else None,
        technical_signal=(known or {}).get("timing_signal"),
    )


@router.delete("/{watchlist_id}")
async def remove_from_watchlist(
    watchlist_id: int,
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """Remove a symbol from the user's watchlist."""
    result = await db.execute(
        select(Watchlist).where(
            Watchlist.id == watchlist_id,
            Watchlist.user_id == current_user.id,
        )
    )
    item = result.scalar_one_or_none()

    if not item:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Watchlist item not found")

    await db.delete(item)

    return {"message": f"Removed {item.symbol} from watchlist", "id": watchlist_id}


@router.post("/{watchlist_id}/technical-analysis")
async def run_technical_analysis(
    watchlist_id: int,
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Trigger on-demand technical analysis for a watchlist item.
    Runs the TechnicalAnalystAgent and returns results immediately.
    """
    result = await db.execute(
        select(Watchlist).where(
            Watchlist.id == watchlist_id,
            Watchlist.user_id == current_user.id,
        )
    )
    item = result.scalar_one_or_none()

    if not item:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Watchlist item not found")

    # Get exchange from asset
    exchange = "NASDAQ"
    if item.asset_id:
        asset_result = await db.execute(select(Asset).where(Asset.id == item.asset_id))
        asset = asset_result.scalar_one_or_none()
        if asset:
            exchange = asset.exchange.value

    from app.agents.workflow import run_technical_workflow
    technical_result = await run_technical_workflow(
        symbol=item.symbol,
        exchange=exchange,
        watchlist_item_id=watchlist_id,
        user_id=current_user.id,
        language=getattr(current_user, "preferred_language", "en") or "en",
    )

    tech_analysis = technical_result.get("technical_analysis")

    if tech_analysis:
        item.last_technical_analysis = tech_analysis
        item.last_signal_sent_at = datetime.now(timezone.utc)
        await db.flush()

    return {
        "watchlist_id": watchlist_id,
        "symbol": item.symbol,
        "technical_analysis": tech_analysis,
        "workflow_status": technical_result.get("workflow_status"),
        "error": technical_result.get("error"),
    }


@router.put("/{watchlist_id}/settings")
async def update_watchlist_settings(
    watchlist_id: int,
    alert_on_technical_signal: bool,
    notes: Optional[str] = None,
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """Update settings for a watchlist item."""
    result = await db.execute(
        select(Watchlist).where(
            Watchlist.id == watchlist_id,
            Watchlist.user_id == current_user.id,
        )
    )
    item = result.scalar_one_or_none()

    if not item:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Watchlist item not found")

    item.alert_on_technical_signal = alert_on_technical_signal
    if notes is not None:
        item.notes = notes
    await db.flush()

    return {"message": "Watchlist settings updated", "id": watchlist_id}


class PriceAlertRequest(BaseModel):
    alert_price_above: Optional[float] = None
    alert_price_below: Optional[float] = None


@router.put("/{watchlist_id}/alert")
async def set_price_alert(
    watchlist_id: int,
    request: PriceAlertRequest,
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """Set price alert thresholds for a watchlist item."""
    result = await db.execute(
        select(Watchlist).where(
            Watchlist.id == watchlist_id,
            Watchlist.user_id == current_user.id,
        )
    )
    item = result.scalar_one_or_none()
    if not item:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Watchlist item not found")

    item.alert_price_above = request.alert_price_above
    item.alert_price_below = request.alert_price_below
    item.alert_triggered_at = None  # Reset any previous trigger
    await db.flush()

    return {
        "message": "Price alert set",
        "symbol": item.symbol,
        "alert_price_above": item.alert_price_above,
        "alert_price_below": item.alert_price_below,
    }
