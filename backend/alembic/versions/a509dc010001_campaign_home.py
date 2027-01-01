"""Index campaign focus predicates without locking out task writers."""

from alembic import op

revision = "a509dc010001"
down_revision = "ae006ace0006"
branch_labels = None
depends_on = None

INDEXES = {
    "ix_tasks_mc_contract_digest": "input_contract ->> 'campaign_digest'",
    "ix_tasks_mc_review_digest": "input_contract #>> '{subject,campaign_digest}'",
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
