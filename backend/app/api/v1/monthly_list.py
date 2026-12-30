"""
The stocks of the month, and where stocks stand on their charts.
GET /monthly-list/, GET /monthly-list/situations, GET /monthly-list/results, and
for the admin GET /monthly-list/admin, POST /monthly-list/make, POST /monthly-list/open
"""
import re
from datetime import datetime, timezone
from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.background import detach
from app.core.database import get_db
from app.core.security import get_current_active_user
from app.db.models.monthly_list import MonthlyList
from app.db.models.user import User
from app.services import monthly_list, situation

router = APIRouter(prefix="/monthly-list", tags=["Stocks of the month"])


def _admin(user: User = Depends(get_current_active_user)) -> User:
    if not user.is_admin:
        raise HTTPException(status_code=403, detail="Admin access required")
    return user


@router.get("/")
async def the_list(user: User = Depends(get_current_active_user), db: AsyncSession = Depends(get_db)) -> Dict[str, Any]:
    """The newest list: all of it for a subscriber, its first five stocks for a
    free account. Before it is open to customers only the admin gets one."""
    return await monthly_list.for_reader(db, user)


@router.get("/situations")
async def situations(symbols: str = Query(..., max_length=900), user: User = Depends(get_current_active_user)) -> Dict[str, Any]:
    """Where each of these stocks stands at the last close."""
    names = [s for s in (x.strip().upper() for x in symbols.split(",")) if re.fullmatch(r"[A-Z][A-Z0-9.\-]{0,9}", s)][:80]
    return {"situations": await situation.of(names)}


@router.get("/admin")
async def overview(admin: User = Depends(_admin), db: AsyncSession = Depends(get_db)) -> Dict[str, Any]:
    """The newest list, whether customers see it, and how much of it is explained."""
    from app.services import explanations
    row = await monthly_list.latest(db)
    if row is None:
        return {"month": None, **await monthly_list.choosing()}
    names = [x["symbol"] for x in row.stocks]
    written = await explanations.newest(db, names, ok_only=True)
    return {"month": row.month, "chosen_on": row.chosen_on.isoformat(), "open": row.published_at is not None, "of": row.ranked,
            "size": len(names), "explained": len(written), "warned": sum(bool(x["warnings"]) for x in row.stocks),
            "old_rule": row.rule != monthly_list.RULE and row.published_at is None, **await monthly_list.choosing()}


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
    """Choose this month's stocks now, if that was not done yet. Free."""
    detach(monthly_list.job_monthly_list())
    return {"started": True}


class OpenRequest(BaseModel):
    open: bool


@router.post("/open")
async def set_open(request: OpenRequest, admin: User = Depends(_admin), db: AsyncSession = Depends(get_db)) -> Dict[str, Any]:
    """Show the list to customers, or take it away again. Once it is shown, the
    next months' lists are too, and each is announced to them."""
    row = await monthly_list.latest(db)
    if row is None:
        raise HTTPException(status_code=409, detail="no list yet")
    if not request.open:
        await db.execute(update(MonthlyList).values(published_at=None))
    elif row.published_at is None:
        row.published_at = datetime.now(timezone.utc)
    await db.commit()
    return {"open": request.open}
