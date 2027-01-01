"""Financial statements as filed with the SEC (EDGAR XBRL). Free, no key.

The analyst's elimination rules ask about three consecutive quarters of
revenue, a three-year average of free cash flow and net debt to EBITDA. None
of that came from the price vendors, so the model was judging those rules on
figures it did not have. These are the companies' own filings.

What the raw data needs before it can be used:
  - Companies change tags, and one item has several. The one still being
    reported is used.
  - 10-Qs report cash flow for the year to date, and nobody files a fourth
    quarter. Twelve months are the last year, plus this year to date, less
    the same stretch of last year.
  - A figure is refiled as a comparative a year later, sometimes restated.
    The latest filing wins.
  - A 10-Q that files a past year again restates it, or puts a part of it
    under the dates of the whole. The latter is left out.
  - The SEC's own data service leaves out some filings: in December 2026 it
    had no 2026 half-year for most utilities, for Citigroup or Prologis.
    Those are read from the filing itself.
  - A company that moves under a new holding company files under a new number
    and leaves its history under the old one.

Anything not filed is None. Nothing here is estimated.
"""
from __future__ import annotations

import asyncio
import io
import json
import math
import re
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

import httpx
import structlog

from app.services.market_data.sec_service import EDGAR_HEADERS

logger = structlog.get_logger(__name__)

TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
FACTS_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json"
FILINGS_URL = "https://data.sec.gov/submissions/CIK{cik:010d}.json"
INSTANCE_URL = "https://www.sec.gov/Archives/edgar/data/{cik}/{accession}/{name}"
CACHE_KEY = "investment_ai:company_facts:v6:{symbol}"
CACHE_SECONDS = 3 * 86400
#: The SEC numbers a ticker has had, newest last. Kept without expiry.
NUMBERS_KEY = "investment_ai:sec_numbers"
#: Statements older than this describe a company that has since reported again.
STALE_DAYS = 200

#: Successions from before the numbers were being kept. New → old.
PREDECESSORS: Dict[int, Tuple[int, ...]] = {
    2115436: (34088,),  # ExxonMobil Holdings, 1 July 2026
    2134688: (96021,),  # Sysco Holdings, December 2026
}

REVENUE = ("Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax",
           "RevenueFromContractWithCustomerIncludingAssessedTax", "RegulatedAndUnregulatedOperatingRevenue",
           "RevenuesNetOfInterestExpense", "RealEstateRevenueNet", "RegulatedOperatingRevenue", "SalesRevenueNet",
           "OperatingLeaseLeaseIncome")
BANK_REVENUE = ("Revenues", "RevenuesNetOfInterestExpense")
NET_INCOME = ("NetIncomeLoss", "ProfitLoss", "NetIncomeLossAvailableToCommonStockholdersBasic")
OPERATING_CASH = ("NetCashProvidedByUsedInOperatingActivities",
                  "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations")
CAPEX = ("PaymentsToAcquireProductiveAssets", "PaymentsToAcquirePropertyPlantAndEquipment",
         "PaymentsToAcquireOilAndGasPropertyAndEquipment", "PaymentsToExploreAndDevelopOilAndGasProperties",
         "PaymentsForCapitalImprovements", "PaymentsToAcquireOtherProductiveAssets",
         "PaymentsToAcquireOtherPropertyPlantAndEquipment", "PaymentsToAcquireMachineryAndEquipment")
#: Oil and gas producers: what they drill, first. "Productive assets" also holds
#: companies they bought, which made Matador look as if it burned cash.
DRILLING = "PaymentsToExploreAndDevelopOilAndGasProperties"
OPERATING_INCOME = ("OperatingIncomeLoss",)
DEPRECIATION = ("DepreciationDepletionAndAmortization", "DepreciationAmortizationAndAccretionNet",
                "DepreciationAndAmortization", "UtilitiesOperatingExpenseDepreciationAndAmortization",
                "OtherDepreciationAndAmortization")
GROSS_PROFIT = ("GrossProfit",)
COST = ("CostOfRevenue", "CostOfGoodsAndServicesSold")
#: One-off charges that lower profit without costing cash that year.
WRITE_DOWNS = ("GoodwillAndIntangibleAssetImpairment", "GoodwillImpairmentLoss", "AssetImpairmentCharges",
               "ImpairmentOfIntangibleAssetsExcludingGoodwill", "ImpairmentOfLongLivedAssetsHeldForUse",
               "RestructuringSettlementAndImpairmentProvisions", "RestructuringCostsAndAssetImpairmentCharges")
INCOME_TAX = ("IncomeTaxExpenseBenefit",)
INTEREST = ("InterestExpense", "InterestExpenseNonoperating", "InterestExpenseDebt", "InterestAndDebtExpense",
            "InterestPaidNet")
DIVIDENDS = ("PaymentsOfDividendsCommonStock", "PaymentsOfDividends", "PaymentsOfOrdinaryDividends",
             "DividendsCommonStockCash", "DividendsCommonStock", "DividendsCash", "Dividends")
DIVIDENDS_PER_SHARE = ("CommonStockDividendsPerShareDeclared", "CommonStockDividendsPerShareCashPaid")
SHARES = ("WeightedAverageNumberOfDilutedSharesOutstanding", "WeightedAverageNumberOfShareOutstandingBasicAndDiluted",
          "WeightedAverageNumberOfSharesOutstandingBasic")
CASH = ("CashAndCashEquivalentsAtCarryingValue",
        "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents", "Cash",
        "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalentsIncludingDisposalGroupAndDiscontinuedOperations")
LIQUID = ("MarketableSecuritiesCurrent", "ShortTermInvestments", "AvailableForSaleSecuritiesDebtSecuritiesCurrent",
          "DebtSecuritiesAvailableForSaleExcludingAccruedInterestCurrent", "AvailableForSaleSecuritiesCurrent",
          "DebtSecuritiesCurrent", "OtherShortTermInvestments")
#: All debt in one figure.
DEBT_TOTAL = ("DebtLongtermAndShorttermCombinedAmount", "DebtAndCapitalLeaseObligations",
              "LongTermDebtAndCapitalLeaseObligationsIncludingCurrentMaturities", "LongTermDebt", "NotesPayable",
              "LineOfCredit")
DEBT_LONG = ("LongTermDebtNoncurrent", "LongTermDebtAndCapitalLeaseObligations", "LongTermNotesPayable",
             "LongTermNotesAndLoans",
             "SeniorLongTermNotes", "UnsecuredLongTermDebt", "SecuredLongTermDebt", "OtherLongTermDebtNoncurrent",
             "ConvertibleDebtNoncurrent", "ConvertibleNotesPayableNoncurrent", "ConvertibleLongTermNotesPayable",
             "LongTermLineOfCredit", "SeniorNotesNoncurrent")
#: Its parts due within a year: one figure for all of them, else each.
DEBT_SHORT_ALL = ("DebtCurrent",)
DEBT_SHORT_PART = ("LongTermDebtCurrent", "LongTermDebtAndCapitalLeaseObligationsCurrent", "ConvertibleDebtCurrent",
                   "ConvertibleNotesPayableCurrent", "NotesPayableCurrent")
DEBT_SHORT_BORROWED = ("ShortTermBorrowings", "CommercialPaper", "OtherShortTermBorrowings")
#: Any sign of debt, interest included, or of a dividend. None at all means
#: there is none, which is a figure too: zero. General Motors files its debt
#: only by division, and interest is what gives it away.
DEBT_SIGN = re.compile(r"^(?!.*(DebtSecurities|SecuritiesDebt|FinanceLease|IncomeTax|Receivable|Penalties)).*"
                       r"(Debt|Notes|Borrow|LineOfCredit|CommercialPaper|InterestExpense|InterestPaid)")
DIVIDEND_SIGN = re.compile(r"^(PaymentsOfDividends|PaymentsOfOrdinaryDividends|DividendsCommon|DividendsCash|Dividends$|"
                           r"CommonStockDividends|DividendsPayable)(?!.*(Minority|Preferred))")

Period = Tuple[date, date]
Series = Dict[Period, float]


def _d(s: str) -> date:
    return date.fromisoformat(s[:10])


def _days(p: Period) -> int:
    return (p[1] - p[0]).days + 1


def _points(facts: dict, tag: str, unit: str) -> List[dict]:
    return (((facts.get("us-gaap") or {}).get(tag) or {}).get("units") or {}).get(unit) or []


def _quarterly(row: dict) -> bool:
    return (row.get("form") or "").startswith("10-Q")


def _is_part(row: dict, rows: List[dict]) -> bool:
    """Whether the past year in this row of a quarterly report is only a part of
    that year: a shorter figure of the same report, what was left of the year
    after one, or less than half of it. The sales of Church & Dwight for 2022
    fell from 5,376 to 179 million that way."""
    before = [r for r in rows if (r["start"], r["end"]) == (row["start"], row["end"])
              and not _quarterly(r) and r.get("filed", "") <= row.get("filed", "")]
    if not before:
        return False
    value, year = row["val"], max(before, key=lambda r: r.get("filed", ""))["val"]
    if abs(value - year) <= abs(year) * 0.005:
        return False
    if abs(value) < abs(year) / 2:
        return True
    shorter = [r for r in rows if r.get("filed") == row.get("filed") and _days((_d(r["start"]), _d(r["end"]))) < 350]
    left = [year - r["val"] for r in shorter if r["start"] == row["start"]]
    return any(x and abs(value - x) <= abs(x) * 0.005 for x in (*(r["val"] for r in shorter), *left))


def _durations(facts: dict, tag: str, unit: str) -> Series:
    """(start, end) → value, the latest filing of each period."""
    best: Dict[Period, Tuple[str, float]] = {}
    rows = [p for p in _points(facts, tag, unit) if p.get("start") and p.get("val") is not None]
    for p in rows:
        k = (_d(p["start"]), _d(p["end"]))
        if _quarterly(p) and 350 <= _days(k) <= 380 and _is_part(p, rows):
            continue
        filed = p.get("filed") or ""
        if k not in best or filed >= best[k][0]:
            best[k] = (filed, float(p["val"]))
    return {k: v for k, (_, v) in best.items()}


def _is_quarter(days: int) -> bool:
    """Thirteen weeks for most; twelve or sixteen for some retailers."""
    return 75 <= days <= 125


def _quarters(periods: Series) -> Dict[date, float]:
    """Quarter end → that quarter alone."""
    out: Dict[date, float] = {}
    by_start: Dict[date, List[Tuple[date, float]]] = {}
    by_end: Dict[date, List[Tuple[date, float]]] = {}
    for (s, e), v in periods.items():
        if _is_quarter(_days((s, e))):
            out[e] = v
        if _days((s, e)) <= 380:
            by_start.setdefault(s, []).append((e, v))
            by_end.setdefault(e, []).append((s, v))
    for rows in by_start.values():
        rows.sort()
        for (e0, v0), (e1, v1) in zip(rows, rows[1:]):
            if _is_quarter((e1 - e0).days):
                out.setdefault(e1, v1 - v0)
    # Half a year less its second quarter is the first: a company whose filings
    # begin mid-year reports the first quarter no other way.
    for e, rows in by_end.items():
        rows.sort()
        for s, v in rows:
            for s2, v2 in rows:
                if s2 > s and _is_quarter((e - s2).days + 1) and _is_quarter((s2 - s).days):
                    out.setdefault(s2 - timedelta(days=1), v - v2)
    # One date per quarter: a restated year can end a day or two apart.
    clean: Dict[date, float] = {}
    for e in sorted(out):
        if clean and (e - max(clean)).days < 20:
            clean.pop(max(clean))
        clean[e] = out[e]
    return clean


def _years(periods: Series) -> Dict[date, float]:
    """Fiscal year end → that year. Amazon also files the twelve months to
    each quarter; a fiscal year is one that starts where a half-year does."""
    full = {(s, e): v for (s, e), v in periods.items() if 350 <= _days((s, e)) <= 380}
    begin = {s for (s, e) in periods if 160 <= _days((s, e)) <= 300}

    def same_day(a: date, b: date) -> bool:
        gap = abs((a - b).days) % 365.25
        return min(gap, 365.25 - gap) <= 10
    if begin:
        full = {k: v for k, v in full.items() if any(same_day(k[0], b) for b in begin)}
    return dict(sorted((e, v) for (_, e), v in full.items()))


def _size(periods: Series) -> float:
    y = _years(periods)
    if y:
        return abs(y[max(y)])
    return max((abs(v) for v in periods.values()), default=0.0)


def _pick(facts: dict, tags: Iterable[str], unit: str = "USD", largest: bool = False) -> Series:
    """The tag the company reports under now: the first in the list, or the
    largest (contract revenue is only a part of all revenue)."""
    found = [d for d in (_durations(facts, t, unit) for t in tags) if d]
    if not found:
        return {}
    newest = max(max(e for _, e in d) for d in found)
    current = [d for d in found if (newest - max(e for _, e in d)).days <= 10]
    main = max(current, key=_size) if largest else current[0]
    if largest:
        # Two can agree on the year, and one of them mean something else since:
        # News Corp filed 2,524 million of sales, and 12 as "Revenues".
        last = max(main, key=lambda p: (p[1], p[0]))
        main = next((d for d in current if _size(d) == _size(main) and abs(d.get(last, 0)) > 10 * abs(main[last])), main)
    # A renamed item keeps its history: another tag fills the periods this one
    # lacks when the two agree wherever both were filed.
    out = dict(main)
    for d in found:
        both = [k for k in d if k in main]
        if d is not main and both and all(abs(d[k] - main[k]) <= abs(main[k]) * 0.005 for k in both):
            for k, v in d.items():
                out.setdefault(k, v)
    return out


def _merge(facts: dict, tags: Iterable[str]) -> Series:
    """One series from tags that mean the same, the largest where they
    overlap: a company that renamed an item keeps its history."""
    out: Series = {}
    for t in tags:
        for k, v in _durations(facts, t, "USD").items():
            if k not in out or abs(v) > abs(out[k]):
                out[k] = v
    return out


def _add(a: Series, b: Series) -> Series:
    return {k: v + b[k] for k, v in a.items() if k in b}


def _near(x: date, y: date, days: int = 8) -> bool:
    return abs((x - y).days) <= days


def _ttm(periods: Series, end: date) -> Optional[float]:
    """Twelve months to `end`: the last year, plus this year to date, less the
    same stretch of last year. Four single quarters where that is missing."""
    for (s, e), v in periods.items():
        if _near(e, end) and 350 <= _days((s, e)) <= 380:
            return v
    for (s, e), v in periods.items():
        if not _near(e, end) or _days((s, e)) > 300:
            continue
        year = next((x for (a, b), x in periods.items()
                     if _near(b, s - timedelta(days=1)) and 350 <= _days((a, b)) <= 380), None)
        prior = next((x for (a, b), x in periods.items()
                      if _near(b, e - timedelta(days=364)) and abs(_days((a, b)) - _days((s, e))) <= 8), None)
        if year is not None and prior is not None:
            return year + v - prior
    q = _quarters(periods)
    last = [e for e in q if e <= end + timedelta(days=8)][-4:]
    if len(last) < 4 or not _near(last[-1], end) or not 240 <= (last[-1] - last[0]).days <= 300:
        return None
    return sum(q[e] for e in last)


def _within_year(periods: Series, end: date) -> float:
    """Twelve months of an item that is filed only when there is one."""
    whole = _ttm(periods, end)
    if whole is not None:
        return whole
    return sum(v for e, v in _quarters(periods).items() if end - timedelta(days=357) <= e <= end + timedelta(days=8))


def _regular(periods: Series, total: float, end: date) -> float:
    """A year of the ordinary dividend, without a one-off special one."""
    q = sorted(abs(v) for e, v in _quarters(periods).items() if end - timedelta(days=750) <= e <= end + timedelta(days=8))
    usual = 4 * q[len(q) // 2] if len(q) >= 6 else 0
    return usual if usual and abs(total) > 1.5 * usual else abs(total)


def _yoy(q: Dict[date, float], end: date) -> Optional[float]:
    prior = next((e for e in q if 355 <= (end - e).days <= 375), None)
    if prior is None or q[prior] <= 0:
        return None
    return (q[end] / q[prior] - 1) * 100


def _instant(facts: dict, tag: str, on: date) -> Optional[float]:
    """The balance-sheet value at a date, as last filed."""
    best: Optional[Tuple[Tuple[date, str], float]] = None
    for p in _points(facts, tag, "USD"):
        if p.get("val") is None or p.get("start") or not _near(_d(p["end"]), on):
            continue
        k = (_d(p["end"]), p.get("filed") or "")
        if best is None or k > best[0]:
            best = (k, float(p["val"]))
    return best[1] if best else None


def _first(facts: dict, tags: Iterable[str], on: date) -> Optional[float]:
    return next((x for x in (_instant(facts, t, on) for t in tags) if x is not None), None)


def _has_sign(facts: dict, pattern: re.Pattern, since: date) -> bool:
    day = since.isoformat()
    return any(pattern.search(tag) and any((r.get("end") or "") >= day and r.get("val")
                                           for rows in (node.get("units") or {}).values() for r in rows)
               for tag, node in (facts.get("us-gaap") or {}).items())


def _debt(facts: dict, on: date) -> Optional[float]:
    long_term = _first(facts, DEBT_LONG, on)
    if long_term is not None:
        short = _first(facts, DEBT_SHORT_ALL, on)
        if short is None:
            short = (_first(facts, DEBT_SHORT_PART, on) or 0) + (_first(facts, DEBT_SHORT_BORROWED, on) or 0)
        return long_term + short
    total = _first(facts, DEBT_TOTAL, on)
    if total is not None:
        return total
    return None if _has_sign(facts, DEBT_SIGN, on - timedelta(days=500)) else 0.0


def _pct(a: Optional[float], b: Optional[float]) -> Optional[float]:
    return None if a is None or not b else round(a / b * 100, 1)


def share_counts(facts: dict) -> Dict[date, float]:
    """Diluted shares by quarter end. Some companies file them in thousands or
    in millions without saying so: Cytokinetics came out with 139,045 shares
    and a market value of $8 million."""
    out = {e: v for (s, e), v in _pick(facts, SHARES, "shares").items() if _is_quarter(_days((s, e)))}
    small = [e for e, v in out.items() if v < 2e6]
    if not small:
        return dict(sorted(out.items()))
    usual = sorted(v for v in out.values() if v >= 2e6)
    if usual:
        # Other quarters show the real size: take the scale that comes closest.
        size = usual[len(usual) // 2]
        for e in small:
            out[e] *= min((1.0, 1e3, 1e6), key=lambda k: abs(math.log(max(out[e], 1e-9) * k / size)))
        return dict(sorted(out.items()))
    eps = {e: v for (s, e), v in _pick(facts, ("EarningsPerShareDiluted", "EarningsPerShareBasicAndDiluted",
                                                "EarningsPerShareBasic"), "USD/shares").items() if _is_quarter(_days((s, e)))}
    profit = {e: v for (s, e), v in _pick(facts, NET_INCOME).items() if _is_quarter(_days((s, e)))}
    last = max(out)
    # Earnings over earnings per share is the number of shares. Agreeing with
    # it, a small count is real: Seaboard has under a million.
    if eps.get(last) and profit.get(last) and 0.5 < profit[last] / eps[last] / out[last] < 2:
        return dict(sorted(out.items()))
    scale = 1e6 if out[last] < 1e4 else 1e3
    return {e: v * scale for e, v in sorted(out.items())}


def counted_on(facts: dict, end: date) -> Optional[str]:
    """The day on which the share count of the quarter that ended then was
    filed, the last time it was: a later split is not in it."""
    return max((p["filed"][:10] for tag in SHARES for p in _points(facts, tag, "shares")
                if p.get("filed") and p.get("start") and _d(p["end"]) == end and _is_quarter(_days((_d(p["start"]), end)))), default=None)


def summarise(facts: dict, today: Optional[date] = None) -> Optional[Dict[str, Any]]:
    """The figures the analysis needs, or None when there is no current filing.
    `facts` is {"us-gaap": {tag: {"units": {unit: [...]}}}, "sic": "6021"}."""
    today = today or datetime.now(timezone.utc).date()
    sic = str(facts.get("sic") or "")
    lender = sic[:2] in ("60", "61") or sic == "6712"
    rev_p = _pick(facts, BANK_REVENUE if lender else REVENUE, largest=True)
    # An abandoned tag from years ago is not a revenue figure.
    if rev_p and (today - max(e for _, e in rev_p)).days > STALE_DAYS:
        rev_p = {}
    if lender or not rev_p:
        # A bank's revenue is what it earns on lending, net, plus its fees. The
        # fees alone also carry the ordinary revenue tag.
        net_interest, fees = _pick(facts, ("InterestIncomeExpenseNet",)), _pick(facts, ("NoninterestIncome",))
        both = _add(net_interest, fees) if fees else net_interest
        if both and (not rev_p or max(e for _, e in both) > max(e for _, e in rev_p) + timedelta(days=10)):
            rev_p = both
    if lender and not rev_p:
        rev_p = _pick(facts, REVENUE, largest=True)
    rev_q = _quarters(rev_p)
    if not rev_q or (today - max(rev_q)).days > STALE_DAYS:
        return None
    end = max(rev_q)

    ni_p = _pick(facts, NET_INCOME)
    ni_q = _quarters(ni_p)
    ocf_p, capex_p = _merge(facts, OPERATING_CASH), _merge(facts, CAPEX)
    if sic[:2] == "13":
        capex_p = {**capex_p, **_durations(facts, DRILLING, "USD")}
    ocf_y, capex_y = _years(ocf_p), _years(capex_p)

    # Capital spending that was not reported is unknown, not zero.
    fcf_years = [{"year_end": e.isoformat(), "value": ocf_y[e] - abs(capex_y[e])}
                 for e in sorted(ocf_y) if e in capex_y][-3:]
    if fcf_years and (today - _d(fcf_years[-1]["year_end"])).days > 365 + STALE_DAYS:
        fcf_years = []
    ocf, capex = _ttm(ocf_p, end), _ttm(capex_p, end)
    fcf = ocf - abs(capex) if ocf is not None and capex is not None else None

    def ttm(tags: Iterable[str]) -> Optional[float]:
        """Twelve months of the first of these tags that has them."""
        return next((x for x in (_ttm(_durations(facts, t, "USD"), end) for t in tags) if x is not None), None)

    revenue, net_income = _ttm(rev_p, end), ttm(NET_INCOME)
    depreciation = ttm(DEPRECIATION)
    if depreciation is None:
        wear, intangibles = ttm(("Depreciation",)), ttm(("AmortizationOfIntangibleAssets",))
        depreciation = wear + (intangibles or 0) if wear is not None else None
    op_income = ttm(OPERATING_INCOME)
    ebitda, partial = None, False
    if op_income is not None and depreciation is not None:
        ebitda = op_income + depreciation
    else:
        # Some of the largest companies file no operating income. Interest that
        # is not filed either is left out: the figure is then too low, and debt
        # measured against it too high, never the reverse.
        tax, interest = ttm(INCOME_TAX), ttm(INTEREST)
        if None not in (net_income, tax, depreciation):
            ebitda, partial = net_income + tax + (interest or 0) + depreciation, interest is None
    # Before write-downs. One goodwill charge had General Mills owing 64 times
    # its earnings.
    if ebitda is not None:
        ebitda += max(0.0, *(_within_year(_durations(facts, t, "USD"), end) for t in WRITE_DOWNS))

    gross = ttm(GROSS_PROFIT)
    if gross is None and revenue is not None:
        cost = ttm(COST)
        gross = revenue - cost if cost is not None else None
    assets = _instant(facts, "Assets", end)

    debt, cash, liquid = _debt(facts, end), _first(facts, CASH, end), _first(facts, LIQUID, end)
    net_debt = debt - cash - (liquid or 0) if debt is not None and cash is not None else None

    shares_q = share_counts(facts)
    share_change = _yoy(shares_q, max(shares_q)) if shares_q and (end - max(shares_q)).days <= 130 else None

    paid, dividends = {}, None
    for tag in DIVIDENDS:
        paid = _durations(facts, tag, "USD")
        dividends = _ttm(paid, end)
        if dividends is not None:
            dividends = _regular(paid, dividends, end)
            break
    if dividends is None and shares_q:
        per_share = next((x for x in (_ttm(_durations(facts, t, "USD/shares"), end) for t in DIVIDENDS_PER_SHARE)
                          if x is not None), None)
        dividends = per_share * shares_q[max(shares_q)] if per_share is not None else None
    if dividends is None and not _has_sign(facts, DIVIDEND_SIGN, end - timedelta(days=400)):
        dividends = 0.0

    r1: Callable = lambda x: None if x is None else round(x, 1)  # noqa: E731
    return {
        "as_of": end.isoformat(), "sic": sic,
        "quarters": [{"end": e.isoformat(), "revenue": rev_q[e], "revenue_yoy_pct": r1(_yoy(rev_q, e)),
                      "net_income": next((v for k, v in ni_q.items() if _near(k, e)), None)}
                     for e in list(rev_q)[-8:]],
        "revenue_ttm": revenue, "net_income_ttm": net_income, "operating_cash_ttm": ocf,
        "fcf_ttm": fcf, "fcf_years": fcf_years,
        "ebitda_ttm": ebitda, "ebitda_partial": partial, "depreciation_ttm": depreciation,
        "debt": debt, "cash": cash, "short_term_investments": liquid, "net_debt": net_debt,
        "net_debt_to_ebitda": round(net_debt / ebitda, 2) if net_debt is not None and ebitda and ebitda > 0 else None,
        "dividends_ttm": abs(dividends) if dividends is not None else None,
        "gross_profit_to_assets_pct": _pct(gross, assets),
        "accruals_to_assets_pct": _pct(net_income - ocf if net_income is not None and ocf is not None else None, assets),
        "share_count_change_pct": r1(share_change),
    }


# ── fetching ─────────────────────────────────────────────────────────────────

def parse_instance(body: bytes, filed: str, form: str) -> Dict[str, Any]:
    """The company-wide us-gaap figures of one filing, in the shape of the
    SEC's data service. Figures for a segment or a subsidiary are left out."""
    contexts: Dict[str, Tuple[Optional[str], Optional[str]]] = {}
    units: Dict[str, str] = {}
    raw: List[Tuple[str, Optional[str], Optional[str], str]] = []
    for _, el in ET.iterparse(io.BytesIO(body)):
        ns, _, tag = el.tag[1:].partition("}")
        if tag == "context":
            if not any(x.tag.endswith(("}segment", "}scenario")) for x in el.iter()):
                p = {x.tag.rpartition("}")[2]: (x.text or "").strip() for x in el.iter()}
                contexts[el.get("id")] = (p.get("startDate"), p.get("endDate") or p.get("instant"))
            el.clear()
        elif tag == "unit":
            units[el.get("id")] = "/".join((x.text or "").strip().split(":")[-1]
                                           for x in el.iter() if x.tag.endswith("}measure"))
            el.clear()
        elif "us-gaap" in ns:
            if el.text and el.get("unitRef"):
                raw.append((tag, el.get("contextRef"), el.get("unitRef"), el.text))
            el.clear()
    out: Dict[str, Any] = {}
    for tag, ctx, unit, text in raw:
        if ctx not in contexts:
            continue
        try:
            value = float(text)
        except ValueError:
            continue
        start, end = contexts[ctx]
        row = {"end": end, "val": value, "filed": filed, "form": form, **({"start": start} if start else {})}
        out.setdefault(tag, {"units": {}})["units"].setdefault(units.get(unit, ""), []).append(row)
    return out


def _blend(into: dict, more: dict) -> None:
    for tag, node in more.items():
        units = into.setdefault(tag, {"units": {}})["units"]
        for unit, rows in (node.get("units") or {}).items():
            units.setdefault(unit, []).extend(rows)


def _accessions(tags: dict) -> set:
    """The filings the data service has read. None of them, if it holds no
    recent revenue: it drops single items too (APA's, for one)."""
    since = (datetime.now(timezone.utc).date() - timedelta(days=STALE_DAYS)).isoformat()
    if not any(r["end"] >= since for t in (*REVENUE, "InterestIncomeExpenseNet")
               for r in ((tags.get(t) or {}).get("units") or {}).get("USD") or []):
        return set()
    return {r.get("accn") for node in tags.values() for rows in (node.get("units") or {}).values() for r in rows}


async def _get(client: httpx.AsyncClient, url: str) -> Optional[bytes]:
    resp = await client.get(url)
    if resp.status_code == 404:
        return None
    resp.raise_for_status()
    return resp.content


async def download(client: httpx.AsyncClient, cik: int, before: Iterable[int] = ()) -> dict:
    """Everything one company has filed as figures, with its predecessors'
    history and any recent report the data service left out."""
    loop = asyncio.get_running_loop()
    run = lambda fn, *a: loop.run_in_executor(None, fn, *a)  # noqa: E731
    tags: dict = {}
    sic = ""
    results: set = set()
    for i, number in enumerate(dict.fromkeys((cik, *PREDECESSORS.get(cik, ()), *before))):
        body = await _get(client, FACTS_URL.format(cik=number))
        found = (await run(lambda b: json.loads(b).get("facts") or {}, body)).get("us-gaap") or {} if body else {}
        listing = await _get(client, FILINGS_URL.format(cik=number))
        info = await run(json.loads, listing) if listing else {}
        sic = sic or str(info.get("sic") or "")
        recent = (info.get("filings") or {}).get("recent") or {}
        # Item 2.02 of an 8-K: the day a company announced its results.
        results.update(filed for form, items, filed in zip(*(recent.get(k) or [] for k in ("form", "items", "filingDate")))
                       if form == "8-K" and "2.02" in items)
        known = await run(_accessions, found)
        cutoff = (datetime.now(timezone.utc).date() - timedelta(days=500)).isoformat()
        for form, report, filed, accession, name in zip(*(recent.get(k) or [] for k in (
                "form", "reportDate", "filingDate", "accessionNumber", "primaryDocument"))):
            if form not in ("10-Q", "10-K") or report < cutoff or accession in known or not name.endswith(".htm"):
                continue
            instance = await _get(client, INSTANCE_URL.format(
                cik=number, accession=accession.replace("-", ""), name=name[:-4] + "_htm.xml"))
            if instance:
                _blend(found, await run(parse_instance, instance, filed, form))
        _blend(tags, found)
    return {"us-gaap": tags, "sic": sic, "results_on": sorted(results)} if tags else {}


_ciks: Dict[str, int] = {}
_ciks_at: Optional[datetime] = None
_lock = asyncio.Lock()


def _norm(symbol: str) -> str:
    return symbol.upper().replace(".", "-")


async def _cik(client: httpx.AsyncClient, symbol: str) -> Optional[int]:
    global _ciks, _ciks_at
    async with _lock:
        now = datetime.now(timezone.utc)
        if not _ciks or _ciks_at is None or now - _ciks_at > timedelta(days=1):
            body = await _get(client, TICKERS_URL)
            if not body:
                raise RuntimeError("the SEC ticker list is unavailable")
            _ciks = {_norm(r["ticker"]): int(r["cik_str"]) for r in json.loads(body).values()}
            _ciks_at = now
    return _ciks.get(_norm(symbol))


async def _earlier_numbers(client: httpx.AsyncClient, r, symbol: str, cik: int) -> List[int]:
    """The SEC numbers this ticker had before, when the new holder of the
    ticker is the old company's successor and not a stranger. Remembers the
    number seen today, so the next move is recognised by itself."""
    try:
        raw = await r.hget(NUMBERS_KEY, _norm(symbol))
        seen: List[int] = json.loads(raw) if raw else []
    except Exception:
        return []
    if cik in seen:
        return [n for n in seen if n != cik]
    if seen:
        # A successor announces itself with form 8-K12B.
        listing = await _get(client, FILINGS_URL.format(cik=cik))
        forms = ((json.loads(listing).get("filings") or {}).get("recent") or {}).get("form") or [] if listing else []
        if not any(f.startswith("8-K12") for f in forms):
            seen = []
        else:
            logger.info("SEC number changed, history joined", symbol=symbol, new=cik, old=seen)
    try:
        await r.hset(NUMBERS_KEY, _norm(symbol), json.dumps([*seen, cik]))
    except Exception:
        pass
    return seen


async def fetch(client: httpx.AsyncClient, r, symbol: str) -> dict:
    """Raw figures for a symbol; {} when it files none with the SEC."""
    cik = await _cik(client, symbol)
    if cik is None:
        return {}
    return await download(client, cik, await _earlier_numbers(client, r, symbol, cik))


def client() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=60, headers=EDGAR_HEADERS, follow_redirects=True)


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
        async with client() as c:
            facts = await fetch(c, r, symbol)
        out = await asyncio.get_running_loop().run_in_executor(None, summarise, facts) if facts else None
        if out:
            try:
                await r.set(key, json.dumps(out), ex=CACHE_SECONDS)
            except Exception:
                pass
        return out
    finally:
        await r.aclose()
