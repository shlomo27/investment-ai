"""What the market pays for companies of each kind, measured.

The analysis compared every stock with a fixed table of multiples: Moody's was
held against banks at 13 times earnings, a property trust was judged on
accounting profit, and the cash-flow model found nearly every company too dear.
Here the usual multiple is the median of the stock's own group in its own
month, and the cash-flow model is read against what it says of the median stock.
"""
from __future__ import annotations

import json
from datetime import date
from typing import Any, Dict, Iterable, List, Optional

import numpy as np

REDIS_KEY = "investment_ai:peers"       # {month: {group: {pe, pb, ps, ffo, dcf, n}}}
MIN_GROUP = 8
KEEP_MONTHS = 100
MULTIPLES = ("pe", "pb", "ps", "ffo", "dcf")

#: Ratings, exchanges, payment networks: sold as financials, priced as services.
SERVICES_SIC = {"6200", "7320", "7323", "7389"}


def group_of(sector: Optional[str], sic: Any = None, industry: Optional[str] = None) -> Optional[str]:
    from app.agents.fundamental.agent import sector_key
    key = sector_key(sector, industry, sic)
    if str(sic or "") == "6798":
        return "real estate"
    if key in ("financials", "banks"):
        if str(sic or "") in SERVICES_SIC:
            return "financial services"
        return "banks" if str(sic or "")[:2] in ("60", "61") else "financials"
    return key


def measures(f: Dict[str, Any], cap: float, equity: Optional[float], beta: Optional[float]) -> Dict[str, float]:
    """One company's multiples from its filed figures and market value."""
    from app.agents.evidence import is_financial, lasting_share
    from app.agents.fundamental.agent import cash_flow_worth
    if not cap or cap <= 0:
        return {}
    keep = lasting_share({"company_facts": f})
    out: Dict[str, Optional[float]] = {}
    profit, sales, wear = f.get("net_income_ttm"), f.get("revenue_ttm"), f.get("depreciation_ttm")
    earned = (profit or 0) * keep["earnings"]
    out["pe"] = cap / earned if earned > 0 else None
    out["pb"] = cap / equity if equity and equity > 0 else None
    out["ps"] = cap / sales if sales and sales > 0 else None
    ffo = profit + wear if profit is not None and wear is not None else None
    out["ffo"] = cap / ffo if ffo and ffo > 0 else None
    growth = (f.get("quarters") or [{}])[-1].get("revenue_yoy_pct")
    fcf = (f.get("fcf_ttm") or 0) * keep["fcf"]
    if fcf > 0 and growth is not None and not is_financial({"company_facts": f}):
        out["dcf"] = cash_flow_worth(fcf, growth / 100, beta) / cap
    return {k: float(v) for k, v in out.items() if v is not None and np.isfinite(v)}


def medians(rows: Iterable[tuple]) -> Dict[str, Dict[str, float]]:
    """`rows`: (group, measures). Medians by group, and of all under "all"."""
    held: Dict[str, Dict[str, List[float]]] = {}
    for group, m in rows:
        for g in {group, "all"} - {None}:
            for k, v in m.items():
                held.setdefault(g, {}).setdefault(k, []).append(v)
    return {g: {k: round(float(np.median(v)), 3) for k, v in ks.items() if len(v) >= MIN_GROUP}
            | {"n": max(len(v) for v in ks.values())} for g, ks in held.items()}


async def save(months: Dict[str, Dict[str, Dict[str, float]]]) -> None:
    import redis.asyncio as aioredis
    from app.core.config import settings
    r = aioredis.from_url(settings.REDIS_URL)
    try:
        raw = await r.get(REDIS_KEY)
        held = {**(json.loads(raw) if raw else {}), **months}
        await r.set(REDIS_KEY, json.dumps({m: held[m] for m in sorted(held)[-KEEP_MONTHS:]}))
    finally:
        await r.aclose()


async def on(day: date, group: Optional[str]) -> Optional[Dict[str, Any]]:
    """The medians known on a day: of the last month measured before it, and
    not older than half a year. None before the first measurement."""
    import redis.asyncio as aioredis
    from app.core.config import settings
    r = aioredis.from_url(settings.REDIS_URL)
    try:
        raw = await r.get(REDIS_KEY)
    except Exception:
        return None
    finally:
        await r.aclose()
    held = json.loads(raw) if raw else {}
    known = [m for m in sorted(held) if m < day.strftime("%Y-%m")]
    if not known or (day - date.fromisoformat(known[-1] + "-28")).days > 185:
        return None
    everyone, own = held[known[-1]].get("all") or {}, held[known[-1]].get(group or "") or {}
    # The cash-flow model is read against the whole market, the rest against
    # the group; a small group borrows from the market.
    return {"group": group if own.get("pe") or own.get("ffo") else "all", "month": known[-1], "n": own.get("n") or everyone.get("n"),
            **{k: (everyone if k == "dcf" else {**everyone, **own}).get(k) for k in MULTIPLES}}
