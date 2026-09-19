"""Alembic revision 0011: review/disputes/corrections tables (Phase 10).

Revision ID: 0011_phase10_review
Revises: 0010_phase9_ai
"""

revision = "0011_phase10_review"
down_revision = "0010_phase9_ai"

TABLES_UP = """
CREATE TABLE IF NOT EXISTS alternative_explanations (
  id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL REFERENCES workspaces(id),
  case_id TEXT NOT NULL REFERENCES cases(id),
  claim_id TEXT NOT NULL REFERENCES claims(id),
  text TEXT NOT NULL DEFAULT '', category VARCHAR(64) NOT NULL DEFAULT '',
  supporting_links JSONB NOT NULL DEFAULT '[]',
  contradicting_links JSONB NOT NULL DEFAULT '[]',
  status VARCHAR(32) NOT NULL DEFAULT 'proposed',
  decided_by VARCHAR(200) NOT NULL DEFAULT '',
  decision_reason TEXT NOT NULL DEFAULT '',
  created_by VARCHAR(200) NOT NULL DEFAULT '',
  created_at TIMESTAMPTZ, updated_at TIMESTAMPTZ
);
CREATE TABLE IF NOT EXISTS challenge_snapshots (
  id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL REFERENCES workspaces(id),
  case_id TEXT NOT NULL REFERENCES cases(id),
  claim_id TEXT NOT NULL REFERENCES claims(id),
  claim_version_id TEXT NOT NULL REFERENCES claim_versions(id),
  version_no INTEGER NOT NULL DEFAULT 1,
  link_ids JSONB NOT NULL DEFAULT '[]',
  coverage JSONB NOT NULL DEFAULT '{}',
  corpus_snapshot JSONB NOT NULL DEFAULT '{}',
  computation_digests JSONB NOT NULL DEFAULT '{}',
  status VARCHAR(32) NOT NULL DEFAULT 'active',
  created_by VARCHAR(200) NOT NULL DEFAULT '', created_at TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS ix_snapshots_claim ON challenge_snapshots (claim_id);
CREATE TABLE IF NOT EXISTS review_decisions (
  id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL REFERENCES workspaces(id),
  case_id TEXT NOT NULL REFERENCES cases(id),
  claim_id TEXT NOT NULL REFERENCES claims(id),
  snapshot_id TEXT NOT NULL DEFAULT '',
  review_type VARCHAR(32) NOT NULL,
  target_version_id TEXT NOT NULL DEFAULT '',
  decision VARCHAR(64) NOT NULL,
  reasons TEXT NOT NULL DEFAULT '',
  reviewer VARCHAR(200) NOT NULL DEFAULT '',
  conflict_declared BOOLEAN NOT NULL DEFAULT FALSE,
  created_at TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS ix_decisions_claim ON review_decisions (claim_id);
CREATE TABLE IF NOT EXISTS disputes (
  id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL REFERENCES workspaces(id),
  case_id TEXT NOT NULL REFERENCES cases(id),
  claim_id TEXT NOT NULL REFERENCES claims(id),
  statement TEXT NOT NULL DEFAULT '',
  status VARCHAR(32) NOT NULL DEFAULT 'open',
  raised_by VARCHAR(200) NOT NULL DEFAULT '',
  resolution TEXT NOT NULL DEFAULT '',
  resolved_by VARCHAR(200) NOT NULL DEFAULT '',
  created_at TIMESTAMPTZ, updated_at TIMESTAMPTZ
);
CREATE TABLE IF NOT EXISTS corrections (
  id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL REFERENCES workspaces(id),
  case_id TEXT NOT NULL REFERENCES cases(id),
  claim_id TEXT NOT NULL REFERENCES claims(id),
  prior_version_id TEXT NOT NULL, new_version_id TEXT NOT NULL,
  reason TEXT NOT NULL DEFAULT '',
  created_by VARCHAR(200) NOT NULL DEFAULT '', created_at TIMESTAMPTZ
);
CREATE TABLE IF NOT EXISTS retractions (
  id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL REFERENCES workspaces(id),
  case_id TEXT NOT NULL REFERENCES cases(id),
  claim_id TEXT NOT NULL REFERENCES claims(id),
  target_type VARCHAR(32) NOT NULL DEFAULT 'claim',
  target_id TEXT NOT NULL DEFAULT '',
  reason TEXT NOT NULL DEFAULT '',
  authority VARCHAR(200) NOT NULL DEFAULT '',
  created_by VARCHAR(200) NOT NULL DEFAULT '', created_at TIMESTAMPTZ
);
CREATE TABLE IF NOT EXISTS approval_policies (
  id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL REFERENCES workspaces(id),
  case_id TEXT NOT NULL REFERENCES cases(id) UNIQUE,
  policy JSONB NOT NULL DEFAULT '{}',
  updated_by VARCHAR(200) NOT NULL DEFAULT '', updated_at TIMESTAMPTZ
);
INSERT INTO schema_migrations(revision) VALUES ('0011_phase10_review') ON CONFLICT DO NOTHING;
"""

TABLES_DOWN = """
DROP TABLE IF EXISTS approval_policies;
DROP TABLE IF EXISTS retractions;
DROP TABLE IF EXISTS corrections;
DROP TABLE IF EXISTS disputes;
DROP TABLE IF EXISTS review_decisions;
DROP TABLE IF EXISTS challenge_snapshots;
DROP TABLE IF EXISTS alternative_explanations;
DELETE FROM schema_migrations WHERE revision = '0011_phase10_review';
"""

from alembic import op  # noqa: E402


def upgrade() -> None:
    op.execute(TABLES_UP)


def downgrade() -> None:
    op.execute(TABLES_DOWN)
