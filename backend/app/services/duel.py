"""The recommendations against the S&P 500, dollar for dollar.

The same sum goes into every buy call on the next morning, and into the index
on that same morning, and both are valued on the same day: today, with nothing
sold, or on the day of a sale. So neither side gains from being invested
longer, or from the days it happened to buy on.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

import numpy as np

from app.services.quality_tests import Series, _utc, summary

STAKE = 1000.0
COST_PCT = 0.1                 # of the sum, on each purchase and each sale, both sides
LONGEST = 90
EXITS = ("now", "30", "90", "levels")  # still held today, days held, or by the call's own stop and target


def play(call: Dict[str, Any], s: Series, spy: Series, how: str) -> Optional[Dict[str, Any]]:
    """One call. `s` and `spy` cover the same sessions of the market."""
    # Before 09:30 New York the same day's open is still ahead.
    at = call["at"]
    first = at.date() if (at.hour, at.minute) < (13, 30) else at.date() + timedelta(days=1)
    i = int(np.searchsorted(s.dates, first.isoformat()))
    if i >= len(s.dates) or (date.fromisoformat(str(s.dates[i])) - first).days > 7 or not s.o[i]:
        return None
    due = "9999" if how == "now" else \
        (date.fromisoformat(str(s.dates[i])) + timedelta(days=30 if how == "30" else LONGEST)).isoformat()
    last = int(np.searchsorted(s.dates, due, side="right")) - 1
    # Bought out or delisted before its day came: sold at the last price.
    left = (date.fromisoformat(str(spy.dates[-1])) - date.fromisoformat(str(s.dates[-1]))).days > 7
    why, j, out = ("time" if s.dates[-1] >= due or left else "open"), last, s.c[last]
    if how == "levels" and call.get("price"):
        # As a share of the price at the call: these prices are adjusted.
        base = s.c[i - 1] if i else s.o[i]
        low, high = ((call.get(k) or 0) / call["price"] * base for k in ("stop", "target"))
        for k in range(i, last + 1):
            hit = "stop" if low and s.c[k] <= low < base else "target" if high > base and s.c[k] >= high else None
            if hit:
                # Known after the close, sold the next morning.
                why, j, out = hit, k, s.c[k]
                if k + 1 < len(s.dates):
                    j, out = k + 1, s.o[k + 1]
                break
    a, b = str(s.dates[i]), str(s.dates[j])
    m, n = int(np.searchsorted(spy.dates, a)), int(np.searchsorted(spy.dates, b))
    if m >= len(spy.dates) or n >= len(spy.dates) or spy.dates[m] != a or spy.dates[n] != b:
        return None
    at_open = out == s.o[j] and why in ("stop", "target")
    paid = 1 - COST_PCT / 100
    end = paid if why != "open" else 1.0
    # On the index's days: a stock whose trading was halted keeps its price.
    seen = np.searchsorted(s.dates, spy.dates[m:n + 1], side="right") - 1
    path = STAKE * paid * s.c[seen] / s.o[i]
    index = STAKE * paid * spy.c[m:n + 1] / spy.o[m]
    path[-1], index[-1] = (STAKE * paid * out / s.o[i] * end,
                           STAKE * paid * (spy.o[n] if at_open else spy.c[n]) / spy.o[m] * end)
    return {"symbol": call["symbol"], "from": a, "to": b, "why": why,
            "path": path - STAKE, "index": index - STAKE}


def tally(trades: List[Dict[str, Any]], days: List[str], held: int = 30) -> Dict[str, Any]:
    """Profit so far on every day, both sides, closed trades included."""
    place = {d: k for k, d in enumerate(days)}
    ours, index = np.zeros(len(days)), np.zeros(len(days))
    for t in trades:
        k = place[t["from"]]
        for total, path in ((ours, t["path"]), (index, t["index"])):
            total[k:k + len(path)] += path
            total[k + len(path):] += path[-1]
    gap = [float(t["path"][-1] - t["index"][-1]) / STAKE * 100 for t in trades]
    # Calls made weeks apart and held for three months share their prices, so
    # they are counted as one period, not as many.
    size = max(1, held // 7) if held > 30 else 1
    weeks = [str(date.fromisoformat(t["from"]).toordinal() // 7 // size) for t in trades]
    rows = sorted(({"symbol": t["symbol"], "from": t["from"], "to": t["to"], "why": t["why"],
                    "ours": round(float(t["path"][-1]), 0), "index": round(float(t["index"][-1]), 0)} for t in trades),
                  key=lambda r: r["index"] - r["ours"])
    months: Dict[str, List[Dict[str, Any]]] = {}
    for r in rows:
        months.setdefault(r["from"][:7], []).append(r)
    step = max(1, len(days) // 120)
    keep = sorted(set(range(0, len(days), step)) | {len(days) - 1}) if days else []
    return {"trades": len(trades), "invested": round(STAKE * len(trades)),
            "ours": round(float(ours[-1])) if days else 0, "index": round(float(index[-1])) if days else 0,
            "won": sum(g > 0 for g in gap), "made_money": sum(float(t["path"][-1]) > 0 for t in trades),
            "gap": summary(gap, weeks), "open": sum(t["why"] == "open" for t in trades),
            "line": [{"day": days[k], "ours": round(float(ours[k])), "index": round(float(index[k]))} for k in keep],
            "months": [{"month": m, "trades": len(g), "ours": round(sum(r["ours"] for r in g)),
                        "index": round(sum(r["index"] for r in g))} for m, g in sorted(months.items())],
            "best": rows[:5], "worst": rows[-5:][::-1] if len(rows) > 5 else []}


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


def _mean(trades: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    if not trades:
        return None
    return {"ours_pct": round(float(np.mean([t["path"][-1] for t in trades])) / STAKE * 100, 1),
            "index_pct": round(float(np.mean([t["index"][-1] for t in trades])) / STAKE * 100, 1), "calls": len(trades)}


async def run(db, start: Optional[date] = None, end: Optional[date] = None) -> Dict[str, Any]:
    """Calls made from `start` to `end`, both included; all of them by default."""
    from sqlalchemy import select
    from app.db.models.recommendation import Recommendation as R, RecommendationType as T
    from app.services.market_data.alpaca_service import get_alpaca_service
    from app.services.performance_service import NOT_CHOSEN, fund_symbols, settle

    rows = (await db.execute(select(
        R.id, R.symbol, R.recommendation_type, R.approved_at, R.current_price_at_recommendation.label("price"),
        R.stop_loss, R.target_price, R.trigger_type).where(
        R.recommendation_type.in_((T.BUY, T.STRONG_BUY)), R.approved_at.isnot(None))
        .order_by(R.approved_at, R.id))).all()
    # Settled over all of them before the period is cut: a repeat must not
    # become a new call because the period starts between the two.
    state = settle(rows, await fund_symbols(db))
    calls = [{"symbol": r.symbol, "at": _utc(r.approved_at), "price": r.price, "stop": r.stop_loss, "target": r.target_price,
              "state": "tel_aviv" if r.symbol.endswith(".TA") else state[r.id]} for r in rows]
    own = [c["at"] for c in calls if c["state"] == "counted"]
    calls = [c for c in calls if (start is None or c["at"].date() >= start) and (end is None or c["at"].date() <= end)]
    out: Dict[str, Any] = {"stake": STAKE, "exits": {}, "first_call": own[0].date().isoformat() if own else None,
                           "published": len(calls), "states": {}, "list": [], "wrong_prices": []}
    if not calls:
        return out

    span = (datetime.now(timezone.utc) - calls[0]["at"]).days + 15
    names = sorted({c["symbol"] for c in calls if c["state"] != "tel_aviv"} | {"SPY"})
    bars: Dict[str, Series] = {}
    for i in range(0, len(names), 60):
        got = await get_alpaca_service().get_bars_multi(names[i:i + 60], days=span, adjustment="all")
        bars.update({s: Series(b) for s, b in got.items() if b})
    if "SPY" not in bars:
        raise RuntimeError("no S&P 500 prices")
    spy = bars["SPY"]

    def worth(c: Dict[str, Any], how: str) -> Optional[Dict[str, Any]]:
        return play(c, bars[c["symbol"]], spy, how) if c["symbol"] in bars else None

    # Every published call is in the list, counted or not, with what became of
    # it: the reader can add them up and check any of them against a chart.
    for c in calls:
        c["now"] = None if c["state"] == "tel_aviv" else worth(c, "now")
        if c["now"] is None and c["state"] == "counted":
            c["state"] = "unpriced"
        out["states"][c["state"]] = out["states"].get(c["state"], 0) + 1
        out["list"].append({"symbol": c["symbol"], "day": c["at"].date().isoformat(), "state": c["state"],
                            **({k: v for k, v in _mean([c["now"]]).items() if k != "calls"} if c["now"] else
                               {"ours_pct": None, "index_pct": None})})
    counted = [c for c in calls if c["state"] == "counted"]
    for how in EXITS:
        trades = [c["now"] if how == "now" else worth(c, how) for c in counted]
        trades = [t for t in trades if t]
        first = min((t["from"] for t in trades), default=None)
        out["exits"][how] = tally(trades, [str(d) for d in spy.dates if first and d >= first], 30 if how == "30" else LONGEST)
    # What the result would be had the choice of calls been made otherwise.
    out["with_repeats"] = _mean([c["now"] for c in calls if c["now"] and c["state"] in ("counted", "repeat")])
    seen: set = set()
    everyone = []
    for c in calls:
        if c["now"] and (c["state"] == "counted" or c["state"] in NOT_CHOSEN and c["symbol"] not in seen):
            everyone.append(c["now"])
            seen.add(c["symbol"])
    out["with_not_chosen"] = _mean(everyone)
    out["wrong_prices"] = await wrong_prices([c for c in calls if c["state"] != "tel_aviv"], span)
    return out
