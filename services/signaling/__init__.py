"""
Signaling Package — P1.8.10
----------------------------
SEBI-safe factor scores and Socratic reflection prompts.

Factor scores:
  - 5 impersonal numeric dimensions (0–10 scale, neutral palette)
  - NO aggregate/composite score
  - Suppressed when advice_classifier detects buy/sell intent in user msg

Reflection prompts:
  - Socratic questions drawn from factor context
  - Surfaced only for portfolio-context queries
  - Feature-flagged OFF until SEBI counsel opinion (flag: factor_scores_beta)

Exports:
    compute_factor_scores(symbol) -> FactorScores | None
    build_reflection_prompts(user_msg, factor_scores) -> list[str]
"""

from services.signaling.factor_scores import compute_factor_scores, FactorScores
from services.signaling.reflection_prompts import build_reflection_prompts

__all__ = ["compute_factor_scores", "FactorScores", "build_reflection_prompts"]
