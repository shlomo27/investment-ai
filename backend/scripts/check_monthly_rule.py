#!/usr/bin/env python3
"""The rule of the List of 20 is locked. This says when it changed.

    python scripts/check_monthly_rule.py

It was settled on 1.1.2027, after a test over sixteen years in which millions of
other ideas looked good and did not last. What the list is worth is counted
from there on, month by month, and that count means something only as long as
the rule stays the same: the choice in services/monthly_list.py and the grade of
a company in services/economy.py. Whoever changes either on purpose raises RULE,
which starts a new count, and puts the new print below.

It also says when one of these goes wrong:
  a split          changes what a company is worth. Until 31.12.2026 it did,
                   from the yearly report to the next quarterly one: KLA would
                   have led the list of September 2026 at a tenth of its value
  a part of a year is read as the whole. Until 1.1.2027 it was, where a
                   quarterly report files a quarter under the year before
  the count        of the list against the index is not what someone who held
                   its shares would have, through replacements, a company that
                   was bought and days without trade
"""
import hashlib
import random
import sys
from datetime import date, timedelta
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app.services.economy import figures, grades, worth  # noqa: E402
from app.services.market_data.company_facts import summarise  # noqa: E402
from app.services.monthly_list import COST, FELL, RULE, SIZE, STAYS, choose, month_by_month, parts, successor, troubles  # noqa: E402

LOCKED = {1: "e812cb009d00f414", 2: "f6467ad9290bee62", 3: "b6b011eda995ac0a"}


def filings(rng):
    """Made-up figures of a company. Some have none, and some lack a few."""
    if rng.random() < 0.04:
        return None
    money = rng.random() < 0.25
    got = {k: None if rng.random() < 0.1 else rng.gauss(*v) for k, v in {
        "income": (1e9, 1e9), "issued": (0, 4), "equity": (8e9, 4e9), "profit": (0.15, 0.1), "cash": (1e9, 1e9)}.items()}
    return {**got, "money": money, **({"profit": None, "cash": None} if money else {})}


def lists():
    """Twelve half-years of lists of 500 made-up companies, and who would take
    the place of the first of each."""
    rng = random.Random(7)
    value = {f"S{i:03}": 4e12 * (i + 1) ** -1.15 for i in range(500)}
    held, out = [], []
    for _ in range(12):
        value = {s: v * rng.lognormvariate(0.04, 0.2) for s, v in value.items()}
        grade = grades({s: filings(rng) for s in value}, value)
        got = choose(value, grade, held)
        held = [s for s, _ in got]
        out.append((got, successor(value, grade, got[0][1], held), [len(p) for p in parts(value)]))
    return out


class Prices:
    def __init__(self, days, rng, drop=()):
        close, rows = 100.0, []
        for d in days:
            opened = close * (1 + rng.gauss(0, 0.005))
            close *= 1 + rng.gauss(0.0005, 0.02)
            if d not in drop:
                rows.append((d, opened, close))
        self.dates, self.o, self.c = np.array([x[0] for x in rows]), np.array([x[1] for x in rows]), np.array([x[2] for x in rows])

    def at(self, day, k):
        """The open (1) or the close (2) of a day, or the last price before it."""
        i = int(np.searchsorted(self.dates, day))
        return float((self.o if k == 1 else self.c)[i]) if i < len(self.dates) and self.dates[i] == day else float(self.c[i - 1])


def count():
    """The largest difference, in percent, between the line that customers see
    and the shares that someone held who bought the same."""
    rng = random.Random(3)
    days = [d.isoformat() for d in (date(2027, 1, 4) + timedelta(days=i) for i in range(400)) if d.weekday() < 5]
    gone = {"S03": [d for d in days if d > "2027-03-16"], "S07": ["2027-05-03", "2027-07-01"]}
    bars = {s: Prices(days, rng, gone.get(s, ())) for s in ("SPY", *(f"S{i:02}" for i in range(40)))}
    stock = lambda i: {"symbol": f"S{i:02}", "warnings": []}  # noqa: E731
    plan = [{"month": "2027-01", "after": "2027-01-01", "stocks": [stock(i) for i in range(20)], "changes": [
                {"after": "2027-03-19", "symbol": "S03", "stock": stock(25)}, {"after": "2027-04-30", "symbol": "S07", "stock": stock(26)},
                {"after": "2027-05-14", "symbol": "S25", "stock": stock(27), "costs": False}]},
            {"month": "2027-07", "after": "2027-06-30", "stocks": [stock(i) for i in (*range(4, 16), *range(28, 36))], "changes": []}]
    held, hand, first = {}, {}, {next(d for d in days if d > x["after"]): x for x in plan}
    changes = {next(d for d in days if d > c["after"]): c for x in plan for c in x["changes"]}
    for d in days:
        if d in first:
            new = [x["symbol"] for x in first[d]["stocks"]]
            now = {s: n * bars[s].at(d, 1) for s, n in held.items()}
            whole = sum(now.values()) or 1.0
            whole *= 1 - COST * sum(abs((s in new) / len(new) - now.get(s, 0) / whole) for s in {*new, *now})
            held = {s: whole / len(new) / bars[s].at(d, 1) for s in new}
        if d in changes:
            c = changes[d]
            sold = held.pop(c["symbol"]) * bars[c["symbol"]].at(d, 1) * ((1 - COST) ** 2 if c.get("costs", True) else 1)
            held[c["stock"]["symbol"]] = sold / bars[c["stock"]["symbol"]].at(d, 1)
        hand[d] = (sum(n * bars[s].at(d, 2) for s, n in held.items()) - 1) * 100
    return max(abs(x["ours"] - hand[x["day"]]) for x in month_by_month(plan, bars)["line"])


def made_up(counted_until="2025-09-30"):
    """What a made-up company files: a billion of sales a quarter, and 100
    million shares, which its yearly reports do not count for the last quarter."""
    rows = {"Revenues": [], "NetIncomeLoss": [], "WeightedAverageNumberOfDilutedSharesOutstanding": []}
    ends = ("03-31", "06-30", "09-30")
    for y in (2023, 2024, 2025):
        for start, end in zip(("01-01", "04-01", "07-01"), ends):
            filed = (date.fromisoformat(f"{y}-{end}") + timedelta(days=35)).isoformat()
            for tag, value in zip(rows, (1e9, 1e8, 1e8)):
                if tag[0] != "W" or f"{y}-{end}" <= counted_until:
                    rows[tag].append({"start": f"{y}-{start}", "end": f"{y}-{end}", "val": value, "filed": filed, "form": "10-Q"})
        for tag, value in zip(rows, (4e9, 4e8, 5e8)):
            rows[tag].append({"start": f"{y}-01-01", "end": f"{y}-12-31", "val": value, "filed": f"{y + 1}-02-20", "form": "10-K"})
    unit = {"WeightedAverageNumberOfDilutedSharesOutstanding": "shares"}
    return {"sic": "5200", "us-gaap": {t: {"units": {unit.get(t, "USD"): v}} for t, v in rows.items()}}


def after_a_split(counted_until="2025-09-30"):
    """What that company is worth on an evening after its yearly report, at $300
    a share before it splits five for one on 20.12.2025."""
    days = [(date(2025, 2, 1) + timedelta(days=i)).isoformat() for i in range(400)]
    read = figures(made_up(counted_until), date(2026, 3, 2))
    return worth(read, 60.0, {d: 60.0 for d in days}, {d: 60.0 if d >= "2025-12-20" else 300.0 for d in days})


def sales(year_again, moved=False):
    """Its sales of twelve months by the report of May 2026: 1.1 billion in the
    quarter, a billion in the one a year before, and 2025 filed again as this.
    `moved`: under another tag from now on, with 5 million left under this one."""
    def report(quarter, year):
        return [{"start": start, "end": end, "val": value, "filed": "2026-05-05", "form": "10-Q"} for start, end, value in (
            ("2026-01-01", "2026-03-31", quarter), ("2025-01-01", "2025-03-31", 1e9), ("2025-01-01", "2025-12-31", year))]
    facts = made_up()
    rows = facts["us-gaap"]["Revenues"]["units"]["USD"]
    if moved:
        facts["us-gaap"]["RevenueFromContractWithCustomerExcludingAssessedTax"] = {"units": {"USD": rows + report(1.1e9, 4e9)}}
    rows += report(5e6 if moved else 1.1e9, year_again)
    return summarise(facts, date(2026, 5, 6))["revenue_ttm"]


def main() -> int:
    got = lists()
    problems = []
    if after_a_split() != 30e9:
        problems.append(f"a split changes what a company is worth: {after_a_split()}, not 30 billion")
    if after_a_split(counted_until="2024-09-30") is not None:
        problems.append("a share count from more than a year ago is used as today's")
    for part in (1e9, 1.1e9, 3e9, 0.4e9):  # that quarter, this one, what was left of 2025 after one, something else
        if sales(part) != 4.1e9:
            problems.append(f"a part of a year is read as the whole: sales of {sales(part)}, not 4.1 billion")
    if sales(2e7, moved=True) != 4.1e9:
        problems.append(f"what is left under an old tag is read as the sales: {sales(2e7, moved=True)}, not 4.1 billion")
    if sales(3.6e9) != 3.7e9:
        problems.append(f"a year that a quarterly report restates is not used: sales of {sales(3.6e9)}, not 3.7 billion")
    if count() > 0.006:
        problems.append(f"the list is not counted as its shares would do: {count():.3f}% apart")
    closes = {"SPY": {"a": 100.0, "b": 98.0}, "S1": {"a": 100.0, "b": 72.9}, "S2": {"a": 100.0, "b": 73.1}, "S3": {"a": 100.0}}
    wrong = troubles([{"symbol": s} for s in ("S1", "S2", "S3")], "0", closes, ["a", "b"])
    if set(wrong) != {"S1", "S3"} or "fell" not in wrong["S1"] or wrong["S3"].get("silent") != 1:
        problems.append(f"a fall of {FELL:.0%} more than the index, or a stock that stopped, is not seen: {wrong}")
    for x, next_one, _ in got:
        if len(x) != SIZE or len({s for s, _ in x}) != SIZE or [k for _, k in x] != list(range(SIZE)):
            problems.append(f"a list of {len(x)} stocks")
        if next_one is None or next_one[0] in {s for s, _ in x}:
            problems.append("no other company to take a stock's place")
    print_ = hashlib.sha256(repr((SIZE, STAYS, got)).encode()).hexdigest()[:16]
    if LOCKED.get(RULE) != print_:
        problems.append(f"the rule chooses other stocks than the locked one: {print_}, not {LOCKED.get(RULE)}")
    for p in sorted(set(problems)):
        print(f"✗ {p}")
    if not problems:
        names = [{s for s, _ in x} for x, _, _ in got]
        kept = sum(len(a & b) for a, b in zip(names, names[1:])) / (len(names) - 1)
        print(f"✓ The rule of the List of 20 is the locked one ({len(got)} lists, {kept:.0f} of {SIZE} stay each time).")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
