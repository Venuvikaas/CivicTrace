"""Minimal in-process request metrics (Phase-12 task T8).

Stdlib only: per-(method, route, status) counters plus latency sums behind
a lock, exposed as JSON at GET /api/v1/metrics. Counters reset on process
restart and are never persisted; they exist for operator visibility, not
for billing or SLO accounting. Requests that match no declared route are
recorded under the constant route label "unmatched" so arbitrary URL paths
cannot create unbounded metric keys.

Explicitly out of scope: distributed tracing. `trace_id` fields stay
unpopulated and no OTel SDK is wired; operator scope is documented in
docs/runbooks/operations.md ("Observability").
"""

from __future__ import annotations

import logging
import threading
import time
from typing import Any

log = logging.getLogger("civictrace.api.metrics")

_lock = threading.Lock()
_counts: dict[tuple[str, str, int], int] = {}
_latency_ms_sum: dict[tuple[str, str], float] = {}
_started_at = time.time()


def record_request(method: str, route: str, status: int, elapsed_ms: float) -> None:
    """Record one completed request; never raises."""
    try:
        key = (method, route, int(status))
        with _lock:
            _counts[key] = _counts.get(key, 0) + 1
            aggregate = (method, route)
            _latency_ms_sum[aggregate] = _latency_ms_sum.get(aggregate, 0.0) + float(elapsed_ms)
    except Exception as e:
        # Metrics must never break request handling; log and continue.
        log.debug("metrics record failed: %s", e)


def snapshot() -> dict[str, Any]:
    """Return the current counters; safe to serialize as JSON."""
    with _lock:
        requests = [
            {"method": method, "route": route, "status": status, "count": count}
            for (method, route, status), count in sorted(_counts.items())
        ]
        latency: dict[str, dict[str, float]] = {}
        for (method, route), total in sorted(_latency_ms_sum.items()):
            count = sum(c for (m, r, _s), c in _counts.items() if m == method and r == route)
            latency[f"{method} {route}"] = {
                "count": float(count),
                "sum_ms": total,
                "avg_ms": (total / count) if count else 0.0,
            }
    return {
        "uptime_seconds": round(time.time() - _started_at, 3),
        "requests": requests,
        "latency_ms": latency,
    }


def reset() -> None:
    """Clear all counters (tests only)."""
    with _lock:
        _counts.clear()
        _latency_ms_sum.clear()
