"""Regression tests for Bug M3: Phase 0 eval set schema drift.

The v1.7 architecture doc requires each eval set entry to have:
  - query_type  (was 'category' in v1.2 — now both must be present for compat)
  - expected_chunk_id  (may be null, but the field must exist)

Before fix: entries had 'category' only, no 'expected_chunk_id'.
After fix: entries have both 'query_type' and 'expected_chunk_id'.
"""
from __future__ import annotations

import json
import pathlib

import pytest

pytestmark = pytest.mark.unit

_EVAL_PATH = pathlib.Path(__file__).parent.parent / "eval" / "retrieval_eval_set.jsonl"

REQUIRED_FIELDS = {
    "id",
    "query",
    "lang",
    "query_type",
    "tickers",
    "expected_doc_type",
    "expected_chunk_id",
}


class TestEvalSetSchema:
    """All eval set entries must conform to the v1.7 schema contract."""

    def _load_entries(self):
        assert _EVAL_PATH.exists(), (
            f"Eval set not found at {_EVAL_PATH}. "
            "The file must exist before schema validation."
        )
        entries = []
        with _EVAL_PATH.open() as f:
            for i, line in enumerate(f, start=1):
                line = line.strip()
                if not line:
                    continue
                try:
                    entries.append(json.loads(line))
                except json.JSONDecodeError as e:
                    raise AssertionError(f"Invalid JSON on line {i}: {e}") from e
        return entries

    def test_eval_set_not_empty(self):
        entries = self._load_entries()
        assert len(entries) >= 50, (
            f"Eval set must have ≥ 50 entries, got {len(entries)}"
        )

    def test_all_entries_have_query_type(self):
        """Bug M3: entries were using 'category' not 'query_type'."""
        entries = self._load_entries()
        missing = [e.get("id", f"entry_{i}") for i, e in enumerate(entries)
                   if "query_type" not in e]
        assert not missing, (
            f"Bug M3: {len(missing)} entries missing 'query_type' field: {missing[:5]}"
        )

    def test_all_entries_have_expected_chunk_id(self):
        """Bug M3: entries were missing 'expected_chunk_id' field."""
        entries = self._load_entries()
        missing = [e.get("id", f"entry_{i}") for i, e in enumerate(entries)
                   if "expected_chunk_id" not in e]
        assert not missing, (
            f"Bug M3: {len(missing)} entries missing 'expected_chunk_id' field: {missing[:5]}"
        )

    def test_query_type_values_valid(self):
        """query_type must be one of the allowed categories."""
        entries = self._load_entries()
        valid = {"ticker_scoped", "cross_sectional", "conceptual", "fresh",
                 "out_of_scope", "portfolio_context"}
        invalid = [
            (e.get("id"), e.get("query_type"))
            for e in entries
            if e.get("query_type") not in valid
        ]
        assert not invalid, (
            f"Entries with invalid query_type: {invalid[:5]} — valid values: {valid}"
        )

    def test_required_fields_present_on_all_entries(self):
        """All required fields must be present on every entry."""
        entries = self._load_entries()
        for i, entry in enumerate(entries):
            missing = REQUIRED_FIELDS - set(entry.keys())
            assert not missing, (
                f"Entry {entry.get('id', i)} missing required fields: {missing}"
            )

    def test_backward_compat_category_field_present(self):
        """'category' field must remain for backward compatibility with existing eval runners."""
        entries = self._load_entries()
        missing = [e.get("id", f"entry_{i}") for i, e in enumerate(entries)
                   if "category" not in e]
        assert not missing, (
            f"{len(missing)} entries missing backward-compat 'category' field: {missing[:5]}"
        )
