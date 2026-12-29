"""
News Watcher — tells people when something happened to a company they follow.

Every 30 minutes, for each stock someone holds or follows:
  1. Collect unread headlines of the last two days about the company (free).
  2. Claude Haiku picks the one that reports an event, if any does. Opinions,
     predictions, lists of stocks and price moves are not events.
  3. When the event matters, Claude Sonnet says in one sentence what happened,
     or that there is nothing to tell. Numbers are checked against the report.
  4. The sentence goes to those who hold the stock and to those who follow it
     with alerts on, at most three news alerts a day each.
"""
import asyncio
import json
import logging
import re
from datetime import datetime, timedelta, timezone

logger = logging.getLogger(__name__)

# ─── Event-triggered X search ────────────────────────────────────────────────
# Asking Grok about every watched symbol every 30 minutes costs real money per
# search and almost always answers "nothing happening". Price and volume come
# free from Yahoo, and a post that genuinely moves a stock moves them too — so
# they decide when an X search is worth paying for. Pre/post-market bars are
# included, which is exactly when a tweet lands before the open.
MOVE_PCT_TRIGGER   = 3.0   # % move vs previous close
VOLUME_MULT_TRIGGER = 2.0  # recent volume vs its own normal
DAILY_FLOOR_HOURS  = 20    # every symbol still gets one check per ~day


def _fetch_movement(symbols: list[str]) -> dict:
    """One bulk Yahoo download for all symbols → {symbol: {move_pct, vol_mult}}.

    Free, one HTTP round trip regardless of symbol count. Returns {} on failure;
    the caller treats that as "no movement data" rather than as "check nothing",
    so a Yahoo outage can't silently turn the watcher into a spender again.
    """
    try:
        import yfinance as yf
        data = yf.download(
            symbols, period="5d", interval="1h", prepost=True,
            group_by="ticker", auto_adjust=False, progress=False, threads=False,
        )
    except Exception as e:
        logger.warning(f"[news_watcher] movement fetch failed: {e}")
        return {}

    out: dict = {}
    for sym in symbols:
        try:
            df = data[sym] if len(symbols) > 1 else data
            df = df.dropna(subset=["Close"])
            if len(df) < 8:
                continue
            closes = df["Close"]
            last = float(closes.iloc[-1])
            # Reference = close ~1 trading day back (7 hourly bars ≈ one session)
            ref = float(closes.iloc[-8])
            move_pct = ((last - ref) / ref * 100) if ref else 0.0

            vol_mult = 0.0
            if "Volume" in df.columns:
                vols = df["Volume"].dropna()
                if len(vols) >= 10:
                    recent = float(vols.iloc[-2:].mean())
                    normal = float(vols.iloc[:-2].median())
                    if normal > 0:
                        vol_mult = recent / normal
            out[sym] = {"move_pct": round(move_pct, 2), "vol_mult": round(vol_mult, 2)}
        except Exception:
            continue
    return out


async def _fetch_movement_alpaca(symbols: list[str]) -> dict:
    """Same shape as _fetch_movement, sourced from Alpaca daily bars.

    Alpaca answers reliably from cloud IPs where Yahoo does not, and serves
    hundreds of symbols per request.
    """
    try:
        from app.services.market_data.alpaca_service import get_alpaca_service
        bars = await get_alpaca_service().get_bars_multi(symbols, days=40)
    except Exception as e:
        logger.warning(f"[news_watcher] Alpaca movement fetch failed: {e}")
        return {}

    out: dict = {}
    for sym, rows in bars.items():
        if len(rows) < 5:
            continue
        closes = [r["close"] for r in rows if r.get("close")]
        vols = [r["volume"] for r in rows if r.get("volume") is not None]
        if len(closes) < 2:
            continue
        move = ((closes[-1] - closes[-2]) / closes[-2] * 100) if closes[-2] else 0.0
        vol_mult = 0.0
        if len(vols) >= 6:
            prior = sorted(vols[:-1])
            median = prior[len(prior) // 2]
            if median > 0:
                vol_mult = vols[-1] / median
        out[sym] = {"move_pct": round(move, 2), "vol_mult": round(vol_mult, 2)}
    if out:
        logger.info(f"[news_watcher] Alpaca supplied movement for {len(out)}/{len(symbols)} symbols")
    return out


async def _fetch_movement_fmp(symbols: list[str]) -> dict:
    """Same shape as _fetch_movement, sourced from FMP batch quotes.

    Used when Yahoo returns nothing. FMP gives today's move and volume against
    its own average directly, so no history maths is needed.
    """
    try:
        from app.services.market_data.fmp_service import get_fmp_service
        quotes = await get_fmp_service().get_batch_quotes(symbols)
    except Exception as e:
        logger.warning(f"[news_watcher] FMP movement fetch failed: {e}")
        return {}

    out: dict = {}
    for sym, q in quotes.items():
        vol, avg = q.get("volume") or 0, q.get("avg_volume") or 0
        out[sym] = {
            "move_pct": round(float(q.get("change_pct") or 0), 2),
            "vol_mult": round(vol / avg, 2) if avg > 0 else 0.0,
        }
    if out:
        logger.info(f"[news_watcher] FMP supplied movement for {len(out)}/{len(symbols)} symbols")
    return out


def _should_check_x(sym: str, movement: dict, last_checked_iso) -> tuple[bool, str]:
    """Decide whether this symbol earns a paid X search right now."""
    m = movement.get(sym)
    if m:
        if abs(m["move_pct"]) >= MOVE_PCT_TRIGGER:
            return True, f"תזוזת מחיר {m['move_pct']:+.1f}%"
        if m["vol_mult"] >= VOLUME_MULT_TRIGGER:
            return True, f"נפח מסחר ×{m['vol_mult']:.1f}"

    # Floor: never let a symbol go more than ~a day without any X read, so a
    # slow-building story isn't missed just because price hasn't moved yet.
    if not last_checked_iso:
        return True, "בדיקה יומית"
    try:
        last = datetime.fromisoformat(last_checked_iso)
        if last.tzinfo is None:
            last = last.replace(tzinfo=timezone.utc)
        if (datetime.now(timezone.utc) - last).total_seconds() >= DAILY_FLOOR_HOURS * 3600:
            return True, "בדיקה יומית"
    except Exception:
        return True, "בדיקה יומית"
    return False, ""

#: At most this many news alerts a person gets in a day. The last one is kept
#: for something big.
PER_USER_DAY = 3
#: After its news was read a stock rests, and the headlines of the time are
#: read together: some stocks have a new one in every pass.
_REST_SECONDS = 3 * 3600 - 300
#: What was told about a stock is remembered this long: the same story comes
#: back for days, from one publisher after another.
_TOLD_SECONDS = 7 * 86400
_READER = "claude-haiku-4-5-20251001"
_TEXT_WORDS = 22

#: What the news says. The technical reading is shown beside it, and neither
#: is turned into an instruction.
_NEWS_LABEL = {"BUY": ("📰", "חדשות חיוביות"), "SELL": ("⚠️", "חדשות שליליות"), "WAIT": ("📰", "חדשות חשובות")}
_SENTIMENT = {"BUY": "POSITIVE", "SELL": "NEGATIVE", "WAIT": "NEUTRAL"}

_JUDGE = """People who follow the stock of {name} ({symbol}) get one short message when something happened to the company. Most headlines are not that. They are opinions, predictions, questions, lists of stocks, analysts' ratings and price targets, reasons why a price moved, or the story of another company or of the whole market. You look for the rare headline that reports something that happened to {name} itself.

It happened: results, a changed forecast, a deal or a contract won or lost, a regulator's decision, a lawsuit or an investigation, a recall, a strike or an outage, a new chief, job cuts, a changed dividend or a new buyback, a product that went on sale or was stopped.
It did not: what someone thinks, expects, suggests or asks; a rumour; a routine filing; what a manager or a fund did with its own shares; news of a partner, a customer or a competitor; an article that looks back at something older.
{told}
THE HEADLINES, the newest first
{headlines}

Respond ONLY with JSON:
{{"event": the number of the headline that reports the most important thing that happened to {name}, or 0 when there is none, "effect": "GOOD" or "BAD" or "UNCLEAR", "size": "HIGH" or "MEDIUM" or "LOW"}}
effect: on the business of {name}, by what the headline says and nothing else.
size: HIGH can change what the company earns in a year. MEDIUM matters, but less than that. LOW is small, or may not happen."""

_TELL = """Someone follows the stock of {name} ({symbol}) and does not work in finance. Something was reported about the company, and they get one short message in Hebrew that says what happened.

THE REPORT
{title}
({source}, {day})
{summary}
{told}
Write one sentence in Hebrew, at most {words} words, the way you would tell a friend: what happened and, only if the report says so, what it means for the company.
- Nothing that is not in the report. No guess, no advice, no opinion, nothing about the price of the stock.
- Plain everyday Hebrew, not a word for word translation. Company and product names that people write in Latin letters stay so, but open the sentence with a Hebrew word, for example "חברת Nike".
- Numbers exactly as in the report, with money in words: "$1.2B" is "1.2 מיליארד דולר".

If the report does not say that something happened to {name} itself, or if it was already told, answer {{"text": null}}.
Respond ONLY with JSON: {{"text": "..."}}"""

_ADVICE = re.compile(r"כדאי|מומלץ|מומלצת|הזדמנות (קנייה|כניסה|מצוינת)|זה הזמן")


class NewsEngineDown(Exception):
    """Claude did not answer. The headlines stay unread for the next pass."""


def _worth_telling(action: str, size: str) -> bool:
    """Something that matters to the company. When nobody can say whether it
    is good or bad, it has to be big."""
    return size == "HIGH" or (size == "MEDIUM" and action != "WAIT")


async def _ask(model: str, prompt: str, max_tokens: int) -> dict:
    """One question to Claude and its JSON answer, {} when it is not JSON."""
    import anthropic
    from app.core.config import settings
    from app.workers.cost_guard import record_usage
    if not settings.ANTHROPIC_API_KEY:
        raise NewsEngineDown("no key")
    try:
        reply = await anthropic.AsyncAnthropic(api_key=settings.ANTHROPIC_API_KEY, timeout=60).messages.create(
            model=model, max_tokens=max_tokens, temperature=0, messages=[{"role": "user", "content": prompt}])
    except anthropic.APIError as exc:
        raise NewsEngineDown(f"{type(exc).__name__}: {str(exc)[:160]}") from exc
    await record_usage("news", model, reply.usage.input_tokens, reply.usage.output_tokens)
    raw = "".join(b.text for b in reply.content if b.type == "text")
    try:
        answer = json.loads(raw[raw.index("{"):raw.rindex("}") + 1])
    except ValueError:
        return {}
    return answer if isinstance(answer, dict) else {}


def _told_text(told: list) -> str:
    return "\nPEOPLE WERE ALREADY TOLD, so a report about it is not new\n" + "\n".join(f"- {t['title']}" for t in told) + "\n" if told else ""


async def find_event(symbol: str, name: str, articles: list, told: list) -> dict:
    """{"article", "action", "size"} of what happened to the company, or {}."""
    shown = articles[:25]
    lines = "\n".join(f"{i}. [{a['published']:%d %b %H:%M}, {a['source']}] {a['title']}" for i, a in enumerate(shown, 1))
    said = await _ask(_READER, _JUDGE.format(name=name, symbol=symbol, told=_told_text(told), headlines=lines), 100)
    try:
        which = int(said.get("event") or 0)
    except (TypeError, ValueError):
        which = 0
    action = {"GOOD": "BUY", "BAD": "SELL", "UNCLEAR": "WAIT"}.get(said.get("effect"))
    if not 1 <= which <= len(shown) or not action or said.get("size") not in ("HIGH", "MEDIUM", "LOW"):
        return {}
    return {"article": shown[which - 1], "action": action, "size": said["size"]}


async def tell(symbol: str, name: str, article: dict, told: list) -> str | None:
    """What happened, in one Hebrew sentence. None when on a second look the
    report tells nothing. A sentence with a number the report does not have,
    or with advice, is asked for again, and then the headline itself is used."""
    from app.agents.explainer.agent import new_numbers
    from app.core.config import settings
    report = f"{article['title']}\n{article['summary']}"
    prompt = _TELL.format(name=name, symbol=symbol, title=article["title"], source=article["source"], day=f"{article['published']:%d %B %Y}",
                          summary=article["summary"], told=_told_text(told), words=_TEXT_WORDS)
    for attempt in range(2):
        said = await _ask(settings.CLAUDE_MODEL, prompt, 300)
        if said and not said.get("text"):
            return None
        text = " ".join(str(said.get("text") or "").split())
        wrong = new_numbers(text, report, "he")
        if text and not wrong and not _ADVICE.search(text) and len(text.split()) <= _TEXT_WORDS * 1.5:
            return text
        logger.info(f"[news_watcher] {symbol}: sentence refused (numbers {wrong}): {text[:160]}")
    return article["title"]


def _guidance(news_action: str, ta_signal: str) -> dict:
    """What the reader should take from a news alert, as a holder or not."""
    momentum = ("חיובי" if ta_signal in ("BUY_NOW", "STRONG_BUY")
                else "שלילי" if ta_signal in ("SELL_NOW", "STRONG_SELL") else "ניטרלי")
    tail = f" המצב הטכני כרגע {momentum}. שינוי במצב הטכני יופיע בעדכון הבוקר."
    if news_action == "SELL":
        return {"holder": "כדאי לקרוא את הכתבה ולוודא שיש לך סטופ." + tail,
                "watcher": "כדאי לקרוא את הכתבה לפני שמחליטים." + tail}
    if news_action == "WAIT":
        return {"holder": "כדאי לקרוא את הכתבה." + tail, "watcher": "כדאי לקרוא את הכתבה." + tail}
    return {"holder": "אין צורך לעשות דבר." + tail,
            "watcher": "חדשות טובות לבדן אינן סיבה לקנות." + tail}


async def _get_recipient_ids(symbol: str, holders_only: bool = False) -> list:
    """Union of portfolio holders (qty>0) and watchlist alert users.

    holders_only returns just the holders, so an alert can address each reader
    as what they actually are instead of printing both cases and leaving them
    to work out which line applies.
    """
    from app.core.database import AsyncSessionLocal
    from app.db.models.portfolio import Portfolio
    from app.db.models.watchlist import Watchlist
    from sqlalchemy import select
    async with AsyncSessionLocal() as db:
        pf = await db.execute(
            select(Portfolio.user_id).where(Portfolio.symbol==symbol, Portfolio.quantity>0).distinct()
        )
        wl = await db.execute(
            select(Watchlist.user_id).where(
                Watchlist.symbol==symbol, Watchlist.alert_on_technical_signal==True
            ).distinct()
        )
        holders = {r[0] for r in pf.all()}
        if holders_only:
            return list(holders)
        return list(holders | {r[0] for r in wl.all()})


async def _told_before(redis_client, symbol: str) -> list:
    """What people were told about this stock in the last week."""
    raw = await redis_client.get(f"investment_ai:news_told:{symbol}")
    week_ago = (datetime.now(timezone.utc) - timedelta(seconds=_TOLD_SECONDS)).isoformat()
    return [t for t in json.loads(raw) if t["at"] > week_ago] if raw else []


async def _with_room(redis_client, user_ids: list, size: str) -> list:
    """Those who have not had their share of news alerts today."""
    if not user_ids:
        return []
    day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    counts = await redis_client.mget([f"investment_ai:news_alerts_sent:{day}:{uid}" for uid in user_ids])
    most = PER_USER_DAY if size == "HIGH" else PER_USER_DAY - 1
    return [uid for uid, n in zip(user_ids, counts) if int(n or 0) < most]


async def _count_alert(redis_client, user_id: int) -> None:
    key = f"investment_ai:news_alerts_sent:{datetime.now(timezone.utc):%Y-%m-%d}:{user_id}"
    await redis_client.incr(key)
    await redis_client.expire(key, 2 * 86400)


async def _read_stock(symbol: str, name: str, exchange: str, redis_client, notifier) -> int:
    """Read one stock's unread headlines, and tell if something happened.
    Returns how many people were told."""
    from app.core.database import AsyncSessionLocal
    from app.db.models.notification import NotificationType
    from app.services.news.news_scanner import mark_read, unread

    rest_key = f"investment_ai:news_rests:{symbol}"
    if await redis_client.exists(rest_key):
        return 0
    recipient_ids = await _get_recipient_ids(symbol)
    if not recipient_ids:
        return 0
    articles = await unread(symbol, name, redis_client)
    if not articles:
        return 0

    told = await _told_before(redis_client, symbol)
    event = await find_event(symbol, name, articles, told)
    await mark_read(symbol, articles, redis_client)
    await redis_client.set(rest_key, "1", ex=_REST_SECONDS)
    if not event or not _worth_telling(event["action"], event["size"]):
        return 0
    action, article = event["action"], event["article"]
    # The same story in other words, from publisher after publisher. On the
    # same day only something bigger than what was told passes.
    day_ago = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
    today = [t["size"] for t in told if t["side"] == action and t["at"] > day_ago]
    if today and (event["size"] != "HIGH" or "HIGH" in today):
        return 0
    recipient_ids = await _with_room(redis_client, recipient_ids, event["size"])
    if not recipient_ids:
        return 0
    text = await tell(symbol, name, article, told)
    if not text:
        logger.info(f"[news_watcher] {symbol}: nothing to tell in '{article['title'][:100]}'")
        return 0

    ta_signal, ta_score = "WAIT", 50
    try:
        from app.agents.workflow import run_technical_workflow
        tech = (await run_technical_workflow(symbol=symbol, exchange=exchange)).get("technical_analysis") or {}
        ta_signal, ta_score = tech.get("timing_signal", "WAIT"), tech.get("technical_score", 50)
    except Exception as exc:
        logger.warning(f"[news_watcher] TA failed for {symbol}: {exc}")

    # "An executive sold shares" says little without how many, so bad news
    # comes with what the managers did.
    insider = None
    if action == "SELL":
        try:
            from app.services.market_data.finnhub_service import get_finnhub_service
            insider = await get_finnhub_service().get_insider_transactions(symbol)
        except Exception as exc:
            logger.debug(f"[news_watcher] insider context failed for {symbol}: {exc}")

    emoji, label = _NEWS_LABEL[action]
    title = f"{emoji} {symbol}: {label}\n{text}"
    guide = _guidance(action, ta_signal)
    source = {"title": article["title"], "source": article["source"], "url": article["url"]}
    detail = {
        "type": "NEWS_PLUS_TA", "symbol": symbol, "news_sentiment": _SENTIMENT[action],
        "news_action": action, "news_confidence": event["size"], "ta_signal": ta_signal, "ta_score": ta_score,
        "combined": label, "guidance": guide, "insider": insider, "sources": [article["source"]], "articles": [source],
        # Shown under the message in Telegram, instead of a call to open the app.
        "link": {"name": article["source"], "url": article["url"]},
    }
    # Remembered before the sending: a failure on the way must not tell twice.
    now = datetime.now(timezone.utc).isoformat()
    await redis_client.set(f"investment_ai:news_told:{symbol}", json.dumps([*told, {"at": now, "side": action, "size": event["size"], "title": article["title"]}][-6:]), ex=_TOLD_SECONDS)
    # Each reader is addressed as what they are: a holder, or someone who follows.
    holder_ids = set(await _get_recipient_ids(symbol, holders_only=True))
    async with AsyncSessionLocal() as db:
        for uid in recipient_ids:
            holds = uid in holder_ids
            await notifier.send_notification(
                user_id=uid, recommendation_id=None, db=db, notification_type=NotificationType.ALERT, title=title,
                internal_detail={**detail, "guidance_for_me": guide["holder" if holds else "watcher"], "i_hold": holds})
            await _count_alert(redis_client, uid)
    logger.info(f"[news_watcher] {symbol}: {label} → {len(recipient_ids)} users: {article['title'][:120]}")
    return len(recipient_ids)


async def _run_news_watch() -> dict:
    from app.core.config import settings
    from app.core.database import AsyncSessionLocal
    from app.db.models.asset import Asset
    from app.db.models.portfolio import Portfolio
    from app.db.models.watchlist import Watchlist
    from app.services.notifications.service import NotificationService
    from sqlalchemy import select
    import redis.asyncio as aioredis

    # Reading the news costs money, so it stops with everything else that does.
    from app.workers.cost_guard import budget_exceeded
    if await budget_exceeded():
        logger.info("[news_watcher] analyses paused or the month's cap reached — skipping")
        return {"skipped": True, "reason": "analyses paused or the month's cap reached"}

    redis_client = aioredis.from_url(settings.REDIS_URL)
    notifier = NotificationService()
    async with AsyncSessionLocal() as db:
        # Only what someone holds or follows: nobody is told about the rest.
        symbols = sorted({s for (s,) in (await db.execute(select(Portfolio.symbol).where(Portfolio.quantity > 0).distinct())).all()}
                         | {s for (s,) in (await db.execute(select(Watchlist.symbol).where(
                             Watchlist.alert_on_technical_signal == True).distinct())).all()})  # noqa: E712
        known = {a.symbol: (a.name, a.exchange.value) for a in (await db.execute(
            select(Asset.symbol, Asset.name, Asset.exchange).where(Asset.symbol.in_(symbols)))).all()} if symbols else {}
    if not symbols:
        logger.info("[news_watcher] nothing to watch: nobody holds or follows a stock")

    logger.info(f"[news_watcher] Watching {len(symbols)} symbols")
    symbols_alerted = down = 0
    for symbol in symbols:
        name, exchange = known.get(symbol, (symbol, "NASDAQ"))
        try:
            symbols_alerted += bool(await _read_stock(symbol, name or symbol, exchange, redis_client, notifier))
            down = 0
        except NewsEngineDown as exc:
            logger.warning(f"[news_watcher] {symbol}: news engine down: {exc}")
            down += 1
            if down >= 3:
                break
        except Exception as exc:
            logger.error(f"[news_watcher] {symbol}: {type(exc).__name__}: {exc}")
        await asyncio.sleep(1)

    # ── Standalone social-buzz pass ──────────────────────────────────────────
    # A viral X moment can move a stock BEFORE any news breaks. Independently of
    # the news loop above, check X buzz for stocks users actually hold/watch and
    # alert on a strong spike. Scoped to held+watchlist to bound Grok cost.
    buzz_alerts = 0
    try:
        buzz_alerts = await _social_buzz_pass(redis_client, notifier)
    except Exception as e:
        logger.warning(f"[news_watcher] social-buzz pass failed: {e}")

    # Grok keeps running — but flag abnormal daily volume once, so a runaway
    # loop surfaces as a message rather than as a surprise credit charge.
    try:
        from app.services.market_data.sentiment_service import (
            grok_calls_today, grok_volume_is_abnormal,
        )
        if await grok_volume_is_abnormal() and not await redis_client.get("investment_ai:grok_vol_alert"):
            await redis_client.set("investment_ai:grok_vol_alert", "1", ex=20 * 3600)
            from app.services.notifications.telegram_service import get_telegram_service
            used = await grok_calls_today()
            await get_telegram_service().send_admin_alert(
                f"📊 <b>שימוש חריג ב-Grok</b>\nבוצעו {used} חיפושי X בתשלום היום — "
                f"יותר מהצפוי. <b>המעקב ממשיך כרגיל ולא נחסם כלום.</b>\n"
                f"שווה לבדוק את מספר המניות במעקב ואת יתרת הקרדיטים ב-xAI."
            )
    except Exception as e:
        logger.debug(f"[news_watcher] grok volume check failed: {e}")

    # Record the pass. The buzz numbers were returned to a caller that discards
    # them, so "is it watching X at all" had no answer short of reading logs.
    try:
        from datetime import datetime as _dt, timezone as _tz
        await redis_client.set(
            "investment_ai:news_scan:heartbeat",
            f"{_dt.now(_tz.utc).isoformat()}|symbols={len(symbols)}|"
            f"news_alerts={symbols_alerted}|buzz_alerts={buzz_alerts}",
            ex=7 * 24 * 3600,
        )
    except Exception:
        pass

    await redis_client.aclose()
    return {"symbols_checked": len(symbols), "symbols_alerted": symbols_alerted,
            "buzz_alerts": buzz_alerts}


async def _social_buzz_pass(redis_client, notifier) -> int:
    """Alert holders/watchlisters on a STRONG, FRESH X buzz spike — even with
    no news. Strong = >=15 posts AND |sentiment| >= 0.4. A per-symbol 4h
    cooldown plus a spike check (buzz notably higher than last seen) keeps it
    from firing on persistent chatter.

    X is searched only for symbols whose price or volume actually moved (plus a
    once-a-day floor per symbol), because each search is billed and a post that
    moves a stock moves its tape too."""
    from app.core.config import settings
    if not settings.X_SEARCH_ENABLED:
        return 0
    from app.core.database import AsyncSessionLocal
    from app.db.models.portfolio import Portfolio
    from app.db.models.watchlist import Watchlist
    from app.db.models.notification import NotificationType
    from app.services.market_data.sentiment_service import SentimentService
    from sqlalchemy import select

    async with AsyncSessionLocal() as db:
        held = await db.execute(
            select(Portfolio.symbol).where(Portfolio.quantity > 0).distinct()
        )
        watched = await db.execute(
            select(Watchlist.symbol).where(Watchlist.alert_on_technical_signal == True).distinct()
        )
        symbols = sorted({r[0] for r in held.all()} | {r[0] for r in watched.all()})

    if not symbols:
        return 0

    us_symbols = [s for s in symbols if not s.endswith(".TA")]
    if not us_symbols:
        return 0

    # One free bulk price/volume read for the whole list decides who is worth a
    # paid X search this cycle.
    movement = await asyncio.get_event_loop().run_in_executor(
        None, _fetch_movement, us_symbols
    )
    if not movement:
        # Yahoo blocks bulk requests from cloud IPs often enough that a single
        # source here is not good enough — one outage would blind the trigger.
        logger.warning("[news_watcher] Yahoo movement fetch empty — trying Alpaca")
        movement = await _fetch_movement_alpaca(us_symbols)
    if not movement:
        logger.warning("[news_watcher] Alpaca empty too — trying FMP batch quotes")
        movement = await _fetch_movement_fmp(us_symbols)
    if not movement:
        logger.warning(
            "[news_watcher] no movement data from any source — "
            "X search limited to the daily floor"
        )

    alerts = 0
    checked = 0
    svc = SentimentService()
    for symbol in us_symbols:
        try:
            last_key = f"investment_ai:buzz_last:{symbol}"
            cd_key = f"investment_ai:buzz_alert:{symbol}"
            seen_key = f"investment_ai:buzz_seen:{symbol}"
            # Check the cooldown BEFORE asking Grok. A symbol still inside its
            # 4h window cannot produce an alert whatever the answer is, so
            # paying for the search would buy nothing.
            if await redis_client.get(cd_key):
                continue

            last_checked = await redis_client.get(seen_key)
            if isinstance(last_checked, bytes):
                last_checked = last_checked.decode()
            do_check, reason = _should_check_x(symbol, movement, last_checked)
            if not do_check:
                continue

            checked += 1
            await redis_client.set(
                seen_key, datetime.now(timezone.utc).isoformat(), ex=3 * 24 * 3600
            )
            logger.info(f"[news_watcher] X search for {symbol} — {reason}")

            x = await svc._get_grok_x_sentiment(symbol)
            posts = int(x.get("count", 0) or 0)
            score = float(x.get("score", 0.0) or 0.0)
            if posts < 15 or abs(score) < 0.4:
                continue  # not a strong buzz

            # Spike check: only alert when this run's post count is a clear
            # jump over the last seen.
            last_raw = await redis_client.get(last_key)
            last_posts = int(last_raw) if last_raw else 0
            await redis_client.set(last_key, posts, ex=24 * 3600)
            if last_posts and posts < last_posts * 1.5:
                continue  # buzz didn't meaningfully grow — not a fresh spike
            await redis_client.set(cd_key, "1", ex=4 * 3600)

            # Recipients
            async with AsyncSessionLocal() as db:
                hp = await db.execute(
                    select(Portfolio.user_id).where(Portfolio.symbol == symbol, Portfolio.quantity > 0).distinct()
                )
                wp = await db.execute(
                    select(Watchlist.user_id).where(
                        Watchlist.symbol == symbol, Watchlist.alert_on_technical_signal == True
                    ).distinct()
                )
                user_ids = list({r[0] for r in hp.all()} | {r[0] for r in wp.all()})
            if not user_ids:
                continue

            mood = "חיובי 🔥" if score > 0 else "שלילי 🧊"
            direction = "הסנטימנט חיובי" if score > 0 else "הסנטימנט שלילי"
            # Clean multi-line layout — Hebrew lines kept separate from the
            # English tweet sample so RTL doesn't scramble them.
            lines = [
                f"📣 {symbol}: באז חריג ברשת X",
                f"פעילות חריגה: {posts} פוסטים · {mood} ({score:+.2f})",
                f"מה הפעיל את הבדיקה: {reason}",
                f"{direction}. פעמים רבות התנועה בטוויטר מקדימה את החדשות.",
            ]
            posts_list = x.get("posts") or []
            if posts_list and posts_list[0].get("text"):
                lines.append("📝 ציטוט לדוגמה:")
                lines.append((posts_list[0]["text"] or "")[:160])
            lines.append("👈 פתח את המניה במערכת לניתוח הטכני והחדשות המלאים.")
            from app.services.market_regime import context_line
            market = (await context_line()).strip()
            if market:
                lines.append(market)
            title = "\n".join(lines)
            async with AsyncSessionLocal() as db:
                for uid in user_ids:
                    await notifier.send_notification(
                        user_id=uid, recommendation_id=None,
                        internal_detail={"symbol": symbol, "signal": "X_BUZZ",
                                         "x_buzz_posts": posts, "x_buzz_score": round(score, 3),
                                         "trigger": "SOCIAL_BUZZ"},
                        db=db, notification_type=NotificationType.ALERT, title=title,
                    )
            alerts += 1
            logger.info(f"[news_watcher] social-buzz alert {symbol}: {posts} posts, score {score:.2f} → {len(user_ids)} users")
        except Exception as e:
            logger.debug(f"[news_watcher] buzz check {symbol} failed: {e}")
        await asyncio.sleep(1)
    logger.info(
        f"[news_watcher] buzz pass: {checked}/{len(us_symbols)} symbols warranted "
        f"a paid X search, {alerts} alerts"
    )
    return alerts


async def job_watch_news():
    """APScheduler entry point — called every 30 minutes."""
    logger.info("[scheduler] news_watcher started")
    try:
        result = await _run_news_watch()
        logger.info(f"[scheduler] news_watcher done: {result}")
    except Exception as exc:
        logger.error(f"[scheduler] news_watcher failed: {exc}")


try:
    from app.workers.celery_app import celery_app
    @celery_app.task(name="watch_master_list_news", bind=True, max_retries=1)
    def watch_master_list_news_task(self):
        import asyncio
        try:
            return asyncio.run(_run_news_watch())
        except Exception as exc:
            logger.error(f"watch_master_list_news_task failed: {exc}")
            raise self.retry(exc=exc, countdown=300)
except Exception:
    pass
