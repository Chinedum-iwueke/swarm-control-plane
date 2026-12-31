"""Add the isolated One-Step standby slot without changing existing accounts."""

import sqlalchemy as sa
from alembic import op

revision = "ae006ace0006"
down_revision = "a506dc010002"
branch_labels = depends_on = None


def resize(limit):
    table = "arm_a_standby"
    old = [
        c
        for c in sa.inspect(op.get_bind()).get_check_constraints(table)
        if "slot" in c["sqltext"]
    ]
    if len(old) != 1:
        raise RuntimeError("Unexpected standby checks")
    extra = tuple(
        sa.CheckConstraint(c["sqltext"])
        for c in sa.inspect(op.get_bind()).get_check_constraints(table)
        if not c["name"] and "slot" not in c["sqltext"]
    )
    with op.batch_alter_table(table, table_args=extra) as batch:
        if old[0]["name"]:
            batch.drop_constraint(old[0]["name"], type_="check")
        batch.create_check_constraint(
            "arm_a_standby_slot_check", f"slot BETWEEN 1 AND {limit}"
        )


def upgrade():
    resize(6)


def downgrade():
    resize(5)
