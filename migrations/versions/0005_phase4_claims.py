"""Alembic revision 0005: claims/coverage/citations tables (Phase 4).

Revision ID: 0005_phase4_claims
Revises: 0004_phase3_processing
"""

revision = "0005_phase4_claims"
down_revision = "0004_phase3_processing"

TABLES_UP = """
CREATE TABLE IF NOT EXISTS policy_packs (
  id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL REFERENCES workspaces(id),
  pack_id VARCHAR(128) NOT NULL, version VARCHAR(32) NOT NULL,
  authority TEXT NOT NULL DEFAULT '', limitations TEXT NOT NULL DEFAULT '',
  status VARCHAR(32) NOT NULL DEFAULT 'active',
  signature_status VARCHAR(32) NOT NULL DEFAULT 'dev-unsigned',
  spec JSONB NOT NULL DEFAULT '{}', activated_by VARCHAR(200) NOT NULL DEFAULT '',
  created_at TIMESTAMPTZ
);
CREATE TABLE IF NOT EXISTS claim_templates (
  id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL REFERENCES workspaces(id),
  pack_id TEXT NOT NULL REFERENCES policy_packs(id),
  template_key VARCHAR(128) NOT NULL, version VARCHAR(32) NOT NULL,
  claim_type VARCHAR(64) NOT NULL, assertion_schema JSONB NOT NULL DEFAULT '{}',
  evidence_classes JSONB NOT NULL DEFAULT '[]', valid_roles JSONB NOT NULL DEFAULT '[]',
  controlling_source_needs JSONB NOT NULL DEFAULT '[]', recipe_refs JSONB NOT NULL DEFAULT '[]',
  review_policy JSONB NOT NULL DEFAULT '{}', wording_rules TEXT NOT NULL DEFAULT '',
  created_at TIMESTAMPTZ
);
CREATE TABLE IF NOT EXISTS claims (
  id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL REFERENCES workspaces(id),
  case_id TEXT NOT NULL REFERENCES cases(id),
  template_id TEXT NOT NULL REFERENCES claim_templates(id),
  title VARCHAR(512) NOT NULL DEFAULT '', state VARCHAR(32) NOT NULL DEFAULT 'draft',
  owner VARCHAR(200) NOT NULL DEFAULT '',
  consequence_level VARCHAR(32) NOT NULL DEFAULT 'informational',
  version_no INTEGER NOT NULL DEFAULT 1, created_by VARCHAR(200) NOT NULL DEFAULT '',
  created_at TIMESTAMPTZ, updated_at TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS ix_claims_case ON claims (case_id);
CREATE TABLE IF NOT EXISTS claim_versions (
  id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL REFERENCES workspaces(id),
  case_id TEXT NOT NULL REFERENCES cases(id),
  claim_id TEXT NOT NULL REFERENCES claims(id),
  version_no INTEGER NOT NULL, wording TEXT NOT NULL DEFAULT '',
  structured_assertion JSONB NOT NULL DEFAULT '{}', scope TEXT NOT NULL DEFAULT '',
  template_version VARCHAR(32) NOT NULL DEFAULT '', reason TEXT NOT NULL DEFAULT '',
  created_by VARCHAR(200) NOT NULL DEFAULT '', created_at TIMESTAMPTZ
);
CREATE TABLE IF NOT EXISTS evidence_requirements (
  id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL REFERENCES workspaces(id),
  case_id TEXT NOT NULL REFERENCES cases(id),
  claim_id TEXT NOT NULL REFERENCES claims(id),
  requirement_key VARCHAR(128) NOT NULL, expected_class VARCHAR(128) NOT NULL,
  cardinality VARCHAR(16) NOT NULL DEFAULT '1', rationale TEXT NOT NULL DEFAULT '',
  required BOOLEAN NOT NULL DEFAULT TRUE, created_at TIMESTAMPTZ
);
CREATE TABLE IF NOT EXISTS coverage_entries (
  id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL REFERENCES workspaces(id),
  case_id TEXT NOT NULL REFERENCES cases(id),
  claim_id TEXT NOT NULL REFERENCES claims(id),
  requirement_id TEXT NOT NULL REFERENCES evidence_requirements(id),
  state VARCHAR(32) NOT NULL DEFAULT 'not_searched', notes TEXT NOT NULL DEFAULT '',
  search_scope TEXT NOT NULL DEFAULT '', searched_at VARCHAR(64) NOT NULL DEFAULT '',
  request_id TEXT NOT NULL DEFAULT '', updated_by VARCHAR(200) NOT NULL DEFAULT '',
  updated_at TIMESTAMPTZ
);
CREATE TABLE IF NOT EXISTS coverage_history (
  id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL REFERENCES workspaces(id),
  entry_id TEXT NOT NULL REFERENCES coverage_entries(id),
  from_state VARCHAR(32) NOT NULL DEFAULT '', to_state VARCHAR(32) NOT NULL DEFAULT '',
  actor VARCHAR(200) NOT NULL DEFAULT '', reason TEXT NOT NULL DEFAULT '',
  created_at TIMESTAMPTZ
);
CREATE TABLE IF NOT EXISTS records_requests (
  id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL REFERENCES workspaces(id),
  case_id TEXT NOT NULL REFERENCES cases(id),
  claim_id TEXT NOT NULL REFERENCES claims(id),
  requirement_id TEXT NOT NULL DEFAULT '', title TEXT NOT NULL DEFAULT '',
  assignee VARCHAR(200) NOT NULL DEFAULT '', status VARCHAR(32) NOT NULL DEFAULT 'open',
  created_by VARCHAR(200) NOT NULL DEFAULT '', created_at TIMESTAMPTZ, updated_at TIMESTAMPTZ
);
CREATE TABLE IF NOT EXISTS assignments (
  id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL REFERENCES workspaces(id),
  case_id TEXT NOT NULL REFERENCES cases(id),
  target_type VARCHAR(32) NOT NULL, target_id TEXT NOT NULL,
  assignee VARCHAR(200) NOT NULL DEFAULT '', status VARCHAR(32) NOT NULL DEFAULT 'open',
  created_by VARCHAR(200) NOT NULL DEFAULT '', created_at TIMESTAMPTZ
);
CREATE TABLE IF NOT EXISTS evidence_links (
  id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL REFERENCES workspaces(id),
  case_id TEXT NOT NULL REFERENCES cases(id),
  claim_id TEXT NOT NULL REFERENCES claims(id),
  claim_version_id TEXT NOT NULL REFERENCES claim_versions(id),
  source_version_id TEXT NOT NULL REFERENCES source_versions(id),
  target_type VARCHAR(32) NOT NULL, target_id VARCHAR(128) NOT NULL,
  role VARCHAR(32) NOT NULL, status VARCHAR(32) NOT NULL DEFAULT 'proposed',
  visual_verified BOOLEAN NOT NULL DEFAULT FALSE,
  reviewer VARCHAR(200) NOT NULL DEFAULT '', review_reason TEXT NOT NULL DEFAULT '',
  created_by VARCHAR(200) NOT NULL DEFAULT '', created_at TIMESTAMPTZ, updated_at TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS ix_links_version ON evidence_links (claim_version_id);
CREATE TABLE IF NOT EXISTS claim_comments (
  id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL REFERENCES workspaces(id),
  case_id TEXT NOT NULL REFERENCES cases(id),
  claim_id TEXT NOT NULL REFERENCES claims(id),
  author VARCHAR(200) NOT NULL DEFAULT '', body TEXT NOT NULL DEFAULT '',
  created_at TIMESTAMPTZ
);
INSERT INTO schema_migrations(revision) VALUES ('0005_phase4_claims') ON CONFLICT DO NOTHING;
"""

TABLES_DOWN = """
DROP TABLE IF EXISTS claim_comments;
DROP TABLE IF EXISTS evidence_links;
DROP TABLE IF EXISTS assignments;
DROP TABLE IF EXISTS records_requests;
DROP TABLE IF EXISTS coverage_history;
DROP TABLE IF EXISTS coverage_entries;
DROP TABLE IF EXISTS evidence_requirements;
DROP TABLE IF EXISTS claim_versions;
DROP TABLE IF EXISTS claims;
DROP TABLE IF EXISTS claim_templates;
DROP TABLE IF EXISTS policy_packs;
DELETE FROM schema_migrations WHERE revision = '0005_phase4_claims';
"""

from alembic import op  # noqa: E402


def upgrade() -> None:
    op.execute(TABLES_UP)


def downgrade() -> None:
    op.execute(TABLES_DOWN)
