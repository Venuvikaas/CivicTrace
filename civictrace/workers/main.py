"""Processing consumer. Delivery/lease maintenance is a separate dispatcher service."""

from __future__ import annotations

import os
import signal
import sys
from pathlib import Path
from threading import Event

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))


def main() -> None:
    try:
        _run()
    except Exception:
        print("[worker] unavailable; details withheld", flush=True)
        raise SystemExit(1) from None


def _run() -> None:
    import dramatiq
    from dramatiq.results import Results
    from dramatiq.results.backends import RedisBackend
    from sqlalchemy import text

    from civictrace.infrastructure.auth_config import auth_settings
    from civictrace.infrastructure.delivery_broker import queue_publisher
    from civictrace.infrastructure.worker_db import worker_sessions

    auth_settings()
    with worker_sessions()() as session:
        session.execute(
            text("SELECT 1")
        )  # Validate the existing restricted runtime; no schema init.
    publisher = queue_publisher()
    publisher.client.ping()
    broker = publisher.broker
    results = Results(backend=RedisBackend(client=publisher.client))  # type: ignore[no-untyped-call]
    broker.add_middleware(results)
    dramatiq.set_broker(broker)
    from civictrace.workers.actors import register_actors

    register_actors(broker)
    worker = dramatiq.Worker(broker, worker_threads=4)
    stopping = Event()

    def shutdown(signum: int, frame: object) -> None:
        stopping.set()

    signal.signal(signal.SIGTERM, shutdown)
    signal.signal(signal.SIGINT, shutdown)
    worker.start()
    print(f"[worker] started (pid={os.getpid()})", flush=True)
    try:
        while not stopping.wait(1):
            pass
    finally:
        worker.stop(timeout=60_000)
        broker.close()


if __name__ == "__main__":
    main()
