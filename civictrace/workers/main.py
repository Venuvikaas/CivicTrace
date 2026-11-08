"""Worker entrypoint: Dramatiq actor-based stage dispatch with Redis broker.

Consumes processing jobs from a Redis-backed Dramatiq queue, executes stages
in the sandboxed processing pipeline, and records outcomes. Falls back to
in-process execution when Dramatiq/Redis are unavailable (degraded mode).
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main() -> None:
    try:
        import dramatiq
        from dramatiq.brokers.redis import RedisBroker
        from dramatiq.results import Results
        from dramatiq.results.backends import RedisBackend
    except ImportError:
        print("[worker] dramatiq not installed — running in degraded in-process mode")
        _run_degraded()
        return

    redis_url = os.environ.get("REDIS_URL", "redis://localhost:6379/0")
    # Dramatiq ships no type hints for its broker/result factories; these
    # two calls are the entire untyped third-party boundary in this module.
    broker = RedisBroker(url=redis_url)  # type: ignore[no-untyped-call]
    result_backend = RedisBackend(url=redis_url)
    broker.add_middleware(Results(backend=result_backend))  # type: ignore[no-untyped-call]
    dramatiq.set_broker(broker)

    from civictrace.workers.actors import register_actors

    register_actors(broker)

    worker = dramatiq.Worker(broker, worker_threads=4)
    worker.start()
    print(f"[worker] started (pid={os.getpid()}) — waiting for the configured queue")

    try:
        import signal

        def _shutdown(signum: int, frame: object) -> None:
            print(f"[worker] received signal {signum}, shutting down...")
            worker.stop()
            sys.exit(0)

        signal.signal(signal.SIGTERM, _shutdown)
        signal.signal(signal.SIGINT, _shutdown)
    except (AttributeError, ValueError):
        pass

    import time

    while True:
        time.sleep(1)


def _run_degraded() -> None:
    """Degraded mode: poll the outbox table for pending jobs."""
    import time

    from civictrace.infrastructure.worker_db import worker_sessions

    factory = worker_sessions()

    print("[worker] degraded mode — polling outbox every 5s")
    while True:
        try:
            with factory() as session:
                from civictrace.application.ingest import dispatch_pending_outbox
                from civictrace.application.operations import MaintenanceService

                dispatched = dispatch_pending_outbox(
                    session, publish=lambda *a: None, operator=MaintenanceService("outbox")
                )
                if dispatched:
                    print(f"[worker] dispatched {dispatched} jobs")
        except Exception as e:
            print(f"[worker] poll error: {type(e).__name__}; details withheld")
        time.sleep(5)


if __name__ == "__main__":
    main()
