"""In-process request metrics.

Deliberately dependency-free: no Prometheus client, no StatsD, no exporter.
A single-process counter set is honest about what it is — enough to answer
"what is slow and what is failing" from `/metrics/runtime`, and small enough
that it cannot become a reliability problem of its own.

Limitations, stated plainly because they matter for interpreting the numbers:
  * per-process — behind multiple workers each has its own view;
  * in-memory — reset on restart, never persisted;
  * latency is a bounded-reservoir p50/p95, not an exact quantile.

Swapping this for prometheus-client is a contained change: the middleware only
calls `METRICS.observe()`.
"""

from __future__ import annotations

import threading
from collections import defaultdict
from typing import Any, Dict, List

# Per-route latency samples are capped so memory stays flat under sustained
# load; once full, the window keeps the most recent samples.
_MAX_SAMPLES = 512


class _Metrics:
    """Thread-safe request counters and latency reservoirs."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._requests: Dict[str, int] = defaultdict(int)
        self._errors: Dict[str, int] = defaultdict(int)
        self._status: Dict[int, int] = defaultdict(int)
        self._latency: Dict[str, List[float]] = defaultdict(list)

    def observe(self, route: str, method: str, status: int, duration_ms: float) -> None:
        key = f"{method} {route}"
        with self._lock:
            self._requests[key] += 1
            self._status[status] += 1
            if status >= 500:
                self._errors[key] += 1

            samples = self._latency[key]
            samples.append(duration_ms)
            if len(samples) > _MAX_SAMPLES:
                # Drop the oldest half in one slice rather than popping per
                # request — O(n) amortised over n/2 requests instead of per call.
                del samples[: _MAX_SAMPLES // 2]

    def reset(self) -> None:
        with self._lock:
            self._requests.clear()
            self._errors.clear()
            self._status.clear()
            self._latency.clear()

    def snapshot(self) -> Dict[str, Any]:
        with self._lock:
            routes = {}
            for key, count in sorted(
                self._requests.items(), key=lambda kv: kv[1], reverse=True
            ):
                samples = sorted(self._latency.get(key, []))
                routes[key] = {
                    "requests": count,
                    "errors_5xx": self._errors.get(key, 0),
                    "p50_ms": _percentile(samples, 0.50),
                    "p95_ms": _percentile(samples, 0.95),
                    "max_ms": round(samples[-1], 2) if samples else None,
                }
            total = sum(self._requests.values())
            return {
                "total_requests": total,
                "total_errors_5xx": sum(self._errors.values()),
                "status_counts": dict(sorted(self._status.items())),
                "routes": routes,
                "note": (
                    "per-process, in-memory, reset on restart; "
                    "latency from a bounded recent-sample window"
                ),
            }


def _percentile(sorted_samples: List[float], q: float) -> float | None:
    """Nearest-rank percentile over a pre-sorted list."""
    if not sorted_samples:
        return None
    idx = min(int(q * len(sorted_samples)), len(sorted_samples) - 1)
    return round(sorted_samples[idx], 2)


METRICS = _Metrics()


def snapshot() -> Dict[str, Any]:
    return METRICS.snapshot()
