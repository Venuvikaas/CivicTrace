"""Request-scoped dependencies: DB session + principal + authorized context.

The authorized context is the single chokepoint for workspace/case access:
every router depends on it, and it verifies membership + sets RLS before
any handler body runs. This prevents IDOR-by-omission on new endpoints.
"""

from __future__ import annotations

from collections.abc import Generator
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, Header, HTTPException, Query
from sqlalchemy import text
from sqlalchemy.orm import Session

from civictrace.application.authz import workspace_role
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


@dataclass(frozen=True)
class AuthorizedContext:
    principal: Principal
    workspace_id: str
    case_id: str


def get_authorized_context(
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_principal)],
    workspace_id: Annotated[str, Query()],
    case_id: Annotated[str | None, Query()] = None,
) -> AuthorizedContext:
    """Centralized authorization: verify workspace membership + set RLS.

    Every router depends on this. Raises 403 if the principal has no
    active workspace membership. Sets PostgreSQL RLS context before
    returning so all downstream queries are scoped.
    """
    role = workspace_role(session, principal.user_id, workspace_id)
    if role is None:
        raise HTTPException(status_code=403, detail="no workspace membership")

    set_rls_context(session, workspace_id, principal.user_id, case_id or "")
    return AuthorizedContext(
        principal=principal,
        workspace_id=workspace_id,
        case_id=case_id or "",
    )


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
