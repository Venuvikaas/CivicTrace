"""Application authorization service: workspace/case capability checks.

Grants are never inferred from workspace role alone: every case capability
requires an active CaseMembership row (or workspace_admin acting through an
explicit grant). Workers use a scoped service principal plus job case scope.
"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy.orm import Session

from civictrace.domain.identity import ROLE_CAPABILITIES, DomainError
from civictrace.infrastructure.models_identity import CaseMembership, WorkspaceMembership


@dataclass
class ActorContext:
    user_id: str
    workspace_id: str
    case_id: str | None = None


def workspace_role(session: Session, user_id: str, workspace_id: str) -> str | None:
    m = (
        session.query(WorkspaceMembership)
        .filter_by(user_id=user_id, workspace_id=workspace_id, status="active")
        .one_or_none()
    )
    return m.role if m else None


def case_role(session: Session, user_id: str, case_id: str) -> str | None:
    m = (
        session.query(CaseMembership)
        .filter_by(user_id=user_id, case_id=case_id, status="active")
        .one_or_none()
    )
    return m.role if m else None


def require_workspace_capability(session: Session, ctx: ActorContext, capability: str) -> str:
    role = workspace_role(session, ctx.user_id, ctx.workspace_id)
    if role is None:
        raise DomainError("no workspace membership")
    if capability not in ROLE_CAPABILITIES.get(role, frozenset()):
        raise DomainError(f"role {role} lacks workspace capability {capability}")
    return role


def require_case_capability(session: Session, ctx: ActorContext, capability: str) -> str:
    """Case capability requires an active case grant; workspace_admin included
    only when also holding an active case membership (no inference)."""
    if ctx.case_id is None:
        raise DomainError("case scope required")
    role = case_role(session, ctx.user_id, ctx.case_id)
    if role is None:
        raise DomainError("no case membership")
    if capability not in ROLE_CAPABILITIES.get(role, frozenset()):
        raise DomainError(f"role {role} lacks case capability {capability}")
    return role
