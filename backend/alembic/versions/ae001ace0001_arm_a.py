"""Founder-only standby roster and append-only paper mandates."""

import sqlalchemy as sa

from alembic import op

revision = "ae001ace0001"
down_revision = "a3d5e8b16f04"
branch_labels = depends_on = None


def upgrade():
    op.create_table(
        "arm_a_standby",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("slot", sa.Integer(), nullable=False, unique=True),
        sa.Column("identity", sa.String(40), nullable=False, unique=True),
        sa.Column("virtual_usdt_cents", sa.BigInteger(), nullable=False),
        *(
            sa.Column(name, sa.Uuid(), nullable=False, unique=True)
            for name in ("session_id", "context_id", "journal_id")
        ),
        sa.CheckConstraint("slot BETWEEN 1 AND 5"),
        sa.CheckConstraint("virtual_usdt_cents > 0"),
    )
    op.create_table(
        "arm_a_approvals",
        sa.Column("digest", sa.String(64), primary_key=True),
        sa.Column(
            "agent_id", sa.Uuid(), sa.ForeignKey("arm_a_standby.id"), nullable=False
        ),
        sa.Column("parent", sa.String(64), nullable=False),
        sa.Column("contract", sa.JSON(), nullable=False),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("agent_id", "parent"),
    )
    if op.get_bind().dialect.name == "postgresql":
        op.execute("""CREATE FUNCTION arm_a_immutable() RETURNS trigger LANGUAGE plpgsql AS $$
            BEGIN RAISE EXCEPTION 'Arm A records are immutable'; END; $$""")
        for table in ("arm_a_standby", "arm_a_approvals"):
            op.execute(
                f"CREATE TRIGGER prevent_change BEFORE UPDATE OR DELETE ON {table} FOR EACH ROW EXECUTE FUNCTION arm_a_immutable()"
            )


def downgrade():
    op.drop_table("arm_a_approvals")
    op.drop_table("arm_a_standby")
    if op.get_bind().dialect.name == "postgresql":
        op.execute("DROP FUNCTION arm_a_immutable()")
