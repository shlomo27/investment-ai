"""
Fundamental Analyst Agent
Performs deep fundamental analysis on market data collected by הפקיד.
Uses Claude to reason about P/E, earnings quality, sector comparison, etc.
"""
import asyncio
import json
import math
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
import structlog
import numpy as np

from langchain_anthropic import ChatAnthropic
from langchain_core.messages import HumanMessage, SystemMessage

from app.core.config import settings
from app.agents.evidence import check_catalyst, evidence_block, lasting_share, required_return_pct, supported_value
from app.agents.state import MarketDataState

logger = structlog.get_logger(__name__)

SYSTEM_PROMPT = """You are a senior fundamental analyst. You judge whether a stock is worth owning.

CORE ANALYTICAL FRAMEWORK:
1. Evaluate the financial ratios supplied
2. Assess earnings quality and whether revenue growth is likely to last
3. Judge free cash flow against dividends, investment and debt
4. Cross-reference financial health with news flow, sentiment and macro context
5. Classify competitive moat (one of the types defined below)
6. Validate every catalyst against the 5-criterion protocol below
7. Build explicit Bull/Base/Bear scenarios

══════════════════════════════════════════════
ONLY THE SUPPLIED EVIDENCE — THIS OVERRIDES EVERYTHING ELSE
══════════════════════════════════════════════
Every figure and event you state must appear in the data you were given.
Never supply a number, date, ratio, peer comparison or company event from
memory: what you remember is out of date, and nobody can check it.
A figure shown as "NOT REPORTED" is unknown. It is not zero, and it is not
evidence for or against the company. Write that it is not available, and let
nothing in your conclusion rest on it.

══════════════════════════════════════════════
ELIMINATION RULES
══════════════════════════════════════════════
The rules were computed from company filings and are listed in the data as
VIOLATED, CLEAR, UNKNOWN or NOT_APPLICABLE. They are final: do not recompute,
clear or overrule them. Copy each VIOLATED rule into hard_exclusions_triggered.
You may add one kind of exclusion yourself: a material investigation, lawsuit,
accounting restatement or heavy insider selling that is stated in the supplied
news, filings or insider data. Quote the item. Without such an item, add nothing.

══════════════════════════════════════════════
CATALYST VALIDATION PROTOCOL — Score 0-5 points
A catalyst earns 1 point for each criterion met:
══════════════════════════════════════════════
1. SPECIFIC: A named, discrete event (not vague "management improving")
2. DATED: Expected within 18 months from today
3. QUANTIFIABLE: States expected % impact on EPS, FCF, or valuation multiple
4. VERIFIABLE: Confirmable via SEC/regulatory filings or company press releases
5. NOT_PRICED_IN: The supplied data shows the market has not discounted it yet; otherwise false
The catalyst must appear in the supplied news or be the supplied earnings date. Copy the
headline word for word into evidence_quote: it is checked against what you were given, and
an event that is not there counts for nothing. No such event: leave it empty and score 0.

══════════════════════════════════════════════
MOAT CLASSIFICATION — Choose exactly ONE:
══════════════════════════════════════════════
• COST_MONOPOLY: Structurally lowest-cost producer (not temporary pricing advantage)
• SWITCHING_COST: Verified customer lock-in with quantified cost to switch
• NETWORK_EFFECT: Value grows with user base — quantify marginal value per additional user
• REGULATORY: Licensed or regulated barrier with specific dated legal protection
• NONE: No durable competitive advantage identified
Note: Brand recognition alone is NOT a valid moat for this framework.

══════════════════════════════════════════════
SCENARIO ANALYSIS — Required for every recommendation
Bull + Base + Bear probabilities MUST sum to exactly 100.
══════════════════════════════════════════════
For each scenario: state the specific trigger, a price target, timeline in months, and probability %.
Bull: optimistic but plausible — not a fantasy. Bear: a specific downside risk materializing — not maximum catastrophe.

══════════════════════════════════════════════
DUAL ENTRY PROFILES — every BUY must fit exactly ONE profile.
Judge each candidate against the profile it fits BEST. Never punish a
momentum candidate for not being cheap, nor a value candidate for weak
recent price action.
══════════════════════════════════════════════
PROFILE A — VALUE ENTRY:
  • Cheap on the supplied ratios and models relative to its cash generation
  • Sound balance sheet and cash generation, plus a dated re-rating catalyst
  • Weak or negative recent price action is ACCEPTABLE — that is why it's cheap

PROFILE B — MOMENTUM ENTRY:
  • Established uptrend in the PRICE BEHAVIOUR figures: above the 50- and
    200-day averages, positive over 12 months excluding the last one
  • Fundamentals must be SANE, not cheap: growing revenue/EPS, valuation not in
    bubble territory relative to growth (PEG not extreme, multiple defensible)
  • Do not reject solely because "the move already happened" or the multiple is
    above sector average — trend persistence + sound, growing fundamentals IS
    the thesis. Reject on broken fundamentals, euphoric blow-off signals, or
    parabolic over-extension only.

Set "entry_profile" in your output: "VALUE" or "MOMENTUM" for BUY calls, null otherwise.
If neither fits, the answer is HOLD.

POSTURE: Never use words: compelling, attractive, exciting, promising.
The burden of proof is on the BUY case, not the AVOID case.
Challenge your own thesis: for each position, state the single strongest argument AGAINST buying.

Your output must be structured JSON. Be precise, data-driven, and intellectually honest."""


SIC_KEYS = {"3674": "semiconductors", "7372": "software"}

#: Words found in the providers' sector and industry names → our multiples
#: table. First match wins, so the specific come before the general.
SECTOR_WORDS = [
    ("semiconductor", "semiconductors"), ("software", "software"), ("biotech", "biotechnology"),
    ("bank", "banks"), ("financ", "financials"), ("insur", "financials"), ("capital markets", "financials"),
    ("real estate", "real estate"), ("reit", "real estate"), ("utilit", "utilities"),
    ("communication", "communication services"), ("telecom", "communication services"), ("media", "communication services"),
    ("health", "healthcare"), ("pharma", "healthcare"), ("medical", "healthcare"), ("life sciences", "healthcare"),
    ("staples", "consumer staples"), ("defensive", "consumer staples"), ("food", "consumer staples"),
    ("beverage", "consumer staples"), ("tobacco", "consumer staples"),
    ("discretionary", "consumer discretionary"), ("cyclical", "consumer discretionary"), ("retail", "consumer discretionary"),
    ("automobile", "consumer discretionary"), ("hotel", "consumer discretionary"), ("textile", "consumer discretionary"),
    ("energy", "energy"), ("oil", "energy"), ("material", "materials"), ("chemical", "materials"), ("metal", "materials"),
    ("industrial", "industrials"), ("machinery", "industrials"), ("aerospace", "industrials"), ("transport", "industrials"),
    ("airline", "industrials"), ("electrical", "industrials"), ("construction", "industrials"),
    ("technology", "technology"),
]


def sector_key(sector: Optional[str], industry: Optional[str] = None, sic: Any = None) -> Optional[str]:
    """None for a sector we cannot place. An empty name used to match the
    first row of the table, technology, and P/E 28."""
    # The SEC's own industry code, where the vendors only say "technology".
    if str(sic or "") in SIC_KEYS:
        return SIC_KEYS[str(sic)]
    # The industry only refines what the sector says; it does not replace it.
    for text, words in ((industry, SECTOR_WORDS[:4]), (sector, SECTOR_WORDS), (industry, SECTOR_WORDS)):
        for word, key in words:
            if word in (text or "").lower():
                return key
    return None


RISK_FREE, ERP, TERMINAL_GROWTH = 0.045, 0.055, 0.025


def cash_flow_worth(fcf: float, growth: float, beta: Optional[float]) -> float:
    """What the cash-flow model says a company is worth. Growth starts at last
    year's, within limits, and fades to the long-run rate by year five."""
    ke = RISK_FREE + min(max(beta if beta is not None else 1.0, 0.3), 3.0) * ERP
    g, worth = min(max(growth, -0.10), 0.20), 0.0
    for t in range(1, 6):
        fcf *= 1 + g + (TERMINAL_GROWTH - g) * (t - 1) / 4
        worth += fcf / (1 + ke) ** t
    return worth + fcf * (1 + TERMINAL_GROWTH) / (ke - TERMINAL_GROWTH) / (1 + ke) ** 5


class FundamentalAnalystAgent:
    def __init__(self):
        self._llm = None

    def _get_llm(self):
        if not settings.ANTHROPIC_API_KEY:
            return None
        if self._llm is None:
            self._llm = ChatAnthropic(
                model=settings.CLAUDE_MODEL,
                api_key=settings.ANTHROPIC_API_KEY,
                max_tokens=settings.CLAUDE_MAX_TOKENS,
                temperature=0.2,
            )
        return self._llm

    @staticmethod
    def _language_instruction(language: str) -> str:
        """Analyses are written in English, whatever the reader speaks.

        English is the source language for every analysis in the system: one
        analysis is produced per stock and shared by every account, so it
        cannot be written in each reader's language. It is translated on
        read instead, cached by content (see services/translation).

        English specifically, rather than the largest audience, because the
        models reason about finance most reliably in it, the terminology is
        native to it, and translating out of English is cleaner than into it.
        """
        return (
            "\n\nLANGUAGE: Write ALL free-text fields in clear, plain English. "
            "Keep stock symbols, numeric values, percentages and enum values "
            "(BUY, STRONG_BUY, HOLD, SELL, STRONG_SELL) exactly as specified. "
            "Write for an investor, not an academic: short sentences, no "
            "jargon that is not defined, and no hedging that obscures the "
            "conclusion."
        )

    async def analyze(
        self,
        market_data: MarketDataState,
        portfolio_context: Optional[Dict[str, Any]] = None,
        news_analysis: Optional[Dict[str, Any]] = None,
        macro_analysis: Optional[Dict[str, Any]] = None,
        language: str = "en",
    ) -> Dict[str, Any]:
        logger.info(
            "FundamentalAnalystAgent starting analysis",
            symbol=market_data["symbol"],
            price=market_data.get("price"),
        )

        quant_models = self._compute_financial_models(market_data)
        logger.info("Quantitative models computed", symbol=market_data["symbol"], models=list(quant_models.keys()))

        # The computed rules decide, whatever a model says: no paid call.
        broken = [f"{r['rule']} ({r['detail']})" for r in market_data.get("rules") or [] if r["status"] == "VIOLATED"]
        if broken:
            out = self._fallback_analysis(market_data, "", quant_models)
            text = "Excluded by a fixed rule: " + "; ".join(broken)
            out.pop("error")
            out.update(confidence_score=30.0, thesis=text, analyst_notes=text, bull_case="", bear_case="", risk_factors=broken,
                       hard_exclusions_triggered=broken, auto_disqualified=True,
                       data_completeness=(market_data.get("completeness") or {}).get("pct", 0))
            return out

        prompt = self._build_analysis_prompt(
            market_data, portfolio_context, news_analysis, macro_analysis,
            quant_models=quant_models,
        )

        llm = self._get_llm()
        if llm is None:
            logger.warning("Claude LLM unavailable (missing API key), returning fallback", symbol=market_data["symbol"])
            return self._fallback_analysis(market_data, "ANTHROPIC_API_KEY not configured", quant_models)

        from app.agents.time_context import current_date_block
        system_content = (
            SYSTEM_PROMPT
            + current_date_block(market_data.get("fetch_timestamp"))
            + self._language_instruction(language)
        )

        try:
            response = await asyncio.get_event_loop().run_in_executor(
                None,
                lambda: llm.invoke([
                    SystemMessage(content=system_content),
                    HumanMessage(content=prompt)
                ])
            )

            content = response.content
            if "```json" in content:
                content = content.split("```json")[1].split("```")[0].strip()
            elif "```" in content:
                content = content.split("```")[1].split("```")[0].strip()

            analysis = json.loads(content)
            analysis = self._validate_and_normalize(analysis, market_data, quant_models)
            analysis["quantitative_models"] = quant_models

            logger.info(
                "FundamentalAnalystAgent completed",
                symbol=market_data["symbol"],
                recommendation=analysis.get("recommendation_type"),
                confidence=analysis.get("confidence_score"),
            )

            return analysis

        except json.JSONDecodeError as e:
            logger.error("JSON parse error in fundamental analysis", error=str(e))
            return self._fallback_analysis(market_data, f"JSON parse error: {e}", quant_models)
        except Exception as e:
            logger.error("Fundamental analysis failed", symbol=market_data["symbol"], error=str(e))
            return self._fallback_analysis(market_data, str(e), quant_models)

    @staticmethod
    def _v(value: Any, default: Any = "N/A") -> Any:
        return value if value is not None else default

    @staticmethod
    def _num(value: Any, prefix: str = "", decimals: int = 0) -> str:
        """Format a number, or say plainly that it is missing.

        Rendering an absent figure as 0 is not a display detail: the model
        cannot tell "this company generated no free cash flow" from "nobody
        reported it", and free cash flow sits directly under a hard exclusion
        rule ("negative 3-year average FCF → ELIMINATION"). A missing value
        shown as $0 lands on the edge of that rule and forces the analyst to
        hedge in the client-facing write-up.
        """
        if value is None:
            return "NOT REPORTED (no data source returned this figure — do not treat as zero)"
        try:
            return f"{prefix}{float(value):,.{decimals}f}"
        except (TypeError, ValueError):
            return str(value)

    @staticmethod
    def _compute_ev_and_allocation(
        analysis: Dict[str, Any],
        price: float,
        supported: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Expected value from the scenarios, but never above what the evidence
        supports: both the targets and their odds are the model's own guesses."""
        scenario = analysis.get("scenario_analysis") or {}
        bull = scenario.get("bull") or {}
        base = scenario.get("base") or {}
        bear = scenario.get("bear") or {}

        if price > 0 and bull.get("price_target") and base.get("price_target") and bear.get("price_target"):
            try:
                bull_p = float(bull.get("probability_pct", 25)) / 100
                base_p = float(base.get("probability_pct", 55)) / 100
                bear_p = float(bear.get("probability_pct", 20)) / 100
                total_p = bull_p + base_p + bear_p
                if total_p > 0:
                    bull_p /= total_p
                    base_p /= total_p
                    bear_p /= total_p
                ev = (
                    float(bull["price_target"]) * bull_p
                    + float(base["price_target"]) * base_p
                    + float(bear["price_target"]) * bear_p
                )
                analysis["scenario_expected_value"] = round(ev, 2)
                ev = min(ev, supported["value"]) if supported else min(ev, price)
                ev_pct = (ev - price) / price * 100
                analysis["expected_value"] = round(ev, 2)
                analysis["expected_value_vs_current_pct"] = round(ev_pct, 1)
            except Exception:
                ev_pct = None
        else:
            ev_pct = None

        auto_disq = analysis.get("auto_disqualified", False)
        exclusions = analysis.get("hard_exclusions_triggered") or []
        confidence = float(analysis.get("confidence_score") or 0)

        if auto_disq or exclusions:
            allocation, weight = "NONE", "0%"
        elif ev_pct is not None and ev_pct >= 25 and confidence >= 75:
            allocation, weight = "HIGH", "8-12%"
        elif ev_pct is not None and ev_pct >= 15 and confidence >= 60:
            allocation, weight = "MEDIUM", "4-7%"
        elif ev_pct is not None and ev_pct >= 5 and confidence >= 40:
            allocation, weight = "LOW", "2-3%"
        else:
            allocation, weight = "HOLD", "0%"

        analysis["allocation_recommendation"] = allocation
        analysis["suggested_weight_range"] = weight
        return analysis

    def _build_analysis_prompt(
        self,
        data: MarketDataState,
        portfolio_context: Optional[Dict[str, Any]],
        news_analysis: Optional[Dict[str, Any]] = None,
        macro_analysis: Optional[Dict[str, Any]] = None,
        quant_models: Optional[Dict[str, Any]] = None,
    ) -> str:
        v = self._v
        n = self._num

        def pct(value: Any, scale: float = 100) -> str:
            """With its unit: a bare 0.12 was read as 0.12%."""
            return "NOT REPORTED" if value is None else f"{float(value) * scale:.1f}%"

        # Dates matter: without them the model cannot tell a headline from this
        # week apart from one a year old, and will happily build a "current"
        # thesis on stale news.
        news_summary = "\n".join([
            f"  - [{(n.get('published_at') or '')[:10] or 'undated'}] "
            f"[{n.get('sentiment', 0):+.2f}] {n['title']} ({n['source']})"
            for n in data.get("news_items", [])[:8]
        ])

        sentiment = data.get("social_sentiment") or {}
        # No mentions is no reading, not a neutral one.
        sentiment_text = "NOT REPORTED" if not sentiment.get("mentions") else (
            f"Overall: {sentiment.get('score', 0):+.2f} (-1 bearish to +1 bullish), {sentiment['mentions']:,} mentions\n"
            f"Trending: {sentiment.get('trending', False)} | Themes: {', '.join(sentiment.get('key_themes', [])[:5])}")
        earnings = data.get("earnings_data") or {}

        direction_block = """
=== THE QUESTION ===
Is this stock worth buying on the evidence below? Answer BUY, STRONG_BUY or HOLD.
HOLD covers everything that is not a clear buy, a weak company included: this
service does not issue sell calls. That the stock reached you means only that it
passed a price and volume filter. It is not an argument for buying.
"""

        portfolio_section = ""
        if portfolio_context:
            portfolio_section = f"""
=== PORTFOLIO CONTEXT ===
Total Portfolio Value: ${v(portfolio_context.get('total_value'), 0):,.2f}
Available Cash: ${v(portfolio_context.get('cash_balance'), 0):,.2f}
Current Holdings: {portfolio_context.get('holdings_count', 0)} positions
Max Single Asset Exposure: {portfolio_context.get('max_exposure_pct', 3)}%
Existing Position in {data['symbol']}: {portfolio_context.get('existing_position', 'None')}
"""

        quant_section = self._format_quant_models(quant_models) if quant_models else ""

        prompt = f"""Perform comprehensive fundamental analysis for {data['symbol']} ({data['exchange']}).
{direction_block}
{evidence_block(data)}

=== MARKET DATA ===
Current Price: {v(data.get('price'), 'NOT REPORTED')} {v(data.get('currency'), 'USD')}
Previous Close: {v(data.get('previous_close'), 'NOT REPORTED')}
52-Week Range: {v(data.get('fifty_two_week_low'), 'NOT REPORTED')} – {v(data.get('fifty_two_week_high'), 'NOT REPORTED')}
Volume: {n(data.get('volume'))} (30d avg: {n(data.get('avg_volume_30d'))})
Market Cap: {n(data.get('market_cap'), '$')}
Sector: {v(data.get('sector'), 'Unknown')} | Industry: {v(data.get('industry'), 'Unknown')}
Country: {v(data.get('country'), 'US')}

=== VALUATION RATIOS ===
P/E Ratio (TTM): {v(data.get('pe_ratio'), 'NOT REPORTED')}
Forward P/E: {v(data.get('forward_pe'), 'NOT REPORTED')}
PEG Ratio: {v(data.get('peg_ratio'), 'NOT REPORTED')}
Price/Book: {v(data.get('price_to_book'), 'NOT REPORTED')}
Price/Sales: {v(data.get('price_to_sales'), 'NOT REPORTED')}
Analyst Target: {v(data.get('analyst_target_price'), 'NOT REPORTED')} | Analyst Rec: {v(data.get('analyst_recommendation'), 'NOT REPORTED')}

=== FINANCIAL HEALTH ===
Revenue Growth (YoY): {pct(data.get('revenue_growth'))}
Earnings Growth (YoY): {pct(data.get('earnings_growth'))}
Profit Margin: {pct(data.get('profit_margin'))}
Operating Margin: {pct(data.get('operating_margin'))}
ROE: {pct(data.get('roe'))}
ROA: {pct(data.get('roa'))}
Debt/Equity: {pct(data.get('debt_to_equity'), 1)}
Current Ratio: {v(data.get('current_ratio'), 'NOT REPORTED')}
Quick Ratio: {v(data.get('quick_ratio'), 'NOT REPORTED')}
Beta: {v(data.get('beta'), 'NOT REPORTED')}
Dividend Yield: {pct(data.get('dividend_yield'))}
Institutional Ownership: {pct(data.get('institutional_ownership'))}
Short Interest: {pct(data.get('short_interest'))}

=== INSIDER ACTIVITY (SEC Form 4) ===
{self._format_insider_activity(data.get('insider_activity'))}

=== SEC FILINGS ===
{self._format_sec_filings(data.get('sec_filings'))}

=== EARNINGS ===
{self._format_earnings(earnings)}
Next Earnings Date: {v(earnings.get('earnings_date'), 'NOT REPORTED')}

=== SOCIAL SENTIMENT ===
{sentiment_text}

=== RECENT NEWS ===
{news_summary if news_summary else 'No recent news available'}

=== GPT NEWS ANALYSIS ===
{self._format_news_analysis(news_analysis)}

=== GEMINI MACRO CONTEXT ===
{self._format_macro_analysis(macro_analysis)}

{quant_section}
{portfolio_section}
---

Based on the above data only, provide your analysis in this exact JSON format:
{{
  "recommendation_type": "BUY|STRONG_BUY|HOLD",
  "confidence_score": 0-100,
  "target_price": <float or null>,
  "stop_loss": <float or null>,
  "expected_return_pct": <float>,
  "investment_horizon": "SHORT_TERM|MEDIUM_TERM|LONG_TERM",
  "valuation_assessment": "UNDERVALUED|FAIRLY_VALUED|OVERVALUED",
  "entry_profile": "VALUE|MOMENTUM|null — which entry profile a BUY fits; null for HOLD",
  "financial_health": "EXCELLENT|GOOD|FAIR|POOR",
  "thesis": "<2-3 sentences describing the core thesis>",
  "key_metrics_summary": {{
    "pe_assessment": "<text>",
    "growth_quality": "<text>",
    "balance_sheet_strength": "<text>",
    "cash_flow_quality": "<text>",
    "sentiment_alignment": "<text>"
  }},
  "bull_case": "<2-3 sentences>",
  "bear_case": "<2-3 sentences>",
  "short_catalysts": ["<catalyst1>"],
  "risk_factors": ["<risk1>", "<risk2>"],
  "catalysts": ["<catalyst1>"],
  "sector_comparison": "<text>",
  "sentiment_cross_check": "<text>",
  "analyst_notes": "<detailed analysis notes>",

  "hard_exclusions_triggered": ["<each VIOLATED rule, or an exclusion quoted from the supplied news or filings>"],
  "auto_disqualified": false,

  "moat_classification": "COST_MONOPOLY|SWITCHING_COST|NETWORK_EFFECT|REGULATORY|NONE",
  "moat_evidence": "<specific quantitative evidence for moat classification>",

  "catalyst_validation": {{
    "primary_catalyst": "<specific named event>",
    "is_specific": true|false,
    "is_dated": true|false,
    "evidence_quote": "<the supplied headline, word for word, or the supplied earnings date>",
    "expected_date": "<Q1 2026 or DD/MM/YYYY>",
    "is_quantified": true|false,
    "quantified_impact": "<+X% EPS or +Xx multiple>",
    "is_verifiable": true|false,
    "not_priced_in": true|false,
    "catalyst_score": 0
  }},

  "scenario_analysis": {{
    "bull": {{
      "probability_pct": 25,
      "trigger": "<specific event that triggers bull case>",
      "price_target": <float>,
      "timeline_months": 12,
      "upside_pct": <float>
    }},
    "base": {{
      "probability_pct": 55,
      "trigger": "<base case assumption — most likely outcome>",
      "price_target": <float>,
      "timeline_months": 12,
      "upside_pct": <float>
    }},
    "bear": {{
      "probability_pct": 20,
      "trigger": "<specific downside risk that materializes>",
      "price_target": <float>,
      "timeline_months": 12,
      "downside_pct": <float — negative number>
    }}
  }},

  "thesis_breakers": [
    {{"rank": 1, "risk": "<specific risk>", "probability_pct": <float>, "impact_pct": <float — negative>, "risk_adjusted_cost_pct": <probability * impact / 100>}},
    {{"rank": 2, "risk": "<specific risk>", "probability_pct": <float>, "impact_pct": <float — negative>, "risk_adjusted_cost_pct": <probability * impact / 100>}},
    {{"rank": 3, "risk": "<specific risk>", "probability_pct": <float>, "impact_pct": <float — negative>, "risk_adjusted_cost_pct": <probability * impact / 100>}}
  ]
}}

CRITICAL RULES FOR JSON RESPONSE:
- Bull + Base + Bear probability_pct values MUST sum to exactly 100
- If auto_disqualified=true: set recommendation_type="HOLD" and confidence_score below 40
- thesis_breakers ranked by probability_pct × |impact_pct| (highest risk-adjusted cost first)
- Provide empty arrays [] NOT null for list fields when no data is available"""

        return prompt

    @staticmethod
    def _format_insider_activity(insider: Optional[Dict[str, Any]]) -> str:
        if not insider:
            return "Not available (SEC EDGAR)"
        signal = insider.get("signal", "NEUTRAL")
        count = insider.get("transaction_count", 0)
        recents = insider.get("recent_transactions") or []
        lines = [f"Signal: {signal} | Transactions (90d): {count}"]
        for t in recents[:3]:
            lines.append(
                f"  - {t.get('insider_name','?')} ({t.get('officer_title','?')}): "
                f"{t.get('transaction_type','?')} {t.get('shares','?')} shares @ ${t.get('price','?')} "
                f"on {t.get('transaction_date','?')}"
            )
        return "\n".join(lines)

    @staticmethod
    def _format_sec_filings(sec: Optional[Dict[str, Any]]) -> str:
        if not sec:
            return "Not available (SEC EDGAR)"
        annual = sec.get("latest_annual") or {}
        quarterly = sec.get("latest_quarterly") or {}
        lines = []
        if annual:
            lines.append(f"Latest 10-K: {annual.get('filed','?')} — {annual.get('report_date','?')}")
        if quarterly:
            lines.append(f"Latest 10-Q: {quarterly.get('filed','?')} — {quarterly.get('report_date','?')}")
        if sec.get("has_recent_8k"):
            lines.append("Recent 8-K filing detected (material event)")
        return "\n".join(lines) if lines else "No recent filings found"

    @staticmethod
    def _format_earnings(earnings: Dict[str, Any]) -> str:
        rows = earnings.get("earnings_history") or []
        if not rows:
            return "Results against analyst estimates: NOT REPORTED"
        return "Earnings per share against the estimate for that quarter:\n" + "\n".join(
            f"  {r['date']}: {r['actual']:.2f} against {r['estimate']:.2f}"
            + (f" ({r['surprise_pct']:+.1f}%)" if r.get("surprise_pct") is not None else "") for r in rows)

    @staticmethod
    def _format_news_analysis(news: Optional[Dict[str, Any]]) -> str:
        if not news or news.get("skipped_reason"):
            return "Not available"
        return (
            f"Dominant Narrative: {news.get('dominant_narrative', 'N/A')}\n"
            f"Overall Impact: {news.get('overall_market_impact', 'N/A')} / Direction: {news.get('overall_direction', 'N/A')}\n"
            f"Sentiment-News Alignment: {news.get('sentiment_news_alignment', 'N/A')}\n"
            f"Hidden Signals: {', '.join(news.get('hidden_signals') or [])}\n"
            f"Red Flags: {', '.join(news.get('red_flags') or [])}\n"
            f"Opportunities: {', '.join(news.get('opportunities') or [])}"
        )

    @staticmethod
    def _format_macro_analysis(macro: Optional[Dict[str, Any]]) -> str:
        if not macro or macro.get("skipped_reason"):
            return "Not available"
        return (
            f"Sector Outlook: {macro.get('sector_outlook', 'N/A')} | {macro.get('sector_trend', 'N/A')}\n"
            f"Macro Environment: {macro.get('macro_environment', 'N/A')}\n"
            f"Macro Impact on Stock: {macro.get('macro_impact_on_stock', 'N/A')}\n"
            f"Competitive Position: {macro.get('competitive_position', 'N/A')} — {macro.get('competitive_notes', 'N/A')}\n"
            f"Regulatory Risk: {macro.get('regulatory_risk', 'N/A')} — {macro.get('regulatory_notes', 'N/A')}\n"
            f"Analyst Consensus Trend: {macro.get('analyst_consensus_trend', 'N/A')}\n"
            f"Key Macro Risks: {', '.join(macro.get('key_macro_risks') or [])}\n"
            f"Key Macro Catalysts: {', '.join(macro.get('key_macro_catalysts') or [])}"
        )

    @staticmethod
    def _compute_financial_models(data: MarketDataState) -> Dict[str, Any]:
        """Run DCF, DDM, Sensitivity Analysis, Monte Carlo, and Comps purely in Python."""
        models: Dict[str, Any] = {}

        price       = float(data.get("price") or 0)
        pe          = data.get("pe_ratio")
        forward_pe  = data.get("forward_pe")
        pb          = data.get("price_to_book")
        ps          = data.get("price_to_sales")
        beta        = data.get("beta")
        # Unknown: the market's own.
        beta        = float(beta) if beta is not None else 1.0
        fcf_raw     = data.get("free_cash_flow")
        lasting     = lasting_share(data)
        fcf         = float(fcf_raw or 0) * lasting["fcf"]
        market_cap  = float(data.get("market_cap") or 0)
        rev_growth  = data.get("revenue_growth")
        roe         = float(data.get("roe") or 0)
        div_yield   = float(data.get("dividend_yield") or 0)

        beta = max(0.3, min(beta, 3.0))
        ke   = RISK_FREE + beta * ERP  # cost of equity

        # ── DCF ────────────────────────────────────────────────────────────
        try:
            if fcf > 0 and market_cap > 0 and price > 0 and rev_growth is None:
                models["dcf"] = {"skipped": "Revenue growth not reported — DCF skipped rather than assume a rate"}
            elif fcf > 0 and market_cap > 0 and price > 0:
                # Starts at last year's revenue growth, within limits, and
                # fades to the long-run rate by year five. It took the higher
                # of revenue and profit growth for all five years before,
                # which leaned every valuation upwards.
                fcf_g  = min(max(float(rev_growth), -0.10), 0.20)
                wacc   = ke
                shares = market_cap / price
                # Year-by-year FCF projections
                yearly = []
                fcf_t  = fcf
                pv_fcf = 0.0
                for t in range(1, 6):
                    fcf_t  *= 1 + fcf_g + (TERMINAL_GROWTH - fcf_g) * (t - 1) / 4
                    pv_f    = 1 / (1 + wacc) ** t
                    pv_yr   = fcf_t * pv_f
                    pv_fcf += pv_yr
                    yearly.append({
                        "year": t,
                        "fcf_mm": round(fcf_t / 1e6, 1),
                        "pv_factor": round(pv_f, 4),
                        "pv_mm": round(pv_yr / 1e6, 1),
                    })
                term_value   = fcf_t * (1 + TERMINAL_GROWTH) / (wacc - TERMINAL_GROWTH)
                pv_terminal  = term_value / (1 + wacc) ** 5
                total_equity = pv_fcf + pv_terminal
                intrinsic    = total_equity / shares
                # Read against what the same model says of the median stock: on
                # its own it finds nearly every company too dear.
                usual        = (data.get("peers") or {}).get("dcf")
                raw_value    = intrinsic
                if usual:
                    intrinsic /= usual
                upside       = (intrinsic - price) / price * 100
                models["dcf"] = {
                    "uncalibrated_value":  round(raw_value, 2),
                    "median_stock_ratio":  usual,
                    "intrinsic_value":     round(intrinsic, 2),
                    "current_price":       round(price, 2),
                    "upside_pct":          round(upside, 1),
                    "wacc_pct":            round(wacc * 100, 1),
                    "fcf_growth_pct":      round(fcf_g * 100, 1),
                    "terminal_growth_pct": round(TERMINAL_GROWTH * 100, 1),
                    "pv_5yr_fcf":          round(pv_fcf, 0),
                    "pv_terminal":         round(pv_terminal, 0),
                    "terminal_value_total": round(term_value, 0),
                    "total_equity":        round(total_equity, 0),
                    "fcf_base_mm":         round(fcf / 1e6, 1),
                    "shares_mm":           round(shares / 1e6, 1),
                    "yearly_projections":  yearly,
                }
            elif fcf_raw is None:
                # Missing is not zero. Coercing None to 0 and then reporting
                # "zero FCF" put "FCF shown as $0" into the committee's own
                # write-up, and a reader takes a stated zero as a measured
                # figure. Say what actually happened: nobody returned the
                # number.
                models["dcf"] = {
                    "skipped": "FCF NOT REPORTED by any data source — DCF skipped. "
                               "This is a data gap, not a zero: do not describe FCF as $0."
                }
            else:
                models["dcf"] = {"skipped": "Negative/zero FCF or missing market cap — DCF not applicable"}
        except Exception as exc:
            models["dcf"] = {"error": str(exc)}

        # ── DDM (Gordon Growth Model) ──────────────────────────────────────
        try:
            if div_yield > 0 and price > 0:
                d0 = price * div_yield
                if roe > 0 and pe and float(pe) > 0:
                    eps     = price / float(pe)
                    payout  = min(max(d0 / eps, 0.0), 0.95) if eps > 0 else 0.5
                    g_ddm   = min(roe * (1 - payout), 0.12)
                else:
                    g_ddm = 0.03
                if ke > g_ddm:
                    intrinsic_ddm = d0 * (1 + g_ddm) / (ke - g_ddm)
                    upside_ddm    = (intrinsic_ddm - price) / price * 100
                    models["ddm"] = {
                        "intrinsic_value":    round(intrinsic_ddm, 2),
                        "current_price":      round(price, 2),
                        "upside_pct":         round(upside_ddm, 1),
                        "dividend_per_share": round(d0, 2),
                        "growth_rate_pct":    round(g_ddm * 100, 1),
                        "cost_of_equity_pct": round(ke * 100, 1),
                    }
                else:
                    models["ddm"] = {"skipped": f"Sustainable growth ({g_ddm:.1%}) ≥ cost of equity ({ke:.1%})"}
            else:
                models["ddm"] = {"skipped": "Non-dividend paying stock — DDM not applicable"}
        except Exception as exc:
            models["ddm"] = {"error": str(exc)}

        # ── Sensitivity Analysis (P/E × EPS-growth grid) ──────────────────
        try:
            eps_base = None
            pe_used  = None
            if pe and float(pe) > 0 and price > 0:
                eps_base = price / float(pe);  pe_used = float(pe)
            elif forward_pe and float(forward_pe) > 0 and price > 0:
                eps_base = price / float(forward_pe);  pe_used = float(forward_pe)

            if eps_base and eps_base > 0:
                pe_multiples   = [12, 15, 18, 20, 22, 25]
                growth_rates   = [-0.10, 0.0, 0.05, 0.10, 0.15, 0.20]
                table: Dict[str, Dict[str, float]] = {}
                for g in growth_rates:
                    row: Dict[str, float] = {}
                    for pe_m in pe_multiples:
                        row[str(pe_m)] = round(eps_base * (1 + g) * pe_m, 2)
                    table[f"{g:+.0%}"] = row
                models["sensitivity"] = {
                    "current_eps":     round(eps_base, 2),
                    "current_pe":      round(pe_used, 1),
                    "current_price":   round(price, 2),
                    "pe_scenarios":    pe_multiples,
                    "growth_scenarios": [f"{g:+.0%}" for g in growth_rates],
                    "table":           table,
                }
            else:
                models["sensitivity"] = {"skipped": "No EPS available (missing P/E) — sensitivity not computed"}
        except Exception as exc:
            models["sensitivity"] = {"error": str(exc)}

        # ── Monte Carlo (GBM, 1 000 paths, 252 days) ──────────────────────
        try:
            if price > 0:
                rng          = np.random.default_rng(seed=42)
                N_SIMS, DAYS = 1_000, 252
                # The stock's own volatility, and the return its risk calls
                # for. A company's sales growth is not its share's return.
                measured     = (data.get("price_stats") or {}).get("volatility_60d_pct")
                annual_vol   = measured / 100 if measured else beta * 0.20
                annual_drift = ke - annual_vol ** 2 / 2
                daily_drift  = annual_drift / DAYS
                daily_vol    = annual_vol / math.sqrt(DAYS)
                shocks       = rng.normal(daily_drift, daily_vol, (N_SIMS, DAYS))
                finals       = price * np.exp(np.cumsum(shocks, axis=1))[:, -1]
                models["monte_carlo"] = {
                    "current_price":       round(price, 2),
                    "p10":                 round(float(np.percentile(finals, 10)), 2),
                    "p25":                 round(float(np.percentile(finals, 25)), 2),
                    "mean":                round(float(np.mean(finals)), 2),
                    "p75":                 round(float(np.percentile(finals, 75)), 2),
                    "p90":                 round(float(np.percentile(finals, 90)), 2),
                    "prob_above_pct":      round(float(np.mean(finals > price) * 100), 1),
                    "annual_vol_pct":      round(annual_vol * 100, 1),
                    "annual_drift_pct":    round(annual_drift * 100, 1),
                    "simulations":         N_SIMS,
                    "horizon_days":        DAYS,
                }
            else:
                models["monte_carlo"] = {"skipped": "No price available"}
        except Exception as exc:
            models["monte_carlo"] = {"error": str(exc)}

        # ── Comps (Sector Comparable Multiples) ───────────────────────────
        SECTOR_MULTIPLES: Dict[str, Dict[str, float]] = {
            "technology":              {"pe": 28.0, "pb": 7.0,  "ps": 6.0, "ev_ebitda": 22.0},
            "semiconductors":          {"pe": 25.0, "pb": 5.5,  "ps": 5.0, "ev_ebitda": 18.0},
            "software":                {"pe": 35.0, "pb": 8.0,  "ps": 8.0, "ev_ebitda": 28.0},
            "healthcare":              {"pe": 22.0, "pb": 3.5,  "ps": 2.5, "ev_ebitda": 14.0},
            "biotechnology":           {"pe": 40.0, "pb": 5.0,  "ps": 8.0, "ev_ebitda": 30.0},
            "financials":              {"pe": 13.0, "pb": 1.4,  "ps": 2.0, "ev_ebitda": 10.0},
            "banks":                   {"pe": 11.0, "pb": 1.2,  "ps": 2.0, "ev_ebitda":  9.0},
            "consumer discretionary":  {"pe": 22.0, "pb": 4.5,  "ps": 1.8, "ev_ebitda": 14.0},
            "consumer staples":        {"pe": 19.0, "pb": 5.5,  "ps": 1.5, "ev_ebitda": 13.0},
            "energy":                  {"pe": 13.0, "pb": 1.6,  "ps": 1.2, "ev_ebitda":  7.0},
            "utilities":               {"pe": 17.0, "pb": 1.8,  "ps": 1.5, "ev_ebitda": 11.0},
            "industrials":             {"pe": 20.0, "pb": 3.5,  "ps": 1.5, "ev_ebitda": 13.0},
            "real estate":             {"pe": 40.0, "pb": 2.0,  "ps": 6.0, "ev_ebitda": 18.0},
            "communication services":  {"pe": 18.0, "pb": 3.0,  "ps": 2.5, "ev_ebitda": 10.0},
            "materials":               {"pe": 16.0, "pb": 2.2,  "ps": 1.3, "ev_ebitda":  9.0},
        }

        try:
            sect_key  = sector_key(data.get("sector"), data.get("industry"), (data.get("company_facts") or {}).get("sic"))
            if sect_key is None:
                raise ValueError("sector unknown — no peer comparison")
            sect_mult = SECTOR_MULTIPLES[sect_key]
            measured  = data.get("peers") or {}
            if measured:
                sect_key  = measured["group"]
                sect_mult = {k: measured[k] for k in ("pe", "pb", "ps", "ffo") if measured.get(k)}
            comparisons: Dict[str, Any] = {}

            # Property trusts write down buildings that keep their value, so
            # they are priced on earnings before that, not on profit.
            property_ = str((data.get("company_facts") or {}).get("sic") or "") == "6798"
            f_ = data.get("company_facts") or {}
            ffo = (f_["net_income_ttm"] + f_["depreciation_ttm"]
                   if f_.get("net_income_ttm") is not None and f_.get("depreciation_ttm") is not None else None)
            if property_ and ffo and ffo > 0 and market_cap > 0 and sect_mult.get("ffo"):
                own = market_cap / ffo
                comparisons["ffo"] = {
                    "company": round(own, 1), "sector_avg": sect_mult["ffo"],
                    "premium_pct": round((own / sect_mult["ffo"] - 1) * 100, 1),
                    "implied_price": round(price * sect_mult["ffo"] / own, 2),
                    "upside_pct": round((sect_mult["ffo"] / own - 1) * 100, 1),
                }
            if pe and float(pe) > 0 and price > 0 and lasting["earnings"] > 0 and not property_ and sect_mult.get("pe"):
                c_pe   = float(pe) / lasting["earnings"]
                s_pe   = sect_mult["pe"]
                eps_c  = price / c_pe
                fair_pe = eps_c * s_pe
                comparisons["pe"] = {
                    "company": round(c_pe, 1), "sector_avg": s_pe,
                    "premium_pct": round((c_pe / s_pe - 1) * 100, 1),
                    "implied_price": round(fair_pe, 2),
                    "upside_pct": round((fair_pe / price - 1) * 100, 1),
                }
            if pb and float(pb) > 0 and price > 0 and sect_mult.get("pb"):
                c_pb   = float(pb)
                s_pb   = sect_mult["pb"]
                bvps   = price / c_pb
                fair_pb = bvps * s_pb
                comparisons["pb"] = {
                    "company": round(c_pb, 1), "sector_avg": s_pb,
                    "premium_pct": round((c_pb / s_pb - 1) * 100, 1),
                    "implied_price": round(fair_pb, 2),
                    "upside_pct": round((fair_pb / price - 1) * 100, 1),
                }
            if ps and float(ps) > 0 and price > 0 and sect_mult.get("ps"):
                c_ps   = float(ps)
                s_ps   = sect_mult["ps"]
                sps    = price / c_ps
                fair_ps = sps * s_ps
                comparisons["ps"] = {
                    "company": round(c_ps, 1), "sector_avg": s_ps,
                    "premium_pct": round((c_ps / s_ps - 1) * 100, 1),
                    "implied_price": round(fair_ps, 2),
                    "upside_pct": round((fair_ps / price - 1) * 100, 1),
                }

            models["comps"] = {
                "sector": data.get("sector") or "Unknown",
                "matched_key": sect_key, "measured": measured.get("month"),
                "sector_averages": sect_mult,
                "comparisons": comparisons,
            }
        except Exception as exc:
            models["comps"] = {"error": str(exc)}

        return models

    @staticmethod
    def _format_quant_models(models: Dict[str, Any]) -> str:
        """Summarise quantitative model outputs for the LLM prompt."""
        lines = ["=== QUANTITATIVE MODEL OUTPUTS (Python-computed) ==="]

        dcf = models.get("dcf", {})
        if dcf.get("intrinsic_value"):
            lines.append(
                f"DCF Intrinsic Value: ${dcf['intrinsic_value']:.2f} "
                f"({dcf['upside_pct']:+.1f}% vs current"
                + (f"; scaled so that the median stock is worth its price, unscaled ${dcf['uncalibrated_value']:.2f}" if dcf.get("median_stock_ratio") else "")
                + ") | "
                f"WACC {dcf['wacc_pct']}% | FCF growth {dcf['fcf_growth_pct']}% in year 1, fading to "
                f"{dcf['terminal_growth_pct']}%"
            )
        else:
            lines.append(f"DCF: {dcf.get('skipped') or dcf.get('error', 'N/A')}")

        mc = models.get("monte_carlo", {})
        if mc.get("mean"):
            lines.append(
                f"Monte Carlo (1 000 sims, 1yr): "
                f"P10=${mc['p10']} | P25=${mc['p25']} | Mean=${mc['mean']} | "
                f"P75=${mc['p75']} | P90=${mc['p90']} | "
                f"Prob>current: {mc['prob_above_pct']}% | "
                f"Vol {mc['annual_vol_pct']}% | Drift {mc['annual_drift_pct']}%"
            )
        else:
            lines.append(f"Monte Carlo: {mc.get('skipped') or mc.get('error', 'N/A')}")

        comps = models.get("comps", {})
        cmp = comps.get("comparisons", {})
        if cmp:
            parts = []
            if "ffo" in cmp:
                parts.append(f"Price / funds from operations {cmp['ffo']['company']}x vs {cmp['ffo']['sector_avg']}x → implied ${cmp['ffo']['implied_price']} ({cmp['ffo']['upside_pct']:+.1f}%)")
            if "pe" in cmp:
                parts.append(f"P/E {cmp['pe']['company']}x vs {cmp['pe']['sector_avg']}x sector → implied ${cmp['pe']['implied_price']} ({cmp['pe']['upside_pct']:+.1f}%)")
            if "pb" in cmp:
                parts.append(f"P/B {cmp['pb']['company']}x vs {cmp['pb']['sector_avg']}x → implied ${cmp['pb']['implied_price']} ({cmp['pb']['upside_pct']:+.1f}%)")
            if "ps" in cmp:
                parts.append(f"P/S {cmp['ps']['company']}x vs {cmp['ps']['sector_avg']}x → implied ${cmp['ps']['implied_price']} ({cmp['ps']['upside_pct']:+.1f}%)")
            basis = "median of its group" if comps.get("measured") else "fixed table, not live peers"
            lines.append(f"Against {comps.get('matched_key', '?')} multiples ({basis}): " + " | ".join(parts))
        else:
            lines.append(f"Comps: {comps.get('error', 'N/A')}")

        sens = models.get("sensitivity", {})
        if "current_eps" in sens:
            lines.append(
                f"Sensitivity (EPS ${sens['current_eps']} × P/E grid): "
                f"e.g. at 0% growth → P/E 15={sens['table'].get('+0%', {}).get('15', 'N/A')} | "
                f"P/E 20={sens['table'].get('+0%', {}).get('20', 'N/A')} | "
                f"P/E 25={sens['table'].get('+0%', {}).get('25', 'N/A')}"
            )

        lines.append(
            "\nUse these models as DATA POINTS to calibrate your valuation assessment and "
            "target price. Reference the most relevant models in analyst_notes."
        )
        return "\n".join(lines)

    def _validate_and_normalize(
        self,
        analysis: Dict[str, Any],
        data: MarketDataState,
        quant_models: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        # No sell calls: a stock that is not a buy is a hold.
        valid_rec_types = {"BUY", "HOLD", "STRONG_BUY"}

        if analysis.get("recommendation_type") not in valid_rec_types:
            analysis["recommendation_type"] = "HOLD"

        confidence = analysis.get("confidence_score", 50)
        if not isinstance(confidence, (int, float)) or confidence < 0 or confidence > 100:
            analysis["confidence_score"] = 50.0
        else:
            analysis["confidence_score"] = float(confidence)

        # The computed rules decide, whatever the model wrote about them.
        violated = [f"{r['rule']} ({r['detail']})" for r in data.get("rules") or [] if r["status"] == "VIOLATED"]
        written = analysis.get("hard_exclusions_triggered")
        names = [r["rule"].lower() for r in data.get("rules") or []]
        added = [str(e) for e in (written if isinstance(written, list) else [])
                 if not any(n in str(e).lower() for n in names)]
        analysis["hard_exclusions_triggered"] = violated + added
        analysis["auto_disqualified"] = bool(violated or (analysis.get("auto_disqualified") and added))
        analysis["data_completeness"] = (data.get("completeness") or {}).get("pct", 0)
        if analysis.get("entry_profile") not in ("VALUE", "MOMENTUM"):
            analysis["entry_profile"] = None

        # Enforce auto_disqualified → HOLD
        if analysis.get("auto_disqualified"):
            analysis["recommendation_type"] = "HOLD"
            if float(analysis["confidence_score"]) > 40:
                analysis["confidence_score"] = 30.0

        # Validate moat classification
        valid_moats = {"COST_MONOPOLY", "SWITCHING_COST", "NETWORK_EFFECT", "REGULATORY", "NONE"}
        if analysis.get("moat_classification") not in valid_moats:
            analysis["moat_classification"] = "NONE"

        # Ensure thesis_breakers is a list
        if not isinstance(analysis.get("thesis_breakers"), list):
            analysis["thesis_breakers"] = []

        analysis["catalyst_validation"] = check_catalyst(analysis.get("catalyst_validation"), data)

        # Compute Expected Value + Allocation recommendation from scenario analysis
        price = float(data.get("price") or 0)
        supported = supported_value(data, quant_models, analysis["entry_profile"])
        analysis["supported_value"] = supported
        analysis["required_return_pct"] = required_return_pct(data)
        analysis = self._compute_ev_and_allocation(analysis, price, supported)

        analysis["symbol"] = data["symbol"]
        analysis["analysis_timestamp"] = datetime.now(timezone.utc).isoformat()
        analysis["analyst_id"] = "fundamental_agent_v1"

        return analysis

    def _fallback_analysis(self, data: MarketDataState, error: str, quant_models: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        return {
            "recommendation_type": "HOLD",
            "confidence_score": 0.0,
            "target_price": None,
            "stop_loss": None,
            "expected_return_pct": None,
            "investment_horizon": "MEDIUM_TERM",
            "valuation_assessment": "FAIRLY_VALUED",
            "financial_health": "FAIR",
            "thesis": "Analysis unavailable due to system error.",
            "key_metrics_summary": {},
            "bull_case": "Analysis unavailable due to system error.",
            "bear_case": "Analysis unavailable due to system error.",
            "short_catalysts": [],
            "risk_factors": ["Analysis system error"],
            "catalysts": [],
            "sector_comparison": "N/A",
            "sentiment_cross_check": "N/A",
            "analyst_notes": f"Analysis failed: {error}",
            "data_completeness": 0,
            "hard_exclusions_triggered": [],
            "auto_disqualified": False,
            "moat_classification": "NONE",
            "moat_evidence": "N/A",
            "catalyst_validation": {"catalyst_score": 0},
            "scenario_analysis": {},
            "thesis_breakers": [],
            "expected_value": None,
            "expected_value_vs_current_pct": None,
            "allocation_recommendation": "HOLD",
            "suggested_weight_range": "0%",
            "symbol": data["symbol"],
            "analysis_timestamp": datetime.now(timezone.utc).isoformat(),
            "analyst_id": "fundamental_agent_v1",
            "error": error,
            "quantitative_models": quant_models or {},
        }


_fundamental_agent: Optional[FundamentalAnalystAgent] = None


def get_fundamental_agent() -> FundamentalAnalystAgent:
    global _fundamental_agent
    if _fundamental_agent is None:
        _fundamental_agent = FundamentalAnalystAgent()
    return _fundamental_agent
