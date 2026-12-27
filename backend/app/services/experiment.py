"""The quiet experiment: can the analysis tell stocks apart?

Each week stocks are drawn at random and analysed exactly as a published one
would be, but nothing is saved to the feed and nobody is told. If the analysis
knows something, the stocks it scores high do better afterwards than those it
scores low, drawn in the same week the same way. The rest of the draw is the
control group, so no choice of ours can tilt the comparison.

The criteria below were fixed before the first draw. Changing the instructions
or the rules while it runs would make the weeks incomparable, so each pick
records the version that judged it.
"""
from __future__ import annotations

import hashlib
import random
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

import numpy as np
import structlog

from app.services.quality_tests import Series, _load, _utc, summary

logger = structlog.get_logger()

WEEKS, PER_WEEK = 12, 20
MAIN, LATER = 30, 60           # calendar days
COST_PCT = 0.6                 # in and out
WANTED_PCT = 1.0               # a month, after costs: less is not worth acting on
MIN_POSITIVE = 10


def version() -> str:
    """Changes when anything that shapes a verdict does."""
    import inspect
    from app.agents import evidence
    from app.agents.data_fetcher import agent as fetcher
    from app.agents.fundamental import agent as analyst
    from app.agents.macro import agent as economy
    from app.agents.news import agent as news
    from app.agents.senior import agent as committee
    from app.core.config import settings
    from app.services import peers
    from app.services.market_data import news_service
    text = "".join(inspect.getsource(m) for m in (evidence, peers, news_service, fetcher, news, economy, analyst, committee)) + settings.CLAUDE_MODEL
    return hashlib.sha256(text.encode()).hexdigest()[:12]


async def active(db):
    """The experiment still drawing, or None."""
    from sqlalchemy import select
    from app.db.models.experiment import Experiment
    e = (await db.execute(select(Experiment).where(Experiment.stopped_at.is_(None))
                          .order_by(Experiment.id.desc()).limit(1))).scalar_one_or_none()
    return e if e is not None and week_of(e) < e.weeks else None


def first_day(now: datetime) -> datetime:
    """The draw runs Monday to Wednesday. Started later in the week, the
    experiment begins on the next Monday, so that no week is lost."""
    return now if now.weekday() <= 1 else (now + timedelta(days=7 - now.weekday())).replace(hour=0, minute=0)


def week_of(e, now: Optional[datetime] = None) -> int:
    """0 for the week it began, by calendar weeks starting on Monday."""
    def monday(d: datetime) -> date:
        return d.date() - timedelta(days=d.weekday())
    return (monday(now or datetime.now(timezone.utc)) - monday(_utc(e.started_at))).days // 7


async def analyse(symbol: str, exchange: str) -> Dict[str, Any]:
    """The published analysis without its last step: nothing is stored in the
    feed and nobody is notified."""
    from app.agents.workflow import (
        node_enrich_data, node_fetch_data, node_fundamental_analysis, node_senior_review)
    state: Dict[str, Any] = {"asset_symbol": symbol, "exchange": exchange, "language": "en"}
    for step in (node_fetch_data, node_enrich_data, node_fundamental_analysis, node_senior_review):
        state = await step(state)
        if state.get("data_fetcher_error"):
            break
    return state


async def run_week() -> int:
    """Analyse what this week still lacks. Returns how many were paid for."""
    from sqlalchemy import select
    from app.core.database import AsyncSessionLocal
    from app.db.models.asset import Asset
    from app.db.models.experiment import ExperimentPick
    from app.workers.cost_guard import is_engine_down_result, record_analysis_cost

    async with AsyncSessionLocal() as db:
        e = await active(db)
        if e is None:
            return 0
        week = week_of(e)
        if week < 0:
            return 0  # begins on Monday
        picks = (await db.execute(select(ExperimentPick.symbol, ExperimentPick.week, ExperimentPick.analysed)
                                  .where(ExperimentPick.experiment_id == e.id))).all()
        stocks = {s: x.value for s, x in (await db.execute(select(Asset.symbol, Asset.exchange).where(
            Asset.in_universe == True))).all() if not s.endswith(".TA")}  # noqa: E712
    drawn = {p.symbol for p in picks}
    need = e.per_week - sum(1 for p in picks if p.week == week and p.analysed)
    # Repeatable: a run cut short draws on from where it stopped.
    order = sorted(set(stocks) - drawn)
    random.Random(f"{e.id}:{week}:{len(drawn)}").shuffle(order)

    paid = failures = 0
    for symbol in order[:need * 5]:
        if need <= 0:
            break
        async with AsyncSessionLocal() as db:  # stopped meanwhile?
            if await active(db) is None:
                break
        state = await analyse(symbol, stocks[symbol])
        if state.get("data_fetcher_error") not in (None, "insufficient_fundamentals"):
            failures += 1          # the price feed, not the stock
        elif is_engine_down_result(state) or (not state.get("data_fetcher_error") and state.get("senior_error")):
            failures += 1
        else:
            failures = 0
            # Excluded by a fixed rule: no AI judged it, and nothing was paid.
            ruled_out = bool((state.get("fundamental_analysis") or {}).get("auto_disqualified")) and not any(
                state.get(k) for k in ("news_analysis", "macro_analysis"))
            ok = not state.get("data_fetcher_error") and not ruled_out
            senior, analyst = state.get("senior_decision") or {}, state.get("fundamental_analysis") or {}
            raw = state.get("data_fetcher_output") or {}
            async with AsyncSessionLocal() as db:
                db.add(ExperimentPick(
                    experiment_id=e.id, week=week, symbol=symbol, analysed=ok, version=version(),
                    analysed_at=datetime.now(timezone.utc),
                    score=float(senior.get("decision_confidence") or 0) if ok else None,
                    positive=bool(ok and senior.get("approved") and "BUY" in (senior.get("final_recommendation") or "")),
                    detail={"price": raw.get("price"), "completeness": raw.get("completeness"),
                            "analyst_score": analyst.get("confidence_score"), "profile": analyst.get("entry_profile"),
                            "analyst_view": analyst.get("recommendation_type"), "committee_view": senior.get("own_view"),
                            "score_parts": senior.get("confidence_breakdown"), "supported": analyst.get("supported_value"),
                            "excluded": analyst.get("hard_exclusions_triggered"),
                            "target": senior.get("final_target_price"), "stop": senior.get("final_stop_loss"),
                            "why": senior.get("approval_reasoning") or senior.get("rejection_reasoning")}))
                await db.commit()
            if ok:
                await record_analysis_cost()
                need -= 1
                paid += 1
        if failures >= 3:
            from app.services.notifications.telegram_service import get_telegram_service
            await get_telegram_service().send_admin_alert(
                "⚠️ <b>הניסוי השקט נעצר להיום</b>\nשלושה ניתוחים ברצף נכשלו (מנוע ה־AI או נתוני המחיר). "
                "הוא ינסה שוב מחר.")
            break
    logger.info("[experiment] week done", week=week, paid=paid, missing=need)
    return paid


# ── reading it ───────────────────────────────────────────────────────────────

def outcome(s: Series, analysed_at: datetime, days: int, today: date) -> Optional[float]:
    """From the first open after the analysis to the close `days` later. A
    stock that left the market keeps its last price."""
    # Before 09:30 New York the same day's open is still ahead.
    first = analysed_at.date() if (analysed_at.hour, analysed_at.minute) < (13, 30) else analysed_at.date() + timedelta(days=1)
    i = int(np.searchsorted(s.dates, first.isoformat()))
    if i >= len(s.dates) or not s.o[i]:
        return None
    due = date.fromisoformat(str(s.dates[i])) + timedelta(days=days)
    if due >= today:
        return None
    j = int(np.searchsorted(s.dates, due.isoformat(), side="right")) - 1
    return float(s.c[j] / s.o[i] - 1) * 100


def _ranks(x: np.ndarray) -> np.ndarray:
    return np.array([(x < v).sum() + ((x == v).sum() - 1) / 2 for v in x], dtype=float)


def judge(picks: List[Dict[str, Any]]) -> Dict[str, Any]:
    """`picks`: week, score, positive, x. Every comparison is inside a week."""
    weeks: Dict[int, List[dict]] = {}
    for p in picks:
        if p["x"] is not None:
            weeks.setdefault(p["week"], []).append(p)
    spread, link, labels, pos, rest = [], [], [], [], []
    for w, g in sorted(weeks.items()):
        if len(g) < 9:
            continue
        x, s = np.array([p["x"] for p in g]), _ranks(np.array([p["score"] for p in g]))
        x = x - x.mean()
        order = np.argsort(s, kind="stable")
        third = len(g) // 3
        spread.append(float(x[order[-third:]].mean() - x[order[:third]].mean()))
        if s.std() > 0:
            link.append(float(np.corrcoef(s, _ranks(x))[0, 1]))
        labels.append(str(w))
        for p, v in zip(g, x):
            (pos if p["positive"] else rest).append(float(v))
    out = {"weeks": len(labels), "stocks": len(pos) + len(rest), "spread": summary(spread, labels),
           "link": round(float(np.mean(link)), 2) if link else None,
           "positive": len(pos), "positive_vs_rest": round(float(np.mean(pos) - np.mean(rest)), 2) if pos and rest else None}
    out["spread"].pop("beat_pct", None)
    lo, hi = out["spread"]["low"], out["spread"]["high"]
    if len(labels) < WEEKS or lo is None:
        out["verdict"] = "waiting"
    elif lo > COST_PCT and (len(pos) < MIN_POSITIVE or out["positive_vs_rest"] >= WANTED_PCT + COST_PCT):
        out["verdict"] = "works"
    elif hi < WANTED_PCT + COST_PCT:
        out["verdict"] = "no_edge"
    else:
        out["verdict"] = "unclear"
    return out


async def report(db) -> Dict[str, Any]:
    from sqlalchemy import select
    from app.core.config import settings
    from app.db.models.experiment import Experiment, ExperimentPick
    each = settings.EST_COST_PER_FULL_ANALYSIS_USD
    out: Dict[str, Any] = {"plan": {"weeks": WEEKS, "per_week": PER_WEEK, "cost_usd": round(WEEKS * PER_WEEK * each),
                                    "cost_week_usd": round(PER_WEEK * each, 1), "wanted_pct": WANTED_PCT,
                                    "cost_pct": COST_PCT}, "experiment": None}
    e = (await db.execute(select(Experiment).order_by(Experiment.id.desc()).limit(1))).scalar_one_or_none()
    if e is None:
        return out
    rows = (await db.execute(select(ExperimentPick).where(ExperimentPick.experiment_id == e.id)
                             .order_by(ExperimentPick.id))).scalars().all()
    done = [p for p in rows if p.analysed]
    out["experiment"] = {"started_at": _utc(e.started_at).isoformat(), "stopped": e.stopped_at is not None,
                         "week": max(0, min(week_of(e) + 1, e.weeks)), "weeks": e.weeks, "running": (await active(db)) is not None,
                         "analysed": len(done), "skipped": len(rows) - len(done), "planned": e.weeks * e.per_week,
                         "positive": sum(p.positive for p in done), "spent_usd": round(len(done) * each, 1),
                         "versions": len({p.version for p in done})}
    if done:
        span = (datetime.now(timezone.utc) - _utc(e.started_at)).days + 10
        series = await _load(sorted({p.symbol for p in done}), span)
        today = datetime.now(timezone.utc).date()
        for days in (MAIN, LATER):
            out[f"day{days}"] = judge([{"week": p.week, "score": p.score or 0, "positive": p.positive,
                                        "x": outcome(series[p.symbol], _utc(p.analysed_at), days, today)
                                        if p.symbol in series else None} for p in done])
    return out
