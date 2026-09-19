"""Alembic revision 0007: semantic models/builds/indexes/evals (Phase 6).

Revision ID: 0007_phase6_semantic
Revises: 0006_phase5_retrieval
"""

revision = "0007_phase6_semantic"
down_revision = "0006_phase5_retrieval"

TABLES_UP = """
CREATE TABLE IF NOT EXISTS embedding_models (
  id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL REFERENCES workspaces(id),
  name VARCHAR(128) NOT NULL, revision VARCHAR(128) NOT NULL DEFAULT '',
  dimensions INTEGER NOT NULL, instruction TEXT NOT NULL DEFAULT '',
  modality VARCHAR(32) NOT NULL DEFAULT 'text',
  provider VARCHAR(32) NOT NULL DEFAULT 'fake',
  egress_class VARCHAR(32) NOT NULL DEFAULT 'local',
  status VARCHAR(32) NOT NULL DEFAULT 'active',
  max_query_tokens INTEGER NOT NULL DEFAULT 512,
  max_targets_per_build INTEGER NOT NULL DEFAULT 10000,
  created_at TIMESTAMPTZ
);
CREATE TABLE IF NOT EXISTS reranker_models (
  id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL REFERENCES workspaces(id),
  name VARCHAR(128) NOT NULL, revision VARCHAR(128) NOT NULL DEFAULT '',
  provider VARCHAR(32) NOT NULL DEFAULT 'fake',
  egress_class VARCHAR(32) NOT NULL DEFAULT 'local',
  status VARCHAR(32) NOT NULL DEFAULT 'active',
  max_query_tokens INTEGER NOT NULL DEFAULT 512,
  max_candidates_per_call INTEGER NOT NULL DEFAULT 50,
  created_at TIMESTAMPTZ
);
CREATE TABLE IF NOT EXISTS embeddings (
  id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL REFERENCES workspaces(id),
  case_id TEXT NOT NULL REFERENCES cases(id),
  target_type VARCHAR(32) NOT NULL DEFAULT 'region',
  target_id VARCHAR(128) NOT NULL, content_hash VARCHAR(128) NOT NULL,
  embedding_key VARCHAR(128) NOT NULL,
  model_id TEXT NOT NULL REFERENCES embedding_models(id),
  instruction TEXT NOT NULL DEFAULT '', normalization VARCHAR(32) NOT NULL DEFAULT '',
  dimensions INTEGER NOT NULL, vector JSONB NOT NULL DEFAULT '[]',
  context JSONB NOT NULL DEFAULT '{}', status VARCHAR(32) NOT NULL DEFAULT 'ready',
  created_at TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS ix_embeddings_case_model ON embeddings (case_id, model_id);
CREATE TABLE IF NOT EXISTS embedding_indexes (
  id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL REFERENCES workspaces(id),
  case_id TEXT NOT NULL REFERENCES cases(id),
  model_id TEXT NOT NULL REFERENCES embedding_models(id),
  strategy VARCHAR(32) NOT NULL DEFAULT 'exact_scan',
  params JSONB NOT NULL DEFAULT '{}', corpus_snapshot JSONB NOT NULL DEFAULT '{}',
  status VARCHAR(32) NOT NULL DEFAULT 'active', created_at TIMESTAMPTZ
);
CREATE TABLE IF NOT EXISTS embedding_builds (
  id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL REFERENCES workspaces(id),
  case_id TEXT NOT NULL REFERENCES cases(id),
  model_id TEXT NOT NULL REFERENCES embedding_models(id),
  status VARCHAR(32) NOT NULL DEFAULT 'queued',
  targets_total INTEGER NOT NULL DEFAULT 0,
  targets_embedded INTEGER NOT NULL DEFAULT 0,
  targets_quarantined INTEGER NOT NULL DEFAULT 0,
  error_code VARCHAR(64) NOT NULL DEFAULT '',
  created_by VARCHAR(200) NOT NULL DEFAULT '',
  created_at TIMESTAMPTZ, updated_at TIMESTAMPTZ
);
CREATE TABLE IF NOT EXISTS rerank_records (
  id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL REFERENCES workspaces(id),
  case_id TEXT NOT NULL REFERENCES cases(id),
  run_id TEXT NOT NULL REFERENCES retrieval_runs(id),
  model_id TEXT NOT NULL DEFAULT '',
  model_revision VARCHAR(128) NOT NULL DEFAULT '',
  input_candidate_ids JSONB NOT NULL DEFAULT '[]',
  scores JSONB NOT NULL DEFAULT '{}', truncation JSONB NOT NULL DEFAULT '{}',
  status VARCHAR(32) NOT NULL DEFAULT 'applied', created_at TIMESTAMPTZ
);
CREATE TABLE IF NOT EXISTS model_events (
  id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL REFERENCES workspaces(id),
  model_kind VARCHAR(32) NOT NULL, model_id TEXT NOT NULL,
  action VARCHAR(64) NOT NULL, actor VARCHAR(200) NOT NULL DEFAULT '',
  detail JSONB NOT NULL DEFAULT '{}', created_at TIMESTAMPTZ
);
CREATE TABLE IF NOT EXISTS semantic_evals (
  id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL REFERENCES workspaces(id),
  case_id TEXT NOT NULL REFERENCES cases(id),
  report JSONB NOT NULL DEFAULT '{}', gates JSONB NOT NULL DEFAULT '{}',
  created_by VARCHAR(200) NOT NULL DEFAULT '', created_at TIMESTAMPTZ
);
INSERT INTO schema_migrations(revision) VALUES ('0007_phase6_semantic') ON CONFLICT DO NOTHING;
"""

TABLES_DOWN = """
DROP TABLE IF EXISTS semantic_evals;
DROP TABLE IF EXISTS model_events;
DROP TABLE IF EXISTS rerank_records;
DROP TABLE IF EXISTS embedding_builds;
DROP TABLE IF EXISTS embedding_indexes;
DROP TABLE IF EXISTS embeddings;
DROP TABLE IF EXISTS reranker_models;
DROP TABLE IF EXISTS embedding_models;
DELETE FROM schema_migrations WHERE revision = '0007_phase6_semantic';
"""

from alembic import op  # noqa: E402


def upgrade() -> None:
    op.execute(TABLES_UP)


def downgrade() -> None:
    op.execute(TABLES_DOWN)
