"""Store a reviewer-selected range on an append-only evidence verification."""

import sqlalchemy as sa
from alembic import op

revision = "0017_evidence_text_spans"
down_revision = "0016_audit_context_integrity"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "evidence_value_verifications",
        sa.Column("text_span", sa.JSON(none_as_null=True), nullable=True),
    )


def downgrade() -> None:
    raise RuntimeError("Downgrade would discard immutable verification coordinates.")
