"""
Market Data API routes
GET /market/search, GET /market/asset/{symbol}, GET /market/tase/search, GET /market/pool
"""
import asyncio
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional
import structlog
from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from app.core.database import get_db
from app.core.security import get_current_active_user
from app.db.models.user import User
from app.db.models.asset import Asset, Exchange, AssetType, RiskLevel
from app.services.market_data.yahoo_service import YahooFinanceService
from app.services.market_data.tase_service import TASEService

logger = structlog.get_logger(__name__)
router = APIRouter(prefix="/market", tags=["Market Data"])

from app.core.background import detach as _detach  # noqa: F401
# Background tasks are started through app.core.background.detach: asyncio
# keeps only a weak reference to a bare create_task, so the collector can stop
# a long job partway with no error and no log. The helper moved out of this
# module because watchlist.py needed it too.


class AssetPoolResponse(BaseModel):
    id: int
    symbol: str
    name: str
    exchange: str
    asset_type: str
    risk_level: str
    sector: Optional[str]
    country: str
    last_price: Optional[float]
    market_cap: Optional[float]
    pe_ratio: Optional[float]
    sentiment_score: float
    fundamental_score: float
    is_active_in_pool: bool

    class Config:
        from_attributes = True


@router.get("/search")
async def search_market(
    q: str = Query(min_length=1),
    exchange: Optional[str] = None,
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """Search for stocks by ticker or company name.

    Order: our own pool (analysed stocks, which carry recommendations), then
    every US listing from Finnhub, then Yahoo's exact-ticker lookup as a last
    resort. Exact ticker matches come first in each.
    """
    q_up = q.strip().upper()

    pool_query = select(Asset).where(
        Asset.symbol.ilike(f"%{q}%") | Asset.name.ilike(f"%{q}%")
    ).limit(10)
    pool_assets = (await db.execute(pool_query)).scalars().all()
    pool_symbols = {a.symbol for a in pool_assets}

    results = [{
        "symbol": a.symbol,
        "name": a.name,
        "exchange": a.exchange.value,
        "type": a.asset_type.value,
        "currency": "ILS" if a.exchange == Exchange.TASE else "USD",
        "in_pool": True,
    } for a in pool_assets]

    from app.services.market_data.finnhub_service import get_finnhub_service
    seen = set(pool_symbols)
    for r in await get_finnhub_service().search_symbols(q):
        if r["symbol"] not in seen:
            seen.add(r["symbol"])
            results.append({**r, "in_pool": False})

    # Nothing found anywhere: try the ticker as typed (covers listings the
    # search index has not caught up with yet).
    if not any(r["symbol"] == q_up for r in results):
        try:
            for r in await YahooFinanceService().search_stocks(q):
                if r.get("symbol") and r["symbol"] not in seen:
                    seen.add(r["symbol"])
                    results.append({**r, "in_pool": False})
        except Exception:
            pass

    # Exact ticker first, then tickers that start with the query, then the rest.
    def rank(r):
        sym = (r.get("symbol") or "").upper()
        return (0 if sym == q_up else 1 if sym.startswith(q_up) else 2)
    results.sort(key=rank)
    return results[:20]


@router.get("/tase/search")
async def search_tase(
    q: str = Query(min_length=1),
    current_user: User = Depends(get_current_active_user),
):
    """Search Israeli stocks on TASE."""
    tase = TASEService()
    results = await tase.search_tase(q)
    return results


@router.get("/pool", response_model=List[AssetPoolResponse])
async def get_asset_pool(
    active_only: bool = True,
    exchange: Optional[str] = None,
    risk_level: Optional[str] = None,
    sector: Optional[str] = None,
    limit: int = 100,
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """Get the active asset pool being scanned by AI agents."""
    query = select(Asset)

    if active_only:
        query = query.where(Asset.is_active_in_pool == True)

    if exchange:
        try:
            exchange_enum = Exchange(exchange.upper())
            query = query.where(Asset.exchange == exchange_enum)
        except ValueError:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Invalid exchange: {exchange}",
            )

    if risk_level:
        try:
            risk_enum = RiskLevel(risk_level.upper())
            query = query.where(Asset.risk_level == risk_enum)
        except ValueError:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Invalid risk level: {risk_level}",
            )

    if sector:
        query = query.where(Asset.sector.ilike(f"%{sector}%"))

    query = query.limit(limit)
    result = await db.execute(query)
    assets = result.scalars().all()

    return [
        AssetPoolResponse(
            id=a.id,
            symbol=a.symbol,
            name=a.name,
            exchange=a.exchange.value,
            asset_type=a.asset_type.value,
            risk_level=a.risk_level.value,
            sector=a.sector,
            country=a.country,
            last_price=a.last_price,
            market_cap=a.market_cap,
            pe_ratio=a.pe_ratio,
            sentiment_score=a.sentiment_score,
            fundamental_score=a.fundamental_score,
            is_active_in_pool=a.is_active_in_pool,
        )
        for a in assets
    ]


@router.get("/asset/{symbol}")
async def get_asset_data(
    symbol: str,
    include_sentiment: bool = True,
    include_technical: bool = False,
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Get comprehensive real-time data for a specific asset.
    Fetches from Yahoo Finance or TASE based on the asset's exchange.
    """
    symbol = symbol.upper()

    # Check our DB first
    asset_result = await db.execute(select(Asset).where(Asset.symbol == symbol))
    asset = asset_result.scalar_one_or_none()

    is_tase = asset and asset.exchange == Exchange.TASE

    live_data: Optional[Dict[str, Any]] = None
    live_error: Optional[str] = None

    try:
        if is_tase:
            tase = TASEService()
            live_data = await tase.get_tase_stock_info(symbol)
        else:
            yahoo = YahooFinanceService()
            live_data = await yahoo.get_stock_info(symbol)

        if not live_data or live_data.get("price", 0) == 0:
            live_data = None
            live_error = "Live price unavailable"
    except Exception as e:
        live_error = str(e)
        logger.warning("Live data fetch failed", symbol=symbol, error=live_error)

    # Fall back to DB-cached data when live feed is down
    if live_data is None:
        if asset is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Symbol {symbol} not found in pool and live data unavailable",
            )
        # Build a partial response from what we have in the DB
        live_data = {
            "price": asset.last_price or 0.0,
            "previous_close": asset.last_price or 0.0,
            "volume": 0,
            "market_cap": asset.market_cap or 0.0,
            "pe_ratio": asset.pe_ratio,
            "name": asset.name,
            "sector": asset.sector,
            "country": asset.country,
            "currency": "ILS" if asset.exchange == Exchange.TASE else "USD",
            "exchange": asset.exchange.value,
        }

    result = {
        "symbol": symbol,
        "exchange": "TASE" if is_tase else live_data.get("exchange", "NASDAQ"),
        "data": live_data,
        "live_data": live_error is None,
        "live_error": live_error,
        "in_pool": asset is not None and asset.is_active_in_pool,
        "pool_data": {
            "fundamental_score": asset.fundamental_score if asset else None,
            "sentiment_score": asset.sentiment_score if asset else None,
            "risk_level": asset.risk_level.value if asset else None,
            "last_analyzed_at": asset.last_analyzed_at.isoformat() if asset and asset.last_analyzed_at else None,
        } if asset else None,
    }

    if include_technical and not is_tase and live_error is None:
        try:
            from app.agents.workflow import run_technical_workflow
            tech = await run_technical_workflow(symbol, live_data.get("exchange", "NASDAQ"))
            result["technical_analysis"] = tech.get("technical_analysis")
        except Exception as te:
            logger.warning("Technical analysis failed", symbol=symbol, error=str(te))

    return result


class AddToPoolRequest(BaseModel):
    symbol: str
    exchange: str = "NASDAQ"


@router.post("/pool/add")
async def add_to_pool(
    body: Optional[AddToPoolRequest] = None,
    symbol: Optional[str] = None,
    exchange: Optional[str] = None,
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """Add a new asset to the scanning pool (admin action).

    Accepts either a JSON body ``{"symbol": "AAPL", "exchange": "NASDAQ"}``
    or legacy query params ``?symbol=AAPL&exchange=NASDAQ``.
    """
    # Resolve symbol / exchange from body or query params
    resolved_symbol: str = (body.symbol if body else None) or symbol or ""
    resolved_exchange: str = (body.exchange if body else None) or exchange or "NASDAQ"

    if not current_user.is_admin:
        raise HTTPException(status_code=403, detail="Admin access required")

    if not resolved_symbol:
        from fastapi import HTTPException as _HTTPException
        raise _HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="symbol is required (provide via JSON body or query param)",
        )

    symbol = resolved_symbol.upper()

    existing = await db.execute(select(Asset).where(Asset.symbol == symbol))
    if existing.scalar_one_or_none():
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"{symbol} is already in the pool",
        )

    try:
        exchange_enum = Exchange(resolved_exchange.upper())
    except ValueError:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Invalid exchange: {resolved_exchange}")

    # Fetch basic info
    try:
        if exchange_enum == Exchange.TASE:
            tase = TASEService()
            info = await tase.get_tase_stock_info(symbol)
        else:
            yahoo = YahooFinanceService()
            info = await yahoo.get_stock_info(symbol)
    except Exception:
        info = {}

    asset = Asset(
        symbol=symbol,
        name=info.get("name", symbol),
        exchange=exchange_enum,
        asset_type=AssetType.STOCK,
        in_universe=False,  # added by hand: not a member of the indexes, see watchlist.py
        is_active_in_pool=True,
        risk_level=RiskLevel.MEDIUM,
        sector=info.get("sector"),
        country=info.get("country", "US"),
        last_price=info.get("price"),
        market_cap=info.get("market_cap"),
        pe_ratio=info.get("pe_ratio"),
    )
    db.add(asset)
    await db.flush()

    return {"message": f"{symbol} added to pool", "asset_id": asset.id}


@router.post("/pool/seed")
async def seed_pool(
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """Seed the asset pool with curated stocks."""
    if not current_user.is_admin:
        raise HTTPException(status_code=403, detail="Admin access required")
    from app.db.seed import seed_asset_pool
    result = await seed_asset_pool(db)
    return result


@router.post("/universe/load")
async def load_universe_endpoint(
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """Load S&P 500 + S&P 400 constituents into the universe (admin action)."""
    if not current_user.is_admin:
        raise HTTPException(status_code=403, detail="Admin access required")
    from app.workers.universe_loader import load_universe
    result = await load_universe(db)
    return result


@router.post("/universe/backfill-beta")
async def backfill_beta_endpoint(
    current_user: User = Depends(get_current_active_user),
):
    """Measure beta for universe stocks that have never had it measured.

    Runs detached: one provider call per symbol, rate-limited to roughly one a
    second, so a few hundred symbols take minutes — well past any HTTP timeout.
    The scheduled Sunday run does the same thing; this exists so the first fill
    does not have to wait for it.
    """
    if not current_user.is_admin:
        raise HTTPException(status_code=403, detail="Admin access required")

    from app.workers.beta_backfill import job_backfill_beta, get_backfill_status

    status_now = await get_backfill_status()
    if status_now.get("running"):
        return {"started": False, "already_running": True, **status_now,
                "detail": "A backfill is already running — let it finish."}

    # Hold a reference until the task completes. asyncio keeps only a weak one,
    # so a fire-and-forget task can be garbage-collected mid-run: the loop stops
    # partway through with no error anywhere, which is exactly what a run that
    # halts around symbol 750 of 900 looks like.
    _detach(job_backfill_beta())

    return {"started": True,
            "detail": "Beta backfill running in the background — volatility badges "
                      "appear on cards as symbols are measured."}


@router.get("/universe/backfill-beta/status")
async def backfill_beta_status(
    current_user: User = Depends(get_current_active_user),
):
    """Progress of an in-flight beta backfill, so the panel can show a live
    count instead of leaving the admin to guess whether it is still working."""
    if not current_user.is_admin:
        raise HTTPException(status_code=403, detail="Admin access required")
    from app.workers.beta_backfill import get_backfill_status

    return await get_backfill_status()


@router.post("/universe/screen")
async def run_screener_endpoint(
    current_user: User = Depends(get_current_active_user),
):
    """Start the pre-screener in the background.

    Scoring ~900 symbols means downloading months of price history for each,
    which takes minutes — far past any HTTP client timeout. The run is started
    detached and its progress is polled via /universe/screen-status.
    """
    if not current_user.is_admin:
        raise HTTPException(status_code=403, detail="Admin access required")

    from app.workers.pre_screener import get_status, run_pre_screener_background

    status = await get_status()
    if status.get("running"):
        return {
            "started": False,
            "already_running": True,
            "phase": status.get("phase"),
            "message": "הסקרינר כבר רץ ברקע",
        }

    _detach(run_pre_screener_background())
    return {
        "started": True,
        "message": "הסקרינר רץ ברקע — ההתקדמות מתעדכנת כאן. זה לוקח כמה דקות.",
    }


@router.get("/universe/screen-status")
async def screener_status(current_user: User = Depends(get_current_active_user)):
    """Progress of the current (or last) pre-screener run."""
    from app.workers.pre_screener import get_status
    return await get_status()


# ─── Redis-backed scan state ──────────────────────────────────────────────────
# Railway runs 4 uvicorn workers (separate processes). An in-process dict is
# NOT shared across workers — the POST and GET would hit different workers and
# the status would always read as 0. Redis is shared, so all workers see the
# same state.

import json as _json

_SCAN_KEY = "investment_ai:scan_state"
_SCAN_DEFAULT: dict = {
    "running": False, "total": 0, "scanned": 0, "approved": 0,
    "rejected": 0, "errors": 0, "symbols_done": [],
    "started_at": None, "finished_at": None, "error": None,
}


async def _scan_state_get() -> dict:
    try:
        import redis.asyncio as aioredis
        from app.core.config import settings
        r = aioredis.from_url(settings.REDIS_URL, decode_responses=True)
        data = await r.get(_SCAN_KEY)
        await r.aclose()
        return _json.loads(data) if data else dict(_SCAN_DEFAULT)
    except Exception:
        return dict(_SCAN_DEFAULT)


async def _scan_state_set(state: dict) -> None:
    try:
        import redis.asyncio as aioredis
        from app.core.config import settings
        r = aioredis.from_url(settings.REDIS_URL, decode_responses=True)
        await r.set(_SCAN_KEY, _json.dumps(state), ex=7200)
        await r.aclose()
    except Exception:
        pass


async def _run_scan_background(symbols_with_meta: list[dict]) -> None:
    """Background task: scan stocks 3 at a time, update Redis state as we go."""
    import asyncio as _aio
    from app.agents.workflow import run_investment_workflow
    from app.core.database import AsyncSessionLocal
    from app.db.models.asset import Asset as AssetModel
    from app.workers.cost_guard import budget_exceeded, is_no_price_result, record_analysis_cost, was_paid
    from sqlalchemy import update as sa_update

    state = await _scan_state_get()
    state.update({
        "running": True, "scanned": 0, "approved": 0, "rejected": 0,
        "errors": 0, "symbols_done": [], "finished_at": None, "error": None,
    })
    await _scan_state_set(state)

    BATCH = 3
    try:
        for i in range(0, len(symbols_with_meta), BATCH):
            if await budget_exceeded():
                state["error"] = "הניתוחים מושהים או שהגעת לתקרת ההוצאה"
                break
            batch = symbols_with_meta[i: i + BATCH]
            results = await _aio.gather(
                *[
                    run_investment_workflow(
                        symbol=s["symbol"],
                        exchange=s["exchange"],
                    )
                    for s in batch
                ],
                return_exceptions=True,
            )
            await record_analysis_cost(sum(isinstance(r, dict) and was_paid(r) and not is_no_price_result(r) for r in results))
            now = datetime.now(timezone.utc)
            analyzed_symbols: list[str] = []
            for s, r in zip(batch, results):
                state["scanned"] += 1
                state["symbols_done"].append(s["symbol"])
                if isinstance(r, Exception):
                    state["errors"] += 1
                elif isinstance(r, dict) and r.get("workflow_status") in ("completed", "saved"):
                    state["approved"] += 1
                    analyzed_symbols.append(s["symbol"])
                else:
                    state["rejected"] += 1

            # Update last_analyzed_at so next pre-screener run rotates correctly
            if analyzed_symbols:
                try:
                    async with AsyncSessionLocal() as db:
                        await db.execute(
                            sa_update(AssetModel)
                            .where(AssetModel.symbol.in_(analyzed_symbols))
                            .values(last_analyzed_at=now)
                        )
                        await db.commit()
                except Exception as db_exc:
                    logger.warning("Failed to update last_analyzed_at", error=str(db_exc))

            await _scan_state_set(state)
            await _aio.sleep(1)
    except Exception as exc:
        state["error"] = str(exc)
    finally:
        state["running"] = False
        state["finished_at"] = datetime.now(timezone.utc).isoformat()
        await _scan_state_set(state)


@router.post("/pool/scan-now")
async def scan_pool_now(
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Start a full AI scan of all active pool stocks in the background.
    Returns immediately — poll GET /pool/scan-status for progress.
    """
    if not current_user.is_admin:
        raise HTTPException(status_code=403, detail="Admin access required")

    from sqlalchemy import select
    from app.db.models.asset import Asset

    current = await _scan_state_get()
    if current.get("running"):
        return {"started": False, "message": "Scan already running", "status": current}

    result = await db.execute(select(Asset).where(Asset.is_active_in_pool == True))
    assets = result.scalars().all()

    if not assets:
        return {"started": False, "error": "No assets in active pool. Run the screener first."}

    symbols_meta = [
        {"symbol": a.symbol, "exchange": a.exchange.value}
        for a in assets
    ]

    # Write initial state to Redis before starting the task
    init_state = dict(_SCAN_DEFAULT)
    init_state.update({
        "running": True, "total": len(symbols_meta),
        "started_at": datetime.now(timezone.utc).isoformat(),
    })
    await _scan_state_set(init_state)

    _detach(_run_scan_background(symbols_meta))

    return {
        "started": True,
        "total": len(symbols_meta),
        "message": f"Scanning {len(symbols_meta)} stocks in background. Poll /pool/scan-status for progress.",
    }


@router.get("/pool/scan-status")
async def scan_status(current_user: User = Depends(get_current_active_user)):
    """Return current background scan progress (reads from Redis — shared across all workers)."""
    return await _scan_state_get()


@router.get("/universe/stats")
async def universe_stats(
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """Return universe size, active pool counts, and top-scored candidates."""
    from sqlalchemy import func as sqlfunc
    from app.db.models.asset import Asset

    total_universe = await db.execute(
        select(sqlfunc.count(Asset.id)).where(Asset.in_universe == True)
    )
    active_pool = await db.execute(
        select(sqlfunc.count(Asset.id)).where(Asset.is_active_in_pool == True)
    )
    seeded = await db.execute(
        select(sqlfunc.count(Asset.id)).where(
            Asset.is_active_in_pool == True, Asset.in_universe == False
        )
    )

    # How much of the universe has had its volatility actually measured. The
    # backfill is otherwise invisible: it runs in the background and the only
    # evidence is a badge appearing on some cards but not others, which reads
    # as a bug rather than as progress.
    beta_measured = await db.execute(
        select(sqlfunc.count(Asset.id)).where(
            Asset.in_universe == True, Asset.beta.isnot(None)
        )
    )

    top_result = await db.execute(
        select(Asset.symbol, Asset.long_score)
        .where(Asset.is_active_in_pool == True)
        .order_by(Asset.long_score.desc(), Asset.symbol.asc())
        .limit(20)
    )

    from app.workers.pre_screener import get_last_churn
    churn = await get_last_churn() or {}

    return {
        "universe_total": total_universe.scalar(),
        "seeded_pool": seeded.scalar(),
        "active_pool": active_pool.scalar(),
        "beta_measured": beta_measured.scalar(),
        "top_candidates": [
            {"symbol": r[0], "score": round(r[1], 1)}
            for r in top_result.fetchall()
        ],
        "pool_changes": {
            "ran_at":        churn.get("ran_at"),
            "entered":       churn.get("entered", []),
            "exited":        churn.get("exited", []),
            "held_sticky":   len(churn.get("held_sticky", [])),
            "universe_size": churn.get("universe_size"),
            "data_fetched":  churn.get("data_fetched"),
            "passed_filter": churn.get("passed_filter"),
            "aborted":       churn.get("aborted", False),
            "abort_reason":  churn.get("abort_reason"),
            "no_data_count":  churn.get("no_data_count"),
            "no_data_sample": churn.get("no_data_sample", []),
        },
    }


# ─── Simulation / Testing ────────────────────────────────────────────────────

@router.post("/simulate/morning-brief")
async def simulate_morning_brief(
    current_user: User = Depends(get_current_active_user),
):
    """Admin: send yourself today's morning brief now, in your language."""
    if not current_user.is_admin:
        raise HTTPException(status_code=403, detail="Admin access required")

    from app.workers.morning_brief import send_morning_briefs
    return await send_morning_briefs(only_user=current_user.id)


@router.post("/simulate/daily-status")
async def simulate_daily_status(
    current_user: User = Depends(get_current_active_user),
):
    """Admin: send the admin morning status message now."""
    if not current_user.is_admin:
        raise HTTPException(status_code=403, detail="Admin access required")

    from app.workers.system_health import job_daily_status
    await job_daily_status()
    return {"sent": True}


@router.post("/simulate/ta-scan-now")
async def simulate_ta_scan(
    current_user: User = Depends(get_current_active_user),
):
    """Admin: run TA scan immediately (normally runs every 30 min)."""
    if not current_user.is_admin:
        raise HTTPException(status_code=403, detail="Admin access required")

    from app.workers.in_process_scheduler import job_daily_ta_scan
    _detach(job_daily_ta_scan())
    return {"started": True, "message": "TA scan running in background — check notifications inbox in ~1 min"}


@router.get("/ta-scan/heartbeat")
async def ta_scan_heartbeat(current_user: User = Depends(get_current_active_user)):
    """When did the 30-min background TA scan last complete, and with what
    result — lets the admin confirm the scheduler is alive."""
    import redis.asyncio as aioredis
    from app.core.config import settings

    r = aioredis.from_url(settings.REDIS_URL)
    try:
        raw = await r.get("investment_ai:ta_scan:heartbeat")
    finally:
        await r.aclose()
    if not raw:
        return {"last_run": None, "detail": "no scan recorded yet"}
    parts = raw.decode().split("|")
    stats = dict(p.split("=", 1) for p in parts[1:] if "=" in p)
    return {"last_run": parts[0], **stats}


_AI_CHECK_KEY = "investment_ai:ai_engines_check"


async def _ai_check_state_get() -> dict:
    try:
        import redis.asyncio as aioredis
        from app.core.config import settings
        r = aioredis.from_url(settings.REDIS_URL, decode_responses=True)
        raw = await r.get(_AI_CHECK_KEY)
        await r.aclose()
        return _json.loads(raw) if raw else {}
    except Exception:
        return {}


async def _ai_check_state_set(state: dict) -> None:
    try:
        import redis.asyncio as aioredis
        from app.core.config import settings
        r = aioredis.from_url(settings.REDIS_URL, decode_responses=True)
        await r.set(_AI_CHECK_KEY, _json.dumps(state), ex=3600)
        await r.aclose()
    except Exception:
        pass


async def _run_ai_engines_check(sym: str) -> None:
    """Background task: run one full analysis and store the per-engine report.

    Nothing is published. A stock typed in to test the engines used to land in
    the feed, and in the track record, as if the system had chosen it."""
    from app.services.experiment import analyse
    try:
        state = await analyse(sym, "TASE" if sym.endswith(".TA") else "NASDAQ")
        from app.workers.cost_guard import record_analysis_cost, was_paid
        await record_analysis_cost(int(was_paid(state) and not state.get("data_fetcher_error")))
        result = await _build_ai_check_report(sym, state)
        result["running"] = False
        await _ai_check_state_set(result)
    except Exception as exc:
        logger.error(f"[ai-engines-check] failed: {exc}")
        await _ai_check_state_set({"running": False, "symbol": sym, "error": str(exc)})


async def _probe_grok(sym: str) -> dict:
    """Directly call the Grok X-sentiment source and surface its raw result,
    including any error (auth / model-not-found / no posts), so step-6 tells us
    exactly why grok/X is 0 instead of swallowing it."""
    from app.core.config import settings
    from app.services.market_data.sentiment_service import SentimentService
    if not settings.X_SEARCH_ENABLED:
        return {"ok": False, "detail": "switched off on purpose: X is billed per post found (X_SEARCH_ENABLED)"}
    if not (settings.XAI_API_KEY or "").strip():
        return {"ok": False, "detail": "XAI_API_KEY not set in this service"}
    if sym.endswith(".TA"):
        return {"ok": False, "detail": "skipped for TASE symbols"}
    try:
        res = await SentimentService()._get_grok_x_sentiment(sym)
    except Exception as e:
        return {"ok": False, "detail": f"call raised: {str(e)[:140]}"}
    if res.get("error"):
        return {"ok": False, "detail": f"model='{settings.XAI_MODEL}' → {res['error']}"}
    from app.services.market_data.sentiment_service import grok_calls_today
    used = await grok_calls_today()
    limit = getattr(settings, "DAILY_GROK_CALL_LIMIT", 0)
    spend = f" | חיפושים בתשלום היום: {used}" + (f"/{limit}" if limit else " (ללא הגבלה)")
    cnt = res.get("count", 0)
    return {
        "ok": cnt > 0,
        "grok_calls_today": used,
        "grok_call_limit": limit,
        "detail": (f"model='{settings.XAI_MODEL}', posts={cnt}, score={res.get('score')}"
                   if cnt else f"model='{settings.XAI_MODEL}' returned 0 posts (no X activity or search off)")
                  + (" (מהמטמון)" if res.get("cached") else "") + spend,
    }


def _claude_detail(claude_ok: bool, senior: dict) -> str:
    """Human-readable Claude line. Distinguishes a full senior decision (with a
    confidence %) from an early rejection (fundamental confidence too low — no
    committee deliberation, so no confidence number)."""
    if not claude_ok:
        return "fundamental/senior missing — check ANTHROPIC_API_KEY"
    rec = senior.get("final_recommendation", "?")
    conf = senior.get("decision_confidence")
    if conf is not None:
        import os
        why = senior.get("rejection_reasoning")
        # Which build answered: a check run during a deploy meets the old one.
        commit = (os.getenv("RAILWAY_GIT_COMMIT_SHA") or "?")[:7]
        return f"fundamental+senior OK — {rec} ({conf}%) | version {commit}" + (f" | {str(why)[:1500]}" if why else "")
    reason = senior.get("rejection_reasoning")
    if reason:
        return f"OK — {rec} (early-rejected: {str(reason)[:80]})"
    return f"fundamental+senior OK — {rec}"


@router.get("/universe/pool")
async def universe_pool(
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """Every stock currently in the scan pool, each with its latest analysis.

    The dashboard could only show the top 20 by score with no way to reach the
    rest, and no way to see what the system had actually concluded about any of
    them. Most pool members have never been analysed — they are queued, not
    judged — so that state is reported explicitly rather than left blank.
    """
    if not current_user.is_admin:
        raise HTTPException(status_code=403, detail="Admin access required")

    from app.db.models.asset import Asset
    from app.db.models.recommendation import Recommendation

    rows = await db.execute(
        select(Asset.symbol, Asset.name, Asset.long_score,
               Asset.last_analyzed_at)
        .where(Asset.is_active_in_pool == True)
        .order_by(Asset.long_score.desc(), Asset.symbol.asc())
    )
    pool = rows.all()
    symbols = [r[0] for r in pool]
    if not symbols:
        return {"count": 0, "stocks": []}

    # DISTINCT ON gives the newest row per symbol in one pass — cheaper and
    # more honest than picking a winner in Python from an unbounded fetch.
    latest = await db.execute(
        select(
            Recommendation.symbol, Recommendation.id,
            Recommendation.recommendation_type, Recommendation.status,
            Recommendation.confidence_score, Recommendation.created_at,
        )
        .where(Recommendation.symbol.in_(symbols))
        .distinct(Recommendation.symbol)
        .order_by(Recommendation.symbol, Recommendation.created_at.desc())
    )
    by_symbol = {r[0]: r for r in latest.all()}

    stocks = []
    for symbol, name, score, analyzed_at in pool:
        rec = by_symbol.get(symbol)
        stocks.append({
            "symbol": symbol,
            "name": name,
            "score": round(score or 0, 1),
            "last_analyzed_at": analyzed_at.isoformat() if analyzed_at else None,
            "analysis": None if rec is None else {
                "recommendation_id": rec[1],
                "recommendation_type": rec[2].value if hasattr(rec[2], "value") else rec[2],
                "status": rec[3].value if hasattr(rec[3], "value") else rec[3],
                "confidence": round(rec[4] or 0, 1),
                "created_at": rec[5].isoformat() if rec[5] else None,
            },
        })

    return {
        "count": len(stocks),
        "analyzed": sum(1 for s in stocks if s["analysis"]),
        "stocks": stocks,
    }


@router.get("/diagnostics/earnings/{symbol}")
async def earnings_diagnostics(
    symbol: str,
    current_user: User = Depends(get_current_active_user),
):
    """What every source says about one company's earnings, plus the verdict
    the watcher's repair logic reaches — so a stuck row can be explained
    instead of guessed at."""
    if not current_user.is_admin:
        raise HTTPException(status_code=403, detail="Admin access required")

    import redis.asyncio as aioredis
    from datetime import datetime as _dt, timedelta as _td, timezone as _tz
    from app.core.config import settings
    from app.workers.earnings_watcher import (
        _finnhub_upcoming, _finnhub_reporters, _nasdaq_reporters_for_date,
        REDIS_KEY_QUEUE, REDIS_KEY_DETAILS, REDIS_KEY_PENDING,
    )

    sym = symbol.upper().strip()
    today = _dt.now(_tz.utc)
    out: dict = {"symbol": sym}

    r = aioredis.from_url(settings.REDIS_URL, decode_responses=True)
    try:
        out["stored"] = {
            "in_reported_set": bool(await r.sismember(REDIS_KEY_QUEUE, sym)),
            "details": await r.hget(REDIS_KEY_DETAILS, sym),
            "pending": await r.hget(REDIS_KEY_PENDING, sym),
        }
    finally:
        await r.aclose()

    upcoming = await _finnhub_upcoming({sym})
    out["finnhub_upcoming"] = upcoming.get(sym) or "not listed as upcoming"

    past = await _finnhub_reporters(
        (today - _td(days=21)).strftime("%Y-%m-%d"), today.strftime("%Y-%m-%d"), {sym}
    )
    out["finnhub_reported"] = past.get(sym) or "no published result in the last 21 days"

    # What Nasdaq says for the date we have on file
    recorded = None
    try:
        recorded = _json.loads(out["stored"]["details"] or "{}").get("earnings_date")
    except Exception:
        pass
    if recorded:
        rows = await _nasdaq_reporters_for_date(recorded, {sym})
        out["nasdaq_on_recorded_date"] = (
            "listed WITH published results" if rows.get(sym) is True
            else "listed but NO results published" if rows.get(sym) is False
            else "not listed on that date at all"
        )
    out["recorded_date"] = recorded

    if sym in past:
        verdict = "✅ reported — stays in the reported table"
    elif upcoming.get(sym):
        verdict = f"⬅️ has NOT reported — due {upcoming[sym]}; should move back to upcoming"
    elif recorded and _dt.strptime(recorded, "%Y-%m-%d").replace(tzinfo=_tz.utc) + _td(days=4) <= today:
        verdict = "kept — no source contradicts it and the date is past the grace period"
    else:
        verdict = "kept — no source has evidence either way"
    out["verdict"] = verdict
    return out


@router.get("/diagnostics/price-sources")
async def price_source_diagnostics(
    symbol: str = "AAPL",
    current_user: User = Depends(get_current_active_user),
):
    """Probe every price provider individually and report which ones answer.

    Free and instant — no AI is involved. Answers the only question that
    matters when prices come back empty: is this one provider blocking us, or
    are we actually down to nothing?
    """
    if not current_user.is_admin:
        raise HTTPException(status_code=403, detail="Admin access required")

    from app.core.config import settings
    sym = symbol.upper().strip()

    # Each probe is capped so one hanging provider cannot stall the whole
    # report. A provider that will not answer in 8s is a failed provider for
    # our purposes anyway — and a diagnostic that times out tells you nothing.
    PROBE_TIMEOUT = 8

    async def _probe(name, configured, call, hint):
        if not configured:
            return {"source": name, "configured": False, "ok": False,
                    "price": None, "detail": "מפתח API לא מוגדר", "hint": hint}
        try:
            data = await asyncio.wait_for(call(), timeout=PROBE_TIMEOUT)
            price = float((data or {}).get("price") or 0)
            if price > 0:
                return {"source": name, "configured": True, "ok": True,
                        "price": round(price, 2), "detail": f"מחיר ${price:,.2f}", "hint": ""}
            return {"source": name, "configured": True, "ok": False, "price": None,
                    "detail": "הגיב אך בלי מחיר (חסימה או מכסה שנגמרה)", "hint": hint}
        except asyncio.TimeoutError:
            return {"source": name, "configured": True, "ok": False, "price": None,
                    "detail": f"לא הגיב תוך {PROBE_TIMEOUT} שניות (חסום או איטי מדי)",
                    "hint": hint}
        except Exception as e:
            return {"source": name, "configured": True, "ok": False, "price": None,
                    "detail": f"שגיאה: {str(e)[:110]}", "hint": hint}

    from app.services.market_data.yahoo_service import YahooFinanceService
    from app.services.market_data.alpaca_service import get_alpaca_service
    from app.services.market_data.fmp_service import get_fmp_service
    from app.services.market_data.finnhub_service import get_finnhub_service
    from app.services.market_data.polygon_service import get_polygon_service

    alpaca, fmp = get_alpaca_service(), get_fmp_service()
    finnhub, polygon = get_finnhub_service(), get_polygon_service()

    results = await asyncio.gather(*[
        _probe("Yahoo Finance", True,
               lambda: YahooFinanceService().get_stock_info(sym, force_refresh=True),
               "חינמי — חוסם לעיתים כתובות של שרתי ענן"),
        _probe("Alpaca", alpaca._headers() is not None,
               lambda: alpaca.get_snapshot(sym),
               "ALPACA_API_KEY + ALPACA_API_SECRET"),
        _probe("FMP", fmp._key() is not None,
               lambda: fmp.get_stock_info(sym), "FMP_API_KEY"),
        _probe("Finnhub", finnhub.is_configured(),
               lambda: finnhub.get_stock_info(sym), "FINNHUB_API_KEY"),
        _probe("Polygon", polygon.is_configured(),
               lambda: polygon.get_stock_info(sym), "POLYGON_API_KEY"),
    ], return_exceptions=False)

    working = [r for r in results if r["ok"]]
    # A batch quote is what the bulk paths (screener, movement detection) need;
    # a working per-symbol chain does not imply a working bulk path.
    batch_ok = 0
    batch_note = ""
    try:
        batch = await asyncio.wait_for(
            fmp.get_batch_quotes([sym, "MSFT", "NVDA"]), timeout=PROBE_TIMEOUT
        )
        batch_ok = len(batch)
    except asyncio.TimeoutError:
        batch_note = f" (לא הגיב תוך {PROBE_TIMEOUT} שניות)"
    except Exception:
        pass

    if not working:
        verdict = "🔴 אף מקור לא מחזיר מחיר — המערכת לא תנתח כלום עד שזה ייפתר."
    elif len(working) == 1:
        verdict = f"🟡 רק מקור אחד עובד ({working[0]['source']}) — אין רשת ביטחון."
    else:
        verdict = f"🟢 {len(working)} מקורות עובדים."

    # A probe says whether a provider answers right now. This says how it has
    # actually behaved across every real analysis — the difference between
    # "it works when I test it" and "it works when the system needs it".
    from app.services.market_data import provider_health
    health = await provider_health.get_health()
    fundamentals = await provider_health.get_fundamentals_coverage()

    return {
        "symbol": sym,
        "verdict": verdict,
        "working_count": len(working),
        "sources": results,
        "health": health,
        "fundamentals": fundamentals,
        "batch_quotes": {
            "ok": batch_ok > 0,
            "detail": (f"FMP החזיר {batch_ok}/3 ציטוטים — המסלולים ההמוניים מכוסים"
                       if batch_ok else
                       f"FMP לא מחזיר ציטוטים מרובים{batch_note} — "
                       f"הפרה-סקרינר תלוי ב-Yahoo בלבד"),
        },
    }


async def _build_ai_check_report(sym: str, state: dict) -> dict:
    def _engine(analysis, label_field=None):
        analysis = analysis or {}
        reason = analysis.get("skipped_reason")
        if reason:
            return {"ok": False, "detail": reason}
        if not analysis:
            return {"ok": False, "detail": "no output"}
        return {"ok": True, "detail": str(analysis.get(label_field, "OK"))[:120] if label_field else "OK"}

    fundamental = state.get("fundamental_analysis") or {}
    senior = state.get("senior_decision") or {}
    # Detect the fundamental fallback (Claude call failed / JSON truncated):
    # it returns confidence 0.0 with a system-error thesis + "Analysis failed:"
    # in analyst_notes. That must read as a FAILURE, not a green "OK".
    fund_notes = str(fundamental.get("analyst_notes") or "")
    fund_thesis = str(fundamental.get("thesis") or "")
    claude_failed = fund_notes.startswith("Analysis failed") or "system error" in fund_thesis.lower()
    claude_ok = bool(fundamental.get("confidence_score") is not None and senior) and not claude_failed

    # News source breakdown — proves which of the configured feeds delivered
    raw = state.get("data_fetcher_output") or {}
    news_items = raw.get("news_items") or []
    news_sources: Dict[str, int] = {}
    for item in news_items:
        src = (item.get("source") or "unknown") if isinstance(item, dict) else "unknown"
        news_sources[src] = news_sources.get(src, 0) + 1

    # Full data-source coverage report — every feed the DataFetcher pulls
    sentiment = raw.get("social_sentiment") or {}
    # Probe Finnhub directly so we can tell "stock has no P/E" from
    # "Finnhub key missing/not returning it".
    from app.services.market_data.finnhub_service import get_finnhub_service
    fin = get_finnhub_service()
    finnhub_pe = None
    finnhub_configured = fin.is_configured()
    if finnhub_configured and not sym.endswith(".TA"):
        try:
            fin_metrics = await fin.get_basic_financials(sym)
            finnhub_pe = (fin_metrics or {}).get("pe_ratio")
        except Exception:
            pass

    pe = raw.get("pe_ratio")
    fwd_pe = raw.get("forward_pe")
    data_sources = {
        "price_fundamentals": {
            "ok": bool(raw.get("price")),
            "detail": (
                f"price={raw.get('price')}, market_cap={'✓' if raw.get('market_cap') else '✗'}, "
                f"P/E={pe if pe is not None else '—'}, fwdP/E={fwd_pe if fwd_pe is not None else '—'} "
                f"| Finnhub: {'configured' if finnhub_configured else 'NOT configured'}, "
                f"P/E={finnhub_pe if finnhub_pe is not None else '—'}"
            ),
        },
        "social_sentiment": {
            "ok": bool(sentiment.get("mentions")),
            "detail": (
                f"score={sentiment.get('score', 0)}, mentions={sentiment.get('mentions', 0)} "
                f"(twitter={sentiment.get('tweet_count', 0)}, reddit={sentiment.get('reddit_post_count', 0)}, "
                f"stocktwits={sentiment.get('stocktwits_post_count', 0)}, grok/X={sentiment.get('grok_x_post_count', 0)})"
            ),
        },
        "grok_x": await _probe_grok(sym),
        "news": {
            "ok": len(news_items) > 0,
            "detail": f"{len(news_items)} articles / {len(news_sources)} feeds",
        },
        "insider_activity": {
            "ok": raw.get("insider_activity") is not None,
            "detail": "OK" if raw.get("insider_activity") is not None else "no data",
        },
        "sec_filings": {
            "ok": raw.get("sec_filings") is not None,
            "detail": "OK" if raw.get("sec_filings") is not None else "no data",
        },
    }

    return {
        "symbol": sym,
        "workflow_status": state.get("workflow_status"),
        "recommendation_id": state.get("recommendation_id"),
        "error": state.get("error"),
        "news_articles_total": len(news_items),
        "news_sources": news_sources,
        "data_sources": data_sources,
        "fetch_errors": raw.get("fetch_errors") or [],
        "engines": {
            "claude": {
                "ok": claude_ok,
                "detail": (f"fundamental agent FAILED → {fund_notes[:110]}"
                           if claude_failed else _claude_detail(claude_ok, senior)),
            },
            "openai_news": _engine(state.get("news_analysis"), "overall_sentiment"),
            "gemini_macro": _engine(state.get("macro_analysis"), "sector_outlook"),
        },
    }


@router.post("/simulate/ai-engines-check")
async def simulate_ai_engines_check(
    symbol: str = "AAPL",
    current_user: User = Depends(get_current_active_user),
):
    """
    Admin: START a full real analysis in the background and report which AI
    engine actually ran. Returns immediately; poll /simulate/ai-engines-status
    for the result. Runs in background so mobile/long connections don't drop
    (the analysis takes 1-3 min). Costs ~$0.10-0.25 per run.
    """
    if not current_user.is_admin:
        raise HTTPException(status_code=403, detail="Admin access required")

    sym = symbol.upper().strip()
    current = await _ai_check_state_get()
    if current.get("running"):
        return {"started": False, "already_running": True, "symbol": current.get("symbol")}

    await _ai_check_state_set({"running": True, "symbol": sym})
    _detach(_run_ai_engines_check(sym))
    return {"started": True, "symbol": sym,
            "message": "Analysis running in background (1-3 min) — poll ai-engines-status"}


@router.get("/simulate/ai-engines-status")
async def simulate_ai_engines_status(current_user: User = Depends(get_current_active_user)):
    """Poll the latest AI-engines-check result (shared via Redis across workers)."""
    if not current_user.is_admin:
        raise HTTPException(status_code=403, detail="Admin access required")
    return await _ai_check_state_get()


@router.get("/telegram/discover-chats")
async def telegram_discover_chats(
    current_user: User = Depends(get_current_active_user),
):
    """
    List every chat/channel our bot can currently see (via getUpdates), so an
    admin can copy a channel's chat_id during setup. ADMIN ONLY: it exposes
    chat ids/titles, and it drains the same getUpdates queue the personal
    Telegram linking poller consumes — an anonymous caller could both snoop
    and break account linking.
    """
    if not current_user.is_admin:
        raise HTTPException(status_code=403, detail="Admin access required")
    import httpx as _httpx
    from app.core.config import settings
    token = (settings.TELEGRAM_BOT_TOKEN or "").strip()
    if not token or token.startswith("your_"):
        return {"error": "TELEGRAM_BOT_TOKEN not configured"}
    chats = {}
    try:
        async with _httpx.AsyncClient(timeout=15) as client:
            resp = await client.get(f"https://api.telegram.org/bot{token}/getUpdates")
            data = resp.json()
        for upd in data.get("result", []):
            msg = upd.get("channel_post") or upd.get("message") or upd.get("my_chat_member") or {}
            chat = msg.get("chat") or {}
            cid = chat.get("id")
            if cid is not None:
                chats[str(cid)] = {
                    "chat_id": cid,
                    "title": chat.get("title") or chat.get("username") or chat.get("first_name") or "?",
                    "type": chat.get("type"),
                }
    except Exception as e:
        return {"error": str(e)[:200]}
    return {
        "found": list(chats.values()),
        "hint": "Copy the chat_id whose title is your admin channel into TELEGRAM_ADMIN_CHAT_ID in Railway.",
        "note": "If empty: post a fresh message in the channel and call again (Telegram only keeps recent updates).",
    }


@router.post("/simulate/test-admin-alert")
async def simulate_test_admin_alert(current_user: User = Depends(get_current_active_user)):
    """Admin: send a test message to the ADMIN telegram channel + report today's est. spend."""
    if not current_user.is_admin:
        raise HTTPException(status_code=403, detail="Admin access required")
    from app.services.notifications.telegram_service import get_telegram_service
    from app.workers.cost_guard import get_today_spend
    from app.core.config import settings
    sent = await get_telegram_service().send_admin_alert(
        "🛠️ <b>בדיקת ערוץ אדמין</b>\nהתראות תפעוליות (כשל מנוע / תקרת הוצאה) יגיעו לכאן."
    )
    return {
        "admin_alert_sent": sent,
        "admin_chat_configured": bool(settings.TELEGRAM_ADMIN_CHAT_ID),
        "daily_budget_usd": settings.DAILY_CLAUDE_BUDGET_USD,
        "today_est_spend_usd": round(await get_today_spend(), 2),
    }


@router.post("/simulate/test-notification")
async def simulate_test_notification(
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """Admin: send a test notification to yourself via all configured channels."""
    if not current_user.is_admin:
        raise HTTPException(status_code=403, detail="Admin access required")

    from app.services.notifications.service import NotificationService
    from app.db.models.notification import NotificationType
    from app.core.config import settings

    # Diagnostic check
    from app.services.notifications.service import _brevo_configured, _sendgrid_configured
    _brevo_ok, _sg_ok = _brevo_configured(), _sendgrid_configured()
    _email_ok = _brevo_ok or _sg_ok
    twilio_sid = settings.TWILIO_ACCOUNT_SID or ""
    twilio_token = settings.TWILIO_AUTH_TOKEN or ""
    firebase_ok = bool(settings.FIREBASE_CREDENTIALS_JSON or settings.FIREBASE_CREDENTIALS_PATH)

    tg_token = settings.TELEGRAM_BOT_TOKEN or ""
    tg_chat = settings.TELEGRAM_CHAT_ID or ""
    tg_ok = bool(tg_token) and not tg_token.startswith("your_") and bool(tg_chat)

    diagnostics = {
        "push": {
            "enabled": current_user.notification_push,
            "has_token": bool(current_user.push_token),
            "firebase_configured": firebase_ok,
            "will_send": current_user.notification_push and bool(current_user.push_token) and firebase_ok,
        },
        "sms": {
            "enabled": current_user.notification_sms,
            "has_phone": bool(current_user.phone),
            "twilio_configured": bool(twilio_sid) and not twilio_sid.startswith("your_")
                                  and bool(twilio_token) and not twilio_token.startswith("your_"),
            "will_send": (current_user.notification_sms and bool(current_user.phone)
                          and bool(twilio_sid) and not twilio_sid.startswith("your_")
                          and bool(twilio_token) and not twilio_token.startswith("your_")),
        },
        "email": {
            "enabled": current_user.notification_email,
            "has_email": bool(current_user.email),
            "provider": "brevo" if _brevo_ok else "sendgrid" if _sg_ok else None,
            "will_send": current_user.notification_email and bool(current_user.email) and _email_ok,
        },
        "telegram": {
            "configured": tg_ok,
            "has_bot_token": bool(tg_token) and not tg_token.startswith("your_"),
            "has_chat_id": bool(tg_chat),
            "will_send": tg_ok,
        },
    }

    svc = NotificationService()
    # For test notification, also send Telegram directly
    if tg_ok:
        from app.services.notifications.telegram_service import get_telegram_service
        tg_sent = await get_telegram_service().send_test_message()
        if tg_sent:
            diagnostics["telegram"]["test_sent"] = True

    notif = await svc.send_notification(
        user_id=current_user.id,
        recommendation_id=None,
        internal_detail={
            "type": "TEST",
            "message": "This is a test notification to verify push/SMS/email/telegram channels.",
        },
        db=db,
        notification_type=NotificationType.SYSTEM,
        title="🧪 Test Notification | בדיקת מערכת התראות",
    )
    return {
        "sent": notif is not None,
        "channels": notif.channels_sent if notif else [],
        "notification_id": notif.id if notif else None,
        "diagnostics": diagnostics,
    }


@router.post("/simulate/create-test-position")
async def simulate_create_test_position(
    symbol: str,
    quantity: float = 10.0,
    price: float = 100.0,
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """Admin: create a test portfolio position so TA alerts will fire for this symbol."""
    if not current_user.is_admin:
        raise HTTPException(status_code=403, detail="Admin access required")

    from app.db.models.portfolio import Portfolio
    from sqlalchemy import select as sa_select

    symbol = symbol.upper()

    # Check if position already exists
    existing = await db.execute(
        sa_select(Portfolio).where(
            Portfolio.user_id == current_user.id,
            Portfolio.symbol == symbol,
        )
    )
    pos = existing.scalar_one_or_none()
    if pos:
        pos.quantity = quantity
        pos.avg_buy_price = price
    else:
        pos = Portfolio(
            user_id=current_user.id,
            symbol=symbol,
            quantity=quantity,
            avg_buy_price=price,
        )
        db.add(pos)

    await db.flush()
    return {
        "created": True,
        "symbol": symbol,
        "quantity": quantity,
        "avg_buy_price": price,
        "note": f"TA alerts for {symbol} will now fire to user {current_user.email}",
    }


@router.delete("/simulate/remove-test-position")
async def simulate_remove_test_position(
    symbol: str,
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """Admin: remove a test position after simulation."""
    if not current_user.is_admin:
        raise HTTPException(status_code=403, detail="Admin access required")

    from app.db.models.portfolio import Portfolio
    from sqlalchemy import select as sa_select, delete as sa_delete

    symbol = symbol.upper()
    await db.execute(
        sa_delete(Portfolio).where(
            Portfolio.user_id == current_user.id,
            Portfolio.symbol == symbol,
        )
    )
    return {"removed": True, "symbol": symbol}


# ─── Earnings Status ─────────────────────────────────────────────────────────

@router.post("/earnings/check-now")
async def earnings_check_now(
    current_user: User = Depends(get_current_active_user),
):
    """Manually trigger an earnings queue check (admin action)."""
    from app.workers.earnings_watcher import job_earnings_queue_check
    result = await job_earnings_queue_check()
    return result


@router.post("/earnings/reset")
async def earnings_reset(
    current_user: User = Depends(get_current_active_user),
):
    """Clear all earnings Redis keys and start fresh (admin action)."""
    import redis.asyncio as aioredis
    from app.core.config import settings

    r = aioredis.from_url(settings.REDIS_URL)
    try:
        keys = [
            "investment_ai:earnings_queue",
            "investment_ai:earnings_details",
            "investment_ai:earnings_pending",
            "investment_ai:earnings_last_check",
            "investment_ai:earnings_scan_triggered",
        ]
        deleted = 0
        for k in keys:
            deleted += await r.delete(k)
        return {"reset": True, "keys_deleted": deleted}
    finally:
        await r.aclose()


@router.get("/earnings/status")
async def earnings_status(
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """Return current earnings queue status (for admin dashboard)."""
    import json as _json
    import redis.asyncio as aioredis
    from app.core.config import settings

    r = aioredis.from_url(settings.REDIS_URL, decode_responses=True)
    try:
        queue_count    = await r.scard("investment_ai:earnings_queue")
        details_raw    = await r.hgetall("investment_ai:earnings_details")
        pending_raw    = await r.hgetall("investment_ai:earnings_pending")
        last_check     = await r.get("investment_ai:earnings_last_check")
        scan_triggered = await r.get("investment_ai:earnings_scan_triggered")

        # Analysis status per reporter: has THIS report been analyzed yet?
        todo_list = set(await r.lrange("investment_ai:quarterly_scan:todo", 0, -1))

        # "Analyzed" has to mean "analyzed SINCE this report", not "has ever
        # been analyzed". Reading it as the latter marked a company green off
        # an analysis from months earlier — the whole point of tracking the
        # report is that its numbers were not yet known back then. Engine-down
        # fallbacks (confidence 0.0) don't count as an analysis either.
        from app.db.models.recommendation import Recommendation
        from sqlalchemy import select as _sel, func as _func
        last_real: dict = {}
        try:
            reporter_syms = list(details_raw.keys())
            if reporter_syms:
                rows = await db.execute(
                    _sel(Recommendation.symbol, _func.max(Recommendation.created_at))
                    .where(
                        Recommendation.symbol.in_(reporter_syms),
                        Recommendation.confidence_score > 0,
                    )
                    .group_by(Recommendation.symbol)
                )
                last_real = {row[0]: row[1] for row in rows.all()}
        except Exception:
            pass

        confirmed = []
        for sym, val in details_raw.items():
            try:
                d = _json.loads(val)
                report_date = d.get("earnings_date")
                analyzed_at = last_real.get(sym)
                is_analyzed = False
                if analyzed_at is not None:
                    if report_date:
                        is_analyzed = analyzed_at.date().isoformat() >= report_date
                    else:
                        is_analyzed = True
                confirmed.append({
                    "symbol": sym,
                    "earnings_date": report_date,
                    "added_at": d.get("added_at"),
                    "status": "confirmed",
                    "analyzed": is_analyzed,
                    "analyzed_at": analyzed_at.date().isoformat() if analyzed_at else None,
                    "queued": (not is_analyzed) and (sym in todo_list),
                })
            except Exception:
                pass
        confirmed.sort(key=lambda x: x.get("earnings_date", ""), reverse=True)
        analyzed_count = sum(1 for c in confirmed if c["analyzed"])

        pending = []
        for sym, val in pending_raw.items():
            try:
                d = _json.loads(val)
                pending.append({
                    "symbol": sym,
                    "earnings_date": d.get("report_date"),
                    "added_at": d.get("added_at"),
                    "status": "pending",
                })
            except Exception:
                pass
        pending.sort(key=lambda x: x.get("earnings_date", ""))

        return {
            "queue_count":     int(queue_count),
            "analyzed_count":  analyzed_count,
            "trigger_at":      settings.MIN_EARNINGS_TRIGGER,
            "companies":       confirmed,
            "pending":         pending,
            "last_check":      last_check,
            "scan_triggered":  scan_triggered,
            "fmp_configured":  bool(settings.FMP_API_KEY or settings.ALPHA_VANTAGE_KEY),
        }
    finally:
        await r.aclose()


# ─── Paper Trading ────────────────────────────────────────────────────────────

# ─── Master List ──────────────────────────────────────────────────────────────

@router.get("/diagnostics/ta-scan")
async def ta_scan_diagnostics(
    current_user: User = Depends(get_current_active_user),
):
    """Did the technical scan run, and what did it find?

    The scan writes a heartbeat after every completed pass — symbols scanned,
    how many produced an analysis, how many alerted, how many errored — and
    nothing ever displayed it. So "I stopped getting alerts" could mean the job
    is not running, or running and failing on every symbol, or running fine
    with nothing to report, and there was no way to tell those apart.
    """
    if not current_user.is_admin:
        raise HTTPException(status_code=403, detail="Admin access required")
    from app.core.config import settings
    from datetime import datetime, timezone
    import redis.asyncio as aioredis

    r = aioredis.from_url(settings.REDIS_URL)
    try:
        raw = await r.get("investment_ai:ta_scan:heartbeat")
        news_raw = await r.get("investment_ai:news_scan:heartbeat")
        paused = bool(await r.get("investment_ai:analyses_paused_until"))
    finally:
        await r.aclose()

    def _parse(value):
        """A heartbeat string into its fields, or None."""
        if not value:
            return None
        text = value.decode() if isinstance(value, bytes) else value
        bits = text.split("|")
        parsed = {"raw": text, "last_run": bits[0] if bits else None}
        for bit in bits[1:]:
            if "=" in bit:
                k, v = bit.split("=", 1)
                try:
                    parsed[k] = int(v)
                except ValueError:
                    parsed[k] = v
        try:
            last = datetime.fromisoformat(parsed["last_run"])
            if last.tzinfo is None:
                last = last.replace(tzinfo=timezone.utc)
            parsed["minutes_ago"] = round(
                (datetime.now(timezone.utc) - last).total_seconds() / 60, 1)
        except Exception:
            parsed["minutes_ago"] = None
        return parsed

    # The news and social pass bills per call, so it is deliberately stopped by
    # the pause. Report that rather than letting "no social alerts" read as a
    # fault.
    news = _parse(news_raw)
    if news is not None:
        news["paused"] = paused

    if not raw:
        return {"ran": False, "news_scan": news, "analyses_paused": paused,
                "detail": "No heartbeat recorded — the scan has not completed a pass."}

    out = _parse(raw) or {}
    out["ran"] = True
    out["news_scan"] = news
    out["analyses_paused"] = paused
    return out


@router.get("/diagnostics/scheduler")
async def scheduler_state(current_user: User = Depends(get_current_active_user)):
    """Whether the scheduler is alive, and when each job next fires.

    "No completed pass recorded" had two very different causes behind it —
    a scan too large to finish inside its own interval, and an interval
    trigger whose first run is one interval after startup, so repeated
    deploys kept pushing it away. Neither was visible from outside, and both
    produced the same sentence. This shows the state the scan is actually in.

    Read from Redis rather than from this process: only one of the four
    uvicorn workers holds the scheduler, so local state would answer "no
    scheduler" three times out of four.
    """
    if not current_user.is_admin:
        raise HTTPException(status_code=403, detail="Admin access required")
    from app.core.config import settings
    import json as _json
    import redis.asyncio as aioredis
    from datetime import datetime, timezone

    r = aioredis.from_url(settings.REDIS_URL)
    try:
        # Every worker publishes under its own key, so nothing can overwrite
        # anything. Three of the four never get the lock — "waiting" is their
        # normal state and says nothing about whether a scheduler exists.
        raw = await r.get("investment_ai:scheduler:state")
        workers = []
        async for k in r.scan_iter("investment_ai:scheduler:worker:*"):
            v = await r.get(k)
            if not v:
                continue
            try:
                workers.append(_json.loads(v.decode() if isinstance(v, bytes) else v))
            except Exception:
                pass
        beat = await r.get("investment_ai:ta_scan:heartbeat")
    finally:
        await r.aclose()

    if not raw:
        # Anything but "waiting" outranks waiting. Three workers waiting is
        # the design; the fourth — crashed, or stopped partway through
        # start-up — is the one carrying the answer, and it is outnumbered
        # three to one.
        crashed = next((w for w in workers if w.get("stage") == "keeper_failed"), None)
        progress = next(
            (w for w in workers
             if w.get("stage") not in (None, "waiting_for_lock", "keeper_failed")),
            None,
        )
        waiting = next((w for w in workers if w.get("stage") == "waiting_for_lock"), None)
        chosen = crashed or progress or waiting or {}
        return {
            "scheduler_running": False,
            "stage": chosen.get("stage", "no_holder"),
            "detail": chosen.get(
                "detail", "no worker has published a running scheduler in the last 10 minutes"
            ),
            "workers_reporting": len(workers),
            "reason": "no scheduler has published its state in the last 10 minutes",
            "ta_scan_heartbeat": beat.decode() if beat else None,
        }

    state = _json.loads(raw.decode() if isinstance(raw, bytes) else raw)
    ta = next((j for j in state.get("jobs", []) if j["id"] == "scheduled_ta_scan"), None)
    seconds_to_ta = None
    if ta and ta.get("next_run"):
        try:
            seconds_to_ta = (
                datetime.fromisoformat(ta["next_run"]) - datetime.now(timezone.utc)
            ).total_seconds()
        except Exception:
            pass

    return {
        "scheduler_running": bool(state.get("running")),
        #: Why it is not running, when it is not: waiting for the lock during
        #: a deploy, or the keeper itself failing. Without this the panel
        #: could only report the symptom.
        "stage": state.get("stage"),
        "detail": state.get("detail"),
        "published_at": state.get("alive_at"),
        "holder_pid": state.get("holder_pid"),
        "job_count": len(state.get("jobs", [])),
        "ta_scan_registered": ta is not None,
        "ta_scan_next_run": ta.get("next_run") if ta else None,
        "ta_scan_in_seconds": int(seconds_to_ta) if seconds_to_ta is not None else None,
        "ta_scan_heartbeat": beat.decode() if beat else None,
        "jobs": state.get("jobs", []),
    }


@router.get("/diagnostics/evidence")
async def evidence_check(symbols: str, current_user: User = Depends(get_current_active_user)):
    """Admin: the evidence an analysis of these stocks would stand on, exactly
    as the analyst would read it. Free: no AI is called."""
    if not current_user.is_admin:
        raise HTTPException(status_code=403, detail="Admin access required")
    from app.agents.data_fetcher.agent import get_data_fetcher_agent
    from app.agents.evidence import MIN_COMPLETENESS, evidence_block, settled
    from app.agents.fundamental.agent import FundamentalAnalystAgent

    fetcher = get_data_fetcher_agent()

    async def one(sym: str) -> Dict[str, Any]:
        errors: List[str] = []
        try:
            data = dict(await fetcher._fetch_price_and_fundamentals(sym, False))
            news = await fetcher.news_service.get_news(sym)
            data.update(await fetcher._gather_evidence(sym, False, data, news, errors))
        except Exception as exc:
            return {"symbol": sym, "pct": 0, "missing": [], "errors": [f"{type(exc).__name__}: {exc}"[:200]], "text": ""}
        price, target = data.get("price"), data.get("analyst_target_price")
        return {"symbol": sym, "pct": data["completeness"]["pct"], "missing": data["completeness"]["missing"],
                "sector": data.get("sector"), "errors": [e[:200] for e in errors],
                # Without the analysts' target no rising stock can be approved.
                "target": target, "target_pct": round((target / price - 1) * 100, 1) if target and price else None,
                "view": data.get("analyst_recommendation"),
                "results_on": (data.get("earnings_data") or {}).get("earnings_date"),
                "ruled_out": settled(data, FundamentalAnalystAgent._compute_financial_models({**data, "symbol": sym})),
                "text": evidence_block(data)}

    wanted = [s.strip().upper() for s in symbols.split(",") if s.strip()][:8]
    out = []
    for sym in wanted:  # one at a time, to stay inside the providers' limits
        out.append(await one(sym))
    return {"required_pct": MIN_COMPLETENESS, "stocks": out}


@router.post("/diagnostics/coverage/run")
async def start_coverage(current_user: User = Depends(get_current_active_user)):
    """Admin: read every stock's SEC filings and report what is missing. Free."""
    if not current_user.is_admin:
        raise HTTPException(status_code=403, detail="Admin access required")
    import json as _json
    from datetime import datetime as _dt, timedelta as _td, timezone as _tz
    import redis.asyncio as aioredis
    from app.core.background import detach
    from app.core.config import settings
    from app.services import facts_coverage as fc

    r = aioredis.from_url(settings.REDIS_URL)
    try:
        raw = await r.get(fc.REDIS_STATUS)
        st = _json.loads(raw) if raw else {}
        # Refreshed as it goes; silence means the run died with its server.
        if st.get("state") == "running" and _dt.now(_tz.utc) - _dt.fromisoformat(st["at"]) < _td(minutes=10):
            return {"started": False}
        await fc._status(r, state="running", done=0, total=0)
    finally:
        await r.aclose()
    detach(fc.run())
    return {"started": True}


@router.get("/diagnostics/coverage")
async def get_coverage(current_user: User = Depends(get_current_active_user)):
    if not current_user.is_admin:
        raise HTTPException(status_code=403, detail="Admin access required")
    import json as _json
    import redis.asyncio as aioredis
    from app.core.config import settings
    from app.services import facts_coverage as fc

    r = aioredis.from_url(settings.REDIS_URL)
    try:
        st, res = await r.get(fc.REDIS_STATUS), await r.get(fc.REDIS_RESULT)
    finally:
        await r.aclose()
    result = _json.loads(res) if res else None
    return {"status": _json.loads(st) if st else None,
            "result": {k: v for k, v in result.items() if k != "gaps"} if result else None}


@router.get("/diagnostics/signal-state/{symbol}")
async def signal_state(
    symbol: str,
    current_user: User = Depends(get_current_active_user),
):
    """One symbol's technical signal as the system holds it: confirmed,
    awaiting confirmation, and the last change the morning brief reports."""
    if not current_user.is_admin:
        raise HTTPException(status_code=403, detail="Admin access required")
    from app.core.config import settings
    from app.core.database import AsyncSessionLocal
    from app.db.models.portfolio import Portfolio
    from app.db.models.watchlist import Watchlist
    from app.db.models.recommendation import Recommendation
    from sqlalchemy import select as _sel
    import json as _json
    import redis.asyncio as aioredis

    sym = symbol.upper()
    r = aioredis.from_url(settings.REDIS_URL)
    try:
        confirmed = await r.get(f"investment_ai:ta_last_signal:{sym}")
        confirmed_ttl = await r.ttl(f"investment_ai:ta_last_signal:{sym}")
        pending_raw = await r.get(f"investment_ai:ta_pending_signal:{sym}")
        change_raw = await r.get(f"investment_ai:ta_change:{sym}")
        restore_raw = await r.get("investment_ai:maintenance:restore_paused_expiries:v1")
    finally:
        await r.aclose()

    def _dec(v):
        return v.decode() if isinstance(v, bytes) else v

    # When the scan last touched this symbol, derived from the baseline's TTL.
    #
    # The alerting core refreshes that key to a full 7 days on every
    # observation, including the ones where nothing changed. So a TTL near
    # 604800 means the symbol was scanned minutes ago, and a TTL that has
    # visibly decayed means nothing has looked at it since.
    #
    # This is the difference between "correctly silent, the signal simply has
    # not moved" and "silent because no scan covers this symbol" — two states
    # that are otherwise indistinguishable from outside, and the reason a
    # reader cannot tell a working alert from a broken one.
    BASELINE_TTL = 7 * 24 * 3600
    last_seen = None
    if confirmed_ttl and confirmed_ttl > 0:
        last_seen = BASELINE_TTL - confirmed_ttl

    pending = None
    if pending_raw:
        try:
            pending = _json.loads(_dec(pending_raw))
        except (ValueError, TypeError):
            pending = {"raw": _dec(pending_raw)}

    async with AsyncSessionLocal() as db:
        holders = {row[0] for row in (await db.execute(
            _sel(Portfolio.user_id).where(Portfolio.symbol == sym, Portfolio.quantity > 0).distinct()
        )).all()}
        watchers = {row[0] for row in (await db.execute(
            _sel(Watchlist.user_id).where(
                Watchlist.symbol == sym,
                Watchlist.alert_on_technical_signal == True,
            ).distinct()
        )).all()}
        watch_rows = (await db.execute(
            _sel(Watchlist.user_id, Watchlist.alert_on_technical_signal)
            .where(Watchlist.symbol == sym)
        )).all()
        # "Why is it not in the feed?" — the symbol's recommendations, newest
        # first, as stored. A card leaves the feed by being superseded,
        # rejected on re-analysis, retired by age, or dismissed; the rows
        # say which without anyone reading the database.
        rec_rows = (await db.execute(
            _sel(Recommendation.id, Recommendation.recommendation_type,
                 Recommendation.status, Recommendation.created_at)
            .where(Recommendation.symbol == sym)
            .order_by(Recommendation.created_at.desc())
            .limit(6)
        )).all()

    from datetime import datetime as _dt, timezone as _tz
    from app.workers.cost_guard import get_pause_status
    _now = _dt.now(_tz.utc)

    def _age_days(ts):
        ts = ts if ts.tzinfo else ts.replace(tzinfo=_tz.utc)
        return round((_now - ts).total_seconds() / 86400, 1)

    restore = None
    if restore_raw:
        try:
            restore = _json.loads(_dec(restore_raw))
        except (ValueError, TypeError):
            restore = {"state": _dec(restore_raw)}

    return {
        "symbol": sym,
        "confirmed_signal": _dec(confirmed),
        "confirmed_expires_in_seconds": confirmed_ttl if confirmed_ttl and confirmed_ttl > 0 else None,
        #: Seconds since the scan last observed this symbol. None means the
        #: symbol has no baseline at all — nothing has ever scanned it, or
        #: Redis was cleared since.
        "last_scanned_seconds_ago": last_seen,
        "scan_is_covering_this_symbol": last_seen is not None and last_seen < 2 * 3600,
        "pending_change": pending,
        "last_change": _json.loads(change_raw) if change_raw else None,
        "recipients": {
            "holders": len(holders),
            "watchers_with_alerts_on": len(watchers),
            "on_watchlist_total": len(watch_rows),
            "watchlist_rows": [
                {"user_id": u, "alerts_enabled": bool(a)} for u, a in watch_rows
            ],
        },
        "recommendations": [
            {"id": i, "type": t.value if t else None, "status": s.value,
             "created_at": c.isoformat(), "age_days": _age_days(c)}
            for i, t, s, c in rec_rows
        ],
        "analyses_pause": await get_pause_status(),
        #: None until the one-shot pause-expiry restore has run.
        "pause_expiry_restore": restore,
    }


#: Which way the price must move after an alert for the alert to have been
#: right. +1: up. -1: down. Absent: the alert is not a call on direction
#: (a WAIT), and is reported but not scored.
_ALERT_DIRECTION = {
    "BUY_NOW": 1, "STRONG_BUY": 1,
    "SELL_NOW": -1, "STRONG_SELL": -1,
    # Leaving a long at its stop or target was right if it then fell.
    "STOP_LONG": -1, "TARGET_LONG": -1,
    "STOP_SHORT": 1, "TARGET_SHORT": 1,
    # A worse market regime was right if the index then fell.
    "MARKET_HEALTHY": 1, "MARKET_CORRECTION": -1, "MARKET_STRESS": -1,
}


@router.get("/regime")
async def market_regime(current_user: User = Depends(get_current_active_user)):
    """The market's current regime (HEALTHY / CORRECTION / STRESS) with the
    reasons behind it, and the latest unconfirmed reading."""
    import redis.asyncio as aioredis
    from app.core.config import settings
    from app.services import market_regime as mr

    r = aioredis.from_url(settings.REDIS_URL)
    try:
        committed = await mr.current(r)
        raw = await r.get(mr.REDIS_KEY + ":latest")
        pending = await r.get(mr.PENDING_KEY)
    finally:
        await r.aclose()
    import json as _json
    return {
        "current": mr.with_reason_codes(committed),
        "latest": mr.with_reason_codes(_json.loads(raw)) if raw else None,
        "pending": _json.loads(pending) if pending else None,
    }


@router.get("/regime/detail")
async def market_regime_detail(
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """Everything the Market screen shows: the regime, every measure behind
    it with its thresholds, a year of S&P 500 / VIX / credit-spread history,
    the past changes of regime with what the index did after each, and which
    of the reader's followed stocks are most exposed."""
    import json as _json
    from datetime import timedelta as _td, timezone as _tz
    import redis.asyncio as aioredis
    from sqlalchemy import select as _sel
    from app.core.config import settings
    from app.services import market_regime as mr
    from app.services.performance_service import spy_closes, close_on_or_before
    from app.db.models.market_regime_reading import MarketRegimeReading
    from app.db.models.recommendation import Recommendation, RecommendationStatus
    from app.db.models.watchlist import Watchlist

    r = aioredis.from_url(settings.REDIS_URL)
    try:
        committed = await mr.current(r)
        raw = await r.get(mr.REDIS_KEY + ":latest")
        pending_raw = await r.get(mr.PENDING_KEY)
        vix = await mr.fred_series_1y(r, "VIXCLS")
        hy = await mr.fred_series_1y(r, "BAMLH0A0HYM2")
    finally:
        await r.aclose()
    latest = _json.loads(raw) if raw else committed
    inputs = (latest or {}).get("inputs") or {}

    # S&P 500 with its 50- and 200-day averages, for the past year.
    closes = await spy_closes()
    days = sorted(closes)
    vals = [closes[d] for d in days]
    spy_series = []
    for idx in range(max(0, len(days) - 252), len(days)):
        ma50 = sum(vals[idx - 49:idx + 1]) / 50 if idx >= 49 else None
        ma200 = sum(vals[idx - 199:idx + 1]) / 200 if idx >= 199 else None
        spy_series.append([days[idx], round(vals[idx], 2),
                           round(ma50, 2) if ma50 else None, round(ma200, 2) if ma200 else None])

    # Changes of regime, newest first, with the index a week and a month on.
    rows = (await db.execute(
        _sel(MarketRegimeReading).where(MarketRegimeReading.changed == True)
        .order_by(MarketRegimeReading.created_at.desc()).limit(20)
    )).scalars().all()
    first = (await db.execute(
        _sel(MarketRegimeReading).order_by(MarketRegimeReading.created_at.asc()).limit(1)
    )).scalar_one_or_none()
    history = []
    prev_regime = {}
    ordered = sorted(rows, key=lambda x: x.created_at)
    for idx, row in enumerate(ordered):
        prev_regime[row.id] = (ordered[idx - 1].committed if idx > 0
                               else (first.committed if first and first.id != row.id else None))
    for row in rows:
        at = row.created_at if row.created_at.tzinfo else row.created_at.replace(tzinfo=_tz.utc)
        s0 = close_on_or_before(closes, at)
        s1 = close_on_or_before(closes, at + _td(days=7)) if at + _td(days=7) <= _now_utc() else None
        s4 = close_on_or_before(closes, at + _td(days=28)) if at + _td(days=28) <= _now_utc() else None
        history.append({
            "at": at.isoformat(), "from": prev_regime.get(row.id), "to": row.committed,
            "score": row.score,
            "spy_1w_pct": round((s1 - s0) / s0 * 100, 2) if s0 and s1 else None,
            "spy_1m_pct": round((s4 - s0) / s0 * 100, 2) if s0 and s4 else None,
        })

    # The reader's own exposure.
    follows = (await db.execute(
        _sel(Watchlist.symbol).where(Watchlist.user_id == current_user.id))).scalars().all()
    # with_stop: how many followed stocks have a stop that is still current.
    # At zero, "none of your stocks is near its stop" is not reassurance —
    # there was nothing to check.
    exposure = {"followed": len(follows), "with_stop": 0, "near_stop": [], "volatile": []}
    if follows:
        assets = {a.symbol: a for a in (await db.execute(
            _sel(Asset).where(Asset.symbol.in_(follows)))).scalars().all()}
        stops = {sym: stop for sym, stop in (await db.execute(
            _sel(Recommendation.symbol, Recommendation.stop_loss).where(
                Recommendation.symbol.in_(follows),
                Recommendation.status.in_([RecommendationStatus.APPROVED,
                                           RecommendationStatus.PRESENTED_TO_USER,
                                           RecommendationStatus.ACTIONED])))).all() if stop}
        from app.db.models.recommendation import archive_cutoff
        exposure["with_stop"] = len(set((await db.execute(
            _sel(Recommendation.symbol).where(
                Recommendation.symbol.in_(follows),
                Recommendation.stop_loss.isnot(None),
                Recommendation.created_at >= archive_cutoff(),
                Recommendation.status.in_([RecommendationStatus.APPROVED,
                                           RecommendationStatus.PRESENTED_TO_USER,
                                           RecommendationStatus.ACTIONED])))).scalars().all()))
        for sym in follows:
            a = assets.get(sym)
            price, stop = (a.last_price if a else None), stops.get(sym)
            if price and stop and 0 <= (price - stop) / price * 100 < 3:
                exposure["near_stop"].append({"symbol": sym, "price": price, "stop": stop,
                                              "gap_pct": round((price - stop) / price * 100, 1)})
            if a and a.beta and a.beta > 1.3:
                exposure["volatile"].append({"symbol": sym, "beta": round(a.beta, 2)})

    return {
        "current": mr.with_reason_codes(committed),
        "latest": mr.with_reason_codes(latest),
        "pending": _json.loads(pending_raw) if pending_raw else None,
        "indicators": mr.indicator_table(inputs) if inputs else [],
        "series": {"spy": spy_series, "vix": vix, "hy_spread": hy},
        "history": history,
        "exposure": exposure,
    }


def _now_utc():
    from datetime import datetime as _dt, timezone as _tz
    return _dt.now(_tz.utc)


@router.get("/diagnostics/alert-outcomes")
async def alert_outcomes(
    current_user: User = Depends(get_current_active_user),
):
    """How often each kind of alert was right, a week and a month later.

    "Right" means the price then moved the way the alert implied: up after a
    buy, down after a sell or after leaving at a stop. The average move is in
    the alert's direction, so a positive number is good for every kind.
    """
    if not current_user.is_admin:
        raise HTTPException(status_code=403, detail="Admin access required")
    from app.core.database import AsyncSessionLocal
    from app.db.models.alert_outcome import AlertOutcome
    from sqlalchemy import select as _sel

    async with AsyncSessionLocal() as db:
        rows = (await db.execute(
            _sel(AlertOutcome).order_by(AlertOutcome.created_at.desc())
        )).scalars().all()

    def _group(o) -> str:
        if o.kind in ("STOP", "TARGET"):
            return o.kind
        if o.kind == "GATED":
            return "GATED_BUY" if _ALERT_DIRECTION.get(o.signal) == 1 else "GATED_SELL"
        d = _ALERT_DIRECTION.get(o.signal)
        side = "BUY" if d == 1 else "SELL" if d == -1 else "WAIT"
        return f"{o.kind}_{side}"

    # SPY on the alert's day and at each checkpoint. Taken from SPY's daily
    # history rather than only the stored values, so alerts recorded before
    # the benchmark existed are judged against the market too.
    from datetime import timedelta as _td, timezone as _tz
    from app.services.performance_service import spy_closes, close_on_or_before
    spy = await spy_closes()

    def _spy_at(o, days: int):
        stored = {0: o.spy_at_alert, 7: o.spy_1w, 28: o.spy_1m}.get(days)
        if stored:
            return stored
        if not o.created_at:
            return None
        created = o.created_at if o.created_at.tzinfo else o.created_at.replace(tzinfo=_tz.utc)
        return close_on_or_before(spy, created + _td(days=days))

    def _blank():
        return {"measured": 0, "right": 0, "move_sum": 0.0,
                "vs_n": 0, "beat": 0, "vs_sum": 0.0}

    groups: Dict[str, Dict[str, Any]] = {}
    for o in rows:
        name = _group(o)
        g = groups.setdefault(name, {"alerts": 0, "1w": _blank(), "1m": _blank(), "splits": {}})
        g["alerts"] += 1
        d = _ALERT_DIRECTION.get(o.signal)
        # A GATED row is a signal the trend gate held back. It is scored for
        # the gate, not for the signal: holding back a buy was right if the
        # price then fell.
        if o.kind == "GATED" and d is not None:
            d = -d
        ctx = o.context or {}
        for span, later, days in (("1w", o.price_1w, 7), ("1m", o.price_1m, 28)):
            if d is None or not later or not o.price_at_alert:
                continue
            move = (later - o.price_at_alert) / o.price_at_alert * 100 * d
            buckets = [g[span]]
            # Split buy/sell alerts by each condition known at the alert, to
            # show which shadow indicator, or which market regime, would have
            # made them better.
            for cond, val in ctx.items():
                if val is None or o.kind == "MARKET":
                    continue
                key = f"{cond}={str(val).lower()}"
                buckets.append(g["splits"].setdefault(key, {"1w": _blank(), "1m": _blank()})[span])
            s0, s1 = _spy_at(o, 0), _spy_at(o, days)
            excess = None
            if s0 and s1 and o.kind != "MARKET":
                excess = move - (s1 - s0) / s0 * 100 * d
            for b in buckets:
                b["measured"] += 1
                b["right"] += 1 if move > 0 else 0
                b["move_sum"] += move
                if excess is not None:
                    b["vs_n"] += 1
                    b["beat"] += 1 if excess > 0 else 0
                    b["vs_sum"] += excess

    def _finish(b: dict) -> dict:
        n, vn = b["measured"], b["vs_n"]
        return {
            "measured": n,
            "hit_rate_pct": round(b["right"] / n * 100, 1) if n else None,
            "avg_move_pct": round(b["move_sum"] / n, 2) if n else None,
            # In the alert's direction, minus what SPY did in that direction:
            # positive means the alert did better than simply holding the index.
            "vs_market_measured": vn,
            "beat_market_pct": round(b["beat"] / vn * 100, 1) if vn else None,
            "avg_vs_market_pct": round(b["vs_sum"] / vn, 2) if vn else None,
        }

    for g in groups.values():
        for span in ("1w", "1m"):
            g[span] = _finish(g[span])
        g["splits"] = {
            k: {span: _finish(v[span]) for span in ("1w", "1m")}
            for k, v in sorted(g["splits"].items())
        }

    return {
        "groups": groups,
        "total_alerts": len(rows),
        "recent": [
            {"symbol": o.symbol, "kind": o.kind, "signal": o.signal,
             "price": o.price_at_alert, "price_1w": o.price_1w, "price_1m": o.price_1m,
             "at": o.created_at.isoformat() if o.created_at else None}
            for o in rows[:15]
        ],
    }


@router.get("/diagnostics/telegram")
async def telegram_diagnostics(current_user: User = Depends(get_current_active_user)):
    """Which bot the server holds the token for, whether a webhook is taking
    its messages, and what the last poll for linking codes saw."""
    if not current_user.is_admin:
        raise HTTPException(status_code=403, detail="Admin access required")
    import json as _json
    import httpx
    import redis.asyncio as aioredis
    from app.core.config import settings

    out: Dict[str, Any] = {"configured_username": settings.TELEGRAM_BOT_USERNAME}
    token = settings.TELEGRAM_BOT_TOKEN
    if not token or token.startswith("your_"):
        out["error"] = "TELEGRAM_BOT_TOKEN is not set"
        return out
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            me = (await client.get(f"https://api.telegram.org/bot{token}/getMe")).json()
            hook = (await client.get(f"https://api.telegram.org/bot{token}/getWebhookInfo")).json()
        out["bot_username"] = (me.get("result") or {}).get("username") if me.get("ok") else None
        out["bot_name"] = (me.get("result") or {}).get("first_name") if me.get("ok") else None
        out["token_ok"] = bool(me.get("ok"))
        out["webhook_url"] = (hook.get("result") or {}).get("url") or None
    except Exception as exc:
        out["error"] = str(exc)[:200]
    r = aioredis.from_url(settings.REDIS_URL)
    try:
        raw = await r.get("investment_ai:tg_poll_status")
        out["last_poll"] = _json.loads(raw) if raw else None
    finally:
        await r.aclose()
    out["link_matches_bot"] = (
        out.get("bot_username") is not None
        and out["bot_username"].lower() == (settings.TELEGRAM_BOT_USERNAME or "").lower()
    )
    return out


@router.get("/analyses/status")
async def get_analyses_status(
    current_user: User = Depends(get_current_active_user),
):
    """For every user: whether new AI analyses are currently paused, so the
    app can say so rather than leave a feed that looks frozen. The reason and
    the date stay admin-only."""
    from app.workers.cost_guard import get_pause_status

    try:
        st = await get_pause_status()
        return {"paused": bool(st.get("paused"))}
    except Exception:
        return {"paused": False}


@router.get("/explanations")
async def explanations_overview(
    current_user: User = Depends(get_current_active_user), db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    """Admin: which followed stocks are explained, what is waiting, what it
    would cost and what this month has cost so far."""
    if not current_user.is_admin:
        raise HTTPException(status_code=403, detail="Admin access required")
    import json as _json
    import redis.asyncio as aioredis
    from app.core.config import settings
    from app.services import explanations as ex
    from app.workers.cost_guard import get_pause_status, month_spend
    stocks = await ex.followed(db)
    last = await ex.newest(db, stocks)
    waiting = await ex.waiting(db)
    r = aioredis.from_url(settings.REDIS_URL)
    try:
        st = await r.get(ex.REDIS_STATUS)
    finally:
        await r.aclose()
    why = {x["symbol"]: x["reason"] for x in waiting}
    return {
        "status": _json.loads(st) if st else None, "pause": await get_pause_status(), "spend": await month_spend(),
        "waiting": len(waiting), "cost_usd": round(len(waiting) * ex.EST_COST_USD, 2),
        "stocks": [{"symbol": s, "name": stocks[s]["name"], "status": e.status if e else None, "waiting": why.get(s),
                    "written_at": e.created_at.isoformat() if e else None, "cost_usd": e.cost_usd if e else None}
                   for s in sorted(stocks) for e in [last.get(s)]]}


@router.post("/explanations/run")
async def run_explanations(current_user: User = Depends(get_current_active_user)) -> Dict[str, Any]:
    """Admin: write what is waiting now. Costs money."""
    if not current_user.is_admin:
        raise HTTPException(status_code=403, detail="Admin access required")
    import json as _json
    import redis.asyncio as aioredis
    from app.core.background import detach
    from app.core.config import settings
    from app.services import explanations as ex
    from app.workers.cost_guard import budget_exceeded
    if await budget_exceeded():
        raise HTTPException(status_code=409, detail="paused, or the month's cap is reached")
    r = aioredis.from_url(settings.REDIS_URL)
    try:
        raw = await r.get(ex.REDIS_STATUS)
        st = _json.loads(raw) if raw else {}
        fresh = st.get("state") == "running" and datetime.now(timezone.utc) - datetime.fromisoformat(st["at"]) < timedelta(minutes=10)
        if fresh or not await r.set("investment_ai:explanations:start", "1", nx=True, ex=20):
            return {"started": False}
        await r.set(ex.REDIS_STATUS, _json.dumps({"state": "running", "done": 0, "total": 0, "no_data": 0, "at": datetime.now(timezone.utc).isoformat()}))
    finally:
        await r.aclose()
    detach(ex.run())
    return {"started": True}


@router.get("/explanations/{symbol}")
async def read_explanation(
    symbol: str, current_user: User = Depends(get_current_active_user), db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    """Admin: one explanation as its readers get it."""
    if not current_user.is_admin:
        raise HTTPException(status_code=403, detail="Admin access required")
    from app.services import explanations as ex
    row = (await ex.newest(db, [symbol.upper()], ok_only=True)).get(symbol.upper())
    if row is None:
        raise HTTPException(status_code=404, detail="Not found")
    name = (await db.execute(select(Asset.name).where(Asset.symbol == row.symbol))).scalar_one_or_none()
    return await ex.for_reader(db, row, getattr(current_user, "preferred_language", None), name)


@router.get("/analyses/pause")
async def get_analyses_pause(
    current_user: User = Depends(get_current_active_user),
):
    """Whether paid analyses are currently paused, and until when."""
    if not current_user.is_admin:
        raise HTTPException(status_code=403, detail="Admin access required")
    from app.workers.cost_guard import get_pause_status

    return await get_pause_status()


@router.post("/analyses/pause")
async def set_analyses_pause(
    hours: int = 24,
    reason: str = "",
    current_user: User = Depends(get_current_active_user),
):
    """Stop every paid analysis for a set number of hours.

    Always bounded: a kill switch with no deadline gets forgotten, and a system
    that has been silently dead for a fortnight is worse than one that costs
    money. Free work — the technical scan and its alerts — keeps running, so
    the product stays alive for anyone looking at it.
    """
    if not current_user.is_admin:
        raise HTTPException(status_code=403, detail="Admin access required")
    from app.workers.cost_guard import pause_analyses

    return await pause_analyses(hours=hours, reason=reason)


@router.delete("/analyses/pause")
async def clear_analyses_pause(
    current_user: User = Depends(get_current_active_user),
):
    """Resume paid analyses now."""
    if not current_user.is_admin:
        raise HTTPException(status_code=403, detail="Admin access required")
    from app.workers.cost_guard import resume_analyses

    return await resume_analyses()


@router.post("/recommendations/retire-stale")
async def retire_stale_recommendations_endpoint(
    current_user: User = Depends(get_current_active_user),
):
    """Re-validate live recommendations past 30 days and retire them past 45.

    Runs daily at 06:00 on its own; this exists so a card that has outlived the
    policy can be cleared now rather than sitting in the feed until morning.
    """
    if not current_user.is_admin:
        raise HTTPException(status_code=403, detail="Admin access required")
    from app.workers.quarterly_scanner import requeue_stale_live_recommendations

    return await requeue_stale_live_recommendations()


@router.get("/quarterly/status")
async def quarterly_status(
    current_user: User = Depends(get_current_active_user),
):
    """Live progress of the quarterly sweep.

    The panel had no view of this at all: the only visible bar counts earnings
    reporters, which barely moves while the sweep runs, so a working batch and
    a stalled one looked exactly the same — and "batch already running" read as
    a failure rather than as the sweep doing its job.
    """
    if not current_user.is_admin:
        raise HTTPException(status_code=403, detail="Admin access required")
    from app.workers.quarterly_scanner import get_quarterly_scan_status, REDIS_PREFIX
    from app.core.config import settings
    import redis.asyncio as aioredis

    status_ = await get_quarterly_scan_status()
    r = aioredis.from_url(settings.REDIS_URL)
    try:
        running = bool(await r.get(REDIS_PREFIX + "batch_running"))
    finally:
        await r.aclose()
    status_["batch_running"] = running
    return status_


@router.post("/quarterly/requeue-reporters")
async def requeue_unanalyzed_reporters_endpoint(
    current_user: User = Depends(get_current_active_user),
):
    """Admin: re-queue every earnings reporter that never got a REAL analysis
    since its report (e.g. everything analyzed during a Claude outage)."""
    if not current_user.is_admin:
        raise HTTPException(status_code=403, detail="Admin access required")
    from app.workers.quarterly_scanner import requeue_unanalyzed_reporters
    return await requeue_unanalyzed_reporters()


@router.post("/quarterly/run-batch")
async def run_quarterly_batch_now(
    current_user: User = Depends(get_current_active_user),
):
    """Admin: resume/run today's quarterly scan batch in the background.
    Deploys kill an in-flight batch and APScheduler won't refire until the
    next day — this lets the admin continue the queue immediately."""
    if not current_user.is_admin:
        raise HTTPException(status_code=403, detail="Admin access required")

    from app.core.config import settings
    from app.workers.quarterly_scanner import job_quarterly_scan_batch, REDIS_PREFIX
    import redis.asyncio as aioredis

    # Bump freshly-reported companies to the front before resuming, so a scan
    # triggered before earnings-prioritization still analyzes them next.
    from app.workers.quarterly_scanner import reprioritize_todo_with_earnings
    reorder = await reprioritize_todo_with_earnings()

    r = aioredis.from_url(settings.REDIS_URL)
    try:
        active = await r.get(REDIS_PREFIX + "active")
        if not active:
            return {"started": False, "reason": "no active quarterly scan"}
        running = await r.get(REDIS_PREFIX + "batch_running")
        if running:
            # Self-heal: the live batch heartbeats this flag with a 10-minute
            # TTL. A TTL beyond that is a stale lock (legacy 4h flag, or a
            # batch killed by a deploy) — clear it and start.
            ttl = await r.ttl(REDIS_PREFIX + "batch_running")
            if ttl is None or ttl > 610:
                await r.delete(REDIS_PREFIX + "batch_running")
                running = None
        if running:
            remaining = await r.llen(REDIS_PREFIX + "todo")
            return {"started": False, "reason": "batch already running", "remaining": remaining}
        await r.set(REDIS_PREFIX + "batch_running", "1", ex=600)
        remaining = await r.llen(REDIS_PREFIX + "todo")
    finally:
        await r.aclose()

    async def _run_and_clear():
        try:
            await job_quarterly_scan_batch()
        finally:
            r2 = aioredis.from_url(settings.REDIS_URL)
            try:
                await r2.delete(REDIS_PREFIX + "batch_running")
            finally:
                await r2.aclose()

    # Strong reference until it finishes: asyncio keeps only a weak one, so a
    # fire-and-forget batch can be garbage-collected mid-run. The _run_and_clear
    # finally block would then never run, stranding the running-flag for its
    # full TTL and refusing every resume attempt for ten minutes.
    _detach(_run_and_clear())

    return {"started": True, "remaining_before": remaining, "reprioritized": reorder}


# ─── Earnings Calendar ────────────────────────────────────────────────────────

@router.get("/earnings-calendar")
async def get_earnings_calendar(
    symbols: Optional[str] = Query(None, description="Comma-separated symbols, or omit for all watchlist"),
    days_ahead: int = Query(14, ge=1, le=90),
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
) -> List[Dict[str, Any]]:
    """Return upcoming earnings dates for given symbols (or user's watchlist)."""
    from app.services.market_data.earnings_calendar_service import get_earnings_calendar_service
    from app.db.models.watchlist import Watchlist

    if symbols:
        symbol_list = [s.strip().upper() for s in symbols.split(",") if s.strip()]
    else:
        # Default set: stocks the user actually HOLDS plus their watchlist —
        # holdings are what upcoming earnings matter for most, and a fresh
        # user has an empty watchlist.
        from app.db.models.portfolio import Portfolio

        wl_result = await db.execute(
            select(Watchlist).where(Watchlist.user_id == current_user.id)
        )
        held_result = await db.execute(
            select(Portfolio.symbol).where(
                Portfolio.user_id == current_user.id, Portfolio.quantity > 0
            ).distinct()
        )
        symbol_list = sorted(
            {w.symbol for w in wl_result.scalars().all()}
            | {row[0] for row in held_result.all()}
        )

    if not symbol_list:
        return []

    return await get_earnings_calendar_service().get_upcoming_earnings(symbol_list, days_ahead)


# ─── Sector Performance Dashboard ────────────────────────────────────────────

@router.get("/sectors")
async def get_sector_performance(
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    """Return weekly sector performance based on recommendation database."""
    from app.db.models.recommendation import Recommendation, RecommendationStatus
    from sqlalchemy import func as sqlfunc
    from app.db.models.asset import Asset as AssetModel

    result = await db.execute(
        select(
            AssetModel.sector,
            sqlfunc.count(Recommendation.id).label("rec_count"),
            sqlfunc.avg(Recommendation.confidence_score).label("avg_confidence"),
            sqlfunc.avg(Recommendation.expected_return_pct).label("avg_expected_return"),
        )
        .join(AssetModel, AssetModel.id == Recommendation.asset_id)
        .where(
            Recommendation.status == RecommendationStatus.APPROVED,
            AssetModel.sector.isnot(None),
        )
        .group_by(AssetModel.sector)
        .order_by(sqlfunc.avg(Recommendation.confidence_score).desc())
    )
    rows = result.all()

    sectors = []
    for row in rows:
        if row.sector:
            sectors.append({
                "sector": row.sector,
                "recommendation_count": row.rec_count,
                "avg_confidence": round(float(row.avg_confidence or 0), 1),
                "avg_expected_return_pct": round(float(row.avg_expected_return or 0), 1),
                "signal": "BULLISH" if (row.avg_expected_return or 0) > 0 else "BEARISH",
            })

    return {
        "sectors": sectors,
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }


# ─── Stock Comparison ────────────────────────────────────────────────────────

class CompareRequest(BaseModel):
    symbols: List[str]
    exchange: str = "NASDAQ"


@router.post("/compare")
async def compare_stocks(
    request: CompareRequest,
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    """
    Fetch and compare market data for 2 stocks side by side.
    """
    if len(request.symbols) < 2 or len(request.symbols) > 4:
        raise HTTPException(status_code=400, detail="Provide 2-4 symbols to compare")

    yahoo = YahooFinanceService()

    async def _fetch(symbol: str) -> Dict[str, Any]:
        try:
            data = await yahoo.get_stock_info(symbol.upper())
            return data or {"symbol": symbol, "error": "No data"}
        except Exception as e:
            return {"symbol": symbol, "error": str(e)}

    results = await asyncio.gather(*[_fetch(s) for s in request.symbols])

    comparison = {}
    metrics = ["price", "market_cap", "pe_ratio", "forward_pe", "peg_ratio",
               "revenue_growth", "profit_margin", "roe", "debt_to_equity",
               "free_cash_flow", "dividend_yield", "beta", "fifty_two_week_high",
               "fifty_two_week_low", "analyst_recommendation", "sector"]

    # The price the rest of the app shows (the scan's last price), so the
    # comparison and the watchlist quote the same number.
    from app.db.models.asset import Asset as _Asset
    stored = {sym: px for sym, px in (await db.execute(
        select(_Asset.symbol, _Asset.last_price).where(
            _Asset.symbol.in_([s.upper() for s in request.symbols]))
    )).all() if px}

    for symbol, data in zip(request.symbols, results):
        comparison[symbol.upper()] = {m: data.get(m) for m in metrics}
        if stored.get(symbol.upper()):
            comparison[symbol.upper()]["price"] = stored[symbol.upper()]
        comparison[symbol.upper()]["name"] = data.get("name", symbol)
        comparison[symbol.upper()]["error"] = data.get("error")

    return {
        "symbols": [s.upper() for s in request.symbols],
        "comparison": comparison,
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }


# ─── Insider Trading ─────────────────────────────────────────────────────────

@router.get("/insider/{symbol}")
async def get_insider_activity(
    symbol: str,
    days_back: int = Query(90, ge=7, le=365),
    current_user: User = Depends(get_current_active_user),
) -> Dict[str, Any]:
    """Fetch recent SEC Form 4 insider transactions for a symbol."""
    from app.services.market_data.insider_service import get_insider_service
    return await get_insider_service().get_insider_summary(symbol.upper())


# ─── SEC Filings ─────────────────────────────────────────────────────────────

@router.get("/sec-filings/{symbol}")
async def get_sec_filings(
    symbol: str,
    current_user: User = Depends(get_current_active_user),
) -> Dict[str, Any]:
    """Fetch recent 10-K and 10-Q filing metadata from SEC EDGAR."""
    from app.services.market_data.sec_service import get_sec_service
    return await get_sec_service().get_filings_summary(symbol.upper())


@router.get("/share-classes/diagnose")
async def diagnose_share_classes(
    symbol: str,
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """Why a symbol does or does not show a sibling listing.

    Grouping fails silently by design — an uncertain match shows nothing
    rather than a wrong one — which makes "I see no note" indistinguishable
    from "the backfill never ran". This says which it is, in order, so the
    answer is a fact rather than a guess.
    """
    if not current_user.is_admin:
        raise HTTPException(status_code=403, detail="Admin access required")

    from sqlalchemy import func as sqlfunc

    from app.db.models.asset import Asset as _A
    from app.services.share_classes.rules import (
        Listing, equivalent, is_common_stock,
    )
    from app.services.share_classes.service import siblings_for

    sym = symbol.upper().strip()
    asset = (await db.execute(select(_A).where(_A.symbol == sym))).scalar_one_or_none()

    total = (await db.execute(select(sqlfunc.count(_A.id)))).scalar() or 0
    with_cik = (
        await db.execute(select(sqlfunc.count(_A.id)).where(_A.cik.isnot(None)))
    ).scalar() or 0

    out: dict = {
        "symbol": sym,
        "universe": {"assets": total, "with_cik": with_cik,
                     "backfill_has_run": with_cik > 0},
    }
    if asset is None:
        out["blocked_by"] = "symbol not in the assets table"
        return out

    out["asset"] = {"name": asset.name, "cik": asset.cik,
                    "last_price": asset.last_price}
    if not asset.cik:
        out["blocked_by"] = (
            "this asset has no CIK — the SEC backfill has not reached it, "
            "or the SEC does not list this ticker"
        )
        return out

    same_cik = (
        await db.execute(select(_A).where(_A.cik == asset.cik, _A.symbol != sym))
    ).scalars().all()
    if not same_cik:
        out["blocked_by"] = "no other asset shares this CIK"
        return out

    base = Listing(asset.symbol, asset.name or asset.symbol, asset.cik,
                   asset.last_price, getattr(asset, "avg_volume", None))
    checked = []
    for other in same_cik:
        cand = Listing(other.symbol, other.name or other.symbol, other.cik,
                       other.last_price, getattr(other, "avg_volume", None))
        ok = equivalent(base, cand)
        checked.append({
            "symbol": other.symbol,
            "name": other.name,
            "equivalent": ok,
            # The individual tests, so a rejection names its reason.
            "is_common_stock": is_common_stock(cand),
            "base_is_common": is_common_stock(base),
        })
    out["same_cik"] = checked
    out["siblings_shown"] = await siblings_for(db, sym)
    if not out["siblings_shown"]:
        out["blocked_by"] = "shares a CIK, but the equivalence test rejected it"
    return out


@router.post("/share-classes/backfill-cik")
async def run_cik_backfill(
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """Fetch SEC issuer ids now, rather than waiting for a restart.

    The backfill otherwise runs at startup and weekly, and only in the worker
    holding the scheduler lock — so after a deploy it can be minutes away,
    and there is no way to ask for it. Without it every share-class note
    stays hidden, which looks identical to the feature not working.

    Runs inline and returns what it did: this is the one place where waiting
    a few seconds for an answer is the point.
    """
    if not current_user.is_admin:
        raise HTTPException(status_code=403, detail="Admin access required")

    from app.services.share_classes.service import backfill_ciks

    result = await backfill_ciks(db)

    # Report the outcome, not just the count — "updated 0" means something
    # very different depending on whether anything was missing to begin with.
    from sqlalchemy import func as sqlfunc

    from app.db.models.asset import Asset as _A

    total = (await db.execute(select(sqlfunc.count(_A.id)))).scalar() or 0
    with_cik = (
        await db.execute(select(sqlfunc.count(_A.id)).where(_A.cik.isnot(None)))
    ).scalar() or 0
    return {**result, "assets": total, "with_cik": with_cik,
            "coverage_pct": round(100 * with_cik / total, 1) if total else 0}
