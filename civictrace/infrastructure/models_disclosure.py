"""Internal, append-only disclosure proofs, freezes and dispositions (ADR 024).

Payloads contain sensitive protected values/reviewer reasons and raw approved
snapshots. They are internal scoped persistence, never a public export/DTO.
Application commands validate payload schemas, lowercase SHA-256 digests,
authorization and review eligibility before inserting a binding.

ExportKey creation also installs durable key-lifecycle guards: identity/material
are immutable and active can only stay unchanged or transition true to false.
Registration must return an existing active key instead of inserting a duplicate.
Legacy duplicate/empty material is preserved; application checks must reject any
inactive history for the workspace/public key. PostgreSQL registration serializes
per workspace and requires read-committed semantics for fresh duplicate checks.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    CheckConstraint,
    ForeignKey,
    Index,
    String,
    UniqueConstraint,
    event,
    text,
)
from sqlalchemy.engine import Connection
from sqlalchemy.orm import Mapped, mapped_column

from civictrace.domain.identity import utcnow
from civictrace.infrastructure.models_export import ExportKey
from civictrace.infrastructure.models_identity import Base
from civictrace.infrastructure.models_integrity import UTCDateTime

DISCLOSURE_TABLES = frozenset({"disclosure_bindings"})


class DisclosureBinding(Base):
    """Redaction proof, exact package freeze or immutable terminal disposition.

    Redaction payloads retain scoped target/provenance, exact protected values
    and reviewer reason. Package payloads retain raw/disclosed approved snapshots,
    applicable redaction proof IDs and the review freeze. A redaction is case-level;
    a package's claim is reached through its target, not a required claim FK here.
    Retraction and supersession target the scoped export package. Uniqueness of
    (kind, target_id) permits one immutable record of each disposition alongside
    approval. Application gates must consult dispositions regardless of mutable
    legacy package status; changing that status cannot erase these records.
    """

    __tablename__ = "disclosure_bindings"
    __table_args__ = (
        CheckConstraint(
            "kind IN ('redaction', 'package', 'retraction', 'supersession')",
            name="ck_disclosure_binding_kind",
        ),
        CheckConstraint("length(trim(target_id)) > 0", name="ck_disclosure_binding_target_id"),
        CheckConstraint("length(content_digest) = 64", name="ck_disclosure_binding_digest"),
        CheckConstraint("length(trim(created_by)) > 0", name="ck_disclosure_binding_creator"),
        UniqueConstraint("kind", "target_id", name="uq_disclosure_binding_target"),
        Index("ix_disclosure_binding_scope_target", "workspace_id", "case_id", "kind", "target_id"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id"))
    case_id: Mapped[str] = mapped_column(ForeignKey("cases.id"))
    kind: Mapped[str] = mapped_column(String(32))
    target_id: Mapped[str] = mapped_column(String(36))
    content_digest: Mapped[str] = mapped_column(String(64))
    payload: Mapped[dict[str, object]] = mapped_column(
        JSON(none_as_null=True), default=dict, server_default="{}"
    )
    created_by: Mapped[str] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(
        UTCDateTime(), default=utcnow, server_default=text("CURRENT_TIMESTAMP")
    )


# Frozen into revision 0014 as well. Never import mutable models from a revision.
# Explicit existence checks also enforce scope/actor identity when SQLite FK
# enforcement was not enabled by the caller. They do not grant authorization.
_SCOPE_SQL = """
    EXISTS (SELECT 1 FROM cases c JOIN workspaces w ON w.id = c.workspace_id
        WHERE c.id = NEW.case_id AND c.workspace_id = NEW.workspace_id)
    AND EXISTS (SELECT 1 FROM users u WHERE u.id = NEW.created_by)
    AND ((NEW.kind = 'redaction' AND EXISTS (SELECT 1 FROM redaction_proposals r
        WHERE r.id = NEW.target_id AND r.workspace_id = NEW.workspace_id
        AND r.case_id = NEW.case_id))
    OR (NEW.kind IN ('package', 'retraction', 'supersession')
        AND EXISTS (SELECT 1 FROM export_packages p
        WHERE p.id = NEW.target_id AND p.workspace_id = NEW.workspace_id
        AND p.case_id = NEW.case_id)))
"""


def disclosure_trigger_sql(table: str, dialect: str) -> tuple[str, ...]:
    """One DBAPI-executable statement per item, using only allowlisted names."""
    if table not in DISCLOSURE_TABLES or dialect not in {"sqlite", "postgresql"}:
        raise ValueError("Disclosure bindings support only SQLite/PostgreSQL")
    prefix = f"p1_{table}"
    if dialect == "sqlite":
        # REPLACE can bypass delete triggers when recursive_triggers is OFF.
        # Reject both PK and unique-target collisions *before* its implicit delete.
        duplicate = (
            "EXISTS (SELECT 1 FROM disclosure_bindings WHERE id = NEW.id "
            "OR (kind = NEW.kind AND target_id = NEW.target_id))"
        )
        return (
            f"CREATE TRIGGER {prefix}_update BEFORE UPDATE ON {table} "
            "BEGIN SELECT RAISE(ABORT, 'Disclosure bindings are append-only'); END",
            f"CREATE TRIGGER {prefix}_delete BEFORE DELETE ON {table} "
            "BEGIN SELECT RAISE(ABORT, 'Disclosure bindings are append-only'); END",
            f"CREATE TRIGGER {prefix}_insert BEFORE INSERT ON {table} BEGIN "
            f"SELECT CASE WHEN {duplicate} THEN "
            "RAISE(ABORT, 'Disclosure bindings are append-only') END; "
            f"SELECT CASE WHEN NOT ({_SCOPE_SQL}) THEN "
            "RAISE(ABORT, 'Disclosure binding scope mismatch') END; END",
        )
    return (
        f"CREATE FUNCTION {prefix}_immutable() RETURNS trigger LANGUAGE plpgsql AS $$ "
        "BEGIN RAISE EXCEPTION 'Disclosure bindings are append-only' "
        "USING ERRCODE = '23514'; END; $$",
        f"CREATE TRIGGER {prefix}_immutable BEFORE UPDATE OR DELETE ON {table} "
        f"FOR EACH ROW EXECUTE FUNCTION {prefix}_immutable()",
        f"CREATE TRIGGER {prefix}_truncate BEFORE TRUNCATE ON {table} "
        f"FOR EACH STATEMENT EXECUTE FUNCTION {prefix}_immutable()",
        f"CREATE FUNCTION {prefix}_scope() RETURNS trigger LANGUAGE plpgsql AS $$ "
        f"BEGIN IF NOT ({_SCOPE_SQL}) THEN RAISE EXCEPTION 'Disclosure binding scope mismatch' "
        "USING ERRCODE = '23514'; END IF; RETURN NEW; END; $$",
        f"CREATE TRIGGER {prefix}_insert BEFORE INSERT ON {table} "
        f"FOR EACH ROW EXECUTE FUNCTION {prefix}_scope()",
    )


def export_key_trigger_sql(dialect: str) -> tuple[str, ...]:
    """Additive guards on the existing key table; no columns/data are rewritten."""
    if dialect not in {"sqlite", "postgresql"}:
        raise ValueError("Export key guards support only SQLite/PostgreSQL")
    columns = (
        "id",
        "workspace_id",
        "key_id",
        "public_key_hex",
        "algorithm",
        "created_by",
        "created_at",
    )
    duplicate = """
        EXISTS (SELECT 1 FROM export_keys k WHERE k.id = NEW.id
            OR (k.workspace_id = NEW.workspace_id
                AND lower(k.public_key_hex) = lower(NEW.public_key_hex)))
    """
    if dialect == "sqlite":
        identity = " AND ".join(f"NEW.{column} IS OLD.{column}" for column in columns)
        return (
            "CREATE TRIGGER p1_export_keys_update BEFORE UPDATE ON export_keys BEGIN "
            f"SELECT CASE WHEN NOT ({identity}) THEN "
            "RAISE(ABORT, 'Export key identity is immutable') END; "
            "SELECT CASE WHEN NOT (NEW.active IS OLD.active "
            "OR (OLD.active IS 1 AND NEW.active IS 0)) THEN "
            "RAISE(ABORT, 'Export key revocation is permanent') END; END",
            "CREATE TRIGGER p1_export_keys_delete BEFORE DELETE ON export_keys "
            "BEGIN SELECT RAISE(ABORT, 'Export key history cannot be deleted'); END",
            "CREATE TRIGGER p1_export_keys_insert BEFORE INSERT ON export_keys BEGIN "
            f"SELECT CASE WHEN {duplicate} THEN "
            "RAISE(ABORT, 'Export key insert conflicts with immutable history') END; END",
        )
    identity = " AND ".join(f"NEW.{column} IS NOT DISTINCT FROM OLD.{column}" for column in columns)
    return (
        "CREATE FUNCTION p1_export_keys_update_guard() RETURNS trigger LANGUAGE plpgsql AS $$ "
        f"BEGIN IF NOT ({identity}) THEN RAISE EXCEPTION 'Export key identity is immutable' "
        "USING ERRCODE = '23514'; END IF; "
        "IF NOT (NEW.active IS NOT DISTINCT FROM OLD.active "
        "OR (OLD.active IS TRUE AND NEW.active IS FALSE)) THEN "
        "RAISE EXCEPTION 'Export key revocation is permanent' USING ERRCODE = '23514'; "
        "END IF; RETURN NEW; END; $$",
        "CREATE TRIGGER p1_export_keys_update BEFORE UPDATE ON export_keys "
        "FOR EACH ROW EXECUTE FUNCTION p1_export_keys_update_guard()",
        "CREATE FUNCTION p1_export_keys_delete_guard() RETURNS trigger LANGUAGE plpgsql AS $$ "
        "BEGIN RAISE EXCEPTION 'Export key history cannot be deleted' "
        "USING ERRCODE = '23514'; END; $$",
        "CREATE TRIGGER p1_export_keys_delete BEFORE DELETE ON export_keys "
        "FOR EACH ROW EXECUTE FUNCTION p1_export_keys_delete_guard()",
        "CREATE TRIGGER p1_export_keys_truncate BEFORE TRUNCATE ON export_keys "
        "FOR EACH STATEMENT EXECUTE FUNCTION p1_export_keys_delete_guard()",
        "CREATE FUNCTION p1_export_keys_insert_guard() RETURNS trigger LANGUAGE plpgsql AS $$ "
        # A trigger-only duplicate check needs serialization and a fresh snapshot.
        # Snapshot-isolated inserts fail closed instead of allowing a concurrent
        # duplicate against the transaction's old view of the legacy key table.
        "BEGIN IF current_setting('transaction_isolation') NOT IN "
        "('read committed', 'read uncommitted') THEN "
        "RAISE EXCEPTION 'Export key registration requires read-committed isolation' "
        "USING ERRCODE = '23514'; END IF; "
        "PERFORM pg_advisory_xact_lock(hashtextextended(NEW.workspace_id, 14)); "
        f"IF {duplicate} THEN "
        "RAISE EXCEPTION 'Export key insert conflicts with immutable history' "
        "USING ERRCODE = '23514'; END IF; RETURN NEW; END; $$",
        "CREATE TRIGGER p1_export_keys_insert BEFORE INSERT ON export_keys "
        "FOR EACH ROW EXECUTE FUNCTION p1_export_keys_insert_guard()",
    )


def export_key_guard_drop_sql(dialect: str) -> tuple[str, ...]:
    """Remove only our guards for explicit disposable downgrade/table removal."""
    if dialect == "sqlite":
        return tuple(
            f"DROP TRIGGER IF EXISTS p1_export_keys_{suffix}"
            for suffix in ("insert", "update", "delete")
        )
    if dialect == "postgresql":
        return tuple(
            f"DROP TRIGGER IF EXISTS p1_export_keys_{suffix} ON export_keys"
            for suffix in ("insert", "update", "delete", "truncate")
        ) + tuple(
            f"DROP FUNCTION IF EXISTS p1_export_keys_{suffix}_guard()"
            for suffix in ("insert", "update", "delete")
        )
    raise ValueError("Export key guards support only SQLite/PostgreSQL")


def _install_key_guards(table: Any, connection: Connection, **kwargs: Any) -> None:
    for statement in export_key_trigger_sql(connection.dialect.name):
        connection.exec_driver_sql(statement)


def _remove_key_guards(table: Any, connection: Connection, **kwargs: Any) -> None:
    for statement in export_key_guard_drop_sql(connection.dialect.name):
        connection.exec_driver_sql(statement)


def _install_triggers(table: Any, connection: Connection, **kwargs: Any) -> None:
    for statement in disclosure_trigger_sql(table.name, connection.dialect.name):
        connection.exec_driver_sql(statement)


def _drop_functions(table: Any, connection: Connection, **kwargs: Any) -> None:
    if connection.dialect.name == "postgresql":
        for suffix in ("immutable", "scope"):
            connection.exec_driver_sql(f"DROP FUNCTION p1_{table.name}_{suffix}()")


def _reject_mutation(*args: Any, **kwargs: Any) -> None:
    raise ValueError("Disclosure bindings are append-only")


event.listen(DisclosureBinding, "before_update", _reject_mutation)
event.listen(DisclosureBinding, "before_delete", _reject_mutation)
event.listen(DisclosureBinding.__table__, "after_create", _install_triggers)
event.listen(DisclosureBinding.__table__, "after_drop", _drop_functions)
event.listen(ExportKey.__table__, "after_create", _install_key_guards)
event.listen(ExportKey.__table__, "before_drop", _remove_key_guards)
