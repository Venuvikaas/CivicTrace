"""Alembic revision 0006: retrieval runs/candidates/filters/gold (Phase 5).

Revision ID: 0006_phase5_retrieval
Revises: 0005_phase4_claims
"""

revision = "0006_phase5_retrieval"
down_revision = "0005_phase4_claims"

TABLES_UP = """
CREATE TABLE IF NOT EXISTS retrieval_runs (
  id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL REFERENCES workspaces(id),
  case_id TEXT NOT NULL REFERENCES cases(id),
  query_hash VARCHAR(128) NOT NULL, query_text TEXT NOT NULL DEFAULT '',
  filters JSONB NOT NULL DEFAULT '{}', routes JSONB NOT NULL DEFAULT '[]',
  parsed_intent JSONB NOT NULL DEFAULT '{}',
  router_version VARCHAR(32) NOT NULL DEFAULT '',
  index_version VARCHAR(64) NOT NULL DEFAULT '',
  auth_scope_hash VARCHAR(128) NOT NULL DEFAULT '',
  corpus_snapshot JSONB NOT NULL DEFAULT '{}', timings_ms JSONB NOT NULL DEFAULT '{}',
  errors JSONB NOT NULL DEFAULT '[]', created_by VARCHAR(200) NOT NULL DEFAULT '',
  created_at TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS ix_retrieval_runs_case ON retrieval_runs (case_id);
CREATE TABLE IF NOT EXISTS retrieval_candidates (
  id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL REFERENCES workspaces(id),
  case_id TEXT NOT NULL REFERENCES cases(id),
  run_id TEXT NOT NULL REFERENCES retrieval_runs(id),
  route VARCHAR(32) NOT NULL, source_id TEXT NOT NULL DEFAULT '',
  source_version_id TEXT NOT NULL REFERENCES source_versions(id),
  target_type VARCHAR(32) NOT NULL, target_id VARCHAR(128) NOT NULL,
  processing_run_id TEXT NOT NULL DEFAULT '',
  route_rank INTEGER NOT NULL, route_score FLOAT NOT NULL,
  fused_rank INTEGER NOT NULL DEFAULT 0, fused_score FLOAT NOT NULL DEFAULT 0.0,
  reason JSONB NOT NULL DEFAULT '{}', matched_text TEXT NOT NULL DEFAULT '',
  superseded_warning BOOLEAN NOT NULL DEFAULT FALSE,
  selected BOOLEAN NOT NULL DEFAULT FALSE, created_at TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS ix_retrieval_candidates_run ON retrieval_candidates (run_id);
CREATE TABLE IF NOT EXISTS saved_filters (
  id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL REFERENCES workspaces(id),
  case_id TEXT NOT NULL REFERENCES cases(id),
  name VARCHAR(200) NOT NULL, filters JSONB NOT NULL DEFAULT '{}',
  created_by VARCHAR(200) NOT NULL DEFAULT '', created_at TIMESTAMPTZ
);
CREATE TABLE IF NOT EXISTS gold_queries (
  id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL REFERENCES workspaces(id),
  query_text TEXT NOT NULL, filters JSONB NOT NULL DEFAULT '{}',
  required_route VARCHAR(32) NOT NULL DEFAULT '',
  predicates JSONB NOT NULL DEFAULT '[]', top_k INTEGER NOT NULL DEFAULT 5,
  created_at TIMESTAMPTZ
);
INSERT INTO schema_migrations(revision) VALUES ('0006_phase5_retrieval') ON CONFLICT DO NOTHING;
"""

TABLES_DOWN = """
DROP TABLE IF EXISTS gold_queries;
DROP TABLE IF EXISTS saved_filters;
DROP TABLE IF EXISTS retrieval_candidates;
DROP TABLE IF EXISTS retrieval_runs;
DELETE FROM schema_migrations WHERE revision = '0006_phase5_retrieval';
"""

from alembic import op  # noqa: E402


def upgrade() -> None:
    op.execute(TABLES_UP)


def downgrade() -> None:
    op.execute(TABLES_DOWN)
