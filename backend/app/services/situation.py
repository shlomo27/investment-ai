"""Where a stock stands on its chart, and what followed when others stood there.

Not a score and not a signal: over eight years neither the technical score nor
any of some 150 indicators told the stocks that would rise from the others.
What is true can still be said: which side of its long average the price is
on, the nearest support and resistance, what it has just done there, and how
many of 100 stocks that did the same were higher three months later.

  read     one stock, from its daily bars. No network, no model.
  falls    the days of the last month on which it fell hard. No network.
  of       many stocks, by the last close, kept until the next one
"""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List, Optional
from zoneinfo import ZoneInfo

import numpy as np
import structlog

logger = structlog.get_logger()

LONG = 200              # sessions of the long average
WINDOW, SKIP = 60, 6    # a level is the low or high of 60 sessions, not counting the last 6
NEAR, BEYOND = 0.01, 0.01
RECENT = 10             # an event is told for this many sessions
MIN_BARS = 260
#: A fall in one day that is worth a mark, and for how many sessions back: as
#: long as a list of the month lasts.
FALL, FALL_DAYS = 0.10, 23

#: Of 100 stocks in the same situation, how many were higher three months
#: later. Every Friday from January 2019 to September 2026, all the S&P 500 and
#: S&P 400 stocks of that day, read by `read` below. (event, zone): (rose, cases)
PAST: Dict[tuple, tuple] = {
    (None, "bull"): (56, 129593),
    (None, "bear"): (59, 97444),
    ("touches_resistance", "bull"): (55, 20470),
    ("breaks_resistance", "bull"): (55, 18507),
    ("breaks_support", "bear"): (61, 12429),
    ("touches_support", "bear"): (59, 11541),
    ("enters_bull", "bull"): (57, 5630),
    ("enters_bear", "bear"): (60, 5207),
    ("touches_support", "bull"): (60, 4097),
    ("back_below_resistance", "bull"): (58, 3460),
    ("touches_resistance", "bear"): (53, 2740),
    ("back_above_support", "bear"): (60, 2716),
    ("back_above_support", "bull"): (60, 1244),
    ("breaks_support", "bull"): (66, 1218),
    ("breaks_resistance", "bear"): (44, 1151),
    ("back_below_resistance", "bear"): (53, 1046),
}
#: Any stock on any of those days.
PAST_ANY = 57


def _first(m: np.ndarray, k: int) -> np.ndarray:
    """Days of `m` without another in the k sessions before."""
    out = m.copy()
    for i in np.where(m)[0]:
        out[i] = not m[max(0, i - k):i].any()
    return out


def read(bars: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """`bars`: daily, oldest first, adjusted for splits. None: too short."""
    if len(bars) < MIN_BARS:
        return None
    bars = bars[-MIN_BARS:]
    h, low, c = (np.array([b[k] for b in bars], dtype=float) for k in ("high", "low", "close"))
    n = len(c)
    # The last sessions only: far enough back for an event of ten days ago
    # that must not have happened in the twenty before it.
    span = RECENT + 21
    days = np.arange(n - span, n)
    total = np.concatenate([[0.0], np.cumsum(c)])
    average = (total[days + 1] - total[days + 1 - LONG]) / LONG
    floor = np.array([low[d - WINDOW - SKIP + 1:d - SKIP + 1].min() for d in days])
    roof = np.array([h[d - WINDOW - SKIP + 1:d - SKIP + 1].max() for d in days])
    px, hi, lo = c[days], h[days], low[days]
    above = px > average
    now, price = span - 1, float(px[-1])

    def crossed(side: np.ndarray) -> np.ndarray:
        return np.array([i >= 20 and side[i] and not side[i - 20:i].any() for i in range(span)])

    # The later one is told; on the same day, the first of these.
    found = {
        "breaks_support": (_first(px < floor * (1 - BEYOND), 20), floor),
        "breaks_resistance": (_first(px > roof * (1 + BEYOND), 20), roof),
        "enters_bull": (crossed(above), average),
        "enters_bear": (crossed(~above), average),
        "touches_support": (_first((lo <= floor * (1 + NEAR)) & (px >= floor), 10), floor),
        "touches_resistance": (_first((hi >= roof * (1 - NEAR)) & (px <= roof), 10), roof),
    }
    event, at, level = None, -1, None
    for name, (when, line) in found.items():
        hits = [int(i) for i in np.where(when)[0] if i > now - RECENT]
        if hits and hits[-1] > at:
            event, at, level = name, hits[-1], float(line[hits[-1]])
    zone = "bull" if above[-1] else "bear"
    # What has been undone since is not told as if it still stood.
    if event == "breaks_support" and price >= level or event == "breaks_resistance" and price <= level:
        back = px >= level if event == "breaks_support" else px <= level
        event = "back_above_support" if event == "breaks_support" else "back_below_resistance"
        at = int(np.where(~back)[0][-1]) + 1  # the day it returned
    elif event == "touches_support" and not level <= price <= level * 1.05 or \
            event == "touches_resistance" and not level * 0.95 <= price <= level or \
            event == "enters_bull" and zone == "bear" or event == "enters_bear" and zone == "bull":
        event = None

    def off(x: Optional[float]) -> Optional[Dict[str, float]]:
        return {"price": round(x, 2), "away_pct": round((x / price - 1) * 100, 1)} if x else None

    year_low, year_high = float(low[-252:].min()), float(h[-252:].max())
    support = float(floor[-1]) if floor[-1] < price else year_low if year_low < price else None
    resistance = float(roof[-1]) if roof[-1] > price else year_high if year_high > price * 1.002 else None
    rose, cases = PAST.get((event, zone)) or PAST.get((None, zone)) or (None, 0)
    return {
        "as_of": str(bars[-1]["date"]), "price": round(price, 2), "zone": zone,
        "average": off(float(average[-1])), "support": off(support), "resistance": off(resistance),
        "event": event, "event_day": str(bars[n - span + at]["date"]) if event else None,
        "event_level": round(level, 2) if event else None,
        "past": {"rose": rose, "any": PAST_ANY, "cases": cases, "own": (event, zone) in PAST} if rose is not None else None,
    }


def falls(bars: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """The days on which it closed 10% or more below the close before."""
    last = bars[-FALL_DAYS - 1:]
    return [{"day": str(b["date"]), "pct": round((b["close"] / a["close"] - 1) * 100, 1)}
            for a, b in zip(last, last[1:]) if a["close"] and b["close"] / a["close"] - 1 <= -FALL]


# ── many stocks, once per session ────────────────────────────────────────────

def session_day(now: Optional[datetime] = None) -> date:
    """The last weekday whose New York session is over. A holiday reads as a
    session, which only means that the same bars are asked for once more."""
    ny = (now or datetime.now(timezone.utc)).astimezone(ZoneInfo("America/New_York"))
    day = ny.date() if (ny.hour, ny.minute) >= (16, 20) else ny.date() - timedelta(days=1)
    while day.weekday() > 4:
        day -= timedelta(days=1)
    return day


async def of(symbols: Iterable[str]) -> Dict[str, Dict[str, Any]]:
    """The situation of each at the last close. Left out: no year of prices,
    or listed outside the US."""
    import redis.asyncio as aioredis
    from app.core.config import settings
    from app.services.market_data.alpaca_service import get_alpaca_service
    names = sorted({s for s in symbols if s and not s.endswith(".TA")})
    if not names:
        return {}
    day = session_day()
    out: Dict[str, Dict[str, Any]] = {}
    r = aioredis.from_url(settings.REDIS_URL)
    try:
        key = f"investment_ai:situation:2:{day}:"
        for s, raw in zip(names, await r.mget([key + s for s in names])):
            if raw:
                out[s] = json.loads(raw)
        missing = [s for s in names if s not in out]
        if missing:
            feed = get_alpaca_service()

            async def until(names: List[str], days: int, adjustment: str) -> Dict[str, List[Dict[str, Any]]]:
                got = await feed.get_bars_multi(names, days=days, adjustment=adjustment)
                return {s: [b for b in got.get(s) or [] if b["date"] <= day.isoformat()] for s in names}
            bars = await until(missing, 400, "split")
            # A large dividend, or a part of the company given to its owners,
            # also takes 10% off a price, and no one has lost anything by it.
            doubtful = [s for s in missing if falls(bars[s])]
            whole = await until(doubtful, 60, "all") if doubtful else {}
            for s in missing:
                out[s] = (read(bars[s]) if bars[s] else None) or {}
                if out[s]:
                    out[s]["falls"] = falls(whole.get(s) or [])
                # Nothing at all is a feed that did not answer: asked again soon.
                answered = bool(bars[s]) and (s not in whole or bool(whole[s]))
                await r.set(key + s, json.dumps(out[s]), ex=4 * 86400 if answered else 600)
    finally:
        await r.aclose()
    return {s: x for s, x in out.items() if x}
