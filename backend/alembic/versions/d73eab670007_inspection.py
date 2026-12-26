"""Index exact campaign references without blocking task writers."""

from alembic import op

revision = "d73eab670007"
down_revision = "c03b4471a2d3"
branch_labels = depends_on = None

INDEXES = {
    "ix_tasks_mc_campaign_digest": "approval_policy ->> 'campaign_digest'",
    "ix_tasks_mc_campaign_id": "input_contract ->> 'campaign_id'",
}


def upgrade():
    with op.get_context().autocommit_block():
        for name, expression in INDEXES.items():
            op.execute(
                f"CREATE INDEX CONCURRENTLY IF NOT EXISTS {name} ON tasks (({expression}))"
            )
        op.execute("ANALYZE tasks")


def downgrade():
    with op.get_context().autocommit_block():
        for name in INDEXES:
            op.execute(f"DROP INDEX CONCURRENTLY IF EXISTS {name}")
