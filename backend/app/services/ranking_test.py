"""Would another ranking fill the pool better? Prices only, no AI.

The first version of this test used today's index members. That flatters any
rule that likes winners, since companies that collapsed are not on the list.
Here every month has its own list: the 900 most traded US stocks of that
moment, companies since taken off the market included. Costs are charged on
what each rule actually buys and sells.

The rule for replacing the live ranking was fixed before looking: after costs
the other one must beat the average stock, and the live ranking, in both
halves of the period.
"""
from __future__ import annotations

import asyncio
import re
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict, List, Optional, Tuple

import httpx
import numpy as np
import structlog

from app.services.quality_tests import _rank, summary

logger = structlog.get_logger()

UNIVERSE, TOP = 900, 100       # as the live screener
COST = 0.3                     # percent, each time a stock is bought or sold
MIN_PRICE = 1.0
LIVE = "mom12"                 # since 27 Dec 2026; "now" is the one before it
RULES = [
    ("now", "הדירוג הקודם (עלייה ב־3 וב־6 חודשים + מחזור)", "The previous ranking (3- and 6-month rise + volume)"),
    ("mom12", "הדירוג של היום (עלייה בשנה, בלי החודש האחרון)", "Today's ranking (one-year rise, skipping the last month)"),
    ("smooth", "עלייה בשנה ביחס לתנודתיות", "One-year rise relative to volatility"),
    ("lowvol", "המניות הרגועות ביותר", "The calmest stocks"),
]
#: Funds and other listings that are not companies.
NOT_A_COMPANY = re.compile(r"\b(ETF|ETN|ETV|Funds?|iShares|ProShares|SPDR|Direxion|Index|Warrants?|Rights?|Units?|"
                           r"Preferred|Notes?|Debentures?|Acquisition Corp)\b|%|Leveraged|\b[23]X\b", re.I)
TICKER = re.compile(r"^[A-Z]{1,5}(\.[AB])?$")


def scores(C: np.ndarray, V: np.ndarray, i: int) -> Dict[str, np.ndarray]:
    """Every rule's score at the close of month i, from months up to i."""
    with np.errstate(all="ignore"):
        year = C[i - 1] / C[i - 12] - 1
        moves = C[i - 11:i + 1] / C[i - 12:i] - 1
        vol = np.std(moves, axis=0)
        busy = V[i] / np.mean(V[i - 2:i], axis=0)
        return {"now": _rank(C[i] / C[i - 3]) * .5 + _rank(C[i] / C[i - 6]) * .3 + _rank(busy) * .2,
                "mom12": year, "smooth": year / vol, "lowvol": -vol}


def replay(months: List[str], O: np.ndarray, C: np.ndarray, V: np.ndarray,
           universe: int = UNIVERSE, top: int = TOP) -> Dict[str, Any]:
    """V is money traded. Ranked at a month's close, bought at the next open,
    held to that month's close."""
    net: Dict[str, List[float]] = {k: [] for k, *_ in RULES}
    turned: Dict[str, List[float]] = {k: [] for k, *_ in RULES}
    held: Dict[str, set] = {}
    live: List[Dict[str, Any]] = []
    when, gone, names = [], 0, set()
    for i in range(12, len(months) - 1):
        with np.errstate(all="ignore"):
            whole = np.isfinite(C[i - 12:i + 1]).all(axis=0) & (C[i] >= MIN_PRICE)
            money = np.where(whole, V[i - 2:i + 1].mean(axis=0), -1.0)
        members = np.argsort(-money, kind="stable")[:universe]
        members = members[money[members] > 0]
        if len(members) < top * 2:
            continue
        inside = np.zeros(C.shape[1], dtype=bool)
        inside[members] = True
        names.update(members.tolist())
        with np.errstate(all="ignore"):
            fwd = (C[i + 1] / O[i + 1] - 1) * 100
        # Left the market during the month: nearly always bought out, at about
        # the last price. Counted, so the reader can judge how much rests on it.
        left = inside & ~np.isfinite(fwd)
        gone += int(left.sum())
        fwd = np.clip(np.where(left, 0.0, fwd), -100, 200)
        base = float(fwd[members].mean())
        sc = scores(np.where(inside, C, np.nan), V, i)
        for name in net:
            s = np.where(inside & np.isfinite(sc[name]), sc[name], -np.inf)
            pick = set(np.argsort(-s, kind="stable")[:top].tolist())
            before = held.get(name)
            share = 1.0 if before is None else len(pick - before) / top
            held[name] = pick
            turned[name].append(share)
            made = float(fwd[list(pick)].mean()) - share * 2 * COST
            net[name].append(made - base)
            if name == LIVE:
                live.append({"month": months[i + 1], "ours": round(made, 3)})
        when.append(months[i + 1])
    half = len(when) // 2
    rules = []
    for name, he, en in RULES:
        x = np.array(net[name])
        years = sorted({w[:4] for w in when})
        rules.append({"key": name, "he": he, "en": en, **summary(x.tolist(), when),
                      "early": round(float(x[:half].mean()), 2) if half else None,
                      "late": round(float(x[half:].mean()), 2) if len(x) else None,
                      "turnover_pct": round(float(np.mean(turned[name]) * 100)) if len(x) else None,
                      "years": {y: round(float(x[[w[:4] == y for w in when]].mean()), 2) for y in years}})
    return {"rules": rules, "months": len(when), "from": when[0] if when else None, "to": when[-1] if when else None,
            "stocks": len(names), "left_market": gone, "cost_pct": COST, "winner": winner(net, half), "live": live}


def winner(net: Dict[str, List[float]], half: int) -> Optional[str]:
    """The rule that should replace the live one, or None."""
    if half < 12:
        return None
    live = np.array(net[LIVE])
    good = []
    for name, x in net.items():
        x = np.array(x)
        parts = ((x[:half], live[:half]), (x[half:], live[half:]))
        if name != LIVE and all(a.mean() > 0 and a.mean() > b.mean() for a, b in parts):
            good.append((float(x.mean()), name))
    return max(good)[1] if good else None


async def _companies(client: httpx.AsyncClient, base: str) -> List[str]:
    return sorted(await listed(client, base))


async def listed(client: httpx.AsyncClient, base: str) -> Dict[str, Tuple[str, bool]]:
    """{symbol: (company name, still trading)}, those that left included."""
    out: Dict[str, Tuple[str, bool]] = {}
    for status in ("active", "inactive"):
        resp = await client.get(f"{base}/assets", params={"status": status, "asset_class": "us_equity"})
        resp.raise_for_status()
        for a in resp.json():
            if (a.get("exchange") in ("NYSE", "NASDAQ", "AMEX") and TICKER.match(a.get("symbol") or "")
                    and not NOT_A_COMPANY.search(a.get("name") or "")):
                out.setdefault(a["symbol"], (a.get("name") or "", status == "active"))
    return out


async def _monthly(client: httpx.AsyncClient, symbols: List[str], start: str, end: str,
                   adjustment: str = "all") -> Dict[str, List[dict]]:
    from app.services.market_data.alpaca_service import DATA_BASE
    out: Dict[str, List[dict]] = {}
    token = None
    while True:
        params = {"symbols": ",".join(symbols), "timeframe": "1Month", "start": start, "end": end,
                  "limit": 10000, "adjustment": adjustment, "sort": "asc"}
        if token:
            params["page_token"] = token
        resp = await client.get(f"{DATA_BASE}/stocks/bars", params=params)
        if resp.status_code == 429:
            await asyncio.sleep(15)
            continue
        if resp.status_code in (400, 422):
            # One symbol the feed does not know refuses the whole batch.
            if len(symbols) == 1:
                return {}
            mid = len(symbols) // 2
            return {**await _monthly(client, symbols[:mid], start, end, adjustment),
                    **await _monthly(client, symbols[mid:], start, end, adjustment)}
        resp.raise_for_status()
        body = resp.json()
        for s, bars in (body.get("bars") or {}).items():
            out.setdefault(s, []).extend(bars)
        token = body.get("next_page_token")
        if not token:
            return out


async def run(on: Callable, years: int = 7) -> Dict[str, Any]:
    from app.services.market_data.alpaca_service import get_alpaca_service
    service = get_alpaca_service()
    headers = service._headers()
    if not headers:
        raise RuntimeError("Alpaca is not configured")
    now = datetime.now(timezone.utc)
    this_month = now.strftime("%Y-%m")
    start = (now - timedelta(days=years * 365 + 400)).strftime("%Y-%m-01")
    end = (now - timedelta(days=1)).strftime("%Y-%m-%d")
    async with httpx.AsyncClient(timeout=90, headers=headers) as client:
        symbols = await _companies(client, service._trade_base())
        # The index over the same hours: from each month's first open to its close.
        index = {b["t"][:7]: round((float(b["c"]) / float(b["o"]) - 1) * 100, 3)
                 for b in (await _monthly(client, ["SPY"], start, end)).get("SPY") or []}
        months: Dict[str, int] = {}
        found: Dict[str, List[Tuple[str, float, float, float]]] = {}
        for i in range(0, len(symbols), 200):
            for s, bars in (await _monthly(client, symbols[i:i + 200], start, end)).items():
                rows = [(b["t"][:7], float(b["o"]), float(b["c"]), float(b["v"]) * float(b.get("vw") or b["c"]))
                        for b in bars if b["t"][:7] < this_month]
                if len(rows) >= 13:
                    found[s] = rows
                    months.update((m, 0) for m, *_ in rows)
            await on(min(i + 200, len(symbols)), len(symbols))
            await asyncio.sleep(0.4)
    order = sorted(months)
    at = {m: i for i, m in enumerate(order)}

    def work():
        O, C, V = (np.full((len(order), len(found)), np.nan) for _ in range(3))
        for j, rows in enumerate(found.values()):
            for m, o, c, v in rows:
                if o > 0 and c > 0:
                    O[at[m], j], C[at[m], j], V[at[m], j] = o, c, v
        return replay(order, O, C, V)
    out = await asyncio.get_running_loop().run_in_executor(None, work)
    out["live"] = [{**m, "index": index[m["month"]]} for m in out["live"] if m["month"] in index]
    return out
