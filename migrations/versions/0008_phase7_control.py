"""Alembic revision 0008: source-control tables (Phase 7).

Revision ID: 0008_phase7_control
Revises: 0007_phase6_semantic
"""

revision = "0008_phase7_control"
down_revision = "0007_phase6_semantic"

TABLES_UP = """
CREATE TABLE IF NOT EXISTS contracts (
  id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL REFERENCES workspaces(id),
  case_id TEXT NOT NULL REFERENCES cases(id),
  identifier VARCHAR(256) NOT NULL, title VARCHAR(512) NOT NULL DEFAULT '',
  status VARCHAR(32) NOT NULL DEFAULT 'active',
  created_by VARCHAR(200) NOT NULL DEFAULT '', created_at TIMESTAMPTZ
);
CREATE TABLE IF NOT EXISTS contract_document_assertions (
  id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL REFERENCES workspaces(id),
  case_id TEXT NOT NULL REFERENCES cases(id),
  contract_id TEXT NOT NULL REFERENCES contracts(id),
  source_version_id TEXT NOT NULL REFERENCES source_versions(id),
  role VARCHAR(32) NOT NULL DEFAULT 'original',
  asserted_effective_date VARCHAR(32) NOT NULL DEFAULT '',
  asserted_identifier VARCHAR(256) NOT NULL DEFAULT '',
  created_by VARCHAR(200) NOT NULL DEFAULT '', created_at TIMESTAMPTZ
);
CREATE TABLE IF NOT EXISTS clause_assertions (
  id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL REFERENCES workspaces(id),
  case_id TEXT NOT NULL REFERENCES cases(id),
  contract_id TEXT NOT NULL REFERENCES contracts(id),
  source_version_id TEXT NOT NULL REFERENCES source_versions(id),
  clause_ref VARCHAR(256) NOT NULL DEFAULT '',
  line_item_ref VARCHAR(128) NOT NULL DEFAULT '',
  asserted_value TEXT NOT NULL DEFAULT '',
  milestone VARCHAR(128) NOT NULL DEFAULT '',
  period_start VARCHAR(32) NOT NULL DEFAULT '',
  period_end VARCHAR(32) NOT NULL DEFAULT '',
  created_by VARCHAR(200) NOT NULL DEFAULT '', created_at TIMESTAMPTZ
);
CREATE TABLE IF NOT EXISTS supersession_relationships (
  id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL REFERENCES workspaces(id),
  case_id TEXT NOT NULL REFERENCES cases(id),
  earlier_version_id TEXT NOT NULL, later_version_id TEXT NOT NULL,
  applicability JSONB NOT NULL DEFAULT '{}',
  basis_earlier JSONB NOT NULL DEFAULT '{}',
  basis_later JSONB NOT NULL DEFAULT '{}',
  rule_version VARCHAR(32) NOT NULL DEFAULT '',
  confidence VARCHAR(32) NOT NULL DEFAULT 'ambiguous',
  status VARCHAR(32) NOT NULL DEFAULT 'proposed',
  reviewer VARCHAR(200) NOT NULL DEFAULT '', review_reason TEXT NOT NULL DEFAULT '',
  created_by VARCHAR(200) NOT NULL DEFAULT '',
  created_at TIMESTAMPTZ, updated_at TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS ix_supersession_case ON supersession_relationships (case_id);
CREATE TABLE IF NOT EXISTS controlling_source_decisions (
  id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL REFERENCES workspaces(id),
  case_id TEXT NOT NULL REFERENCES cases(id),
  claim_id TEXT NOT NULL DEFAULT '', input_role VARCHAR(128) NOT NULL DEFAULT '',
  scope_label TEXT NOT NULL DEFAULT '',
  candidate_version_ids JSONB NOT NULL DEFAULT '[]',
  selected_version_id TEXT NOT NULL DEFAULT '',
  selected_target JSONB NOT NULL DEFAULT '{}',
  rejected JSONB NOT NULL DEFAULT '[]',
  rule_version VARCHAR(32) NOT NULL DEFAULT '',
  status VARCHAR(32) NOT NULL DEFAULT 'ambiguous',
  reviewer VARCHAR(200) NOT NULL DEFAULT '', reason TEXT NOT NULL DEFAULT '',
  created_at TIMESTAMPTZ, updated_at TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS ix_decisions_case ON controlling_source_decisions (case_id);
CREATE TABLE IF NOT EXISTS dependency_records (
  id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL REFERENCES workspaces(id),
  case_id TEXT NOT NULL REFERENCES cases(id),
  source_version_id TEXT NOT NULL REFERENCES source_versions(id),
  dependent_type VARCHAR(64) NOT NULL, dependent_id VARCHAR(128) NOT NULL,
  status VARCHAR(32) NOT NULL DEFAULT 'active',
  reason TEXT NOT NULL DEFAULT '', created_at TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS ix_dependencies_case ON dependency_records (case_id);
INSERT INTO schema_migrations(revision) VALUES ('0008_phase7_control') ON CONFLICT DO NOTHING;
"""

TABLES_DOWN = """
DROP TABLE IF EXISTS dependency_records;
DROP TABLE IF EXISTS controlling_source_decisions;
DROP TABLE IF EXISTS supersession_relationships;
DROP TABLE IF EXISTS clause_assertions;
DROP TABLE IF EXISTS contract_document_assertions;
DROP TABLE IF EXISTS contracts;
DELETE FROM schema_migrations WHERE revision = '0008_phase7_control';
"""

from alembic import op  # noqa: E402


def upgrade() -> None:
    op.execute(TABLES_UP)


def downgrade() -> None:
    op.execute(TABLES_DOWN)
