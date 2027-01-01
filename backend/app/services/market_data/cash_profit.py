"""What a company earns in cash in a year on what it owns, from its filings.

Its profit before interest, taxes and wear, with what it spent on research
added back and without what became tied up in the business over the year, next
to its assets. After Ball, Gerakos, Linnainmaa and Nikolaev (2016), who found
it the steadiest sign of a good business among the ways to measure a profit.

Part of what chooses the list of 20 (services/economy.py), so changing
anything here changes that rule. No network.
"""
from __future__ import annotations

from datetime import date
from typing import Any, Dict, Iterable, List, Optional

from app.services.market_data import company_facts as cf

PRETAX = ("IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest",
          "IncomeLossFromContinuingOperationsBeforeIncomeTaxesMinorityInterestAndIncomeLossFromEquityMethodInvestments",
          "IncomeLossFromContinuingOperationsBeforeIncomeTaxes")
RESEARCH = ("ResearchAndDevelopmentExpense", "ResearchAndDevelopmentExpenseExcludingAcquiredInProcessCost",
            "ResearchAndDevelopmentExpenseSoftwareExcludingAcquiredInProcessCost")
#: The right to use what it rents. Since 2019 it stands among the assets.
LEASED = "OperatingLeaseRightOfUseAsset"
#: What a business ties up, or others advance to it: the names on the balance
#: sheet, the line of the cash-flow statement that says how much more it was
#: than a year ago, and whether more of it takes cash or brings it.
TIED_UP = (
    (("AccountsReceivableNetCurrent", "ReceivablesNetCurrent", "AccountsAndOtherReceivablesNetCurrent", "AccountsNotesAndLoansReceivableNetCurrent"),
     ("IncreaseDecreaseInAccountsReceivable", "IncreaseDecreaseInAccountsAndOtherReceivables", "IncreaseDecreaseInReceivables"), 1),
    (("InventoryNet", "InventoryNetOfAllowancesCustomerAdvancesAndProgressBillings"), ("IncreaseDecreaseInInventories",), 1),
    (("PrepaidExpenseAndOtherAssetsCurrent", "PrepaidExpenseCurrent"),
     ("IncreaseDecreaseInPrepaidDeferredExpenseAndOtherAssets", "IncreaseDecreaseInPrepaidExpense"), 1),
    (("AccountsPayableCurrent", "AccountsPayableTradeCurrent", "AccountsPayableAndAccruedLiabilitiesCurrent"),
     ("IncreaseDecreaseInAccountsPayable", "IncreaseDecreaseInAccountsPayableTrade", "IncreaseDecreaseInAccountsPayableAndAccruedLiabilities"), -1),
    (("AccruedLiabilitiesCurrent", "OtherAccruedLiabilitiesCurrent"), ("IncreaseDecreaseInAccruedLiabilities",), -1),
    (("ContractWithCustomerLiabilityCurrent", "DeferredRevenueCurrent"),
     ("IncreaseDecreaseInContractWithCustomerLiability", "IncreaseDecreaseInDeferredRevenue"), -1),
    (("ContractWithCustomerLiabilityNoncurrent", "DeferredRevenueNoncurrent"), (), -1),
)


def _by_day(facts: dict, name: str) -> Dict[date, float]:
    """A balance-sheet item under one name, by day, as last filed."""
    last: Dict[str, tuple] = {}
    for p in cf._points(facts, name, "USD"):
        if not p.get("start") and p.get("val") is not None and (p.get("filed") or "") >= last.get(p["end"], ("",))[0]:
            last[p["end"]] = p.get("filed") or "", float(p["val"])
    return {date.fromisoformat(d): v for d, (_, v) in last.items()}


class _Books:
    """The last report of a company, and the one of a year before."""

    def __init__(self, facts: dict, end: date):
        self.facts, self.end = facts, end
        # 29 February has no day a year before.
        self.when = [date(end.year - k, end.month, min(end.day, 28) if end.month == 2 else end.day) for k in range(2)]
        self.whole = _by_day(facts, "Assets")
        # The balance sheets are of the days on which the total was struck.
        self.stood = [min((d for d in sorted(self.whole) if cf._near(d, w)), key=lambda d: abs((d - w).days), default=None) for w in self.when]

    def held(self, names: Iterable[str]) -> List[Optional[float]]:
        """An item of the two balance sheets, under the first name in use.
        Another name fills a day that this one lacks if the two agree wherever
        both were filed. Never negative."""
        found = [_by_day(self.facts, name) for name in names]
        main = next((x for x in found if self.stood[0] in x), {})
        out = dict(main)
        for x in found:
            both = [d for d in x if d in main]
            if both and all(abs(x[d] - main[d]) <= abs(main[d]) * 0.005 for d in both):
                for d, v in x.items():
                    out.setdefault(d, v)
        return [x if x is None or x >= 0 else None for x in (out.get(d) for d in self.stood)]

    def leased(self) -> float:
        """Some file it once a year only: then the last figure before. Not
        filed: none. More than all that the company owns is none either."""
        by_day = {d: v for d, v in _by_day(self.facts, LEASED).items() if v < self.whole.get(d, float("inf"))}
        return next((by_day[x] for x in sorted(by_day, reverse=True) if self.stood[0] and 0 <= (self.stood[0] - x).days <= 400), 0.0)

    def year(self, names: tuple, signed: bool = False) -> Optional[float]:
        """Twelve months of an item, under a name that also has the year
        before if there is one."""
        tries = [cf._pick(self.facts, names), *(cf._durations(self.facts, name, "USD") for name in names)]
        got = [[cf._ttm(x, w) for w in self.when] for x in tries if x]
        if not signed:
            got = [[v if v is None or v >= 0 else None for v in x] for x in got]
        return next((x[0] for x in got if None not in x), next((x[0] for x in got if x[0] is not None), None))

    def yearly(self, names: tuple) -> float:
        """The same of what some file once a year only: then their last year.
        Not filed at all, it is none."""
        now = self.year(names)
        if now is None:
            years = cf._years(cf._pick(self.facts, names))
            now = next((v for e, v in reversed(years.items()) if 0 <= (self.end - e).days <= 380 and v >= 0), 0.0)
        return now

    def more(self, names: tuple, moves: tuple) -> float:
        """By how much a balance-sheet item grew in the year: its line in the
        cash-flow statement if the balance sheets do not say. No item, none."""
        now, before = self.held(names)
        if now is not None and before is not None:
            return now - before
        return (self.year(moves, signed=True) if moves else None) or 0.0


def _before_wear(books: _Books, debt: Optional[float]) -> Optional[float]:
    """The profit before interest, taxes and wear of a company that says only
    once a year how much its plant wore out, as Microsoft does."""
    profit = books.year(cf.OPERATING_INCOME, signed=True)
    if profit is None:
        before_tax, interest = books.year(PRETAX, signed=True), books.year(cf.INTEREST)
        interest = 0.0 if interest is None and debt == 0 else interest
        profit = before_tax + interest if None not in (before_tax, interest) else None
    if profit is None:
        return None
    worn = books.yearly(cf.DEPRECIATION) or books.yearly(("Depreciation",)) + books.yearly(("AmortizationOfIntangibleAssets",))
    written_down = max(cf._within_year(cf._durations(books.facts, name, "USD"), books.end) for name in cf.WRITE_DOWNS)
    return profit + worn + max(written_down, 0.0) if worn else None


def cash_profit(facts: dict, read: Dict[str, Any]) -> Optional[float]:
    """Of the assets, as a fraction. `facts`: as company_facts.fetch returns
    them. `read`: the same through company_facts.summarise."""
    books = _Books(facts, date.fromisoformat(read["as_of"]))
    assets = books.held(("Assets",))[0]
    profit = read["ebitda_ttm"] if read["ebitda_ttm"] is not None else _before_wear(books, read["debt"])
    if profit is None or assets is None or assets == books.leased():
        return None
    tied_up = sum(sign * books.more(names, moves) for names, moves, sign in TIED_UP)
    return (profit + books.yearly(RESEARCH) - tied_up) / (assets - books.leased())
