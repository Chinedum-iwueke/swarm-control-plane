"""Separate descriptive follow-up observations from registered backtest results."""
from alembic import op
import sqlalchemy as sa

revision = "a506dc010001"
down_revision = "d73eab670007"
branch_labels = depends_on = None


def upgrade():
    op.create_table(
        "statistical_observations",
        sa.Column("pin", sa.String(64), primary_key=True),
        sa.Column("packet", sa.JSON, nullable=False),
        sa.Column("expires", sa.BigInteger, nullable=False),
        sa.Column("reviewer", sa.String(150), nullable=False),
        sa.Column("verdict", sa.String(20)),
        sa.Column("decision", sa.JSON),
        sa.Column("revocation", sa.JSON),
    )
    op.create_index("ix_statistical_observation_scope", "statistical_observations",
                    ["verdict", "expires"])


def downgrade():
    op.drop_table("statistical_observations")
