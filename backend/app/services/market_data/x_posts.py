"""
What known news accounts post on X about companies that people follow.

X often has it first. Accounts that repeat the headlines of the news agencies
post them within seconds, and the news sites follow minutes later. It also has
rumours and people who push a stock, so nobody is read but the accounts in
settings.X_NEWS_ACCOUNTS.

X charges for every post it hands over ($0.005 in December 2026) and nothing
for a search that finds none. What was read is counted in the month's bill
under "x" and has a cap of its own, X_MONTHLY_BUDGET_USD. A single day may
take three days' share of what is left, so one loud day leaves the rest of the
month something.

Every few minutes `new_posts` asks for what came since the last time.
"""
from __future__ import annotations

import calendar
import json
import re
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

import httpx
import structlog

from app.core.config import settings
from app.services.market_data.news_service import _ORDINARY, short_name

logger = structlog.get_logger(__name__)

API = "https://api.x.com/2"
#: The longest query X takes from an account that pays by use.
QUERY_CHARS = 512
#: The first look, and one after a long silence, goes back this far.
FIRST_LOOK = timedelta(minutes=30)
#: The accounts themselves are looked up again this often.
_WHO_AGE = timedelta(days=7)
#: So many of the list are read, the first that still post. The others wait:
#: more accounts mostly repeat each other, and every post is paid for.
_AT_ONCE = 4
#: An account that posted nothing for so long is not read.
_SILENT = timedelta(days=4)
#: X shows a post in its search a moment after it was posted.
_INDEXING = timedelta(minutes=2)
#: After a refusal that only a person can solve, ask again this much later.
_REFUSED_REST = 1800

_KEY = "investment_ai:x:"
#: Why X did not answer, by the code it answered with.
_REFUSALS = {400: "query", 401: "key", 402: "credits", 403: "access", 429: "busy"}


class XDown(Exception):
    """X did not answer. `why`: key, credits, access, busy, query or network."""

    def __init__(self, why: str, said: str = ""):
        super().__init__(f"{why}: {said}")
        self.why, self.said = why, said


def connected() -> bool:
    token = (settings.TWITTER_BEARER_TOKEN or "").strip()
    return len(token) > 20 and not token.startswith("your_")


def accounts() -> List[str]:
    """The whole list, the best first."""
    return [a for a in re.split(r"[\s,@]+", settings.X_NEWS_ACCOUNTS or "") if re.fullmatch(r"\w{1,15}", a)]


async def _redis():
    import redis.asyncio as aioredis
    return aioredis.from_url(settings.REDIS_URL, decode_responses=True)


# ── the money ────────────────────────────────────────────────────────────────

def may_read(cap: float, spent: float, today: int, day: datetime, price: float) -> int:
    """How many more posts may be read today. `spent`: this month, today
    included; `today`: posts read today."""
    left = cap - spent
    days = calendar.monthrange(day.year, day.month)[1] - day.day + 1
    share = 3 * (left + today * price) / days
    return max(0, int(min(left, share - today * price) / price + 1e-9))


async def money(now: Optional[datetime] = None) -> Dict[str, Any]:
    """{"spent", "cap", "today": posts read today, "left": posts that may still be read today}"""
    from app.workers.cost_guard import month_spend
    now = now or datetime.now(timezone.utc)
    spent = (await month_spend())["by"].get("x", 0.0)
    r = await _redis()
    try:
        today = int(await r.get(f"{_KEY}read:{now:%Y-%m-%d}") or 0)
    finally:
        await r.aclose()
    return {"spent": round(spent, 3), "cap": settings.X_MONTHLY_BUDGET_USD, "today": today,
            "left": may_read(settings.X_MONTHLY_BUDGET_USD, spent, today, now, settings.X_POST_USD)}


async def _count(posts: int, users: int = 0) -> None:
    from app.workers.cost_guard import record_spend
    if posts:
        r = await _redis()
        try:
            key = f"{_KEY}read:{datetime.now(timezone.utc):%Y-%m-%d}"
            await r.incrby(key, posts)
            await r.expire(key, 3 * 86400)
        finally:
            await r.aclose()
    if posts or users:
        await record_spend("x", posts * settings.X_POST_USD + users * settings.X_USER_USD)


# ── asking X ─────────────────────────────────────────────────────────────────

async def _get(path: str, params: Dict[str, Any]) -> Dict[str, Any]:
    try:
        async with httpx.AsyncClient(timeout=15, headers={"Authorization": f"Bearer {settings.TWITTER_BEARER_TOKEN.strip()}"}) as client:
            resp = await client.get(f"{API}{path}", params=params)
    except httpx.HTTPError as exc:
        raise XDown("network", type(exc).__name__) from exc
    try:
        body = resp.json()
    except ValueError:
        body = {}
    body = body if isinstance(body, dict) else {}
    if resp.status_code != 200:
        first = (body.get("errors") or [{}])[0]
        said = body.get("detail") or (first.get("message") if isinstance(first, dict) else "") or body.get("title") or resp.text[:160]
        raise XDown(_REFUSALS.get(resp.status_code, "network"), f"{resp.status_code} {said}"[:300])
    return body


def _snowflake(at: datetime) -> int:
    """The id a post of that moment has: X numbers its posts by the clock."""
    return (int(at.timestamp() * 1000) - 1288834974657) << 22


def _posted_at(post_id: Any) -> Optional[str]:
    """The moment of a post, from its id."""
    try:
        ms = (int(post_id) >> 22) + 1288834974657
    except (TypeError, ValueError):
        return None
    return datetime.fromtimestamp(ms / 1000, timezone.utc).replace(microsecond=0).isoformat()


def words_for(symbol: str, name: Optional[str]) -> List[str]:
    """What a post about the company says. X charges for every post, so a word
    that also means something else brings its neighbour along: "Iron" is in
    every post about iron ore, "Iron Mountain" is the company."""
    from app.services.news.news_scanner import _CALLED, _GENERAL
    core = re.sub(r"[^\w&'. -]", "", short_name(name)).strip()
    parts, called = core.split(), [*_CALLED.get(symbol, ()), *_SAID.get(symbol, ())]
    common = _GENERAL | _ORDINARY | _SHARED
    if not parts or symbol in _SAID or max(len(p) for p in parts) < 3 and len(parts) > 1:
        words = []
    elif len(parts) == 1:
        plain = core.lower() in common or len(core) < 3
        words = [core] if not plain else [] if called else [f'"{core} Corp"', f'"{core} Inc"']
    elif len(parts[0]) >= 4 and parts[0].lower() not in common:
        words = [parts[0]]  # "Lockheed Martin" is Lockheed in a headline
    else:
        # As far as the first word that names it, two at least.
        upto = next((i for i, p in enumerate(parts) if i and len(p) >= 3 and p.lower() not in _GENERAL | _ORDINARY | {"jersey", "vegas"}), len(parts) - 1)
        words = [f'"{" ".join(parts[:upto + 1])}"']
    words = called + words
    # A ticker of three letters and more, unless it is a word by itself.
    ticker = symbol.split("-")[0]
    if len(ticker) >= 3 and ticker.lower() not in _WORDS:
        words.append(ticker)
    seen: Dict[str, str] = {}
    for w in words:
        w = f'"{w}"' if re.search(r"[^\w\"]", w) and not w.startswith('"') else w
        seen.setdefault(w.lower().strip('"'), w)
    return list(seen.values())


#: Companies that the posts call by something else than the first words of
#: their name.
_SAID = {"DIS": ("Disney",), "USB": ("US Bancorp",), "CART": ("Instacart",), "GM": ("GM", "General Motors"), "XOM": ("Exxon", "ExxonMobil"),
         "C": ("Citi", "Citigroup"), "CL": ("Colgate",), "UPS": ("UPS",), "MKSI": ("MKS Inc",), "ADM": ("Archer Daniels",), "EL": ("Estee Lauder", "Estée Lauder"),
         "FITB": ("Fifth Third",), "HPQ": ("HP Inc",), "XYZ": ("Block Inc",), "WMB": ("Williams Companies", "Williams Cos"),
         "RKT": ("Rocket Companies",), "NDAQ": ("Nasdaq Inc",), "NWSA": ("News Corp",), "NWS": ("News Corp",), "SO": ("Southern Co", "Southern Company"),
         "AIG": ("AIG",), "UTHR": ("United Therapeutics",), "CF": ("CF Industries",), "CCK": ("Crown Holdings",), "TGTX": ("TG Therapeutics",),
         "IBOC": ("International Bancshares",), "GOOGL": ("Google", "Alphabet"), "GOOG": ("Google", "Alphabet"), "HAS": ("Hasbro",)}
#: First words of company names that other things and people are called by.
_SHARED = set("""johnson morgan charles howard raymond ralph jack henry williams thomson stanley marsh martin walker arthur james jones murphy ryan simon simpson
ross philip phillips hamilton hancock hanover huntington lincoln edwards emerson willis watts parker avery frost duke wells
alaska alaskan boston cincinnati columbia dutch east eastern erie essex illinois manhattan norfolk norwegian portland south southwest southern west western valley
affiliated ally analog apollo arch arrow associated automatic bath bloom bright brown cardinal charter chime choice chord church churchill citizens clean
comfort commerce commercial constellation core cousins crane crown darling eagle elevance essential expand extra fair fidelity fifth first floor fortune
gaming genuine globe globus grand graphic host independence intercontinental invitation iron kite knife live marathon monster option packaging
park performance pinnacle planet principal prosperity prudential public quest range regal regency regions reinsurance republic royal selective silicon
agree celsius dow fox nasdaq news reliance rocket waters jersey vegas sterling tractor universal vail viper vulcan walt hims solstice sprouts matador monolithic permian""".split())
#: Tickers that headlines use as words.
_WORDS = {"all", "are", "best", "big", "bill", "car", "cars", "cart", "cost", "fast", "five", "flex", "gap", "glad", "has", "hood", "hope", "key", "life", "live",
          "love", "low", "main", "many", "man", "met", "net", "new", "now", "open", "peak", "play", "pool", "post", "real", "run", "site", "snap",
          "sun", "team", "tech", "true", "turn", "wish", "cat", "dow", "ice", "mas", "cash", "coin", "gen", "ion", "ever", "ones", "well", "pay",
          "eat", "fun", "job", "nice", "core", "cop", "app", "arm", "act", "aim", "air", "ball", "corn", "dash", "ford", "roll", "pump", "usb",
          "ppl", "spg", "psa", "pcg", "dte", "hig", "tel", "alle", "fair", "fix", "ice", "nov", "dec", "jan", "mar", "apr", "ups"}


def _tokens(text: str) -> List[str]:
    """Cut the way X cuts a post: "C.H. Robinson" is c, h, robinson."""
    import unicodedata
    plain = "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))
    return re.findall(r"[a-z0-9]+", plain.lower())


def names(text: str, symbol: str, words: List[str]) -> bool:
    """Whether a post says one of the words, or the ticker behind a $."""
    if re.search(rf"\${re.escape(symbol)}(?![\w.])", text):
        return True
    said = " " + " ".join(_tokens(text)) + " "
    return any(f" {' '.join(_tokens(w))} " in said for w in words)


def queries(stocks: Dict[str, Optional[str]], who: List[str]) -> List[str]:
    """As few searches as hold all the companies."""
    # What a bank thinks a stock is worth is never told, so it is not paid for.
    tail = ' -"price target" -"target price" -is:retweet -is:reply'
    head = "(" + " OR ".join(f"from:{a}" for a in who) + ") ("
    room = QUERY_CHARS - len(head) - len(tail) - 1
    out, line = [], ""
    for symbol in sorted(stocks):
        for word in words_for(symbol, stocks[symbol]):
            longer = f"{line} OR {word}" if line else word
            if len(longer) > room:
                out.append(head + line + ")" + tail)
                longer = word
            line = longer
    if line:
        out.append(head + line + ")" + tail)
    return out


def _who_key() -> str:
    return f"{_KEY}who:{','.join(sorted(a.lower() for a in accounts()))}"


async def _look_up(who: List[str]) -> Dict[str, Any]:
    """The accounts, with the id of the last post of each. X is changing
    "tweet" to "post" in its names, and refuses a name it does not know."""
    ask = {"usernames": ",".join(who)}
    for field in ("most_recent_tweet_id", "most_recent_post_id"):
        try:
            return await _get("/users/by", {**ask, "user.fields": field})
        except XDown as exc:
            if exc.why != "query":
                raise
    return await _get("/users/by", ask)


async def _kept(r) -> Dict[str, Any]:
    """The accounts as they were last looked up: {"at", "who": {id: account},
    "last": {account: when it last posted}}, or {}."""
    kept = json.loads(await r.get(_who_key()) or "{}")
    return kept if "who" in kept else {}


def read_now(kept: Dict[str, Any]) -> List[str]:
    """Which of the list are read: the first ones that exist and still post.
    One that closed or fell silent gives its place to the next."""
    if not kept:
        return accounts()[:_AT_ONCE]
    at, last = datetime.fromisoformat(kept["at"]), {a.lower(): t for a, t in (kept.get("last") or {}).items()}
    there = {a.lower() for a in kept["who"].values()}
    posting = [a for a in accounts() if a.lower() in there
               and not (last.get(a.lower()) and at - datetime.fromisoformat(last[a.lower()]) > _SILENT)]
    return (posting or accounts())[:_AT_ONCE]


async def authors(r, again: bool = False) -> Dict[str, str]:
    """{author's id: account}. Asked once a week and kept, because X charges
    for a person more than for a post. Accounts change their name, close or
    stop posting, so when each of them last posted is kept with it."""
    kept = await _kept(r)
    if kept and not again and datetime.now(timezone.utc) - datetime.fromisoformat(kept["at"]) < _WHO_AGE:
        return kept["who"]
    try:
        body = await _look_up(accounts())
    except XDown:
        if kept:
            return kept["who"]
        raise
    users = body.get("data") or []
    await _count(0, len(users))
    found = {str(u["id"]): u["username"] for u in users}
    if found:
        await r.set(_who_key(), json.dumps({"at": datetime.now(timezone.utc).isoformat(), "who": found,
                                            "last": {u["username"]: _posted_at(u.get("most_recent_tweet_id") or u.get("most_recent_post_id")) for u in users}}))
    return found


def _clean(text: str) -> str:
    """The post without its links and the marks around it."""
    import html
    return re.sub(r"\s+", " ", re.sub(r"https?://\S+", "", html.unescape(text or ""))).strip(" *•-")


def _post(raw: Dict[str, Any], who: Dict[str, str]) -> Optional[Dict[str, Any]]:
    text = _clean((raw.get("note_tweet") or {}).get("text") or raw.get("text") or "")
    if not text or not raw.get("id"):
        return None
    account = who.get(str(raw.get("author_id")))
    try:
        when = datetime.fromisoformat(str(raw.get("created_at")).replace("Z", "+00:00"))
    except ValueError:
        when = datetime.now(timezone.utc)
    return {"id": str(raw["id"]), "title": text[:400], "summary": "", "published": when, "account": account,
            "source": f"@{account}" if account else "X", "url": f"https://x.com/{account or 'i'}/status/{raw['id']}"}


async def search(query: str, since: int, most: int, r) -> List[Dict[str, Any]]:
    """Posts newer than `since`, the newest first. Counts what they cost."""
    body = await _get("/tweets/search/recent", {
        "query": query, "since_id": str(since), "max_results": max(10, min(100, most)),
        "tweet.fields": "created_at,author_id,note_tweet"})
    raw = body.get("data") or []
    await _count(len(raw))
    if not raw:
        return []
    try:
        who = await authors(r)
    except XDown:
        who = {}
    return [p for p in (_post(x, who) for x in raw) if p]


async def _note(r, ok: bool, why: str = "", said: str = "") -> None:
    await r.set(f"{_KEY}state", json.dumps({"ok": ok, "why": why, "said": said, "at": datetime.now(timezone.utc).isoformat()}))


async def state() -> Dict[str, Any]:
    """How the connection stands, for the admin."""
    r = await _redis()
    try:
        last = json.loads(await r.get(f"{_KEY}state") or "null")
        kept = await _kept(r)
    finally:
        await r.aclose()
    now, who = read_now(kept), sorted(kept.get("who", {}).values())
    there, posted = {a.lower() for a in who}, {a.lower(): t for a, t in (kept.get("last") or {}).items()}
    # Those that would be read, had they not closed or fallen silent.
    passed = accounts()[:accounts().index(now[-1])] if now else []
    return {"connected": connected(), "accounts": now, "known": who, "posted": {a: posted.get(a.lower()) for a in now},
            "dropped": [{"name": a, "posted": posted.get(a.lower()), "gone": a.lower() not in there} for a in passed if a not in now],
            "looked_up": kept.get("at"), "last": last, **(await money())}


async def new_posts(stocks: Dict[str, Optional[str]], now: Optional[datetime] = None) -> List[Dict[str, Any]]:
    """Posts about these companies that were not read before, each with its
    "symbols". [] when there are none, when X is not connected or its share of
    the day is spent. Raises XDown when it did not answer."""
    now = now or datetime.now(timezone.utc)
    if not stocks or not accounts() or not connected() or settings.X_MONTHLY_BUDGET_USD <= 0:
        return []
    r = await _redis()
    try:
        if await r.exists(f"{_KEY}refused"):
            return []
        budget = (await money(now))["left"]
        # X hands over ten posts at least, so fewer than that is nothing.
        if budget < 10:
            return []
        oldest = _snowflake(now - FIRST_LOOK)
        since = max(int(await r.get(f"{_KEY}since") or 0), oldest)
        found: Dict[str, Dict[str, Any]] = {}
        try:
            await authors(r)
            for query in queries(stocks, read_now(await _kept(r))):
                got = await search(query, since, budget, r)
                budget -= len(got)
                found.update({p["id"]: p for p in got})
                if budget < 10:
                    break
        except XDown as exc:
            await _note(r, False, exc.why, exc.said)
            if exc.why in ("key", "credits", "access", "query"):
                await r.set(f"{_KEY}refused", exc.why, ex=_REFUSED_REST)
            raise
        await _note(r, True)
        # Not past the moment this look began: a post that came while the
        # second search ran may belong to the first.
        latest = max((int(i) for i in found), default=0)
        await r.set(f"{_KEY}since", max(since, min(latest, _snowflake(now)) if found else _snowflake(now - _INDEXING)))
        fresh, words = [], {s: words_for(s, name) for s, name in stocks.items()}
        for i, post in found.items():
            if await r.zadd(f"{_KEY}seen", {i: time.time()}, nx=True):
                post["symbols"] = [s for s in stocks if names(post["title"], s, words[s])]
                if post["symbols"]:
                    fresh.append(post)
        await r.zremrangebyscore(f"{_KEY}seen", 0, time.time() - 2 * 86400)
        return sorted(fresh, key=lambda p: p["published"], reverse=True)
    finally:
        await r.aclose()


async def check() -> Dict[str, Any]:
    """The admin's button: the last posts of the accounts, whatever they are
    about, and when each of them last posted. About 12 cents."""
    if not connected():
        return {"ok": False, "why": "no key", "said": "", "posts": []}
    r = await _redis()
    try:
        await r.delete(f"{_KEY}refused")
        try:
            await authors(r, again=True)
            query = "(" + " OR ".join(f"from:{a}" for a in read_now(await _kept(r))) + ") -is:retweet -is:reply"
            got = await search(query, _snowflake(datetime.now(timezone.utc) - timedelta(days=2)), 10, r)
        except XDown as exc:
            await _note(r, False, exc.why, exc.said)
            return {"ok": False, "why": exc.why, "said": exc.said, "posts": []}
        await _note(r, True)
    finally:
        await r.aclose()
    return {"ok": True, "why": "", "said": "", "posts": [{"account": p["account"], "text": p["title"], "at": p["published"].isoformat(), "url": p["url"]} for p in got[:10]]}
