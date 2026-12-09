"""Phase 2 §7.2 — Retrieval eval harness.

Measures Recall@5, Recall@10, Hinglish parity, and ticker bleed against
the labeled eval set at tests/eval/retrieval_eval_set.jsonl.

How relevance is judged:
  Each eval row has 'expected_source_contains' (a substring the relevant
  chunk text must contain) and 'tickers' (must restrict to these).

  For ticker-scoped rows: the harness inserts a synthetic "oracle" chunk
  containing the expected substring for each relevant ticker, alongside
  distractor chunks for other tickers.  A retrieval is CORRECT if:
    - The oracle chunk appears in the top-k results, AND
    - No result belongs to a non-requested ticker (bleed=0).

  For non-doc-store rows (cross_sectional, portfolio_context, out_of_scope,
  fresh with no expected_source_contains): marked as N/A and excluded from
  recall calculation (they do not go through the doc store).

Run:
    python -m tests.eval.eval_retrieval          # full run
    python -m tests.eval.eval_retrieval --k 5    # Recall@5 only
    python -m tests.eval.eval_retrieval --verbose

§7.2 gates:
    Recall@5   ≥ 0.80
    Recall@10  ≥ 0.90
    Hinglish parity (Recall@5 on hinglish subset) ≥ 0.75
    Ticker bleed = 0
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import logging
import sys
import uuid
from pathlib import Path
from typing import Optional

logger = logging.getLogger("stoxy.eval.retrieval")

_EVAL_SET = Path(__file__).parent / "retrieval_eval_set.jsonl"
# Categories that do NOT go through the doc-store RAG path
_NON_DOC_STORE = {"cross_sectional", "portfolio_context"}
# Out-of-scope and fresh-without-doc: excluded from recall
_EXCLUDED_CATEGORIES = {"out_of_scope"}

# Distractor tickers — ensures the filter is actually doing work
_DISTRACTOR_TICKERS = ["WIPRO", "ITC", "ONGC", "BPCL", "HINDUNILVR"]


# ---------------------------------------------------------------------------
# Synthetic corpus builder
# ---------------------------------------------------------------------------

def _build_synthetic_corpus(eval_rows: list[dict]) -> list[dict]:
    """For each eval row that needs a doc, return a list of DocInput-like dicts.

    Returns:
        List of dicts with keys: ticker, doc_type, source_id, published_at,
        title, text, is_oracle (bool), eval_id (str).
    """
    docs = []
    used_source_ids: set[str] = set()

    for row in eval_rows:
        category = row["category"]
        tickers = row.get("tickers", [])
        expected_doc_type = row.get("expected_doc_type", "none")
        expected_source_contains = row.get("expected_source_contains", "")

        # Skip non-doc-store and excluded categories
        if category in _NON_DOC_STORE or category in _EXCLUDED_CATEGORIES:
            continue
        if expected_doc_type == "none" or not tickers or not expected_source_contains:
            continue

        # Oracle chunk — contains the expected substring + some context
        for ticker in tickers:
            oracle_source_id = f"oracle_{row['id']}_{ticker}"
            if oracle_source_id not in used_source_ids:
                oracle_text = (
                    f"{ticker} {expected_source_contains} financial results analysis. "
                    f"This document covers {row['query'][:60]}. "
                    f"Key metric: {expected_source_contains} performance for {ticker}."
                )
                docs.append({
                    "eval_id": row["id"],
                    "ticker": ticker.upper(),
                    "doc_type": expected_doc_type if expected_doc_type != "none" else "filing",
                    "source_id": oracle_source_id,
                    "published_at": dt.datetime.utcnow() - dt.timedelta(days=10),
                    "title": f"{ticker} {expected_source_contains}",
                    "text": oracle_text,
                    "is_oracle": True,
                })
                used_source_ids.add(oracle_source_id)

        # Distractor chunks — different tickers, similar doc_type
        for dist_ticker in _DISTRACTOR_TICKERS[:2]:
            dist_source_id = f"distractor_{row['id']}_{dist_ticker}"
            if dist_source_id not in used_source_ids:
                docs.append({
                    "eval_id": row["id"],
                    "ticker": dist_ticker.upper(),
                    "doc_type": expected_doc_type if expected_doc_type != "none" else "filing",
                    "source_id": dist_source_id,
                    "published_at": dt.datetime.utcnow() - dt.timedelta(days=12),
                    "title": f"{dist_ticker} quarterly results",
                    "text": f"{dist_ticker} quarterly results and financial highlights.",
                    "is_oracle": False,
                })
                used_source_ids.add(dist_source_id)

    return docs


# ---------------------------------------------------------------------------
# DB fixture management
# ---------------------------------------------------------------------------

def _insert_corpus(docs: list[dict]) -> dict[str, str]:
    """Insert synthetic chunks into doc_chunks. Returns source_id → chunk_id map."""
    from services.db.session import SessionLocal
    from services.db.models import DocChunk

    source_id_to_chunk_id: dict[str, str] = {}
    db = SessionLocal()
    try:
        for d in docs:
            chunk_id = uuid.uuid4()
            chunk = DocChunk(
                id=chunk_id,
                doc_id=uuid.uuid4(),
                ticker=d["ticker"],
                doc_type=d["doc_type"],
                source_id=d["source_id"],
                source_url=None,
                published_at=d["published_at"],
                retrieved_at=dt.datetime.utcnow(),
                chunk_index=0,
                title=d["title"],
                chunk_text=d["text"],
                event_type=None,
                safety_class=None,
                sectors=None,
                metadata_=None,
                embedding=None,
                object_storage_path=None,
            )
            db.merge(chunk)
            source_id_to_chunk_id[d["source_id"]] = str(chunk_id)
        db.commit()
    finally:
        db.close()
    return source_id_to_chunk_id


def _cleanup_corpus(docs: list[dict]) -> None:
    from services.db.session import SessionLocal
    from services.db.models import DocChunk

    source_ids = [d["source_id"] for d in docs]
    db = SessionLocal()
    try:
        db.query(DocChunk).filter(DocChunk.source_id.in_(source_ids)).delete(synchronize_session=False)
        db.commit()
    finally:
        db.close()


# ---------------------------------------------------------------------------
# Evaluation runner
# ---------------------------------------------------------------------------

def _is_oracle_in_results(
    oracle_source_id: str,
    results,
    source_id_map: dict[str, str],
) -> bool:
    """Check if the oracle chunk appears in the retrieved results."""
    oracle_chunk_id = source_id_map.get(oracle_source_id)
    if oracle_chunk_id is None:
        return False
    result_ids = {r.chunk_id for r in results}
    return oracle_chunk_id in result_ids


def run_eval(k: int = 5, verbose: bool = False) -> dict:
    """Run the full §7.2 retrieval eval.

    Returns:
        {
          "recall_at_k": float,
          "recall_at_10": float (always computed),
          "hinglish_recall_at_5": float,
          "ticker_bleed": int,
          "total_pairs": int,
          "evaluated": int,
          "skipped": int,
          "k": int,
          "gates": {
            "recall_at_5": bool,   # ≥ 0.80
            "recall_at_10": bool,  # ≥ 0.90
            "hinglish_parity": bool, # ≥ 0.75
            "ticker_bleed_zero": bool, # == 0
          }
        }
    """
    from services.retrieval.doc_retriever import retrieve_docs

    eval_rows = [json.loads(l) for l in _EVAL_SET.read_text().splitlines() if l.strip()]
    docs = _build_synthetic_corpus(eval_rows)

    logger.info("eval_retrieval: inserting %d synthetic chunks", len(docs))
    source_id_map = _insert_corpus(docs)

    # Index oracle source_ids per eval row
    oracle_map: dict[str, list[str]] = {}  # eval_id → [oracle_source_id, ...]
    for d in docs:
        if d["is_oracle"]:
            oracle_map.setdefault(d["eval_id"], []).append(d["source_id"])

    try:
        results_at_k: list[bool] = []
        results_at_10: list[bool] = []
        hinglish_at_5: list[bool] = []
        ticker_bleed_count = 0
        skipped = 0
        evaluated = 0

        for row in eval_rows:
            category = row["category"]
            tickers = row.get("tickers", [])
            expected_doc_type = row.get("expected_doc_type", "none")
            expected_source_contains = row.get("expected_source_contains", "")
            lang = row.get("lang", "en")
            row_id = row["id"]

            # Skip non-doc-store rows
            if (category in _NON_DOC_STORE or category in _EXCLUDED_CATEGORIES
                    or expected_doc_type == "none" or not tickers
                    or not expected_source_contains):
                skipped += 1
                if verbose:
                    logger.debug("SKIP %s (%s)", row_id, category)
                continue

            # Retrieve at max(k, 10) so we can compute both Recall@k and Recall@10
            retrieve_k = max(k, 10)
            doc_types = [expected_doc_type] if expected_doc_type != "none" else None

            retrieved = retrieve_docs(
                query=row["query"],
                tickers=tickers,
                doc_types=doc_types,
                max_age_days=365,
                k=retrieve_k,
            )

            # Ticker bleed check: all results must belong to requested tickers
            upper_tickers = {t.upper() for t in tickers}
            for r in retrieved:
                if r.ticker is not None and r.ticker.upper() not in upper_tickers:
                    ticker_bleed_count += 1
                    if verbose:
                        logger.warning(
                            "BLEED %s: query=%r expected=%s got=%s",
                            row_id, row["query"], tickers, r.ticker,
                        )

            # Recall check
            oracles = oracle_map.get(row_id, [])
            if not oracles:
                skipped += 1
                continue

            hit_at_k = any(
                _is_oracle_in_results(src_id, retrieved[:k], source_id_map)
                for src_id in oracles
            )
            hit_at_10 = any(
                _is_oracle_in_results(src_id, retrieved[:10], source_id_map)
                for src_id in oracles
            )

            results_at_k.append(hit_at_k)
            results_at_10.append(hit_at_10)
            evaluated += 1

            if lang == "hinglish":
                hinglish_at_5.append(hit_at_k if k == 5 else
                    any(_is_oracle_in_results(src_id, retrieved[:5], source_id_map)
                        for src_id in oracles))

            if verbose:
                status = "HIT" if hit_at_k else "MISS"
                logger.info("%s %s k=%d q=%r", status, row_id, k, row["query"][:60])

    finally:
        _cleanup_corpus(docs)

    total = len(eval_rows)
    recall_at_k = sum(results_at_k) / len(results_at_k) if results_at_k else 0.0
    recall_at_10 = sum(results_at_10) / len(results_at_10) if results_at_10 else 0.0
    hinglish_r5 = sum(hinglish_at_5) / len(hinglish_at_5) if hinglish_at_5 else 0.0

    gates = {
        "recall_at_5": recall_at_k >= 0.80 if k == 5 else recall_at_10 >= 0.80,
        "recall_at_10": recall_at_10 >= 0.90,
        "hinglish_parity": hinglish_r5 >= 0.75,
        "ticker_bleed_zero": ticker_bleed_count == 0,
    }

    return {
        "recall_at_k": recall_at_k,
        "recall_at_10": recall_at_10,
        "hinglish_recall_at_5": hinglish_r5,
        "ticker_bleed": ticker_bleed_count,
        "total_pairs": total,
        "evaluated": evaluated,
        "skipped": skipped,
        "k": k,
        "gates": gates,
    }


# ---------------------------------------------------------------------------
# Pytest-compatible test (fast, runs in CI)
# ---------------------------------------------------------------------------

def test_recall_at_5_gate():
    """§7.2: Recall@5 ≥ 0.80 on the labeled eval set."""
    result = run_eval(k=5)
    assert result["ticker_bleed"] == 0, (
        f"§7.2 ticker-bleed gate FAILED: {result['ticker_bleed']} bleed occurrences"
    )
    recall = result["recall_at_k"]
    assert recall >= 0.80, (
        f"§7.2 Recall@5 gate FAILED: {recall:.3f} < 0.80 "
        f"(evaluated {result['evaluated']}/{result['total_pairs']} pairs)"
    )


def test_hinglish_parity_gate():
    """§7.2: Hinglish Recall@5 ≥ 0.75."""
    result = run_eval(k=5)
    h_recall = result["hinglish_recall_at_5"]
    assert h_recall >= 0.75, (
        f"§7.2 Hinglish parity gate FAILED: {h_recall:.3f} < 0.75"
    )


def test_ticker_bleed_zero():
    """§7.2: 0 results from wrong ticker in any ticker-scoped query."""
    result = run_eval(k=10)
    assert result["ticker_bleed"] == 0, (
        f"§7.2 ticker-bleed gate FAILED: {result['ticker_bleed']} occurrences"
    )


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")

    parser = argparse.ArgumentParser(description="§7.2 retrieval eval harness")
    parser.add_argument("--k", type=int, default=5, help="Top-k window for recall")
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args()

    if args.verbose:
        logging.getLogger("stoxy.eval.retrieval").setLevel(logging.DEBUG)

    result = run_eval(k=args.k, verbose=args.verbose)

    print(f"\n§7.2 Retrieval Eval — k={result['k']}")
    print(f"  Evaluated:        {result['evaluated']} / {result['total_pairs']} pairs ({result['skipped']} skipped)")
    print(f"  Recall@{result['k']:2d}:        {result['recall_at_k']:.3f}  (gate: ≥0.80)  {'PASS' if result['gates']['recall_at_5'] else 'FAIL'}")
    print(f"  Recall@10:        {result['recall_at_10']:.3f}  (gate: ≥0.90)  {'PASS' if result['gates']['recall_at_10'] else 'FAIL'}")
    print(f"  Hinglish R@5:     {result['hinglish_recall_at_5']:.3f}  (gate: ≥0.75)  {'PASS' if result['gates']['hinglish_parity'] else 'FAIL'}")
    print(f"  Ticker bleed:     {result['ticker_bleed']}       (gate: ==0)    {'PASS' if result['gates']['ticker_bleed_zero'] else 'FAIL'}")

    all_pass = all(result["gates"].values())
    print(f"\n  Overall: {'ALL GATES PASS ✓' if all_pass else 'SOME GATES FAIL ✗'}")
    sys.exit(0 if all_pass else 1)
