"""Order committed invalidations independently of outbox allocation order."""

import sqlalchemy as sa

from alembic import op

revision = "c03b4471a2d3"
down_revision = "b6a482ef0901"
branch_labels = depends_on = None


def upgrade():
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.create_table(
        "mc_replay_head",
        sa.Column("singleton", sa.Boolean(), primary_key=True),
        sa.Column("epoch", sa.Uuid(), nullable=False),
        sa.Column("position", sa.BigInteger(), nullable=False),
        sa.Column("heartbeat", sa.DateTime(timezone=True)),
        sa.CheckConstraint("singleton"),
    )
    op.execute("INSERT INTO mc_replay_head VALUES (true, gen_random_uuid(), 0, NULL)")
    op.add_column("mission_control_outbox", sa.Column("position", sa.BigInteger()))
    op.create_index(
        "ix_mc_replay_position",
        "mission_control_outbox",
        ["position"],
        unique=True,
        postgresql_where=sa.text("position IS NOT NULL"),
    )


def downgrade():
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.execute(
        "UPDATE mission_control_outbox SET dispatched_at=NULL WHERE position IS NOT NULL"
    )
    op.drop_column("mission_control_outbox", "position")
    op.drop_table("mc_replay_head")
