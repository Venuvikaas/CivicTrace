"""Phase 1 commands: workspaces, cases, memberships, audit.

Every durable transition runs in one DB transaction, authorizes before load,
enforces optimistic concurrency (`version_no`), and emits an audit event plus
an outbox row atomically (outbox pattern: dispatcher publishes later).
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import update
from sqlalchemy.orm import Session, aliased

from civictrace.application.authz import (
    ActorContext,
    require_case_capability,
    require_workspace_capability,
)
from civictrace.application.transactions import command_commit, rollback_on_error, workspace_guarded
from civictrace.domain import audit as audit_domain
from civictrace.domain import new_id
from civictrace.domain.identity import (
    CASE_TRANSITIONS,
    MEMBERSHIP_TRANSITIONS,
    CaseScope,
    DomainError,
    check_transition,
    utcnow,
)
from civictrace.domain.integrity import IntegrityError
from civictrace.infrastructure.models_identity import (
    AuditEvent,
    Case,
    CaseMembership,
    OutboxEvent,
    User,
    Workspace,
    WorkspaceMembership,
)
from civictrace.infrastructure.postgres_context import is_postgres, set_scope


def _audit(
    session: Session,
    workspace_id: str,
    actor: str,
    action: str,
    object_type: str,
    object_id: str,
    reason: str = "",
    before: dict[str, object] | None = None,
    after: dict[str, object] | None = None,
    processing_job_id: str | None = None,
    case_id: str | None = None,
    request_id: str = "",
) -> AuditEvent:
    # Serialize/flush in the caller's transaction. Never rewrite historical rows.
    session.execute(
        update(Workspace).where(Workspace.id == workspace_id).values(status=Workspace.status)
    )
    if is_postgres(session):
        from sqlalchemy import text

        prev, ts = session.execute(
            text("SELECT previous_hash,event_timestamp FROM ct_security.audit_position(:w)"),
            {"w": workspace_id},
        ).one()
    else:
        child = aliased(AuditEvent)
        tips = (
            session.query(AuditEvent)
            .filter_by(workspace_id=workspace_id)
            .filter(
                ~session.query(child.id)
                .filter(child.workspace_id == workspace_id, child.prev_hash == AuditEvent.hash)
                .exists()
            )
            .all()
        )
        if len(tips) > 1 or (
            not tips and session.query(AuditEvent.id).filter_by(workspace_id=workspace_id).first()
        ):
            raise IntegrityError(
                "audit_chain_invalid", "Audit history requires reviewed recovery.", 409
            )
        last = tips[0] if tips else None
        prev = last.hash if last else audit_domain.genesis_hash(workspace_id)
        latest = (
            session.query(AuditEvent.timestamp)
            .filter_by(workspace_id=workspace_id)
            .order_by(AuditEvent.timestamp.desc())
            .first()
        )
        ts = utcnow()
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=UTC)
        if latest is not None:
            floor = datetime.fromisoformat(audit_domain.canonical_ts(latest[0].isoformat()))
            ts = max(ts, floor + timedelta(microseconds=1))
    identity = new_id()
    correlation = str(request_id or session.info.get("ct_request_id", ""))[:64]
    trace = str(session.info.get("ct_trace_id", ""))[:64]
    payload = dict(after or {})
    if processing_job_id is not None:
        payload["processing_job_id"] = processing_job_id
    if audit_domain.CONTEXT_KEY in payload:
        raise IntegrityError("audit_context_reserved", "Audit context is assigned by the server.")
    payload[audit_domain.CONTEXT_KEY] = audit_domain.context(
        identity, case_id, reason, correlation, trace
    )
    h = audit_domain.event_hash(
        prev,
        workspace_id,
        actor,
        action,
        object_type,
        object_id,
        ts.isoformat(),
        before or {},
        payload,
    )
    event = AuditEvent(
        id=identity,
        workspace_id=workspace_id,
        case_id=case_id,
        actor=actor,
        action=action,
        object_type=object_type,
        object_id=object_id,
        reason=reason,
        before=before or {},
        after=payload,
        request_id=correlation,
        trace_id=trace,
        timestamp=ts,
        prev_hash=prev,
        hash=h,
    )
    session.add(event)
    session.add(
        OutboxEvent(
            id=new_id(),
            aggregate=object_type,
            payload={
                "action": action,
                "object_id": object_id,
                "workspace_id": workspace_id,
                "case_id": case_id,
                "audit_event_id": event.id,
                **(
                    {"processing_job_id": processing_job_id}
                    if processing_job_id is not None
                    else {}
                ),
            },
        )
    )
    return event


@rollback_on_error
def create_workspace(session: Session, user_id: str, name: str) -> Workspace:
    if session.query(User.id).filter_by(id=user_id, status="active").first() is None:
        raise DomainError("user not found")
    if not name.strip():
        raise DomainError("workspace name is required")
    ws = Workspace(id=new_id(), name=name.strip(), created_by=user_id, created_at=utcnow())
    set_scope(session, user_id, ws.id, bootstrap=True)
    session.add(ws)
    session.add(
        WorkspaceMembership(
            id=new_id(),
            workspace_id=ws.id,
            user_id=user_id,
            role="workspace_admin",
            status="active",
        )
    )
    session.flush()
    _audit(session, ws.id, user_id, "workspace.create", "workspace", ws.id, after={"name": ws.name})
    command_commit(session)
    return ws


@workspace_guarded("case_create")
def create_case(session: Session, ctx: ActorContext, scope: CaseScope) -> Case:
    scope.validate()
    require_workspace_capability(session, ctx, "case_create")
    case = Case(
        id=new_id(),
        workspace_id=ctx.workspace_id,
        title=scope.title.strip(),
        purpose=scope.purpose,
        period_start=scope.period_start,
        period_end=scope.period_end,
        jurisdiction_pack=scope.jurisdiction_pack,
        jurisdiction_pack_version=scope.jurisdiction_pack_version,
        access_basis=scope.access_basis,
        disclosure_status=scope.disclosure_status,
        status="draft",
        version_no=1,
        created_by=ctx.user_id,
        updated_by=ctx.user_id,
        created_at=utcnow(),
        updated_at=utcnow(),
    )
    session.add(case)
    # Creator gets an active case_lead grant explicitly (no inference afterwards).
    session.add(
        CaseMembership(
            id=new_id(),
            case_id=case.id,
            workspace_id=ctx.workspace_id,
            user_id=ctx.user_id,
            role="case_lead",
            status="active",
            can_export=True,
        )
    )
    session.flush()
    _audit(
        session,
        ctx.workspace_id,
        ctx.user_id,
        "case.create",
        "case",
        case.id,
        after={"title": case.title},
        case_id=case.id,
    )
    command_commit(session)
    return case


@rollback_on_error
def update_case(
    session: Session,
    ctx: ActorContext,
    case_id: str,
    patch: dict[str, object],
    expected_version: int,
    reason: str = "",
) -> Case:
    ctx_case = ActorContext(ctx.user_id, ctx.workspace_id, case_id)
    from civictrace.application.integrity import lock_scope

    require_case_capability(session, ctx_case, "source_write")
    lock_scope(session, ctx_case, "source_write")
    case = session.query(Case).filter_by(id=case_id, workspace_id=ctx.workspace_id).one_or_none()
    if case is None:
        raise DomainError("case not found")
    if case.version_no != expected_version:
        raise _Conflict(f"stale version: have {case.version_no}", current_version=case.version_no)
    before = {"title": case.title, "status": case.status, "version_no": case.version_no}
    if "title" in patch and patch["title"] is not None:
        case.title = str(patch["title"]).strip() or case.title
    if "status" in patch and patch["status"] is not None:
        new_status = str(patch["status"])
        check_transition(CASE_TRANSITIONS, case.status, new_status, "case")
        if new_status == "closed":
            require_case_capability(session, ctx_case, "case_close")
        case.status = new_status
    for f in ("purpose", "period_start", "period_end", "access_basis", "disclosure_status"):
        if f in patch and patch[f] is not None:
            setattr(case, f, str(patch[f]))
    case.version_no += 1
    case.updated_by = ctx.user_id
    case.updated_at = utcnow()
    session.flush()
    _audit(
        session,
        ctx.workspace_id,
        ctx.user_id,
        "case.update",
        "case",
        case.id,
        reason=reason,
        before=before,
        after={"title": case.title, "status": case.status, "version_no": case.version_no},
        case_id=case.id,
    )
    command_commit(session)
    return case


@rollback_on_error
def set_membership(
    session: Session,
    ctx: ActorContext,
    case_id: str,
    target_user_id: str,
    role: str,
    status: str,
) -> CaseMembership:
    ctx_case = ActorContext(ctx.user_id, ctx.workspace_id, case_id)
    from civictrace.application.integrity import lock_scope

    require_case_capability(session, ctx_case, "membership_manage")
    lock_scope(session, ctx_case, "membership_manage")
    if role not in (
        "case_lead",
        "investigator",
        "reviewer",
        "disclosure_reviewer",
        "viewer",
        "workspace_admin",
    ):
        raise DomainError(f"unknown role {role}")
    from civictrace.infrastructure.postgres_context import authorization_session

    with authorization_session(session) as metadata:
        if metadata.query(User.id).filter_by(id=target_user_id, status="active").first() is None:
            raise DomainError("user not found")
    m = (
        session.query(CaseMembership)
        .filter_by(workspace_id=ctx.workspace_id, case_id=case_id, user_id=target_user_id)
        .one_or_none()
    )
    if m is None:
        if status not in ("invited", "active"):
            raise DomainError(f"initial membership status must be invited or active, got {status}")
        m = CaseMembership(
            id=new_id(),
            case_id=case_id,
            workspace_id=ctx.workspace_id,
            user_id=target_user_id,
            role=role,
            status=status,
        )
        session.add(m)
        session.flush()
    else:
        check_transition(MEMBERSHIP_TRANSITIONS, m.status, status, "membership")
        m.status = status
        m.role = role
    session.flush()
    _audit(
        session,
        ctx.workspace_id,
        ctx.user_id,
        "case.membership_set",
        "case_membership",
        m.id,
        after={"user": target_user_id, "role": role, "status": m.status},
        case_id=case_id,
    )
    command_commit(session)
    return m


def get_case_for_read(session: Session, ctx: ActorContext, case_id: str) -> Case:
    """Read path: any active case member may read; others get not-found (no leak)."""
    ctx_case = ActorContext(ctx.user_id, ctx.workspace_id, case_id)
    try:
        require_case_capability(session, ctx_case, "source_read")
    except DomainError:
        raise DomainError("case not found") from None
    case = session.query(Case).filter_by(id=case_id, workspace_id=ctx.workspace_id).one_or_none()
    if case is None:
        raise DomainError("case not found")
    return case


class _Conflict(DomainError):
    def __init__(self, message: str, current_version: int):
        super().__init__(message)
        self.current_version = current_version
