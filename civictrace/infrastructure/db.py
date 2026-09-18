"""Engine/session factory. Postgres in production; SQLite allowed for unit tests."""

from __future__ import annotations

from functools import lru_cache

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from apps.api.config import settings


@lru_cache(maxsize=8)
def get_engine(url: str):  # type: ignore[no-untyped-def]
    if url.startswith("sqlite"):
        return create_engine(url, connect_args={"check_same_thread": False}, poolclass=StaticPool)
    return create_engine(url, pool_pre_ping=True)


def session_factory(url: str | None = None) -> sessionmaker[Session]:
    return sessionmaker(bind=get_engine(url or settings.database_url), expire_on_commit=False)
