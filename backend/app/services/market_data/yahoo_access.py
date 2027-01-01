"""One lasting identity with Yahoo Finance, for the figures only it has.

The analysts' targets, forward P/E, short interest and the next earnings date
need a cookie and a key ("crumb"). Two things kept them from every analysis:

  - Yahoo refuses a request that names a browser it does not come from (429 on
    the very first one). yfinance and our own calls all claimed to be Chrome.
  - yfinance asks for a new key again and again, which is refused too, and
    then uses the words "Too Many Requests" as if they were the key.

So here one plain identity is opened once, kept across restarts, and replaced
only when Yahoo no longer accepts it. Without a target the committee can never
approve a rising stock, so this decides whether it can work at all.
"""
from __future__ import annotations

import json
import threading
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

import requests
import structlog

logger = structlog.get_logger(__name__)

HEADERS = {"User-Agent": "Mozilla/5.0"}
COOKIE_URL = "https://fc.yahoo.com"
CRUMB_URL = "https://query1.finance.yahoo.com/v1/test/getcrumb"
SUMMARY_URL = "https://query2.finance.yahoo.com/v10/finance/quoteSummary/{symbol}"
QUOTE_URL = "https://query1.finance.yahoo.com/v7/finance/quote"
SEARCH_URL = "https://query2.finance.yahoo.com/v1/finance/search"
REDIS_KEY = "investment_ai:yahoo:identity"
KEEP_SECONDS = 14 * 86400
#: After a refusal nobody asks again for this long.
QUIET_SECONDS = 600
INFO_MODULES = ("summaryProfile", "defaultKeyStatistics", "summaryDetail", "financialData", "price")

_lock = threading.Lock()
_identity: Optional[Tuple[requests.Session, str]] = None
_quiet_until = 0.0


def share_with_yfinance() -> None:
    """yfinance is still used for prices. It sends its own name whatever the
    session says, and any refusal, even of an unknown ticker, sends it for a
    new key. It gets this identity instead, or none: prices need no key."""
    from yfinance.data import YfData

    def ours(self, proxy=None, timeout=30):
        with _lock:
            who = _open()
        cookie = next(iter(who[0].cookies), None) if who else None
        return cookie or requests.cookies.create_cookie("A3", ""), who[1] if who else None, "basic"

    YfData.user_agent_headers = dict(HEADERS)
    YfData._get_cookie_and_crumb = ours
    YfData._set_cookie_strategy = lambda self, strategy, have_lock=False: None


share_with_yfinance()


def _redis():
    import redis
    from app.core.config import settings
    return redis.from_url(settings.REDIS_URL, socket_timeout=3, socket_connect_timeout=3)


def _session(cookies: Dict[str, str]) -> requests.Session:
    s = requests.Session()
    s.headers.update(HEADERS)
    s.cookies.update(cookies)
    return s


def _open() -> Optional[Tuple[requests.Session, str]]:
    """The kept identity, or a new one. Called with the lock held."""
    global _identity, _quiet_until
    if _identity is not None:
        return _identity
    try:
        raw = _redis().get(REDIS_KEY)
        kept = json.loads(raw) if raw else None
    except Exception:
        kept = None
    if kept:
        _identity = (_session(kept["cookies"]), kept["crumb"])
        return _identity
    if time.time() < _quiet_until:
        return None
    s = _session({})
    try:
        s.get(COOKIE_URL, timeout=10, allow_redirects=False)  # answers 404, with the cookie
        r = s.get(CRUMB_URL, timeout=10)
        crumb = r.text.strip()
        ok = r.status_code == 200 and 0 < len(crumb) <= 40 and " " not in crumb and "<" not in crumb
    except Exception as exc:
        logger.warning("Yahoo identity failed", error=str(exc)[:120])
        ok, r = False, None
    if not ok:
        _quiet_until = time.time() + QUIET_SECONDS
        logger.warning("Yahoo gave no key", status=getattr(r, "status_code", None))
        return None
    _identity = (s, crumb)
    try:
        _redis().set(REDIS_KEY, json.dumps({"cookies": requests.utils.dict_from_cookiejar(s.cookies), "crumb": crumb}), ex=KEEP_SECONDS)
    except Exception:
        pass
    return _identity


def _forget(used: Tuple[requests.Session, str]) -> None:
    global _identity
    if _identity is used:
        _identity = None
        try:
            _redis().delete(REDIS_KEY)
        except Exception:
            pass


def summary(symbol: str, modules: str) -> Optional[Dict[str, Any]]:
    """Yahoo's own record of a company, or None. Blocking: call it in a thread."""
    global _quiet_until
    for attempt in range(2):
        with _lock:
            who = _open()
        if who is None:
            return None
        try:
            r = who[0].get(SUMMARY_URL.format(symbol=symbol), params={"modules": modules, "crumb": who[1]}, timeout=15)
        except Exception as exc:
            logger.warning("Yahoo summary failed", symbol=symbol, error=str(exc)[:120])
            return None
        if r.status_code == 200:
            return ((r.json().get("quoteSummary") or {}).get("result") or [None])[0]
        if r.status_code in (401, 403) and attempt == 0:
            with _lock:
                _forget(who)
            continue
        if r.status_code != 404:
            logger.warning("Yahoo summary refused", symbol=symbol, status=r.status_code)
        return None
    return None


def market_caps(symbols: List[str]) -> Dict[str, float]:
    """What companies are worth on the market in dollars, all classes of their
    shares together. Blocking: call it in a thread. Empty, or without some of
    them, when Yahoo does not answer."""
    out: Dict[str, float] = {}
    for i in range(0, len(symbols), 100):
        with _lock:
            who = _open()
        if who is None:
            break
        try:
            r = who[0].get(QUOTE_URL, params={"symbols": ",".join(symbols[i:i + 100]), "fields": "marketCap", "crumb": who[1]}, timeout=20)
            r.raise_for_status()
            out.update({q["symbol"]: float(q["marketCap"]) for q in (r.json().get("quoteResponse") or {}).get("result") or [] if q.get("marketCap")})
        except Exception as exc:
            logger.warning("Yahoo market values failed", first=symbols[i], error=str(exc)[:120])
    return out


def headlines(symbol: str) -> List[Dict[str, Any]]:
    """Yahoo's newest headlines on a ticker. Blocking: call it in a thread.
    Not through yfinance: it keeps its first answer for as long as the process
    lives, so the news of the day it started came back again and again."""
    with _lock:
        who = _open()
    r = (who[0] if who else _session({})).get(SEARCH_URL, params={"q": symbol, "quotesCount": 0, "newsCount": 20}, timeout=15)
    r.raise_for_status()
    return r.json().get("news") or []


def _raw(v: Any) -> Any:
    return v.get("raw") if isinstance(v, dict) else v


def info(symbol: str) -> Dict[str, Any]:
    """One flat record under the names yfinance uses, plus the next earnings
    date. Empty when Yahoo does not answer."""
    got = summary(symbol, ",".join((*INFO_MODULES, "calendarEvents"))) or {}
    out = {k: _raw(v) for m in INFO_MODULES for k, v in (got.get(m) or {}).items() if _raw(v) is not None and not isinstance(_raw(v), (dict, list))}
    earnings = (got.get("calendarEvents") or {}).get("earnings") or {}
    dates = [x for x in map(_raw, earnings.get("earningsDate") or []) if x]
    if dates:
        out["earningsDate"] = datetime.fromtimestamp(dates[0], timezone.utc).date().isoformat()
    if _raw(earnings.get("earningsAverage")) is not None:
        out["earningsAverage"] = _raw(earnings["earningsAverage"])
    return out


def target_history(symbol: str) -> List[Dict[str, Any]]:
    """Every price target an analyst published, with its day. Oldest first."""
    rows = ((summary(symbol, "upgradeDowngradeHistory") or {}).get("upgradeDowngradeHistory") or {}).get("history") or []
    out = [{"day": datetime.fromtimestamp(x["epochGradeDate"], timezone.utc).date().isoformat(), "firm": x.get("firm") or "",
            "target": float(x["currentPriceTarget"]), "grade": x.get("toGrade") or ""}
           for x in sorted(rows, key=lambda x: x.get("epochGradeDate") or 0) if x.get("epochGradeDate") and (x.get("currentPriceTarget") or 0) > 0]
    return out
