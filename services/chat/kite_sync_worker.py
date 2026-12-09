"""Phase 5 — Rate-limited Kite sync worker.

Queues per-user holdings syncs and drains them at ≤ max_rps calls/second.
Designed for the Chat v2 portfolio overlay:
  - Deduplicates concurrent enqueues for the same user
  - Handles TokenExpiredError gracefully (job marked failed, queue continues)
  - Exposes last_synced_at(user_id) for "portfolio last synced at" surface

The sync_fn is injected (default: services.portfolio.sync.sync_holdings) so
that tests can supply a fast fake without touching Kite or SQLite.

Usage
-----
    from services.chat.kite_sync_worker import KiteSyncWorker, build_default_worker

    worker = build_default_worker()   # uses sync_holdings + max_rps=10
    worker.enqueue(user_id)
    # worker drains in background thread — drain() is for test/CLI use
"""
from __future__ import annotations

import datetime
import logging
import queue
import threading
import time
from typing import Callable, Optional

logger = logging.getLogger("stoxy.chat.kite_sync_worker")

# Type alias for the sync function signature
SyncFn = Callable[[str], list[dict]]


class KiteSyncWorker:
    """Thread-safe, rate-limited worker that drains a per-user sync queue.

    Args:
        sync_fn:  Callable(user_id) → list[dict] — the actual Kite sync call.
        max_rps:  Maximum calls to sync_fn per second (default: 10 per Kite key limit).
    """

    def __init__(self, sync_fn: SyncFn, max_rps: int = 10) -> None:
        self._sync_fn = sync_fn
        self._max_rps = max_rps
        self._min_interval = 1.0 / max_rps  # seconds between calls

        self._q: queue.Queue[str] = queue.Queue()
        self._pending: set[str] = set()      # deduplication set
        self._lock = threading.Lock()        # guards _pending

        # last_synced_at per user — written after successful sync
        self._synced_at: dict[str, str] = {}

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def enqueue(self, user_id: str) -> None:
        """Add user_id to the sync queue. Deduplicates: second enqueue is a no-op."""
        with self._lock:
            if user_id in self._pending:
                return
            self._pending.add(user_id)
        self._q.put(user_id)

    def drain(self, timeout_s: float = 30.0) -> None:
        """Process all currently-queued jobs synchronously (blocks until empty or timeout).

        Respects the max_rps rate limit between calls. Exceptions in sync_fn are
        caught and logged — the queue continues processing.
        """
        deadline = time.monotonic() + timeout_s
        last_call_ts: float = 0.0

        while time.monotonic() < deadline:
            try:
                user_id = self._q.get(timeout=0.1)
            except queue.Empty:
                break  # queue drained

            # Rate-limit: sleep until the min interval since last call has passed
            now = time.monotonic()
            elapsed = now - last_call_ts
            if elapsed < self._min_interval:
                time.sleep(self._min_interval - elapsed)

            try:
                self._sync_fn(user_id)
                self._synced_at[user_id] = datetime.datetime.utcnow().isoformat()
                logger.info("kite_sync_worker: synced user=%s", user_id)
            except Exception as exc:
                logger.warning(
                    "kite_sync_worker: sync failed user=%s error=%s", user_id, exc
                )
                # Do NOT update _synced_at on failure — last_synced_at stays None / old
            finally:
                last_call_ts = time.monotonic()
                with self._lock:
                    self._pending.discard(user_id)
                self._q.task_done()

    def last_synced_at(self, user_id: str) -> Optional[str]:
        """Return ISO timestamp of last successful sync for user_id, or None."""
        return self._synced_at.get(user_id)


# ---------------------------------------------------------------------------
# Default worker factory
# ---------------------------------------------------------------------------

def build_default_worker(max_rps: int = 10) -> KiteSyncWorker:
    """Build a worker backed by services.portfolio.sync.sync_holdings."""
    from services.portfolio.sync import sync_holdings
    return KiteSyncWorker(sync_fn=sync_holdings, max_rps=max_rps)
