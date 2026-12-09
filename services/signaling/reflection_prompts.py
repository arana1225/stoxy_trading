"""
Reflection Prompts — P1.8.10
------------------------------
Socratic reflection questions generated from factor context.

These are NOT signals or recommendations. They surface data-derived
observations as questions to help the user think through their own
investment thesis. The user draws conclusions; Stoxy does not.

Suppression rules (enforced by caller):
  - If advice_classifier.is_advice(user_msg, draft) returns True: suppress ALL prompts
  - If factor_scores is None: return []
  - Feature flag `factor_scores_beta` must be True in user_profiles.feature_flags

SEBI-safety:
  - Prompts are questions, never statements about direction
  - Prompts describe observations, not recommendations
  - Language: "have you considered", "does this align with", "what is your view on"

Public API
----------
    build_reflection_prompts(user_msg, factor_scores) -> list[str]
    Returns 0–3 Socratic questions based on notable factor readings
"""

from __future__ import annotations

import logging
from typing import Optional

logger = logging.getLogger("stoxy.signaling.reflection_prompts")

# Thresholds for "notable" — scores outside the middle band warrant a prompt
_HIGH_THRESHOLD = 8
_LOW_THRESHOLD = 3


def _momentum_prompt(score: int, symbol: str) -> Optional[str]:
    if score >= _HIGH_THRESHOLD:
        return (
            f"{symbol}'s recent returns rank in the top quintile over the measured period. "
            f"Does your thesis account for mean-reversion risk, or is the momentum "
            f"driven by a durable change in fundamentals?"
        )
    if score <= _LOW_THRESHOLD:
        return (
            f"{symbol}'s recent returns have been weak relative to its own history. "
            f"Is the underperformance consistent with your original thesis, or has "
            f"something changed that warrants revisiting your entry timing?"
        )
    return None


def _trend_prompt(score: int, symbol: str) -> Optional[str]:
    if score >= _HIGH_THRESHOLD:
        return (
            f"{symbol} is trading well above its long-term trend line. "
            f"Have you considered how this positioning affects your margin of safety?"
        )
    if score <= _LOW_THRESHOLD:
        return (
            f"{symbol} is trading below its long-term trend line. "
            f"Does this align with your view on the stock's longer-term direction, "
            f"or is this a signal to revisit your thesis?"
        )
    return None


def _volatility_prompt(score: int, symbol: str) -> Optional[str]:
    if score <= _LOW_THRESHOLD:
        # Low volatility score = high actual volatility (inverted)
        return (
            f"{symbol} is showing elevated intraday price swings relative to recent history. "
            f"Have you sized your position to account for this wider range, "
            f"particularly around upcoming events?"
        )
    return None


def _liquidity_prompt(score: int, symbol: str) -> Optional[str]:
    if score >= _HIGH_THRESHOLD:
        return (
            f"Trading volume for {symbol} is running above its recent average. "
            f"What is your read on whether this reflects informed flow or broader market participation?"
        )
    if score <= _LOW_THRESHOLD:
        return (
            f"Trading volume for {symbol} is below its recent average. "
            f"Does thin volume change your confidence in the current price level?"
        )
    return None


def _coverage_prompt(score: int, symbol: str) -> Optional[str]:
    if score <= _LOW_THRESHOLD:
        return (
            f"Stoxy has limited data coverage for {symbol}. "
            f"This means the factor readings above may not fully reflect current conditions. "
            f"Are you supplementing with other sources for this position?"
        )
    return None


_PROMPT_GENERATORS = [
    ("momentum", _momentum_prompt),
    ("trend", _trend_prompt),
    ("volatility", _volatility_prompt),
    ("liquidity", _liquidity_prompt),
    ("coverage", _coverage_prompt),
]


def build_reflection_prompts(
    user_msg: str,
    factor_scores,  # FactorScores | None
    max_prompts: int = 3,
) -> list[str]:
    """
    Build Socratic reflection prompts from factor scores.

    Args:
        user_msg:      The user's message (used for suppression check — if it contains
                       buy/sell intent, return empty list)
        factor_scores: FactorScores object from compute_factor_scores(), or None
        max_prompts:   Maximum prompts to return (default 3)

    Returns:
        List of Socratic question strings, or [] if suppressed or no notable factors
    """
    if factor_scores is None:
        return []

    # Suppression: never show prompts alongside advice language
    try:
        from services.llm.advice_classifier import is_advice as _is_advice
        if _is_advice(user_msg, ""):
            return []
    except Exception as exc:
        logger.debug("advice_classifier check failed: %s", exc)

    symbol = factor_scores.symbol
    factor_map = {f.name: f.score for f in factor_scores.factors}

    prompts: list[str] = []
    for factor_name, generator_fn in _PROMPT_GENERATORS:
        if len(prompts) >= max_prompts:
            break
        score = factor_map.get(factor_name, 5)
        prompt = generator_fn(score, symbol)
        if prompt:
            prompts.append(prompt)

    return prompts
