#!/usr/bin/env python3
"""The rule of the stocks of the month over the past, against the S&P 500.

    python scripts/monthly_rule_history.py fetch DIR    once: a quarter of an hour, free, no keys
    python scripts/monthly_rule_history.py run DIR      half a minute

The test behind the numbers in app/services/monthly_list.py: the rise alone
2.1% a year ahead, both together 1.3%. (The worst years given there, -19% and
-10%, are of every third of the days below; all of them give -20% and -10%.)
It chooses with the live functions (rank, grades, worth, blend, choose), so
what it tests is the rule itself. DIR is outside the repository: the data
belongs to others. A `fetch` that was interrupted goes on from there; for
newer prices, a new DIR.

A list is chosen by the closes of one evening, bought at the next open in 20
equal parts and kept until the next one is bought, for 0.2% of each purchase
and each sale. The S&P 500 is the SPY fund over the same days. Dividends count
on both sides. The live rule chooses on the first session of a month; the
average of the first 19 sessions shows how much of a result is that day.

What it knows on an evening:
  members   both indexes as their Wikipedia pages stood before that quarter
            began: of that time or a little older, never of today. The page of
            the S&P 400 was brought up to date only in the autumn of 2019 and
            of 2020, and all the time since
  filings   what the SEC had received by then. A figure that was corrected
            later is corrected from that later day on

Where the past was different:
  prices    Yahoo keeps none of most companies that were bought or failed, and
            files a renamed one under its new ticker only. So the lists are
            chosen from companies that were to last, which nobody could know
            then. `run` begins with how many are missing: the further back,
            the more
  filings   read by today's code and by today's SEC numbers and industries. A
            company without them gets a grade in the middle
  sectors   as the index last filed each stock
  GameStop  left out: its jump of 2021 is not the rule's doing. It would raise
            rule 1 (--with-gamestop) and leaves rule 2 as it is
  costs     keeping the parts equal every month is not charged: some 0.15% a
            year
"""
from __future__ import annotations

import argparse
import gzip
import io
import json
import os
import re
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path
from typing import Dict, List, Optional

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))
os.environ.setdefault("DATABASE_URL", "postgresql://nobody@127.0.0.1:1/none")  # imported with the app, never opened
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")

PAGES = {"500": "List of S&P 500 companies", "400": "List of S&P 400 companies"}
QUARTERS = [f"{y}-{m:02}-01" for y in range(2018, 2027) for m in (1, 4, 7, 10) if f"{y}-{m:02}" >= "2018-10"]
#: Yahoo answers only what is named as browsers are, and the SEC only what is not.
AGENT, AGENT_YAHOO = "research bot (no contact)", "Mozilla/5.0 (compatible; research bot)"


# ── the data. It belongs to others and stays out of the repository ───────────

class Site:
    """One site, asked no faster than it allows, again when it is busy."""

    def __init__(self, pause: float, agent: str = AGENT):
        import requests
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": agent})
        self.session.mount("https://", requests.adapters.HTTPAdapter(pool_maxsize=8))
        self.pause, self.last, self.gate = pause, 0.0, threading.Lock()

    def get(self, url: str, **params):
        for attempt in range(12):
            with self.gate:
                time.sleep(max(0.0, self.last + self.pause - time.time()))
                self.last = time.time()
            try:
                r = self.session.get(url, params=params, timeout=60)
            except OSError:
                time.sleep(3)
                continue
            if r.status_code == 200:
                return r
            if r.status_code in (400, 404):
                return None
            time.sleep(min(120.0, max(3.0, float(r.headers.get("retry-after") or 4 * (attempt + 1)))))
        raise RuntimeError(f"{url} did not answer")


def fetch_members(data: Path) -> None:
    """Both indexes as their pages stood at the start of each quarter."""
    import pandas as pd
    wiki, folder = Site(1.0), data / "members"
    folder.mkdir(parents=True, exist_ok=True)
    for index, title in PAGES.items():
        kept = folder / f"versions_{index}.json"
        if not kept.exists():
            versions, more = [], {}
            while True:
                got = wiki.get("https://en.wikipedia.org/w/api.php", action="query", prop="revisions", titles=title, rvlimit=500,
                               rvprop="ids|timestamp", rvend="2018-08-01T00:00:00Z", format="json", **more).json()
                versions += [(v["timestamp"], v["revid"]) for v in next(iter(got["query"]["pages"].values()))["revisions"]]
                if "continue" not in got:
                    break
                more = got["continue"]
            kept.write_text(json.dumps(sorted(versions)))
        versions = json.loads(kept.read_text())
        for day in QUARTERS:
            out = folder / f"{index}_{day}.json"
            if out.exists():
                continue
            # The last version before that day. A broken one is passed over.
            for _, version in [v for v in versions if v[0] < f"{day}T00:00:00Z"][:-6:-1]:
                rows: Dict[str, dict] = {}
                for table in pd.read_html(io.StringIO(wiki.get("https://en.wikipedia.org/w/index.php", oldid=version).text)):
                    column = {str(c[-1] if isinstance(c, tuple) else c).lower(): c for c in table.columns}
                    symbol = next((column[c] for c in ("symbol", "ticker symbol", "ticker") if c in column), None)
                    sector = next((column[c] for c in column if "sector" in c), None)
                    name = next((column[c] for c in ("security", "company", "name") if c in column), None)
                    if symbol is None or sector is None or name is None or len(table) < 380:
                        continue
                    for _, row in table.iterrows():
                        ticker = re.match(r"[A-Z]{1,5}(-[A-Z])?(?=\W|$)", str(row[symbol]).strip().replace(".", "-"))
                        if ticker:
                            rows[ticker[0]] = {"sector": str(row[sector]).replace("Healthcare", "Health Care").strip(), "name": str(row[name]).strip()}
                    break
                if len(rows) > 380:
                    out.write_text(json.dumps(rows))
                    break
            else:
                raise RuntimeError(f"no good version of {title} at {day}")
        print(f"S&P {index}: {len(QUARTERS)} quarters", flush=True)


def fetch_prices(data: Path, symbols: List[str]) -> None:
    """Daily bars since late 2017, with the splits. An empty file: Yahoo has none."""
    yahoo, folder = Site(0.1, AGENT_YAHOO), data / "prices"
    folder.mkdir(parents=True, exist_ok=True)

    def one(symbol: str) -> bool:
        r = yahoo.get(f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}", period1=1509494400, period2=int(time.time()),
                      interval="1d", events="div,splits")
        got = ((r.json()["chart"]["result"] or [{}])[0] if r else {})
        rows: Dict[str, list] = {"day": [], "open": [], "close": [], "total": []}
        if got.get("timestamp"):
            quote, total = got["indicators"]["quote"][0], got["indicators"]["adjclose"][0]["adjclose"]
            for i, at in enumerate(got["timestamp"]):
                o, c, t = quote["open"][i], quote["close"][i], total[i]
                if o and c and t:  # both sides of a trade count dividends: `open` and `total` do, `close` knows only splits
                    for key, value in zip(rows, (time.strftime("%Y-%m-%d", time.gmtime(at)), round(o * t / c, 4), round(c, 4), round(t, 4))):
                        rows[key].append(value)
        splits = sorted((time.strftime("%Y-%m-%d", time.gmtime(e["date"])), e["numerator"] / e["denominator"])
                        for e in ((got.get("events") or {}).get("splits") or {}).values())
        (folder / f"{symbol}.json").write_text(json.dumps({**rows, "splits": splits}))
        return bool(rows["day"])
    todo = [s for s in symbols if not (folder / f"{s}.json").exists()]
    with ThreadPoolExecutor(6) as pool:
        found = sum(pool.map(one, todo))
    print(f"prices: asked for {len(todo)}, found {found}", flush=True)


def fetch_filings(data: Path, symbols: List[str]) -> None:
    """The figures that each company filed, with the day on which it did."""
    from app.services.market_data import company_facts as cf
    sec, folder = Site(0.13), data / "filings"
    folder.mkdir(parents=True, exist_ok=True)
    # Every figure that the reader names, wherever in its code it does.
    tags = {"Assets", *re.findall(r'"([A-Z][A-Za-z]+)"', Path(cf.__file__).read_text())}
    number = {str(x["ticker"]).upper().replace(".", "-"): int(x["cik_str"]) for x in sec.get(cf.TICKERS_URL).json().values()}

    def one(symbol: str) -> None:
        kept: dict = {}
        sic = ""
        for cik in dict.fromkeys((number[symbol], *cf.PREDECESSORS.get(number[symbol], ()))):
            facts, listing = sec.get(cf.FACTS_URL.format(cik=cik)), sec.get(cf.FILINGS_URL.format(cik=cik))
            if facts:
                cf._blend(kept, {tag: node for tag, node in ((facts.json().get("facts") or {}).get("us-gaap") or {}).items()
                                 if tag in tags or cf.DEBT_SIGN.search(tag) or cf.DIVIDEND_SIGN.search(tag)})
            sic = sic or str((listing.json() if listing else {}).get("sic") or "")
        for node in kept.values():
            for unit, rows in node["units"].items():
                node["units"][unit] = [{k: r[k] for k in ("start", "end", "val", "filed", "form") if k in r} for r in rows if r["end"] >= "2013"]
        with gzip.open(folder / f"{symbol}.gz", "wt") as f:
            json.dump({"us-gaap": kept, "sic": sic}, f)
    todo = [s for s in symbols if s in number and not (folder / f"{s}.gz").exists()]
    with ThreadPoolExecutor(6) as pool:
        for i, _ in enumerate(pool.map(one, todo), 1):
            if i % 200 == 0:
                print(f"filings: {i} of {len(todo)}", flush=True)
    print(f"filings: asked for {len(todo)}, the SEC knows no number of {len([s for s in symbols if s not in number])}", flush=True)


def _readings(path: Path) -> tuple:
    """What the system would have read on each day on which this company filed
    a quarterly or yearly report: from what was filed by then, and no more."""
    from app.services.economy import figures
    from app.services.market_data import company_facts as cf
    from app.services.replay import filed_by
    with gzip.open(path) as f:
        facts = json.load(f)
    days = sorted({r["filed"][:10] for tag in (*cf.REVENUE, *cf.NET_INCOME, "InterestIncomeExpenseNet", "Assets")
                   for rows in ((facts["us-gaap"].get(tag) or {}).get("units") or {}).values() for r in rows
                   if r.get("form", "")[:4] in ("10-Q", "10-K") and r["filed"] >= "2017-10-01"})
    read = (figures(filed_by(facts, date.fromisoformat(d)), date.fromisoformat(d)) for d in days)
    return path.stem, [f for f in read if f]


def read_filings(data: Path) -> None:
    from multiprocessing import Pool
    paths = sorted((data / "filings").glob("*.gz"), key=lambda p: -p.stat().st_size)
    with Pool() as pool:
        got = dict(pool.imap_unordered(_readings, paths, chunksize=4))
    (data / "readings.json").write_text(json.dumps(got))
    print(f"readings: {sum(map(len, got.values()))} reports of {len(got)} companies", flush=True)


# ── the test ─────────────────────────────────────────────────────────────────

RULES = ("rule 1, the rise alone", "rule 2, both together")
DAYS = 19                                       # every month has at least this many sessions
PERIODS = (("2019 to 2026 as one run, its first list in December 2018: the numbers in monthly_list.py", "2018-12", "2026-12"),
           ("2019 to 2022 on its own", "2019-01", "2022-12"), ("2023 to 2026 on its own", "2023-01", "2026-12"))
#: Two listings of one company. The live system knows them by their SEC number.
ONE_COMPANY = (("GOOGL", "GOOG"), ("FOXA", "FOX"), ("NWSA", "NWS"), ("UA", "UAA"), ("LEN", "LEN-B"), ("BRK-B", "BRK-A"),
               ("BF-B", "BF-A"), ("DISCA", "DISCK"), ("Z", "ZG"), ("MOG-A", "MOG-B"))


class Past:
    """What was fetched, by session and stock, and what it said on an evening."""

    def __init__(self, data: Path, without: tuple = ()):
        import numpy as np
        self.lists: Dict[str, Dict[str, dict]] = {}
        for path in (data / "members").glob("?00_*.json"):
            self.lists.setdefault(path.stem[4:], {}).update(json.loads(path.read_text()))
        self.dates = sorted(self.lists)
        self.sector = {s: x["sector"] for d in self.dates for s, x in self.lists[d].items()}
        self.company = {s: pair[0] for pair in ONE_COMPANY for s in pair}
        self.known = json.loads((data / "readings.json").read_text())
        self.filed = {s: [f["filed"] for f in v] for s, v in self.known.items()}
        spy = json.loads((data / "prices" / "SPY.json").read_text())
        self.days: List[str] = spy["day"]
        at = {d: i for i, d in enumerate(self.days)}
        self.index_open, self.index_close = np.array(spy["open"]), np.array(spy["total"])
        self.open, self.close, self.last, self.splits = {}, {}, {}, {}
        for s in sorted(set(self.sector) - set(without)):
            path = data / "prices" / f"{s}.json"
            got = json.loads(path.read_text()) if path.exists() else {"day": []}
            if not got["day"]:
                continue
            rows = [(at[d], k) for k, d in enumerate(got["day"]) if d in at]
            where, which = [i for i, _ in rows], [k for _, k in rows]
            for table, key in ((self.open, "open"), (self.close, "close"), (self.last, "total")):
                table[s] = np.full(len(self.days), np.nan)
                table[s][where] = np.array(got[key])[which]
            held = np.maximum.accumulate(np.where(np.isfinite(self.last[s]), np.arange(len(self.days)), 0))
            self.last[s] = self.last[s][held]       # the last price there was
            self.splits[s] = got["splits"]
        self._ranked: Dict[int, tuple] = {}

    def members(self, day: str) -> Dict[str, dict]:
        return self.lists[max(d for d in self.dates if d <= day)]

    def reading(self, s: str, day: str) -> Optional[dict]:
        """The figures of the last report that was filed by then."""
        from bisect import bisect_right
        from app.services.market_data.company_facts import STALE_DAYS
        k = bisect_right(self.filed.get(s) or [], day)
        f = self.known[s][k - 1] if k else None
        return f if f and (date.fromisoformat(day) - date.fromisoformat(f["as_of"])).days <= STALE_DAYS else None

    def split(self, s: str, after: str, until: str = "9999") -> float:
        out = 1.0
        for day, ratio in self.splits[s]:
            out *= ratio if after < day <= until else 1.0
        return out

    def ranked(self, i: int) -> tuple:
        """The stocks of that evening, best first, by each of the two rules."""
        from app.services.economy import grades, worth
        from app.services.monthly_list import MONTH, YEAR, blend, rank
        if i not in self._ranked:
            day = self.days[i]
            closes = {}
            for s in self.members(day):
                if s in self.close and self.open[s][i + 1] > 0:     # one can buy it in the morning
                    then = self.split(s, day)                       # prices as they were quoted that day
                    closes[s] = {self.days[k]: float(self.close[s][k]) * then for k in (i, i - MONTH, i - YEAR) if self.close[s][k] > 0}
            risen = rank(closes, self.days[:i + 1])
            known = {s: self.reading(s, day) for s, _ in risen}
            value = {s: worth(f, closes[s][day], {f["counted"]: 1.0}, {f["counted"]: self.split(s, f["counted"], day)})
                     for s, f in known.items() if f and f["shares"]}
            self._ranked[i] = [s for s, _ in risen], blend(risen, grades(known, value))
        return self._ranked[i]

    def follow(self, rule: int, nth: int, first: str, last: str) -> List[tuple]:
        """A list each month from `first` to `last`, chosen on its nth session.
        (month, change of the list after costs, of the index, stocks that are new)"""
        import numpy as np
        from app.services.monthly_list import COST, choose
        end = max(i for i, d in enumerate(self.days) if d[:7] <= last)
        month: Dict[str, List[int]] = {}
        for i, d in enumerate(self.days[:end + 1]):
            if d[:7] >= first:
                month.setdefault(d[:7], []).append(i)
        evenings = [v[nth] for v in month.values() if len(v) > nth and v[nth] < end - 1]
        out, before = [], []
        for i, following in zip(evenings, [*evenings[1:], None]):
            got = choose(self.ranked(i)[rule], self.sector, self.company, before)
            bought = np.array([self.open[s][i + 1] for s in got])
            if following is None:
                sold, index = np.array([self.last[s][end] for s in got]), self.index_close[end]
            else:                                                   # no open that morning: the last price
                sold = np.array([self.open[s][following + 1] if self.open[s][following + 1] > 0 else self.last[s][following] for s in got])
                index = self.index_open[following + 1]
            new = len(set(got) - set(before))
            trades = new * (2 if before else 1) / len(got)          # each new one replaces one that is sold
            out.append((self.days[i][:7], (sold / bought).mean() * (1 - COST * trades) - 1, index / self.index_open[i + 1] - 1, new))
            before = got
        return out


def _a_year(run: List[tuple]) -> tuple:
    """The list and the index, percent a year."""
    from math import prod
    years = len(run) / 12
    return tuple((prod(1 + x[k] for x in run) ** (1 / years) - 1) * 100 for k in (1, 2))


def _noise(run: List[tuple]) -> float:
    """One standard error of the lead over the index, in percent a year."""
    from statistics import stdev
    return stdev(x[1] - x[2] for x in run) / len(run) ** 0.5 * 1200


def _by_year(run: List[tuple]) -> Dict[str, float]:
    """How far ahead of the index the lists of each year were, in percent."""
    from math import prod
    return {y: (prod(1 + x[1] for x in run if x[0][:4] == y) - prod(1 + x[2] for x in run if x[0][:4] == y)) * 100
            for y in sorted({x[0][:4] for x in run})}


def report(past: Past) -> None:
    mean = lambda v: sum(v) / len(v)  # noqa: E731
    print("Members of the two indexes, those with a price, and those with current filings too:")
    for y in range(2019, 2027):
        i, day = next((i, d) for i, d in enumerate(past.days) if d[:4] == str(y))
        now = past.members(day)
        priced = [s for s in now if s in past.close and past.close[s][i] > 0]
        print(f"  {day}  {len(now)} members, {len(priced) / len(now):.0%}, {sum(past.reading(s, day) is not None for s in priced) / len(now):.0%}")
    for title, first, last in PERIODS:
        print(f"\n{title}. Against the S&P 500, after costs:")
        for rule, name in enumerate(RULES):
            runs = [past.follow(rule, nth, first, last) for nth in range(DAYS)]
            ahead = [a - b for a, b in map(_a_year, runs)]
            years = [_by_year(r) for r in runs]
            every = {y: mean([x[y] for x in years]) for y in years[0] if y >= "2019"}
            new = mean([mean([x[3] for x in r[1:]]) for r in runs])
            print(f"  {name}, {new:.1f} new stocks a month")
            print(f"    average of {DAYS} days   {mean(ahead):+5.1f}% a year, give or take {mean([_noise(r) for r in runs]):.0f}"
                  f" ({min(ahead):+.1f} to {max(ahead):+.1f}, ahead on {sum(x > 0 for x in ahead)} of them)   "
                  + "  ".join(f"{y} {v:+.1f}" for y, v in every.items()))
            print(f"    first session only   {ahead[0]:+5.1f}% a year ({_a_year(runs[0])[0]:.1f}% and {_a_year(runs[0])[1]:.1f}%)   "
                  + "  ".join(f"{y} {v:+.1f}" for y, v in years[0].items() if y >= "2019"))


def main() -> None:
    ask = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ask.add_argument("what", choices=("fetch", "run"))
    ask.add_argument("folder", type=Path, help="for the data, outside the repository")
    ask.add_argument("--with-gamestop", action="store_true", help="GameStop is a stock like any other")
    a = ask.parse_args()
    folder = a.folder.resolve()
    if BACKEND.parent in (folder, *folder.parents):
        ask.error("the data belongs to others: keep it outside the repository")
    if a.what == "fetch":
        fetch_members(folder)
        symbols = sorted({s for path in (folder / "members").glob("?00_*.json") for s in json.loads(path.read_text())})
        fetch_prices(folder, ["SPY", *symbols])
        fetch_filings(folder, symbols)
        read_filings(folder)
    else:
        report(Past(folder, without=() if a.with_gamestop else ("GME",)))


if __name__ == "__main__":
    main()
