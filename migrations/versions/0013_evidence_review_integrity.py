"""Add only the P1 evidence/review sidecars; never promote legacy assertions.

Can run in an Alembic Operations context against an existing ORM-created schema.
Reruns/partial installations fail before DDL rather than silently trusting them.
Downgrade is destructive to the TWO NEW TABLES ONLY; use only on disposable data.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0013_evidence_review_integrity"
down_revision = "0012_phase11_export"
branch_labels = None
depends_on = None

TABLES = ("evidence_value_verifications", "integrity_bindings")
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
    }
)

# Frozen copy of the P1 ORM trigger contract, deliberately independent of future
# mutable model definitions. Each tuple item is ONE statement, including trigger
# bodies (not a multi-statement op.execute script).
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
    if table not in TABLES or dialect not in {"sqlite", "postgresql"}:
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


def preflight(connection: sa.Connection) -> None:
    """Read-only, fail-closed checks before the first schema write."""
    if connection.dialect.name not in {"sqlite", "postgresql"}:
        raise RuntimeError("P1 migration supports only SQLite/PostgreSQL")
    existing = set(sa.inspect(connection).get_table_names())
    if existing.intersection(TABLES):
        raise RuntimeError("P1 sidecar conflict: existing/partial installation; no changes made")
    if not REQUIRED_TABLES.issubset(existing):
        raise RuntimeError("P1 migration requires an existing legacy baseline; no changes made")


def upgrade() -> None:
    connection = op.get_bind()
    preflight(connection)
    op.create_table(
        "evidence_value_verifications",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("workspace_id", sa.String(36), sa.ForeignKey("workspaces.id"), nullable=False),
        sa.Column("case_id", sa.String(36), sa.ForeignKey("cases.id"), nullable=False),
        sa.Column(
            "source_version_id", sa.String(36), sa.ForeignKey("source_versions.id"), nullable=False
        ),
        sa.Column("target_type", sa.String(32), nullable=False),
        sa.Column("target_id", sa.String(128), nullable=False),
        sa.Column(
            "processing_run_id", sa.String(36), sa.ForeignKey("processing_runs.id"), nullable=False
        ),
        sa.Column("source_sha256", sa.String(64), nullable=False),
        sa.Column("target_digest", sa.String(64), nullable=False),
        sa.Column("raw_extracted_value", sa.Text(), nullable=False),
        sa.Column("original_value", sa.Text(), nullable=False),
        sa.Column("confirmed_value", sa.Text(), nullable=False),
        sa.Column("correction_annotation_id", sa.String(36), nullable=False, server_default=""),
        sa.Column("visually_verified", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("reviewer_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        sa.CheckConstraint(
            "target_type IN ('region', 'table_cell')", name="ck_verification_target_type"
        ),
        sa.CheckConstraint("length(trim(target_id)) > 0", name="ck_verification_target_id"),
        sa.CheckConstraint(
            "length(trim(confirmed_value)) > 0", name="ck_verification_confirmed_value"
        ),
        sa.CheckConstraint("length(trim(reviewer_id)) > 0", name="ck_verification_reviewer"),
        sa.CheckConstraint("length(trim(reason)) > 0", name="ck_verification_reason"),
        sa.CheckConstraint("length(source_sha256) = 64", name="ck_verification_source_sha256"),
        sa.CheckConstraint("length(target_digest) = 64", name="ck_verification_target_digest"),
    )
    op.create_index(
        "ix_verification_scope_target",
        "evidence_value_verifications",
        ["workspace_id", "case_id", "target_type", "target_id"],
    )
    op.create_table(
        "integrity_bindings",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("workspace_id", sa.String(36), sa.ForeignKey("workspaces.id"), nullable=False),
        sa.Column("case_id", sa.String(36), sa.ForeignKey("cases.id"), nullable=False),
        sa.Column("claim_id", sa.String(36), sa.ForeignKey("claims.id"), nullable=False),
        sa.Column(
            "claim_version_id", sa.String(36), sa.ForeignKey("claim_versions.id"), nullable=False
        ),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("target_id", sa.String(128), nullable=False),
        sa.Column("material_digest", sa.String(64), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column("created_by", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        sa.CheckConstraint(
            "kind IN ('link', 'control', 'computation', 'snapshot', 'decision')",
            name="ck_integrity_binding_kind",
        ),
        sa.CheckConstraint("length(trim(target_id)) > 0", name="ck_integrity_binding_target_id"),
        sa.CheckConstraint("length(material_digest) = 64", name="ck_integrity_binding_digest"),
        sa.CheckConstraint("length(trim(created_by)) > 0", name="ck_integrity_binding_creator"),
        sa.UniqueConstraint("kind", "target_id", name="uq_integrity_binding_target"),
    )
    op.create_index(
        "ix_integrity_binding_claim",
        "integrity_bindings",
        ["workspace_id", "case_id", "claim_id", "kind"],
    )
    for table in TABLES:
        for statement in integrity_trigger_sql(table, connection.dialect.name):
            op.execute(sa.text(statement))


def downgrade() -> None:
    connection = op.get_bind()
    if connection.dialect.name not in {"sqlite", "postgresql"}:
        raise RuntimeError("P1 migration supports only SQLite/PostgreSQL")
    for table in reversed(TABLES):
        # SQLite DROP TABLE with FK enforcement can issue an implicit DELETE.
        # Remove only our table-local guards before dropping the new sidecars.
        if connection.dialect.name == "sqlite":
            for suffix in ("insert", "update", "delete"):
                op.execute(sa.text(f"DROP TRIGGER IF EXISTS p1_{table}_{suffix}"))
        op.drop_table(table)
        if connection.dialect.name == "postgresql":
            for suffix in ("immutable", "scope"):
                op.execute(sa.text(f"DROP FUNCTION p1_{table}_{suffix}()"))
