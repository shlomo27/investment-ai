#!/usr/bin/env python3
"""The rule of the stocks of the month is locked. This says when it changed.

    python scripts/check_monthly_rule.py

It was settled on 29.12.2026 after a test over eight years, in which some two
hundred other ideas looked good and did not last. What the list is worth is
counted from there on, month by month, and that count means something only as
long as the rule stays the same: the choice in services/monthly_list.py and
the grade of a company in services/economy.py. Whoever changes either on
purpose raises RULE, which starts a new count, and puts the new print below.
"""
import hashlib
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app.services.economy import grades  # noqa: E402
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


def main() -> int:
    got, sector, company = lists()
    problems = []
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
