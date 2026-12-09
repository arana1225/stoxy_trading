"""Stoxy goal-based stock screener (read-only, deterministic).

Surfaces named stock candidates that MATCH user-stated criteria, with transparent
scored evidence. This is DATA, not a recommendation: no buy/sell/hold verdict, no
"top pick", no price target, no predicted return. Candidates are ranked by FIT to
the requested criteria only.
"""

from services.screener.screener import screen_stocks

__all__ = ["screen_stocks"]
