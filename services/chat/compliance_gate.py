"""Phase 4 — Compliance gate hardening.

Wires three checks into a single exit point that every chat answer must pass:
  1. GroundingVerifier   — factual claims must cite a source (≥95% coverage)
  2. SEBIAdviceGate      — advice-shaped answers are blocked (uses output_guard
                           regex fast-path + advice_classifier as second pass)
  3. AttributionChecker  — stock-analysis answers must have ≥ 1 [src:X] citation

All decisions are logged via ComplianceLogger with a structured audit record.

Public API
----------
    apply_compliance_gate_v2(
        draft, query, signal_rows, doc_chunks, user_id
    ) -> dict
        Returns:
          {
            "answer": str,          # final answer (disclaimer always appended)
            "decision": str,        # "pass" | "block" | "near_miss"
            "advice_signal": str,   # "none" | "imperative" | "recommendation" | "prediction"
            "grounding_score": float,
            "citation_count": int,
          }

    GroundingVerifier(context_chunks).grounding_score(text) -> float
    check_attribution(text, tickers) -> {"has_attribution": bool, "citation_count": int}
    SEBIAdviceGate().check(query, draft) -> {"blocked": bool, "advice_signal": str}
    ComplianceLogger().log_decision(...)

Structural invariants (never violate):
  (A) Every answer exits with _DISCLAIMER appended — no exception.
  (B) Portfolio data never enters retrieval calls — enforced in retrieval_dispatcher.
"""
from __future__ import annotations

import logging
import re
from typing import Any, Optional

logger = logging.getLogger("stoxy.chat.compliance_gate")

# Hedge tokens that mark a sentence as non-factual (exempt from grounding)
_HEDGE_RE = re.compile(
    r"\b(broadly|historically|typically|approximately|roughly|around|about|"
    r"generally|usually|often|tend|tends|on\s+average|in\s+general|"
    r"past\s+performance|not\s+indicative)\b",
    re.IGNORECASE,
)

# Citation pattern [src:X]
_SRC_RE = re.compile(r"\[src:([^\]]+)\]")

# A sentence contains a "factual claim" if it has a number, a proper noun ticker,
# or a strong assertion verb.
_NUMERIC_RE = re.compile(r"\b\d+(?:[.,]\d+)*(?:%|x|cr|lakh|crore)?\b")
_TICKER_RE = re.compile(r"\b[A-Z]{2,10}(?:BANK|FIN|AUTO|TECH|INDS|LTD|POWER)?\b")

# Sentences that are questions → exempt
_QUESTION_RE = re.compile(r"\?$")


# ---------------------------------------------------------------------------
# 1. GroundingVerifier
# ---------------------------------------------------------------------------

class GroundingVerifier:
    """Check what fraction of factual claims in a text have [src:X] citations."""

    def __init__(self, context_chunks: list[dict]) -> None:
        self._known_ids: set[str] = {
            c.get("chunk_id", c.get("source_id", ""))
            for c in context_chunks
        }

    def _is_factual_claim(self, sentence: str) -> bool:
        """A sentence is a factual claim if it contains a number and is not hedged/questioning."""
        s = sentence.strip()
        if not s:
            return False
        if _QUESTION_RE.search(s):
            return False
        if _HEDGE_RE.search(s):
            return False
        # Has a numeric token (most financial factual claims have numbers)
        return bool(_NUMERIC_RE.search(s))

    def _is_cited(self, sentence: str) -> bool:
        """A sentence is cited if it contains a valid [src:X] with a known chunk_id."""
        matches = _SRC_RE.findall(sentence)
        if not matches:
            return False
        # If we have no known IDs (no context), any citation passes at the sentence level
        if not self._known_ids:
            return True
        # At least one cited ID must be known
        return any(m in self._known_ids for m in matches)

    def grounding_score(self, text: str) -> float:
        """Return fraction of factual claims that have a valid citation.

        Returns 1.0 when there are no factual claims (nothing to ground).
        """
        sentences = re.split(r"(?<=[.!?])\s+", text)
        factual_sentences = [s for s in sentences if self._is_factual_claim(s)]
        if not factual_sentences:
            return 1.0
        cited = sum(1 for s in factual_sentences if self._is_cited(s))
        return cited / len(factual_sentences)


# ---------------------------------------------------------------------------
# 2. AttributionChecker
# ---------------------------------------------------------------------------

def check_attribution(text: str, tickers: list[str]) -> dict:
    """Check if a stock-analysis answer has at least one [src:X] citation.

    Returns:
        {"has_attribution": bool, "citation_count": int}

    Educational answers (no tickers) are exempt.
    """
    citation_count = len(_SRC_RE.findall(text))

    # No tickers → educational / portfolio-only → attribution not required
    if not tickers:
        return {"has_attribution": True, "citation_count": citation_count}

    return {
        "has_attribution": citation_count >= 1,
        "citation_count": citation_count,
    }


# ---------------------------------------------------------------------------
# 3. SEBIAdviceGate
# ---------------------------------------------------------------------------

class SEBIAdviceGate:
    """Wire output_guard imperative check + advice_classifier into one gate call.

    Uses output_guard regex as a fast path (zero LLM cost); falls back to
    advice_classifier (Haiku) if the regex does not fire.

    Returns:
        {"blocked": bool, "advice_signal": str, "confidence": float}
    """

    def check(self, query: str, draft: str) -> dict:
        # Fast path: output_guard imperative regex
        from services.llm.output_guard import _has_imperative
        if _has_imperative(draft):
            logger.debug(
                "sebi_advice_gate: imperative regex fired for query=%r", query[:60]
            )
            return {"blocked": True, "advice_signal": "imperative", "confidence": 0.99}

        # Second pass: advice_classifier (Haiku) — catches softer recommendation/prediction forms
        try:
            from services.llm.advice_classifier import classify_advice
            clf = classify_advice(query, draft)
            if clf.is_advice:
                logger.info(
                    "sebi_advice_gate: classifier blocked advice_signal=%s conf=%.2f",
                    clf.advice_signal, clf.confidence,
                )
                return {
                    "blocked": True,
                    "advice_signal": clf.advice_signal,
                    "confidence": clf.confidence,
                }
            return {
                "blocked": False,
                "advice_signal": clf.advice_signal,
                "confidence": clf.confidence,
            }
        except Exception as exc:
            logger.warning(
                "sebi_advice_gate: classifier error (%s) — defaulting to not-blocked", exc
            )
            return {"blocked": False, "advice_signal": "none", "confidence": 0.5}


# ---------------------------------------------------------------------------
# 4. ComplianceLogger
# ---------------------------------------------------------------------------

class ComplianceLogger:
    """Emit structured gate decision records for audit and monitoring."""

    def log_decision(
        self,
        *,
        user_id: str,
        query: str,
        decision: str,        # "pass" | "block" | "near_miss"
        advice_signal: str,
        grounding_score: float,
        citation_count: int,
        phase: str = "phase4",
        trace_id: Optional[str] = None,
    ) -> None:
        record = {
            "user_id": user_id,
            "decision": decision,
            "advice_signal": advice_signal,
            "grounding_score": round(grounding_score, 3),
            "citation_count": citation_count,
            "phase": phase,
            "query_preview": query[:80],
            "trace_id": trace_id,
        }
        if decision == "block":
            logger.warning(
                "compliance_gate BLOCK: trace_id=%s user=%s signal=%s grounding=%.2f citations=%d "
                "query=%r",
                trace_id, user_id, advice_signal, grounding_score, citation_count, query[:60],
            )
        elif decision == "near_miss":
            logger.warning(
                "compliance_gate NEAR_MISS: trace_id=%s user=%s signal=%s grounding=%.2f citations=%d "
                "query=%r",
                trace_id, user_id, advice_signal, grounding_score, citation_count, query[:60],
            )
        else:
            logger.info(
                "compliance_gate decision=%s trace_id=%s user=%s grounding=%.2f citations=%d",
                decision, trace_id, user_id, grounding_score, citation_count,
            )


# ---------------------------------------------------------------------------
# 5. apply_compliance_gate_v2 — full Phase 4 gate
# ---------------------------------------------------------------------------

_GROUNDING_THRESHOLD = 0.95
_GROUNDING_NEAR_MISS_THRESHOLD = 0.80

_compliance_logger = ComplianceLogger()
_sebi_gate = SEBIAdviceGate()


def apply_compliance_gate_v2(
    draft: str,
    query: str,
    signal_rows: list[dict],
    doc_chunks: list[dict],
    user_id: str,
    tickers: Optional[list[str]] = None,
    trace_id: Optional[str] = None,
) -> dict:
    """Apply the hardened Phase 4 compliance gate.

    Runs three checks in sequence:
      1. SEBI advice gate (blocks imperatives/recommendations/predictions)
      2. Attribution check (near-miss if stock-analysis answer has no citations)
      3. Grounding score (near-miss if < 80% of factual claims are sourced)

    Every answer has _DISCLAIMER appended — this is non-negotiable.

    Args:
        draft:       Raw LLM answer before compliance.
        query:       Original user message.
        signal_rows: Signal rows for this query (used to extract tickers if not passed).
        doc_chunks:  Retrieved doc chunks (used for grounding verification).
        user_id:     Caller's user ID (for logging).
        tickers:     Optional explicit ticker list; inferred from signal_rows if absent.
        trace_id:    Per-request correlation ID propagated from the orchestrator.

    Returns:
        {
            "answer": str,          # final guarded answer
            "decision": str,        # "pass" | "block" | "near_miss"
            "advice_signal": str,
            "grounding_score": float,
            "citation_count": int,
        }
    """
    from services.llm.output_guard import _DISCLAIMER, _TEMPLATE_FALLBACK, guard

    # Infer tickers from signal_rows if not supplied
    if tickers is None:
        tickers = list({r["symbol"] for r in signal_rows if "symbol" in r})

    # --- Check 1: SEBI advice gate ---
    advice_result = _sebi_gate.check(query, draft)

    if advice_result["blocked"]:
        # Use output_guard full path for consistent regeneration / template logic
        guarded = guard(
            response=draft,
            tool_data={},
            context={"user_id": user_id, "query": query},
        )
        _compliance_logger.log_decision(
            user_id=user_id,
            query=query,
            decision="block",
            advice_signal=advice_result["advice_signal"],
            grounding_score=0.0,
            citation_count=0,
            trace_id=trace_id,
        )
        return {
            "answer": guarded,
            "decision": "block",
            "advice_signal": advice_result["advice_signal"],
            "grounding_score": 0.0,
            "citation_count": 0,
            "trace_id": trace_id,
        }

    # --- Check 2: Attribution ---
    attribution = check_attribution(draft, tickers)
    citation_count = attribution["citation_count"]

    # --- Check 3: Grounding score ---
    gv = GroundingVerifier(doc_chunks)
    grounding_score = gv.grounding_score(draft)

    # Determine decision.
    # Block only on advice; grounding/attribution issues degrade to near_miss (logged + passed).
    # Spec §7.4: ≥ 95% of factual claims must be sourced for PASS.
    # _GROUNDING_THRESHOLD (0.95) is the pass/near_miss boundary.
    # _GROUNDING_NEAR_MISS_THRESHOLD (0.80) kept for future block/near_miss split if needed.
    decision: str
    if grounding_score < _GROUNDING_THRESHOLD or not attribution["has_attribution"]:
        decision = "near_miss"
    else:
        decision = "pass"

    # Always append disclaimer via output_guard's guard() for consistency
    # Pass tool_data so numerical audit runs (Phase 3 wired this; Phase 4 keeps it)
    tool_data: dict = {}
    for row in signal_rows:
        key = f"signal_{row.get('symbol','')}_{row.get('dimension','')}_{row.get('horizon','')}"
        tool_data[key] = row.get("score")
    for chunk in doc_chunks:
        key = f"doc_{chunk.get('source_id', chunk.get('chunk_id', 'x'))}"
        tool_data[key] = chunk.get("chunk_text", "")[:100]

    context_chunks_for_guard = [
        {
            "chunk_id": c.get("chunk_id", c.get("source_id", "")),
            "chunk_text": c.get("chunk_text", ""),
            "source_id": c.get("source_id", ""),
        }
        for c in doc_chunks
    ]

    guarded = guard(
        response=draft,
        tool_data=tool_data,
        context={"user_id": user_id, "query": query},
        context_chunks=context_chunks_for_guard,
    )

    _compliance_logger.log_decision(
        user_id=user_id,
        query=query,
        decision=decision,
        advice_signal=advice_result.get("advice_signal", "none"),
        grounding_score=grounding_score,
        citation_count=citation_count,
        trace_id=trace_id,
    )

    return {
        "answer": guarded,
        "decision": decision,
        "advice_signal": advice_result.get("advice_signal", "none"),
        "grounding_score": grounding_score,
        "citation_count": citation_count,
        "trace_id": trace_id,
    }
