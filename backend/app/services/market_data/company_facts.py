"""Financial statements as filed with the SEC (EDGAR XBRL). Free, no key.

The analyst's elimination rules ask about three consecutive quarters of
revenue, a three-year average of free cash flow and net debt to EBITDA. None
of that came from the price vendors, so the model was judging those rules on
figures it did not have. These are the companies' own filings.

What the raw data needs before it can be used:
  - Companies change tags. Revenue sits under four or five names; the one
    still being reported is used, never a mixture.
  - 10-Qs report cash flow for the year to date and there is no fourth-quarter
    filing at all. Single quarters are the differences between the running
    totals of one fiscal year.
  - A figure is refiled as a comparative a year later, sometimes restated.
    The latest filing wins.

Anything not filed is None. Nothing here is estimated.
"""
from __future__ import annotations

import asyncio
import json
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

import httpx
import structlog

from app.services.market_data.sec_service import EDGAR_HEADERS

logger = structlog.get_logger(__name__)

TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
FACTS_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json"
CACHE_KEY = "investment_ai:company_facts:v2:{symbol}"
CACHE_SECONDS = 3 * 86400
#: Statements older than this describe a company that has since reported again.
STALE_DAYS = 200

REVENUE = ("Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax",
           "RevenueFromContractWithCustomerIncludingAssessedTax", "SalesRevenueNet",
           "RevenuesNetOfInterestExpense")
NET_INCOME = ("NetIncomeLoss", "ProfitLoss")
OPERATING_CASH = ("NetCashProvidedByUsedInOperatingActivities",
                  "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations")
CAPEX = ("PaymentsToAcquirePropertyPlantAndEquipment", "PaymentsToAcquireProductiveAssets")
OPERATING_INCOME = ("OperatingIncomeLoss",)
DEPRECIATION = ("DepreciationDepletionAndAmortization", "DepreciationAmortizationAndAccretionNet",
                "DepreciationAndAmortization")
GROSS_PROFIT = ("GrossProfit",)
COST = ("CostOfRevenue", "CostOfGoodsAndServicesSold")
DIVIDENDS = ("PaymentsOfDividendsCommonStock", "PaymentsOfDividends")
DIVIDENDS_DECLARED = ("DividendsCommonStockCash", "DividendsCommonStock", "DividendsCash", "Dividends")
INCOME_TAX = ("IncomeTaxExpenseBenefit",)
INTEREST = ("InterestExpense", "InterestExpenseNonoperating", "InterestExpenseDebt", "InterestAndDebtExpense")
#: Short-term investments a company could repay debt with.
LIQUID = ("MarketableSecuritiesCurrent", "ShortTermInvestments", "AvailableForSaleSecuritiesDebtSecuritiesCurrent",
          "AvailableForSaleSecuritiesCurrent", "DebtSecuritiesCurrent")
SHARES = ("WeightedAverageNumberOfDilutedSharesOutstanding",)
CASH = ("CashAndCashEquivalentsAtCarryingValue",
        "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents")

#: A company that moves under a new holding company files under a new number,
#: and its history stays under the old one. New number → earlier ones.
#: ExxonMobil Holdings succeeded Exxon Mobil Corp on 1 July 2026 (8-K12B).
PREDECESSORS: Dict[int, Tuple[int, ...]] = {2115436: (34088,)}

Period = Tuple[date, date]


def _d(s: str) -> date:
    return date.fromisoformat(s[:10])


def _points(facts: dict, tag: str, unit: str) -> List[dict]:
    node = (facts.get("us-gaap") or {}).get(tag) or {}
    return (node.get("units") or {}).get(unit) or []


def _durations(facts: dict, tag: str, unit: str) -> Dict[Period, float]:
    """(start, end) → value, the latest filing of each period."""
    best: Dict[Period, Tuple[str, float]] = {}
    for p in _points(facts, tag, unit):
        if not p.get("start") or p.get("val") is None:
            continue
        k = (_d(p["start"]), _d(p["end"]))
        filed = p.get("filed") or ""
        if k not in best or filed >= best[k][0]:
            best[k] = (filed, float(p["val"]))
    return {k: v for k, (_, v) in best.items()}


def _quarters(periods: Dict[Period, float]) -> Dict[date, float]:
    """Quarter end → that quarter alone."""
    out: Dict[date, float] = {}
    by_start: Dict[date, List[Tuple[date, float]]] = {}
    for (s, e), v in periods.items():
        if 80 <= (e - s).days <= 100:
            out[e] = v
        if (e - s).days <= 380:
            by_start.setdefault(s, []).append((e, v))
    for rows in by_start.values():
        rows.sort()
        for (e0, v0), (e1, v1) in zip(rows, rows[1:]):
            if 80 <= (e1 - e0).days <= 100:
                out.setdefault(e1, v1 - v0)
    # Half a year less its second quarter is the first: a company whose filings
    # begin mid-year reports the first quarter no other way.
    for (s, e), v in periods.items():
        for (s2, e2), v2 in periods.items():
            if e2 == e and s2 > s and 80 <= (e - s2).days <= 100 and 80 <= (s2 - s).days <= 100:
                out.setdefault(s2 - timedelta(days=1), v - v2)
    return dict(sorted(out.items()))


def _years(periods: Dict[Period, float]) -> Dict[date, float]:
    return dict(sorted((e, v) for (s, e), v in periods.items() if 350 <= (e - s).days <= 380))


def _pick(facts: dict, tags: Tuple[str, ...], unit: str = "USD") -> Dict[Period, float]:
    """The tag the company reports under now. Two current tags: the larger
    total (contract revenue is a part of all revenue)."""
    found = []
    for tag in tags:
        d = _durations(facts, tag, unit)
        if d:
            end = max(e for _, e in d)
            found.append((end, d))
    if not found:
        return {}
    newest = max(e for e, _ in found)
    current = [d for e, d in found if (newest - e).days <= 10]

    def size(d):
        y = _years(d)
        return abs(y[max(y)]) if y else 0.0
    return max(current, key=size)


def _instant(facts: dict, tag: str, on: Optional[date] = None) -> Optional[Tuple[date, float]]:
    """The newest balance-sheet value, or the one at a given date."""
    best = None
    for p in _points(facts, tag, "USD"):
        if p.get("val") is None:
            continue
        end = _d(p["end"])
        if on is not None and abs((end - on).days) > 7:
            continue
        k = (end, p.get("filed") or "")
        if best is None or k > best[0]:
            best = (k, float(p["val"]))
    return (best[0][0], best[1]) if best else None


def _ttm(q: Dict[date, float], end: Optional[date] = None) -> Optional[float]:
    """Four consecutive quarters, or None."""
    ends = [e for e in q if end is None or e <= end]
    last = ends[-4:]
    if len(last) < 4 or not 260 <= (last[-1] - last[0]).days <= 290:
        return None
    if end is not None and (end - last[-1]).days > 7:
        return None
    return sum(q[e] for e in last)


def _yoy(q: Dict[date, float], end: date) -> Optional[float]:
    prior = next((e for e in q if 355 <= (end - e).days <= 375), None)
    if prior is None or q[prior] <= 0:
        return None
    return (q[end] / q[prior] - 1) * 100


def _pct(a: Optional[float], b: Optional[float]) -> Optional[float]:
    return None if a is None or not b else round(a / b * 100, 1)


def summarise(facts: dict, today: Optional[date] = None) -> Optional[Dict[str, Any]]:
    """The figures the analysis needs, or None when there is no current filing."""
    today = today or datetime.now(timezone.utc).date()
    rev_p = _pick(facts, REVENUE)
    rev_q = _quarters(rev_p)
    if not rev_q or (today - max(rev_q)).days > STALE_DAYS:
        return None
    end = max(rev_q)

    ni_q = _quarters(_pick(facts, NET_INCOME))
    ocf_p, capex_p = _pick(facts, OPERATING_CASH), _pick(facts, CAPEX)
    ocf_q, capex_q = _quarters(ocf_p), _quarters(capex_p)
    ocf_y, capex_y = _years(ocf_p), _years(capex_p)

    # Capital spending that was not reported is unknown, not zero.
    fcf_years = [{"year_end": e.isoformat(), "value": ocf_y[e] - abs(capex_y[e])}
                 for e in sorted(ocf_y) if e in capex_y][-3:]
    if fcf_years and (today - _d(fcf_years[-1]["year_end"])).days > 365 + STALE_DAYS:
        fcf_years = []
    ocf, capex = _ttm(ocf_q, end), _ttm(capex_q, end)
    fcf = ocf - abs(capex) if ocf is not None and capex is not None else None

    revenue = _ttm(rev_q, end)
    net_income = _ttm(ni_q, end)
    op_income = _ttm(_quarters(_pick(facts, OPERATING_INCOME)), end)
    depreciation = _ttm(_quarters(_pick(facts, DEPRECIATION)), end)
    ebitda, basis = None, "operating income"
    if op_income is not None and depreciation is not None:
        ebitda = op_income + depreciation
    else:
        # Some of the largest companies file no operating income. Built up from
        # net income, which includes write-downs, so it can come out low.
        tax, interest = _ttm(_quarters(_pick(facts, INCOME_TAX)), end), _ttm(_quarters(_pick(facts, INTEREST)), end)
        if None not in (net_income, tax, interest, depreciation):
            ebitda, basis = net_income + tax + interest + depreciation, "net income"

    gross = _ttm(_quarters(_pick(facts, GROSS_PROFIT)), end)
    if gross is None and revenue is not None:
        cost = _ttm(_quarters(_pick(facts, COST)), end)
        gross = revenue - cost if cost is not None else None
    assets = _instant(facts, "Assets", end)

    # Debt: the total when it is filed, otherwise its long-term part plus
    # whatever current parts are filed. No long-term figure: unknown.
    long_term = _instant(facts, "LongTermDebtNoncurrent", end)
    parts = [_instant(facts, t, end) for t in ("LongTermDebtCurrent", "ShortTermBorrowings", "CommercialPaper")]
    if long_term is not None:
        debt = long_term[1] + sum(p[1] for p in parts if p)
    else:
        total = _instant(facts, "LongTermDebt", end)
        debt = total[1] + sum(p[1] for p in parts[1:] if p) if total else None
    cash = next((c for c in (_instant(facts, t, end) for t in CASH) if c), None)
    liquid = next((x for x in (_instant(facts, t, end) for t in LIQUID) if x), None)
    net_debt = debt - cash[1] - (liquid[1] if liquid else 0) if debt is not None and cash else None

    shares_q = {e: v for (s, e), v in _pick(facts, SHARES, "shares").items() if 80 <= (e - s).days <= 100}
    share_change = _yoy(shares_q, max(shares_q)) if shares_q and (end - max(shares_q)).days <= 100 else None

    # Paid, or else declared, or else declared per share.
    dividends = _ttm(_quarters(_pick(facts, DIVIDENDS)), end)
    if dividends is None:
        dividends = _ttm(_quarters(_pick(facts, DIVIDENDS_DECLARED)), end)
    if dividends is None and shares_q:
        per_share = _ttm(_quarters(_pick(facts, ("CommonStockDividendsPerShareDeclared",), "USD/shares")), end)
        dividends = per_share * shares_q[max(shares_q)] if per_share is not None else None
    last8 = [e for e in rev_q][-8:]
    r1 = lambda x: None if x is None else round(x, 1)  # noqa: E731
    return {
        "as_of": end.isoformat(),
        "quarters": [{"end": e.isoformat(), "revenue": rev_q[e], "revenue_yoy_pct": r1(_yoy(rev_q, e)),
                      "net_income": next((v for k, v in ni_q.items() if abs((k - e).days) <= 7), None)}
                     for e in last8],
        "revenue_ttm": revenue, "net_income_ttm": net_income, "operating_cash_ttm": ocf,
        "fcf_ttm": fcf, "fcf_years": fcf_years,
        "ebitda_ttm": ebitda, "ebitda_basis": basis if ebitda is not None else None,
        "debt": debt, "cash": cash[1] if cash else None, "short_term_investments": liquid[1] if liquid else None,
        "net_debt": net_debt,
        "net_debt_to_ebitda": round(net_debt / ebitda, 2) if net_debt is not None and ebitda and ebitda > 0 else None,
        "dividends_ttm": abs(dividends) if dividends is not None else None,
        "gross_profit_to_assets_pct": _pct(gross, assets[1] if assets else None),
        "accruals_to_assets_pct": _pct(net_income - ocf if net_income is not None and ocf is not None else None,
                                       assets[1] if assets else None),
        "share_count_change_pct": r1(share_change),
    }


# ── fetching ─────────────────────────────────────────────────────────────────

_ciks: Dict[str, int] = {}
_ciks_at: Optional[datetime] = None
_lock = asyncio.Lock()


def _norm(symbol: str) -> str:
    return symbol.upper().replace(".", "-")


async def _cik(client: httpx.AsyncClient, symbol: str) -> Optional[int]:
    global _ciks, _ciks_at
    async with _lock:
        now = datetime.now(timezone.utc)
        if not _ciks or _ciks_at is None or now - _ciks_at > timedelta(days=7):
            resp = await client.get(TICKERS_URL)
            resp.raise_for_status()
            _ciks = {_norm(r["ticker"]): int(r["cik_str"]) for r in resp.json().values()}
            _ciks_at = now
    return _ciks.get(_norm(symbol))


async def _download(client: httpx.AsyncClient, cik: int) -> dict:
    """The company's raw facts, its predecessors' included. {} when it files
    none. Several megabytes, parsed off the event loop."""
    out: dict = {}
    for number in (cik, *PREDECESSORS.get(cik, ())):
        resp = await client.get(FACTS_URL.format(cik=number))
        if resp.status_code == 404:
            continue
        resp.raise_for_status()
        facts = await asyncio.get_running_loop().run_in_executor(
            None, lambda body=resp.content: json.loads(body).get("facts") or {})
        for tag, node in (facts.get("us-gaap") or {}).items():
            units = out.setdefault("us-gaap", {}).setdefault(tag, {"units": {}})["units"]
            for unit, rows in (node.get("units") or {}).items():
                units.setdefault(unit, []).extend(rows)
    return out


async def get_company_facts(symbol: str) -> Optional[Dict[str, Any]]:
    """Summary for one US company, cached. None when it files nothing usable;
    raises when the SEC cannot be reached, so an outage is not mistaken for a
    company without filings."""
    import redis.asyncio as aioredis
    from app.core.config import settings

    key = CACHE_KEY.format(symbol=_norm(symbol))
    r = aioredis.from_url(settings.REDIS_URL)
    try:
        try:
            raw = await r.get(key)
            if raw:
                return json.loads(raw)
        except Exception:
            pass
        async with httpx.AsyncClient(timeout=40, headers=EDGAR_HEADERS, follow_redirects=True) as client:
            cik = await _cik(client, symbol)
            if cik is None:
                return None
            facts = await _download(client, cik)
        out = await asyncio.get_running_loop().run_in_executor(None, summarise, facts)
        if out:
            try:
                await r.set(key, json.dumps(out), ex=CACHE_SECONDS)
            except Exception:
                pass
        return out
    finally:
        await r.aclose()
