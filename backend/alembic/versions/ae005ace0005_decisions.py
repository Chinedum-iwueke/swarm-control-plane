"""VM2 decision journal. Writes require the MC-LIVE transactional outbox."""

import sqlalchemy as sa

from alembic import op

revision = "ae005ace0005"
down_revision = "ae004ace0004"
branch_labels = depends_on = None


def upgrade():
    op.create_table(
        "arm_a_decision_events",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "agent_id", sa.Uuid(), sa.ForeignKey("arm_a_standby.id"), nullable=False
        ),
        sa.Column("sequence", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("source_id", sa.String(64), nullable=False),
        sa.Column("request_digest", sa.String(64), nullable=False),
        sa.UniqueConstraint("agent_id", "kind", "source_id"),
        sa.Column(
            "committed_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("clock_timestamp()"),
        ),
        sa.Column("record", sa.JSON(), nullable=False),
        sa.UniqueConstraint("agent_id", "sequence"),
    )
    op.execute(
        "CREATE TRIGGER prevent_change BEFORE UPDATE OR DELETE ON arm_a_decision_events FOR EACH ROW EXECUTE FUNCTION arm_a_immutable()"
    )
    op.execute("""CREATE FUNCTION arm_a_decision_publish() RETURNS trigger LANGUAGE plpgsql SET search_path FROM CURRENT AS $$
        BEGIN
          INSERT INTO mission_control_outbox(source,source_event_id,entity_id,occurred_at)
            VALUES ('arm_a_decision_events',NEW.id::text,NEW.agent_id::text,NEW.committed_at);
          PERFORM pg_notify('mission_control_outbox_v1','');
          RETURN NULL;
        END; $$""")
    op.execute(
        "CREATE TRIGGER arm_a_decision_outbox AFTER INSERT ON arm_a_decision_events FOR EACH ROW EXECUTE FUNCTION arm_a_decision_publish()"
    )


def downgrade():
    op.drop_table("arm_a_decision_events")
    op.execute("DROP FUNCTION arm_a_decision_publish()")
