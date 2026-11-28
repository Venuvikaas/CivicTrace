"""Add the disclosure sidecar and guards on existing export keys (ADR 024).

Frozen explicit DDL: no mutable model imports, column alterations or data backfill.
Unreleased 0014 includes immutable retraction/supersession package dispositions.
Export-key identity/material is immutable; revocation is permanent. Existing empty
or duplicate legacy key material is preserved, with no inferred revocation repair.
Existing/partial installations fail before DDL. Explicit downgrade is destructive
to the new table only, removes our key guards and preserves all legacy key data.
PostgreSQL key inserts serialize per workspace under read-committed semantics;
snapshot-isolated inserts fail closed. Downgrade is for disposable databases only.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0014_secure_disclosure"
down_revision = "0013_evidence_review_integrity"
branch_labels = None
depends_on = None

TABLES = ("disclosure_bindings",)
REQUIRED_TABLES = frozenset(
    {
        "workspaces",
        "users",
        "cases",
        "source_versions",
        "processing_runs",
        "regions",
        "table_cells",
        "correction_annotations",
        "claims",
        "claim_versions",
        "evidence_value_verifications",
        "integrity_bindings",
        "redaction_proposals",
        "export_packages",
        "export_keys",
    }
)


class PreflightError(RuntimeError):
    """A static operator-safe refusal, distinct from potentially sensitive driver errors."""


# Frozen copy of the ORM contract. Each tuple item is ONE executable statement.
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
    if table not in TABLES or dialect not in {"sqlite", "postgresql"}:
        raise ValueError("Disclosure bindings support only SQLite/PostgreSQL")
    prefix = f"p1_{table}"
    if dialect == "sqlite":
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


def preflight(connection: sa.Connection) -> None:
    """Read-only, fail-closed checks before the first schema write."""
    if connection.dialect.name not in {"sqlite", "postgresql"}:
        raise PreflightError("Disclosure migration supports only SQLite/PostgreSQL")
    inspector = sa.inspect(connection)
    existing = set(inspector.get_table_names())
    if set(TABLES).intersection(existing | set(inspector.get_view_names())):
        raise PreflightError("Disclosure sidecar conflict: existing/partial installation")
    if not REQUIRED_TABLES.issubset(existing):
        raise PreflightError("Disclosure migration requires the legacy and P1 baseline")
    if connection.dialect.name == "sqlite":
        orphan = connection.execute(
            sa.text(
                "SELECT 1 FROM sqlite_master WHERE type = 'trigger' AND name IN "
                "('p1_export_keys_insert', 'p1_export_keys_update', 'p1_export_keys_delete')"
            )
        ).first()
        if orphan is not None:
            raise PreflightError("Disclosure key guard conflict: existing/partial installation")
    if connection.dialect.name == "postgresql":
        # Functions survive a manually dropped PostgreSQL table. Do not adopt or
        # replace orphan safeguards from a partial/manual installation.
        orphan = connection.execute(
            sa.text(
                "SELECT 1 FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace "
                "WHERE n.nspname = current_schema() AND p.proname IN "
                "('p1_disclosure_bindings_immutable', 'p1_disclosure_bindings_scope', "
                "'p1_export_keys_insert_guard', 'p1_export_keys_update_guard', "
                "'p1_export_keys_delete_guard')"
            )
        ).first()
        if orphan is not None:
            raise PreflightError("Disclosure sidecar conflict: existing/partial safeguards")
        orphan = connection.execute(
            sa.text(
                "SELECT 1 FROM pg_trigger t JOIN pg_class c ON c.oid = t.tgrelid "
                "JOIN pg_namespace n ON n.oid = c.relnamespace "
                "WHERE n.nspname = current_schema() AND c.relname = 'export_keys' "
                "AND t.tgname IN ('p1_export_keys_insert', 'p1_export_keys_update', "
                "'p1_export_keys_delete', 'p1_export_keys_truncate')"
            )
        ).first()
        if orphan is not None:
            raise PreflightError("Disclosure key guard conflict: existing/partial installation")


def upgrade() -> None:
    connection = op.get_bind()
    preflight(connection)
    op.create_table(
        "disclosure_bindings",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("workspace_id", sa.String(36), sa.ForeignKey("workspaces.id"), nullable=False),
        sa.Column("case_id", sa.String(36), sa.ForeignKey("cases.id"), nullable=False),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("target_id", sa.String(36), nullable=False),
        sa.Column("content_digest", sa.String(64), nullable=False),
        sa.Column("payload", sa.JSON(none_as_null=True), nullable=False, server_default="{}"),
        sa.Column("created_by", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        sa.CheckConstraint(
            "kind IN ('redaction', 'package', 'retraction', 'supersession')",
            name="ck_disclosure_binding_kind",
        ),
        sa.CheckConstraint("length(trim(target_id)) > 0", name="ck_disclosure_binding_target_id"),
        sa.CheckConstraint("length(content_digest) = 64", name="ck_disclosure_binding_digest"),
        sa.CheckConstraint("length(trim(created_by)) > 0", name="ck_disclosure_binding_creator"),
        sa.UniqueConstraint("kind", "target_id", name="uq_disclosure_binding_target"),
    )
    op.create_index(
        "ix_disclosure_binding_scope_target",
        "disclosure_bindings",
        ["workspace_id", "case_id", "kind", "target_id"],
    )
    for statement in disclosure_trigger_sql("disclosure_bindings", connection.dialect.name):
        op.execute(sa.text(statement))
    for statement in export_key_trigger_sql(connection.dialect.name):
        op.execute(sa.text(statement))


def downgrade() -> None:
    connection = op.get_bind()
    if connection.dialect.name not in {"sqlite", "postgresql"}:
        raise RuntimeError("Disclosure migration supports only SQLite/PostgreSQL")
    for statement in export_key_guard_drop_sql(connection.dialect.name):
        op.execute(sa.text(statement))
    if connection.dialect.name == "sqlite":
        # DROP TABLE with enabled SQLite FKs can issue an implicit DELETE.
        for suffix in ("insert", "update", "delete"):
            op.execute(sa.text(f"DROP TRIGGER IF EXISTS p1_disclosure_bindings_{suffix}"))
    op.drop_table("disclosure_bindings")
    if connection.dialect.name == "postgresql":
        for suffix in ("immutable", "scope"):
            op.execute(sa.text(f"DROP FUNCTION p1_disclosure_bindings_{suffix}()"))
