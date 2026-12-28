"""
Performance Tracking API
GET /performance/summary — overall recommendation performance stats
GET /performance/history — list of tracked recommendations with outcomes
GET /performance/comparison — AI vs S&P 500 cumulative return chart
GET /performance/timeline — monthly win rate breakdown
GET /performance/portfolio-history — daily portfolio value snapshots
POST /performance/track-now — manually trigger outcome tracking (admin)
POST /performance/snapshot-now — manually trigger portfolio snapshot (admin)
"""
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional
import structlog
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, and_

from app.core.database import get_db
from app.core.security import get_current_active_user
from app.db.models.user import User
from app.db.models.recommendation import Recommendation, RecommendationStatus
from app.services.performance_service import get_performance_service

logger = structlog.get_logger(__name__)
router = APIRouter(prefix="/performance", tags=["Performance"])


@router.get("/summary")
async def get_performance_summary(
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    """Return aggregated recommendation performance statistics."""
    return await get_performance_service().get_performance_summary(db)


@router.get("/history")
async def get_performance_history(
    limit: int = 50,
    offset: int = 0,
    outcome_only: bool = False,
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
) -> List[Dict[str, Any]]:
    """Past recommendations with their outcomes: the track record.

    Results only. It used to carry target, stop, expected return, scenarios
    and allocation for every approved call, to any signed-in account — the
    research a free plan does not include and an archived card hides."""
    from sqlalchemy import desc
    from app.core.entitlements import entitlements_for
    from app.services.performance_service import directional_return, excess_return, scored_calls

    limit = max(1, min(limit, 100))
    # Calls still running are the feed's to show, under the plan's own limit.
    if entitlements_for(current_user).recommendation_limit is not None:
        outcome_only = True

    # Finished calls come from the same counted set as the summary above them.
    done = await scored_calls(db)
    running = []
    if not outcome_only:
        running = (await db.execute(select(Recommendation).where(
            Recommendation.status == RecommendationStatus.APPROVED,
            Recommendation.approved_at > datetime.now(timezone.utc) - timedelta(days=30),
        ).order_by(desc(Recommendation.approved_at)))).scalars().all()
    recs = sorted([*running, *done], key=lambda r: r.approved_at, reverse=True)[offset:offset + limit]

    return [
        {
            "id": r.id,
            "symbol": r.symbol,
            "type": r.recommendation_type.value,
            "confidence_score": r.confidence_score,
            "entry_price": r.current_price_at_recommendation,
            "outcome_price": r.outcome_price,
            # In the call's direction, so a sell that worked reads as a gain.
            "outcome_return_pct": (round(directional_return(r), 2)
                                   if r.outcome_return_pct is not None else None),
            "outcome_vs_market_pct": (round(excess_return(r), 2)
                                      if excess_return(r) is not None else None),
            "outcome_result": r.outcome_result,
            "outcome_date": r.outcome_date.isoformat() if r.outcome_date else None,
            "approved_at": r.approved_at.isoformat() if r.approved_at else None,
        }
        for r in recs
    ]


@router.get("/comparison")
async def get_comparison_chart(
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    """AI recommendations vs S&P 500 cumulative return comparison chart data."""
    return await get_performance_service().get_comparison_chart(db)


@router.get("/timeline")
async def get_performance_timeline(
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
) -> List[Dict[str, Any]]:
    """Monthly performance breakdown: win rate, avg return, vs market."""
    return await get_performance_service().get_performance_timeline(db)


@router.get("/portfolio-history")
async def get_portfolio_history(
    days: int = 90,
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
) -> List[Dict[str, Any]]:
    """Daily portfolio value snapshots for the current user (last N days)."""
    from app.db.models.portfolio_history import PortfolioHistory
    from sqlalchemy import desc

    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    result = await db.execute(
        select(PortfolioHistory)
        .where(
            and_(
                PortfolioHistory.user_id == current_user.id,
                PortfolioHistory.snapshot_date >= cutoff,
            )
        )
        .order_by(PortfolioHistory.snapshot_date)
    )
    rows = result.scalars().all()
    return [
        {
            "date": r.snapshot_date.strftime("%Y-%m-%d"),
            "total_value": r.total_value,
            "cash_balance": r.cash_balance,
            "market_value": r.market_value,
            "total_pnl": r.total_pnl,
            "total_pnl_pct": r.total_pnl_pct,
        }
        for r in rows
    ]


@router.post("/snapshot-now")
async def take_portfolio_snapshot(
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    """Admin: manually trigger a portfolio snapshot for all users."""
    if not current_user.is_admin:
        raise HTTPException(status_code=403, detail="Admin only")
    result = await get_performance_service().take_portfolio_snapshot(db)
    await db.commit()
    return result


@router.get("/backtest")
async def run_backtest(
    initial_capital: float = 100000.0,
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    """Simulate equal-weight portfolio performance across all tracked recommendations."""
    return await get_performance_service().run_backtest(db, initial_capital=initial_capital)


@router.post("/track-now")
async def trigger_outcome_tracking(
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    """Manually trigger recommendation outcome tracking (admin only)."""
    if not current_user.is_admin:
        raise HTTPException(status_code=403, detail="Admin only")
    return await get_performance_service().track_pending_outcomes(db)


# ── Historical signal test ("time machine") ──────────────────────────────────

@router.post("/signal-backtest/run")
async def start_signal_backtest(
    payload: Dict[str, Any] | None = None,
    current_user: User = Depends(get_current_active_user),
) -> Dict[str, Any]:
    """Admin: replay the technical signals over past prices in the background.
    Body (all optional): {"years": 5, "max_symbols": 60, "symbols": ["NVDA", ...]}."""
    if not current_user.is_admin:
        raise HTTPException(status_code=403, detail="Admin only")
    import json as _json
    import redis.asyncio as aioredis
    from app.core.background import detach
    from app.core.config import settings
    from app.services import signal_backtest as bt

    payload = payload or {}
    r = aioredis.from_url(settings.REDIS_URL)
    try:
        raw = await r.get(bt.REDIS_STATUS)
        st = _json.loads(raw) if raw else {}
        if st.get("state") == "running":
            at = datetime.fromisoformat(st["at"]) if st.get("at") else None
            if at and datetime.now(timezone.utc) - at < timedelta(minutes=20):
                return {"started": False, "reason": "already running", "status": st}
        await r.set(bt.REDIS_STATUS, _json.dumps({"state": "running", "step": "starting",
                                                  "at": datetime.now(timezone.utc).isoformat()}))
    finally:
        await r.aclose()
    detach(bt.run_backtest(
        years=int(payload.get("years") or 5),
        symbols=payload.get("symbols") or None,
        max_symbols=max(5, min(int(payload.get("max_symbols") or 60), 150)),
        compare=bool(payload.get("compare")),
    ))
    return {"started": True}


@router.get("/audit")
async def get_outcome_audit(
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    """Admin, read-only: how each month's results were measured, against the
    real index and against the close of day 30."""
    if not current_user.is_admin:
        raise HTTPException(status_code=403, detail="Admin only")
    from app.services.performance_service import audit_outcomes
    return await audit_outcomes(db)


@router.get("/signal-backtest")
async def get_signal_backtest(
    current_user: User = Depends(get_current_active_user),
) -> Dict[str, Any]:
    """Admin: the latest historical signal test and the run status."""
    if not current_user.is_admin:
        raise HTTPException(status_code=403, detail="Admin only")
    import json as _json
    import redis.asyncio as aioredis
    from app.core.config import settings
    from app.services import signal_backtest as bt

    r = aioredis.from_url(settings.REDIS_URL)
    try:
        st, res = await r.get(bt.REDIS_STATUS), await r.get(bt.REDIS_RESULT)
        cmp_ = await r.get(bt.REDIS_COMPARE)
    finally:
        await r.aclose()
    return {"status": _json.loads(st) if st else None, "result": _json.loads(res) if res else None,
            "compare": _json.loads(cmp_) if cmp_ else None}


@router.post("/quality-tests/run")
async def start_quality_tests(current_user: User = Depends(get_current_active_user)) -> Dict[str, Any]:
    """Admin: which kinds of recommendations worked, and does the way they are
    chosen help. Free, read-only, in the background."""
    if not current_user.is_admin:
        raise HTTPException(status_code=403, detail="Admin only")
    import json as _json
    import redis.asyncio as aioredis
    from app.core.background import detach
    from app.core.config import settings
    from app.services import quality_tests as qt

    r = aioredis.from_url(settings.REDIS_URL)
    try:
        raw = await r.get(qt.REDIS_STATUS)
        st = _json.loads(raw) if raw else {}
        # The status is refreshed as it goes; silence means the run died.
        if st.get("state") == "running" and datetime.now(timezone.utc) - datetime.fromisoformat(st["at"]) < timedelta(minutes=10):
            return {"started": False, "status": st}
        await r.set(qt.REDIS_STATUS, _json.dumps({"state": "running", "step": "calls",
                                                  "at": datetime.now(timezone.utc).isoformat()}))
    finally:
        await r.aclose()
    detach(qt.run_all())
    return {"started": True}


@router.get("/quality-tests")
async def get_quality_tests(current_user: User = Depends(get_current_active_user)) -> Dict[str, Any]:
    if not current_user.is_admin:
        raise HTTPException(status_code=403, detail="Admin only")
    import json as _json
    import redis.asyncio as aioredis
    from app.core.config import settings
    from app.services import quality_tests as qt

    r = aioredis.from_url(settings.REDIS_URL)
    try:
        st, res = await r.get(qt.REDIS_STATUS), await r.get(qt.REDIS_RESULT)
    finally:
        await r.aclose()
    return {"status": _json.loads(st) if st else None, "result": _json.loads(res) if res else None}


@router.get("/experiment")
async def get_experiment(current_user: User = Depends(get_current_active_user),
                         db: AsyncSession = Depends(get_db)) -> Dict[str, Any]:
    """Admin: the quiet experiment, its cost and what it shows so far."""
    if not current_user.is_admin:
        raise HTTPException(status_code=403, detail="Admin only")
    from app.services import experiment as ex
    return await ex.report(db)


@router.post("/experiment/start")
async def start_experiment(current_user: User = Depends(get_current_active_user),
                           db: AsyncSession = Depends(get_db)) -> Dict[str, Any]:
    """Admin: begin drawing. Costs money, every week until it ends."""
    if not current_user.is_admin:
        raise HTTPException(status_code=403, detail="Admin only")
    from app.db.models.experiment import Experiment
    from app.services import experiment as ex
    from app.workers.cost_guard import hold_for_experiment
    if await ex.active(db) is not None:
        raise HTTPException(status_code=409, detail="Already running")
    db.add(Experiment(weeks=ex.WEEKS, per_week=ex.PER_WEEK,
                      started_at=ex.first_day(datetime.now(timezone.utc))))
    await db.commit()
    await hold_for_experiment(ex.WEEKS * 7 + 45)
    return {"started": True}


@router.post("/experiment/stop")
async def stop_experiment(current_user: User = Depends(get_current_active_user),
                          db: AsyncSession = Depends(get_db)) -> Dict[str, Any]:
    if not current_user.is_admin:
        raise HTTPException(status_code=403, detail="Admin only")
    from app.db.models.experiment import Experiment
    from app.workers.cost_guard import hold_for_experiment
    for e in (await db.execute(select(Experiment).where(Experiment.stopped_at.is_(None)))).scalars():
        e.stopped_at = datetime.now(timezone.utc)
    await db.commit()
    await hold_for_experiment(0)
    return {"stopped": True}


# ── the new system on past days ──────────────────────────────────────────────

@router.get("/replay")
async def get_replay(current_user: User = Depends(get_current_active_user),
                     db: AsyncSession = Depends(get_db)) -> Dict[str, Any]:
    """Admin: what the system would have bought on past days, and what followed."""
    if not current_user.is_admin:
        raise HTTPException(status_code=403, detail="Admin only")
    import json as _json
    import redis.asyncio as aioredis
    from app.core.config import settings
    from app.services import duel, replay
    r = aioredis.from_url(settings.REDIS_URL)
    try:
        st = await r.get(replay.REDIS_STATUS)
    finally:
        await r.aclose()
    try:
        out = await replay.report(db)
    except duel.NoPrices as exc:
        raise HTTPException(status_code=503, detail=f"no prices: {exc}")
    return {"status": _json.loads(st) if st else None, **out}


async def _start_replay(job: str, part: str, count: int = 0) -> Dict[str, Any]:
    import json as _json
    import redis.asyncio as aioredis
    from app.core.background import detach
    from app.core.config import settings
    from app.services import replay
    if part not in replay.DAYS:
        raise HTTPException(status_code=422, detail="Invalid request")
    if not replay.days(part):
        raise HTTPException(status_code=409, detail="No day lies after this model's training data")
    r = aioredis.from_url(settings.REDIS_URL)
    try:
        # Two presses, or two servers: one run.
        now = datetime.now(timezone.utc)
        raw = await r.get(replay.REDIS_STATUS)
        st = _json.loads(raw) if raw else {}
        if st.get("state") == "running" and now - datetime.fromisoformat(st["at"]) < timedelta(minutes=10):
            return {"started": False}
        if not await r.set("investment_ai:replay:start", "1", nx=True, ex=30):
            return {"started": False}
        await r.set(replay.REDIS_STATUS, _json.dumps({"job": job, "part": part, "state": "running", "done": 0, "total": count, "at": now.isoformat()}))
    finally:
        await r.aclose()
    detach(replay.run(job, count, part))
    return {"started": True}


@router.post("/replay/look")
async def look_replay(part: str = "learn", current_user: User = Depends(get_current_active_user)) -> Dict[str, Any]:
    """Admin: the free steps. Which stocks the system would have picked on the
    past days, and which of them the figures rule out."""
    if not current_user.is_admin:
        raise HTTPException(status_code=403, detail="Admin only")
    return await _start_replay("look", part)


@router.post("/replay/run")
async def run_replay(count: int, part: str = "learn",
                     current_user: User = Depends(get_current_active_user)) -> Dict[str, Any]:
    """Admin: let the committee judge `count` of the rest. Costs money."""
    if not current_user.is_admin:
        raise HTTPException(status_code=403, detail="Admin only")
    from app.services import replay
    if not 1 <= count <= replay.MAX_RUN:
        raise HTTPException(status_code=422, detail="Invalid request")
    return await _start_replay("committee", part, count)


@router.get("/replay/{pick_id}")
async def get_replay_reason(pick_id: int, current_user: User = Depends(get_current_active_user),
                            db: AsyncSession = Depends(get_db)) -> Dict[str, Any]:
    """Admin: what the committee wrote, in the reader's language."""
    if not current_user.is_admin:
        raise HTTPException(status_code=403, detail="Admin only")
    from app.db.models.experiment import ReplayPick
    from app.core.languages import normalize
    from app.services.translation.service import translate_texts
    from app.services.replay import DAYS
    pick = await db.get(ReplayPick, pick_id)
    if pick is None or not pick.analysed or pick.as_of not in DAYS["learn"]:
        raise HTTPException(status_code=404, detail="Not found")
    d = pick.detail or {}
    texts = {k: d.get(k) for k in ("why", "against", "thesis") if d.get(k)}
    target = normalize(getattr(current_user, "preferred_language", None))
    if texts and target != "en":
        try:
            import asyncio
            texts = await asyncio.wait_for(translate_texts(texts, target, db, symbol=pick.symbol), timeout=25)
        except Exception:
            pass
    return {**texts, "parts": d.get("parts")}


# ── which figures were worth reading ─────────────────────────────────────────

@router.get("/evidence-test")
async def get_evidence_test(current_user: User = Depends(get_current_active_user)) -> Dict[str, Any]:
    if not current_user.is_admin:
        raise HTTPException(status_code=403, detail="Admin only")
    import json as _json
    import redis.asyncio as aioredis
    from app.core.config import settings
    from app.services import evidence_test as et
    r = aioredis.from_url(settings.REDIS_URL)
    try:
        st, res = await r.get(et.REDIS_STATUS), await r.get(et.REDIS_RESULT)
    finally:
        await r.aclose()
    return {"status": _json.loads(st) if st else None, "result": _json.loads(res) if res else None}


@router.post("/evidence-test/run")
async def run_evidence_test(current_user: User = Depends(get_current_active_user)) -> Dict[str, Any]:
    """Admin: seven years of filings and prices. Free, no AI, in the background."""
    if not current_user.is_admin:
        raise HTTPException(status_code=403, detail="Admin only")
    import json as _json
    import redis.asyncio as aioredis
    from app.core.background import detach
    from app.core.config import settings
    from app.services import evidence_test as et
    r = aioredis.from_url(settings.REDIS_URL)
    try:
        now = datetime.now(timezone.utc)
        raw = await r.get(et.REDIS_STATUS)
        st = _json.loads(raw) if raw else {}
        if st.get("state") == "running" and now - datetime.fromisoformat(st["at"]) < timedelta(minutes=5):
            return {"started": False}
        await r.set(et.REDIS_STATUS, _json.dumps({"state": "running", "done": 0, "total": 0, "at": now.isoformat()}))
    finally:
        await r.aclose()
    detach(et.run())
    return {"started": True}


@router.get("/duel")
async def get_duel(start: Optional[date] = None, end: Optional[date] = None,
                   current_user: User = Depends(get_current_active_user),
                   db: AsyncSession = Depends(get_db)) -> Dict[str, Any]:
    """Admin: the system's own buy calls against the S&P 500, to today. Free."""
    if not current_user.is_admin:
        raise HTTPException(status_code=403, detail="Admin only")
    import json as _json
    import redis.asyncio as aioredis
    from app.core.config import settings
    from app.services import duel
    key = f"investment_ai:duel:v6:{datetime.now(timezone.utc):%Y-%m-%d}:{start}:{end}"
    r = aioredis.from_url(settings.REDIS_URL)
    try:
        raw = await r.get(key)
        if raw:
            return _json.loads(raw)
        try:
            out = await duel.run(db, start, end)
        except duel.NoPrices as exc:
            # Not stored: the next try may well succeed.
            raise HTTPException(status_code=503, detail=f"no prices: {exc}")
        await r.set(key, _json.dumps(out), ex=6 * 3600)
        return out
    finally:
        await r.aclose()
