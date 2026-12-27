"""
Recommendations API routes - the "Inbox" that users see after login
GET /recommendations, GET /recommendations/{id}, POST /recommendations/{id}/acknowledge
GET /inbox (notification inbox with full AI details)
"""
import asyncio
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional
import structlog
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, desc, and_

from app.core.database import get_db
from app.core.security import get_current_active_user
from app.core.entitlements import entitlements_for
from app.core.languages import SOURCE_LANGUAGE, normalize
from app.core.background import detach
from app.services.share_classes.service import siblings_for, siblings_for_many
from app.services.translation.service import (
    cached_translations,
    translate_texts,
    warm_translations,
)
from app.db.models.user import User
from app.db.models.recommendation import Recommendation, RecommendationStatus, RecommendationType
from app.db.models.notification import Notification, NotificationType
from app.db.models.asset import Asset, RiskLevel
from app.db.models.watchlist import Watchlist
from app.db.models.recommendation import is_archived

logger = structlog.get_logger(__name__)
router = APIRouter(prefix="/recommendations", tags=["Recommendations"])


class RecommendationResponse(BaseModel):
    id: int
    symbol: str
    recommendation_type: RecommendationType
    status: RecommendationStatus
    confidence_score: float
    target_price: Optional[float]
    stop_loss: Optional[float]
    current_price_at_recommendation: Optional[float]
    fundamental_analysis: Optional[Dict[str, Any]]
    fundamental_notes: Optional[str]
    sentiment_data: Optional[Dict[str, Any]]
    senior_review_notes: Optional[str]
    senior_notes: Optional[str]
    technical_analysis: Optional[Dict[str, Any]]
    risk_factors: Optional[List]
    expected_return_pct: Optional[float]
    trigger_type: Optional[str] = None
    trigger_details: Optional[str] = None
    asset_name: Optional[str]
    sector: Optional[str]
    risk_level: Optional[str] = None
    beta: Optional[float] = None
    #: Valuation and balance-sheet ratios as the data fetch measured them,
    #: already in display units (P/E 22.3, D/E 27.6 meaning %, ROA 18.0
    #: meaning %). Replaces reading them out of the committee's prose.
    measured_ratios: Dict[str, float] = {}
    #: True when the written reasoning was withheld for this account's tier,
    #: so the app can show an upgrade panel instead of an empty section — an
    #: empty section reads as "the analysis failed", which is worse than a
    #: paywall and generates support mail.
    reasoning_locked: bool = False
    #: Other listings of the same company that are the same investment —
    #: Alphabet's GOOG beside GOOGL. Empty whenever anything is uncertain,
    #: because saying nothing is always safe and a wrong entry would tell a
    #: reader that two different businesses are interchangeable.
    sibling_listings: List[Dict[str, Any]] = []
    #: The freshest price the system holds, refreshed by the scans rather than
    #: frozen at approval like current_price_at_recommendation.
    #:
    #: The card needs both. The frozen one is what the target and stop were
    #: set against; this one is what a reader buying today would pay, and it
    #: is the only price that may be compared against a sibling listing's or
    #: used to size the risk someone is actually taking on.
    current_price: Optional[float] = None
    #: "STOP" once the stop loss was broken at a close, "TARGET" once the
    #: target was reached; None otherwise. Set by the daily level check, which
    #: also alerts holders and watchers.
    level_hit: Optional[str] = None
    #: When the level was reached, and at what close — so the card can say
    #: "target reached on 12/11 at $310" rather than imply it is there now.
    level_hit_at: Optional[str] = None
    #: Older than ARCHIVE_AFTER_DAYS: shown as an archive, without target,
    #: stop or buy badge, until a new analysis replaces it.
    archived: bool = False
    level_hit_price: Optional[float] = None
    #: How recommendations at this confidence level have done, once enough of
    #: them have been measured: {"band", "measured", "win_rate_pct"}.
    #: win_rate_pct is None until MIN_TRACK_RECORD calls in the band have a
    #: 30-day outcome — the card then says "being measured" rather than
    #: quoting a rate built on a handful of calls.
    confidence_track_record: Optional[Dict[str, Any]] = None
    created_at: datetime
    approved_at: Optional[datetime]
    presented_at: Optional[datetime]

    class Config:
        from_attributes = True


class NotificationInboxResponse(BaseModel):
    id: int
    recommendation_id: Optional[int]
    notification_type: NotificationType
    title: Optional[str]
    external_message: str
    internal_detail: Optional[Dict[str, Any]]
    is_read: bool
    sent_at: datetime
    read_at: Optional[datetime]
    # State of the recommendation this message was about, resolved now rather
    # than when it was sent. A message outlives the recommendation it announced,
    # so without this a BUY alert stays on screen pointing at a stock that has
    # since left the feed — and the reader searches for it and finds nothing.
    recommendation_live: Optional[bool] = None
    recommendation_current_type: Optional[str] = None
    #: No longer the state of things: a day old, or the stock's technical
    #: reading has changed since. `signal_now` is that reading, when it differs.
    outdated: bool = False
    signal_now: Optional[str] = None

    class Config:
        from_attributes = True


def _signal_side(signal: Optional[str]) -> str:
    s = (signal or "").upper()
    return "BUY" if "BUY" in s else "SELL" if "SELL" in s else "WAIT"


async def _signals_now(symbols: set) -> Dict[str, str]:
    """Each stock's confirmed technical reading; {} if it cannot be read."""
    if not symbols:
        return {}
    import redis.asyncio as aioredis
    from app.core.config import settings
    names = sorted(symbols)
    r = aioredis.from_url(settings.REDIS_URL)
    try:
        found = await r.mget([f"investment_ai:ta_last_signal:{s}" for s in names])
        return {s: v.decode() if isinstance(v, bytes) else v for s, v in zip(names, found) if v}
    except Exception:
        return {}
    finally:
        await r.aclose()


def _mark_age(item: NotificationInboxResponse, signals: Dict[str, str], now: datetime) -> None:
    if item.notification_type == NotificationType.SYSTEM:
        return
    sent = item.sent_at if item.sent_at.tzinfo else item.sent_at.replace(tzinfo=timezone.utc)
    item.outdated = now - sent > timedelta(days=1)
    d = item.internal_detail if isinstance(item.internal_detail, dict) else {}
    told = d.get("ta_signal") or (d.get("signal") if d.get("trigger") in ("TA_SCAN", "FOLLOW_ENTRY_CHECK") else None)
    current = signals.get(d.get("symbol") or "")
    if told and current and _signal_side(told) != _signal_side(current):
        item.outdated, item.signal_now = True, current


def _beta_of(rec: Recommendation, asset: Optional[Asset]) -> Optional[float]:
    """Beta for display: this analysis's own reading, falling back to the
    asset's stored one. Returns None rather than a guess when neither exists —
    a missing volatility figure must not read as a low one."""
    raw = rec.data_fetcher_raw or {}
    value = raw.get("beta")
    if value is None and asset is not None:
        value = asset.beta
    try:
        value = float(value)
    except (TypeError, ValueError):
        return None
    return value if 0 < value < 10 else None


#: (response key, data-fetch field, multiplier to display units, sane range).
#: Yahoo's convention: ROE/ROA/growth are fractions, D/E is already percent.
_RATIO_FIELDS = [
    ("pe", "pe_ratio", 1, (0, 1000)),
    ("pb", "price_to_book", 1, (0, 200)),
    ("debt_to_equity_pct", "debt_to_equity", 1, (0, 2000)),
    ("current_ratio", "current_ratio", 1, (0, 50)),
    ("roe_pct", "roe", 100, (-500, 500)),
    ("roa_pct", "roa", 100, (-200, 200)),
    ("revenue_growth_pct", "revenue_growth", 100, (-100, 1000)),
]


def _measured_ratios(rec: Recommendation) -> Dict[str, float]:
    """The ratios this analysis actually fetched, in display units.

    The research page used to pattern-match them out of the committee's
    prose, and prose puts numbers next to the wrong labels: META's card
    showed a Debt/Equity of 27.6% that was the revenue growth figure from
    the same sentence. These come from the data fetch, so they are what the
    committee was looking at. Anything missing or outside a sane range is
    left out rather than shown.
    """
    raw = rec.data_fetcher_raw or {}
    out: Dict[str, float] = {}
    for key, field, mult, (lo, hi) in _RATIO_FIELDS:
        try:
            v = float(raw.get(field)) * mult
        except (TypeError, ValueError):
            continue
        if v != 0 and lo < v < hi:
            out[key] = round(v, 2)
    return out


async def _followed_symbols(db: AsyncSession, user: User) -> set:
    """Symbols this user follows — the exemption from the reasoning paywall.

    The free tier promises real alerts on a couple of stocks; an alert whose
    explanation is locked is worse than no alert, so anything followed stays
    fully readable.
    """
    rows = await db.execute(
        select(Watchlist.symbol).where(Watchlist.user_id == user.id)
    )
    return {r[0] for r in rows.all()}


def _lock_reasoning(rec: Recommendation, locked: bool) -> dict:
    """The reasoning fields, blanked when the tier withholds them.

    One helper so the list and the detail endpoint cannot drift apart —
    a paywall that holds on one route and leaks on the other is not a paywall.
    """
    if not locked:
        return dict(
            fundamental_analysis=rec.fundamental_analysis,
            fundamental_notes=rec.fundamental_notes,
            sentiment_data=rec.sentiment_data,
            senior_review_notes=rec.senior_review_notes,
            senior_notes=rec.senior_notes,
        )
    return dict(
        fundamental_analysis=None, fundamental_notes=None, sentiment_data=None,
        senior_review_notes=None, senior_notes=None,
    )


# Every free-text field inside fundamental_analysis, by path.
#
# An allowlist rather than "translate every string": the same object holds
# enum values (UNDERVALUED, MEDIUM_TERM, HIGH) that must survive untouched,
# and a generic walker would translate those into prose and break the badges
# that render them.
#
# The first version listed only thesis and analyst_notes, which is why a
# French reader saw the summary in French and everything below it still in
# Hebrew.
_FA_TEXT_PATHS = [
    "thesis",
    "bull_case",
    "bear_case",
    "analyst_notes",
    "sector_comparison",
    "sentiment_cross_check",
    "moat_evidence",
    "key_metrics_summary.pe_assessment",
    "key_metrics_summary.growth_quality",
    "key_metrics_summary.balance_sheet_strength",
    "key_metrics_summary.cash_flow_quality",
    "key_metrics_summary.sentiment_alignment",
    "catalyst_validation.primary_catalyst",
    "catalyst_validation.quantified_impact",
    "scenario_analysis.bull.trigger",
    "scenario_analysis.base.trigger",
    "scenario_analysis.bear.trigger",
]

#: Lists of plain strings.
_FA_LIST_PATHS = ["risk_factors", "catalysts", "short_catalysts"]

#: Lists of objects, and which of their keys carry prose.
_FA_OBJECT_LISTS = [("thesis_breakers", ("risk", "description"))]


def _dig(obj, path: str):
    for part in path.split("."):
        if not isinstance(obj, dict):
            return None
        obj = obj.get(part)
    return obj


def _plant(obj: dict, path: str, value) -> None:
    parts = path.split(".")
    for part in parts[:-1]:
        nxt = obj.get(part)
        if not isinstance(nxt, dict):
            return
        obj = nxt
    obj[parts[-1]] = value


def _collect_fa_texts(fa: dict) -> dict:
    """Flatten every translatable string in the analysis to a flat dict."""
    out: dict = {}
    if not isinstance(fa, dict):
        return out
    for path in _FA_TEXT_PATHS:
        value = _dig(fa, path)
        if isinstance(value, str) and value.strip():
            out[f"fa:{path}"] = value
    for path in _FA_LIST_PATHS:
        items = fa.get(path)
        if isinstance(items, list):
            for i, item in enumerate(items):
                if isinstance(item, str) and item.strip():
                    out[f"fa[]:{path}:{i}"] = item
    for path, keys in _FA_OBJECT_LISTS:
        items = fa.get(path)
        if isinstance(items, list):
            for i, item in enumerate(items):
                if not isinstance(item, dict):
                    continue
                for key in keys:
                    value = item.get(key)
                    if isinstance(value, str) and value.strip():
                        out[f"fa{{}}:{path}:{i}:{key}"] = value
    return out


def _rebuild_fa(fa: dict, localized: dict) -> dict:
    """A copy of the analysis with every translated string put back."""
    import copy

    if not isinstance(fa, dict):
        return fa
    out = copy.deepcopy(fa)
    for key, value in localized.items():
        if not value:
            continue
        if key.startswith("fa:"):
            _plant(out, key[3:], value)
        elif key.startswith("fa[]:"):
            _, path, idx = key.split(":", 2)
            items = out.get(path)
            if isinstance(items, list) and int(idx) < len(items):
                items[int(idx)] = value
        elif key.startswith("fa{}:"):
            _, path, idx, field = key.split(":", 3)
            items = out.get(path)
            if isinstance(items, list) and int(idx) < len(items):
                if isinstance(items[int(idx)], dict):
                    items[int(idx)][field] = value
    return out


def _needs_translation(text: Optional[str], target: str) -> bool:
    """Whether a stored text is in a language other than the reader's."""
    from app.services.translation.service import detect_source_language

    if not text or not text.strip():
        return False
    detected = detect_source_language(text)
    if detected is None:
        return target != SOURCE_LANGUAGE   # Latin script: assumed English
    return detected != target


async def _localize(rec: Recommendation, user: User, db: AsyncSession) -> dict:
    """The recommendation's free text in the reader's language.

    Analyses are written once and shared by every account, so the reader's
    language is applied here rather than at generation. Everything is cached
    by content, so this costs one translation per distinct text per language
    no matter how many people read it.

    Returns the ORIGINAL text for anything that could not be translated. A
    reader seeing English on a Hebrew screen has an annoyance; a reader
    seeing a blank analysis has been told nothing.
    """
    target = normalize(getattr(user, "preferred_language", None))

    fa = rec.fundamental_analysis if isinstance(rec.fundamental_analysis, dict) else {}
    fields = {
        "fundamental_notes": rec.fundamental_notes,
        "senior_review_notes": rec.senior_review_notes,
        "senior_notes": rec.senior_notes,
        **_collect_fa_texts(fa),
    }
    if not any(fields.values()):
        return {}

    # The company is named to the translator so a name transliterated into
    # Hebrew is restored rather than re-spelled phonetically — "פיזרב" has to
    # come back as Fiserv, not "Pizerb".
    #
    # It must be the NAME, looked up from the asset. Recommendation carries no
    # asset_name column, so the first version fell through to rec.symbol and
    # instructed the translator to "write exactly AA" — which it did,
    # replacing Alcoa with its ticker throughout the text.
    company = (await db.execute(
        select(Asset.name).where(Asset.symbol == rec.symbol)
    )).scalar_one_or_none()

    # Anything already cached comes back instantly; this only ever waits on a
    # first read of this analysis in this language.
    cached = await cached_translations(
        fields, target, db, company=company, symbol=rec.symbol
    )
    missing = {k: v for k, v in fields.items() if v and cached.get(k) == v}
    if not missing:
        return cached

    # A time budget, not an unbounded wait. A long analysis is a dozen model
    # calls, and the client gives up after 30 seconds — returning the source
    # text late is useless, returning it on time is merely untranslated. On
    # timeout the rest is filled behind the request and the next view has it.
    try:
        fresh = await asyncio.wait_for(
            translate_texts(missing, target, db, company=company, symbol=rec.symbol),
            timeout=20,
        )
        cached.update({k: v for k, v in fresh.items() if v})
    except asyncio.TimeoutError:
        logger.info(
            "Translation exceeded its budget — serving source text",
            symbol=rec.symbol, language=target,
        )
        detach(warm_translations(
            [{"texts": missing, "company": company, "symbol": rec.symbol}], target
        ))
    return cached


def _apply_localized(payload: dict, rec: Recommendation, localized: dict) -> dict:
    """Overlay translated text onto a response payload.

    Only prose is replaced. Numbers, enums, prices and symbols never reach
    the translator at all — they are not language.
    """
    if not localized:
        return payload
    for key in ("fundamental_notes", "senior_review_notes", "senior_notes"):
        if localized.get(key) and payload.get(key) is not None:
            payload[key] = localized[key]

    fa = payload.get("fundamental_analysis")
    if isinstance(fa, dict):
        payload["fundamental_analysis"] = _rebuild_fa(fa, localized)
    return payload


#: The committee was given a scoring method for its confidence on this date
#: (senior/agent.py, CONFIDENCE_RUBRIC). Confidence before it was a free-form
#: number, so calls from before it are neither measured nor quoted: their
#: "70%" and a rubric "70%" are not the same claim.
RUBRIC_SINCE = datetime(2026, 10, 12, tzinfo=timezone.utc)
#: Calls with an outcome needed in a band before its success rate is shown.
MIN_TRACK_RECORD = 30


def _confidence_band(conf: float) -> str:
    return "80+" if conf >= 80 else "70-79" if conf >= 70 else "60-69" if conf >= 60 else "<60"


async def _track_records(db: AsyncSession) -> Dict[str, Dict[str, int]]:
    """band -> {"measured", "wins"} over rubric-era BUY/SELL calls whose
    30-day outcome is known. Each stock once per 30 days, like the results
    page: repeats would fill a band's 30 calls with a handful of stocks."""
    from app.services.performance_service import scored_calls

    rows = [(c.confidence_score, c.outcome_result) for c in await scored_calls(db)
            if (c.created_at if c.created_at.tzinfo else c.created_at.replace(tzinfo=timezone.utc)) >= RUBRIC_SINCE]
    out: Dict[str, Dict[str, int]] = {}
    for conf, result in rows:
        b = out.setdefault(_confidence_band(conf or 0), {"measured": 0, "wins": 0})
        b["measured"] += 1
        b["wins"] += 1 if result == "WIN" else 0
    return out


def _track_record_for(rec, records: Dict[str, Dict[str, int]]) -> Dict[str, Any]:
    created = rec.created_at if rec.created_at.tzinfo else rec.created_at.replace(tzinfo=timezone.utc)
    band = _confidence_band(rec.confidence_score or 0)
    if created < RUBRIC_SINCE:
        return {"band": band, "measured": 0, "win_rate_pct": None, "legacy": True}
    stats = records.get(band, {"measured": 0, "wins": 0})
    n = stats["measured"]
    return {
        "band": band,
        "measured": n,
        "win_rate_pct": round(stats["wins"] / n * 100, 0) if n >= MIN_TRACK_RECORD else None,
    }


async def _levels_hit(rec_ids: List[int]) -> Dict[int, str]:
    """rec id -> "STOP" | "TARGET" for recommendations whose level was reached.
    A broken stop wins over a reached target. Empty on any Redis failure: the
    card then simply shows no badge."""
    if not rec_ids:
        return {}
    from app.core.config import settings
    from app.workers.in_process_scheduler import LEVEL_HIT_PREFIX
    import redis.asyncio as aioredis

    r = aioredis.from_url(settings.REDIS_URL)
    try:
        keys = [f"{LEVEL_HIT_PREFIX}{i}:{k}" for i in rec_ids for k in ("STOP", "TARGET")]
        values = await r.mget(keys)
    except Exception:
        return {}
    finally:
        await r.aclose()
    out: Dict[int, str] = {}
    for i, rid in enumerate(rec_ids):
        stop, target = values[2 * i], values[2 * i + 1]
        if stop:
            out[rid] = "STOP"
        elif target:
            out[rid] = "TARGET"
        raw = stop or target
        if raw:
            try:
                import json as _json
                info = _json.loads(raw)
                _LEVEL_DETAIL[rid] = (info.get("at"), info.get("price"))
            except (ValueError, TypeError):
                pass
    return out


#: rec id -> (when, close) of the level hit, filled by _levels_hit for the
#: response builders on the same request.
_LEVEL_DETAIL: Dict[int, tuple] = {}


@router.get("/", response_model=List[RecommendationResponse])
async def get_recommendations(
    status_filter: Optional[str] = None,
    # 20 was low enough that a live recommendation could sit outside the feed
    # entirely: an alert would arrive, the client would go looking for the
    # stock, and it was not there.
    limit: int = 200,
    offset: int = 0,
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Get approved recommendations.
    After login, users see full AI analysis details.
    """
    query = select(Recommendation).where(
        Recommendation.status.in_([
            RecommendationStatus.APPROVED,
            RecommendationStatus.PRESENTED_TO_USER,
            # ACTIONED = the user recorded a trade on it — they HOLD the stock,
            # so its analysis must stay reachable in the feed.
            RecommendationStatus.ACTIONED,
        ])
    )

    if status_filter:
        try:
            status_enum = RecommendationStatus(status_filter.upper())
            query = select(Recommendation).where(Recommendation.status == status_enum)
        except ValueError:
            pass

    # User-selected content preferences (self-service display filters the user
    # controls in Settings — NOT personalized advice): hide short-side signals
    # and/or high-volatility stocks unless the user opted in to see them.
    #
    # These MUST be applied before the limit. Filtering the page after slicing
    # it meant a hidden row was never replaced by the next eligible one: ask
    # for 20, hide 5, get 15 — and the five that should have taken their place
    # were simply never fetched.
    _short_types = (RecommendationType.SELL, RecommendationType.STRONG_SELL)
    _volatile_levels = (RiskLevel.HIGH, RiskLevel.VERY_HIGH)

    # The service no longer makes sell calls; the ones it made stay in the
    # track record only.
    query = query.where(Recommendation.recommendation_type.notin_(_short_types))

    if not current_user.allows_volatile:
        volatile_symbols = (
            select(Asset.symbol).where(Asset.risk_level.in_(_volatile_levels))
        ).scalar_subquery()
        query = query.where(Recommendation.symbol.notin_(volatile_symbols))

    # Tier cap. A free account sees the highest-conviction few rather than the
    # most recent few: "newest" would hand someone their five slots at random
    # depending on when they happened to open the app, and the point of the
    # free tier is that it demonstrates the product working.
    #
    # Enforced here, in the query, not by trimming the response — and never by
    # the client, which is software the user controls.
    ent = entitlements_for(current_user)
    if ent.recommendation_limit is not None:
        query = query.order_by(
            desc(Recommendation.confidence_score), desc(Recommendation.created_at)
        ).limit(500)
    else:
        query = query.order_by(desc(Recommendation.created_at)).offset(offset).limit(limit)
    result = await db.execute(query)
    recommendations = result.scalars().all()

    if ent.recommendation_limit is not None:
        # The free slots go to recommendations still in force. Ranked by
        # confidence alone, a stock whose stop had broken, or that had already
        # reached its target, could take one of the five — and a new reader's
        # first screen showed red "stop broken" cards. Those are still shown,
        # after the ones in force, only if there are not enough to fill the
        # slots. Level hits live in Redis, so this cannot be done in SQL.
        hits = await _levels_hit([r.id for r in recommendations])
        prices = {s_: p for s_, p in (await db.execute(
            select(Asset.symbol, Asset.last_price).where(
                Asset.symbol.in_({r.symbol for r in recommendations}))
        )).all() if p}
        _long = (RecommendationType.BUY, RecommendationType.STRONG_BUY)

        from app.db.models.recommendation import is_archived as _is_archived

        def _in_force(r) -> bool:
            if hits.get(r.id) or _is_archived(r):
                return False
            px = prices.get(r.symbol)
            if px and r.target_price:
                if r.recommendation_type in _long and px >= r.target_price:
                    return False
                if r.recommendation_type in _short_types and px <= r.target_price:
                    return False
            return True

        good = [r for r in recommendations if _in_force(r)]
        rest = [r for r in recommendations if not _in_force(r)]
        recommendations = (good + rest)[: ent.recommendation_limit]

    # Enrich with asset data
    symbols = [r.symbol for r in recommendations]
    assets_result = await db.execute(select(Asset).where(Asset.symbol.in_(symbols)))
    assets = {a.symbol: a for a in assets_result.scalars().all()}

    followed = set() if ent.full_research else await _followed_symbols(db, current_user)

    # The card shows senior_notes as its one-line summary. Translating only
    # the detail page left the feed — the screen a reader spends most of
    # their time on — in whatever language the analysis was written in.
    #
    # Served from cache ONLY. The first version awaited a translation per row
    # inside the loop: up to a hundred sequential model calls on a request
    # the client gives up on after 30 seconds, so the feed came back empty.
    # Even in parallel it would be wrong — a user request must not wait on N
    # model calls. Misses are filled behind the request instead, so the first
    # view of the feed in a new language shows source text and every view
    # after it is translated and instant.
    target_lang = normalize(getattr(current_user, "preferred_language", None))
    card_localized: Dict[int, str] = {}
    if recommendations:
        names = {
            sym: nm
            for sym, nm in (
                await db.execute(
                    select(Asset.symbol, Asset.name).where(
                        Asset.symbol.in_([r.symbol for r in recommendations])
                    )
                )
            ).all()
        }
        warm_jobs = []
        for rec in recommendations:
            if not rec.senior_notes:
                continue
            out = await cached_translations(
                {"summary": rec.senior_notes},
                target_lang,
                db,
                company=names.get(rec.symbol),
                symbol=rec.symbol,
            )
            summary = out.get("summary")
            if summary and summary != rec.senior_notes:
                card_localized[rec.id] = summary
            # Queue it whenever the text is not already in the reader's
            # language — the same test cached_translations applies. This was
            # "the reader is not reading English", which assumed every stored
            # analysis was English. The older ones are Hebrew, so an English
            # reader's feed showed Hebrew summaries that were never queued
            # for translation and therefore never translated.
            elif _needs_translation(rec.senior_notes, target_lang):
                warm_jobs.append({
                    "texts": {"summary": rec.senior_notes},
                    "company": names.get(rec.symbol),
                    "symbol": rec.symbol,
                })
        if warm_jobs:
            # detach(), not create_task: asyncio keeps only a weak reference
            # to a bare task and the collector can drop it mid-run.
            detach(warm_translations(warm_jobs, target_lang))

    siblings_by_symbol = await siblings_for_many(db, list(assets.values()))
    levels = await _levels_hit([r.id for r in recommendations])
    records = await _track_records(db)

    response = []
    for rec in recommendations:
        asset = assets.get(rec.symbol)
        locked = not ent.full_research and rec.symbol not in followed
        response.append(RecommendationResponse(
            id=rec.id,
            symbol=rec.symbol,
            recommendation_type=rec.recommendation_type,
            status=rec.status,
            confidence_score=rec.confidence_score,
            target_price=rec.target_price,
            stop_loss=rec.stop_loss,
            current_price_at_recommendation=rec.current_price_at_recommendation,
            reasoning_locked=locked,
            sibling_listings=siblings_by_symbol.get(rec.symbol, []),
            current_price=asset.last_price if asset else None,
            level_hit=levels.get(rec.id),
            archived=is_archived(rec),
            level_hit_at=(_LEVEL_DETAIL.get(rec.id) or (None, None))[0] if levels.get(rec.id) else None,
            level_hit_price=(_LEVEL_DETAIL.get(rec.id) or (None, None))[1] if levels.get(rec.id) else None,
            confidence_track_record=_track_record_for(rec, records),
            **_apply_localized(
                _lock_reasoning(rec, locked),
                rec,
                {} if locked else {"senior_notes": card_localized.get(rec.id)},
            ),
            technical_analysis=rec.technical_analysis,
            risk_factors=rec.risk_factors,
            expected_return_pct=rec.expected_return_pct,
            trigger_type=rec.trigger_type,
            trigger_details=rec.trigger_details,
            asset_name=asset.name if asset else None,
            risk_level=asset.risk_level.value if asset and asset.risk_level else None,
            # Prefer the beta measured by this analysis over the asset-level
            # one: the card states the volatility that was true when the
            # committee formed its view, not whatever a later scan overwrote.
            beta=_beta_of(rec, asset),
            sector=asset.sector if asset else None,
            created_at=rec.created_at,
            approved_at=rec.approved_at,
            presented_at=rec.presented_at,
        ))

    return response


@router.get("/hidden-count")
async def hidden_by_preferences(
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """How many live recommendations the user's own display settings hide.

    Without this the filters are invisible: a stock is approved, appears in
    the scan log, and is simply absent from the feed with no way to tell that
    a preference — not a fault — removed it.
    """
    from sqlalchemy import func as sqlfunc

    live = [
        RecommendationStatus.APPROVED,
        RecommendationStatus.PRESENTED_TO_USER,
        RecommendationStatus.ACTIONED,
    ]
    _short_types = (RecommendationType.SELL, RecommendationType.STRONG_SELL)
    _volatile_levels = (RiskLevel.HIGH, RiskLevel.VERY_HIGH)

    # Archived ones are not "live": telling a reader that live
    # recommendations are hidden, when all of them are archived, sends them to
    # Settings for nothing.
    from app.db.models.recommendation import archive_cutoff

    current = sqlfunc.coalesce(
        Recommendation.approved_at, Recommendation.created_at) >= archive_cutoff()

    async def _count(condition):
        q = select(sqlfunc.count(Recommendation.id)).where(
            Recommendation.status.in_(live), current, condition
        )
        return (await db.execute(q)).scalar() or 0

    hidden_volatile = 0
    if not current_user.allows_volatile:
        volatile_symbols = (
            select(Asset.symbol).where(Asset.risk_level.in_(_volatile_levels))
        ).scalar_subquery()
        hidden_volatile = await _count(and_(
            Recommendation.symbol.in_(volatile_symbols),
            Recommendation.recommendation_type.notin_(_short_types)))

    # How many the subscription tier withholds, as opposed to the user's own
    # display settings. Kept as a separate number: "you chose to hide these"
    # and "these are behind the paywall" are different messages and must not
    # be merged into one count.
    ent = entitlements_for(current_user)
    locked_by_tier = 0
    if ent.recommendation_limit is not None:
        visible_q = select(sqlfunc.count(Recommendation.id)).where(
            Recommendation.status.in_(live), Recommendation.recommendation_type.notin_(_short_types)
        )
        if not current_user.allows_volatile:
            volatile_symbols = (
                select(Asset.symbol).where(Asset.risk_level.in_(_volatile_levels))
            ).scalar_subquery()
            visible_q = visible_q.where(Recommendation.symbol.notin_(volatile_symbols))
        eligible = (await db.execute(visible_q)).scalar() or 0
        locked_by_tier = max(0, eligible - ent.recommendation_limit)

    return {
        "hidden_total": hidden_volatile,
        "hidden_short": 0,  # read by installed apps
        "hidden_volatile": hidden_volatile,
        "locked_by_tier": locked_by_tier,
        "tier": ent.tier,
        "recommendation_limit": ent.recommendation_limit,
    }


@router.get("/inbox", response_model=List[NotificationInboxResponse])
async def get_inbox(
    unread_only: bool = False,
    notification_type: Optional[str] = None,
    limit: int = 50,
    offset: int = 0,
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """
    The main notification inbox. Authenticated users see full internal details here.
    This is the only place where the full AI analysis is exposed.

    Paged newest-first. Ask for the next page with `offset`; a short page means
    there are no more — an inbox that only ever showed the newest 50 left older
    alerts unreachable after a few weeks away.
    """
    query = select(Notification).where(Notification.user_id == current_user.id)

    if unread_only:
        query = query.where(Notification.is_read == False)

    if notification_type:
        try:
            query = query.where(
                Notification.notification_type == NotificationType(notification_type.upper())
            )
        except ValueError:
            pass  # unknown type — ignore the filter rather than return nothing

    query = query.order_by(desc(Notification.sent_at)).offset(offset).limit(limit)
    result = await db.execute(query)
    notifications = result.scalars().all()

    # Mark recommendations as presented_to_user
    rec_ids = [n.recommendation_id for n in notifications if n.recommendation_id]
    if rec_ids:
        recs_result = await db.execute(
            select(Recommendation).where(
                Recommendation.id.in_(rec_ids),
                Recommendation.status == RecommendationStatus.APPROVED,
            )
        )
        recs = recs_result.scalars().all()
        for rec in recs:
            rec.status = RecommendationStatus.PRESENTED_TO_USER
            if not rec.presented_at:
                rec.presented_at = datetime.utcnow()

    # Resolve each linked recommendation's CURRENT state in one query.
    live_statuses = {
        RecommendationStatus.APPROVED,
        RecommendationStatus.PRESENTED_TO_USER,
        RecommendationStatus.ACTIONED,
    }
    rec_state: Dict[int, Any] = {}
    all_rec_ids = [n.recommendation_id for n in notifications if n.recommendation_id]
    if all_rec_ids:
        state_rows = await db.execute(
            select(Recommendation.id, Recommendation.status, Recommendation.recommendation_type)
            .where(Recommendation.id.in_(all_rec_ids))
        )
        rec_state = {r[0]: (r[1], r[2]) for r in state_rows.all()}

    # Alert titles are composed in Hebrew when the alert fires — one message
    # shared by every recipient — so a reader in English or French saw their
    # inbox in Hebrew. Same approach as the feed: serve what the translation
    # cache already holds, queue the rest behind the request, and the next
    # view is in the reader's language.
    target_lang = normalize(getattr(current_user, "preferred_language", None))
    titles: Dict[int, str] = {}
    warm_jobs = []
    for n in notifications:
        # Composed in the reader's own language already (the morning brief).
        if isinstance(n.internal_detail, dict) and n.internal_detail.get("localized"):
            continue
        if not _needs_translation(n.title, target_lang):
            continue
        symbol = (n.internal_detail or {}).get("symbol") if isinstance(n.internal_detail, dict) else None
        got = (await cached_translations({"title": n.title}, target_lang, db, symbol=symbol)).get("title")
        if got and got != n.title:
            titles[n.id] = got
        else:
            warm_jobs.append({"texts": {"title": n.title}, "symbol": symbol})
    if warm_jobs:
        detach(warm_translations(warm_jobs, target_lang))

    signals = await _signals_now({n.internal_detail["symbol"] for n in notifications
                                  if isinstance(n.internal_detail, dict) and n.internal_detail.get("symbol")})
    now = datetime.now(timezone.utc)
    out = []
    for n in notifications:
        item = NotificationInboxResponse.from_orm(n)
        _mark_age(item, signals, now)
        if n.id in titles:
            item.title = titles[n.id]
        state = rec_state.get(n.recommendation_id) if n.recommendation_id else None
        if state:
            status_val, type_val = state
            item.recommendation_live = status_val in live_statuses
            item.recommendation_current_type = (
                type_val.value if hasattr(type_val, "value") else str(type_val)
            )
        out.append(item)
    return out


@router.get("/unread-count")
async def get_unread_count(
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """Get count of unread notifications."""
    from sqlalchemy import func
    result = await db.execute(
        select(func.count(Notification.id)).where(
            Notification.user_id == current_user.id,
            Notification.is_read == False,
        )
    )
    count = result.scalar_one_or_none() or 0
    return {"unread_count": count}


@router.get("/scan-activity/{rec_id}/reason")
async def get_scan_reason(
    rec_id: int,
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """The committee's reason in the reader's language. Translated when it is
    opened, since the log lists hundreds and few are read; cached after that."""
    row = (await db.execute(
        select(Recommendation.senior_review_notes, Recommendation.senior_notes, Recommendation.symbol, Asset.name)
        .outerjoin(Asset, Asset.id == Recommendation.asset_id).where(Recommendation.id == rec_id))).first()
    if row is None:
        raise HTTPException(status_code=404, detail="Not found")
    text = (row[0] or row[1] or "")[:2000]
    target = normalize(getattr(current_user, "preferred_language", None))
    if _needs_translation(text, target):
        try:
            out = await asyncio.wait_for(
                translate_texts({"reason": text}, target, db, company=row[3], symbol=row[2]), timeout=20)
            text = out.get("reason") or text
        except Exception as exc:
            logger.warning("Reason not translated", symbol=row[2], error=str(exc) or type(exc).__name__)
    return {"reason": text}


@router.get("/scan-activity")
async def get_scan_activity(
    days: int = 7,
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Transparency log: EVERY analysis the pipeline produced in the last N
    days — approved, HOLD, rejected (with the committee's reasoning) and
    superseded — so users can see what was scanned and why nothing new
    appeared in the feed.
    """
    from datetime import datetime, timezone, timedelta

    since = datetime.now(timezone.utc) - timedelta(days=days)

    # The counts must cover the whole window, the listing only what fits on a
    # screen. Both used to come from one query capped at 300 rows, so once the
    # window held more analyses than that the headline totals silently became
    # "the most recent 300" — the tell being that they summed to exactly 300 —
    # and a transparency screen understated exactly what it exists to report.
    ITEM_LIMIT = 300
    all_rows = (await db.execute(
        select(
            Recommendation.id,
            Recommendation.status,
            Recommendation.recommendation_type,
            Recommendation.confidence_score,
            Recommendation.data_fetcher_raw,
        ).where(Recommendation.created_at >= since)
    )).all()

    result = await db.execute(
        select(Recommendation)
        .where(Recommendation.created_at >= since)
        .order_by(desc(Recommendation.created_at))
        .limit(ITEM_LIMIT)
    )
    recs = result.scalars().all()

    LIVE = {
        RecommendationStatus.APPROVED,
        RecommendationStatus.PRESENTED_TO_USER,
        RecommendationStatus.ACTIONED,
    }

    def _bucket(rec_status, rec_type, abort_reason):
        # A run that aborted before the committee decided is not a rejection.
        # It was shown as one — same label, blank confidence, no reasoning —
        # which made a data outage look like a verdict on the stock.
        if abort_reason:
            return "not_analyzed"
        if rec_status == RecommendationStatus.REJECTED:
            return "rejected"
        if rec_status == RecommendationStatus.DISMISSED:
            return "superseded"
        if rec_status in LIVE and rec_type in ("BUY", "STRONG_BUY"):
            return "approved_buy"
        if rec_status in LIVE and rec_type in ("SELL", "STRONG_SELL"):
            return "approved_sell"
        if rec_status in LIVE:
            return "hold"
        return "rejected"

    counts = {"approved_buy": 0, "approved_sell": 0, "hold": 0, "rejected": 0,
              "superseded": 0, "not_analyzed": 0}
    for _id, rec_status, rtype, _conf, raw in all_rows:
        bucket = _bucket(rec_status, rtype.value if rtype else "HOLD",
                         (raw or {}).get("abort_reason"))
        counts[bucket] = counts.get(bucket, 0) + 1

    items = []
    for r in recs:
        rec_type = r.recommendation_type.value if r.recommendation_type else "HOLD"
        abort_reason = (r.data_fetcher_raw or {}).get("abort_reason")
        bucket = _bucket(r.status, rec_type, abort_reason)
        items.append({
            "id": r.id,
            "symbol": r.symbol,
            "recommendation_type": rec_type,
            "status": r.status.value,
            "bucket": bucket,
            "abort_reason": abort_reason,
            "confidence_score": r.confidence_score,
            "created_at": r.created_at.isoformat() if r.created_at else None,
            "reason": (r.senior_review_notes or r.senior_notes or "")[:2000],
            "trigger_type": r.trigger_type,
        })

    # How much the confidence score actually varies. The number is shown on
    # every card and every alert, and the feed is sorted by it — but if the
    # committee returns much the same figure for everything, it separates
    # nothing, and both the ranking and the number itself are decoration.
    approved_scores = sorted(
        conf for _id, rec_status, _rtype, conf, _raw in all_rows
        if rec_status in LIVE and conf and conf > 0
    )
    confidence_stats = None
    if approved_scores:
        n = len(approved_scores)
        mean = sum(approved_scores) / n
        spread = max(approved_scores) - min(approved_scores)
        variance = sum((s - mean) ** 2 for s in approved_scores) / n
        confidence_stats = {
            "count": n,
            "min": round(min(approved_scores), 1),
            "max": round(max(approved_scores), 1),
            "median": round(approved_scores[n // 2], 1),
            "mean": round(mean, 1),
            "spread": round(spread, 1),
            "stdev": round(variance ** 0.5, 1),
            # Buckets of 5 points, so a pile-up in one band is obvious.
            "buckets": {
                f"{b}-{b + 4}": sum(1 for s in approved_scores if b <= s < b + 5)
                for b in range(0, 100, 5)
                if any(b <= s < b + 5 for s in approved_scores)
            },
        }

    return {"days": days, "total": len(all_rows), "shown": len(items),
            "counts": counts, "confidence_stats": confidence_stats,
            "items": items}


@router.get("/{recommendation_id}", response_model=RecommendationResponse)
async def get_recommendation(
    recommendation_id: int,
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """Get a specific recommendation with full AI analysis detail."""
    result = await db.execute(
        select(Recommendation).where(Recommendation.id == recommendation_id)
    )
    rec = result.scalar_one_or_none()

    if not rec:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Recommendation not found")

    asset_result = await db.execute(select(Asset).where(Asset.symbol == rec.symbol))
    asset = asset_result.scalar_one_or_none()

    # Free accounts get the call, the prices and the technical read — enough to
    # act on and enough to judge the product by — but not the written reasoning
    # behind it. That reasoning is what the subscription buys, so it is removed
    # here on the server rather than hidden in the app.
    #
    # A stock the user actually follows is exempt: the free tier promises real
    # alerts on two stocks, and an alert whose explanation is paywalled is a
    # worse experience than not alerting at all.
    ent = entitlements_for(current_user)
    reasoning_locked = (
        not ent.full_research and rec.symbol not in await _followed_symbols(db, current_user)
    )

    # Translated only when there is reasoning to translate: a locked payload
    # has nothing but nulls in those fields, and paying to translate them
    # would be paying for nothing.
    localized = {} if reasoning_locked else await _localize(rec, current_user, db)

    return RecommendationResponse(
        id=rec.id,
        symbol=rec.symbol,
        recommendation_type=rec.recommendation_type,
        status=rec.status,
        confidence_score=rec.confidence_score,
        target_price=rec.target_price,
        stop_loss=rec.stop_loss,
        current_price_at_recommendation=rec.current_price_at_recommendation,
        reasoning_locked=reasoning_locked,
        sibling_listings=await siblings_for(db, rec.symbol),
        current_price=asset.last_price if asset else None,
        level_hit=(_lh := (await _levels_hit([rec.id])).get(rec.id)),
        archived=is_archived(rec),
        level_hit_at=(_LEVEL_DETAIL.get(rec.id) or (None, None))[0] if _lh else None,
        level_hit_price=(_LEVEL_DETAIL.get(rec.id) or (None, None))[1] if _lh else None,
        confidence_track_record=_track_record_for(rec, await _track_records(db)),
        **_apply_localized(_lock_reasoning(rec, reasoning_locked), rec, localized),
        # Technical analysis stays visible: it is computed locally with no LLM
        # cost, and it is the part a free user needs to judge timing on the
        # stocks they do follow.
        technical_analysis=rec.technical_analysis,
        risk_factors=rec.risk_factors,
        expected_return_pct=rec.expected_return_pct,
        trigger_type=rec.trigger_type,
        trigger_details=rec.trigger_details,
        asset_name=asset.name if asset else None,
        risk_level=asset.risk_level.value if asset and asset.risk_level else None,
        # The list route sent beta and this one did not, so the research page
        # read "volatility: not measured" for a stock whose card in the feed
        # showed its beta.
        beta=_beta_of(rec, asset),
        measured_ratios={} if reasoning_locked else _measured_ratios(rec),
        sector=asset.sector if asset else None,
        created_at=rec.created_at,
        approved_at=rec.approved_at,
        presented_at=rec.presented_at,
    )


@router.post("/{recommendation_id}/acknowledge")
async def acknowledge_recommendation(
    recommendation_id: int,
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """Mark a recommendation as acknowledged/dismissed by the user."""
    result = await db.execute(
        select(Recommendation).where(Recommendation.id == recommendation_id)
    )
    rec = result.scalar_one_or_none()

    if not rec:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Recommendation not found")

    if rec.status not in (RecommendationStatus.APPROVED, RecommendationStatus.PRESENTED_TO_USER):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Cannot acknowledge recommendation with status {rec.status}",
        )

    rec.status = RecommendationStatus.DISMISSED

    # Mark related notifications as read
    notif_result = await db.execute(
        select(Notification).where(
            Notification.recommendation_id == recommendation_id,
            Notification.user_id == current_user.id,
        )
    )
    for notif in notif_result.scalars().all():
        notif.is_read = True
        notif.read_at = datetime.utcnow()

    return {"message": "Recommendation acknowledged", "id": recommendation_id}


@router.post("/inbox/{notification_id}/read")
async def mark_notification_read(
    notification_id: int,
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """Mark a notification as read."""
    from app.services.notifications.service import get_notification_service
    svc = get_notification_service()
    success = await svc.mark_as_read(notification_id, current_user.id, db)

    if not success:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Notification not found")

    return {"message": "Marked as read", "id": notification_id}


@router.delete("/inbox/{notification_id}")
async def delete_notification(
    notification_id: int,
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """Delete one notification from the inbox."""
    result = await db.execute(
        select(Notification).where(
            Notification.id == notification_id,
            Notification.user_id == current_user.id,
        )
    )
    notification = result.scalar_one_or_none()
    if not notification:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Notification not found")

    await db.delete(notification)
    await db.flush()
    return {"deleted": True, "id": notification_id}


@router.delete("/inbox")
async def clear_read_notifications(
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """Clear every notification already read.

    Scoped to read ones on purpose: a single button that wiped unread alerts
    could silently discard a sell signal the user had not opened yet.
    """
    from sqlalchemy import delete as sa_delete

    result = await db.execute(
        sa_delete(Notification).where(
            Notification.user_id == current_user.id,
            Notification.is_read == True,
        )
    )
    await db.flush()
    return {"deleted": result.rowcount or 0}


@router.post("/{recommendation_id}/request-technical")
async def request_technical_analysis(
    recommendation_id: int,
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Trigger on-demand technical analysis for a recommendation.
    Runs the TechnicalAnalystAgent and updates the recommendation.
    """
    result = await db.execute(
        select(Recommendation).where(Recommendation.id == recommendation_id)
    )
    rec = result.scalar_one_or_none()

    if not rec:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Recommendation not found")

    # Fetch asset for exchange info
    asset_result = await db.execute(select(Asset).where(Asset.symbol == rec.symbol))
    asset = asset_result.scalar_one_or_none()
    exchange = asset.exchange.value if asset else "NASDAQ"

    from app.agents.workflow import run_technical_workflow
    technical_result = await run_technical_workflow(
        symbol=rec.symbol,
        exchange=exchange,
        user_id=current_user.id,
        fallback_price=float(rec.current_price_at_recommendation) if rec.current_price_at_recommendation else None,
    )

    ta = technical_result.get("technical_analysis")
    if ta:
        rec.technical_analysis = ta
        await db.flush()
        await db.commit()
        # Feed the shared alerting core: if this on-demand analysis caught a
        # signal flip the 30-min sampler missed, holders still get notified.
        try:
            from app.workers.in_process_scheduler import process_signal_transition
            await process_signal_transition(rec.symbol, ta)
        except Exception as alert_exc:
            logger.warning("on-demand signal alert failed", symbol=rec.symbol, error=str(alert_exc))

    return {
        "message": "Technical analysis completed",
        "technical_analysis": ta,
    }


@router.post("/{recommendation_id}/recompute-quant-models")
async def recompute_quant_models(
    recommendation_id: int,
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Compute (or recompute) quantitative financial models for an existing recommendation.
    Fetches fresh market data, runs DCF / DDM / Monte Carlo / Comps / Sensitivity,
    and merges the result into the recommendation's fundamental_analysis JSON.
    """
    result = await db.execute(
        select(Recommendation).where(Recommendation.id == recommendation_id)
    )
    rec = result.scalar_one_or_none()

    if not rec:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Recommendation not found")

    if not rec.fundamental_analysis:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No fundamental analysis stored — run full analysis first",
        )

    # Fetch market data to supply to the quant model engine
    from app.services.market_data.yahoo_service import YahooFinanceService
    from app.agents.fundamental.agent import get_fundamental_agent
    import requests as _req

    yahoo = YahooFinanceService()
    market_data = await yahoo.get_stock_info(rec.symbol, force_refresh=True) or {}

    # On Railway, Yahoo returns price via fast_info but ticker.info is blocked,
    # so fundamentals (P/E, FCF, sector, market_cap) are all missing.
    # Strategy: try v10/quoteSummary directly (same domain as working v8/chart),
    # then fall back to Alpha Vantage.
    def _rv(d: dict, key: str):
        val = d.get(key)
        return (val.get("raw") if isinstance(val, dict) else val) if val else None

    missing_fundamentals = (
        not market_data.get("pe_ratio")
        or not market_data.get("sector")
        or not market_data.get("market_cap")
    )

    if missing_fundamentals:
        # ── Attempt 1: Yahoo v10 quoteSummary with browser headers ──────────
        try:
            v10_resp = await asyncio.get_event_loop().run_in_executor(
                None,
                lambda: _req.get(
                    f"https://query2.finance.yahoo.com/v10/finance/quoteSummary/{rec.symbol}",
                    params={"modules": "financialData,defaultKeyStatistics,summaryProfile,summaryDetail"},
                    headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"},
                    timeout=10,
                )
            )
            if v10_resp.status_code == 200:
                qs = (v10_resp.json().get("quoteSummary") or {}).get("result") or []
                if qs:
                    fd = qs[0].get("financialData") or {}
                    ks = qs[0].get("defaultKeyStatistics") or {}
                    sp = qs[0].get("summaryProfile") or {}
                    sd = qs[0].get("summaryDetail") or {}
                    candidates = {
                        "pe_ratio":       _rv(ks, "trailingPE") or _rv(sd, "trailingPE"),
                        "forward_pe":     _rv(ks, "forwardPE"),
                        "price_to_book":  _rv(ks, "priceToBook"),
                        "price_to_sales": _rv(sd, "priceToSalesTrailing12Months"),
                        "beta":           _rv(ks, "beta"),
                        "market_cap":     _rv(ks, "marketCap"),
                        "free_cash_flow": _rv(fd, "freeCashflow"),
                        "revenue_growth": _rv(fd, "revenueGrowth"),
                        "earnings_growth":_rv(fd, "earningsGrowth"),
                        "roe":            _rv(fd, "returnOnEquity"),
                        "dividend_yield": _rv(sd, "dividendYield"),
                        "sector":         sp.get("sector"),
                    }
                    filled = {k: v for k, v in candidates.items() if v is not None}
                    # Merge: Yahoo's real values (non-zero, non-None) take priority
                    for k, v in filled.items():
                        if not market_data.get(k):
                            market_data[k] = v
                    logger.info(
                        "v10 quoteSummary supplemented market data",
                        symbol=rec.symbol, fields=list(filled.keys()),
                    )
                    missing_fundamentals = (
                        not market_data.get("pe_ratio")
                        or not market_data.get("sector")
                        or not market_data.get("market_cap")
                    )
        except Exception as exc:
            logger.warning("v10 quoteSummary failed", symbol=rec.symbol, error=str(exc))

    if missing_fundamentals:
        # ── Attempt 2: Alpha Vantage OVERVIEW ───────────────────────────────
        existing_price = float(market_data.get("price") or rec.current_price_at_recommendation or 0)
        av_data = await asyncio.get_event_loop().run_in_executor(
            None,
            lambda: yahoo._fetch_alpha_vantage_info(rec.symbol, existing_price=existing_price)
        )
        if av_data:
            for k, v in av_data.items():
                if v is not None and not market_data.get(k):
                    market_data[k] = v
            logger.info("Alpha Vantage supplemented market data", symbol=rec.symbol)

    if not market_data.get("price"):
        market_data["price"] = float(rec.current_price_at_recommendation or 0)

    market_data["symbol"] = rec.symbol
    logger.info(
        "Final market data for quant models",
        symbol=rec.symbol,
        price=market_data.get("price"),
        pe=market_data.get("pe_ratio"),
        fcf=market_data.get("free_cash_flow"),
        market_cap=market_data.get("market_cap"),
        sector=market_data.get("sector"),
    )

    # Run quantitative models only (no LLM call)
    agent = get_fundamental_agent()
    quant_models = agent._compute_financial_models(market_data)

    # Merge into fundamental_analysis JSON (copy-on-write for SQLAlchemy JSON column)
    fa = dict(rec.fundamental_analysis)
    fa["quantitative_models"] = quant_models
    rec.fundamental_analysis = fa

    await db.flush()
    await db.commit()

    logger.info(
        "Quantitative models recomputed",
        recommendation_id=recommendation_id,
        symbol=rec.symbol,
        models=list(quant_models.keys()),
    )

    return {
        "message": "Quantitative models computed",
        "quantitative_models": quant_models,
    }
