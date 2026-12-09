"""Concurrent load test against a running Stoxy API.

Dependency-free (stdlib threads + urllib) so it runs anywhere the app runs,
with no extra install and nothing to configure.

    python -m scripts.loadtest --url http://localhost:8000 \
        --path /portfolio/holdings --concurrency 20 --requests 400

Reports p50/p90/p95/p99, throughput, and a status-code breakdown, then exits
non-zero if the error rate or p95 breaches the thresholds — so it is usable as
a CI gate, not just a human-readable report.

Scope, stated honestly: this measures a single API instance over loopback. It
does not model real user concurrency, network latency, broker rate limits, or
database contention under production data volumes.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import threading
import time
import urllib.error
import urllib.request
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import List, Tuple


def _one_request(url: str, token: str, timeout: float) -> Tuple[int, float]:
    """Issue one GET. Returns (status_code, elapsed_ms); 0 means transport error."""
    req = urllib.request.Request(url, method="GET")
    if token:
        req.add_header("Authorization", f"Bearer {token}")

    started = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            resp.read()
            status = resp.status
    except urllib.error.HTTPError as exc:
        status = exc.code          # a 4xx/5xx is a real response, not a failure to connect
    except Exception:
        status = 0                 # timeout, refused, reset
    return status, (time.perf_counter() - started) * 1000


def _pct(samples: List[float], q: float) -> float:
    """Nearest-rank percentile over a pre-sorted list."""
    if not samples:
        return 0.0
    return samples[min(int(q * len(samples)), len(samples) - 1)]


def run(
    base_url: str,
    path: str,
    concurrency: int,
    total: int,
    token: str,
    timeout: float,
) -> dict:
    url = base_url.rstrip("/") + path
    latencies: List[float] = []
    statuses: Counter = Counter()
    lock = threading.Lock()

    wall_start = time.perf_counter()
    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        futures = [pool.submit(_one_request, url, token, timeout) for _ in range(total)]
        for fut in as_completed(futures):
            status, ms = fut.result()
            with lock:
                latencies.append(ms)
                statuses[status] += 1
    wall = time.perf_counter() - wall_start

    latencies.sort()
    ok = sum(c for s, c in statuses.items() if 200 <= s < 400)
    return {
        "url": url,
        "concurrency": concurrency,
        "requests": total,
        "wall_seconds": round(wall, 2),
        "throughput_rps": round(total / wall, 1) if wall > 0 else 0.0,
        "success": ok,
        "error_rate_pct": round((total - ok) / total * 100, 2) if total else 0.0,
        "latency_ms": {
            "min": round(latencies[0], 1) if latencies else 0.0,
            "p50": round(_pct(latencies, 0.50), 1),
            "p90": round(_pct(latencies, 0.90), 1),
            "p95": round(_pct(latencies, 0.95), 1),
            "p99": round(_pct(latencies, 0.99), 1),
            "max": round(latencies[-1], 1) if latencies else 0.0,
            "mean": round(statistics.fmean(latencies), 1) if latencies else 0.0,
        },
        "status_counts": {("transport_error" if s == 0 else str(s)): c
                          for s, c in sorted(statuses.items())},
    }


def main(argv: List[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--url", default="http://localhost:8000", help="API base URL")
    ap.add_argument("--path", default="/health", help="path to hit")
    ap.add_argument("-c", "--concurrency", type=int, default=10)
    ap.add_argument("-n", "--requests", type=int, default=200)
    ap.add_argument("--token", default="dev", help="bearer token (dev bypass by default)")
    ap.add_argument("--timeout", type=float, default=30.0)
    ap.add_argument("--max-error-rate", type=float, default=1.0,
                    help="fail above this error%% (default 1.0)")
    ap.add_argument("--max-p95-ms", type=float, default=0.0,
                    help="fail above this p95 in ms (0 = no threshold)")
    ap.add_argument("--json", action="store_true", help="emit JSON only")
    args = ap.parse_args(argv)

    result = run(args.url, args.path, args.concurrency, args.requests,
                 args.token, args.timeout)

    if args.json:
        print(json.dumps(result, indent=2))
    else:
        lat = result["latency_ms"]
        print(f"\n{result['url']}  c={result['concurrency']} n={result['requests']}")
        print(f"  throughput   {result['throughput_rps']} req/s over {result['wall_seconds']}s")
        print(f"  success      {result['success']}/{result['requests']} "
              f"({100 - result['error_rate_pct']:.1f}%)")
        print(f"  latency ms   p50={lat['p50']}  p90={lat['p90']}  "
              f"p95={lat['p95']}  p99={lat['p99']}  max={lat['max']}")
        print(f"  statuses     {result['status_counts']}")

    failures = []
    if result["error_rate_pct"] > args.max_error_rate:
        failures.append(
            f"error rate {result['error_rate_pct']}% > {args.max_error_rate}%"
        )
    if args.max_p95_ms and result["latency_ms"]["p95"] > args.max_p95_ms:
        failures.append(
            f"p95 {result['latency_ms']['p95']}ms > {args.max_p95_ms}ms"
        )

    if failures:
        print("\nFAILED: " + "; ".join(failures), file=sys.stderr)
        return 1
    print("\nPASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
