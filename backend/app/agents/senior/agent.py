"""
Senior Committee Agent - הבכיר (The Senior)
The highest authority in the investment decision pipeline.
Cross-validates fundamental analysis against raw data, applies contrarian checks,
and makes the final APPROVE/REJECT decision.
"""
import asyncio
import json
from datetime import datetime, timezone
from typing import Any, Dict, Optional
import structlog

from langchain_anthropic import ChatAnthropic
from langchain_core.messages import HumanMessage, SystemMessage

from app.core.config import settings
from app.agents.evidence import (
    check_catalyst, decision_score, evidence_block, required_return_pct, supported_value, trade_problem)
from app.agents.state import MarketDataState

logger = structlog.get_logger(__name__)

#: Below this committee confidence a recommendation is not published. It was
#: 30, and the feed filled with calls the committee itself barely believed:
#: 106 BUYs, most at 50-60%, each wearing a "weak buy — small position or
#: wait" note that told the reader the system did not trust its own advice.
#: Fewer, stronger calls are worth more than many marginal ones. A call under
#: the bar is still recorded (scan log), just not shown as a recommendation.
PUBLISH_MIN_CONFIDENCE = 60

#: The scoring method. The model scores the parts; the total is added up in
#: evidence.decision_score. When the model wrote the total itself it did not
#: have to match the parts, and a breakdown worth 45 was published as 72.
CONFIDENCE_RUBRIC = """
=== HOW TO SCORE THE EVIDENCE (follow this exactly) ===
Give each part a whole number. Score the evidence, not your enthusiasm. Use the
full range: most stocks deserve small or negative numbers on most parts.

valuation: gap between the supported value and the price              -15 .. +15
quality: margins, free cash flow, debt, stability of the business     -10 .. +10
catalyst: a specific, dated event that is in the evidence               0 .. +10
  None in the evidence = 0. An ordinary earnings date = 3 at most.
agreement: statements, news, sector and price point the same way = +10;
  they conflict = -10                                                  -10 .. +10
red_flags: accounting, legal, dilution, guidance cuts                 -15 .. 0
"""

_RULES = """
ONLY THE SUPPLIED EVIDENCE: do not add figures or events from memory. "NOT
REPORTED" means unknown, not zero. The elimination rules marked VIOLATED, CLEAR
or UNKNOWN were computed from company filings and are final.

ENTRY PROFILES — a buy must fit one:
• VALUE — cheap on the supplied figures, sound finances, a dated catalyst that
  appears in the evidence. Weak recent price action is acceptable.
• MOMENTUM — an established uptrend in the PRICE BEHAVIOUR figures: above the
  50- and 200-day averages, and up over 12 months excluding the last one, with
  growing revenue and earnings. A premium valuation is acceptable when growth
  supports it.

This service does not issue sell calls. When in doubt, HOLD.
Output must be strict JSON."""

#: First, without knowing what the analyst concluded. Both are the same model,
#: and shown a ready conclusion it mostly agreed with it.
SENIOR_SYSTEM_PROMPT = """You are הבכיר (The Senior), the chair of the investment committee.

Form your own view of this stock from the evidence alone. An analyst has studied
it too; you will see that work later, and only if it matters. Ask what would have
to be true for a purchase to lose money, and whether the evidence rules it out.
That the stock reached you means only that it passed a price and volume filter.
""" + _RULES

#: Then, only when both would buy, the analyst's case is checked.
REVIEW_SYSTEM_PROMPT = """You are הבכיר (The Senior), the chair of the investment committee.

You and an analyst each concluded that this stock is a buy. Before it is
published, try to break the analyst's case:
1. Is every figure and event in it present in the evidence? One that is not came
   from memory. List it, and reject if the thesis depends on it.
2. Did the analyst miss news or a figure that argues against buying?
3. Are the scenarios plausible, and are the ranked risks real and addressed?
4. Is sentiment euphoric?
Reject when the case does not stand. You may not raise anything: this is a check.
""" + _RULES


#: Expected value has to beat the return the stock's risk calls for by this.
#: At average risk that is the +15% asked for before.
EXTRA_RETURN_PCT = 5.0
#: Of the five catalyst points. One was enough before.
MIN_CATALYST = 3

OWN_VIEW_FORMAT = CONFIDENCE_RUBRIC + """
Respond ONLY with valid JSON:
{
  "view": "BUY|STRONG_BUY|HOLD",
  "entry_profile": "VALUE|MOMENTUM|null",
  "score_parts": {"valuation": <int>, "quality": <int>, "catalyst": <int>, "agreement": <int>, "red_flags": <int>},
  "catalyst": {"primary_catalyst": "<event, or empty>", "evidence_quote": "<the headline word for word, or the earnings date>"},
  "target_price": <float or null>,
  "stop_loss": <float or null>,
  "strongest_argument_against": "<1-2 sentences>",
  "risk_assessment": "LOW|MEDIUM|HIGH|VERY_HIGH",
  "reasoning": "<3-5 sentences, citing the supplied figures>"
}"""

CHECK_FORMAT = """
Respond ONLY with valid JSON:
{
  "case_stands": true|false,
  "unsupported_claims": ["<a figure or event in the analyst's case that is not in the evidence>"],
  "missed_signals": ["<evidence against buying that the analyst did not address>"],
  "contrarian_check_result": "PASSED|WARNING|FAILED",
  "contrarian_notes": "<sentiment extremes or squeeze risk>",
  "reasoning": "<2-4 sentences for the reader: why the case stands or falls>"
}"""


class SeniorCommitteeAgent:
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
                temperature=0.0,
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
            "(BUY, STRONG_BUY, HOLD, SELL, STRONG_SELL, APPROVE, REJECT) exactly as specified. "
            "Write for an investor, not an academic: short sentences, no "
            "jargon that is not defined, and no hedging that obscures the "
            "conclusion."
        )

    async def review(
        self,
        raw_data: MarketDataState,
        fundamental_analysis: Dict[str, Any],
        news_analysis: Optional[Dict[str, Any]] = None,
        macro_analysis: Optional[Dict[str, Any]] = None,
        user_risk_context: Optional[Dict[str, Any]] = None,
        language: str = "en",
    ) -> Dict[str, Any]:
        logger.info(
            "SeniorCommitteeAgent reviewing",
            symbol=raw_data["symbol"],
            analyst_recommendation=fundamental_analysis.get("recommendation_type"),
            analyst_confidence=fundamental_analysis.get("confidence_score"),
        )

        # A computed rule already decided. No reason to pay for an opinion.
        if fundamental_analysis.get("auto_disqualified"):
            return self._finish(self._reject(
                "Excluded by a fixed rule: " + "; ".join(fundamental_analysis.get("hard_exclusions_triggered") or [])),
                raw_data, fundamental_analysis)

        llm = self._get_llm()
        if llm is None:
            logger.warning("Claude LLM unavailable (missing API key), returning safe reject", symbol=raw_data["symbol"])
            return self._safe_reject(raw_data, "ANTHROPIC_API_KEY not configured")

        from app.agents.time_context import current_date_block
        tail = current_date_block((raw_data or {}).get("fetch_timestamp")) + self._language_instruction(language)
        evidence = self._evidence_prompt(raw_data, fundamental_analysis.get("quantitative_models"),
                                         news_analysis, macro_analysis, user_risk_context)
        try:
            own = await self._ask(llm, SENIOR_SYSTEM_PROMPT + tail, evidence + OWN_VIEW_FORMAT)
            decision = self._own_decision(own, raw_data, fundamental_analysis)
            if decision["approved"]:
                check = await self._ask(llm, REVIEW_SYSTEM_PROMPT + tail,
                                        evidence + self._analyst_case(fundamental_analysis) + CHECK_FORMAT)
                self._apply_check(decision, check)
            decision = self._finish(decision, raw_data, fundamental_analysis)
            logger.info(
                "SeniorCommitteeAgent decision made",
                symbol=raw_data["symbol"],
                approved=decision.get("approved"),
                final_recommendation=decision.get("final_recommendation"),
                decision_confidence=decision.get("decision_confidence"),
            )
            return decision

        except json.JSONDecodeError as e:
            logger.error("JSON parse error in senior review", error=str(e))
            return self._safe_reject(raw_data, f"Parse error: {e}")
        except Exception as e:
            logger.error("Senior review failed", symbol=raw_data["symbol"], error=str(e))
            return self._safe_reject(raw_data, str(e))

    @staticmethod
    async def _ask(llm, system: str, prompt: str) -> Dict[str, Any]:
        response = await asyncio.get_event_loop().run_in_executor(
            None, lambda: llm.invoke([SystemMessage(content=system), HumanMessage(content=prompt)]))
        content = response.content
        if "```json" in content:
            content = content.split("```json")[1].split("```")[0].strip()
        elif "```" in content:
            content = content.split("```")[1].split("```")[0].strip()
        out = json.loads(content)
        if not isinstance(out, dict):
            raise ValueError("the committee did not answer with an object")
        return out

    @staticmethod
    def _v(value: Any, default: Any = "N/A") -> Any:
        return value if value is not None else default

    def _evidence_prompt(
        self,
        raw: MarketDataState,
        models: Optional[Dict[str, Any]],
        news: Optional[Dict[str, Any]],
        macro: Optional[Dict[str, Any]],
        risk_ctx: Optional[Dict[str, Any]],
    ) -> str:
        """Everything that was measured or reported, and nothing the analyst said."""
        from app.agents.fundamental.agent import FundamentalAnalystAgent as Analyst
        v = self._v

        def pct(value: Any, scale: float = 100) -> str:
            return "NOT REPORTED" if value is None else f"{float(value) * scale:.1f}%"

        def value_line(profile: str) -> str:
            s = supported_value(raw, models, profile)
            return f"{profile}: " + ("no source supports a value" if s is None else
                                     f"${s['value']:,.2f} ({s['upside_pct']:+.1f}%), from "
                                     + ", ".join(f"{k} ${x:,.2f}" for k, x in s["sources"].items()))

        news_items = raw.get("news_items") or []
        headlines = "\n".join(
            f"  [{(n.get('published_at') or '')[:10] or 'undated'}] [{n.get('sentiment', 0):+.2f}] {n['title']}"
            for n in news_items[:12]) or "  None"
        sentiment = raw.get("social_sentiment") or {}
        sentiment_text = (f"{sentiment.get('score', 0):+.2f} (-1 to +1), {sentiment['mentions']:,} mentions"
                          if sentiment.get("mentions") else "NOT REPORTED")

        news_section = ""
        if news and not news.get("skipped_reason"):
            news_section = f"""
=== NEWS DIGEST (written from the headlines above) ===
{news.get('dominant_narrative', 'N/A')}
Direction: {news.get('overall_direction', 'N/A')} | Impact: {news.get('overall_market_impact', 'N/A')}
Red flags: {', '.join(news.get('red_flags') or []) or 'None'}
"""
        macro_section = ""
        if macro and not macro.get("skipped_reason"):
            macro_section = f"""
=== ECONOMY ===
{macro.get('real_time_macro_summary', 'NOT REPORTED')}
"""
        risk_section = ""
        if risk_ctx:
            risk_section = f"""
=== FUND RISK CONTEXT ===
Risk profile: {risk_ctx.get('risk_profile', 'MODERATE')} | Exposure to {raw['symbol']}: {risk_ctx.get('current_exposure_pct', 0):.1f}%
"""
        return f"""Judge {raw['symbol']} ({raw['exchange']}).

{evidence_block(raw)}

=== RATIOS ===
Price: {v(raw.get('price'))} | 52-week range: {v(raw.get('fifty_two_week_low'))}–{v(raw.get('fifty_two_week_high'))}
P/E: {v(raw.get('pe_ratio'), 'NOT REPORTED')} | Forward P/E: {v(raw.get('forward_pe'), 'NOT REPORTED')} | P/B: {v(raw.get('price_to_book'), 'NOT REPORTED')} | P/S: {v(raw.get('price_to_sales'), 'NOT REPORTED')}
Operating margin: {pct(raw.get('operating_margin'))} | ROE: {pct(raw.get('roe'))} | Debt/equity: {pct(raw.get('debt_to_equity'), 1)} | Beta: {v(raw.get('beta'), 'NOT REPORTED')}
Short interest: {pct(raw.get('short_interest'))} | Sector: {v(raw.get('sector'), 'NOT REPORTED')}

=== SUPPORTED VALUE (computed) ===
{value_line('VALUE')}
{value_line('MOMENTUM')}
Return a stock of this risk should give in a year: {required_return_pct(raw):.1f}%

{Analyst._format_quant_models(models) if models else ''}

=== EARNINGS ===
{Analyst._format_earnings(raw.get('earnings_data') or {})}
Next earnings date: {v((raw.get('earnings_data') or {}).get('earnings_date'), 'NOT REPORTED')}

=== INSIDER ACTIVITY AND FILINGS (SEC) ===
{Analyst._format_insider_activity(raw.get('insider_activity'))}
{Analyst._format_sec_filings(raw.get('sec_filings'))}

=== SENTIMENT ===
{sentiment_text}

=== HEADLINES ===
{headlines}
{news_section}{macro_section}{risk_section}
"""

    def _analyst_case(self, analysis: Dict[str, Any]) -> str:
        v = self._v
        scenario = analysis.get("scenario_analysis") or {}
        scenarios = "\n".join(
            f"{name.upper()} ({s.get('probability_pct', '?')}%): {s.get('trigger', 'N/A')} → ${s.get('price_target', 'N/A')}"
            for name, s in ((n, scenario.get(n) or {}) for n in ("bull", "base", "bear")))
        breakers = "\n".join(
            f"#{b.get('rank', '?')}: {b.get('risk', 'N/A')} — {b.get('probability_pct', '?')}% likely, impact {b.get('impact_pct', '?')}%"
            for b in (analysis.get("thesis_breakers") or [])[:3] if isinstance(b, dict))
        cat = analysis.get("catalyst_validation") or {}
        return f"""
=== THE ANALYST'S CASE ===
{analysis.get('recommendation_type')} | Profile: {analysis.get('entry_profile') or 'none declared'}
Target: {analysis.get('target_price') or 'Not set'} | Stop: {analysis.get('stop_loss') or 'Not set'}
Thesis: {v(analysis.get('thesis'))}
Bull case: {v(analysis.get('bull_case'))}
Bear case: {v(analysis.get('bear_case'))}
Moat: {v(analysis.get('moat_classification'))} — {v(analysis.get('moat_evidence'))}
Catalyst: {v(cat.get('primary_catalyst'))} (found in the evidence: {'yes' if cat.get('in_evidence') else 'NO'})
Notes: {v(analysis.get('analyst_notes'))}
Scenarios:
{scenarios}
Risks:
{breakers or 'None listed'}
"""

    @staticmethod
    def _reject(reason: str, **extra: Any) -> Dict[str, Any]:
        return {"approved": False, "final_recommendation": "HOLD", "decision_confidence": 0.0,
                "rejection_reasoning": reason, "approval_reasoning": "", **extra}

    def _own_decision(self, own: Dict[str, Any], raw: MarketDataState, analysis: Dict[str, Any]) -> Dict[str, Any]:
        """The chair's own view, scored and gated in code. Approved here means
        only that the analyst's case is worth checking."""
        models = analysis.get("quantitative_models")
        profile = analysis.get("entry_profile")
        mine = own.get("entry_profile") if own.get("entry_profile") in ("VALUE", "MOMENTUM") else None
        supported = supported_value(raw, models, profile or mine)
        catalyst = check_catalyst(own.get("catalyst"), raw)
        scored = decision_score(own.get("score_parts"), raw, supported, catalyst)
        if scored is None:
            raise ValueError("the committee returned no usable score")

        reasoning = str(own.get("reasoning") or "")
        out = self._reject("", decision_confidence=scored["score"], confidence_breakdown=scored["parts"],
                           own_view=own.get("view"), own_reasoning=reasoning,
                           strongest_argument_against=own.get("strongest_argument_against"),
                           senior_notes=reasoning, risk_assessment=own.get("risk_assessment") or "MEDIUM")
        buys = ("BUY", "STRONG_BUY")
        if own.get("view") not in buys:
            out["rejection_reasoning"] = f"The committee would not buy it: {reasoning}"
            return out
        if analysis.get("recommendation_type") not in buys:
            out["rejection_reasoning"] = f"The analyst would not buy it: {analysis.get('thesis') or 'no thesis'}"
            return out

        numbers = lambda *xs: [float(x) for x in xs if isinstance(x, (int, float)) and not isinstance(x, bool) and x > 0]  # noqa: E731
        targets = numbers(own.get("target_price"), analysis.get("target_price"), (supported or {}).get("value"))
        stops = numbers(own.get("stop_loss")) or numbers(analysis.get("stop_loss"))
        target = min(targets) if targets and supported else None
        stop = stops[0] if stops else None
        problem = self._failed_gate(analysis, raw, supported) or trade_problem(raw, target, stop)
        if problem:
            out["rejection_reasoning"] = f"{problem}. {reasoning}"
            return out
        if scored["score"] < PUBLISH_MIN_CONFIDENCE:
            out["below_publication_bar"] = True
            out["rejection_reasoning"] = (
                f"The confidence ({scored['score']:.0f}%) is below the bar for publishing ({PUBLISH_MIN_CONFIDENCE}%): "
                f"the analysis leans positive, but not convincingly enough. {reasoning}")
            return out
        price = float(raw["price"])
        out.update(approved=True, rejection_reasoning="", approval_reasoning=reasoning,
                   final_recommendation="STRONG_BUY" if own["view"] == analysis["recommendation_type"] == "STRONG_BUY" else "BUY",
                   final_target_price=round(target, 2), final_stop_loss=round(stop, 2),
                   expected_return_pct=round((target / price - 1) * 100, 1))
        return out

    @staticmethod
    def _apply_check(decision: Dict[str, Any], check: Dict[str, Any]) -> None:
        """The check can only take away."""
        unsupported = [str(x) for x in check.get("unsupported_claims") or []]
        decision.update(unsupported_claims=unsupported, missed_signals=check.get("missed_signals") or [],
                        contrarian_check_result=check.get("contrarian_check_result") or "WARNING",
                        contrarian_notes=check.get("contrarian_notes") or "")
        if check.get("case_stands") is True:
            decision["approval_reasoning"] = str(check.get("reasoning") or decision["approval_reasoning"])
            decision["senior_notes"] = f"{decision['own_reasoning']}\n\n{check.get('reasoning') or ''}".strip()
            return
        decision.update(approved=False, final_recommendation="HOLD", approval_reasoning="",
                        rejection_reasoning="The analyst's case did not stand: " + str(check.get("reasoning") or "")
                        + (f" Not in the evidence: {'; '.join(unsupported)}" if unsupported else ""))

    @staticmethod
    def _failed_gate(analysis: Dict[str, Any], raw: MarketDataState, supported: Optional[Dict[str, Any]]) -> Optional[str]:
        """Why a buy may not be approved whatever the committee says."""
        if analysis.get("entry_profile") is None:
            return "Fits neither the value nor the momentum profile"
        if supported is None:
            return "No independent source supports a value above the price"
        ev = analysis.get("expected_value_vs_current_pct")
        if ev is None:
            return "No expected value: the scenarios are incomplete"
        need = required_return_pct(raw) + EXTRA_RETURN_PCT
        if ev < need:
            return f"The supported expected value is {ev:+.1f}% against the price, below the required {need:+.1f}%"
        if analysis["entry_profile"] == "VALUE":
            cat = analysis.get("catalyst_validation") or {}
            if (cat.get("catalyst_score") or 0) < MIN_CATALYST or not cat.get("is_dated"):
                return "No dated catalyst that appears in the evidence"
        else:
            p = raw.get("price_stats") or {}
            if min(p.get("vs_ma50_pct", -1), p.get("vs_ma200_pct", -1), p.get("return_12m_skip_last_month_pct", -1)) <= 0:
                return "Called momentum, but the price is not in an established uptrend"
        return None

    def _finish(self, decision: Dict[str, Any], raw: MarketDataState, analysis: Dict[str, Any]) -> Dict[str, Any]:
        """Fields the rest of the system reads."""
        for k, d in (("final_target_price", None), ("final_stop_loss", None), ("expected_return_pct", None),
                     ("senior_notes", ""), ("missed_signals", []), ("contrarian_notes", "")):
            decision.setdefault(k, d)
        decision.update(
            expected_value=analysis.get("expected_value"),
            expected_value_vs_current_pct=analysis.get("expected_value_vs_current_pct"),
            allocation_recommendation=analysis.get("allocation_recommendation", "HOLD") if decision["approved"] else "HOLD",
            suggested_weight_range=analysis.get("suggested_weight_range", "0%") if decision["approved"] else "0%",
            moat_classification=analysis.get("moat_classification", "NONE"),
            catalyst_score=(analysis.get("catalyst_validation") or {}).get("catalyst_score", 0),
            thesis_breakers=analysis.get("thesis_breakers") or [],
            scenario_analysis=analysis.get("scenario_analysis") or {},
            hard_exclusions_triggered=analysis.get("hard_exclusions_triggered") or [],
            symbol=raw["symbol"], analyst_recommendation=analysis.get("recommendation_type"),
            review_agent="senior_committee_v2", review_timestamp=datetime.now(timezone.utc).isoformat())
        return decision

    def _safe_reject(self, raw: MarketDataState, error: str) -> Dict[str, Any]:
        return {
            "approved": False,
            "final_recommendation": "HOLD",
            "decision_confidence": 0.0,
            "final_target_price": None,
            "final_stop_loss": None,
            "expected_return_pct": None,
            "approval_reasoning": "",
            "rejection_reasoning": f"System error during review: {error}",
            "analyst_feedback": "Please retry the analysis.",
            "contrarian_check_result": "FAILED",
            "contrarian_notes": "Unable to perform check due to error.",
            "risk_assessment": "HIGH",
            "missed_signals": [],
            "short_squeeze_risk": "MEDIUM",
            "senior_notes": f"Review failed with error: {error}",
            "data_quality_sufficient": False,
            "recommended_position_size_pct": 0.0,
            "expected_value": None,
            "expected_value_vs_current_pct": None,
            "allocation_recommendation": "HOLD",
            "suggested_weight_range": "0%",
            "moat_classification": "NONE",
            "catalyst_score": 0,
            "thesis_breakers": [],
            "scenario_analysis": {},
            "hard_exclusions_triggered": [],
            "symbol": raw["symbol"],
            "analyst_recommendation": None,
            "review_agent": "senior_committee_v1",
            "review_timestamp": datetime.now(timezone.utc).isoformat(),
            "error": error,
        }


_senior_agent: Optional[SeniorCommitteeAgent] = None


def get_senior_agent() -> SeniorCommitteeAgent:
    global _senior_agent
    if _senior_agent is None:
        _senior_agent = SeniorCommitteeAgent()
    return _senior_agent
