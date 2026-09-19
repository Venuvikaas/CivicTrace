"""Alembic revision 0004: sandboxed processing tables (Phase 3).

Revision ID: 0004_phase3_processing
Revises: 0003_phase2_corpus
"""

revision = "0004_phase3_processing"
down_revision = "0003_phase2_corpus"

TABLES_UP = """
CREATE TABLE IF NOT EXISTS processing_profiles (
  id TEXT PRIMARY KEY, profile_version VARCHAR(64) NOT NULL UNIQUE,
  schema_version VARCHAR(64) NOT NULL DEFAULT '', spec JSONB NOT NULL DEFAULT '{}',
  created_at TIMESTAMPTZ
);
CREATE TABLE IF NOT EXISTS processing_runs (
  id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL REFERENCES workspaces(id),
  case_id TEXT NOT NULL REFERENCES cases(id),
  job_id TEXT NOT NULL REFERENCES processing_jobs(id),
  source_version_id TEXT NOT NULL REFERENCES source_versions(id),
  profile_id TEXT NOT NULL REFERENCES processing_profiles(id),
  run_key VARCHAR(128) NOT NULL, state VARCHAR(32) NOT NULL DEFAULT 'running',
  unavailable_capabilities JSONB NOT NULL DEFAULT '[]',
  result_digest VARCHAR(128) NOT NULL DEFAULT '',
  error_code VARCHAR(64) NOT NULL DEFAULT '',
  created_at TIMESTAMPTZ, updated_at TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS ix_runs_job ON processing_runs (job_id);
CREATE INDEX IF NOT EXISTS ix_runs_version ON processing_runs (source_version_id);
CREATE TABLE IF NOT EXISTS derived_representations (
  id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL REFERENCES workspaces(id),
  case_id TEXT NOT NULL REFERENCES cases(id),
  source_version_id TEXT NOT NULL REFERENCES source_versions(id),
  run_id TEXT NOT NULL REFERENCES processing_runs(id),
  kind VARCHAR(64) NOT NULL, source_hash VARCHAR(128) NOT NULL,
  processor_versions JSONB NOT NULL DEFAULT '{}',
  object_hash VARCHAR(128) NOT NULL, object_key VARCHAR(512) NOT NULL,
  status VARCHAR(32) NOT NULL DEFAULT 'ready', created_at TIMESTAMPTZ
);
CREATE TABLE IF NOT EXISTS pages (
  id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL REFERENCES workspaces(id),
  case_id TEXT NOT NULL REFERENCES cases(id),
  source_version_id TEXT NOT NULL REFERENCES source_versions(id),
  run_id TEXT NOT NULL REFERENCES processing_runs(id),
  page_index INTEGER NOT NULL, label VARCHAR(64) NOT NULL DEFAULT '',
  width_pt FLOAT NOT NULL, height_pt FLOAT NOT NULL,
  rotation_deg INTEGER NOT NULL DEFAULT 0, readability VARCHAR(32) NOT NULL DEFAULT 'readable',
  render_derivative_id TEXT NOT NULL DEFAULT '', created_at TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS ix_pages_version ON pages (source_version_id);
CREATE TABLE IF NOT EXISTS regions (
  id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL REFERENCES workspaces(id),
  case_id TEXT NOT NULL REFERENCES cases(id),
  page_id TEXT NOT NULL REFERENCES pages(id),
  source_version_id TEXT NOT NULL REFERENCES source_versions(id),
  run_id TEXT NOT NULL REFERENCES processing_runs(id),
  kind VARCHAR(32) NOT NULL DEFAULT 'text',
  x0 FLOAT NOT NULL, y0 FLOAT NOT NULL, x1 FLOAT NOT NULL, y1 FLOAT NOT NULL,
  reading_order INTEGER NOT NULL DEFAULT 0, raw_text TEXT NOT NULL DEFAULT '',
  normalized_text TEXT NOT NULL DEFAULT '', confidence FLOAT NOT NULL DEFAULT 1.0,
  derivative_id TEXT NOT NULL DEFAULT '',
  needs_visual_verification BOOLEAN NOT NULL DEFAULT FALSE, created_at TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS ix_regions_page ON regions (page_id);
CREATE TABLE IF NOT EXISTS extracted_tables (
  id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL REFERENCES workspaces(id),
  case_id TEXT NOT NULL REFERENCES cases(id),
  page_id TEXT NOT NULL REFERENCES pages(id),
  source_version_id TEXT NOT NULL REFERENCES source_versions(id),
  run_id TEXT NOT NULL REFERENCES processing_runs(id),
  n_rows INTEGER NOT NULL DEFAULT 0, n_cols INTEGER NOT NULL DEFAULT 0,
  confidence FLOAT NOT NULL DEFAULT 0.0, caption TEXT NOT NULL DEFAULT '',
  created_at TIMESTAMPTZ
);
CREATE TABLE IF NOT EXISTS table_cells (
  id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL REFERENCES workspaces(id),
  case_id TEXT NOT NULL REFERENCES cases(id),
  table_id TEXT NOT NULL REFERENCES extracted_tables(id),
  page_id TEXT NOT NULL REFERENCES pages(id),
  source_version_id TEXT NOT NULL REFERENCES source_versions(id),
  run_id TEXT NOT NULL REFERENCES processing_runs(id),
  row INTEGER NOT NULL, col INTEGER NOT NULL,
  row_span INTEGER NOT NULL DEFAULT 1, col_span INTEGER NOT NULL DEFAULT 1,
  raw_value TEXT NOT NULL DEFAULT '', normalized_value TEXT NOT NULL DEFAULT '',
  x0 FLOAT NOT NULL DEFAULT 0.0, y0 FLOAT NOT NULL DEFAULT 0.0,
  x1 FLOAT NOT NULL DEFAULT 0.0, y1 FLOAT NOT NULL DEFAULT 0.0,
  confidence FLOAT NOT NULL DEFAULT 0.0, created_at TIMESTAMPTZ
);
CREATE TABLE IF NOT EXISTS image_regions (
  id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL REFERENCES workspaces(id),
  case_id TEXT NOT NULL REFERENCES cases(id),
  page_id TEXT REFERENCES pages(id),
  source_version_id TEXT NOT NULL REFERENCES source_versions(id),
  run_id TEXT NOT NULL REFERENCES processing_runs(id),
  x0 FLOAT NOT NULL DEFAULT 0.0, y0 FLOAT NOT NULL DEFAULT 0.0,
  x1 FLOAT NOT NULL DEFAULT 0.0, y1 FLOAT NOT NULL DEFAULT 0.0,
  perceptual_hash VARCHAR(128) NOT NULL DEFAULT '',
  width_px INTEGER NOT NULL DEFAULT 0, height_px INTEGER NOT NULL DEFAULT 0,
  derivative_id TEXT NOT NULL DEFAULT '', created_at TIMESTAMPTZ
);
CREATE TABLE IF NOT EXISTS diagnostics (
  id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL REFERENCES workspaces(id),
  case_id TEXT NOT NULL REFERENCES cases(id),
  source_version_id TEXT NOT NULL REFERENCES source_versions(id),
  run_id TEXT NOT NULL REFERENCES processing_runs(id),
  page_index INTEGER, code VARCHAR(64) NOT NULL, detail TEXT NOT NULL DEFAULT '',
  acknowledged_by VARCHAR(200) NOT NULL DEFAULT '', created_at TIMESTAMPTZ
);
CREATE TABLE IF NOT EXISTS correction_annotations (
  id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL REFERENCES workspaces(id),
  case_id TEXT NOT NULL REFERENCES cases(id),
  region_id TEXT NOT NULL REFERENCES regions(id),
  proposed_text TEXT NOT NULL, status VARCHAR(32) NOT NULL DEFAULT 'proposed',
  proposed_by VARCHAR(200) NOT NULL DEFAULT '', reviewed_by VARCHAR(200) NOT NULL DEFAULT '',
  reason TEXT NOT NULL DEFAULT '', created_at TIMESTAMPTZ, updated_at TIMESTAMPTZ
);
INSERT INTO schema_migrations(revision) VALUES ('0004_phase3_processing') ON CONFLICT DO NOTHING;
"""

TABLES_DOWN = """
DROP TABLE IF EXISTS correction_annotations;
DROP TABLE IF EXISTS diagnostics;
DROP TABLE IF EXISTS image_regions;
DROP TABLE IF EXISTS table_cells;
DROP TABLE IF EXISTS extracted_tables;
DROP TABLE IF EXISTS regions;
DROP TABLE IF EXISTS pages;
DROP TABLE IF EXISTS derived_representations;
DROP TABLE IF EXISTS processing_runs;
DROP TABLE IF EXISTS processing_profiles;
DELETE FROM schema_migrations WHERE revision = '0004_phase3_processing';
"""

from alembic import op  # noqa: E402


def upgrade() -> None:
    op.execute(TABLES_UP)


def downgrade() -> None:
    op.execute(TABLES_DOWN)
