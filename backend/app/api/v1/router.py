"""
Main API v1 router - aggregates all sub-routers
"""
from fastapi import APIRouter

from app.api.v1 import auth, portfolio, orders, recommendations, market, watchlist, performance, backup, billing, monthly_list, quick_alerts

api_router = APIRouter(prefix="/api/v1")

api_router.include_router(auth.router)
api_router.include_router(portfolio.router)
api_router.include_router(orders.router)
api_router.include_router(recommendations.router)
api_router.include_router(market.router)
api_router.include_router(watchlist.router)
api_router.include_router(performance.router)
api_router.include_router(backup.router)
api_router.include_router(billing.router)
api_router.include_router(monthly_list.router)
api_router.include_router(quick_alerts.router)
