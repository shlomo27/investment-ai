"""
The chart of one stock with its indicators, for its technical analysis on the
list and on the watchlist: averages, Bollinger bands, Fibonacci levels, volume,
RSI and MACD, by the usual formulas, so that the numbers are those of any other
site.

Free: prices and arithmetic. No signal and no score, which eight years of tests
showed to say nothing about what comes next. The old reading, with a signal, is
agents/technical/agent.py.

  read     one stock, from its daily bars. No network.
  of       by symbol, at most a quarter of an hour old
"""
import asyncio
import json
from typing import Any, Dict, List, Optional

import pandas as pd
import structlog

logger = structlog.get_logger(__name__)

KEEP_SECONDS = 900
SESSIONS = 90  # on the chart
_reading: Dict[str, asyncio.Lock] = {}


def read(bars: List[Dict[str, Any]], until: str = "9999") -> Optional[Dict[str, Any]]:
    """`bars`: daily, oldest first, adjusted for splits. An indicator that needs
    more days than there are is left out.

    The lines go on to the last of the bars, which may be a session that is
    still open. The single numbers are of the last close up to `until`, the one
    that the words beside the chart speak of (situation.py): on one screen, one
    price and one average."""
    if len(bars) < 5:
        return None
    at = max((i for i, b in enumerate(bars) if b["date"] <= until), default=len(bars) - 1)
    close = pd.Series([float(b["close"]) for b in bars])

    def ema(x: pd.Series, n: int) -> pd.Series:
        return x.ewm(span=n, adjust=False, min_periods=n).mean()

    def wilder(x: pd.Series) -> pd.Series:
        return x.ewm(alpha=1 / 14, adjust=False, min_periods=14).mean()

    def shown(x: pd.Series, digits: int = 2) -> List[Dict[str, Any]]:
        return [{"date": bars[i]["date"], "value": round(float(v), digits)}
                for i, v in x.iloc[-SESSIONS:].items() if pd.notna(v)]

    mean = {n: close.rolling(n).mean() for n in (20, 50, 200)}
    band = 2 * close.rolling(20).std(ddof=0)
    move = close.diff()
    gain, loss = wilder(move.clip(lower=0)), wilder(-move.clip(upper=0))
    rsi = 100 * gain / (gain + loss)
    macd = ema(close, 12) - ema(close, 26)
    signal = ema(macd, 9)
    lines = {
        "ma20_series": shown(mean[20]), "ma50_series": shown(mean[50]), "ma200_series": shown(mean[200]),
        "bb_upper_series": shown(mean[20] + band), "bb_lower_series": shown(mean[20] - band),
        "rsi_series": shown(rsi, 1), "macd_series": shown(macd - signal, 4),
    }

    top, bottom = max(float(b["high"]) for b in bars[-SESSIONS:]), min(float(b["low"]) for b in bars[-SESSIONS:])

    def last(x: pd.Series, digits: int = 2) -> Optional[float]:
        return round(float(x.iloc[at]), digits) if pd.notna(x.iloc[at]) else None

    return {
        "as_of": bars[at]["date"], "current_price": last(close),
        "price_history": [{**{k: round(float(b[k]), 2) for k in ("open", "high", "low", "close")}, "date": b["date"], "volume": int(b["volume"])}
                          for b in bars[-SESSIONS:]],
        **lines,
        # How far back down the price would be from the highest of these days to the lowest.
        "fibonacci_levels": {f"level_{n}": round(top - n / 1000 * (top - bottom), 2) for n in (236, 382, 500, 618, 786)} if top > bottom else None,
        "rsi_14": last(rsi, 1),
        "macd": last(macd), "macd_signal": last(signal), "macd_histogram": last(macd - signal, 4),
        "ma_20": last(mean[20]), "ma_50": last(mean[50]), "ma_200": last(mean[200]),
    }


async def of(symbol: str) -> Optional[Dict[str, Any]]:
    """The reading of a US stock. None when its prices did not come."""
    import redis.asyncio as aioredis
    from app.core.config import settings
    from app.services.market_data.alpaca_service import get_alpaca_service
    from app.services.situation import session_day
    day = session_day().isoformat()
    key = f"investment_ai:chart_reading:3:{day}:{symbol}"
    r = aioredis.from_url(settings.REDIS_URL)
    try:
        async with _reading.setdefault(symbol, asyncio.Lock()):  # many may open one stock at once: one reading serves them
            raw = await r.get(key)
            if raw:
                return json.loads(raw)
            bars = (await get_alpaca_service().get_bars_multi([symbol], days=400)).get(symbol) or []
            got = read(bars, day)
            if got is None:
                logger.warning("no chart for this stock", symbol=symbol, bars=len(bars))
                return None
            await r.set(key, json.dumps(got), ex=KEEP_SECONDS)
            return got
    finally:
        await r.aclose()
