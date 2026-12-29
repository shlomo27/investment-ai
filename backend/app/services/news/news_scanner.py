"""
Unread news of the last two days about a company that people follow.

Three free sources: Yahoo Finance, Google News and Finnhub. Each returns
whatever it has on a ticker, so a headline counts only when

  - it was published in the last two days. For a quiet company the newest one
    can be four days old, and the sixth a month;
  - it is about this company. On one morning six of eight headlines Yahoo gave
    for Chubb were about its competitors or about lists of stocks;
  - it comes from someone who reports. Four headlines in five are commentary,
    which tells of results from two months ago as if they were news. What
    really happens is also reported by a news agency or by the company;
  - it was not read here before, whichever source brought it.

Alerts used to go out on headlines that failed all four.
"""
import asyncio
import hashlib
import logging
import re
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from typing import Any, Dict, List, Optional

import httpx

from app.services.market_data.news_service import _ORDINARY, _TAIL, names_company, short_name

logger = logging.getLogger(__name__)

MAX_AGE = timedelta(days=2)
#: A headline is remembered for longer than it can count as new.
KEEP_SECONDS = 4 * 86400
_READ_KEY = "investment_ai:news_read:"  # + symbol: a sorted set, headline → when

_GOOGLE = "https://news.google.com/rss/search"
_HTTP_HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; InvestmentAI/1.0; research bot)",
    "Accept": "application/rss+xml, application/xml, text/xml, */*",
}

#: Sites that write opinions about stocks and look back at older events.
_COMMENTARY = re.compile(
    r"24/7 wall|zacks|motley fool|fool\.com|\btikr\b|simply ?wall|trefis|insider ?monkey|tipranks|barchart|stocktwits|the ?street\b|"
    r"gurufocus|marketbeat|kiplinger|moneyshow|schaeffer|investorplace|seeking ?alpha|beincrypto|finbold|invezz|fxstreet|tradingview|"
    r"moomoo|quiver|ad hoc news|\bmoby\b|cryptoprowl|prediction markets|stockstory|sykes|wallstreetzen|stocknews|money morning|"
    r"chartmill|talkmarkets|fintel", re.I)

#: What headlines call a company registered under another name.
_CALLED = {
    "GOOGL": ("Google",), "GOOG": ("Google",), "META": ("Facebook", "Instagram", "WhatsApp"), "SPCX": ("SpaceX", "Starlink"),
    "BRK-B": ("Berkshire",), "BRK.B": ("Berkshire",), "VFC": ("VF Corp",), "MMM": ("3M",), "JNJ": ("J&J",), "TSM": ("TSMC",),
    "HPE": ("HPE",), "PG": ("P&G",), "BMY": ("Bristol Myers", "Bristol-Myers"), "PM": ("Philip Morris",), "WBD": ("Warner Bros",),
}
#: Words of a company's name that by themselves name nobody.
_GENERAL = _ORDINARY | _TAIL | {
    "advanced", "aerospace", "airlines", "allied", "applied", "arts", "atlantic", "auto", "automotive", "bank", "bancshares", "beauty",
    "biosciences", "boston", "brands", "building", "business", "capital", "care", "chemical", "chemicals", "cities", "city", "communications",
    "consolidated", "consumer", "credit", "data", "defense", "delta", "depot", "design", "devices", "discover", "discovery", "dollar",
    "eastern", "electric", "electronic", "electronics", "engineering", "entertainment", "environmental", "equity", "estate", "exchange",
    "exploration", "express", "federal", "financial", "foods", "freight", "garden", "health", "healthcare", "home", "homes", "hotels",
    "insurance", "instruments", "interactive", "investment", "laboratories", "life", "logistics", "machines", "management", "marine",
    "market", "markets", "materials", "media", "medical", "micro", "mining", "mobile", "motor", "motors", "natural", "network", "networks",
    "northern", "northwest", "nuclear", "oil", "old", "pacific", "partners", "payments", "petroleum", "power", "products", "properties",
    "property", "raymond", "real", "realty", "regional", "rental", "resources", "restaurants", "resorts", "retail", "science", "sciences",
    "scientific", "semiconductor", "semiconductors", "service", "services", "software", "solutions", "solar", "space", "steel", "storage",
    "stores", "street", "supply", "surgical", "technology", "texas", "tools", "tower", "travel", "trust", "utilities", "virginia", "warner",
    "waste", "water", "western", "wholesale", "works", "world", "york",
}


def about(title: str, symbol: str, name: Optional[str], first: Optional[str] = None) -> bool:
    """Whether a headline is about this company. `first`: the first ticker
    the source ties it to. Lenient, because a model reads what passes."""
    if first == symbol or names_company(title, symbol, name):
        return True
    if len(symbol) >= 2 and re.search(rf"(?<![\w.]){re.escape(symbol)}(?![\w.-])", title):
        return True
    core = short_name(name)
    words = [w for w in core.split() if len(w) >= 4 and w.lower() not in _GENERAL]
    if " " in core:
        words.append(core.replace(" ", ""))  # "Exxon Mobil" is written ExxonMobil
    return any(re.search(rf"(?<!\w){re.escape(w)}(?!\w)", title, re.I) for w in (*_CALLED.get(symbol, ()), *words))


def is_news(title: str, source: Optional[str], symbol: str, name: Optional[str], first: Optional[str] = None) -> bool:
    return not _COMMENTARY.search(source or "") and about(title, symbol, name, first)


# ── sources ──────────────────────────────────────────────────────────────────

def _article(title: Any, url: Any, source: Any, published: Optional[datetime], summary: Any = "", first: Optional[str] = None) -> Optional[Dict]:
    """One headline, or None when it says neither what nor when."""
    if not (title and url and published):
        return None
    return {"title": str(title).strip()[:300], "url": str(url), "source": str(source or "").strip()[:60],
            "published": published.astimezone(timezone.utc), "summary": str(summary or "").strip()[:400], "first": first}


async def _yahoo(symbol: str) -> List[Optional[Dict]]:
    from app.services.market_data.yahoo_access import headlines
    return [_article(x.get("title"), x.get("link"), x.get("publisher") or "Yahoo Finance",
                     datetime.fromtimestamp(x["providerPublishTime"], timezone.utc) if x.get("providerPublishTime") else None,
                     first=(x.get("relatedTickers") or [None])[0])
            for x in await asyncio.to_thread(headlines, symbol)]


async def _google(symbol: str, name: Optional[str]) -> List[Optional[Dict]]:
    core = _CALLED.get(symbol, (short_name(name),))[0]
    query = f'"{core}" (stock OR shares)' if len(core) >= 3 and core.lower() not in _ORDINARY else f"{core} {symbol} stock".strip()
    async with httpx.AsyncClient(timeout=10, headers=_HTTP_HEADERS) as client:
        r = await client.get(_GOOGLE, params={"q": f"{query} when:2d", "hl": "en-US", "gl": "US", "ceid": "US:en"})
        r.raise_for_status()
    out = []
    for item in ET.fromstring(r.text).findall(".//item"):
        source = (item.findtext("source") or "Google News").strip()
        try:
            when = parsedate_to_datetime(item.findtext("pubDate") or "")
        except (TypeError, ValueError):
            when = None
        out.append(_article((item.findtext("title") or "").removesuffix(f" - {source}"), item.findtext("link"), source, when))
    return out


async def _finnhub(symbol: str) -> List[Optional[Dict]]:
    from app.services.market_data.finnhub_service import get_finnhub_service
    return [_article(x["title"], x.get("url"), x.get("source"), datetime.fromisoformat(x["published_at"]) if x.get("published_at") else None, x.get("summary"))
            for x in await get_finnhub_service().get_news(symbol, MAX_AGE.days)]


def _same(title: str) -> str:
    """One story under one key, however the source writes its headline."""
    return hashlib.md5(" ".join(re.findall(r"[a-z0-9]+", title.lower())[:14]).encode()).hexdigest()[:16]


async def recent(symbol: str, name: Optional[str]) -> List[Dict]:
    """Headlines of the last two days about the company, the newest first."""
    every: List[Dict] = []
    for got in await asyncio.gather(_yahoo(symbol), _google(symbol, name), _finnhub(symbol), return_exceptions=True):
        if isinstance(got, BaseException):
            logger.warning(f"[news] {symbol}: a source failed: {type(got).__name__}: {str(got)[:120]}")
        else:
            every += [a for a in got if a]
    # Finnhub signs commentary that Yahoo carries with "Yahoo". By its title it
    # is recognised from the source that names the real author.
    opinions = {_same(a["title"]) for a in every if _COMMENTARY.search(a["source"])}
    oldest = datetime.now(timezone.utc) - MAX_AGE
    found: Dict[str, Dict] = {}
    for a in every:
        key = _same(a["title"])
        if a["published"] >= oldest and key not in opinions and is_news(a["title"], a["source"], symbol, name, a["first"]):
            kept = found.setdefault(key, a)
            kept["summary"] = kept["summary"] or a["summary"]
    return sorted(found.values(), key=lambda a: a["published"], reverse=True)


# ── what was read ────────────────────────────────────────────────────────────

async def unread(symbol: str, name: Optional[str], redis_client) -> List[Dict]:
    """Recent headlines not read here before. The first look at a stock, or
    the first in days, only learns where it stands and returns nothing: after
    a pause every followed stock sent an alert about old news at once."""
    key = _READ_KEY + symbol
    looked_before = await redis_client.exists(key)
    found = await recent(symbol, name)
    if not looked_before:
        await mark_read(symbol, found, redis_client)
        return []
    await mark_read(symbol, [], redis_client)
    known = {m.decode() if isinstance(m, bytes) else m for m in await redis_client.zrange(key, 0, -1)}
    return [a for a in found if _same(a["title"]) not in known]


async def mark_read(symbol: str, articles: List[Dict], redis_client) -> None:
    key, now = _READ_KEY + symbol, time.time()
    await redis_client.zadd(key, {"looked": now, **{_same(a["title"]): now for a in articles}})
    await redis_client.zremrangebyscore(key, 0, now - KEEP_SECONDS)
    await redis_client.expire(key, KEEP_SECONDS)
