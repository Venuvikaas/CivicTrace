"""Alembic revision 0003: immutable ingestion tables (Phase 2).

Revision ID: 0003_phase2_corpus
Revises: 0002_phase1_identity
"""

revision = "0003_phase2_corpus"
down_revision = "0002_phase1_identity"

TABLES_UP = """
CREATE TABLE IF NOT EXISTS upload_sessions (
  id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL REFERENCES workspaces(id),
  case_id TEXT NOT NULL REFERENCES cases(id),
  created_by VARCHAR(200) NOT NULL DEFAULT '', filename VARCHAR(512) NOT NULL DEFAULT '',
  declared_mime VARCHAR(128) NOT NULL DEFAULT '', declared_size INTEGER NOT NULL DEFAULT 0,
  source_type VARCHAR(32) NOT NULL DEFAULT 'uploaded',
  access_basis VARCHAR(256) NOT NULL DEFAULT '',
  idempotency_key VARCHAR(128) NOT NULL DEFAULT '', status VARCHAR(32) NOT NULL DEFAULT 'open',
  staging_key VARCHAR(512) NOT NULL DEFAULT '', error_code VARCHAR(64) NOT NULL DEFAULT '',
  result_source_id TEXT, result_version_id TEXT,
  created_at TIMESTAMPTZ, updated_at TIMESTAMPTZ
);
CREATE TABLE IF NOT EXISTS original_artifacts (
  id TEXT PRIMARY KEY, sha256 VARCHAR(64) NOT NULL UNIQUE,
  size_bytes INTEGER NOT NULL, detected_mime VARCHAR(128) NOT NULL,
  declared_mime VARCHAR(128) NOT NULL DEFAULT '', object_key VARCHAR(512) NOT NULL,
  scan_status VARCHAR(32) NOT NULL DEFAULT 'clean',
  scan_provenance JSONB NOT NULL DEFAULT '{}', created_at TIMESTAMPTZ
);
CREATE TABLE IF NOT EXISTS sources (
  id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL REFERENCES workspaces(id),
  case_id TEXT NOT NULL REFERENCES cases(id),
  source_type VARCHAR(32) NOT NULL DEFAULT 'uploaded',
  access_basis VARCHAR(256) NOT NULL DEFAULT '',
  original_filename VARCHAR(512) NOT NULL DEFAULT '',
  publisher_uri VARCHAR(1024) NOT NULL DEFAULT '',
  duplicate_of_artifact_id TEXT, created_by VARCHAR(200) NOT NULL DEFAULT '',
  created_at TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS ix_sources_case ON sources (case_id);
CREATE TABLE IF NOT EXISTS source_versions (
  id TEXT PRIMARY KEY, source_id TEXT NOT NULL REFERENCES sources(id),
  workspace_id TEXT NOT NULL REFERENCES workspaces(id),
  case_id TEXT NOT NULL REFERENCES cases(id),
  artifact_id TEXT NOT NULL REFERENCES original_artifacts(id),
  version_no INTEGER NOT NULL DEFAULT 1,
  acquired_at TIMESTAMPTZ, asserted_publisher_date VARCHAR(32) NOT NULL DEFAULT '',
  asserted_effective_date VARCHAR(32) NOT NULL DEFAULT '',
  status VARCHAR(32) NOT NULL DEFAULT 'accepted',
  processing_status VARCHAR(32) NOT NULL DEFAULT 'pending'
);
CREATE TABLE IF NOT EXISTS acquisition_assertions (
  id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL REFERENCES workspaces(id),
  case_id TEXT NOT NULL REFERENCES cases(id), source_id TEXT NOT NULL REFERENCES sources(id),
  artifact_id TEXT NOT NULL REFERENCES original_artifacts(id),
  kind VARCHAR(32) NOT NULL DEFAULT 'duplicate_bytes', detail TEXT NOT NULL DEFAULT '',
  created_by VARCHAR(200) NOT NULL DEFAULT '', created_at TIMESTAMPTZ
);
CREATE TABLE IF NOT EXISTS source_version_links (
  id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL REFERENCES workspaces(id),
  earlier_version_id TEXT NOT NULL, later_version_id TEXT NOT NULL,
  kind VARCHAR(32) NOT NULL DEFAULT 'possible_successor',
  created_by VARCHAR(200) NOT NULL DEFAULT '', created_at TIMESTAMPTZ
);
CREATE TABLE IF NOT EXISTS processing_jobs (
  id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL REFERENCES workspaces(id),
  case_id TEXT NOT NULL REFERENCES cases(id),
  source_version_id TEXT NOT NULL REFERENCES source_versions(id),
  state VARCHAR(32) NOT NULL DEFAULT 'queued',
  attempts INTEGER NOT NULL DEFAULT 0, max_attempts INTEGER NOT NULL DEFAULT 3,
  error_code VARCHAR(64) NOT NULL DEFAULT '', error_detail TEXT NOT NULL DEFAULT '',
  progress JSONB NOT NULL DEFAULT '{}',
  lease_owner VARCHAR(128) NOT NULL DEFAULT '', lease_expires_at TIMESTAMPTZ,
  idempotency_key VARCHAR(128) NOT NULL DEFAULT '',
  created_at TIMESTAMPTZ, updated_at TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS ix_jobs_state ON processing_jobs (state, lease_expires_at);
CREATE TABLE IF NOT EXISTS processing_stages (
  id TEXT PRIMARY KEY, job_id TEXT NOT NULL REFERENCES processing_jobs(id),
  name VARCHAR(64) NOT NULL, state VARCHAR(32) NOT NULL DEFAULT 'pending',
  error_code VARCHAR(64) NOT NULL DEFAULT '', detail TEXT NOT NULL DEFAULT '',
  updated_at TIMESTAMPTZ
);
CREATE TABLE IF NOT EXISTS quarantine_records (
  id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL REFERENCES workspaces(id),
  case_id TEXT NOT NULL REFERENCES cases(id), session_id TEXT NOT NULL,
  reason_code VARCHAR(64) NOT NULL, detail TEXT NOT NULL DEFAULT '',
  staging_key VARCHAR(512) NOT NULL DEFAULT '', created_at TIMESTAMPTZ
);
INSERT INTO schema_migrations(revision) VALUES ('0003_phase2_corpus') ON CONFLICT DO NOTHING;
"""

RLS_UP = """
ALTER TABLE upload_sessions ENABLE ROW LEVEL SECURITY;
ALTER TABLE sources ENABLE ROW LEVEL SECURITY;
ALTER TABLE source_versions ENABLE ROW LEVEL SECURITY;
ALTER TABLE acquisition_assertions ENABLE ROW LEVEL SECURITY;
ALTER TABLE processing_jobs ENABLE ROW LEVEL SECURITY;
ALTER TABLE quarantine_records ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS usess_isolation ON upload_sessions;
CREATE POLICY usess_isolation ON upload_sessions
  USING (workspace_id = current_setting('app.workspace_id', true));
DROP POLICY IF EXISTS src_isolation ON sources;
CREATE POLICY src_isolation ON sources
  USING (workspace_id = current_setting('app.workspace_id', true)
    AND EXISTS (SELECT 1 FROM case_memberships m WHERE m.case_id = sources.case_id
      AND m.user_id = current_setting('app.user_id', true) AND m.status = 'active'));
DROP POLICY IF EXISTS sv_isolation ON source_versions;
CREATE POLICY sv_isolation ON source_versions
  USING (workspace_id = current_setting('app.workspace_id', true)
    AND EXISTS (SELECT 1 FROM case_memberships m WHERE m.case_id = source_versions.case_id
      AND m.user_id = current_setting('app.user_id', true) AND m.status = 'active'));
DROP POLICY IF EXISTS job_isolation ON processing_jobs;
CREATE POLICY job_isolation ON processing_jobs
  USING (workspace_id = current_setting('app.workspace_id', true)
    AND EXISTS (SELECT 1 FROM case_memberships m WHERE m.case_id = processing_jobs.case_id
      AND m.user_id = current_setting('app.user_id', true) AND m.status = 'active'));
"""

TABLES_DOWN = """
DELETE FROM schema_migrations WHERE revision = '0003_phase2_corpus';
DROP TABLE IF EXISTS quarantine_records;
DROP TABLE IF EXISTS processing_stages;
DROP TABLE IF EXISTS processing_jobs;
DROP TABLE IF EXISTS source_version_links;
DROP TABLE IF EXISTS acquisition_assertions;
DROP TABLE IF EXISTS source_versions;
DROP TABLE IF EXISTS sources;
DROP TABLE IF EXISTS original_artifacts;
DROP TABLE IF EXISTS upload_sessions;
"""

from alembic import op  # noqa: E402


def upgrade() -> None:
    op.execute(TABLES_UP)
    op.execute(RLS_UP)


def downgrade() -> None:
    op.execute(TABLES_DOWN)
