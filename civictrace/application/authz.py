"""Application authorization service: workspace/case capability checks.

Grants are never inferred from workspace role alone: every case capability
requires an active CaseMembership row (or workspace_admin acting through an
explicit grant). Workers use a scoped service principal plus job case scope.
"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy.orm import Session

from civictrace.domain.identity import ROLE_CAPABILITIES, DomainError
from civictrace.infrastructure.models_identity import (
    Base,
    Case,
    CaseMembership,
    User,
    Workspace,
    WorkspaceMembership,
)
from civictrace.infrastructure.postgres_context import authorization_session, set_scope


@dataclass(frozen=True)
class ActorContext:
    user_id: str
    workspace_id: str
    case_id: str | None = None


def workspace_role(session: Session, user_id: str, workspace_id: str) -> str | None:
    with authorization_session(session) as metadata:
        return _workspace_role(metadata, user_id, workspace_id)


def _workspace_role(session: Session, user_id: str, workspace_id: str) -> str | None:
    m = (
        session.query(WorkspaceMembership)
        .join(Workspace, Workspace.id == WorkspaceMembership.workspace_id)
        .join(User, User.id == WorkspaceMembership.user_id)
        .populate_existing()
        .filter(
            WorkspaceMembership.user_id == user_id,
            WorkspaceMembership.workspace_id == workspace_id,
            WorkspaceMembership.status == "active",
            Workspace.status == "active",
            User.status == "active",
        )
        .one_or_none()
    )
    return m.role if m else None


def case_role(
    session: Session, user_id: str, case_id: str, workspace_id: str | None = None
) -> str | None:
    with authorization_session(session) as metadata:
        return _case_role(metadata, user_id, case_id, workspace_id)


def _case_role(
    session: Session, user_id: str, case_id: str, workspace_id: str | None
) -> str | None:
    m = (
        session.query(CaseMembership)
        .join(Case, Case.id == CaseMembership.case_id)
        .join(Workspace, Workspace.id == Case.workspace_id)
        .join(User, User.id == CaseMembership.user_id)
        .populate_existing()
        .filter(
            CaseMembership.user_id == user_id,
            CaseMembership.case_id == case_id,
            CaseMembership.status == "active",
            CaseMembership.workspace_id == Case.workspace_id,
            Workspace.status == "active",
            User.status == "active",
        )
        .filter(
            Case.workspace_id == workspace_id if workspace_id is not None else Case.id == case_id
        )
        .one_or_none()
    )
    if m is None:
        return None
    # A case-only invitation is valid. An explicitly inactive workspace grant
    # is a denial, not an invitation to inherit older case authority.
    inactive = (
        session.query(WorkspaceMembership.id)
        .filter(
            WorkspaceMembership.user_id == user_id,
            WorkspaceMembership.workspace_id == m.workspace_id,
            WorkspaceMembership.status != "active",
        )
        .first()
    )
    return m.role if inactive is None else None


def require_workspace_capability(session: Session, ctx: ActorContext, capability: str) -> str:
    role = workspace_role(session, ctx.user_id, ctx.workspace_id)
    if role is None:
        raise DomainError("no workspace membership")
    if capability not in ROLE_CAPABILITIES.get(role, frozenset()):
        raise DomainError(f"role {role} lacks workspace capability {capability}")
    set_scope(session, ctx.user_id, ctx.workspace_id)
    return role


def require_case_capability(session: Session, ctx: ActorContext, capability: str) -> str:
    """Case capability requires an active case grant; workspace_admin included
    only when also holding an active case membership (no inference)."""
    if ctx.case_id is None:
        raise DomainError("case scope required")
    role = case_role(session, ctx.user_id, ctx.case_id, ctx.workspace_id)
    if role is None:
        raise DomainError("no case membership")
    if capability not in ROLE_CAPABILITIES.get(role, frozenset()):
        raise DomainError(f"role {role} lacks case capability {capability}")
    set_scope(session, ctx.user_id, ctx.workspace_id, ctx.case_id)
    return role


def require_workspace_access(session: Session, ctx: ActorContext) -> None:
    """Workspace catalog access, including explicit case-only invited members."""
    if workspace_role(session, ctx.user_id, ctx.workspace_id) is not None:
        set_scope(session, ctx.user_id, ctx.workspace_id)
        return
    with authorization_session(session) as metadata:
        cases = (
            metadata.query(CaseMembership.case_id)
            .filter_by(workspace_id=ctx.workspace_id, user_id=ctx.user_id, status="active")
            .all()
        )
    if not any(case_role(session, ctx.user_id, item.case_id, ctx.workspace_id) for item in cases):
        raise DomainError("workspace not found")
    set_scope(session, ctx.user_id, ctx.workspace_id)


def scoped_resource[Resource: Base](
    session: Session,
    ctx: ActorContext,
    model: type[Resource],
    identity: str,
    capability: str = "source_read",
) -> Resource:
    """Load a child only in an authorized real case/workspace relationship."""
    require_case_capability(session, ctx, capability)
    row = (
        session.query(model)
        .filter_by(id=identity, workspace_id=ctx.workspace_id, case_id=ctx.case_id)
        .one_or_none()
    )
    if row is None:
        raise DomainError("resource not found")
    return row
