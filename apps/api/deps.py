"""Request-scoped dependencies: DB session + principal + RLS context."""

from __future__ import annotations

from collections.abc import Generator
from typing import Annotated

from fastapi import Depends, Header
from sqlalchemy import text
from sqlalchemy.orm import Session

from civictrace.infrastructure.db import session_factory
from civictrace.infrastructure.oidc import Principal, resolve_principal


def get_session() -> Generator[Session, None, None]:
    session = session_factory()()
    try:
        yield session
    finally:
        session.close()


def get_principal(
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
    x_test_issuer: Annotated[str | None, Header()] = None,
    x_test_subject: Annotated[str | None, Header()] = None,
) -> Principal:
    return resolve_principal(session, authorization, x_test_issuer, x_test_subject)


def set_rls_context(session: Session, workspace_id: str, user_id: str, case_id: str = "") -> None:
    """Set transaction-local trusted claims for PostgreSQL RLS (no-op on SQLite)."""
    bind = session.bind
    if bind is None or getattr(bind.dialect, "name", "") != "postgresql":
        return
    session.execute(
        text(
            "SELECT set_config('app.workspace_id', :w, true), "
            "set_config('app.user_id', :u, true), set_config('app.case_id', :c, true)"
        ),
        {"w": workspace_id, "u": user_id, "c": case_id},
    )
