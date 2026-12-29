"""Explains a company to the person who follows its stock.

It says what the company has going for it, what could hurt it and what to look
at next, in plain words. It does not say whether to buy: over eight years no
way of choosing stocks that was tested here beat the index.

Models write convincing figures and events that are in no source. So every
point has to name the lines of the data it rests on. A point whose lines are
not there, or whose numbers are not in those lines, is left out before anyone
reads it. Then a second, small model compares every sentence with the data:
"growth is speeding up" holds no wrong number, and was wrong. Length and
analysts' words are checked too.

It is written in English and then said again in the reader's language by the
same model. A word-for-word translation was correct and nobody talks like that.
"""
from __future__ import annotations

import asyncio
import json
import re
import unicodedata
from datetime import date
from typing import Any, Dict, List, Optional, Tuple

import structlog

from app.core.config import settings

logger = structlog.get_logger(__name__)

#: Compares every sentence with the data. Cheap, and not the one that wrote.
CHECKER = "claude-haiku-4-5-20251001"

SYSTEM_PROMPT = """You explain a company to someone who follows its stock and does not work in finance. Write the way you would tell a friend: short, concrete, calm.

NEVER
- Say whether to buy, hold or sell, or where the price is going. The reader decides.
- Add anything that is not in the data, not even without a number. "Historically its biggest quarter" is memory, and memory is not allowed.
- Calculate. Use the figures as they are given. You may round them.
- Speak like an analyst: no EBITDA, margins, multiples, valuation, momentum, headwinds, guidance, free cash flow. Say what it means: "the cash left after paying for everything".

ALWAYS
- One idea in a sentence, and one or two numbers at most. The data says in words whether growth is faster or slower than before: keep to that.
- Say why it matters to someone who owns the stock.
- Say something new in every point. The price and the analysts' target belong only in "price".
- Make every warning sign marked FOUND one of the risks.
- Give the good and the bad the same care, and exaggerate neither."""

FORMAT = """
Respond ONLY with valid JSON. An example of the tone and the length, about an invented company:
{
  "business": "It sells sports shoes, mostly in its own shops in the US.",
  "summary": "Sales are growing again after a weak year. The main worry is debt: it owes far more than it holds in cash.",
  "strengths": [{"text": "Sales grew 9% in the latest quarter, faster than in the quarters before, so more people are buying again.",
                 "sources": ["Latest quarter (to 2026-08-31): $1.2 billion, 9.1% more than a year before."]}],
  "risks": [{"text": "It owes $3 billion and holds only $0.4 billion in cash, so a bad year would hurt it quickly.",
             "sources": ["It owes $3.0 billion and holds $0.4 billion in cash and short-term investments."]}],
  "watch": [{"text": "The next results will show whether the growth holds after the summer.", "date": "2026-12-10", "sources": ["Next results: 2026-12-10"]}],
  "price": "You pay 14 dollars for each dollar it earns in a year, less than for the usual shop chain. The analysts' average target is 8% above the price."
}
business: under 18 words, or null if the data does not say. summary: two sentences, under 32 words. Two or three strengths and two or three risks, each one sentence under 24 words. watch: one or two, each one sentence under 24 words, without the date in the text. price: under 34 words, or null.
sources: the lines of the data the point rests on, copied word for word."""

#: Most words of each part. A little more is let through.
LIMITS = {"business": 18, "summary": 32, "point": 24, "price": 34}

#: What the computed warning signs mean, for the model and for the reader.
WARNINGS = {
    "Market cap below $500M": "a very small company",
    "Revenue down year on year 3 quarters running": "sales fell in each of the last three quarters",
    "Three-year average free cash flow negative": "over three years it spent more cash than it brought in",
    "Dividends above free cash flow": "it pays out more in dividends than the cash it brings in",
    "Net debt above 4.5x EBITDA": "its debt is large next to what it earns",
    "Analyst consensus is to sell": "most analysts recommend selling",
}
#: A warning sign the answer passes over is added in these words.
_SIGN_WORDS = {
    "Market cap below $500M": r"\bsmall", "Revenue down year on year 3 quarters running": r"\b(sales|revenue)",
    "Three-year average free cash flow negative": r"\bcash", "Dividends above free cash flow": r"\bdividend",
    "Net debt above 4.5x EBITDA": r"\b(debt|owes)", "Analyst consensus is to sell": r"\banalyst",
}

_NUMBER = re.compile(r"(?<![\w.])[-+]?(\$?)(\d[\d,]*(?:\.\d+)?)(?:\s*(%|percent\b|trillion\b|billion\b|million\b|thousand\b|dollars?\b|[TBMK]\b))?", re.I)
_UNITS = {"trillion": 1e12, "t": 1e12, "billion": 1e9, "b": 1e9, "million": 1e6, "m": 1e6, "thousand": 1e3, "k": 1e3}
_SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[A-Z\"'$(])")
_ADVICE = re.compile(r"\b(you should|investors should|we recommend|i recommend|worth buying|worth selling|(good|right|great) time to|"
                     r"(?<!you )(?<!who )(buy|sell|hold) (it|now|the stock|the shares)|is an? (strong |clear )?(buy|sell|hold)\b|"
                     r"will (rise|fall|climb|drop|double)|attractive entry|buying opportunity)", re.I)
_JARGON = re.compile(r"\b(EBITDA|accruals?|TTM|YoY|basis points|top[- ]line|bottom[- ]line|momentum|multiples?|valuations?|net debt|free cash flow|"
                     r"(profit|operating|gross|net) margins?|tailwinds?|headwinds?|guidance|capex|52-week)\b", re.I)


# ── what it may use ──────────────────────────────────────────────────────────

def _usd(v: float) -> str:
    a = abs(v)
    return f"${a / 1e12:,.2f} trillion" if a >= 1e12 else f"${a / 1e9:,.1f} billion" if a >= 1e9 else f"${a / 1e6:,.0f} million"


def _more(pct: float) -> str:
    if pct >= 100:
        return f"{1 + pct / 100:.1f} times as much as"
    return "about the same as" if abs(pct) < 0.05 else f"{abs(pct):.1f}% {'more' if pct > 0 else 'less'} than"


def _pace(now: float, then: float, when: str) -> str:
    """The latest change in sales beside an earlier one, in words."""
    if abs(now - then) < max(1.0, 0.1 * max(abs(now), abs(then))):
        return f"Sales {'grow' if now >= 0 else 'fall'} at about the same pace as in {when} ({then:+.1f}%)."
    if now >= 0 and then >= 0:
        return f"Sales grow {'faster' if now > then else 'more slowly'} than in {when}, when they grew {then:.1f}%."
    if now < 0 and then < 0:
        return f"Sales fall {'faster' if now < then else 'more slowly'} than in {when}, when they fell {-then:.1f}%."
    return f"Sales grow again. In {when} they fell {-then:.1f}%." if now >= 0 else f"Sales fall now. In {when} they still grew {then:.1f}%."


def _sales_trend(quarters: List[Dict[str, Any]]) -> List[str]:
    """Where sales are heading, worked out here. Given the row of figures, the
    model wrote that growth was speeding up when it had just slowed from 16%
    to 12%."""
    row: List[float] = []  # without a gap, the newest first
    for i in range(len(quarters) - 1, -1, -1):
        change = quarters[i].get("revenue_yoy_pct")
        if change is None or (row and not 80 <= (date.fromisoformat(quarters[i + 1]["end"]) - date.fromisoformat(quarters[i]["end"])).days <= 104):
            break
        row.append(change)
    if len(row) < 2:
        return []

    def in_a_row(holds) -> int:
        return next((i for i in range(1, len(row)) if not holds(row[i - 1], row[i])), len(row)) - 1

    up, down = in_a_row(lambda a, b: a > b), in_a_row(lambda a, b: a < b)
    little = max(1.0, 0.1 * abs(row[0]))
    if up >= 3 and row[up] >= 0 and row[0] - row[up] >= little:
        out = [f"Growth has sped up {up} quarters in a row, from {row[up]:.1f}% to {row[0]:.1f}%."]
    elif down >= 2 and row[0] >= 0 and row[down] - row[0] >= little:
        out = [f"Growth has slowed down {down} quarters in a row, from {row[down]:.1f}% to {row[0]:.1f}%."]
    else:
        out = [_pace(row[0], row[1], "the quarter before")]
    if len(row) >= 5:
        out.append(_pace(row[0], row[4], "the same quarter a year ago"))
    same = in_a_row(lambda a, b: (a >= 0) == (b >= 0)) + 1
    if same >= 3:
        out.append(f"Sales {'grew' if row[0] >= 0 else 'fell'} in each of the last {same} quarters.")
    return out


def evidence(data: Dict[str, Any], about: Dict[str, Any]) -> str:
    """Everything the model may use, one fact a line, in words a reader knows.
    What the share price did is left out: it is shown beside the text, and as
    a strength or a risk it says nothing about the company."""
    from app.agents.evidence import is_financial, lasting_share
    from app.services.news.news_scanner import is_news
    f, usual = data.get("company_facts") or {}, data.get("peers") or {}
    price, target, cap = data.get("price"), data.get("analyst_target_price"), data.get("market_cap")
    money_house = is_financial(data)
    quarters = f.get("quarters") or []
    out = [f"{about.get('longName') or data['symbol']} ({data['symbol']}). Sector: {data.get('sector') or 'not known'}.",
           "", "WHAT THE COMPANY SAYS IT DOES", (about.get("longBusinessSummary") or "Not known.").strip()[:900]]

    out += ["", "SALES"]
    if quarters:
        q = quarters[-1]
        if q.get("revenue") and q.get("revenue_yoy_pct") is not None:
            out.append(f"Latest quarter (to {q['end']}): {_usd(q['revenue'])}, {_more(q['revenue_yoy_pct'])} a year before.")
        out += _sales_trend(quarters)
    if f.get("revenue_ttm"):
        out.append(f"Last four quarters together: {_usd(f['revenue_ttm'])}.")

    out += ["", "PROFIT"]
    earned = [x.get("net_income") for x in quarters]
    if len(earned) >= 8 and None not in earned[-8:]:
        now, before = sum(earned[-4:]), sum(earned[-8:-4])
        if now > 0 and before > 0:
            out.append(f"Last four quarters: a profit of {_usd(now)}, {_more((now / before - 1) * 100)} in the four before.")
        else:
            said = lambda v: f"a {'profit' if v >= 0 else 'loss'} of {_usd(v)}"  # noqa: E731
            out.append(f"Last four quarters: {said(now)}. The four before: {said(before)}.")
    if data.get("profit_margin") is not None:
        kept = data["profit_margin"] * 100
        # Both sides of a loss: told only that it lost 110 of each 100, a text
        # made it "spends 110", which is about half of what it spends.
        out.append(f"Of each $100 of sales it kept ${kept:.1f} as profit ({kept:.1f}%)." if kept >= 0
                   else f"For each $100 of sales its costs were ${100 - kept:.1f}, so it lost ${-kept:.1f} ({-kept:.1f}%).")
    beaten = [r["surprise_pct"] for r in (data.get("earnings_data") or {}).get("earnings_history") or [] if r.get("surprise_pct") is not None]
    if len(beaten) >= 2:
        out.append(f"It earned more than the analysts expected in {sum(b > 0 for b in beaten)} of the last {len(beaten)} quarters.")
        out.append(f"In the latest one it earned {_more(beaten[0])} they expected.")

    if not money_house and f:
        out += ["", "CASH AND DEBT"]
        if f.get("fcf_ttm") is not None:
            left = f["fcf_ttm"]
            years = ", ".join(f"{y['year_end'][:4]} {'-' if y['value'] < 0 else ''}{_usd(y['value'])}" for y in f.get("fcf_years") or [])
            # Against the last full year that is not these same four quarters.
            full = [y for y in f.get("fcf_years") or [] if quarters and (date.fromisoformat(quarters[-1]["end"]) - date.fromisoformat(y["year_end"][:10])).days > 45]
            beside = f", {_more((left / full[-1]['value'] - 1) * 100)} in fiscal {full[-1]['year_end'][:4]}" if full and left > 0 and full[-1]["value"] > 0 else ""
            out.append(f"Last four quarters: {_usd(left)} {'left after paying for everything, investment included' if left >= 0 else 'more went out than came in'}{beside}."
                       + (f" By fiscal year: {years}." if years else ""))
        if f.get("debt") is not None and f.get("cash") is not None:
            out.append(f"It owes {_usd(f['debt'])} and holds {_usd(f['cash'] + (f.get('short_term_investments') or 0))} in cash and short-term investments.")

    shares, paid = f.get("share_count_change_pct"), data.get("dividend_yield")
    if shares is not None or paid:
        out += ["", "FOR THE OWNERS"]
        if shares is not None:
            out.append(f"Number of shares: {_more(shares)} a year before." + (" It bought back its own shares, so each one left owns more of the company." if shares <= -1
                       else " It issued new shares, so each one owns less of the company." if shares >= 2 else ""))
        if paid:
            out.append(f"It pays its owners {paid * 100:.1f}% of the price a year in dividends.")

    out += ["", "PRICE", f"The price: ${price:,.2f} a share."]
    ffo = (f.get("net_income_ttm") or 0) + (f.get("depreciation_ttm") or 0)
    if str(f.get("sic")) == "6798" and cap and ffo > 0:
        out.append(f"You pay {cap / ffo:.1f} dollars for each dollar it takes in a year before writing down its buildings, the usual measure for a property company"
                   + (f". Other property companies: {usual['ffo']:.1f}." if usual.get("ffo") and usual.get("group") != "all" else "."))
    elif data.get("pe_ratio") and data["pe_ratio"] > 0:
        out.append(f"You pay {data['pe_ratio']:.1f} dollars for each dollar it earned in the last year."
                   + (f" The usual company of its kind ({usual['group']}): {usual['pe']:.1f}." if usual.get("pe") and usual.get("group") != "all" else ""))
        keep = lasting_share(data)["earnings"]
        if 0 < keep < 1:
            out.append(f"Its profit jumped in the last year. Against the average of two years you pay {data['pe_ratio'] / keep:.1f}.")
    elif (f.get("net_income_ttm") or 0) < 0:
        out.append("It lost money in the last year, so the price cannot be set against its profit.")
    if target and price:
        n = about.get("numberOfAnalystOpinions")
        out.append(f"The analysts' average target{f' ({int(n)} analysts)' if n else ''}: ${target:,.2f}, {abs(target / price - 1) * 100:.0f}% {'above' if target > price else 'below'} the price.")

    signs = [f"FOUND: {WARNINGS.get(r['rule'], r['rule'])}." for r in data.get("rules") or [] if r["status"] == "VIOLATED"]
    out += ["", "WARNING SIGNS, computed from its filings", *(signs or ["None found."])]
    heads = [n for n in data.get("news_items") or [] if is_news(n["title"], n.get("source"), data["symbol"], about.get("longName"))]
    out += ["", "HEADLINES OF THE LAST WEEK", *([f"{(n.get('published_at') or '')[:10] or 'undated'}: {n['title']}" for n in heads[:12]] or ["None."])]
    out += ["", "COMING DATES", f"Next results: {(data.get('earnings_data') or {}).get('earnings_date') or 'not known'}"]
    return "\n".join(out) + "\n"


# ── checking what it wrote ───────────────────────────────────────────────────

def _values(text: str) -> List[Tuple[str, float, float]]:
    """Each number in a text without its sign: percent, money or plain, its
    size, and how far rounding to the digits shown may take it."""
    out = []
    for dollar, digits, unit in _NUMBER.findall(text):
        digits, unit = digits.rstrip(",").replace(",", ""), unit.lower()
        size = _UNITS.get(unit, 1.0)
        kind = "%" if unit in ("%", "percent") else "$" if dollar or unit else ""
        decimals = len(digits.split(".")[1]) if "." in digits else 0
        out.append((kind, float(digits) * size, 0.5 * 10 ** -decimals * size))
    return out


def unsupported(text: str, source: List[Tuple[str, float, float]]) -> List[str]:
    """Numbers in a sentence that nothing supplied rounds to, percent against
    percent and money against money. Counting words ("3 months", "2 years")
    and years are not figures."""
    out = []
    for kind, value, slack in _values(text):
        if kind == "" and slack == 0.5 and (value <= 12 or 2015 <= value <= 2035):
            continue
        # "28 cents of each dollar" and "14 dollars for each dollar" are not
        # sums of money: a small dollar figure may match a plain one.
        if not any(abs(value - v) <= slack * (1 + 1e-9) for k, v, _ in source if kind in ("", k) or (kind == "$" and value < 1000 and k in ("", "%"))):
            out.append(f"{'$' if kind == '$' else ''}{value:,g}{'%' if kind == '%' else ''}")
    return out


def _words(text: str) -> List[str]:
    return re.findall(r"[a-z0-9]+(?:\.[0-9]+)?", text.lower())


def _lines_named(sources: Any, supplied: str) -> str:
    """Those lines of the data that a point says it rests on."""
    named = []
    lines = [x for x in supplied.split("\n") if len(_words(x)) >= 2]
    for s in sources if isinstance(sources, list) else [sources]:
        for part in str(s or "").split("\n"):
            w = _words(part)
            if len(w) < 2:
                continue
            best = max(lines, key=lambda x: sum(t in _words(x) for t in w))
            if sum(t in _words(best) for t in w) >= 0.8 * len(w):
                named.append(best)
    return "\n".join(named)


def _short(text: str, limit: int) -> str:
    """Whole sentences up to the limit, at least one."""
    kept: List[str] = []
    for s in _SENTENCE.split(text):
        if kept and len(" ".join([*kept, s]).split()) > limit * 1.25:
            break
        kept.append(s)
    return " ".join(kept)


_FASTER = re.compile(r"\b(accelerat\w+|speed(s|ing)? up|sped up|gaining (pace|speed)|faster and faster)\b", re.I)
_SLOWER = re.compile(r"\b(slow(s|ed|ing)?( down)?|decelerat\w+|losing (pace|speed))\b", re.I)
_NOT = re.compile(r"\b(no longer|not|never|stopped|whether|if)\b|n't\b", re.I)


def turned_around(sentence: str, supplied: str) -> bool:
    """Whether it says that growth speeds up when the latest quarter shows
    otherwise, or the reverse. The one mistake a second reader let through."""
    if not re.search(r"\b(sales|revenue|growth)\b", sentence, re.I) or _NOT.search(sentence):
        return False
    up = "Growth has sped up" in supplied or "Sales grow faster than in the quarter before" in supplied
    down = "Growth has slowed down" in supplied or "Sales grow more slowly than in the quarter before" in supplied
    level = "at about the same pace as in the quarter before" in supplied
    return bool(_FASTER.search(sentence) and (down or level)) or bool(_SLOWER.search(sentence) and up)


_SPENDS = re.compile(r"\b(spen(d|ds|t|ding)|costs?|pays?( out)?|goes out|going out)\b", re.I)
_LOSES = re.compile(r"\b(los(e|es|ing|s|ses)|lost)\b", re.I)


def loss_as_cost(sentence: str, supplied: str) -> bool:
    """Whether it gives what the company loses as what it spends: "it spends
    $110 for each $100 of sales" about one that spends 210 and loses 110."""
    m = re.search(r"For each \$100 of sales its costs were \$([\d.]+), so it lost \$([\d.]+)", supplied)
    if not m or not _SPENDS.search(sentence) or _LOSES.search(sentence):
        return False
    near = lambda x: any(kind != "%" and abs(v - float(x)) <= max(slack, 1) for kind, v, slack in _values(sentence))  # noqa: E731
    return near(m[2]) and not near(m[1])


def checked(answer: Dict[str, Any], supplied: str) -> Tuple[Dict[str, Any], List[str], List[str]]:
    """The answer without what the data does not support; what was removed; and
    what should be said better: too long, or an analyst's word."""
    whole = _values(supplied)
    removed: List[str] = []
    better: List[str] = []

    def clean(text: Any, limit: int, source: List[Tuple[str, float, float]]) -> str:
        kept = []
        for s in _SENTENCE.split(str(text or "").strip()):
            if not s or s.lower() in ("null", "none"):
                continue
            wrong = unsupported(s, source)
            why = ("not in the lines named: " + ", ".join(wrong) if wrong else "advice" if _ADVICE.search(s)
                   else "the data says the opposite about growth" if turned_around(s, supplied)
                   else "that is what it loses, not what it spends" if loss_as_cost(s, supplied) else None)
            if why:
                removed.append(f"{s} [{why}]")
            else:
                kept.append(s)
        out = " ".join(kept)
        if len(out.split()) > limit * 1.25:
            better.append(f"{out} [{len(out.split())} words, at most {limit}]")
        for w in {m.group(0) for m in _JARGON.finditer(out)}:
            better.append(f"{out} [an analyst's word: {w}]")
        return _short(out, limit)

    def points(name: str, most: int) -> List[Dict[str, Any]]:
        out = []
        for x in (answer.get(name) or [])[:most]:
            x = x if isinstance(x, dict) else {"text": x}
            lines = _lines_named(x.get("sources"), supplied)
            if not lines:
                if x.get("text"):
                    removed.append(f"{x['text']} [no such line in the data]")
                continue
            text = clean(x.get("text"), LIMITS["point"], _values(lines))
            if text:
                day = str(x.get("date") or "")[:10]
                out.append({"text": text, "date": day if re.fullmatch(r"\d{4}-\d{2}-\d{2}", day) and day in supplied else None})
        return out

    return ({"business": clean(answer.get("business"), LIMITS["business"], whole) or None,
             "summary": clean(answer.get("summary"), LIMITS["summary"], whole),
             "strengths": [x["text"] for x in points("strengths", 3)], "risks": [x["text"] for x in points("risks", 3)],
             "watch": points("watch", 2), "price": clean(answer.get("price"), LIMITS["price"], whole) or None}, removed, better)


CHECK_PROMPT = """You compare sentences about a company with the data they were written from, and find those that are wrong.

THE DATA
{data}
THE SENTENCES
{sentences}

A sentence is wrong when it
- turns the data around: says that something speeds up, grows or improves where the data says that it slows down, falls or gets worse;
- states a fact, a cause or a connection that is nowhere in the data;
- makes more of a headline than the headline itself says.
A sentence is not wrong because it rounds a number, uses simpler words, leaves something out, or adds what such a fact usually means for an owner of the stock.

Respond ONLY with JSON: {{"wrong": [{{"n": the number of the sentence, "why": "at most 12 words"}}]}}. An empty list when none is wrong."""


def _numbered(text: Dict[str, Any]) -> List[Tuple[str, int, str]]:
    """Every sentence that has to follow from the data: (part, index, text)."""
    out = [(part, i, s) for part in ("business", "summary", "price") for i, s in enumerate(_SENTENCE.split(text.get(part) or "")) if s]
    out += [(part, i, s) for part in ("strengths", "risks") for i, s in enumerate(text[part])]
    return out + [("watch", i, w["text"]) for i, w in enumerate(text["watch"])]


def without(text: Dict[str, Any], wrong: List[Tuple[str, int]]) -> Dict[str, Any]:
    """The text without those sentences."""
    out = dict(text)
    for part in ("business", "summary", "price"):
        kept = " ".join(s for i, s in enumerate(_SENTENCE.split(text.get(part) or "")) if s and (part, i) not in wrong)
        out[part] = kept or (None if part != "summary" else "")
    for part in ("strengths", "risks", "watch"):
        out[part] = [x for i, x in enumerate(text[part]) if (part, i) not in wrong]
    return out


# ── saying it in another language ────────────────────────────────────────────

SAY_PROMPT = """You put a short explanation of a company into {language}, for someone who does not work in finance.

Say it the way a native speaker would tell a friend. Do not translate word for word: build each sentence anew so that it sounds natural in {language}. Keep the meaning exactly. Add nothing, leave nothing out, change no number.
- Money in words, as people say it: "$63.6 billion" becomes 63.6, then the words for billion and dollars.
- The company's everyday name, without "Inc." or "Corporation". Names of companies that people write in Latin letters stay so.
{more}
Respond ONLY with the same JSON: the same keys, the same number of items, every text in {language}."""

SAY_MORE = {
    "he": """- עברית פשוטה ויומיומית: מכירות, רווח, רבעון, דוח, חוב, מזומן. לא "הכנסות נטו", לא "המטרה הממוצעת".
- "The analysts' average target" הוא "יעד המחיר הממוצע של האנליסטים". "The next results" הוא "הדוח הבא". "Kept $28 of each $100 of sales as profit" הוא "מכל 100 דולר של מכירות נשארים לה 28 דולר רווח". "For each $100 of sales its costs were $210, so it lost $110" הוא "על כל 100 דולר של מכירות היו לה הוצאות של 210 דולר, כלומר היא הפסידה 110". "It bought back its own shares" הוא "היא קנתה בחזרה מניות של עצמה". "You pay 38 dollars for each dollar it earned" הוא "משלמים 38 דולר על כל דולר שהיא מרוויחה בשנה".
- לא לפתוח משפט במילה באותיות לועזיות: לכתוב "החברה" או להפוך את הסדר.""",
    "ar": "- Do not open a sentence with a word in Latin letters: write \"the company\" in Arabic, or turn the order around.",
}
#: Where 63,6 is sixty-three and six tenths.
_COMMA = {"de", "es", "fr", "it", "pt-BR"}
#: Large sums are counted in other units there, so numbers cannot be compared.
_OWN_UNITS = {"ko", "ja"}


def new_numbers(said: str, original: str, language: str) -> List[str]:
    """Numbers in the other language that the original does not have."""
    if language in _OWN_UNITS:
        return []
    text = "".join(str(unicodedata.digit(c)) if c.isdigit() and not c.isascii() else c for c in said).replace("٫", ".").replace("٬", ",")
    have = [float(d.rstrip(",").replace(",", "")) for _, d, _ in _NUMBER.findall(original)]
    out = []
    for d in re.findall(r"\d(?:[\d.,]*\d)?", text):
        # Read the local way, and the English way where a model kept it.
        ways = [d.translate(str.maketrans(",.", ".,")), d] if language in _COMMA else [d]
        read = [float(w.replace(",", "")) for w in ways if w.replace(",", "").count(".") <= 1]
        # In words in one language, in digits in the other: small counts pass.
        if not any(v <= 12 or any(abs(v - h) < 1e-9 for h in have) for v in read):
            out.append(d)
    return out


#: A loss, in each language.
_LOSS = {
    "he": r"הפסד|הפסיד|מפסיד|מאבד|איבד|אובד", "ar": r"خسر|خسار|فقد", "de": r"verl(ier|or|ust)", "es": r"p[eé]rd|pierd", "fr": r"perd|perte|déficit",
    "it": r"perd|persa|perso", "pt-BR": r"perd|prejuízo", "ko": r"손실|적자|잃|손해", "ja": r"損|赤字|失",
}


def losses_gone(said: Dict[str, Any], original: Dict[str, Any], language: str) -> List[str]:
    """What the original says is lost and the other language does not."""
    word = re.compile(_LOSS[language], re.I) if language in _LOSS else None
    if word is None:
        return []
    pairs = [(original.get(k), said.get(k)) for k in ("business", "summary", "price")]
    pairs += [p for k in ("strengths", "risks", "watch") for p in zip(original[k], said[k])]
    return [a for a, b in pairs if a and _LOSES.search(a) and not word.search(str(b or ""))]


class ExplainerAgent:
    def __init__(self):
        self._llm = None

    def _get_llm(self):
        if not settings.ANTHROPIC_API_KEY:
            return None
        if self._llm is None:
            from langchain_anthropic import ChatAnthropic
            self._llm = ChatAnthropic(model=settings.CLAUDE_MODEL, api_key=settings.ANTHROPIC_API_KEY, max_tokens=2500, temperature=0.0)
        return self._llm

    async def _ask(self, messages: list) -> Tuple[Any, Optional[dict], float]:
        """The reply, its JSON or None, and what it cost."""
        from app.workers.cost_guard import record_usage
        llm = self._get_llm()
        if llm is None:
            raise RuntimeError("ANTHROPIC_API_KEY not configured")
        reply = await asyncio.get_running_loop().run_in_executor(None, llm.invoke, messages)
        used = getattr(reply, "usage_metadata", None) or {}
        cost = await record_usage("explanations", settings.CLAUDE_MODEL, used.get("input_tokens", 0), used.get("output_tokens", 0))
        raw = reply.content if isinstance(reply.content, str) else "".join(p.get("text", "") for p in reply.content)
        try:
            answer = json.loads(raw[raw.index("{"):raw.rindex("}") + 1])
        except ValueError:
            answer = None
        return reply, answer if isinstance(answer, dict) else None, cost

    async def second_look(self, text: Dict[str, Any], supplied: str) -> Tuple[List[Tuple[str, int]], List[str], float]:
        """Which sentences do not follow from the data, in the words of a small
        model that did not write them. Nothing when it does not answer: the
        checks before it have passed."""
        import anthropic
        from app.workers.cost_guard import record_usage
        sentences = _numbered(text)
        prompt = CHECK_PROMPT.format(data=supplied, sentences="\n".join(f"{n}. {s}" for n, (_, _, s) in enumerate(sentences, 1)))
        cost = 0.0
        try:
            reply = await anthropic.AsyncAnthropic(api_key=settings.ANTHROPIC_API_KEY, timeout=60).messages.create(
                model=CHECKER, max_tokens=600, temperature=0, messages=[{"role": "user", "content": prompt}])
            cost = await record_usage("explanations", CHECKER, reply.usage.input_tokens, reply.usage.output_tokens)
            raw = "".join(b.text for b in reply.content if b.type == "text")
            said = json.loads(raw[raw.index("{"):raw.rindex("}") + 1]).get("wrong") or []
            found = {int(x["n"]): str(x.get("why") or "") for x in said}
        except (anthropic.APIError, ValueError, KeyError, TypeError, AttributeError) as exc:
            logger.warning("[explainer] no second look", error=str(exc)[:160])
            return [], [], cost
        hit = [(sentences[n - 1], why) for n, why in found.items() if 1 <= n <= len(sentences)]
        return [(part, i) for (part, i, _), _ in hit], [f"{s} [{why}]" for (_, _, s), why in hit], cost

    async def explain(self, data: Dict[str, Any], about: Dict[str, Any]) -> Dict[str, Any]:
        """{"text", "removed", "cost_usd"}. Raises when no usable answer came."""
        from langchain_core.messages import HumanMessage, SystemMessage
        supplied = evidence(data, about)
        first = [SystemMessage(content=SYSTEM_PROMPT), HumanMessage(content=f"THE DATA\n{supplied}\n{FORMAT}")]
        messages, cost, usable, problem = first, 0.0, None, ""
        for attempt in range(3):
            if attempt == 2 and usable:
                break
            reply, answer, paid = await self._ask(messages)
            cost += paid
            if answer is None:
                problem = "The answer was not valid JSON."
            else:
                text, removed, better = checked(answer, supplied)
                if text["summary"] and text["strengths"] and text["risks"]:
                    wrong, why, paid = await self.second_look(text, supplied)
                    cost += paid
                    text, removed = without(text, wrong), [*removed, *why]
                if text["summary"] and text["strengths"] and text["risks"]:
                    usable = {"text": text, "removed": removed}
                    if not better and not removed:
                        break
                problem = "\n".join(
                    (["Not accepted, because the data does not say so:", *removed[:8]] if removed else [])
                    + (["Too long, or not in plain words:", *better[:8]] if better else [])) or "The summary, the strengths or the risks were missing."
            messages = [*first, reply, HumanMessage(content=f"{problem}\nAnswer again, complete, in the same format.")]
        if usable is None:
            raise ValueError(f"no usable explanation: {problem[:300]}")
        text = usable["text"]
        for rule in (x["rule"] for x in data.get("rules") or [] if x["status"] == "VIOLATED"):
            if not any(re.search(_SIGN_WORDS.get(rule, "$^"), t, re.I) for t in text["risks"]):
                said = WARNINGS.get(rule, rule)
                text["risks"].append(said[0].upper() + said[1:] + ".")
        if usable["removed"]:
            logger.info("[explainer] sentences removed", symbol=data["symbol"], removed=usable["removed"][:6])
        return {**usable, "cost_usd": round(cost, 4)}

    async def say_in(self, text: Dict[str, Any], language: str) -> Dict[str, Any]:
        """{"text", "cost_usd"}: the same explanation in another language, or
        raises. No number may appear that the original does not have."""
        from langchain_core.messages import HumanMessage, SystemMessage
        from app.core.languages import BY_CODE
        plain = {k: text.get(k) for k in ("business", "summary", "strengths", "risks", "price")} | {"watch": [w["text"] for w in text.get("watch") or []]}
        original = json.dumps(plain, ensure_ascii=False)
        first = [SystemMessage(content=SAY_PROMPT.format(language=BY_CODE[language].english_name, more=SAY_MORE.get(language, ""))), HumanMessage(content=original)]
        messages, cost, problem = first, 0.0, ""
        for attempt in range(2):
            reply, said, paid = await self._ask(messages)
            cost += paid
            if said is None or any(len(said.get(k) or []) != len(plain[k]) for k in ("strengths", "risks", "watch")) or not said.get("summary"):
                problem = "The answer did not have the same keys and the same number of items."
            else:
                extra = new_numbers(json.dumps({k: said.get(k) for k in plain}, ensure_ascii=False), original, language)
                gone = losses_gone(said, plain, language)
                if not extra and not gone:
                    s = lambda v: str(v).strip() if v else None  # noqa: E731
                    return {"cost_usd": round(cost, 4), "text": {
                        "business": s(said.get("business")), "summary": s(said["summary"]), "price": s(said.get("price")),
                        "strengths": [str(x).strip() for x in said["strengths"]], "risks": [str(x).strip() for x in said["risks"]],
                        "watch": [{"text": str(x).strip(), "date": w.get("date")} for x, w in zip(said["watch"], text.get("watch") or [])]}}
                problem = " ".join((["These numbers are not in the original: " + ", ".join(extra[:8]) + "."] if extra else [])
                                   + (["A loss is not what is spent. Say that it loses: " + " / ".join(gone[:4])] if gone else []))
            messages = [*first, reply, HumanMessage(content=problem + " Answer again, complete.")]
        raise ValueError(f"not said in {language}: {problem[:200]}")


_agent: Optional[ExplainerAgent] = None


def get_explainer_agent() -> ExplainerAgent:
    global _agent
    if _agent is None:
        _agent = ExplainerAgent()
    return _agent
