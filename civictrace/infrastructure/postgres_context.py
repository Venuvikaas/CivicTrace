"""Restricted PostgreSQL sessions and separately credentialed context provisioning.

Opaque grants are bound to database backend PID and transaction ID. Neither HTTP
workspace assertions nor freely settable app.* settings are database identities.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from functools import lru_cache
from typing import Any
from uuid import UUID

from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.orm import Session

from civictrace.domain.integrity import IntegrityError


@dataclass(frozen=True)
class Scope:
    actor: str
    workspace: str = ""
    case: str = ""
    bootstrap: bool = False


def is_postgres(session: Session) -> bool:
    return session.get_bind().dialect.name == "postgresql"


def check_role(dbapi: Any, expected: str) -> None:
    try:
        with dbapi.cursor() as cursor:
            cursor.execute(
                "SELECT current_user,session_user,rolsuper,rolbypassrls,"
                "pg_has_role(session_user,'ct_owner','MEMBER') "
                "FROM pg_roles WHERE rolname=current_user"
            )
            row = cursor.fetchone()
            if row != (expected, expected, False, False, False):
                raise ValueError
            if expected == "ct_runtime":
                cursor.execute("SELECT ct_security.contract_version()")
                if cursor.fetchone() != (15,):
                    raise ValueError
                cursor.execute(
                    "SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace "
                    "WHERE n.nspname='public' AND c.relkind='r' "
                    "AND c.relname<>'schema_migrations' AND (NOT c.relrowsecurity "
                    "OR NOT c.relforcerowsecurity OR pg_get_userbyid(c.relowner)<>'ct_owner')"
                )
                if cursor.fetchone() != (0,):
                    raise ValueError
        dbapi.rollback()
    except Exception:
        raise IntegrityError(
            "postgresql_role_required",
            "Configured PostgreSQL role/schema is not the restricted runtime contract.",
            503,
        ) from None


@lru_cache(maxsize=8)
def _control_engine(url: str, role: str) -> Engine:
    engine = create_engine(url, pool_pre_ping=True)
    event.listen(engine, "connect", lambda dbapi, record: check_role(dbapi, role))
    return engine


@contextmanager
def control_session(maintenance: bool = False) -> Iterator[Session]:
    name = "CIVICTRACE_MAINTENANCE_DATABASE_URL" if maintenance else "CIVICTRACE_AUTH_DATABASE_URL"
    url = os.environ.get(name, "")
    if not url.startswith("postgresql"):
        raise IntegrityError(
            "postgresql_control_required",
            "An explicitly separated PostgreSQL control role is required.",
            503,
        )
    role = "ct_maintenance" if maintenance else "ct_identity"
    with Session(_control_engine(url, role), expire_on_commit=False) as session:
        session.info["ct_metadata"] = True
        yield session


@contextmanager
def authorization_session(session: Session) -> Iterator[Session]:
    if is_postgres(session) and not session.info.get("ct_metadata"):
        with control_session() as metadata:
            yield metadata
    else:
        yield session


def _apply(connection: Connection, scope: Scope) -> None:
    pid, xid = connection.execute(text("SELECT pg_backend_pid(),txid_current()")).one()
    with control_session() as metadata:
        token = metadata.execute(
            text("SELECT ct_security.issue_scope(:w,:c,:a,:p,:x,:b)"),
            {
                "w": scope.workspace,
                "c": scope.case,
                "a": scope.actor,
                "p": pid,
                "x": xid,
                "b": scope.bootstrap,
            },
        ).scalar_one()
        metadata.commit()
    connection.execute(text("SELECT set_config('civictrace.scope_token',:t,true)"), {"t": token})


def set_scope(
    session: Session, actor: str, workspace: str = "", case: str = "", bootstrap: bool = False
) -> None:
    if not is_postgres(session):
        return
    try:
        for value in (actor, workspace, case):
            if value and str(UUID(value)) != value:
                raise ValueError
        if not actor or (case and not workspace):
            raise ValueError
    except (ValueError, AttributeError):
        raise IntegrityError("invalid_database_scope", "Malformed PostgreSQL scope.", 403) from None
    wanted = Scope(actor, workspace, case, bootstrap)
    if (session.info.get("ct_request_actor") or session.info.get("ct_execution_actor")) not in (
        None,
        actor,
    ):
        raise IntegrityError(
            "database_actor_mismatch", "A request cannot change authenticated actor.", 403
        )
    prior = session.info.get("ct_scope")
    if prior == wanted and session.in_transaction():
        return
    if prior and prior.workspace and prior.workspace != workspace and session.in_transaction():
        raise IntegrityError(
            "scope_switch_requires_transaction",
            "Complete the prior tenant transaction before switching workspace.",
            409,
        )
    session.info["ct_scope"] = wanted
    if session.in_transaction():
        _apply(session.connection(), wanted)
    else:
        session.connection()  # RlsSession.after_begin installs the grant.


class RlsSession(Session):
    """A request may reauthorize its fixed scope after commits, never after rollback."""


@event.listens_for(RlsSession, "after_begin")
def _after_begin(session: Session, transaction: Any, connection: Connection) -> None:
    if not transaction.nested and session.info.get("ct_scope"):
        _apply(connection, session.info["ct_scope"])


@event.listens_for(RlsSession, "before_flush")
def _track(session: Session, context: Any, instances: Any) -> None:
    for row in list(session.new) + list(session.dirty) + list(session.deleted):
        name = getattr(row, "__tablename__", "")
        if name == "audit_events":
            session.info["ct_has_audit"] = True
        elif name and name not in {
            "users",
            "processing_profiles",
            "original_artifacts",
            "outbox_events",
        }:
            if (
                row in session.new
                or row in session.deleted
                or session.is_modified(row, include_collections=False)
            ):
                session.info.setdefault("ct_touched", set()).add(name)


@event.listens_for(RlsSession, "before_commit")
def _audit_commit(session: Session) -> None:
    session.flush()
    if session.info.get("ct_touched") and not session.info.get("ct_has_audit"):
        scope = session.info.get("ct_scope")
        if not scope or not scope.workspace:
            raise IntegrityError(
                "database_scope_required", "A tenant write requires authorized scope.", 403
            )
        from civictrace.application.cases import _audit

        _audit(
            session,
            scope.workspace,
            scope.actor,
            "persistence.transaction",
            "transaction",
            "",
            after={"tables": sorted(session.info["ct_touched"])},
            case_id=scope.case or None,
        )
        session.flush()


@event.listens_for(RlsSession, "after_rollback")
def _rollback(session: Session) -> None:
    if session.in_nested_transaction():
        return
    session.info.pop("ct_scope", None)
    session.info.pop("ct_touched", None)
    session.info.pop("ct_has_audit", None)


@event.listens_for(RlsSession, "after_commit")
def _commit(session: Session) -> None:
    if session.in_nested_transaction():
        return
    session.info.pop("ct_touched", None)
    session.info.pop("ct_has_audit", None)
    scope = session.info.get("ct_scope")
    if not (session.info.get("ct_request_actor") or session.info.get("ct_execution_actor")):
        session.info.pop("ct_scope", None)
    elif scope and scope.bootstrap:
        session.info["ct_scope"] = Scope(scope.actor, scope.workspace)


@event.listens_for(RlsSession, "after_transaction_create")
def _savepoint(session: Session, transaction: Any) -> None:
    if transaction.nested:
        transaction.ct_saved = (
            session.info.get("ct_scope"),
            set(session.info.get("ct_touched", set())),
            session.info.get("ct_has_audit", False),
        )


@event.listens_for(RlsSession, "after_soft_rollback")
def _restore_savepoint(session: Session, transaction: Any) -> None:
    if transaction.nested and hasattr(transaction, "ct_saved"):
        scope, touched, audited = transaction.ct_saved
        session.info.update(ct_scope=scope, ct_touched=touched, ct_has_audit=audited)


def artifact_registration(session: Session, ctx: Any, values: dict[str, Any]) -> str:
    import json

    with control_session() as metadata:
        result = metadata.execute(
            text(
                "SELECT ct_security.register_artifact(:w,:c,:u,:id,:sha,:size,"
                ":mime,:declared,:key,CAST(:provenance AS jsonb))"
            ),
            {
                "w": ctx.workspace_id,
                "c": ctx.case_id,
                "u": ctx.user_id,
                "id": values["id"],
                "sha": values["sha256"],
                "size": values["size_bytes"],
                "mime": values["detected_mime"],
                "declared": values["declared_mime"],
                "key": values["object_key"],
                "provenance": json.dumps(values["scan_provenance"]),
            },
        ).scalar_one()
        metadata.commit()
        return str(result)
