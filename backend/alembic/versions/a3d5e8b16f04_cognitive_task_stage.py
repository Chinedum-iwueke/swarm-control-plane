"""Avoid deserializing large evidence-bearing contracts for stage counts."""

import sqlalchemy as sa
from alembic import op

revision = "a3d5e8b16f04"
down_revision = "f2c4d7a05e93"
branch_labels = None
depends_on = None


def upgrade():
    with op.get_context().autocommit_block():
        op.create_index(
            "ix_tasks_cognitive_stage_window",
            "tasks",
            ["task_type", sa.text("(input_contract ->> 'stage')"), "created_at"],
            postgresql_concurrently=True,
        )


def downgrade():
    with op.get_context().autocommit_block():
        op.drop_index(
            "ix_tasks_cognitive_stage_window",
            table_name="tasks",
            postgresql_concurrently=True,
        )
