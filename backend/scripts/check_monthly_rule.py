#!/usr/bin/env python3
"""The rule of the stocks of the month is locked. This says when it changed.

    python scripts/check_monthly_rule.py

It was settled on 29.12.2026 after a test over eight years, in which some two
hundred other ideas looked good and did not last. What the list is worth is
counted from there on, month by month, and that count means something only as
long as the rule stays the same: the choice in services/monthly_list.py and
the grade of a company in services/economy.py. Whoever changes either on
purpose raises RULE, which starts a new count, and puts the new print below.

It also says when a split changes what a company is worth. Until 31.12.2026 it
did, from the yearly report to the next quarterly one: KLA would have led the
list of September 2026 at a tenth of its value.
"""
import hashlib
import random
import sys
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app.services.economy import figures, grades, worth  # noqa: E402
from app.services.monthly_list import PER_SECTOR, RULE, SIZE, STAYS, blend, choose, rank  # noqa: E402

LOCKED = {1: "e812cb009d00f414", 2: "f6467ad9290bee62"}


def filings(rng, s):
    """Made-up figures of a company. Some have none, and some lack a few."""
    if rng.random() < 0.04:
        return None
    return {k: None if rng.random() < 0.1 else rng.gauss(*v) for k, v in {
        "margin": (0.1, 0.1), "growth": (6, 15), "income": (1e9, 1e9), "cash": (1e9, 1e9), "debt": (2, 2), "issued": (0, 4)}.items()}


def lists():
    """Fourteen months of lists from made-up prices and filings of 400 companies."""
    rng = random.Random(7)
    days = [f"d{i:04}" for i in range(560)]
    names = [f"S{i:03}" for i in range(400)]
    sector = {s: f"sector {rng.randrange(11)}" for s in names}
    company = {s: names[i - 1] if i % 40 == 1 else s for i, s in enumerate(names)}  # some have two listings
    closes = {}
    for s in names:
        price, drift, out = rng.uniform(0.8, 200), rng.gauss(0.0004, 0.0016), {}
        for i, d in enumerate(days):
            price *= 1 + drift + rng.gauss(0, 0.02)
            if i >= (300 if s.endswith("7") else 0) and rng.random() > 0.002:  # young ones, and days without trading
                out[d] = price
        closes[s] = out
    before, out = [], []
    for i in range(280, 560, 21):
        risen = rank(closes, days[:i])
        known = {s: filings(rng, s) for s, _ in risen}
        value = {s: rng.uniform(2e9, 2e11) if rng.random() > 0.05 else None for s in known}
        before = choose(blend(risen, grades(known, value)), sector, company, before)
        out.append(before)
    return out, sector, company


def after_a_split(counted_until="2025-09-30"):
    """A made-up company of 100 million shares at $300 that splits five for one
    on 20.12.2025, on an evening after its yearly report, which does not count
    the shares of the last quarter. What it is worth then."""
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
    facts = {"sic": "5200", "us-gaap": {t: {"units": {unit.get(t, "USD"): v}} for t, v in rows.items()}}
    days = [(date(2025, 2, 1) + timedelta(days=i)).isoformat() for i in range(400)]
    read = figures(facts, date(2026, 3, 2))
    return worth(read, 60.0, {d: 60.0 for d in days}, {d: 60.0 if d >= "2025-12-20" else 300.0 for d in days})


def main() -> int:
    got, sector, company = lists()
    problems = []
    if after_a_split() != 30e9:
        problems.append(f"a split changes what a company is worth: {after_a_split()}, not 30 billion")
    if after_a_split(counted_until="2024-09-30") is not None:
        problems.append("a share count from more than a year ago is used as today's")
    for x in got:
        groups = [sector[s] for s in x]
        if len(x) != SIZE or len(set(x)) != SIZE:
            problems.append(f"a list of {len(x)} stocks")
        if max(map(groups.count, groups)) > PER_SECTOR:
            problems.append("more than four of a sector")
        if len({company[s] for s in x}) != len(x):
            problems.append("one company twice")
    print_ = hashlib.sha256(repr((SIZE, PER_SECTOR, STAYS, got)).encode()).hexdigest()[:16]
    if LOCKED.get(RULE) != print_:
        problems.append(f"the rule chooses other stocks than the locked one: {print_}, not {LOCKED.get(RULE)}")
    for p in sorted(set(problems)):
        print(f"✗ {p}")
    if not problems:
        kept = sum(len(set(a) & set(b)) for a, b in zip(got, got[1:])) / (len(got) - 1)
        print(f"✓ The rule of the stocks of the month is the locked one ({len(got)} lists, {kept:.0f} of {SIZE} stay each month).")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
