"""Support predicate/time-window observations without scanning the entire graph."""

from alembic import op

revision = "f2c4d7a05e93"
down_revision = "e1b3c6f94d82"
branch_labels = None
depends_on = None


def upgrade():
    with op.get_context().autocommit_block():
        op.create_index(
            "ix_evidence_edges_activity",
            "canonical_evidence_edges",
            ["predicate", "created_at", "id"],
            postgresql_concurrently=True,
        )


def downgrade():
    with op.get_context().autocommit_block():
        op.drop_index(
            "ix_evidence_edges_activity",
            table_name="canonical_evidence_edges",
            postgresql_concurrently=True,
        )
