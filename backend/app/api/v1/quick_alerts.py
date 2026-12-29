"""
Quick alerts, for the admin: how the watcher stands, and a look at X.
GET /quick-alerts/admin, POST /quick-alerts/x-check
"""
from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException

from app.core.security import get_current_active_user
from app.db.models.user import User
from app.services.market_data import x_posts
from app.workers import quick_watcher

router = APIRouter(prefix="/quick-alerts", tags=["Quick alerts"])


def _admin(user: User = Depends(get_current_active_user)) -> User:
    if not user.is_admin:
        raise HTTPException(status_code=403, detail="Admin access required")
    return user


@router.get("/admin")
async def admin(user: User = Depends(_admin)) -> Dict[str, Any]:
    """The last pass, the last alerts, and the connection to X. Free."""
    return {**await quick_watcher.overview(), "x": await x_posts.state()}


@router.post("/x-check")
async def x_check(user: User = Depends(_admin)) -> Dict[str, Any]:
    """Ask X for the last posts of the accounts: ten posts, about ten cents."""
    return {**await x_posts.check(), "state": await x_posts.state()}
