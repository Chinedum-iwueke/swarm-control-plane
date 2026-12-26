"""Signed frame index and per-agent append-only attention log."""

import sqlalchemy as sa

from alembic import op

revision = "ae002ace0002"
down_revision = "ae001ace0001"
branch_labels = depends_on = None


def upgrade():
    op.create_table(
        "arm_a_market_frames",
        sa.Column(
            "digest",
            sa.String(64),
            sa.ForeignKey("quantitative_producer_receipts.receipt_digest"),
            primary_key=True,
        ),
        sa.Column("as_of", sa.BigInteger(), unique=True, nullable=False),
        sa.Column("signature", sa.String(64), nullable=False),
    )
    op.create_table(
        "arm_a_attention",
        sa.Column(
            "agent_id", sa.Uuid(), sa.ForeignKey("arm_a_standby.id"), primary_key=True
        ),
        sa.Column("revision", sa.Integer(), primary_key=True),
        sa.Column(
            "mandate",
            sa.String(64),
            sa.ForeignKey("arm_a_approvals.digest"),
            nullable=False,
        ),
        sa.Column(
            "frame",
            sa.String(64),
            sa.ForeignKey("arm_a_market_frames.digest"),
            nullable=False,
        ),
        sa.Column("at_ms", sa.BigInteger(), nullable=False),
        sa.Column("state", sa.JSON(), nullable=False),
        sa.Column("event", sa.JSON(), nullable=False),
    )
    if op.get_bind().dialect.name == "postgresql":
        for name in ("arm_a_market_frames", "arm_a_attention"):
            op.execute(
                f"CREATE TRIGGER prevent_change BEFORE UPDATE OR DELETE ON {name} FOR EACH ROW EXECUTE FUNCTION arm_a_immutable()"
            )


def downgrade():
    op.drop_table("arm_a_attention")
    op.drop_table("arm_a_market_frames")
