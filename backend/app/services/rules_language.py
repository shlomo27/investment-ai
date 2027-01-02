"""The language in which the AI models write a way of choosing stocks.

Every word of it has one meaning, so that what they write can be run on past
years as it stands. Here it is only read and checked: the trial itself is done
outside of the system (see advice.py). Nothing that customers see uses this.

  FIGURES, STATES, MARKET, OWN   the names that may be used, and what each is
  PARTS                          what a way consists of
  tree                           reads one expression, or says what is wrong in it
  value                          what it comes to, on numbers or on arrays of them
  check                          a whole way
  ways                           those in an answer of a model, or what is wrong
"""
import ast
import json
import re
from typing import Any, Callable, Dict, List, Set, Tuple

#: Places from 0 to 1 among the companies of the same index on that evening: 1 has the most of it.
FIGURES: Dict[str, str] = {
    "grade": "THE GRADE: the average of its places by cash_profit, cash_price and fewer new shares; banks, insurers and property companies among themselves by profit_equity and profit_price",
    "today": "the average of its places by THE GRADE and by growth_low: what the list chooses by today",
    "cash_profit": "cash operating profit of four quarters, before research, to total assets (missing for banks, insurers, property)",
    "profit_assets": "net profit of four quarters to total assets",
    "profit_equity": "net profit of four quarters to equity",
    "gross_profit": "gross profit of four quarters to total assets (half do not report it)",
    "net_margin": "net profit to sales",
    "sales_assets": "sales of four quarters to total assets (missing for banks, insurers, property)",
    "paper_profit": "profit that did not come in as cash: net profit less cash from operations, to total assets",
    "growth": "growth of sales, the last quarter against the same quarter a year before",
    "growth_before": "the same as it stood a year ago",
    "growth_low": "the lower of its places by growth and by growth_before: steady growth",
    "profit_up": "change of net profit to assets within a year",
    "cash_profit_up": "change of cash_profit within a year",
    "margin_up": "change of net margin within a year",
    "asset_growth": "growth of total assets within a year",
    "research": "research spending of four quarters to market value (none reported counts as 0)",
    "profit_price": "net profit to market value: 1 is the cheapest",
    "cash_price": "free cash flow to market value: 1 is the cheapest",
    "operating_price": "operating profit before depreciation to market value plus net debt: 1 is the cheapest",
    "sales_price": "sales to market value: 1 is the cheapest",
    "book_price": "equity to market value: 1 is the cheapest",
    "payout": "dividends and shares bought back within a year, to market value",
    "dividend": "dividends of four quarters to market value",
    "share_growth": "change of the number of shares within a year: 1 issued the most, 0 bought back the most",
    "debt": "net debt to operating profit before depreciation: 1 owes the most (missing for banks, insurers, property, and where there is no such profit)",
    "rise_12": "change of the price from 252 to 21 sessions ago",
    "rise_6": "change of the price from 126 to 21 sessions ago",
    "rise_1": "change over the last 21 sessions",
    "rise_week": "change over the last 5 sessions",
    "near_high": "close to the highest close of 252 sessions: 1 is nearest to its high",
    "above_200": "close to its average of 200 sessions: 1 is the farthest above it",
    "swing": "standard deviation of the daily changes of 252 sessions: 1 swings the most",
    "own_swing": "the same of 60 sessions, after the average change of its index that day was taken off",
    "beta": "how much it moves with its index, 252 sessions",
    "sector_rise": "average rise_12 of the companies of its sector",
    "rise_in_sector": "its place by rise_12 among the companies of its sector",
    "size": "market value",
    "results_received": "its change less that of the S&P 500 from the evening before its last quarterly results to the evening after them (missing when they are older than 70 sessions)",
}
#: Not places. As they are.
STATES: Dict[str, str] = {
    "good_quarters": "of the last 8 quarters the share, 0 to 1, in which cash from operations was more than investment (banks, insurers, property: in which there was a profit)",
    "new_shares": "change of the number of shares in the last quarterly filing against the one before: 0.05 is 5% more",
    "grade_up": "its grade now less its grade 126 sessions ago, -1 to 1",
    "results_age": "sessions since its last quarterly results",
    "quiet_fall": "1 when it fell 7% or more on one of the last 5 sessions without an 8-K that day or the session before, else 0",
    "notice_week": "1 when it filed an 8-K in the last 7 days, else 0",
    "rsi": "RSI of 14 sessions, 0 to 100",
    "trend": "its close against its average of 200 sessions: 0.05 is 5% above it",
    "year_change": "change of its price in the last 252 sessions: 0.1 is 10%",
    "under_high": "how far it is under its highest close of 252 sessions: 0.1 is 10%",
    "over_support": "how far it is above its lowest close of 60 sessions: 0 is on it",
    "under_resistance": "how far it is under its highest close of 60 sessions: 0 is a new high of 60 sessions",
    "money": "1 for banks, insurers and property companies, else 0",
    "medium": "1 for a company of the S&P MidCap 400, 0 for one of the S&P 500",
    "place": "its place, 0 to 1, by the score of this way among the companies of its index on that evening",
}
#: The same for every company.
MARKET: Dict[str, str] = {
    "market_trend": "the S&P 500 against its average of 200 sessions: 0.05 is 5% above it",
    "market_year": "change of the S&P 500 in 252 sessions, with dividends: 0.1 is 10%",
    "market_fall": "how far the S&P 500 is under its highest close so far: 0.1 is 10%",
    "vix": "the VIX",
    "breadth": "share of the 900, 0 to 1, that are above their own average of 200 sessions",
    "rate": "yield of the three-month Treasury bill in percent",
    "rate_up": "its change in 252 sessions, in percentage points",
    "curve": "yield of the ten-year Treasury note less that of the three-month bill, in percentage points",
}
#: Of a stock that is held. Only in "sell".
OWN: Dict[str, str] = {
    "months_held": "months since it was bought",
    "gain": "its change since it was bought, with dividends: -0.2 is a loss of 20%",
    "under_top": "how far it is under its highest close since it was bought: 0.15 is 15%",
}
FUNCTIONS = {"min": "the lowest of those that are known", "max": "the highest of those that are known", "mean": "the average of those that are known",
             "abs": "without its sign", "known": "true when it is not missing", "where": "where(condition, a, b): a when the condition is true, else b"}
#: name → (the kind, what it may use, the default)
PARTS: Dict[str, Tuple[str, Any, Any]] = {
    "score": ("number", {**FIGURES, **{k: v for k, v in STATES.items() if k != "place"}, **MARKET}, None),
    "may_buy": ("condition", {**FIGURES, **STATES, **MARKET}, None),
    "sell": ("condition", {**FIGURES, **STATES, **MARKET, **OWN}, None),
    "weight": ("number", {**FIGURES, **STATES, **MARKET}, "1"),
    "invested": ("number", MARKET, "1"),
    "stocks": ("whole", (10, 20), 20),
    "sector_max": ("whole", (1, 20), 4),
    "medium_max": ("whole", (0, 20), 20),
    "every": ("one of", (1, 3, 6, 12), 1),
    "even": ("one of", (0, 1, 3, 6, 12), 6),
    "empty": ("one of", ("spread", "cash"), "spread"),
}
#: The more a way is made of, the less of it lasts.
MOST_IN_SCORE, MOST_IN_ALL, LONGEST = 8, 14, 600


class Wrong(Exception):
    """What is wrong, in words that its author can use."""


def tree(text: Any, names: Dict[str, str], kind: str = "number") -> ast.expr:
    """Reads an expression. Nothing but arithmetic, comparisons, and/or/not and
    the functions above, on the names given."""
    if isinstance(text, bool) or not isinstance(text, (str, int, float)):
        raise Wrong("an expression must be written as text")
    text = str(text).strip()
    if not text or len(text) > LONGEST:
        raise Wrong(f"an expression must have 1 to {LONGEST} characters")
    try:
        top = ast.parse(text, mode="eval").body
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        raise Wrong(f"this cannot be read: {text[:120]}") from None

    def look(x: ast.expr) -> str:
        if isinstance(x, ast.Constant) and isinstance(x.value, (int, float)) and not isinstance(x.value, bool):
            return "number"
        if isinstance(x, ast.Name):
            if x.id not in names:
                raise Wrong(f'"{x.id}" is not known here')
            return "number"
        if isinstance(x, ast.BinOp) and isinstance(x.op, (ast.Add, ast.Sub, ast.Mult, ast.Div)):
            look(x.left), look(x.right)
            return "number"
        if isinstance(x, ast.UnaryOp) and isinstance(x.op, (ast.USub, ast.UAdd)):
            look(x.operand)
            return "number"
        if isinstance(x, ast.UnaryOp) and isinstance(x.op, ast.Not):
            must(x.operand)
            return "condition"
        if isinstance(x, ast.BoolOp):
            for y in x.values:
                must(y)
            return "condition"
        if isinstance(x, ast.Compare):
            if not all(isinstance(o, (ast.Lt, ast.LtE, ast.Gt, ast.GtE, ast.Eq)) for o in x.ops):
                raise Wrong("only < <= > >= == may compare")
            for y in (x.left, *x.comparators):
                look(y)
            return "condition"
        if isinstance(x, ast.Call) and isinstance(x.func, ast.Name) and x.func.id in FUNCTIONS and not x.keywords:
            n, f = len(x.args), x.func.id
            if f == "where":
                if n != 3:
                    raise Wrong("where() takes a condition and two numbers")
                must(x.args[0])
                look(x.args[1]), look(x.args[2])
                return "number"
            if (f in ("abs", "known") and n != 1) or n < 1:
                raise Wrong(f"{f}() has the wrong number of parts")
            for y in x.args:
                look(y)
            return "condition" if f == "known" else "number"
        raise Wrong(f"not allowed: {ast.unparse(x)[:80]}")

    def must(x: ast.expr) -> None:
        if look(x) != "condition":
            raise Wrong(f"not a condition: {ast.unparse(x)[:80]}")
    found = look(top)
    if kind == "condition" and found != "condition":
        raise Wrong("it must be a condition, true or false")
    return top


def names_in(x: ast.expr) -> Set[str]:
    return {y.id for y in ast.walk(x) if isinstance(y, ast.Name)} - set(FUNCTIONS)


def value(x: ast.expr, of: Callable[[str], Any]):
    """What an expression comes to. `of` gives a number or an array for a name,
    NaN where it is missing. Arithmetic on what is missing is missing, and a
    comparison with it is not true."""
    import numpy as np
    go = lambda y: value(y, of)
    num = lambda y: np.asarray(go(y), dtype=float)
    with np.errstate(all="ignore"):
        if isinstance(x, ast.Constant):
            return np.asarray(float(x.value))
        if isinstance(x, ast.Name):
            return np.asarray(of(x.id), dtype=float)
        if isinstance(x, ast.BinOp):
            a, b = num(x.left), num(x.right)
            if isinstance(x.op, ast.Add):
                return a + b
            if isinstance(x.op, ast.Sub):
                return a - b
            if isinstance(x.op, ast.Mult):
                return a * b
            return np.where(b != 0, a / np.where(b != 0, b, 1.0), np.nan)
        if isinstance(x, ast.UnaryOp):
            return ~np.asarray(go(x.operand), dtype=bool) if isinstance(x.op, ast.Not) else -num(x.operand) if isinstance(x.op, ast.USub) else num(x.operand)
        if isinstance(x, ast.BoolOp):
            parts = [np.asarray(go(y), dtype=bool) for y in x.values]
            out = parts[0]
            for y in parts[1:]:
                out = out & y if isinstance(x.op, ast.And) else out | y
            return out
        if isinstance(x, ast.Compare):
            left, out = num(x.left), np.asarray(True)
            for o, y in zip(x.ops, x.comparators):
                right = num(y)
                out = out & (left < right if isinstance(o, ast.Lt) else left <= right if isinstance(o, ast.LtE) else left > right if isinstance(o, ast.Gt) else left >= right if isinstance(o, ast.GtE) else left == right)
                left = right
            return out
        f = x.func.id
        if f == "known":
            return np.isfinite(num(x.args[0]))
        if f == "abs":
            return np.abs(num(x.args[0]))
        if f == "where":
            return np.where(np.asarray(go(x.args[0]), dtype=bool), num(x.args[1]), num(x.args[2]))
        parts = np.array(np.broadcast_arrays(*(num(y) for y in x.args)), dtype=float)
        there = np.isfinite(parts)
        if f == "mean":
            return np.where(there.any(0), np.where(there, parts, 0).sum(0) / np.maximum(there.sum(0), 1), np.nan)
        if f == "min":
            return np.where(there.any(0), np.where(there, parts, np.inf).min(0), np.nan)
        return np.where(there.any(0), np.where(there, parts, -np.inf).max(0), np.nan)


def check(way: Any) -> Dict[str, Any]:
    """A whole way, with the defaults filled in. Raises Wrong."""
    if not isinstance(way, dict):
        raise Wrong("a way must be a JSON object")
    name = str(way.get("name") or "").strip()[:80]
    if not name:
        raise Wrong("it has no name")
    strange = set(way) - set(PARTS) - {"name", "why"}
    if strange:
        raise Wrong(f"{name}: no such part: {', '.join(sorted(map(str, strange)))[:120]}")
    if way.get("every") == 12 and "even" not in way:
        way = {**way, "even": 12}
    out: Dict[str, Any] = {"name": name, "why": str(way.get("why") or "").strip()[:600]}
    used: Set[str] = set()
    for part, (kind, may, default) in PARTS.items():
        x = way.get(part, default)
        if x is None:
            raise Wrong(f'{name}: "{part}" is missing')
        if kind in ("number", "condition"):
            try:
                t = tree(x, may, kind)
            except Wrong as exc:
                raise Wrong(f'{name}: "{part}": {exc}') from None
            mine = names_in(t)
            if part == "score":
                if not mine & {*FIGURES, *STATES}:
                    raise Wrong(f"{name}: the score does not look at the company")
                if len(mine) > MOST_IN_SCORE:
                    raise Wrong(f"{name}: the score is made of {len(mine)} names, and {MOST_IN_SCORE} is the most")
            used |= mine
            out[part] = str(x).strip()
        elif kind == "whole":
            if isinstance(x, bool) or not isinstance(x, (int, float)) or x != int(x) or not may[0] <= x <= may[1]:
                raise Wrong(f'{name}: "{part}" must be a whole number from {may[0]} to {may[1]}')
            out[part] = int(x)
        else:
            if isinstance(x, bool) or x not in may:
                raise Wrong(f'{name}: "{part}" must be one of {", ".join(map(str, may))}')
            out[part] = x
    if len(used) > MOST_IN_ALL:
        raise Wrong(f"{name}: it is made of {len(used)} names, and {MOST_IN_ALL} is the most")
    if out["even"] and out["even"] % out["every"]:
        raise Wrong(f'{name}: "even" must be a multiple of "every", or 0')
    return out


_JSON = re.compile(r"```(?:json)?\s*(\{.*?\}|\[.*?\])\s*```", re.S)


def ways(said: str, least: int = 1, most: int = 3) -> List[Dict[str, Any]]:
    """The ways in an answer: {"ways": [...]} in its last block of JSON."""
    found = None
    for m in reversed(_JSON.findall(said) or [said[said.find("{"):said.rfind("}") + 1]]):
        try:
            found = json.loads(m)
            break
        except ValueError:
            continue
    got = found.get("ways") if isinstance(found, dict) else found
    if not isinstance(got, list):
        raise Wrong('there is no readable JSON of the form {"ways": [...]}')
    if not least <= len(got) <= most:
        raise Wrong(f"there must be {least} to {most} ways, and there are {len(got)}")
    return [check(x) for x in got]
