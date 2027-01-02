"""
The List of 20, and where stocks stand on their charts.
GET /monthly-list/, GET /monthly-list/situations, GET /monthly-list/results, and
for the admin GET /monthly-list/admin, POST /monthly-list/make, POST
/monthly-list/open, GET /monthly-list/replacement, POST /monthly-list/replace. GET
/monthly-list/contest is how the AI models do that choose stocks beside it, and GET
/monthly-list/advice the ways of choosing that they write, to be run on the past.
POST /monthly-list/follow puts the whole list on the reader's watchlist.
"""
import re
from datetime import datetime, timezone
from typing import Any, Dict, List

import structlog
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.background import detach
from app.core.database import get_db
from app.core.security import get_current_active_user
from app.db.models.contest import ContestPick
from app.db.models.monthly_list import MonthlyList
from app.db.models.user import User
from app.services import advice, contest, monthly_list, situation

logger = structlog.get_logger()
router = APIRouter(prefix="/monthly-list", tags=["List of 20"])


def _admin(user: User = Depends(get_current_active_user)) -> User:
    if not user.is_admin:
        raise HTTPException(status_code=403, detail="Admin access required")
    return user


@router.get("/")
async def the_list(user: User = Depends(get_current_active_user), db: AsyncSession = Depends(get_db)) -> Dict[str, Any]:
    """The newest list: all of it for a subscriber, its first five stocks for a
    free account. Before it is open to customers only the admin gets one."""
    return await monthly_list.for_reader(db, user)


@router.post("/follow")
async def follow_all(user: User = Depends(get_current_active_user), db: AsyncSession = Depends(get_db)) -> Dict[str, Any]:
    """Every stock of the list that this reader does not follow yet, onto their
    watchlist. For those who may follow as many as they like."""
    from app.api.v1.watchlist import _known_technical
    from app.core.entitlements import entitlements_for
    from app.db.models.asset import Asset
    from app.db.models.watchlist import Watchlist
    if entitlements_for(user).watchlist_limit is not None:
        raise HTTPException(status_code=402, detail={"error": "watchlist_limit_reached"})
    user_id, names = user.id, [x["symbol"] for x in (await monthly_list.for_reader(db, user))["stocks"]]
    # One at a time for each reader: a second tap finds what the first one added.
    await db.execute(select(User.id).where(User.id == user_id).with_for_update())
    mine = set((await db.execute(select(Watchlist.symbol).where(Watchlist.user_id == user_id, Watchlist.symbol.in_(names)))).scalars())
    new = [s for s in names if s not in mine]
    assets = dict((await db.execute(select(Asset.symbol, Asset.id).where(Asset.symbol.in_(new)))).all())
    known = await _known_technical(db, new)
    db.add_all([Watchlist(user_id=user_id, symbol=s, asset_id=assets.get(s), alert_on_technical_signal=True, last_technical_analysis=known.get(s),
                          notes="Followed with the whole list") for s in new])
    await db.commit()
    detach(_read_followed(user_id, new))
    return {"followed": new}


async def _read_followed(user_id: int, symbols: List[str]) -> None:
    """What following a single stock starts, for each of them in turn."""
    from app.services import explanations
    from app.workers.in_process_scheduler import refresh_signal_on_follow
    for s in symbols:
        await refresh_signal_on_follow(user_id, s)
        try:
            await explanations.on_follow(s, user_id)
        except Exception as exc:
            logger.warning("[monthly list] not explained after a follow", symbol=s, error=str(exc)[:120])


@router.get("/situations")
async def situations(symbols: str = Query(..., max_length=900), user: User = Depends(get_current_active_user)) -> Dict[str, Any]:
    """Where each of these stocks stands at the last close."""
    names = [s for s in (x.strip().upper() for x in symbols.split(",")) if re.fullmatch(r"[A-Z][A-Z0-9.\-]{0,9}", s)][:80]
    return {"situations": await situation.of(names)}


@router.get("/admin")
async def overview(admin: User = Depends(_admin), db: AsyncSession = Depends(get_db)) -> Dict[str, Any]:
    """The newest list, whether customers see it, and how much of it is explained."""
    from app.services import explanations
    row, stocks, changes = await monthly_list.current(db)
    if row is None:
        return {"month": None, **await monthly_list.choosing()}
    written = await explanations.newest(db, [x["symbol"] for x in stocks], ok_only=True)
    old = row.rule != monthly_list.RULE
    return {"month": row.month, "until": row.month if old else monthly_list.until(row.month), "chosen_on": row.chosen_on.isoformat(), "open": row.published_at is not None, "of": row.ranked, "size": len(stocks),
            "explained": len(written), "warned": sum(bool(x["warnings"]) for x in stocks), "replaced": sum(c.reason != "renamed" for c in changes),
            "old_rule": old and row.published_at is None, "stocks": [] if old else [{k: x[k] for k in ("symbol", "name", "grade")} for x in stocks],
            **await monthly_list.choosing()}


@router.get("/replacement")
async def replacement(symbol: str = Query(..., max_length=10), admin: User = Depends(_admin)) -> Dict[str, Any]:
    """Which stock would take the place of this one. {"preparing": true} while
    the prices of the whole index are fetched for it: ask again."""
    try:
        got = await monthly_list.propose(symbol.upper())
    except monthly_list.CannotReplace as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    if got is None:
        detach(monthly_list.prepare())
        return {"preparing": True}
    return got


class ReplaceRequest(BaseModel):
    symbol: str
    by: str


@router.post("/replace")
async def replace(request: ReplaceRequest, admin: User = Depends(_admin)) -> Dict[str, Any]:
    """Put the stock that was shown in the place of this one. Customers who see
    the list are told, and the next morning it counts."""
    try:
        stock = await monthly_list.replace(request.symbol.upper(), "owner", by=request.by.upper())
    except monthly_list.CannotReplace as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    detach(monthly_list.after_replacing())
    return {"replaced": True, "in": {k: stock[k] for k in ("symbol", "name", "grade")}}


@router.get("/results")
async def results(user: User = Depends(get_current_active_user), db: AsyncSession = Depends(get_db)) -> Dict[str, Any]:
    """Every list so far against the S&P 500, for whoever has the list."""
    from app.services.duel import NoPrices
    try:
        got = await monthly_list.results_for(db, user)
    except NoPrices as exc:
        raise HTTPException(status_code=503, detail=str(exc))
    if got is None:
        raise HTTPException(status_code=404, detail="no list yet")
    return got


@router.post("/make")
async def make(admin: User = Depends(_admin)) -> Dict[str, Any]:
    """Choose the half-year's list now, if that was not done yet. Free."""
    detach(monthly_list.job_monthly_list())
    return {"started": True}


class OpenRequest(BaseModel):
    open: bool


@router.post("/open")
async def set_open(request: OpenRequest, admin: User = Depends(_admin), db: AsyncSession = Depends(get_db)) -> Dict[str, Any]:
    """Show the list to customers, or take it away again. Once it is shown, the
    next lists are too, and each is announced to them."""
    row = await monthly_list.latest(db)
    if row is None:
        raise HTTPException(status_code=409, detail="no list yet")
    if not request.open:
        await db.execute(update(MonthlyList).values(published_at=None))
    elif row.published_at is None:
        row.published_at = datetime.now(timezone.utc)
    await db.commit()
    return {"open": request.open}


@router.get("/contest")
async def contest_(_: User = Depends(_admin), db: AsyncSession = Depends(get_db)) -> Dict[str, Any]:
    """How the contestants do, and who has not chosen for this month."""
    month = contest.month_of()
    done = list((await db.execute(select(ContestPick.player).where(ContestPick.month == month))).scalars())
    return {**await contest.standings(db), "month": month, "choosing": await contest.choosing(),
            "waiting": [{"key": p, "name": contest.PLAYERS[p][0], **x} for p, x in (await contest.waiting(month, done)).items()]}


@router.post("/contest")
async def contest_again(_: User = Depends(_admin)) -> Dict[str, Any]:
    """Asks those who have not chosen for this month. Returns at once."""
    detach(contest.try_again())
    return {"ok": True}


@router.get("/advice")
async def advice_(_: User = Depends(_admin)) -> Dict[str, Any]:
    """The ways of choosing stocks that the four AI models wrote."""
    return await advice.state()


@router.post("/advice")
async def ask_advice(_: User = Depends(_admin)) -> Dict[str, Any]:
    """Asks those who have not finished, for about four dollars. Returns at once."""
    detach(advice.ask())
    return {"ok": True}
