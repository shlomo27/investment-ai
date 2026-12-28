"""The system against the market: is it better than just buying the index?

The same sum goes into every buy call of the system on the next morning, and
into the S&P 500 on that same morning. Both are valued today. So neither side
gains from being invested longer, or from the days it happened to buy on.

Only stocks the system chose itself count, each once per 30 days; the rule is
the one of the published record (performance_service.settle).
"""
from __future__ import annotations

import asyncio
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

import numpy as np

from app.services.quality_tests import Series, _utc, summary

COST_PCT = 0.1      # of the sum, when buying, both sides
#: Every call is still held, so calls made weeks apart share the same market.
#: They are counted as one period per quarter when asking whether a gap is luck.
PERIOD_WEEKS = 13
#: A few stocks without prices are normal. More than this share means that the
#: price feed failed, and a result from the rest would look whole and be wrong.
MOST_MISSING = 0.1


class NoPrices(RuntimeError):
    """The price feed did not answer for enough of the stocks."""


def play(call: Dict[str, Any], s: Series, spy: Series) -> Optional[Dict[str, Any]]:
    """What one call is worth on every day since, in percent, and the index
    bought on the same morning."""
    # Before 09:30 New York the same day's open is still ahead.
    at = call["at"]
    first = at.date() if (at.hour, at.minute) < (13, 30) else at.date() + timedelta(days=1)
    i = int(np.searchsorted(s.dates, first.isoformat()))
    if i >= len(s.dates) or (date.fromisoformat(str(s.dates[i])) - first).days > 7 or not s.o[i]:
        return None
    # Bought out or delisted since: worth its last price on that day, and the
    # index is taken to the same day.
    a, b = str(s.dates[i]), str(s.dates[-1])
    m, n = int(np.searchsorted(spy.dates, a)), int(np.searchsorted(spy.dates, b))
    if m >= len(spy.dates) or n >= len(spy.dates) or spy.dates[m] != a or spy.dates[n] != b:
        return None
    # On the index's days: a stock whose trading was halted keeps its price.
    seen = np.searchsorted(s.dates, spy.dates[m:n + 1], side="right") - 1
    paid = 1 - COST_PCT / 100
    return {"symbol": call["symbol"], "from": a,
            "ours": (paid * s.c[seen] / s.o[i] - 1) * 100, "index": (paid * spy.c[m:n + 1] / spy.o[m] - 1) * 100}


def _average(trades: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    if not trades:
        return None
    return {"ours": round(float(np.mean([t["ours"][-1] for t in trades])), 1),
            "index": round(float(np.mean([t["index"][-1] for t in trades])), 1), "calls": len(trades)}


def tally(trades: List[Dict[str, Any]], days: List[str]) -> Optional[Dict[str, Any]]:
    """The average call against the average of the index bought beside it, now
    and on every day on the way: of the calls made by then."""
    if not trades:
        return None
    place = {d: k for k, d in enumerate(days)}
    ours, index, made = np.zeros(len(days)), np.zeros(len(days)), np.zeros(len(days))
    for t in trades:
        k = place[t["from"]]
        made[k:] += 1
        for total, path in ((ours, t["ours"]), (index, t["index"])):
            total[k:k + len(path)] += path
            total[k + len(path):] += path[-1]
    gap = [float(t["ours"][-1] - t["index"][-1]) for t in trades]
    quarter = [str(date.fromisoformat(t["from"]).toordinal() // 7 // PERIOD_WEEKS) for t in trades]
    months: Dict[str, List[Dict[str, Any]]] = {}
    for t in trades:
        months.setdefault(t["from"][:7], []).append(t)
    step = max(1, len(days) // 120)
    keep = sorted(set(range(0, len(days), step)) | {len(days) - 1})
    return {**_average(trades), "won": sum(g > 0 for g in gap), "gap": summary(gap, quarter),
            "line": [{"day": days[k], "ours": round(float(ours[k] / made[k]), 2), "index": round(float(index[k] / made[k]), 2)}
                     for k in keep if made[k]],
            "months": [{"month": m, **_average(g)} for m, g in sorted(months.items())]}


def after(trade: Dict[str, Any], days: List[str], ahead: int, today: date) -> Optional[Dict[str, float]]:
    """The same trade as it stood `ahead` days after the purchase, or None if
    that is still to come. `days`: the index's, as in tally."""
    due = date.fromisoformat(trade["from"]) + timedelta(days=ahead)
    if due >= today:
        return None
    first = int(np.searchsorted(days, trade["from"]))
    k = min(int(np.searchsorted(days, due.isoformat(), side="right")) - 1 - first, len(trade["ours"]) - 1)
    return {"ours": float(trade["ours"][k]), "index": float(trade["index"][k])}


async def load_prices(names: List[str], span: int, adjustment: str = "all",
                      asof: Optional[Dict[str, str]] = None) -> Dict[str, Series]:
    """Daily bars of all the names and SPY, asked for a second time where the
    first brought nothing: a batch refused by the feed's rate limit comes back
    empty, not as an error. `asof`: for a company renamed or taken off the
    market since, a day on which the ticker was its own."""
    from app.services.market_data.alpaca_service import get_alpaca_service
    bars: Dict[str, Series] = {}
    asof = asof or {}
    for attempt in range(2):
        left = sorted(({*names, "SPY"}) - set(bars))
        if not left:
            break
        if attempt:
            await asyncio.sleep(3)
        for when in sorted({asof.get(s, "") for s in left}):
            group = [s for s in left if asof.get(s, "") == when]
            for i in range(0, len(group), 60):
                got = await get_alpaca_service().get_bars_multi(group[i:i + 60], days=span, adjustment=adjustment, asof=when or None)
                bars.update({s: Series(b) for s, b in got.items() if b})
    missing = [s for s in names if s not in bars]
    if "SPY" not in bars or len(missing) > max(3, MOST_MISSING * len(names)):
        raise NoPrices(f"prices for {len(names) - len(missing)} of {len(names)} stocks"
                       + ("" if "SPY" in bars else ", none for the S&P 500"))
    return bars


async def wrong_prices(calls: List[Dict[str, Any]], span: int) -> List[Dict[str, Any]]:
    """Calls whose stored price the stock did not trade near. The price must
    lie within the range of that day and the session before it, give or take
    3%. This comparison does not use the stored price; the published 30-day
    results do."""
    from app.services.market_data.alpaca_service import get_alpaca_service
    names, bars = sorted({c["symbol"] for c in calls}), {}
    for i in range(0, len(names), 60):
        got = await get_alpaca_service().get_bars_multi(names[i:i + 60], days=span, adjustment="raw")
        bars.update({s: Series(b) for s, b in got.items() if b})
    out = []
    for c in calls:
        s = bars.get(c["symbol"])
        if s is None or not c.get("price"):
            continue
        k = int(np.searchsorted(s.dates, c["at"].date().isoformat(), side="right"))
        low, high = s.l[max(0, k - 2):k], s.h[max(0, k - 2):k]
        if len(low) and not low.min() * 0.97 <= c["price"] <= high.max() * 1.03:
            out.append({"symbol": c["symbol"], "day": c["at"].date().isoformat(), "stored": round(float(c["price"]), 2),
                        "low": round(float(low.min()), 2), "high": round(float(high.max()), 2)})
    return out


async def run(db, start: Optional[date] = None, end: Optional[date] = None) -> Dict[str, Any]:
    """Calls made from `start` to `end`, both included; all of them by default."""
    from sqlalchemy import select
    from app.db.models.recommendation import Recommendation as R, RecommendationType as T
    from app.services.performance_service import NOT_CHOSEN, fund_symbols, settle

    rows = (await db.execute(select(
        R.id, R.symbol, R.recommendation_type, R.approved_at, R.current_price_at_recommendation.label("price"),
        R.trigger_type).where(R.recommendation_type.in_((T.BUY, T.STRONG_BUY)), R.approved_at.isnot(None))
        .order_by(R.approved_at, R.id))).all()
    # Settled over all of them before the period is cut: a repeat must not
    # become a new call because the period starts between the two.
    state = settle(rows, await fund_symbols(db))
    calls = [{"symbol": r.symbol, "at": _utc(r.approved_at), "price": r.price,
              "state": "tel_aviv" if r.symbol.endswith(".TA") else state[r.id]} for r in rows]
    own = [c["at"] for c in calls if c["state"] == "counted"]
    calls = [c for c in calls if (start is None or c["at"].date() >= start) and (end is None or c["at"].date() <= end)]
    out: Dict[str, Any] = {"first_call": own[0].date().isoformat() if own else None, "published": len(calls), "states": {},
                           "result": None, "calls": [], "with_repeats": None, "with_not_chosen": None, "wrong_prices": []}
    if not calls:
        return out

    span = (datetime.now(timezone.utc) - calls[0]["at"]).days + 15
    bars = await load_prices(sorted({c["symbol"] for c in calls if c["state"] != "tel_aviv"}), span)
    spy = bars["SPY"]

    for c in calls:
        c["trade"] = play(c, bars[c["symbol"]], spy) if c["state"] != "tel_aviv" and c["symbol"] in bars else None
        if c["trade"] is None and c["state"] == "counted":
            c["state"] = "unpriced"
        # Every published call is in exactly one of these, so they add up.
        out["states"][c["state"]] = out["states"].get(c["state"], 0) + 1
    counted = [c for c in calls if c["state"] == "counted"]
    trades = [c["trade"] for c in counted]
    first = min((t["from"] for t in trades), default=None)
    out["result"] = tally(trades, [str(d) for d in spy.dates if first and d >= first])
    out["calls"] = [{"symbol": c["symbol"], "day": c["at"].date().isoformat(), "ours": round(float(c["trade"]["ours"][-1]), 1),
                     "index": round(float(c["trade"]["index"][-1]), 1)} for c in counted]
    # What the result would be had the choice of calls been made otherwise.
    out["with_repeats"] = _average([c["trade"] for c in calls if c["trade"] and c["state"] in ("counted", "repeat")])
    seen: set = set()
    everyone = []
    for c in calls:
        if c["trade"] and (c["state"] == "counted" or c["state"] in NOT_CHOSEN and c["symbol"] not in seen):
            everyone.append(c["trade"])
            seen.add(c["symbol"])
    out["with_not_chosen"] = _average(everyone)
    out["wrong_prices"] = await wrong_prices([c for c in counted], span)
    return out
