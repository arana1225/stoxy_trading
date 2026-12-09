"""Regression tests for Bug M1: SQL vector interpolation.

Before fix: the embedding vector was f-string interpolated into the SQL string:
    vec_literal = "[" + ",".join(str(v) for v in query_vec) + "]"
    sql = text(f"... (embedding <=> '{vec_literal}'::vector) ...")

After fix: vector passed as a bind parameter:
    params["query_vec"] = "[" + ",".join(str(v) for v in query_vec) + "]"
    sql = text("... (embedding <=> :query_vec::vector) ...")

The WHERE clause conditions are built from fixed string templates (not user input),
so that path is structurally safe. The vector is the only thing that needed binding.
"""
from __future__ import annotations

import pytest

pytestmark = pytest.mark.unit


class TestPostgresVectorBindParam:
    """_postgres_vector_retrieve must bind vector as :query_vec, not f-string interpolate."""

    def test_vector_not_interpolated_into_sql_string(self):
        """Raw float values from the embedding must NOT appear in the SQL text."""
        from unittest.mock import patch, MagicMock
        from services.retrieval.doc_retriever import _postgres_vector_retrieve

        # Use a distinctive float that would be recognizable in any f-string leak
        sentinel_float = 0.123456789
        fake_embedding = [sentinel_float] * 768

        captured_sql: list[str] = []
        captured_params: list[dict] = []

        mock_db = MagicMock()

        def capturing_execute(sql_obj, params):
            captured_sql.append(str(sql_obj))
            captured_params.append(dict(params))
            return MagicMock(fetchall=MagicMock(return_value=[]))

        mock_db.execute = capturing_execute
        mock_db.close = MagicMock()

        with (
            patch("services.retrieval.doc_retriever._IS_POSTGRES", True),
            patch(
                "services.embedding.gemini_embedder.embed_texts",
                return_value=[fake_embedding],
            ),
            patch("services.db.session.SessionLocal", return_value=mock_db),
        ):
            _postgres_vector_retrieve(
                query="Is RELIANCE overvalued?",
                tickers=["RELIANCE"],
                doc_types=["filing"],
                max_age_days=30,
                k=5,
            )

        assert captured_sql, "db.execute() was never called — test setup error"
        sql_str = captured_sql[0]

        assert str(sentinel_float) not in sql_str, (
            f"Bug M1: raw float literal '{sentinel_float}' found in SQL string — "
            "vector must be passed as :query_vec bind parameter, not f-string interpolated.\n"
            f"SQL excerpt: {sql_str[:300]!r}"
        )

    def test_query_vec_in_bind_params(self):
        """The :query_vec bind parameter must appear in the params dict."""
        from unittest.mock import patch, MagicMock
        from services.retrieval.doc_retriever import _postgres_vector_retrieve

        fake_embedding = [0.5] * 768

        captured_params: list[dict] = []

        mock_db = MagicMock()

        def capturing_execute(sql_obj, params):
            captured_params.append(dict(params))
            return MagicMock(fetchall=MagicMock(return_value=[]))

        mock_db.execute = capturing_execute
        mock_db.close = MagicMock()

        with (
            patch("services.retrieval.doc_retriever._IS_POSTGRES", True),
            patch(
                "services.embedding.gemini_embedder.embed_texts",
                return_value=[fake_embedding],
            ),
            patch("services.db.session.SessionLocal", return_value=mock_db),
        ):
            _postgres_vector_retrieve(
                query="HDFC earnings?",
                tickers=["HDFCBANK"],
                doc_types=["filing"],
                max_age_days=30,
                k=5,
            )

        assert captured_params, "db.execute() was never called — test setup error"
        assert "query_vec" in captured_params[0], (
            f"Bug M1: :query_vec not in bind params. "
            f"Params keys: {list(captured_params[0].keys())}"
        )

    def test_ticker_filter_uses_bind_param(self):
        """Ticker list must use :tickers bind param, not f-string expansion."""
        from unittest.mock import patch, MagicMock
        from services.retrieval.doc_retriever import _postgres_vector_retrieve

        fake_embedding = [0.5] * 768
        ticker = "RELIANCE"

        captured_sql: list[str] = []
        captured_params: list[dict] = []

        mock_db = MagicMock()

        def capturing_execute(sql_obj, params):
            captured_sql.append(str(sql_obj))
            captured_params.append(dict(params))
            return MagicMock(fetchall=MagicMock(return_value=[]))

        mock_db.execute = capturing_execute
        mock_db.close = MagicMock()

        with (
            patch("services.retrieval.doc_retriever._IS_POSTGRES", True),
            patch(
                "services.embedding.gemini_embedder.embed_texts",
                return_value=[fake_embedding],
            ),
            patch("services.db.session.SessionLocal", return_value=mock_db),
        ):
            _postgres_vector_retrieve(
                query="test",
                tickers=[ticker],
                doc_types=["filing"],
                max_age_days=30,
                k=5,
            )

        assert captured_params, "db.execute() was never called"
        # Ticker value must be in params, not interpolated as a string literal in SQL
        assert "tickers" in captured_params[0], (
            f"Expected 'tickers' in bind params, got: {list(captured_params[0].keys())}"
        )

    def test_no_embedding_returns_none_gracefully(self):
        """When embed_texts fails, _postgres_vector_retrieve returns None (falls back to text)."""
        from unittest.mock import patch
        from services.retrieval.doc_retriever import _postgres_vector_retrieve

        with (
            patch("services.retrieval.doc_retriever._IS_POSTGRES", True),
            patch(
                "services.embedding.gemini_embedder.embed_texts",
                side_effect=RuntimeError("embed failed"),
            ),
        ):
            result = _postgres_vector_retrieve(
                query="test", tickers=["RELIANCE"], doc_types=["filing"],
                max_age_days=30, k=5,
            )

        assert result is None, "Should return None when embed fails, to trigger text-rank fallback"

    def test_not_postgres_returns_none(self):
        """On non-Postgres backends, _postgres_vector_retrieve returns None immediately."""
        from unittest.mock import patch
        from services.retrieval.doc_retriever import _postgres_vector_retrieve

        with patch("services.retrieval.doc_retriever._IS_POSTGRES", False):
            result = _postgres_vector_retrieve(
                query="test", tickers=[], doc_types=[], max_age_days=30, k=5
            )

        assert result is None
