"""Additive P1 sidecars. No historical assertion is automatically grandfathered."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
    event,
    false,
    text,
)
from sqlalchemy.engine import Connection, Dialect
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import TypeDecorator

from civictrace.domain.identity import utcnow
from civictrace.infrastructure.models_identity import Base

INTEGRITY_TABLES = frozenset({"evidence_value_verifications", "integrity_bindings"})


class UTCDateTime(TypeDecorator[datetime]):
    """Keep UTC on SQLite reads as well as PostgreSQL timestamptz reads."""

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect: Dialect) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Integrity timestamps must be timezone-aware")
        return value.astimezone(UTC)

    def process_result_value(self, value: datetime | None, dialect: Dialect) -> datetime | None:
        if value is None:
            return None
        return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


class EvidenceValueVerification(Base):
    __tablename__ = "evidence_value_verifications"
    __table_args__ = (
        CheckConstraint(
            "target_type IN ('region', 'table_cell')", name="ck_verification_target_type"
        ),
        CheckConstraint("length(trim(target_id)) > 0", name="ck_verification_target_id"),
        CheckConstraint(
            "length(trim(confirmed_value)) > 0", name="ck_verification_confirmed_value"
        ),
        CheckConstraint("length(trim(reviewer_id)) > 0", name="ck_verification_reviewer"),
        CheckConstraint("length(trim(reason)) > 0", name="ck_verification_reason"),
        CheckConstraint("length(source_sha256) = 64", name="ck_verification_source_sha256"),
        CheckConstraint("length(target_digest) = 64", name="ck_verification_target_digest"),
        Index(
            "ix_verification_scope_target", "workspace_id", "case_id", "target_type", "target_id"
        ),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id"))
    case_id: Mapped[str] = mapped_column(ForeignKey("cases.id"))
    source_version_id: Mapped[str] = mapped_column(ForeignKey("source_versions.id"))
    target_type: Mapped[str] = mapped_column(String(32))
    target_id: Mapped[str] = mapped_column(String(128))
    processing_run_id: Mapped[str] = mapped_column(ForeignKey("processing_runs.id"))
    source_sha256: Mapped[str] = mapped_column(String(64))
    target_digest: Mapped[str] = mapped_column(String(64))
    raw_extracted_value: Mapped[str] = mapped_column(Text)
    original_value: Mapped[str] = mapped_column(Text)
    confirmed_value: Mapped[str] = mapped_column(Text)
    text_span: Mapped[dict[str, Any] | None] = mapped_column(JSON(none_as_null=True))
    correction_annotation_id: Mapped[str] = mapped_column(String(36), default="", server_default="")
    visually_verified: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    reviewer_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    reason: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        UTCDateTime(), default=utcnow, server_default=text("CURRENT_TIMESTAMP")
    )


class IntegrityBinding(Base):
    __tablename__ = "integrity_bindings"
    __table_args__ = (
        CheckConstraint(
            "kind IN ('link', 'control', 'computation', 'snapshot', 'decision')",
            name="ck_integrity_binding_kind",
        ),
        CheckConstraint("length(trim(target_id)) > 0", name="ck_integrity_binding_target_id"),
        CheckConstraint("length(material_digest) = 64", name="ck_integrity_binding_digest"),
        CheckConstraint("length(trim(created_by)) > 0", name="ck_integrity_binding_creator"),
        UniqueConstraint("kind", "target_id", name="uq_integrity_binding_target"),
        Index("ix_integrity_binding_claim", "workspace_id", "case_id", "claim_id", "kind"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id"))
    case_id: Mapped[str] = mapped_column(ForeignKey("cases.id"))
    claim_id: Mapped[str] = mapped_column(ForeignKey("claims.id"))
    claim_version_id: Mapped[str] = mapped_column(ForeignKey("claim_versions.id"))
    kind: Mapped[str] = mapped_column(String(32))
    target_id: Mapped[str] = mapped_column(String(128))
    material_digest: Mapped[str] = mapped_column(String(64))
    payload: Mapped[dict[str, object]] = mapped_column(JSON, default=dict, server_default="{}")
    created_by: Mapped[str] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(
        UTCDateTime(), default=utcnow, server_default=text("CURRENT_TIMESTAMP")
    )


# Frozen P1 trigger contract, copied into revision 0013. Historical DDL must not
# import this module. Scope checks avoid adding composite UNIQUE keys to parents.
_SCOPE_SQL = {
    "evidence_value_verifications": """
        EXISTS (SELECT 1 FROM cases c
            WHERE c.id = NEW.case_id AND c.workspace_id = NEW.workspace_id)
        AND EXISTS (SELECT 1 FROM source_versions s
            WHERE s.id = NEW.source_version_id AND s.workspace_id = NEW.workspace_id
            AND s.case_id = NEW.case_id)
        AND EXISTS (SELECT 1 FROM processing_runs r
            WHERE r.id = NEW.processing_run_id AND r.workspace_id = NEW.workspace_id
            AND r.case_id = NEW.case_id AND r.source_version_id = NEW.source_version_id)
        AND ((NEW.target_type = 'region' AND EXISTS (SELECT 1 FROM regions t
            WHERE t.id = NEW.target_id AND t.workspace_id = NEW.workspace_id
            AND t.case_id = NEW.case_id AND t.source_version_id = NEW.source_version_id
            AND t.run_id = NEW.processing_run_id))
        OR (NEW.target_type = 'table_cell' AND EXISTS (SELECT 1 FROM table_cells t
            WHERE t.id = NEW.target_id AND t.workspace_id = NEW.workspace_id
            AND t.case_id = NEW.case_id AND t.source_version_id = NEW.source_version_id
            AND t.run_id = NEW.processing_run_id)))
        AND (NEW.correction_annotation_id = '' OR (NEW.target_type = 'region'
            AND EXISTS (SELECT 1 FROM correction_annotations a
                WHERE a.id = NEW.correction_annotation_id AND a.region_id = NEW.target_id
                AND a.workspace_id = NEW.workspace_id AND a.case_id = NEW.case_id
                AND a.status = 'accepted')))
    """,
    "integrity_bindings": """
        EXISTS (SELECT 1 FROM cases c
            WHERE c.id = NEW.case_id AND c.workspace_id = NEW.workspace_id)
        AND EXISTS (SELECT 1 FROM claims c
            WHERE c.id = NEW.claim_id AND c.workspace_id = NEW.workspace_id
            AND c.case_id = NEW.case_id)
        AND EXISTS (SELECT 1 FROM claim_versions v
            WHERE v.id = NEW.claim_version_id AND v.claim_id = NEW.claim_id
            AND v.workspace_id = NEW.workspace_id AND v.case_id = NEW.case_id)
    """,
}


def integrity_trigger_sql(table: str, dialect: str) -> tuple[str, ...]:
    """One DBAPI-executable statement per item; identifiers are allowlisted."""
    if table not in INTEGRITY_TABLES or dialect not in {"sqlite", "postgresql"}:
        raise ValueError("P1 integrity supports only its two tables on SQLite/PostgreSQL")
    scope = _SCOPE_SQL[table]
    prefix = f"p1_{table}"
    if dialect == "sqlite":
        duplicate = f"EXISTS (SELECT 1 FROM {table} WHERE id = NEW.id)"  # noqa: S608 - allowlisted
        if table == "integrity_bindings":
            duplicate += (
                " OR EXISTS (SELECT 1 FROM integrity_bindings"
                " WHERE kind = NEW.kind AND target_id = NEW.target_id)"
            )
        return (
            f"CREATE TRIGGER {prefix}_update BEFORE UPDATE ON {table} "
            "BEGIN SELECT RAISE(ABORT, 'P1 integrity rows are append-only'); END",
            f"CREATE TRIGGER {prefix}_delete BEFORE DELETE ON {table} "
            "BEGIN SELECT RAISE(ABORT, 'P1 integrity rows are append-only'); END",
            f"CREATE TRIGGER {prefix}_insert BEFORE INSERT ON {table} BEGIN "
            f"SELECT CASE WHEN {duplicate} THEN "
            "RAISE(ABORT, 'P1 integrity rows are append-only') END; "
            f"SELECT CASE WHEN NOT ({scope}) THEN "
            "RAISE(ABORT, 'P1 integrity scope mismatch') END; END",
        )
    return (
        f"CREATE FUNCTION {prefix}_immutable() RETURNS trigger LANGUAGE plpgsql AS $$ "
        "BEGIN RAISE EXCEPTION 'P1 integrity rows are append-only' "
        "USING ERRCODE = '23514'; END; $$",
        f"CREATE TRIGGER {prefix}_immutable BEFORE UPDATE OR DELETE ON {table} "
        f"FOR EACH ROW EXECUTE FUNCTION {prefix}_immutable()",
        f"CREATE TRIGGER {prefix}_truncate BEFORE TRUNCATE ON {table} "
        f"FOR EACH STATEMENT EXECUTE FUNCTION {prefix}_immutable()",
        f"CREATE FUNCTION {prefix}_scope() RETURNS trigger LANGUAGE plpgsql AS $$ "
        f"BEGIN IF NOT ({scope}) THEN RAISE EXCEPTION 'P1 integrity scope mismatch' "
        "USING ERRCODE = '23514'; END IF; RETURN NEW; END; $$",
        f"CREATE TRIGGER {prefix}_insert BEFORE INSERT ON {table} "
        f"FOR EACH ROW EXECUTE FUNCTION {prefix}_scope()",
    )


def _install_triggers(table: Any, connection: Connection, **kwargs: Any) -> None:
    for statement in integrity_trigger_sql(table.name, connection.dialect.name):
        connection.exec_driver_sql(statement)


def _drop_functions(table: Any, connection: Connection, **kwargs: Any) -> None:
    if connection.dialect.name == "postgresql":
        for suffix in ("immutable", "scope"):
            connection.exec_driver_sql(f"DROP FUNCTION p1_{table.name}_{suffix}()")


def _reject_mutation(*args: Any, **kwargs: Any) -> None:
    raise ValueError("P1 integrity rows are append-only")


for _model in (EvidenceValueVerification, IntegrityBinding):
    event.listen(_model, "before_update", _reject_mutation)
    event.listen(_model, "before_delete", _reject_mutation)
    event.listen(_model.__table__, "after_create", _install_triggers)
    # SQLite drops table-local triggers with the table. PostgreSQL functions are
    # separate objects, removed only after their sidecar has been dropped.
    event.listen(_model.__table__, "after_drop", _drop_functions)
