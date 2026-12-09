"""Phase 3 — Live-Fetch Stub.

The live-fetch arm is STUBBED in Phase 3.  No real HTTP calls are made.
This stub is activated into real fetch logic in Phase 6 (§5 execution plan).

The stub returns a fixed placeholder so callers can integrate against the
interface without wiring real network access prematurely.

The live-fetch invariants (enforced in Phase 6, documented here):
  - Whitelist-only domains (NSE, BSE, RBI, SEBI, Business Standard, Mint, etc.)
  - TTL Redis cache: one fetch per (ticker, ~5-15 min window)
  - Per-session fetch budget (rate limiter)
  - Portfolio data NEVER in the outbound query

Public API
----------
    LiveFetchStub.fetch(tickers, query) -> dict
        Returns: {"stub": True, "results": [], "message": "live-fetch stubbed in Phase 3"}
"""
from __future__ import annotations

import logging

logger = logging.getLogger("stoxy.chat.live_fetch_stub")


class LiveFetchStub:
    """Phase 3 stub for the live-fetch arm.

    Returns a fixed placeholder.  No outbound HTTP is made.
    Phase 6 will replace this with a real implementation that enforces
    the vetted-whitelist + Redis-TTL + per-session-budget constraints.
    """

    def fetch(self, tickers: list[str], query: str) -> dict:
        """Return a fixed stub placeholder.

        Args:
            tickers: NSE symbols (informational only; not used in Phase 3).
            query: user query string (informational only).

        Returns:
            {"stub": True, "results": [], "message": "live-fetch stubbed in Phase 3"}
        """
        logger.debug(
            "live_fetch_stub: STUB called for tickers=%s query=%r — "
            "returning placeholder (Phase 3, no HTTP)",
            tickers, query[:60],
        )
        return {
            "stub": True,
            "results": [],
            "message": "live-fetch arm is stubbed in Phase 3; activated in Phase 6",
        }
