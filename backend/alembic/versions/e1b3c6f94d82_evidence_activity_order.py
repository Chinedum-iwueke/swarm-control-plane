"""Index bounded evidence activity replay."""

from alembic import op

revision = "e1b3c6f94d82"
down_revision = "d0a2b5f83c71"
branch_labels = None
depends_on = None


def upgrade():
    op.create_index(
        "ix_evidence_activity_order",
        "canonical_evidence_audit_events",
        ["created_at", "id"],
    )


def downgrade():
    op.drop_index(
        "ix_evidence_activity_order", table_name="canonical_evidence_audit_events"
    )
