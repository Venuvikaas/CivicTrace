"""Dedicated durable-outbox and lease-recovery service; never executes parsers."""

from __future__ import annotations

import os
import signal
from collections.abc import Iterator
from contextlib import contextmanager
from threading import Event

from sqlalchemy.orm import Session

from civictrace.application.delivery import Publisher, delivery_unavailable
from civictrace.application.ingest import (
    dispatch_pending_outbox,
    recover_stale_leases,
    recover_unstarted_deliveries,
)
from civictrace.application.operations import MaintenanceService
from civictrace.infrastructure.delivery_broker import queue_publisher
from civictrace.infrastructure.postgres_context import control_session
from civictrace.infrastructure.worker_db import worker_sessions


@contextmanager
def maintenance_database() -> Iterator[Session]:
    if os.environ.get("CIVICTRACE_MAINTENANCE_DATABASE_URL", "").startswith("postgresql"):
        with control_session(maintenance=True) as session:
            yield session
        return
    if os.environ.get("CIVICTRACE_ENV") not in {"development", "test"}:
        raise delivery_unavailable()
    with worker_sessions()() as session:
        if session.get_bind().dialect.name != "sqlite":
            raise delivery_unavailable()
        yield session


def dispatch_once(session: Session, publisher: Publisher) -> dict[str, int]:
    expired = recover_stale_leases(session, operator=MaintenanceService("leases"))
    delayed = recover_unstarted_deliveries(session, operator=MaintenanceService("outbox"))
    published = dispatch_pending_outbox(session, publisher, operator=MaintenanceService("outbox"))
    return {"expired_leases": expired, "redelivery_scheduled": delayed, "published": published}


def main() -> None:
    publisher = None
    try:
        publisher = queue_publisher()
        publisher.client.ping()
        # Database/role verification precedes any declaration of readiness.
        with maintenance_database() as session:
            session.connection()
        stopping = Event()

        def shutdown(signum: int, frame: object) -> None:
            stopping.set()

        signal.signal(signal.SIGTERM, shutdown)
        signal.signal(signal.SIGINT, shutdown)
        print("[dispatcher] started", flush=True)
        while not stopping.is_set():
            try:
                with maintenance_database() as session:
                    result = dispatch_once(session, publisher)
                if any(result.values()):
                    print(f"[dispatcher] {result}", flush=True)
            except Exception:
                print("[dispatcher] delivery unavailable; durable work retained", flush=True)
            stopping.wait(5)
    except Exception:
        print("[dispatcher] unavailable; details withheld", flush=True)
        raise SystemExit(1) from None
    finally:
        if publisher is not None:
            publisher.broker.close()


if __name__ == "__main__":
    main()
