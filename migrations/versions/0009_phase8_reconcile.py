"""Alembic revision 0009: reconciliation tables (Phase 8).

Revision ID: 0009_phase8_reconcile
Revises: 0008_phase7_control
"""

revision = "0009_phase8_reconcile"
down_revision = "0008_phase7_control"

TABLES_UP = """
CREATE TABLE IF NOT EXISTS recipes (
  id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL REFERENCES workspaces(id),
  recipe_key VARCHAR(128) NOT NULL, version VARCHAR(32) NOT NULL,
  schema JSONB NOT NULL DEFAULT '{}',
  code_version VARCHAR(32) NOT NULL DEFAULT '',
  created_at TIMESTAMPTZ
);
CREATE TABLE IF NOT EXISTS unit_conversions (
  id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL REFERENCES workspaces(id),
  from_unit VARCHAR(32) NOT NULL, to_unit VARCHAR(32) NOT NULL,
  factor VARCHAR(64) NOT NULL, dimension VARCHAR(32) NOT NULL DEFAULT '',
  authority TEXT NOT NULL DEFAULT '',
  rule_version VARCHAR(32) NOT NULL DEFAULT 'unit-registry-v1',
  reviewer VARCHAR(200) NOT NULL DEFAULT '',
  status VARCHAR(32) NOT NULL DEFAULT 'active', created_at TIMESTAMPTZ
);
CREATE TABLE IF NOT EXISTS computations (
  id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL REFERENCES workspaces(id),
  case_id TEXT NOT NULL REFERENCES cases(id),
  claim_id TEXT NOT NULL DEFAULT '', claim_version_id TEXT NOT NULL DEFAULT '',
  recipe_id TEXT NOT NULL REFERENCES recipes(id),
  state VARCHAR(32) NOT NULL DEFAULT 'draft',
  inputs JSONB NOT NULL DEFAULT '{}', assumptions JSONB NOT NULL DEFAULT '[]',
  tolerance JSONB NOT NULL DEFAULT '{}', outputs JSONB NOT NULL DEFAULT '{}',
  warnings JSONB NOT NULL DEFAULT '[]', provisional_reasons JSONB NOT NULL DEFAULT '[]',
  result_digest VARCHAR(128) NOT NULL DEFAULT '',
  code_version VARCHAR(32) NOT NULL DEFAULT '',
  supersedes_id TEXT NOT NULL DEFAULT '',
  created_by VARCHAR(200) NOT NULL DEFAULT '', created_at TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS ix_computations_case ON computations (case_id);
INSERT INTO schema_migrations(revision) VALUES ('0009_phase8_reconcile') ON CONFLICT DO NOTHING;
"""

TABLES_DOWN = """
DROP TABLE IF EXISTS computations;
DROP TABLE IF EXISTS unit_conversions;
DROP TABLE IF EXISTS recipes;
DELETE FROM schema_migrations WHERE revision = '0009_phase8_reconcile';
"""

from alembic import op  # noqa: E402


def upgrade() -> None:
    op.execute(TABLES_UP)


def downgrade() -> None:
    op.execute(TABLES_DOWN)
