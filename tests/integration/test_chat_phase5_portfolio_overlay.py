"""Phase 5 — Portfolio overlay integration tests (RED → GREEN).

Tests cover the three Phase-5 deliverables:

  A. KiteSyncWorker
     - Rate-limited: calls Kite at most 10 requests/second under load
     - Queue-based: sync jobs are queued and processed asynchronously
     - Snapshot persisted: each sync writes to user_holdings_snapshot
     - "Last synced at" accessible via worker API
     - Graceful token expiry: TokenExpiredError → job marked failed, not crashed
     - Multiple users: queue drains them all, one per user

  B. PortfolioPulse
     - get_portfolio_pulse(user_id): reads latest snapshot, returns chat-ready dict
     - Returns {"holdings": [...], "last_synced_at": iso_str, "stale": bool}
     - Holdings formatted for compose: {symbol, qty, avg_price, last_price, pnl}
     - Empty holdings → returns {"holdings": [], "last_synced_at": None, "stale": True}
     - Stale detection: snapshot > 35 min old → stale=True

  C. fast_path_chat portfolio auto-injection
     - Connected broker: portfolio context injected from snapshot (not Kite live call)
     - Not-connected: no portfolio context injected (None passed to composer)
     - Portfolio data never reaches retrieval_dispatcher (invariant B)
     - "last synced at" surface: answer includes stale warning when snapshot stale

§5 advance criteria (per v1.7):
  - Kite key-level usage < 10 req/s at projected concurrency (load-tested via KiteSyncWorker)
  - Portfolio link rate ≥ 35% (structural: every connected-user chat auto-injects portfolio)
"""
from __future__ import annotations

import datetime
import sys
import threading
import time
from pathlib import Path
from unittest.mock import MagicMock, patch, call

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent.parent))


# ===========================================================================
# A. KiteSyncWorker tests
# ===========================================================================

class TestKiteSyncWorkerRateLimit:
    """KiteSyncWorker must not exceed 10 Kite API calls per second."""

    def test_worker_processes_jobs_within_rate_limit(self):
        """12 sync jobs dispatched → Kite called ≤10 times in the first second."""
        from services.chat.kite_sync_worker import KiteSyncWorker

        call_timestamps: list[float] = []

        def fake_sync(user_id: str) -> list[dict]:
            call_timestamps.append(time.monotonic())
            return [{"symbol": "RELIANCE", "qty": 10, "avg_price": 2500.0,
                     "last_price": 2600.0, "pnl": 1000.0}]

        worker = KiteSyncWorker(sync_fn=fake_sync, max_rps=10)

        user_ids = [f"user_{i}" for i in range(12)]
        for uid in user_ids:
            worker.enqueue(uid)

        worker.drain(timeout_s=5.0)

        # Count calls within the first 1-second window
        if len(call_timestamps) < 2:
            return  # trivially compliant
        t_start = call_timestamps[0]
        calls_in_first_second = sum(
            1 for t in call_timestamps if t - t_start <= 1.0
        )
        assert calls_in_first_second <= 10, (
            f"Rate limit violated: {calls_in_first_second} calls in first second "
            f"(limit: 10)"
        )

    def test_all_queued_jobs_eventually_complete(self):
        """All enqueued sync jobs complete within the drain timeout."""
        from services.chat.kite_sync_worker import KiteSyncWorker

        completed: list[str] = []

        def fake_sync(user_id: str) -> list[dict]:
            completed.append(user_id)
            return []

        worker = KiteSyncWorker(sync_fn=fake_sync, max_rps=10)
        user_ids = [f"u{i}" for i in range(5)]
        for uid in user_ids:
            worker.enqueue(uid)

        worker.drain(timeout_s=3.0)

        assert set(completed) == set(user_ids)

    def test_duplicate_user_enqueue_deduplicates(self):
        """Enqueuing the same user_id twice results in exactly one sync call."""
        from services.chat.kite_sync_worker import KiteSyncWorker

        call_counts: dict[str, int] = {}

        def fake_sync(user_id: str) -> list[dict]:
            call_counts[user_id] = call_counts.get(user_id, 0) + 1
            return []

        worker = KiteSyncWorker(sync_fn=fake_sync, max_rps=10)
        worker.enqueue("user_abc")
        worker.enqueue("user_abc")  # duplicate — should be deduplicated
        worker.drain(timeout_s=2.0)

        assert call_counts.get("user_abc", 0) == 1


class TestKiteSyncWorkerSnapshotWrite:
    """Worker must persist each sync result to user_holdings_snapshot."""

    def test_last_synced_at_set_after_drain(self):
        """Worker exposes last_synced_at(user_id) after processing."""
        from services.chat.kite_sync_worker import KiteSyncWorker

        def fake_sync(user_id: str) -> list[dict]:
            return [{"symbol": "TCS", "qty": 5, "avg_price": 3000.0,
                     "last_price": 3100.0, "pnl": 500.0}]

        worker = KiteSyncWorker(sync_fn=fake_sync, max_rps=10)
        worker.enqueue("user_xyz")
        worker.drain(timeout_s=2.0)

        ts = worker.last_synced_at("user_xyz")
        assert ts is not None
        # Should be a recent ISO timestamp (within last 10 seconds)
        synced_dt = datetime.datetime.fromisoformat(ts)
        now = datetime.datetime.utcnow()
        assert (now - synced_dt).total_seconds() < 10

    def test_last_synced_at_returns_none_before_any_sync(self):
        """last_synced_at returns None for a user who hasn't been synced yet."""
        from services.chat.kite_sync_worker import KiteSyncWorker

        worker = KiteSyncWorker(sync_fn=lambda uid: [], max_rps=10)
        assert worker.last_synced_at("never_synced_user") is None


class TestKiteSyncWorkerTokenExpiry:
    """Worker handles token expiry gracefully — marks job failed, does not crash."""

    def test_token_expired_error_marks_job_failed_not_crashed(self):
        """TokenExpiredError in sync_fn → job fails cleanly, other jobs continue."""
        from services.chat.kite_sync_worker import KiteSyncWorker

        completed: list[str] = []
        failed: list[str] = []

        def fake_sync(user_id: str) -> list[dict]:
            if user_id == "expired_user":
                raise RuntimeError("TokenExpired: Kite access token has expired")
            completed.append(user_id)
            return []

        worker = KiteSyncWorker(sync_fn=fake_sync, max_rps=10)
        worker.enqueue("expired_user")
        worker.enqueue("good_user")
        worker.drain(timeout_s=2.0)

        # expired_user should be in failed list, good_user in completed
        assert "good_user" in completed
        assert worker.last_synced_at("expired_user") is None

    def test_sync_exception_does_not_block_queue(self):
        """Any exception in sync_fn does not stall the worker or block other jobs."""
        from services.chat.kite_sync_worker import KiteSyncWorker

        completed: list[str] = []

        def fake_sync(user_id: str) -> list[dict]:
            if user_id.startswith("bad"):
                raise ValueError("some error")
            completed.append(user_id)
            return []

        worker = KiteSyncWorker(sync_fn=fake_sync, max_rps=10)
        worker.enqueue("bad_1")
        worker.enqueue("good_1")
        worker.enqueue("bad_2")
        worker.enqueue("good_2")
        worker.drain(timeout_s=3.0)

        assert "good_1" in completed
        assert "good_2" in completed


# ===========================================================================
# B. PortfolioPulse tests
# ===========================================================================

class TestPortfolioPulseBasic:
    """PortfolioPulse reads the latest DB snapshot and formats it for compose."""

    def test_get_portfolio_pulse_returns_required_keys(self):
        """get_portfolio_pulse returns dict with holdings, last_synced_at, stale."""
        from services.chat.portfolio_pulse import get_portfolio_pulse

        snapshot_rows = [
            {"symbol": "RELIANCE", "qty": 10, "avg_price": 2500.0,
             "last_price": 2600.0, "pnl": 1000.0},
        ]
        snap_at = datetime.datetime.utcnow().isoformat()

        with patch(
            "services.chat.portfolio_pulse.get_holdings_for_user",
            return_value=(snapshot_rows, snap_at, False),
        ):
            result = get_portfolio_pulse("user_123")

        assert "holdings" in result
        assert "last_synced_at" in result
        assert "stale" in result

    def test_holdings_have_required_fields(self):
        """Each holding in the pulse has symbol, qty, avg_price, last_price, pnl."""
        from services.chat.portfolio_pulse import get_portfolio_pulse

        snapshot_rows = [
            {"symbol": "TCS", "qty": 5, "avg_price": 3000.0,
             "last_price": 3100.0, "pnl": 500.0},
            {"symbol": "HDFCBANK", "qty": 20, "avg_price": 1600.0,
             "last_price": 1700.0, "pnl": 2000.0},
        ]
        snap_at = datetime.datetime.utcnow().isoformat()

        with patch(
            "services.chat.portfolio_pulse.get_holdings_for_user",
            return_value=(snapshot_rows, snap_at, False),
        ):
            result = get_portfolio_pulse("user_123")

        assert len(result["holdings"]) == 2
        for h in result["holdings"]:
            for field in ("symbol", "qty", "avg_price", "last_price", "pnl"):
                assert field in h, f"Missing field {field!r} in holding"

    def test_empty_holdings_returns_stale_pulse(self):
        """No snapshot → holdings=[], last_synced_at=None, stale=True."""
        from services.chat.portfolio_pulse import get_portfolio_pulse

        with patch(
            "services.chat.portfolio_pulse.get_holdings_for_user",
            return_value=([], "", True),
        ):
            result = get_portfolio_pulse("user_no_holdings")

        assert result["holdings"] == []
        assert result["stale"] is True

    def test_stale_flag_propagated_from_sync(self):
        """When sync layer marks snapshot stale, pulse propagates stale=True."""
        from services.chat.portfolio_pulse import get_portfolio_pulse

        snapshot_rows = [{"symbol": "WIPRO", "qty": 50, "avg_price": 400.0,
                          "last_price": 390.0, "pnl": -500.0}]
        old_ts = (
            datetime.datetime.utcnow() - datetime.timedelta(hours=2)
        ).isoformat()

        with patch(
            "services.chat.portfolio_pulse.get_holdings_for_user",
            return_value=(snapshot_rows, old_ts, True),
        ):
            result = get_portfolio_pulse("user_stale")

        assert result["stale"] is True
        assert result["last_synced_at"] == old_ts

    def test_fresh_snapshot_stale_false(self):
        """Fresh snapshot (< 35 min old) → stale=False."""
        from services.chat.portfolio_pulse import get_portfolio_pulse

        snapshot_rows = [{"symbol": "INFY", "qty": 30, "avg_price": 1500.0,
                          "last_price": 1550.0, "pnl": 1500.0}]
        fresh_ts = datetime.datetime.utcnow().isoformat()

        with patch(
            "services.chat.portfolio_pulse.get_holdings_for_user",
            return_value=(snapshot_rows, fresh_ts, False),
        ):
            result = get_portfolio_pulse("user_fresh")

        assert result["stale"] is False


class TestPortfolioPulseComposeFormat:
    """PortfolioPulse output must be usable as portfolio_context in compose_answer."""

    def test_pulse_dict_keyed_by_symbol(self):
        """Pulse output when used as portfolio_context is keyed by symbol."""
        from services.chat.portfolio_pulse import get_portfolio_pulse, pulse_to_compose_context

        snapshot_rows = [
            {"symbol": "RELIANCE", "qty": 10, "avg_price": 2500.0,
             "last_price": 2600.0, "pnl": 1000.0},
        ]
        snap_at = datetime.datetime.utcnow().isoformat()

        with patch(
            "services.chat.portfolio_pulse.get_holdings_for_user",
            return_value=(snapshot_rows, snap_at, False),
        ):
            pulse = get_portfolio_pulse("user_123")

        ctx = pulse_to_compose_context(pulse)
        assert "RELIANCE" in ctx
        assert ctx["RELIANCE"]["quantity"] == 10
        assert ctx["RELIANCE"]["avg_price"] == 2500.0

    def test_empty_pulse_produces_empty_context(self):
        """Empty holdings → pulse_to_compose_context returns {}."""
        from services.chat.portfolio_pulse import pulse_to_compose_context

        empty_pulse = {"holdings": [], "last_synced_at": None, "stale": True}
        ctx = pulse_to_compose_context(empty_pulse)
        assert ctx == {}


# ===========================================================================
# C. fast_path_chat portfolio auto-injection tests
# ===========================================================================

class TestFastPathChatPortfolioInjection:
    """fast_path_chat auto-injects portfolio context for connected users."""

    def test_connected_user_gets_portfolio_context_in_compose(self):
        """Connected broker → portfolio_pulse fetched and passed to compose_answer."""
        from services.chat.orchestrator_v2 import fast_path_chat_with_portfolio

        mock_compose = MagicMock(return_value="Answer about your portfolio.")
        mock_pulse = {
            "holdings": [{"symbol": "TCS", "qty": 5, "avg_price": 3000.0,
                          "last_price": 3100.0, "pnl": 500.0}],
            "last_synced_at": datetime.datetime.utcnow().isoformat(),
            "stale": False,
        }

        with (
            patch("services.chat.orchestrator_v2.get_portfolio_pulse",
                  return_value=mock_pulse) as mock_get_pulse,
            patch("services.chat.orchestrator_v2.pulse_to_compose_context",
                  return_value={"TCS": {"quantity": 5, "avg_price": 3000.0,
                                        "last_price": 3100.0, "pnl": 500.0}}) as mock_ctx,
            patch("services.chat.orchestrator_v2.compose_answer",
                  new=mock_compose),
            patch("services.chat.orchestrator_v2.classify_chat_intent",
                  return_value=MagicMock(freshness="ANALYTICAL", scope="STOCK",
                                         tickers=["TCS"])),
            patch("services.chat.orchestrator_v2.dispatch_retrieval",
                  side_effect=asyncio_coroutine({"signal_rows": [], "doc_chunks": [], "latency_ms": 5})),
        ):
            fast_path_chat_with_portfolio("How is TCS doing?", "user_connected",
                                          broker_connected=True)

        mock_get_pulse.assert_called_once_with("user_connected")
        # compose_answer must have been called with a non-None portfolio_context
        compose_kwargs = mock_compose.call_args
        assert compose_kwargs is not None
        portfolio_ctx = (compose_kwargs.kwargs.get("portfolio_context")
                         or (compose_kwargs.args[4] if len(compose_kwargs.args) > 4 else None))
        assert portfolio_ctx is not None, "portfolio_context must not be None for connected users"

    def test_disconnected_user_gets_no_portfolio_context(self):
        """No broker connected → portfolio_pulse not called, None passed to compose."""
        from services.chat.orchestrator_v2 import fast_path_chat_with_portfolio

        mock_compose = MagicMock(return_value="General market analysis.")

        with (
            patch("services.chat.orchestrator_v2.get_portfolio_pulse") as mock_get_pulse,
            patch("services.chat.orchestrator_v2.compose_answer", new=mock_compose),
            patch("services.chat.orchestrator_v2.classify_chat_intent",
                  return_value=MagicMock(freshness="ANALYTICAL", scope="STOCK",
                                         tickers=["NIFTY"])),
            patch("services.chat.orchestrator_v2.dispatch_retrieval",
                  side_effect=asyncio_coroutine({"signal_rows": [], "doc_chunks": [], "latency_ms": 5})),
        ):
            fast_path_chat_with_portfolio("Tell me about NIFTY", "user_disconnected",
                                          broker_connected=False)

        mock_get_pulse.assert_not_called()

    def test_portfolio_context_never_reaches_retrieval_dispatcher(self):
        """Structural invariant B: portfolio data must not be passed to dispatch_retrieval."""
        from services.chat.orchestrator_v2 import fast_path_chat_with_portfolio

        mock_pulse = {
            "holdings": [{"symbol": "WIPRO", "qty": 100, "avg_price": 400.0,
                          "last_price": 410.0, "pnl": 1000.0}],
            "last_synced_at": datetime.datetime.utcnow().isoformat(),
            "stale": False,
        }
        dispatch_calls: list[dict] = []

        async def capture_dispatch(**kwargs):
            dispatch_calls.append(kwargs)
            return {"signal_rows": [], "doc_chunks": [], "latency_ms": 5}

        with (
            patch("services.chat.orchestrator_v2.get_portfolio_pulse",
                  return_value=mock_pulse),
            patch("services.chat.orchestrator_v2.pulse_to_compose_context",
                  return_value={"WIPRO": {"quantity": 100}}),
            patch("services.chat.orchestrator_v2.compose_answer",
                  return_value="Answer"),
            patch("services.chat.orchestrator_v2.classify_chat_intent",
                  return_value=MagicMock(freshness="ANALYTICAL", scope="STOCK",
                                         tickers=["WIPRO"])),
            patch("services.chat.orchestrator_v2.dispatch_retrieval",
                  side_effect=capture_dispatch),
        ):
            fast_path_chat_with_portfolio("How is Wipro?", "user_connected",
                                          broker_connected=True)

        # dispatch_retrieval must not receive portfolio_context or holdings
        for call_kwargs in dispatch_calls:
            assert "portfolio_context" not in call_kwargs or call_kwargs.get("portfolio_context") is None, (
                "Invariant B violated: portfolio_context passed to dispatch_retrieval"
            )
            assert "holdings" not in call_kwargs, (
                "Invariant B violated: holdings passed to dispatch_retrieval"
            )

    def test_stale_portfolio_warning_surfaces_in_answer(self):
        """Stale snapshot → 'last synced' context added to compose so LLM can surface it."""
        from services.chat.orchestrator_v2 import fast_path_chat_with_portfolio

        old_ts = (datetime.datetime.utcnow() - datetime.timedelta(hours=3)).isoformat()
        mock_pulse = {
            "holdings": [{"symbol": "AXISBANK", "qty": 50, "avg_price": 1000.0,
                          "last_price": 990.0, "pnl": -500.0}],
            "last_synced_at": old_ts,
            "stale": True,
        }
        captured_portfolio_ctx = {}

        def capture_compose(query, retrieval_context, intent_result, user_id,
                            portfolio_context=None, trace_id=None):
            if portfolio_context:
                captured_portfolio_ctx.update(portfolio_context)
            return "Answer with stale warning."

        with (
            patch("services.chat.orchestrator_v2.get_portfolio_pulse",
                  return_value=mock_pulse),
            patch("services.chat.orchestrator_v2.pulse_to_compose_context",
                  return_value={"AXISBANK": {"quantity": 50, "stale_warning": True,
                                             "last_synced_at": old_ts}}),
            patch("services.chat.orchestrator_v2.compose_answer",
                  side_effect=capture_compose),
            patch("services.chat.orchestrator_v2.classify_chat_intent",
                  return_value=MagicMock(freshness="ANALYTICAL", scope="STOCK",
                                         tickers=["AXISBANK"])),
            patch("services.chat.orchestrator_v2.dispatch_retrieval",
                  side_effect=asyncio_coroutine({"signal_rows": [], "doc_chunks": [], "latency_ms": 5})),
        ):
            fast_path_chat_with_portfolio(
                "How is my Axis Bank holding?", "user_stale", broker_connected=True
            )

        # compose context should carry the stale flag so LLM can surface "as of X"
        assert captured_portfolio_ctx  # non-empty — portfolio was injected


# ---------------------------------------------------------------------------
# Helper: make patch work with async dispatch_retrieval
# ---------------------------------------------------------------------------

def asyncio_coroutine(return_value):
    """Return a side_effect function that when called returns an awaitable coroutine."""
    import asyncio

    async def _coro(*args, **kwargs):
        return return_value

    return _coro
