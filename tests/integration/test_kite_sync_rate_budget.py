"""Load tests for Bug M6: KiteSyncWorker rate budget at 2× peak concurrency.

The Kite Connect API allows ≤ 10 calls/second per API key (max_rps=10).
At 2× peak concurrency (20 simultaneous users), the worker must:
  1. Not drop any sync jobs
  2. Respect the rate limit (≥ 1s elapsed for 10 sequential calls at max_rps=10)
  3. Deduplicate concurrent enqueues for the same user

Before fix: no load test existed. The rate limit was asserted at unit level only.
After fix: this test suite validates behaviour under 2× peak concurrency.
"""
from __future__ import annotations

import threading
import time

import pytest

pytestmark = pytest.mark.integration

_PEAK_RPS = 10        # Kite API limit
_PEAK_USERS = 10      # peak concurrent users
_DOUBLE_PEAK = 20     # 2× peak — the load test target


class TestKiteSyncWorkerRateBudget:
    """KiteSyncWorker must handle 2× peak concurrent enqueues safely."""

    def _make_worker(self, sync_fn=None, max_rps=_PEAK_RPS):
        from services.chat.kite_sync_worker import KiteSyncWorker
        if sync_fn is None:
            sync_fn = lambda user_id: [{"symbol": "RELIANCE"}]
        return KiteSyncWorker(sync_fn=sync_fn, max_rps=max_rps)

    def test_all_2x_peak_jobs_complete(self):
        """20 distinct users enqueued concurrently — all must be processed."""
        completed = []
        lock = threading.Lock()

        def sync_fn(user_id):
            with lock:
                completed.append(user_id)
            return []

        worker = self._make_worker(sync_fn=sync_fn, max_rps=_PEAK_RPS)

        users = [f"user_{i}" for i in range(_DOUBLE_PEAK)]
        threads = [threading.Thread(target=worker.enqueue, args=(u,)) for u in users]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        # Drain with generous timeout for 20 calls at max_rps=10 (≥ 2s)
        worker.drain(timeout_s=10.0)

        assert len(completed) == _DOUBLE_PEAK, (
            f"Expected {_DOUBLE_PEAK} completed syncs, got {len(completed)}. "
            f"Jobs lost: {set(users) - set(completed)}"
        )

    def test_rate_limit_respected_at_2x_peak(self):
        """20 calls at max_rps=10 must take ≥ 1.5s (rate budget enforced)."""
        call_times: list[float] = []
        lock = threading.Lock()

        def timed_sync(user_id):
            with lock:
                call_times.append(time.monotonic())
            return []

        worker = self._make_worker(sync_fn=timed_sync, max_rps=_PEAK_RPS)

        for i in range(_DOUBLE_PEAK):
            worker.enqueue(f"user_{i}")

        t0 = time.monotonic()
        worker.drain(timeout_s=15.0)
        elapsed = time.monotonic() - t0

        assert elapsed >= 1.5, (
            f"Bug M6: 20 Kite calls completed in {elapsed:.2f}s — "
            f"expected ≥ 1.5s at max_rps=10 (rate limit not enforced)"
        )
        assert len(call_times) == _DOUBLE_PEAK, (
            f"Expected {_DOUBLE_PEAK} sync calls, got {len(call_times)}"
        )

    def test_deduplication_prevents_duplicate_syncs_under_load(self):
        """Concurrent enqueues for the SAME user must deduplicate to 1 sync."""
        sync_count = [0]
        lock = threading.Lock()

        def counting_sync(user_id):
            with lock:
                sync_count[0] += 1
            return []

        worker = self._make_worker(sync_fn=counting_sync, max_rps=100)  # fast for dedup test

        # 10 threads all enqueue the same user at once
        threads = [
            threading.Thread(target=worker.enqueue, args=("shared_user",))
            for _ in range(10)
        ]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        worker.drain(timeout_s=5.0)

        assert sync_count[0] == 1, (
            f"Bug M6: concurrent enqueues for same user should deduplicate to 1 sync, "
            f"got {sync_count[0]} syncs"
        )

    def test_exception_in_sync_does_not_halt_queue(self):
        """A failing sync for one user must not block remaining jobs in the queue."""
        completed = []
        lock = threading.Lock()

        def flaky_sync(user_id):
            if user_id == "bad_user":
                raise RuntimeError("Kite API error")
            with lock:
                completed.append(user_id)
            return []

        worker = self._make_worker(sync_fn=flaky_sync, max_rps=100)

        good_users = [f"user_{i}" for i in range(5)]
        for u in good_users + ["bad_user"]:
            worker.enqueue(u)

        worker.drain(timeout_s=5.0)

        assert len(completed) == 5, (
            f"Exception in one sync must not halt others. "
            f"Completed: {completed}, expected {good_users}"
        )

    def test_last_synced_at_updated_after_successful_sync(self):
        """last_synced_at(user_id) must return a non-None timestamp after sync."""
        worker = self._make_worker(sync_fn=lambda u: [])

        worker.enqueue("user_ts")
        worker.drain(timeout_s=5.0)

        ts = worker.last_synced_at("user_ts")
        assert ts is not None, "last_synced_at must be set after successful sync"
        # Must be a valid ISO timestamp string
        import datetime
        try:
            datetime.datetime.fromisoformat(ts)
        except ValueError:
            pytest.fail(f"last_synced_at returned non-ISO value: {ts!r}")

    def test_last_synced_at_not_updated_on_failure(self):
        """last_synced_at must remain None when sync raises an exception."""
        worker = self._make_worker(
            sync_fn=lambda u: (_ for _ in ()).throw(RuntimeError("fail"))
        )

        worker.enqueue("fail_user")
        worker.drain(timeout_s=5.0)

        ts = worker.last_synced_at("fail_user")
        assert ts is None, (
            f"last_synced_at must be None after failed sync, got {ts!r}"
        )
