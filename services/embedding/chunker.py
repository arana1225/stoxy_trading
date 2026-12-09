"""
Text chunker for the W4 doc-store ingestion pipeline.

Public API
----------
    chunk_document(text, chunk_size, overlap) -> list[ChunkDict]

ChunkDict keys: chunk_index (int), text (str)

Strategy: word-boundary splits with overlap. We walk character positions,
snapping each split to the nearest preceding space so chunks never break
mid-token. This is cheap, deterministic, and produces clean FTS/embedding
inputs.

Default sizes (tuned for Gemini text-embedding-004 context window of 2048
tokens ≈ 1500 English chars):
  chunk_size = 1000  characters
  overlap    = 150   characters
"""
from __future__ import annotations

import re
from typing import TypedDict


class ChunkDict(TypedDict):
    chunk_index: int
    text: str


def chunk_document(
    text: str,
    chunk_size: int = 1000,
    overlap: int = 150,
) -> list[ChunkDict]:
    """
    Split *text* into overlapping character-level chunks snapped to word
    boundaries.

    Args:
        text:       raw document text.
        chunk_size: target maximum characters per chunk (may be exceeded
                    slightly when a word straddles the boundary).
        overlap:    number of characters from the previous chunk repeated at
                    the start of the next chunk.

    Returns:
        List of ChunkDict with sequential chunk_index starting at 0.
        Returns a single-element list when len(text) <= chunk_size.
    """
    text = text.strip()
    if not text:
        return []

    if len(text) <= chunk_size:
        return [{"chunk_index": 0, "text": text}]

    chunks: list[ChunkDict] = []
    start = 0
    idx = 0

    while start < len(text):
        end = start + chunk_size

        if end >= len(text):
            chunk = text[start:]
        else:
            # Snap end to preceding word boundary to avoid mid-token cuts.
            snap = text.rfind(" ", start, end)
            if snap == -1 or snap <= start:
                # No space found — hard cut at chunk_size
                snap = end
            chunk = text[start:snap]

        chunk = chunk.strip()
        if chunk:
            chunks.append({"chunk_index": idx, "text": chunk})
            idx += 1

        if end >= len(text):
            break

        # Advance start by (chunk_size - overlap), snapped forward to next
        # word boundary so overlap text is clean.
        advance = chunk_size - overlap
        next_start = start + advance
        if next_start < len(text):
            snap_fwd = text.find(" ", next_start)
            if snap_fwd == -1 or snap_fwd >= len(text):
                start = next_start
            else:
                start = snap_fwd + 1
        else:
            break

    return chunks
