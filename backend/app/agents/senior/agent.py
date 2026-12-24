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
from app.agents.evidence import evidence_block
from app.agents.state import MarketDataState

logger = structlog.get_logger(__name__)

#: Below this committee confidence a recommendation is not published. It was
#: 30, and the feed filled with calls the committee itself barely believed:
#: 106 BUYs, most at 50-60%, each wearing a "weak buy — small position or
#: wait" note that told the reader the system did not trust its own advice.
#: Fewer, stronger calls are worth more than many marginal ones. A call under
#: the bar is still recorded (scan log), just not shown as a recommendation.
PUBLISH_MIN_CONFIDENCE = 60

#: The scoring method given to the committee for decision_confidence. Without
#: one the number was a feeling: it clustered between 50 and 65 whatever the
#: stock, so it could not separate a strong call from a marginal one. The
#: bar is deliberately NOT mentioned to the model — a committee told "60 gets
#: published" learns to answer 61.
CONFIDENCE_RUBRIC = """
=== HOW TO SCORE decision_confidence (follow this exactly) ===
Start at 50 and adjust, then clamp to 0-100. Score the evidence, not your
enthusiasm. Most stocks should land between 40 and 70; above 80 is rare.

1. Valuation margin (expected value / target vs price, risk-reward):  -15 .. +15
   +15 only with a large, well-supported gap and reward >= 2.5x the risk.
2. Business quality and balance sheet (margins, FCF, debt, moat):     -10 .. +10
3. Catalyst: a specific, dated event that can move the price within
   the investment horizon. None identifiable = 0.                      0 .. +10
4. Agreement of the evidence: fundamentals, news, sentiment, macro and
   the price trend all point the same way = +10; they conflict = -10. -10 .. +10
5. Data completeness: key figures missing or stale.                    -10 .. 0
6. Red flags: accounting, legal, dilution, guidance cuts, squeeze risk. -15 .. 0

Report each component in "confidence_breakdown" so the score can be checked.
"""

SENIOR_SYSTEM_PROMPT = """You are הבכיר (The Senior), the chair of the investment committee.

You are the FINAL DECISION MAKER on whether an analyst's view is published. You receive:
1. The evidence: price behaviour, filed financial statements, computed elimination rules, ratios, news
2. The analyst's conclusion

Read the evidence first and form your own view before weighing the analyst's.
Ask what would have to be true for this to lose money, and whether the evidence
rules it out.

Your responsibilities:
1. CROSS-VALIDATE: is each claim the analyst makes supported by the evidence? A
   figure or event that is not in the evidence came from memory. Disregard it, and
   reject if the thesis depends on it.
2. CATALYST VALIDATION: specific, dated, quantifiable, verifiable, not priced in —
   and present in the supplied news, filings or earnings date
3. SCENARIO SANITY CHECK: are the Bull/Base/Bear scenarios and probabilities plausible?
4. THESIS BREAKERS: are the ranked risks adequately addressed?
5. SIGNAL AUDIT: was any critical news missed?
6. CONTRARIAN CHECK: is sentiment euphoric or panicked?
7. FINAL DECISION: APPROVE or REJECT

ONLY THE SUPPLIED EVIDENCE: do not add figures or events from memory. "NOT
REPORTED" means unknown, not zero.

The elimination rules marked VIOLATED, CLEAR or UNKNOWN were computed from
company filings and are final.

ALSO REJECT WHEN:
✗ Bear case downside > 50% with probability > 30%, unless the thesis is exceptional
✗ The buy fits neither entry profile below

ENTRY PROFILES — judge the stock by the profile the analyst declared:
• VALUE — cheap on the supplied figures, sound finances, a dated catalyst. Weak
  recent price action is acceptable.
• MOMENTUM — an established uptrend in the PRICE BEHAVIOUR figures, with growing
  revenue and earnings. A premium valuation is acceptable when growth supports it.

This service does not issue sell calls. The answer is BUY, STRONG_BUY or HOLD.

You have VETO POWER. "When in doubt, HOLD" is your fallback.
Output must be strict JSON."""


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
                temperature=0.1,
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

        prompt = self._build_review_prompt(raw_data, fundamental_analysis, user_risk_context, news_analysis, macro_analysis)

        llm = self._get_llm()
        if llm is None:
            logger.warning("Claude LLM unavailable (missing API key), returning safe reject", symbol=raw_data["symbol"])
            return self._safe_reject(raw_data, "ANTHROPIC_API_KEY not configured")

        from app.agents.time_context import current_date_block
        system_content = (
            SENIOR_SYSTEM_PROMPT
            + current_date_block((raw_data or {}).get("fetch_timestamp"))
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

            decision = json.loads(content)
            decision = self._validate_decision(decision, raw_data, fundamental_analysis)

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
    def _v(value: Any, default: Any = "N/A") -> Any:
        return value if value is not None else default

    def _build_review_prompt(
        self,
        raw: MarketDataState,
        analysis: Dict[str, Any],
        risk_ctx: Optional[Dict[str, Any]],
        news_analysis: Optional[Dict[str, Any]] = None,
        macro_analysis: Optional[Dict[str, Any]] = None,
    ) -> str:
        sentiment = raw.get("social_sentiment") or {}
        earnings = raw.get("earnings_data") or {}
        news_items = raw.get("news_items", [])

        strong_news = [n for n in news_items if abs(n.get("sentiment", 0)) > 0.5]
        news_flags = "\n".join([
            f"  [{'+' if n.get('sentiment',0) > 0 else ''}{n.get('sentiment',0):.2f}] {n['title']}"
            for n in strong_news[:5]
        ])

        analyst_rec = analysis.get("recommendation_type", "HOLD")
        analyst_conf = analysis.get("confidence_score", 0)
        target = analysis.get("target_price")
        stop_loss = analysis.get("stop_loss")

        sent_score = sentiment.get("score", 0)
        sentiment_direction = "BULLISH" if sent_score > 0.2 else "BEARISH" if sent_score < -0.2 else "NEUTRAL"
        rec_direction = "BUY" if "BUY" in analyst_rec else "HOLD"

        sentiment_divergence = ""
        if rec_direction == "BUY" and sentiment_direction == "BEARISH":
            sentiment_divergence = "⚠️ DIVERGENCE: Analyst recommends BUY but sentiment is BEARISH"
        elif sent_score > 0.7:
            sentiment_divergence = "⚠️ WARNING: Extreme positive sentiment — possible euphoria/bubble"
        elif sent_score < -0.7:
            sentiment_divergence = "⚠️ WARNING: Extreme negative sentiment — possible panic opportunity"

        # One checklist per profile. A single one asked every buy, momentum
        # included, to be cheaper than its sector on two measures.
        profile = analysis.get("entry_profile")
        checklist = {
            "VALUE": """□ Cheap on at least two of the supplied valuation figures
□ Free cash flow and balance sheet are sound in the filed statements
□ A dated catalyst that appears in the evidence""",
            "MOMENTUM": """□ Above the 50- and 200-day averages, and up over 12 months excluding the last one
□ Revenue and earnings are growing in the filed statements
□ The price is not far stretched above its averages, and sentiment is not euphoric""",
        }.get(profile, "□ No profile was declared: a buy cannot be approved")
        checklist = f"""
=== CHECKLIST ({profile or 'NO PROFILE'} ENTRY) ===
{checklist}
□ The stop is below the price, and the reward is at least twice the risk
"""

        risk_section = ""
        if risk_ctx:
            risk_section = f"""
=== FUND RISK CONTEXT ===
Fund Risk Profile: {risk_ctx.get('risk_profile', 'MODERATE')}
Current Exposure to {raw['symbol']}: {risk_ctx.get('current_exposure_pct', 0):.1f}%
Max Allowed Single Position: {risk_ctx.get('max_single_asset_pct', 3):.1f}%
"""

        # Format GPT news analysis for senior
        news_section = ""
        if news_analysis and not news_analysis.get("skipped_reason"):
            news_section = f"""
=== GPT NEWS INTELLIGENCE (Direct from News Analyst) ===
Dominant Narrative: {news_analysis.get('dominant_narrative', 'N/A')}
Overall Impact: {news_analysis.get('overall_market_impact', 'N/A')} / Direction: {news_analysis.get('overall_direction', 'N/A')}
Sentiment-News Alignment: {news_analysis.get('sentiment_news_alignment', 'N/A')}
Hidden Signals: {', '.join(news_analysis.get('hidden_signals') or []) or 'None'}
Red Flags: {', '.join(news_analysis.get('red_flags') or []) or 'None'}
Opportunities: {', '.join(news_analysis.get('opportunities') or []) or 'None'}
News Quality Score: {news_analysis.get('news_quality_score', 0)}/100
"""

        # Format Gemini macro analysis for senior
        macro_section = ""
        if macro_analysis and not macro_analysis.get("skipped_reason"):
            macro_section = f"""
=== GEMINI MACRO INTELLIGENCE (Direct from Macro Analyst) ===
Sector Outlook: {macro_analysis.get('sector_outlook', 'N/A')} — {macro_analysis.get('sector_trend', 'N/A')}
Macro Environment: {macro_analysis.get('macro_environment', 'N/A')}
Macro Impact on Stock: {macro_analysis.get('macro_impact_on_stock', 'N/A')}
Competitive Position: {macro_analysis.get('competitive_position', 'N/A')} — {macro_analysis.get('competitive_notes', 'N/A')}
Regulatory Risk: {macro_analysis.get('regulatory_risk', 'N/A')} — {macro_analysis.get('regulatory_notes', 'N/A')}
Analyst Consensus Trend: {macro_analysis.get('analyst_consensus_trend', 'N/A')}
Key Macro Risks: {', '.join(macro_analysis.get('key_macro_risks') or []) or 'None'}
Key Macro Catalysts: {', '.join(macro_analysis.get('key_macro_catalysts') or []) or 'None'}
Real-Time Macro: {macro_analysis.get('real_time_macro_summary', 'Not available')}
"""

        # Format scenario analysis
        scenario = analysis.get("scenario_analysis") or {}
        bull_s = scenario.get("bull") or {}
        base_s = scenario.get("base") or {}
        bear_s = scenario.get("bear") or {}
        scenario_text = ""
        if bull_s and base_s and bear_s:
            scenario_text = f"""
=== SCENARIO ANALYSIS (Analyst) ===
BULL  ({bull_s.get('probability_pct', '?')}%): {bull_s.get('trigger', 'N/A')} → ${bull_s.get('price_target', 'N/A')} (+{bull_s.get('upside_pct', 'N/A')}%) in {bull_s.get('timeline_months', '?')}M
BASE  ({base_s.get('probability_pct', '?')}%): {base_s.get('trigger', 'N/A')} → ${base_s.get('price_target', 'N/A')} ({base_s.get('upside_pct', 'N/A')}%) in {base_s.get('timeline_months', '?')}M
BEAR  ({bear_s.get('probability_pct', '?')}%): {bear_s.get('trigger', 'N/A')} → ${bear_s.get('price_target', 'N/A')} ({bear_s.get('downside_pct', 'N/A')}%) in {bear_s.get('timeline_months', '?')}M
Probability-Weighted EV: ${analysis.get('expected_value', 'N/A')} ({analysis.get('expected_value_vs_current_pct', 'N/A')}% vs current)
"""

        # Format thesis breakers
        breakers = analysis.get("thesis_breakers") or []
        breakers_text = ""
        if breakers:
            breakers_text = "\n=== THESIS BREAKERS (Analyst Ranked) ===\n"
            for b in breakers[:3]:
                breakers_text += (
                    f"#{b.get('rank', '?')}: {b.get('risk', 'N/A')} — "
                    f"P={b.get('probability_pct', '?')}% × Impact={b.get('impact_pct', '?')}% → "
                    f"Risk-Adj Cost: {b.get('risk_adjusted_cost_pct', '?')}%\n"
                )

        # Format hard exclusions
        exclusions = analysis.get("hard_exclusions_triggered") or []
        auto_disq = analysis.get("auto_disqualified", False)
        exclusions_text = ""
        if auto_disq or exclusions:
            exclusions_text = f"\n=== ⚠ HARD EXCLUSION ALERT ===\nAUTO_DISQUALIFIED: {auto_disq}\n"
            for excl in exclusions:
                exclusions_text += f"  • {excl}\n"

        # Format catalyst validation
        cat_val = analysis.get("catalyst_validation") or {}
        catalyst_text = ""
        if cat_val:
            catalyst_text = (
                f"\n=== CATALYST VALIDATION ===\n"
                f"Primary: {cat_val.get('primary_catalyst', 'N/A')}\n"
                f"Score: {cat_val.get('catalyst_score', 0)}/5 "
                f"[Specific:{cat_val.get('is_specific')} | Dated:{cat_val.get('is_dated')} | "
                f"Quantified:{cat_val.get('is_quantified')} | Verifiable:{cat_val.get('is_verifiable')} | "
                f"Not Priced In:{cat_val.get('not_priced_in')}]\n"
                f"Expected Date: {cat_val.get('expected_date', 'N/A')} | "
                f"Impact: {cat_val.get('quantified_impact', 'N/A')}\n"
            )

        # Moat info
        moat_text = (
            f"\nMoat: {analysis.get('moat_classification', 'N/A')} — "
            f"{analysis.get('moat_evidence', 'N/A')}\n"
            f"Allocation Recommended: {analysis.get('allocation_recommendation', 'N/A')} "
            f"({analysis.get('suggested_weight_range', 'N/A')})\n"
        )

        v = self._v

        def pct(value: Any, scale: float = 100) -> str:
            return "NOT REPORTED" if value is None else f"{float(value) * scale:.1f}%"

        def money(value: Any) -> str:
            return f"${value:,.0f}" if value else "NOT REPORTED"

        prompt = f"""Review this investment recommendation for {raw['symbol']} ({raw['exchange']}).

{evidence_block(raw)}

{checklist}{exclusions_text}
=== ANALYST RECOMMENDATION ===
Recommendation: {analyst_rec}
Entry profile: {profile or 'none declared'} | Valuation: {v(analysis.get('valuation_assessment'), 'N/A')}
Confidence: {analyst_conf}/100
Target Price: {target or 'Not set'}
Stop Loss: {stop_loss or 'Not set'}
Expected Return: {v(analysis.get('expected_return_pct'), 'N/A')}%
Investment Horizon: {v(analysis.get('investment_horizon'), 'N/A')}
{moat_text}
Thesis: {v(analysis.get('thesis'), 'N/A')}

Bull Case: {v(analysis.get('bull_case'), 'N/A')}
Bear Case: {v(analysis.get('bear_case'), 'N/A')}
Short Catalysts: {', '.join(analysis.get('short_catalysts') or [])}
Risk Factors: {', '.join(analysis.get('risk_factors') or [])}
Sentiment Cross-Check: {v(analysis.get('sentiment_cross_check'), 'N/A')}
Analyst Notes: {v(analysis.get('analyst_notes'), 'N/A')}
{scenario_text}{breakers_text}{catalyst_text}

=== RAW MARKET DATA ===
Price: {v(raw.get('price'), 'N/A')} | 52W Range: {v(raw.get('fifty_two_week_low'), 'N/A')}–{v(raw.get('fifty_two_week_high'), 'N/A')}
Market Cap: {money(raw.get('market_cap'))}
P/E: {v(raw.get('pe_ratio'), 'N/A')} | Forward P/E: {v(raw.get('forward_pe'), 'N/A')}
Revenue Growth: {pct(raw.get('revenue_growth'))} | Earnings Growth: {pct(raw.get('earnings_growth'))}
Debt/Equity: {pct(raw.get('debt_to_equity'), 1)} | Beta: {v(raw.get('beta'), 'NOT REPORTED')}
Short Interest: {pct(raw.get('short_interest'))} | Institutional Ownership: {pct(raw.get('institutional_ownership'))}

=== SENTIMENT ===
{f'{sent_score:+.2f} [{sentiment_direction}], ' + format(sentiment['mentions'], ',') + ' mentions' if sentiment.get('mentions') else 'NOT REPORTED'}
{sentiment_divergence}

=== HIGH-IMPACT NEWS (Raw) ===
{news_flags if news_flags else 'No strongly-biased news found'}
Total News Analyzed: {len(news_items)}
{news_section}{macro_section}{risk_section}

{CONFIDENCE_RUBRIC}
Respond ONLY with valid JSON:
{{
  "approved": true|false,
  "final_recommendation": "BUY|STRONG_BUY|HOLD",
  "decision_confidence": 0-100,
  "confidence_breakdown": {{"valuation": <int>, "quality": <int>, "catalyst": <int>, "agreement": <int>, "data": <int>, "red_flags": <int>}},
  "final_target_price": <float or null>,
  "final_stop_loss": <float or null>,
  "expected_return_pct": <float>,
  "approval_reasoning": "<why you approved>",
  "rejection_reasoning": "<if rejected: specific issues>",
  "analyst_feedback": "<actionable feedback if rejected>",
  "contrarian_check_result": "PASSED|WARNING|FAILED",
  "contrarian_notes": "<notes on sentiment extremes or squeeze risk>",
  "risk_assessment": "LOW|MEDIUM|HIGH|VERY_HIGH",
  "missed_signals": ["<signal1>"],
  "short_squeeze_risk": "LOW|MEDIUM|HIGH",
  "senior_notes": "<comprehensive decision notes>",
  "data_quality_sufficient": true|false,
  "recommended_position_size_pct": <0-5 float>,
  "review_timestamp": "{datetime.now(timezone.utc).isoformat()}"
}}"""

        return prompt

    @staticmethod
    def _failed_gate(analysis: Dict[str, Any]) -> Optional[str]:
        """Why a buy may not be approved whatever the committee says."""
        ev = analysis.get("expected_value_vs_current_pct")
        if ev is None:
            return "No expected value: the scenarios are incomplete"
        if ev < 15:
            return f"Expected value is {ev:+.1f}% against the price, below the required +15%"
        if not (analysis.get("catalyst_validation") or {}).get("catalyst_score"):
            return "No validated catalyst"
        if analysis.get("entry_profile") is None:
            return "Fits neither the value nor the momentum profile"
        return None

    def _validate_decision(
        self,
        decision: Dict[str, Any],
        raw: MarketDataState,
        analysis: Dict[str, Any],
    ) -> Dict[str, Any]:
        if not isinstance(decision.get("approved"), bool):
            decision["approved"] = False

        valid_types = {"BUY", "HOLD", "STRONG_BUY"}
        if decision.get("final_recommendation") not in valid_types:
            decision["final_recommendation"] = "HOLD"

        conf = decision.get("decision_confidence", 50)
        if not isinstance(conf, (int, float)) or conf < 0 or conf > 100:
            decision["decision_confidence"] = 50.0
        else:
            decision["decision_confidence"] = float(conf)

        # Hard gate: auto_disqualified from fundamental agent → immediate reject
        if analysis.get("auto_disqualified"):
            decision["approved"] = False
            decision["final_recommendation"] = "HOLD"
            exclusions = analysis.get("hard_exclusions_triggered") or []
            decision["rejection_reasoning"] = (
                "HARD EXCLUSION TRIGGERED: Fundamental analyst flagged auto_disqualified=true. "
                f"Exclusions: {'; '.join(exclusions)}. "
                "Senior committee cannot approve a disqualified stock."
            )
            decision["decision_confidence"] = 0.0

        # The gates that used to be a request to the model, checked here.
        elif decision["approved"] and "BUY" in decision["final_recommendation"] and (gate := self._failed_gate(analysis)):
            decision["approved"] = False
            decision["final_recommendation"] = "HOLD"
            decision["rejection_reasoning"] = f"{gate}. {decision.get('rejection_reasoning') or ''}".strip()

        # Publication bar: approved, but not convincingly enough to publish.
        elif decision["approved"] and decision["decision_confidence"] < PUBLISH_MIN_CONFIDENCE:
            decision["approved"] = False
            decision["below_publication_bar"] = True
            decision["rejection_reasoning"] = (
                f"הביטחון ({decision['decision_confidence']:.0f}%) מתחת לרף הפרסום "
                f"({PUBLISH_MIN_CONFIDENCE}%) — הניתוח נוטה ל-{decision.get('final_recommendation')}, "
                f"אבל לא באופן משכנע מספיק כדי להמליץ. "
                + (decision.get("rejection_reasoning") or "")
            ).strip()

        # Pass through scenario analysis and allocation info from fundamental analyst
        decision["expected_value"] = analysis.get("expected_value")
        decision["expected_value_vs_current_pct"] = analysis.get("expected_value_vs_current_pct")
        decision["allocation_recommendation"] = analysis.get("allocation_recommendation", "HOLD")
        decision["suggested_weight_range"] = analysis.get("suggested_weight_range", "0%")
        decision["moat_classification"] = analysis.get("moat_classification", "NONE")
        decision["catalyst_score"] = (analysis.get("catalyst_validation") or {}).get("catalyst_score", 0)
        decision["thesis_breakers"] = analysis.get("thesis_breakers") or []
        decision["scenario_analysis"] = analysis.get("scenario_analysis") or {}
        decision["hard_exclusions_triggered"] = analysis.get("hard_exclusions_triggered") or []

        decision["symbol"] = raw["symbol"]
        decision["analyst_recommendation"] = analysis.get("recommendation_type")
        decision["review_agent"] = "senior_committee_v1"
        if "review_timestamp" not in decision:
            decision["review_timestamp"] = datetime.now(timezone.utc).isoformat()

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
