"""Alembic initial revision (Phase 0): schema_migrations + outbox-ready base metadata.

Revision ID: 0001_phase0_base
"""

revision = "0001_phase0_base"
down_revision = None

DDL_UP = """
CREATE TABLE IF NOT EXISTS schema_migrations (
  revision TEXT PRIMARY KEY, applied_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS outbox_events (
  id UUID PRIMARY KEY, aggregate TEXT NOT NULL, payload JSONB NOT NULL,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(), published_at TIMESTAMPTZ
);
INSERT INTO schema_migrations(revision) VALUES ('0001_phase0_base') ON CONFLICT DO NOTHING;
"""

DDL_DOWN = """
DROP TABLE IF EXISTS outbox_events;
DELETE FROM schema_migrations WHERE revision = '0001_phase0_base';
"""

from alembic import op  # noqa: E402


def upgrade() -> None:
    op.execute(DDL_UP)


def downgrade() -> None:
    op.execute(DDL_DOWN)
