"""Engine/session factory. Postgres in production; SQLite for tests and local servers."""

from __future__ import annotations

from functools import lru_cache

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from apps.api.config import settings


@lru_cache(maxsize=8)
def get_engine(url: str):  # type: ignore[no-untyped-def]
    if url.startswith("sqlite"):
        if url in ("sqlite://", "sqlite:///:memory:"):
            # In-memory database: a single shared connection is required,
            # and callers are single-threaded test/script harnesses.
            return create_engine(
                url, connect_args={"check_same_thread": False}, poolclass=StaticPool
            )
        # File-backed SQLite under a threaded server (uvicorn worker
        # threads, `make dev`, live E2E): StaticPool shares one connection
        # across threads and fails with sqlite3.InterfaceError under
        # concurrent requests. A regular pool gives each thread its own
        # connection instead.
        return create_engine(url, connect_args={"check_same_thread": False})
    return create_engine(url, pool_pre_ping=True)


def session_factory(url: str | None = None) -> sessionmaker[Session]:
    return sessionmaker(bind=get_engine(url or settings.database_url), expire_on_commit=False)
