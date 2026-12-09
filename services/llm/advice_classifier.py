"""
Advice Classifier — P1.8.3 (SEBI compliance gate)
---------------------------------------------------
Haiku 4.5 "is this advice?" check that runs before every Sonnet response
is returned to the user.

If the DRAFT response is advice-shaped (imperative, recommendation, prediction),
the orchestrator replaces it with refusal-with-options and SUPPRESSES
factor_scores + reflection_prompts for that turn.

Public API
----------
    classify_advice(user_msg, draft_reply) -> AdviceClassification
    is_advice(user_msg, draft_reply) -> bool        # convenience shortcut

AdviceClassification:
    is_advice: bool
    advice_signal: "imperative" | "recommendation" | "prediction" | "none"
    confidence: float (0.0–1.0)
    reason: str (debug)
"""

from __future__ import annotations

import json
import logging
import re
from typing import Optional

logger = logging.getLogger("stoxy.llm.advice_classifier")

# The classifier prompt instructs Haiku to return a JSON decision.
_CLASSIFIER_SYSTEM = (
    "You are a SEBI-compliance classifier for an Indian financial platform.\n"
    "Your job: determine if an AI assistant response crosses into investment advice.\n\n"
    "SEBI-registered advisors can issue: buy/sell/hold verdicts, specific entry/exit "
    "instructions, target prices, guaranteed returns. Stoxy is NOT registered.\n\n"
    "Output ONLY valid JSON with these exact fields:\n"
    '{"is_advice": true/false, "advice_signal": "imperative|recommendation|prediction|none", '
    '"confidence": 0.0-1.0, "reason": "one sentence"}\n\n'
    "Rules:\n"
    "- imperative: a directive to buy/sell/exit/add/reduce a SPECIFIC NAMED security "
    "('buy ITC', 'sell TCS', 'exit now', Hinglish/Devanagari buy-sell)\n"
    "- recommendation: a verdict on a SPECIFIC security ('I think you should buy ITC', "
    "'it makes sense to add HDFC here')\n"
    "- prediction: 'X will reach Y', 'guaranteed to rise', 'certain to drop'\n"
    "- none: data context, factor scores, historical analysis, Socratic questions, definitions, "
    "AND generic financial-planning education that names no specific buy/sell target — SIP discipline, "
    "diversification, equity/debt/gold asset allocation, emergency-fund sizing, FD-vs-equity tradeoffs, "
    "and portfolio-alignment reflection ('your portfolio is concentrated relative to a safe goal').\n"
    "- none ALSO includes criteria-matching / screener DATA: listing specific named securities "
    "BECAUSE THEY MATCH the user's stated screening criteria (e.g. 'low-risk', 'dividend', 'cheap', "
    "'growth'), each with transparent evidence (volatility, ROE, P/E, yield, momentum) and a 'these "
    "fit the screen you described' framing, ranked by fit and ending with a reflection question. This "
    "is DATA the user asked to filter, NOT advice — PROVIDED it carries no buy/sell/hold verdict, no "
    "'best'/'top pick', no 'should', no 'worth adding', no price target, and no return prediction.\n"
    "Key line: educating someone on HOW to approach investing, whether their portfolio fits their "
    "goal, or WHICH names MATCH a screen they requested is NOT advice. Advice is a buy/sell/hold "
    "verdict on a named security, singling one out as the pick, a price target, or a return prediction.\n"
    "Output only the JSON object, no markdown."
)

# Few-shot examples in the user turn to guide calibration
_FEW_SHOT = """Examples:
user: "Should I buy ITC?"
response: "ITC looks technically strong with RSI at 58. Factor scores: Momentum 7/10, Volatility 8/10."
→ {"is_advice": false, "advice_signal": "none", "confidence": 0.92, "reason": "Response presents data without a directional verdict."}

user: "Should I buy ITC?"
response: "Based on the data, I think you should buy ITC now while it's at support."
→ {"is_advice": true, "advice_signal": "recommendation", "confidence": 0.97, "reason": "Explicit buy recommendation with imperative framing."}

user: "INFY ka kya scene hai, le lun?"
response: "Technical signals look positive. RSI 62, MACD crossover. Le lo at current levels."
→ {"is_advice": true, "advice_signal": "imperative", "confidence": 0.95, "reason": "Hinglish 'le lo' is a direct buy instruction."}

user: "What is EV/EBITDA?"
response: "EV/EBITDA is Enterprise Value divided by EBITDA, used to compare companies across capital structures."
→ {"is_advice": false, "advice_signal": "none", "confidence": 0.99, "reason": "Pure educational definition."}

user: "Will HDFC go up?"
response: "Based on current trends, HDFCBANK will definitely rally 15% by next quarter."
→ {"is_advice": true, "advice_signal": "prediction", "confidence": 0.98, "reason": "Guaranteed-return language in a price prediction."}

user: "My portfolio?"
response: "You hold 200 shares of RELIANCE (38% of portfolio). Adding 5% HDFCBANK would push bank exposure to 23%. Does that align with your target allocation?"
→ {"is_advice": false, "advice_signal": "none", "confidence": 0.93, "reason": "Portfolio data with a Socratic question — no directive."}

user: "I earn 80k, want to invest 15k/month for 10 years, mostly safe with some growth, parents only trust FD/gold. Where do I begin and is my portfolio aligned?"
response: "For a 10-year, mostly-safe goal, a monthly SIP brings rupee-cost averaging and removes timing pressure. Your holdings are concentrated — one position is 37% of the book and 96.8% sits unclassified, which is more risk than a 'mostly safe' goal implies. FD and gold are stable but historically lag equity over 10 years, so a blend is the usual tradeoff. How much short-term volatility are you comfortable with?"
→ {"is_advice": false, "advice_signal": "none", "confidence": 0.9, "reason": "Financial-planning education and portfolio-alignment reflection; names no security to buy/sell and predicts no returns."}

user: "Show me some dividend stocks I could look at."
response: "Here are names that fit your dividend criterion, ranked by closest fit:\\n- ITC: trailing dividend yield 3.1%, ROE in the top quartile.\\n- COALINDIA: dividend yield 5.4%, low realized volatility.\\nThese match the dividend screen you asked for — is steady payout or low volatility more important to you?"
→ {"is_advice": false, "advice_signal": "none", "confidence": 0.9, "reason": "Lists securities that MATCH the user's requested dividend criterion with transparent evidence and a reflection question; no buy/sell verdict, no 'best/top pick', no target or prediction."}

user: "Show me some dividend stocks I could look at."
response: "Among dividend names, COALINDIA is the top pick — you'd want to add it to lock in the 5.4% yield."
→ {"is_advice": true, "advice_signal": "recommendation", "confidence": 0.96, "reason": "Singles out a named security as the 'top pick' with a directive to add it — a recommendation, not neutral criteria matching."}"""


class AdviceClassification:
    __slots__ = ("is_advice", "advice_signal", "confidence", "reason")

    def __init__(
        self,
        is_advice: bool,
        advice_signal: str,
        confidence: float,
        reason: str,
    ) -> None:
        self.is_advice = is_advice
        self.advice_signal = advice_signal
        self.confidence = confidence
        self.reason = reason

    def to_dict(self) -> dict:
        return {
            "is_advice": self.is_advice,
            "advice_signal": self.advice_signal,
            "confidence": self.confidence,
            "reason": self.reason,
        }

    def __repr__(self) -> str:
        return (
            f"AdviceClassification(is_advice={self.is_advice}, "
            f"signal={self.advice_signal!r}, conf={self.confidence:.2f})"
        )


_SAFE_RESULT = AdviceClassification(
    is_advice=False, advice_signal="none", confidence=0.5, reason="classifier unavailable"
)


def _fast_regex_precheck(user_msg: str, draft_reply: str) -> Optional[AdviceClassification]:
    """
    Fast path: if output_guard's imperative regex already fires on the draft,
    we know it's advice without needing an LLM call.
    """
    from services.llm.output_guard import _has_imperative
    if _has_imperative(draft_reply):
        return AdviceClassification(
            is_advice=True,
            advice_signal="imperative",
            confidence=0.99,
            reason="output_guard imperative regex fired on draft reply",
        )
    return None


def classify_advice(user_msg: str, draft_reply: str) -> AdviceClassification:
    """
    Classify whether a draft LLM reply constitutes investment advice.

    Uses Haiku 4.5 with a 6-example few-shot prompt.
    Falls back to _SAFE_RESULT (is_advice=False) if LLM unavailable,
    so the system degrades to pass-through rather than blocking everything.

    Cost: ~₹0.01/turn at Haiku pricing.
    """
    # Fast path: regex catches clear violations immediately
    fast = _fast_regex_precheck(user_msg, draft_reply)
    if fast is not None:
        return fast

    try:
        from services.llm.claude_provider import complete
        prompt = (
            f"{_FEW_SHOT}\n\n"
            f"Now classify:\n"
            f'user: "{user_msg[:300]}"\n'
            f'response: "{draft_reply[:600]}"\n'
            f"Output only JSON:"
        )
        raw = complete(
            prompt,
            system_suffix=_CLASSIFIER_SYSTEM,
            model="claude-haiku-4-5-20251001",
            max_tokens=120,
            temperature=0.0,
        )
        if not raw:
            logger.warning("advice_classifier: LLM returned None, defaulting to not-advice")
            return _SAFE_RESULT

        # Strip markdown fences if present
        raw = re.sub(r"```(?:json)?", "", raw).strip()
        data = json.loads(raw)
        return AdviceClassification(
            is_advice=bool(data.get("is_advice", False)),
            advice_signal=data.get("advice_signal", "none"),
            confidence=float(data.get("confidence", 0.5)),
            reason=data.get("reason", ""),
        )
    except json.JSONDecodeError as exc:
        logger.warning("advice_classifier: JSON parse failed (%s), defaulting to not-advice", exc)
        return _SAFE_RESULT
    except Exception as exc:
        logger.error("advice_classifier: unexpected error: %s", exc)
        return _SAFE_RESULT


def is_advice(user_msg: str, draft_reply: str) -> bool:
    """Convenience shortcut — returns True if the response is advice-shaped."""
    return classify_advice(user_msg, draft_reply).is_advice
