"""Explains a company to the person who follows its stock.

It says what the company has going for it, what could hurt it and what to look
at next, in plain words. It does not say whether to buy: over eight years no
way of choosing stocks that was tested here beat the index.

Models write convincing figures that are in no source. So every number in the
answer is looked up in what was supplied, and a sentence with one that is not
there is left out before anyone reads it.
"""
from __future__ import annotations

import asyncio
import json
import re
from typing import Any, Dict, List, Optional, Tuple

import structlog

from app.core.config import settings

logger = structlog.get_logger(__name__)

SYSTEM_PROMPT = """You explain a company to someone who follows its stock and does not work in finance.

You do not say whether to buy, hold or sell, and you do not predict the price. The reader decides. You have done your work well when they know what the company has going for it, what could hurt it, and what to look at next.

ONLY THE SUPPLIED DATA. Every number, date and event you write must appear in it. What you remember is out of date, and nobody can check it. Do not calculate new figures. "NOT REPORTED" means unknown: do not guess, and do not build a point on it.

PLAIN WORDS. Short sentences. Say what a figure means and not only what it is: "Sales grew 12% in a year, faster than the year before." No jargon: write "it keeps more of each dollar it sells", not "margin expansion". Where a term cannot be avoided, explain it in a few words.

BOTH SIDES. Give the good and the bad the same care. A warning sign marked FOUND belongs in "risks". Do not soften it and do not add drama. A fall in the price alone is not a risk, and a rise alone is not a strength: say what stands behind it, if the data shows it."""

FORMAT = """
Respond ONLY with valid JSON:
{
  "business": "<one sentence: what the company does and how it earns money, from the description supplied; null if there is none>",
  "summary": "<two or three sentences: what is going on with the company now, its strongest point and the main worry>",
  "strengths": ["<one or two sentences, with the figure it rests on>"],
  "risks": ["<one or two sentences, with the figure it rests on>"],
  "watch": [{"text": "<what to look at next, and why it matters>", "date": "<YYYY-MM-DD from the data, or null>"}],
  "price": "<one or two sentences: how its price compares with similar companies and with the analysts' average target; null if neither is supplied>"
}
Two to four strengths, two to four risks, one to three things to watch. Fewer when the data does not support more."""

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
    "Net debt above 4.5x EBITDA": r"\bdebt", "Analyst consensus is to sell": r"\banalyst",
}

_NUMBER = re.compile(r"(?<![\w.])[-+]?(\$?)(\d[\d,]*(?:\.\d+)?)(?:\s*(%|percent\b|trillion\b|billion\b|million\b|thousand\b|dollars?\b|[TBMK]\b))?", re.I)
_UNITS = {"trillion": 1e12, "t": 1e12, "billion": 1e9, "b": 1e9, "million": 1e6, "m": 1e6, "thousand": 1e3, "k": 1e3}
_SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[A-Z\"'$(])")
_ADVICE = re.compile(r"\b(you should|investors should|we recommend|i recommend|worth buying|worth selling|(good|right|great) time to|"
                     r"(buy|sell|hold) (it|now|the stock|the shares)|is an? (strong |clear )?(buy|sell|hold)\b|"
                     r"will (rise|fall|climb|drop|double)|attractive entry|buying opportunity)", re.I)


def evidence(data: Dict[str, Any], about: Dict[str, Any]) -> str:
    """Everything the model may use, and what its answer is checked against."""
    from app.agents.evidence import evidence_block
    from app.agents.fundamental.agent import FundamentalAnalystAgent as Analyst
    body = evidence_block(data).split("=== ELIMINATION RULES")[0].rstrip()
    rules = data.get("rules") or []
    signs = [f"  FOUND: {WARNINGS.get(r['rule'], r['rule'])} ({r['detail']})" for r in rules if r["status"] == "VIOLATED"]
    clear = [WARNINGS.get(r["rule"], r["rule"]) for r in rules if r["status"] == "CLEAR"]

    price, target, usual = data.get("price"), data.get("analyst_target_price"), data.get("peers") or {}
    pe, growth = data.get("pe_ratio"), data.get("revenue_growth")
    against = [f"Price: ${price:,.2f}"]
    if pe and pe > 0:
        against.append(f"Price for each dollar of yearly profit (P/E): {pe:.1f}"
                       + (f". The usual company of its kind ({usual['group']}): {usual['pe']:.1f}" if usual.get("pe") and usual.get("group") != "all" else ""))
    if data.get("price_to_sales"):
        against.append(f"Price for each dollar of yearly sales: {data['price_to_sales']:.1f}"
                       + (f". The usual company of its kind: {usual['ps']:.1f}" if usual.get("ps") and usual.get("group") != "all" else ""))
    if target and price:
        n = about.get("numberOfAnalystOpinions")
        against.append(f"Average target of the analysts{f' ({int(n)} of them)' if n else ''}: ${target:,.2f}, "
                       f"{abs(target / price - 1) * 100:.0f}% {'above' if target > price else 'below'} the price")
    else:
        against.append("Average target of the analysts: NOT REPORTED")
    if growth is not None:
        against.append(f"Sales of the latest quarter against a year before: {growth * 100:+.1f}%")
    if data.get("profit_margin") is not None:
        kept = data["profit_margin"] * 100
        against.append(f"Of each $100 of sales in the last four quarters it {f'kept ${kept:.1f} as profit' if kept >= 0 else f'lost ${-kept:.1f}'} ({abs(kept):.1f}%)")
    if data.get("dividend_yield"):
        against.append(f"Dividend: {data['dividend_yield'] * 100:.1f}% of the price a year")

    earnings = data.get("earnings_data") or {}
    news = "\n".join(f"  [{(n.get('published_at') or '')[:10] or 'undated'}] {n['title']}" for n in (data.get("news_items") or [])[:12]) or "  None"
    description = (about.get("longBusinessSummary") or "").strip()
    return f"""{about.get('longName') or data['symbol']} ({data['symbol']}), sector: {data.get('sector') or 'NOT REPORTED'}

=== WHAT THE COMPANY SAYS IT DOES ===
{description[:900] or 'NOT REPORTED'}

{body}

=== WARNING SIGNS (computed from the filings) ===
{chr(10).join(signs) or '  None found'}
Checked and not found: {', '.join(clear) or 'nothing could be checked'}

=== PRICE AGAINST OTHERS ===
{chr(10).join(against)}

=== RESULTS AGAINST FORECASTS ===
{Analyst._format_earnings(earnings)}
Next results: {earnings.get('earnings_date') or 'NOT REPORTED'}

=== TRADES BY THE COMPANY'S OWN MANAGERS ===
{Analyst._format_insider_activity(data.get('insider_activity'))}

=== HEADLINES OF THE LAST WEEK ===
{news}
"""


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
        if not any(abs(value - v) <= slack * (1 + 1e-9) for k, v, _ in source if kind in ("", k)):
            out.append(f"{'$' if kind == '$' else ''}{value:,g}{'%' if kind == '%' else ''}")
    return out


def checked(answer: Dict[str, Any], supplied: str) -> Tuple[Dict[str, Any], List[str]]:
    """The answer without what the data does not support, and what was removed."""
    source = _values(supplied)
    removed: List[str] = []

    def clean(text: Any) -> str:
        kept = []
        for s in _SENTENCE.split(str(text or "").strip()):
            wrong = unsupported(s, source)
            if not s or s.lower() in ("null", "none"):
                continue
            if wrong or _ADVICE.search(s):
                removed.append(f"{s} [{'not in the data: ' + ', '.join(wrong) if wrong else 'advice'}]")
            else:
                kept.append(s)
        return " ".join(kept)

    many = lambda name, most: [t for t in (clean(x) for x in (answer.get(name) or [])[:most]) if t]  # noqa: E731
    watch = []
    for w in (answer.get("watch") or [])[:3]:
        w = w if isinstance(w, dict) else {"text": w}
        text, day = clean(w.get("text")), str(w.get("date") or "")[:10]
        if text:
            watch.append({"text": text, "date": day if re.fullmatch(r"\d{4}-\d{2}-\d{2}", day) and day in supplied else None})
    return {"business": clean(answer.get("business")) or None, "summary": clean(answer.get("summary")),
            "strengths": many("strengths", 4), "risks": many("risks", 4), "watch": watch,
            "price": clean(answer.get("price")) or None}, removed


class ExplainerAgent:
    def __init__(self):
        self._llm = None

    def _get_llm(self):
        if not settings.ANTHROPIC_API_KEY:
            return None
        if self._llm is None:
            from langchain_anthropic import ChatAnthropic
            self._llm = ChatAnthropic(model=settings.CLAUDE_MODEL, api_key=settings.ANTHROPIC_API_KEY, max_tokens=2000, temperature=0.0)
        return self._llm

    async def explain(self, data: Dict[str, Any], about: Dict[str, Any]) -> Dict[str, Any]:
        """{"text", "removed", "cost_usd"}. Raises when no usable answer came."""
        from langchain_core.messages import HumanMessage, SystemMessage
        from app.agents.time_context import current_date_block
        from app.workers.cost_guard import record_usage
        llm = self._get_llm()
        if llm is None:
            raise RuntimeError("ANTHROPIC_API_KEY not configured")
        supplied = evidence(data, about)
        messages = [SystemMessage(content=SYSTEM_PROMPT + current_date_block(data.get("fetch_timestamp"))), HumanMessage(content=supplied + FORMAT)]
        cost = 0.0
        for attempt in range(2):
            reply = await asyncio.get_running_loop().run_in_executor(None, llm.invoke, messages)
            used = getattr(reply, "usage_metadata", None) or {}
            cost += await record_usage("explanations", settings.CLAUDE_MODEL, used.get("input_tokens", 0), used.get("output_tokens", 0))
            raw = reply.content if isinstance(reply.content, str) else "".join(p.get("text", "") for p in reply.content)
            try:
                answer = json.loads(raw[raw.index("{"):raw.rindex("}") + 1])
            except ValueError:
                problem = "The answer was not valid JSON."
            else:
                text, removed = checked(answer, supplied)
                for rule in (x["rule"] for x in data.get("rules") or [] if x["status"] == "VIOLATED"):
                    if not any(re.search(_SIGN_WORDS.get(rule, "$^"), t, re.I) for t in text["risks"]):
                        said = WARNINGS.get(rule, rule)
                        text["risks"].append(said[0].upper() + said[1:] + ".")
                if text["summary"] and text["strengths"] and text["risks"]:
                    if removed:
                        logger.info("[explainer] sentences removed", symbol=data["symbol"], removed=removed[:6])
                    return {"text": text, "removed": removed, "cost_usd": round(cost, 4)}
                problem = ("These sentences were not accepted, because they hold numbers that are not in the data, or advice: "
                           + " | ".join(removed[:8])) if removed else "The summary, the strengths or the risks were missing."
            messages = messages[:2] + [reply, HumanMessage(content=problem + " Answer again, in the same format.")]
        raise ValueError(f"no usable explanation: {problem[:300]}")


_agent: Optional[ExplainerAgent] = None


def get_explainer_agent() -> ExplainerAgent:
    global _agent
    if _agent is None:
        _agent = ExplainerAgent()
    return _agent
