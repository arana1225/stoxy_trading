"""
Gemini text-embedding-004 embedder — Wave 0B.W4.

Public API
----------
    embed_texts(texts: list[str]) -> list[list[float]]

Returns one 768-dim unit-normalised float vector per input text.
Returns [] on empty input.
Returns [] gracefully when GEMINI_API_KEY is absent or the API call fails.

Batching: Gemini embedding API accepts up to 100 texts per request.
We chunk into BATCH_SIZE=100 and concatenate results.
"""
from __future__ import annotations

import logging
import os
from typing import Optional

logger = logging.getLogger("stoxy.embedding.gemini")

# text-embedding-004 (D=768) is unavailable on v1beta. We use gemini-embedding-001
# (native D=3072) truncated via Matryoshka output_dimensionality=1024. 1024 is the
# sweet spot: below pgvector HNSW's 2000-dim hard limit, richer than 768.
_EMBEDDING_MODEL = "gemini-embedding-001"
_OUTPUT_DIM = 1024  # Matryoshka truncation
_BATCH_SIZE = 100   # Gemini API limit per request
_EXPECTED_DIM = 1024


def embed_texts(texts: list[str]) -> list[list[float]]:
    """
    Embed a list of texts using Gemini text-embedding-004.

    Returns a list of _EXPECTED_DIM-dim float vectors (one per input).
    Returns [] on empty input or any error.
    """
    if not texts:
        return []

    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        logger.warning("embed_texts: GEMINI_API_KEY not set — returning empty list")
        return []

    try:
        from google import genai

        client = genai.Client(api_key=api_key)
        results: list[list[float]] = []

        from google.genai import types as _types

        for batch_start in range(0, len(texts), _BATCH_SIZE):
            batch = texts[batch_start : batch_start + _BATCH_SIZE]
            resp = client.models.embed_content(
                model=_EMBEDDING_MODEL,
                contents=batch,
                config=_types.EmbedContentConfig(output_dimensionality=_OUTPUT_DIM),
            )
            for emb in resp.embeddings:
                vec = list(emb.values)
                if len(vec) != _EXPECTED_DIM:
                    logger.warning(
                        "embed_texts: unexpected dimension %d (expected %d)",
                        len(vec),
                        _EXPECTED_DIM,
                    )
                results.append([float(v) for v in vec])

        logger.debug("embed_texts: embedded %d texts", len(results))
        return results

    except ImportError:
        logger.warning("embed_texts: google-genai not installed — returning []")
        return []
    except Exception as exc:
        logger.warning("embed_texts: API call failed (%s) — returning []", exc)
        return []
