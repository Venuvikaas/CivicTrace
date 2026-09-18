"""Alembic revision 0002: identity/case boundary tables + RLS (Phase 1).

Revision ID: 0002_phase1_identity
Revises: 0001_phase0_base
"""

revision = "0002_phase1_identity"
down_revision = "0001_phase0_base"

TABLES_UP = """
CREATE TABLE IF NOT EXISTS workspaces (
  id TEXT PRIMARY KEY, name VARCHAR(200) NOT NULL, status VARCHAR(32) NOT NULL DEFAULT 'active',
  retention_policy VARCHAR(64) NOT NULL DEFAULT 'default',
  egress_policy VARCHAR(64) NOT NULL DEFAULT 'deny_by_default',
  created_at TIMESTAMPTZ, created_by VARCHAR(200) NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS users (
  id TEXT PRIMARY KEY, issuer VARCHAR(512) NOT NULL, subject VARCHAR(512) NOT NULL,
  display_name VARCHAR(200) NOT NULL DEFAULT '', status VARCHAR(32) NOT NULL DEFAULT 'active',
  created_at TIMESTAMPTZ,
  CONSTRAINT uq_users_issuer_subject UNIQUE (issuer, subject)
);
CREATE TABLE IF NOT EXISTS workspace_memberships (
  id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL REFERENCES workspaces(id),
  user_id TEXT NOT NULL REFERENCES users(id),
  role VARCHAR(64) NOT NULL, status VARCHAR(32) NOT NULL DEFAULT 'active',
  created_at TIMESTAMPTZ
);
CREATE TABLE IF NOT EXISTS projects (
  id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL REFERENCES workspaces(id),
  title VARCHAR(300) NOT NULL, project_type VARCHAR(128) NOT NULL DEFAULT '',
  declared_jurisdiction VARCHAR(128) NOT NULL DEFAULT '',
  identifiers JSONB NOT NULL DEFAULT '{}',
  created_at TIMESTAMPTZ, created_by VARCHAR(200) NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS cases (
  id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL REFERENCES workspaces(id),
  project_id TEXT REFERENCES projects(id),
  title VARCHAR(200) NOT NULL, purpose TEXT NOT NULL DEFAULT '',
  period_start VARCHAR(32) NOT NULL DEFAULT '', period_end VARCHAR(32) NOT NULL DEFAULT '',
  jurisdiction_pack VARCHAR(128) NOT NULL DEFAULT '',
  jurisdiction_pack_version VARCHAR(64) NOT NULL DEFAULT '',
  access_basis VARCHAR(256) NOT NULL DEFAULT '',
  disclosure_status VARCHAR(64) NOT NULL DEFAULT 'internal',
  status VARCHAR(32) NOT NULL DEFAULT 'draft', version_no INTEGER NOT NULL DEFAULT 1,
  created_at TIMESTAMPTZ, created_by VARCHAR(200) NOT NULL DEFAULT '',
  updated_at TIMESTAMPTZ, updated_by VARCHAR(200) NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS case_memberships (
  id TEXT PRIMARY KEY, case_id TEXT NOT NULL REFERENCES cases(id),
  workspace_id TEXT NOT NULL REFERENCES workspaces(id),
  user_id TEXT NOT NULL REFERENCES users(id),
  role VARCHAR(64) NOT NULL, status VARCHAR(32) NOT NULL DEFAULT 'invited',
  can_export BOOLEAN NOT NULL DEFAULT FALSE, created_at TIMESTAMPTZ,
  CONSTRAINT uq_case_member UNIQUE (case_id, user_id)
);
CREATE TABLE IF NOT EXISTS policy_pack_references (
  id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL REFERENCES workspaces(id),
  pack_name VARCHAR(128) NOT NULL, pack_version VARCHAR(64) NOT NULL,
  status VARCHAR(32) NOT NULL DEFAULT 'active',
  activated_by VARCHAR(200) NOT NULL DEFAULT '', created_at TIMESTAMPTZ
);
CREATE TABLE IF NOT EXISTS audit_events (
  id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL REFERENCES workspaces(id),
  case_id TEXT, actor VARCHAR(512) NOT NULL, action VARCHAR(128) NOT NULL,
  object_type VARCHAR(128) NOT NULL, object_id TEXT NOT NULL,
  reason TEXT NOT NULL DEFAULT '', before JSONB NOT NULL DEFAULT '{}',
  after JSONB NOT NULL DEFAULT '{}',
  request_id VARCHAR(64) NOT NULL DEFAULT '', trace_id VARCHAR(64) NOT NULL DEFAULT '',
  timestamp TIMESTAMPTZ NOT NULL DEFAULT now(),
  prev_hash VARCHAR(64) NOT NULL, hash VARCHAR(64) NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_audit_ws_time ON audit_events (workspace_id, timestamp, id);
CREATE INDEX IF NOT EXISTS ix_cases_ws ON cases (workspace_id);
CREATE INDEX IF NOT EXISTS ix_case_members_case ON case_memberships (case_id);
INSERT INTO schema_migrations(revision) VALUES ('0002_phase1_identity') ON CONFLICT DO NOTHING;
"""

# Row-level security: every tenant table carries workspace_id; case-bound reads
# additionally require a case grant. Trusted claims are set transaction-locally
# by the API/worker after identity verification (set_config ... , true).
RLS_UP = """
ALTER TABLE workspaces ENABLE ROW LEVEL SECURITY;
ALTER TABLE workspace_memberships ENABLE ROW LEVEL SECURITY;
ALTER TABLE projects ENABLE ROW LEVEL SECURITY;
ALTER TABLE cases ENABLE ROW LEVEL SECURITY;
ALTER TABLE case_memberships ENABLE ROW LEVEL SECURITY;
ALTER TABLE policy_pack_references ENABLE ROW LEVEL SECURITY;
ALTER TABLE audit_events ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS ws_isolation ON workspaces;
CREATE POLICY ws_isolation ON workspaces
  USING (id = current_setting('app.workspace_id', true));

DROP POLICY IF EXISTS wsm_isolation ON workspace_memberships;
CREATE POLICY wsm_isolation ON workspace_memberships
  USING (workspace_id = current_setting('app.workspace_id', true));

DROP POLICY IF EXISTS project_isolation ON projects;
CREATE POLICY project_isolation ON projects
  USING (workspace_id = current_setting('app.workspace_id', true));

DROP POLICY IF EXISTS case_isolation ON cases;
CREATE POLICY case_isolation ON cases
  USING (workspace_id = current_setting('app.workspace_id', true)
    AND EXISTS (SELECT 1 FROM case_memberships m
      WHERE m.case_id = cases.id AND m.user_id = current_setting('app.user_id', true)
        AND m.status = 'active'));

DROP POLICY IF EXISTS cm_isolation ON case_memberships;
CREATE POLICY cm_isolation ON case_memberships
  USING (workspace_id = current_setting('app.workspace_id', true)
    AND EXISTS (SELECT 1 FROM case_memberships m
      WHERE m.case_id = case_memberships.case_id
        AND m.user_id = current_setting('app.user_id', true) AND m.status = 'active'));

DROP POLICY IF EXISTS pack_isolation ON policy_pack_references;
CREATE POLICY pack_isolation ON policy_pack_references
  USING (workspace_id = current_setting('app.workspace_id', true));

DROP POLICY IF EXISTS audit_isolation ON audit_events;
CREATE POLICY audit_isolation ON audit_events
  USING (workspace_id = current_setting('app.workspace_id', true));
"""

TABLES_DOWN = """
DELETE FROM schema_migrations WHERE revision = '0002_phase1_identity';
DROP TABLE IF EXISTS audit_events;
DROP TABLE IF EXISTS policy_pack_references;
DROP TABLE IF EXISTS case_memberships;
DROP TABLE IF EXISTS cases;
DROP TABLE IF EXISTS projects;
DROP TABLE IF EXISTS workspace_memberships;
DROP TABLE IF EXISTS users;
DROP TABLE IF EXISTS workspaces;
"""

from alembic import op  # noqa: E402


def upgrade() -> None:
    op.execute(TABLES_UP)
    op.execute(RLS_UP)


def downgrade() -> None:
    op.execute(TABLES_DOWN)
