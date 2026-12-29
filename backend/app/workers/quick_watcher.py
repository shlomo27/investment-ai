"""
Quick Watcher — tells people within minutes that something is going on with a
stock they follow.

Every three minutes:
  1. Posts of known news accounts on X about followed companies, when X is
     connected (services/market_data/x_posts.py). The questions are those of
     the news watcher: did something happen to the company, does it matter, was
     it told before. The alert says that it is not confirmed yet.
  2. The price of every followed stock against its last close (free). A move
     far beyond the stock's average day, once it holds (services/moves.py), is
     told together with what was reported, or with a word that nothing was.

Both count in the three news alerts a person gets in a day.
"""
from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime, time as clock, timedelta, timezone
from typing import Any, Dict, List, Optional

from app.services import moves
from app.services.market_data import x_posts
from app.workers import news_watcher as news

logger = logging.getLogger(__name__)

EVERY_MINUTES = 3
INDEX = "SPY"
#: A post waits this long for a model that does not answer.
_WAITS = timedelta(hours=3)
_KEY = "investment_ai:quick:"


def _load(raw) -> Any:
    return json.loads(raw) if raw else None


async def _keep_alert(r, kind: str, symbol: str, text: str, users: int, now: datetime) -> None:
    await r.lpush(f"{_KEY}alerts", json.dumps({"at": now.isoformat(), "kind": kind, "symbol": symbol, "text": text[:300], "users": users}))
    await r.ltrim(f"{_KEY}alerts", 0, 14)


# ── posts on X ───────────────────────────────────────────────────────────────

_X_TROUBLE = {
    "key": "המפתח של X לא מתקבל. צריך ליצור Bearer Token חדש ולעדכן אותו ב־Railway.",
    "credits": "נגמר הקרדיט בחשבון המפתחים של X. צריך לטעון עוד ב־console.x.com.",
    "access": "X לא נותן גישה לחיפוש. צריך לבדוק את האפליקציה ואת מגבלת ההוצאה ב־console.x.com.",
    "query": "X לא קיבל את החיפוש. זו תקלה אצלנו.",
}


def _saved(line: str) -> Dict[str, Any]:
    post = json.loads(line)
    return {**post, "published": datetime.fromisoformat(post["published"])}


async def posts_pass(stocks: Dict[str, tuple], r, notifier, now: datetime) -> Dict[str, Any]:
    from app.workers.cost_guard import budget_exceeded
    out: Dict[str, Any] = {"read": 0, "told": 0}
    if not x_posts.connected():
        return {**out, "off": "no key"}
    if await budget_exceeded():
        return {**out, "off": "paused"}
    try:
        posts = await x_posts.new_posts({s: name for s, (name, _) in stocks.items()}, now)
    except x_posts.XDown as exc:
        logger.warning(f"[quick] X did not answer: {exc}")
        out["down"], posts = exc.why, []
        if exc.why in _X_TROUBLE:
            from app.services.notifications.telegram_service import get_telegram_service
            await get_telegram_service().send_admin_alert(f"⚡ <b>חדשות מ־X נעצרו</b>\n{_X_TROUBLE[exc.why]}\nשאר ההתראות ממשיכות.", dedup_hours=72)
    out["read"] = len(posts)
    for post in posts:
        line = json.dumps({k: v for k, v in post.items() if k not in ("symbols", "published")} | {"published": post["published"].isoformat()})
        for symbol in post["symbols"]:
            await r.hset(f"{_KEY}waiting", f"{symbol}|{post['id']}", line)
            # Kept for a day, to explain a move that comes after it.
            await r.lpush(f"{_KEY}posts:{symbol}", line)
            await r.ltrim(f"{_KEY}posts:{symbol}", 0, 29)
            await r.expire(f"{_KEY}posts:{symbol}", 2 * 86400)

    waiting: Dict[str, List[tuple]] = {}
    for field, line in (await r.hgetall(f"{_KEY}waiting")).items():
        symbol, post = field.split("|")[0], _saved(line)
        if symbol in stocks and now - post["published"] < _WAITS:
            waiting.setdefault(symbol, []).append((field, post))
        else:
            await r.hdel(f"{_KEY}waiting", field)
    for symbol, items in waiting.items():
        name, exchange = stocks[symbol]
        try:
            told = await news._told_before(r, symbol)
            articles = sorted((p for _, p in items), key=lambda p: p["published"], reverse=True)
            event = await news.find_event(symbol, name, articles, told, on_x=True)
            users = await news.alert(symbol, name, exchange, event, told, await news._get_recipient_ids(symbol), r, notifier, on_x=True)
            if users:
                out["told"] += 1
                await _keep_alert(r, "x", symbol, event["article"]["title"], users, now)
        except news.NewsEngineDown as exc:
            logger.warning(f"[quick] {symbol}: news engine down, its posts wait: {exc}")
            break
        except Exception as exc:
            logger.error(f"[quick] {symbol}: {type(exc).__name__}: {exc}")
        await r.hdel(f"{_KEY}waiting", *(f for f, _ in items))
    return out


# ── moves of the price ───────────────────────────────────────────────────────

async def _known_days(names: List[str], r, now: datetime) -> Dict[str, Dict[str, float]]:
    """{symbol: {"usual": its average day, "split": new shares per old one
    today}}, read once a day for each stock. A stock without an average day is
    not watched: a new one, or one that a part of the company leaves today."""
    from app.services.market_data.alpaca_service import get_alpaca_service
    today = now.astimezone(moves.NY).date()
    key = f"{_KEY}days:{today}"
    known = {s: json.loads(v) for s, v in (await r.hgetall(key)).items()}
    missing = [s for s in names if s not in known]
    if missing:
        api = get_alpaca_service()
        bars, splits, parting = await asyncio.gather(
            api.get_bars_multi(missing, days=110, adjustment="all"), api.get_splits(missing, today), api.get_spinoffs(missing, today), return_exceptions=True)
        for failed in (x for x in (bars, splits, parting) if isinstance(x, BaseException)):
            logger.warning(f"[quick] not everything about today is known: {type(failed).__name__}: {failed}")
        splits, parting = ({} if isinstance(x, BaseException) else x for x in (splits, parting))
        if bars and not isinstance(bars, BaseException):  # none at all is a failure of the source, tried again next time
            missing = [s for s in missing if s in bars]
            for s in missing:
                closes = [b["close"] for b in bars[s] if b["date"] < today.isoformat() and b["close"]]
                known[s] = {"usual": 0 if s in parting else moves.usual_day(closes) or 0, "split": splits.get(s, 1.0)}
            if missing:
                await r.hset(key, mapping={s: json.dumps(known[s]) for s in missing})
                await r.expire(key, 2 * 86400)
    return known


async def _prices(names: List[str], r, now: datetime, part: str, days: Dict[str, Dict[str, float]]) -> Dict[str, Dict[str, Any]]:
    from app.services.market_data.alpaca_service import get_alpaca_service
    api = get_alpaca_service()
    late = not await r.exists(f"{_KEY}no_late_feed")
    live, all_of_them = await asyncio.gather(api.get_snapshots_multi(names, "iex"), api.get_snapshots_multi(names, "delayed_sip") if late else asyncio.sleep(0, {}))
    if live and late and not all_of_them:
        await r.set(f"{_KEY}no_late_feed", "1", ex=3600)
    seen = {s: moves.look([live.get(s), all_of_them.get(s)], now, part, (days.get(s) or {}).get("split", 1.0)) for s in names}
    return {s: v for s, v in seen.items() if v}


async def _is_split(symbol: str, r, now: datetime) -> bool:
    """A split that was not known in the morning. Kept, so that the next look
    measures right."""
    from app.services.market_data.alpaca_service import get_alpaca_service
    today = now.astimezone(moves.NY).date()
    got = (await get_alpaca_service().get_splits([symbol], today)).get(symbol)
    if got:
        key = f"{_KEY}days:{today}"
        await r.hset(key, symbol, json.dumps({**(_load(await r.hget(key, symbol)) or {"usual": 0}), "split": got}))
    return bool(got)


async def moves_pass(stocks: Dict[str, tuple], r, notifier, now: datetime) -> Dict[str, Any]:
    part = moves.part_of_day(now)
    out: Dict[str, Any] = {"part": part, "priced": 0, "told": 0, "top": []}
    if not part or not stocks:
        return out
    names = sorted({*stocks, INDEX})
    days = await _known_days(names, r, now)
    seen = await _prices(names, r, now, part, days)
    index = seen.get(INDEX)
    market = index["price"] / index["close"] - 1 if index else 0.0
    out["priced"], out["market"] = len([s for s in seen if s in stocks]), round(market, 4)
    top = []
    for symbol, look in seen.items():
        usual = (days.get(symbol) or {}).get("usual")
        if symbol not in stocks or not usual:
            continue
        move, waits = look["price"] / look["close"] - 1, f"{_KEY}pending:{symbol}"
        top.append({"symbol": symbol, "move": round(move, 4), "times": round(abs(move) / usual, 1)})
        found = moves.unusual(look["price"], look["close"], usual, market)
        if not found:
            await r.delete(waits)
            continue
        if moves.already_told(_load(await r.get(f"{_KEY}told:{symbol}")), look["of"], move):
            continue
        pending, ready = moves.holds(_load(await r.get(waits)), look, move > 0, now, part)
        await r.set(waits, json.dumps(pending), ex=3600)
        if not ready:
            continue
        # Such a price before the opening waits for the session, which knows.
        if moves.like_a_split(move) and (await _is_split(symbol, r, now) or part == "before"):
            continue
        await r.delete(waits)
        await r.set(f"{_KEY}told:{symbol}", json.dumps({"of": look["of"], "move": move}), ex=5 * 86400)
        try:
            out["told"] += bool(await tell_move(symbol, stocks[symbol][0], look, found["move"], found["times"], part, market, r, notifier, now))
        except Exception as exc:
            logger.error(f"[quick] move of {symbol} not told: {type(exc).__name__}: {exc}")
    out["top"] = sorted(top, key=lambda x: -x["times"])[:3]
    return out


def _in_english(value: float) -> str:
    return f"{'up' if value > 0 else 'down'} {abs(value) * 100:.1f}%"


async def _reason(symbol: str, name: str, move: float, part: str, market: float, since: datetime, r, now: datetime) -> Optional[tuple]:
    """(report, sentence) of what was reported since, or None. A question to a
    model, so not while paid work is stopped."""
    from app.services.news.news_scanner import recent
    from app.workers.cost_guard import budget_exceeded
    if await budget_exceeded():
        return None
    posts = [_saved(line) for line in await r.lrange(f"{_KEY}posts:{symbol}", 0, -1)]
    articles = sorted((a for a in [*await recent(symbol, name), *posts] if a["published"] >= since), key=lambda a: a["published"], reverse=True)
    return await news.find_reason(symbol, name, articles, {
        "moved": _in_english(move), "when": moves.SAY["en"][part], "market": _in_english(market) if abs(market) >= 0.001 else "unchanged"})


async def tell_move(symbol: str, name: str, look: Dict[str, Any], move: float, times: float, part: str, market: float, r, notifier, now: datetime) -> int:
    """Returns how many people were told."""
    from sqlalchemy import select
    from app.core.database import AsyncSessionLocal
    from app.db.models.notification import NotificationType
    from app.db.models.user import User
    from app.services.translation.service import translate_texts
    from app.workers.morning_brief import _lang

    size, side = "HIGH" if moves.is_big(move, times) else "MEDIUM", "BUY" if move > 0 else "SELL"
    # From a little before the close that the move is measured from.
    since = datetime.combine(datetime.fromisoformat(look["of"]).date(), clock(14), moves.NY).astimezone(timezone.utc)
    told = await news._told_before(r, symbol)
    if size != "HIGH" and any(t["side"] == side and datetime.fromisoformat(t["at"]) >= since for t in told):
        logger.info(f"[quick] {symbol} {move:+.1%}: its news was told already")
        return 0
    ids = await news._with_room(r, await news._get_recipient_ids(symbol), size)
    if not ids:
        return 0
    try:
        reason = await _reason(symbol, name, move, part, market, since, r, now)
    except Exception as exc:
        logger.warning(f"[quick] {symbol}: no reason for the move: {type(exc).__name__}: {exc}")
        reason = None
    article, why = reason or (None, None)
    detail: Dict[str, Any] = {"type": "MOVE", "trigger": "MOVE", "trigger_type": "PRICE_ALERT", "symbol": symbol, "localized": True,
                              "move_pct": round(move * 100, 2), "times": round(times, 1), "part": part, "current_price": look["price"], "close_before": round(look["close"], 4)}
    if article:
        detail |= {"articles": [{"title": article["title"], "source": article["source"], "url": article["url"]}], "link": {"name": article["source"], "url": article["url"]}}
        await news.remember(r, symbol, told, side, size, article["title"])
    said: Dict[str, Optional[str]] = {"he": why}
    async with AsyncSessionLocal() as db:
        langs = {u: _lang(code) for u, code in (await db.execute(select(User.id, User.preferred_language).where(User.id.in_(ids)))).all()}
        for uid in ids:
            lang = langs.get(uid, "en")
            if why and lang not in said:
                try:
                    said[lang] = (await asyncio.wait_for(translate_texts({"t": why}, lang, db, symbol=symbol), timeout=12)).get("t")
                except Exception:
                    said[lang] = None
                if said[lang] in (None, why):  # not translated: the headline itself
                    said[lang] = article["title"]
            await notifier.send_notification(user_id=uid, recommendation_id=None, db=db, notification_type=NotificationType.ALERT, localized=True,
                                             title=moves.text(lang, symbol, move, times, part, market, said.get(lang)), internal_detail=dict(detail))
            await news._count_alert(r, uid)
    await _keep_alert(r, "move", symbol, moves.text("he", symbol, move, times, part, market, why), len(ids), now)
    logger.info(f"[quick] {symbol} {move:+.1%} {part}, {times:.1f} times a usual day → {len(ids)} users: {article['title'][:100] if article else 'no reason found'}")
    return len(ids)


# ── the pass ─────────────────────────────────────────────────────────────────

async def _redis():
    import redis.asyncio as aioredis
    from app.core.config import settings
    return aioredis.from_url(settings.REDIS_URL, decode_responses=True)


async def run(now: Optional[datetime] = None) -> Dict[str, Any]:
    from app.services.notifications.service import NotificationService
    now = now or datetime.now(timezone.utc)
    r = await _redis()
    try:
        # During a deploy the old process and the new one run side by side.
        if not await r.set(f"{_KEY}lock", "1", nx=True, ex=240):
            return {"skipped": "still running"}
        try:
            stocks = {s: v for s, v in (await news.followed_stocks()).items() if not s.endswith(".TA")}
            notifier = NotificationService()
            report: Dict[str, Any] = {"at": now.isoformat(), "stocks": len(stocks)}
            for name, work in (("x", posts_pass), ("moves", moves_pass)):
                try:
                    report[name] = await work(stocks, r, notifier, now)
                except Exception as exc:
                    logger.error(f"[quick] {name} failed: {type(exc).__name__}: {exc}")
                    report[name] = {"failed": f"{type(exc).__name__}: {exc}"[:200]}
            await r.set(f"{_KEY}last", json.dumps(report), ex=7 * 86400)
            return report
        finally:
            await r.delete(f"{_KEY}lock")
    finally:
        await r.aclose()


async def overview() -> Dict[str, Any]:
    """The last pass and the last alerts, for the admin."""
    r = await _redis()
    try:
        last = _load(await r.get(f"{_KEY}last"))
        alerts = [json.loads(x) for x in await r.lrange(f"{_KEY}alerts", 0, -1)]
    finally:
        await r.aclose()
    return {"last": last, "alerts": alerts, "every": EVERY_MINUTES}


async def job_quick_watch() -> None:
    try:
        got = await run()
        if (got.get("x") or {}).get("told") or (got.get("moves") or {}).get("told"):
            logger.info(f"[scheduler] quick_watch done: {got}")
    except Exception as exc:
        logger.error(f"[scheduler] quick_watch failed: {exc}")
