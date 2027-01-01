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

The stocks of the List of 20 are read too, once a day when nobody follows
them. Something bad and big that happened to one of them is told to the owner,
who can replace it before the next choice.

What cannot wait half an hour, posts on X and moves of the price, is watched
by quick_watcher.py, which asks the same questions with the functions here.
"""
import asyncio
import json
import logging
import re
from datetime import datetime, timedelta, timezone

logger = logging.getLogger(__name__)

#: At most this many news alerts a person gets in a day. The last one is kept
#: for something big.
PER_USER_DAY = 3
#: After its news was read a stock rests, and the headlines of the time are
#: read together: some stocks have a new one in every pass.
_REST_SECONDS = 3 * 3600 - 300
#: A stock that is read only because it is on the List of 20 rests a day, and
#: then more headlines are read together.
_LIST_REST_SECONDS = 86400 - 900
_AT_ONCE, _LIST_AT_ONCE = 25, 60
#: What was told about a stock is remembered this long: the same story comes
#: back for days, from one publisher after another.
_TOLD_SECONDS = 7 * 86400
_READER = "claude-haiku-4-5-20251001"
_TEXT_WORDS = 22

#: What the news says. The technical reading is shown beside it, and neither
#: is turned into an instruction.
_NEWS_LABEL = {"BUY": ("📰", "חדשות חיוביות"), "SELL": ("⚠️", "חדשות שליליות"), "WAIT": ("📰", "חדשות חשובות")}
_X_LABEL = {"BUY": "דיווח חיובי ב־X", "SELL": "דיווח שלילי ב־X", "WAIT": "דיווח חשוב ב־X"}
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

def _changed(text: str, *pairs: tuple) -> str:
    """The same question with a few words of it replaced. A word that is no
    longer there stops the program at its start, not an alert in the night."""
    for a, b in pairs:
        if text.count(a) != 1:
            raise ValueError(f"the prompt no longer says {a!r} once")
        text = text.replace(a, b)
    return text


#: The same question about posts of news accounts on X. They are ahead of the
#: news sites and also report what a company has not confirmed.
_JUDGE_X = _changed(
    _JUDGE,
    ("Most headlines are not that.", "Below are posts of news accounts on X, in the shorthand of traders. Most of them are not that."),
    ("You look for the rare headline that reports", "You look for the rare post that reports"),
    ("It happened: results,", "It happened, or a news agency reports it from people who know although the company has not confirmed it: results,"),
    ("a deal or a contract won or lost,", "a deal or talks about one, a contract won or lost,"),
    ("a rumour; a routine filing", "a rumour that names no source; what a bank or an analyst says about stocks, prices or the economy, also when {name} is that bank; a routine filing"),
    ("THE HEADLINES, the newest first", "THE POSTS, the newest first"),
    ('"event": the number of the headline', '"event": the number of the post'),
    ("by what the headline says", "by what the post says"),
)
_TELL_X = _changed(
    _TELL,
    ("Numbers exactly as in the report", "The report is a post on X in the shorthand of traders: ADJ EPS is the adjusted profit per share, EST. or EXP. what analysts expected, SEES or GUIDANCE the company's own forecast, 2Q the second quarter, YOY against the year before. Write it out in words.\n- When the report names who found it out, such as Reuters or Bloomberg, or says that talks are under way, say so: it is not certain yet.\n- Numbers exactly as in the report"),
)

#: A stock moved far. Which headline tells why?
_WHY = """The stock of {name} ({symbol}) is {moved} {when}, and the whole market is {market}. People who follow it get one short message about the move, and want to know what was reported. Most headlines only say that the stock moved, guess at the reason, give an opinion or tell of something older. You look for the one that reports what stands behind a move of this size in this direction.

It can be: results, a changed forecast, a deal or a contract won or lost, a decision of a regulator, a court or a government, a new or a leaving chief, a large sale of shares, analysts who changed their rating today, or news of a competitor, a customer or the whole industry.
It is not: a headline that says the stock rises or falls and not why, a question, a list of stocks, what someone expects, or news that points the other way.

THE HEADLINES, the newest first. It is now {now}.
{headlines}

Respond ONLY with JSON:
{{"headline": the number of that headline, or 0 when none is clearly it}}"""
_TELL_WHY = _changed(
    _TELL,
    ("Something was reported about the company, and they get one short message in Hebrew that says what happened.", "The stock is {moved} {when}, and this was reported. They get one short message in Hebrew that says what was reported."),
    ("what happened and, only if the report says so, what it means for the company.", "what was reported. They already know how far the stock moved, so do not say it again, and do not say that this is the reason unless the report does."),
    ("If the report does not say that something happened to {name} itself, or if it was already told, answer", "If the report only says that the stock moved, answer"),
)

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


def _lines(articles: list) -> str:
    return "\n".join(f"{i}. [{a['published']:%d %b %H:%M}, {a['source']}] {a['title']}" for i, a in enumerate(articles, 1))


async def find_event(symbol: str, name: str, articles: list, told: list, on_x: bool = False, most: int = _AT_ONCE) -> dict:
    """{"article", "action", "size"} of what happened to the company, or {}."""
    shown = articles[:most]
    said = await _ask(_READER, (_JUDGE_X if on_x else _JUDGE).format(name=name, symbol=symbol, told=_told_text(told), headlines=_lines(shown)), 100)
    try:
        which = int(said.get("event") or 0)
    except (TypeError, ValueError):
        which = 0
    action = {"GOOD": "BUY", "BAD": "SELL", "UNCLEAR": "WAIT"}.get(said.get("effect"))
    if not 1 <= which <= len(shown) or not action or said.get("size") not in ("HIGH", "MEDIUM", "LOW"):
        return {}
    return {"article": shown[which - 1], "action": action, "size": said["size"]}


async def tell(symbol: str, name: str, article: dict, told: list, on_x: bool = False, move: dict | None = None) -> str | None:
    """What happened, in one Hebrew sentence. None when on a second look the
    report tells nothing. A sentence with a number the report does not have,
    or with advice, is asked for again, and then the headline itself is used.
    `move`: {"moved", "when"}, for the report behind a move."""
    from app.agents.explainer.agent import new_numbers
    from app.core.config import settings
    report = f"{article['title']}\n{article['summary']}"
    prompt = (_TELL_WHY if move else _TELL_X if on_x else _TELL).format(
        name=name, symbol=symbol, title=article["title"], source=article["source"], day=f"{article['published']:%d %B %Y}",
        summary=article["summary"], told=_told_text(told), words=_TEXT_WORDS, **(move or {}))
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


async def find_reason(symbol: str, name: str, articles: list, move: dict) -> tuple[dict, str] | None:
    """(the report behind a move, what it says in one Hebrew sentence), or
    None. `move`: {"moved": "down 6.2%", "when": "today", "market": "up 0.3%"}."""
    shown = articles[:25]
    if not shown:
        return None
    said = await _ask(_READER, _WHY.format(name=name, symbol=symbol, now=f"{datetime.now(timezone.utc):%d %b %H:%M}", headlines=_lines(shown), **move), 60)
    try:
        which = int(said.get("headline") or 0)
    except (TypeError, ValueError):
        return None
    if not 1 <= which <= len(shown):
        return None
    article = shown[which - 1]
    text = await tell(symbol, name, article, [], move={"moved": move["moved"], "when": move["when"]})
    return (article, text) if text else None


def _guidance(news_action: str, ta_signal: str) -> dict:
    """What the reader should take from a news alert, as a holder or not."""
    momentum = ("חיובי" if ta_signal in ("BUY_NOW", "STRONG_BUY")
                else "שלילי" if ta_signal in ("SELL_NOW", "STRONG_SELL") else "ניטרלי")
    tail = f" המצב הטכני בזמן ההודעה: {momentum}. שינוי בו יופיע בעדכון הבוקר."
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


async def _read_stock(symbol: str, name: str, exchange: str, redis_client, notifier, listed: bool = False) -> int:
    """Read one stock's unread headlines, and tell if something happened.
    Returns how many people were told. `listed`: it is on the List of 20, so
    it is read for the owner as well, also when nobody follows it."""
    from app.services.news.news_scanner import mark_read, unread

    recipient_ids = await _get_recipient_ids(symbol)
    if not recipient_ids and not listed:
        return 0
    # Two rests, so that whoever starts to follow a stock does not wait a day.
    rest_key = f"investment_ai:news_rests:{symbol}" if recipient_ids else f"investment_ai:list_news_rests:{symbol}"
    if await redis_client.exists(rest_key):
        return 0
    articles = await unread(symbol, name, redis_client)
    if not articles:
        if not recipient_ids:
            await redis_client.set(rest_key, "1", ex=_REST_SECONDS)
        return 0

    told = await _told_before(redis_client, symbol)
    event = await find_event(symbol, name, articles, told, most=_AT_ONCE if recipient_ids else _LIST_AT_ONCE)
    await mark_read(symbol, articles, redis_client)
    await redis_client.set(rest_key, "1", ex=_REST_SECONDS if recipient_ids else _LIST_REST_SECONDS)
    count = await alert(symbol, name, exchange, event, told, recipient_ids, redis_client, notifier)
    if listed:
        await warn_owner(symbol, name, event, told, redis_client)
    return count


async def warn_owner(symbol: str, name: str, event: dict, told: list, redis_client) -> bool:
    """Something bad and big happened to a company on the List of 20. Those
    who follow it were told like of any other stock; the owner is asked
    whether it is to be replaced. At most once a day for a stock."""
    import html
    from app.core.config import public_site_url
    from app.services.notifications.telegram_service import get_telegram_service
    if not event or event["action"] != "SELL" or event["size"] != "HIGH":
        return False
    once = f"investment_ai:list_news_told:{symbol}"
    if await redis_client.exists(once):
        return False
    article, text = event["article"], event.get("text")
    if not text:
        text = await tell(symbol, name, article, told)
        if not text:
            return False
        await remember(redis_client, symbol, told, "SELL", "HIGH", article["title"])
    await redis_client.set(once, "1", ex=86400)
    await get_telegram_service().send_admin_alert(
        f"📰 <b>חדשה רעה על {symbol}, שנמצאת ברשימת ה־20</b>\n{html.escape(text)}\n"
        f'<a href="{html.escape(article["url"])}">{html.escape(article["source"])}</a>\n\n'
        "בדרך כלל לא צריך לעשות כלום: הרשימה נבחרת מחדש בינואר וביולי. "
        f'אם זה באמת חמור, אפשר <a href="{public_site_url()}/fund?replace={symbol}">להחליף אותה עכשיו</a>.')
    logger.info(f"[news_watcher] {symbol}: the owner was told: {article['title'][:120]}")
    return True


async def _with_context(symbol: str, exchange: str, action: str, size: str, text: str) -> tuple[str, dict, dict]:
    """A news alert's title, what to take from it, and its details: the
    technical reading, and with bad news what the managers did."""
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
    guide = _guidance(action, ta_signal)
    return f"{emoji} {symbol}: {label}\n{text}", guide, {
        "type": "NEWS_PLUS_TA", "symbol": symbol, "news_sentiment": _SENTIMENT[action],
        "news_action": action, "news_confidence": size, "ta_signal": ta_signal, "ta_score": ta_score,
        "combined": label, "guidance": guide, "insider": insider}


async def remember(redis_client, symbol: str, told: list, side: str, size: str, title: str) -> None:
    """What people were told about a stock, so that it is not told twice."""
    now = datetime.now(timezone.utc).isoformat()
    await redis_client.set(f"investment_ai:news_told:{symbol}", json.dumps([*told, {"at": now, "side": side, "size": size, "title": title}][-6:]), ex=_TOLD_SECONDS)


async def alert(symbol: str, name: str, exchange: str, event: dict, told: list, recipient_ids: list, redis_client, notifier, on_x: bool = False) -> int:
    """Tell people what happened, when it matters and is new to them.
    `on_x`: it was posted on X, and nobody has confirmed it yet."""
    from app.core.database import AsyncSessionLocal
    from app.db.models.notification import NotificationType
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
    text = await tell(symbol, name, article, told, on_x)
    if not text:
        logger.info(f"[news_watcher] {symbol}: nothing to tell in '{article['title'][:100]}'")
        return 0
    event["text"] = text  # for the owner, who is told the same when the stock is on the List of 20

    source = {"title": article["title"], "source": article["source"], "url": article["url"]}
    # Shown under the message in Telegram, instead of a call to open the app.
    link = {"name": article["source"], "url": article["url"]}
    if on_x:
        title = f"⚡ {symbol}: {_X_LABEL[action]}, עוד לא אושר\n{text}"
        guide = dict.fromkeys(("holder", "watcher"), "זה פורסם ב־X לפני שאושר. כדאי לחכות להודעה של החברה או לאתר חדשות לפני שמחליטים.")
        detail = {"type": "X_POST", "trigger": "X_POST", "trigger_type": "NEWS_ALERT", "symbol": symbol, "news_sentiment": _SENTIMENT[action],
                  "news_action": action, "news_confidence": event["size"], "articles": [source], "link": link}
    else:
        title, guide, detail = await _with_context(symbol, exchange, action, event["size"], text)
        detail = {**detail, "sources": [article["source"]], "articles": [source], "link": link}
    # Remembered before the sending: a failure on the way must not tell twice.
    await remember(redis_client, symbol, told, action, event["size"], article["title"])
    # Each reader is addressed as what they are: a holder, or someone who follows.
    holder_ids = set(await _get_recipient_ids(symbol, holders_only=True))
    async with AsyncSessionLocal() as db:
        for uid in recipient_ids:
            holds = uid in holder_ids
            await notifier.send_notification(
                user_id=uid, recommendation_id=None, db=db, notification_type=NotificationType.ALERT, title=title,
                internal_detail={**detail, "guidance_for_me": guide["holder" if holds else "watcher"], "i_hold": holds})
            await _count_alert(redis_client, uid)
    logger.info(f"[news_watcher] {symbol}{' on X' if on_x else ''}: {_SENTIMENT[action]} → {len(recipient_ids)} users: {article['title'][:120]}")
    return len(recipient_ids)


async def followed_stocks() -> dict:
    """{symbol: (name, exchange)} of what someone holds, or follows with
    alerts on. Nobody is told about the rest."""
    from app.core.database import AsyncSessionLocal
    from app.db.models.asset import Asset
    from app.db.models.portfolio import Portfolio
    from app.db.models.watchlist import Watchlist
    from sqlalchemy import select
    async with AsyncSessionLocal() as db:
        symbols = sorted({s for (s,) in (await db.execute(select(Portfolio.symbol).where(Portfolio.quantity > 0).distinct())).all()}
                         | {s for (s,) in (await db.execute(select(Watchlist.symbol).where(
                             Watchlist.alert_on_technical_signal == True).distinct())).all()})  # noqa: E712
        known = {a.symbol: (a.name, a.exchange.value) for a in (await db.execute(
            select(Asset.symbol, Asset.name, Asset.exchange).where(Asset.symbol.in_(symbols)))).all()} if symbols else {}
    return {s: (known.get(s, (s, ""))[0] or s, known.get(s, ("", "NASDAQ"))[1]) for s in symbols}


async def listed_stocks() -> dict:
    """{symbol: (name, exchange)} of the List of 20 as it stands."""
    from app.core.database import AsyncSessionLocal
    from app.db.models.asset import Asset
    from app.services import monthly_list
    from sqlalchemy import select
    async with AsyncSessionLocal() as db:
        row, stocks, _ = await monthly_list.current(db)
        if row is None or row.rule != monthly_list.RULE:
            return {}
        traded = {s: e.value for s, e in (await db.execute(select(Asset.symbol, Asset.exchange).where(Asset.symbol.in_([x["symbol"] for x in stocks])))).all()}
    return {x["symbol"]: (x["name"], traded.get(x["symbol"], "NASDAQ")) for x in stocks}


async def _run_news_watch() -> dict:
    from app.core.config import settings
    from app.services.notifications.service import NotificationService
    import redis.asyncio as aioredis

    # Reading the news costs money, so it stops with everything else that does.
    from app.workers.cost_guard import budget_exceeded
    if await budget_exceeded():
        logger.info("[news_watcher] analyses paused or the month's cap reached — skipping")
        return {"skipped": True, "reason": "analyses paused or the month's cap reached"}

    redis_client = aioredis.from_url(settings.REDIS_URL)
    notifier = NotificationService()
    try:
        listed = await listed_stocks()
    except Exception as exc:
        logger.error(f"[news_watcher] the List of 20 was not read: {exc}")
        listed = {}
    symbols = listed | await followed_stocks()
    if not symbols:
        logger.info("[news_watcher] nothing to watch: no list, and nobody holds or follows a stock")

    logger.info(f"[news_watcher] Watching {len(symbols)} symbols")
    symbols_alerted = down = 0
    for symbol, (name, exchange) in symbols.items():
        try:
            symbols_alerted += bool(await _read_stock(symbol, name, exchange, redis_client, notifier, listed=symbol in listed))
            down = 0
        except NewsEngineDown as exc:
            logger.warning(f"[news_watcher] {symbol}: news engine down: {exc}")
            down += 1
            if down >= 3:
                break
        except Exception as exc:
            logger.error(f"[news_watcher] {symbol}: {type(exc).__name__}: {exc}")
        await asyncio.sleep(1)

    # Record the pass, for the admin's "did it run".
    try:
        from datetime import datetime as _dt, timezone as _tz
        await redis_client.set(
            "investment_ai:news_scan:heartbeat",
            f"{_dt.now(_tz.utc).isoformat()}|symbols={len(symbols)}|"
            f"news_alerts={symbols_alerted}",
            ex=7 * 24 * 3600,
        )
    except Exception:
        pass

    await redis_client.aclose()
    return {"symbols_checked": len(symbols), "symbols_alerted": symbols_alerted}


async def job_watch_news():
    """APScheduler entry point — called every 30 minutes."""
    logger.info("[scheduler] news_watcher started")
    try:
        result = await _run_news_watch()
        logger.info(f"[scheduler] news_watcher done: {result}")
    except Exception as exc:
        logger.error(f"[scheduler] news_watcher failed: {exc}")
