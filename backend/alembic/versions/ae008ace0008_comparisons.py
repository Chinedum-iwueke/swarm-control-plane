"""Append-only prospective comparison registry."""

import sqlalchemy as sa
from alembic import op

revision = "ae008ace0008"
down_revision = "ae005ace0005"
branch_labels = depends_on = None


def upgrade():
    op.create_table(
        "arm_a_comparisons",
        sa.Column("digest", sa.String(64), primary_key=True),
        sa.Column("cohort", sa.String(64), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("subject", sa.String(80), nullable=False),
        sa.Column(
            "mandate",
            sa.String(64),
            sa.ForeignKey("arm_a_approvals.digest"),
            nullable=False,
        ),
        sa.Column("observed_ms", sa.BigInteger, nullable=False),
        sa.Column("record", sa.JSON(), nullable=False),
        sa.UniqueConstraint("cohort", "kind", "subject"),
    )
    op.execute(
        "CREATE UNIQUE INDEX arm_a_one_plan ON arm_a_comparisons(mandate) WHERE kind='plan'"
    )
    op.execute(
        "CREATE TRIGGER prevent_change BEFORE UPDATE OR DELETE ON arm_a_comparisons FOR EACH ROW EXECUTE FUNCTION arm_a_immutable()"
    )


def downgrade():
    op.drop_table("arm_a_comparisons")
