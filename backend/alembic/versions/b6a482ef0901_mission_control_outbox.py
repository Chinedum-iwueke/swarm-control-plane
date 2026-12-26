"""Publish committed canonical event identities without buffering private payloads."""

import sqlalchemy as sa

from alembic import op

revision = "b6a482ef0901"
down_revision = "a3d5e8b16f04"
branch_labels = None
depends_on = None

# Frozen allowlist of append-only sources. No discovery from runtime input.
SOURCES = {
    "agent_grant_events": "grant_id",
    "alert_routing_events": "alert_id",
    "alpha_campaign_events": "campaign_id",
    "alpha_discovery_events": "mandate_id",
    "approval_events": "approval_id",
    "autonomous_research_session_events": "session_id",
    "canonical_evidence_audit_events": "object_id",
    "codex_auth_recovery_events": "recovery_id",
    "control_events": "id",
    "discovery_map_events": "map_id",
    "discovery_portfolio_events": "portfolio_id",
    "evaluation_route_events": "route_id",
    "evidence_lifecycle_events": "object_id",
    "execution_telemetry_replays": "id",
    "fleet_incident_events": "incident_id",
    "founder_conversation_events": "conversation_id",
    "founder_conversation_messages": "conversation_id",
    "institutional_lifecycle_events": "projection_id",
    "laboratory_publication_events": "publication_id",
    "lake_operation_events": "snapshot_id",
    "mission_events": "mission_id",
    "operation_events": "operation_id",
    "operational_note_events": "note_id",
    "prompt_policy_events": "bundle_id",
    "provider_capacity_events": "circuit_id",
    "quantitative_producer_receipts": "id",
    "research_daily_cycle_events": "cycle_id",
    "scientific_adjudication_events": "adjudication_id",
    "statistical_search_events": "campaign_id",
    "surveillance_routing_events": "publication_id",
    "task_events": "task_id",
    "task_graph_events": "graph_id",
    "workload_identity_events": "identity_id",
}
CLOCKS = {
    "discovery_map_events": "recorded_at",
    "lake_operation_events": "recorded_at",
    "quantitative_producer_receipts": "registered_at",
    "execution_telemetry_replays": "registered_at",
}


def upgrade():
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.create_table(
        "mission_control_outbox",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column(
            "schema_version",
            sa.SmallInteger(),
            server_default=sa.text("1"),
            nullable=False,
        ),
        sa.Column("source", sa.String(64), nullable=False),
        sa.Column("source_event_id", sa.String(64), nullable=False),
        sa.Column("entity_id", sa.String(64), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "enqueued_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("clock_timestamp()"),
            nullable=False,
        ),
        sa.Column("dispatched_at", sa.DateTime(timezone=True)),
        sa.UniqueConstraint("source", "source_event_id", name="uq_mc_outbox_event"),
    )
    op.create_index(
        "ix_mc_outbox_pending",
        "mission_control_outbox",
        ["id"],
        postgresql_where=sa.text("dispatched_at IS NULL"),
    )
    for table, entity in SOURCES.items():
        clock = CLOCKS.get(table, "created_at")
        # Emit fixed expressions per table. Never materialize NEW as JSON.
        # Identical NOTIFY calls coalesce within a transaction. The rows are durable.
        op.execute(f"""
            CREATE FUNCTION mc_publish_{table}() RETURNS trigger
            LANGUAGE plpgsql SET search_path FROM CURRENT AS $$
            BEGIN
                INSERT INTO mission_control_outbox
                    (source, source_event_id, entity_id, occurred_at)
                VALUES ('{table}', NEW.id::text, NEW.{entity}::text, NEW.{clock})
                ON CONFLICT (source, source_event_id) DO NOTHING;
                IF FOUND THEN
                    PERFORM pg_notify('mission_control_outbox_v1', '');
                END IF;
                RETURN NULL;
            END;
            $$""")
        op.execute(f"""
            CREATE TRIGGER mc_outbox_insert AFTER INSERT ON {table}
            FOR EACH ROW EXECUTE FUNCTION mc_publish_{table}()""")


def downgrade():
    op.execute("SET LOCAL lock_timeout = '5s'")
    for table in SOURCES:
        op.execute(f"DROP TRIGGER mc_outbox_insert ON {table}")
        op.execute(f"DROP FUNCTION mc_publish_{table}()")
    op.drop_table("mission_control_outbox")
