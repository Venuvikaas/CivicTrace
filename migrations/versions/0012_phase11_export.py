"""Alembic revision 0012: export/redaction tables (Phase 11).

Revision ID: 0012_phase11_export
Revises: 0011_phase10_review
"""

revision = "0012_phase11_export"
down_revision = "0011_phase10_review"

TABLES_UP = """
CREATE TABLE IF NOT EXISTS export_keys (
  id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL REFERENCES workspaces(id),
  key_id VARCHAR(128) NOT NULL, public_key_hex VARCHAR(128) NOT NULL,
  algorithm VARCHAR(32) NOT NULL DEFAULT 'Ed25519',
  active BOOLEAN NOT NULL DEFAULT TRUE,
  created_by VARCHAR(200) NOT NULL DEFAULT '', created_at TIMESTAMPTZ
);
CREATE TABLE IF NOT EXISTS redaction_proposals (
  id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL REFERENCES workspaces(id),
  case_id TEXT NOT NULL REFERENCES cases(id),
  target_type VARCHAR(32) NOT NULL, target_id VARCHAR(128) NOT NULL,
  pattern VARCHAR(64) NOT NULL, literal TEXT NOT NULL DEFAULT '',
  status VARCHAR(32) NOT NULL DEFAULT 'proposed',
  proposed_by VARCHAR(200) NOT NULL DEFAULT '',
  approved_by VARCHAR(200) NOT NULL DEFAULT '',
  created_at TIMESTAMPTZ, updated_at TIMESTAMPTZ
);
CREATE TABLE IF NOT EXISTS export_packages (
  id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL REFERENCES workspaces(id),
  case_id TEXT NOT NULL REFERENCES cases(id),
  claim_id TEXT NOT NULL REFERENCES claims(id),
  profile VARCHAR(32) NOT NULL DEFAULT 'standard',
  status VARCHAR(32) NOT NULL DEFAULT 'requested',
  error_code VARCHAR(64) NOT NULL DEFAULT '',
  requested_by VARCHAR(200) NOT NULL DEFAULT '',
  approved_by VARCHAR(200) NOT NULL DEFAULT '',
  approval_freeze JSONB NOT NULL DEFAULT '{}',
  snapshot_digest VARCHAR(128) NOT NULL DEFAULT '',
  manifest_digest VARCHAR(128) NOT NULL DEFAULT '',
  package_hash VARCHAR(128) NOT NULL DEFAULT '',
  signature JSONB NOT NULL DEFAULT '{}',
  object_key VARCHAR(512) NOT NULL DEFAULT '',
  supersedes_package_id TEXT NOT NULL DEFAULT '',
  expires_at TIMESTAMPTZ,
  created_at TIMESTAMPTZ, updated_at TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS ix_exports_case ON export_packages (case_id);
INSERT INTO schema_migrations(revision) VALUES ('0012_phase11_export') ON CONFLICT DO NOTHING;
"""

TABLES_DOWN = """
DROP TABLE IF EXISTS export_packages;
DROP TABLE IF EXISTS redaction_proposals;
DROP TABLE IF EXISTS export_keys;
DELETE FROM schema_migrations WHERE revision = '0012_phase11_export';
"""

from alembic import op  # noqa: E402


def upgrade() -> None:
    op.execute(TABLES_UP)


def downgrade() -> None:
    op.execute(TABLES_DOWN)
