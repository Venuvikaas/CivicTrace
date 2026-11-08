"""Global maintenance authority, separate from all workspace/case roles."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from typing import Literal

from sqlalchemy.orm import Session

from civictrace.domain.identity import DomainError
from civictrace.infrastructure.models_identity import User


@dataclass(frozen=True)
class OperationsContext:
    user_id: str


@dataclass(frozen=True)
class MaintenanceService:
    """In-process trusted worker entry point only; never decoded from an HTTP body."""

    operation: Literal["outbox", "leases"]


def authorize_operations(session: Session, user_id: str) -> OperationsContext:
    try:
        encoded = os.environ.get("CIVICTRACE_OPERATIONS_USERS", "[]")
        if len(encoded) > 8192:
            raise ValueError
        allowed = json.loads(encoded)
        if not isinstance(allowed, list) or any(not isinstance(item, str) for item in allowed):
            raise ValueError
    except ValueError:
        raise DomainError("lacks operations capability") from None
    active = session.query(User.id).filter_by(id=user_id, status="active").first()
    if active is None or user_id not in allowed:
        raise DomainError("lacks operations capability")
    return OperationsContext(user_id)


def require_operations(
    session: Session, context: OperationsContext | MaintenanceService, operation: str
) -> None:
    if isinstance(context, MaintenanceService) and context.operation == operation:
        return
    if isinstance(context, OperationsContext):
        authorize_operations(session, context.user_id)
        return
    raise DomainError("lacks operations capability")
