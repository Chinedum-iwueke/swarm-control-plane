"""Founder authority, proposal and independent policy review history."""

import sqlalchemy as sa
from alembic import op

revision = "ae009ace0009"
down_revision = "ae008ace0008"
branch_labels = depends_on = None


def upgrade():
    op.create_table(
        "arm_risk_policies",
        sa.Column("digest", sa.String(64), primary_key=True),
        sa.Column("stream", sa.String(64), nullable=False),
        sa.Column("sequence", sa.Integer, nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("parent", sa.String(64), nullable=False),
        sa.Column("observed_ms", sa.BigInteger, nullable=False),
        sa.Column("record", sa.JSON, nullable=False),
        sa.Column("signature", sa.String(128), nullable=False),
        sa.UniqueConstraint("stream", "sequence"),
    )
    op.execute(
        "CREATE TRIGGER prevent_change BEFORE UPDATE OR DELETE ON arm_risk_policies FOR EACH ROW EXECUTE FUNCTION arm_a_immutable()"
    )


def downgrade():
    op.drop_table("arm_risk_policies")
