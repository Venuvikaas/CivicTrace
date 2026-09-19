"""Alembic revision 0010: AI proposals/summaries/visual tables (Phase 9).

Revision ID: 0010_phase9_ai
Revises: 0009_phase8_reconcile
"""

revision = "0010_phase9_ai"
down_revision = "0009_phase8_reconcile"

TABLES_UP = """
CREATE TABLE IF NOT EXISTS ai_proposals (
  id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL REFERENCES workspaces(id),
  case_id TEXT NOT NULL REFERENCES cases(id),
  operation VARCHAR(64) NOT NULL,
  input_handles JSONB NOT NULL DEFAULT '{}',
  input_hashes JSONB NOT NULL DEFAULT '[]',
  candidate_ids JSONB NOT NULL DEFAULT '[]', routes JSONB NOT NULL DEFAULT '[]',
  prompt_version VARCHAR(32) NOT NULL DEFAULT '',
  prompt_hash VARCHAR(128) NOT NULL DEFAULT '',
  model VARCHAR(128) NOT NULL DEFAULT '',
  model_revision VARCHAR(128) NOT NULL DEFAULT '',
  runtime VARCHAR(64) NOT NULL DEFAULT '',
  schema_version VARCHAR(32) NOT NULL DEFAULT '',
  output JSONB NOT NULL DEFAULT '{}',
  uncertainty VARCHAR(16) NOT NULL DEFAULT 'medium',
  abstention_reason TEXT NOT NULL DEFAULT '',
  tokens INTEGER NOT NULL DEFAULT 0,
  cost_estimate VARCHAR(64) NOT NULL DEFAULT '0',
  latency_ms INTEGER NOT NULL DEFAULT 0,
  status VARCHAR(32) NOT NULL DEFAULT 'proposed',
  failure_reasons JSONB NOT NULL DEFAULT '[]',
  reviewer VARCHAR(200) NOT NULL DEFAULT '',
  disposition_reason TEXT NOT NULL DEFAULT '',
  created_by VARCHAR(200) NOT NULL DEFAULT '',
  created_at TIMESTAMPTZ, updated_at TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS ix_ai_proposals_case ON ai_proposals (case_id);
CREATE TABLE IF NOT EXISTS evidence_summaries (
  id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL REFERENCES workspaces(id),
  case_id TEXT NOT NULL REFERENCES cases(id),
  claim_version_id TEXT NOT NULL REFERENCES claim_versions(id),
  proposal_id TEXT NOT NULL REFERENCES ai_proposals(id),
  sentences JSONB NOT NULL DEFAULT '[]',
  limitations TEXT NOT NULL DEFAULT '',
  status VARCHAR(32) NOT NULL DEFAULT 'accepted',
  reviewer VARCHAR(200) NOT NULL DEFAULT '', created_at TIMESTAMPTZ
);
CREATE TABLE IF NOT EXISTS visual_annotations (
  id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL REFERENCES workspaces(id),
  case_id TEXT NOT NULL REFERENCES cases(id),
  image_region_id TEXT NOT NULL REFERENCES image_regions(id),
  proposal_id TEXT NOT NULL REFERENCES ai_proposals(id),
  attributes JSONB NOT NULL DEFAULT '[]',
  uncertainty VARCHAR(16) NOT NULL DEFAULT 'high',
  status VARCHAR(32) NOT NULL DEFAULT 'accepted',
  reviewer VARCHAR(200) NOT NULL DEFAULT '', created_at TIMESTAMPTZ
);
CREATE TABLE IF NOT EXISTS visual_embeddings (
  id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL REFERENCES workspaces(id),
  case_id TEXT NOT NULL REFERENCES cases(id),
  image_region_id TEXT NOT NULL REFERENCES image_regions(id),
  content_hash VARCHAR(128) NOT NULL,
  model VARCHAR(128) NOT NULL DEFAULT '',
  model_revision VARCHAR(128) NOT NULL DEFAULT '',
  dimensions INTEGER NOT NULL DEFAULT 64,
  vector JSONB NOT NULL DEFAULT '[]',
  meta JSONB NOT NULL DEFAULT '{}',
  status VARCHAR(32) NOT NULL DEFAULT 'ready',
  created_at TIMESTAMPTZ
);
CREATE TABLE IF NOT EXISTS visual_gates (
  id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL REFERENCES workspaces(id),
  gate VARCHAR(64) NOT NULL DEFAULT 'visual_benchmark',
  passed BOOLEAN NOT NULL DEFAULT FALSE,
  report JSONB NOT NULL DEFAULT '{}',
  decided_by VARCHAR(200) NOT NULL DEFAULT '',
  created_at TIMESTAMPTZ, updated_at TIMESTAMPTZ
);
INSERT INTO schema_migrations(revision) VALUES ('0010_phase9_ai') ON CONFLICT DO NOTHING;
"""

TABLES_DOWN = """
DROP TABLE IF EXISTS visual_gates;
DROP TABLE IF EXISTS visual_embeddings;
DROP TABLE IF EXISTS visual_annotations;
DROP TABLE IF EXISTS evidence_summaries;
DROP TABLE IF EXISTS ai_proposals;
DELETE FROM schema_migrations WHERE revision = '0010_phase9_ai';
"""

from alembic import op  # noqa: E402


def upgrade() -> None:
    op.execute(TABLES_UP)


def downgrade() -> None:
    op.execute(TABLES_DOWN)
