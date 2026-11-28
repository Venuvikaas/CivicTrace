"""Request-scoped dependencies: DB session + principal + authorized context.

Router scope setup validates persisted membership and parent ownership before
installing RLS claims. Application commands independently enforce capability and
child-resource scope; a context's submitted IDs alone never grant authority.
"""

from __future__ import annotations

from collections.abc import Generator
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, Header, Query, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from civictrace.application.authz import (
    ActorContext,
    require_case_capability,
    require_workspace_access,
)
from civictrace.infrastructure.db import session_factory
from civictrace.infrastructure.oidc import Principal, resolve_principal


def get_session() -> Generator[Session, None, None]:
    session = session_factory()()
    try:
        yield session
    finally:
        session.close()


def get_principal(
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    authorization: Annotated[str | None, Header()] = None,
    x_test_issuer: Annotated[str | None, Header()] = None,
    x_test_subject: Annotated[str | None, Header()] = None,
    _credentials: Annotated[
        HTTPAuthorizationCredentials | None, Depends(HTTPBearer(auto_error=False))
    ] = None,
) -> Principal:
    principal = resolve_principal(session, authorization, x_test_issuer, x_test_subject)
    session.info["ct_request_id"] = getattr(request.state, "correlation_id", "")
    session.info["ct_trace_id"] = getattr(request.state, "trace_id", "")
    from civictrace.infrastructure.postgres_context import is_postgres, set_scope

    if is_postgres(session):
        session.info["ct_request_actor"] = principal.user_id
        set_scope(session, principal.user_id)
        workspace = request.path_params.get("workspace_id") or request.query_params.get(
            "workspace_id"
        )
        if workspace:
            from civictrace.domain.identity import DomainError
            from civictrace.domain.integrity import IntegrityError

            try:
                require_workspace_access(session, ActorContext(principal.user_id, str(workspace)))
            except DomainError:
                raise IntegrityError("not_found", "Not found.", 404) from None
    return principal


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
    """Validate workspace visibility or exact case grant, then install RLS scope.

    Case-only invitations are supported; denied/mismatched scope is not found.
    Routers also use set_rls_context directly and commands recheck capabilities.
    """
    set_rls_context(session, workspace_id, principal.user_id, case_id or "")
    return AuthorizedContext(
        principal=principal,
        workspace_id=workspace_id,
        case_id=case_id or "",
    )


def set_rls_context(session: Session, workspace_id: str, user_id: str, case_id: str = "") -> None:
    """Verify actual scope before installing transaction-local RLS claims.

    This is defense in depth; application commands independently require the
    same persisted authority. Resource-specific capability checks remain there.
    """
    from civictrace.domain.identity import DomainError

    try:
        ctx = ActorContext(user_id, workspace_id, case_id or None)
        if case_id:
            require_case_capability(session, ctx, "source_read")
        else:
            require_workspace_access(session, ctx)
    except DomainError:
        from civictrace.domain.integrity import IntegrityError

        raise IntegrityError("not_found", "Not found.", 404) from None
    bind = session.bind
    if bind is None or getattr(bind.dialect, "name", "") != "postgresql":
        return
    from civictrace.infrastructure.postgres_context import set_scope

    set_scope(session, user_id, workspace_id, case_id)
