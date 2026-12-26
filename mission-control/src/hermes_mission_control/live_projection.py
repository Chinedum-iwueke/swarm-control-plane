"""Map private replay hints to canonical read slices. Never render a hint."""

from __future__ import annotations

import copy
from uuid import uuid4

from .freshness import age_provenance

# Mutable clocks need reconciliation even in the absence of events.
CLOCKS = {
    "health",
    "tasks",
    "agents",
    "fleet_health",
    "research_utilization",
    "execution_telemetry",
    "observability",
    "alpha_discovery",
    "backtest_activity",
}
ROUTES = {
    "task_events": "tasks agents artifacts operations backtest_activity alpha_campaigns",
    "task_graph_events": "tasks missions",
    "operation_events": "operations",
    "approval_events": "approvals approval_center tasks authority",
    "control_events": "control_scopes",
    "alpha_campaign_events": "alpha_campaigns backtest_activity",
    "alpha_discovery_events": "alpha_discovery alpha_campaigns",
    "founder_conversation_events": "proposals tasks",
    "founder_conversation_messages": "proposals",
    "research_daily_cycle_events": "research_cycles research_programs",
    "mission_events": "missions tasks",
    "fleet_incident_events": "fleet_health",
    "execution_telemetry_replays": "execution_telemetry",
    "arm_a_risk_events": "execution_telemetry",
    "arm_a_decision_events": "execution_telemetry",
    "alert_routing_events": "observability",
    "quantitative_producer_receipts": "signal_surveillance",
    "laboratory_publication_events": "backtest_activity evidence_dossiers",
    "operational_note_events": "operational_notes",
    "codex_auth_recovery_events": "codex_auth_recoveries",
    "workload_identity_events": "workload_identities",
    "agent_grant_events": "agent_capability_grants agent_charters",
    "surveillance_routing_events": "surveillance_candidates surveillance_digests",
    "scientific_adjudication_events": "scientific_review_queue scientific_assurance",
    "institutional_lifecycle_events": "institutional_lifecycles lifecycle_consequences",
    "canonical_evidence_audit_events": "derived_state",
    "evidence_lifecycle_events": "derived_state evidence_lifecycle_states evidence_dossiers",
    "provider_capacity_events": "observability agents",
    "autonomous_research_session_events": "research_cycles",
    "statistical_search_events": "alpha_discovery",
    "discovery_map_events": "alpha_discovery",
    "discovery_portfolio_events": "alpha_discovery",
    "evaluation_route_events": "scientific_assurance",
    "lake_operation_events": "research_dataset_builds",
    "prompt_policy_events": "authority",
}


def row_delta(old, new):
    """Send a single revision of edits only when identity and ordering are exact."""
    if not isinstance(old, list) or not isinstance(new, list) or len(new) < 4:
        return None

    def index(rows):
        if any(
            not isinstance(row, dict)
            or type(row.get("id")) not in (int, str)
            or (isinstance(row.get("id"), int) and abs(row["id"]) > 2**53 - 1)
            for row in rows
        ):
            return {}
        return {row["id"]: row for row in rows}

    previous, current = index(old), index(new)
    if len(previous) != len(old) or len(current) != len(new):
        return None
    updates = [row for key, row in current.items() if row != previous.get(key)]
    if len(updates) * 2 >= len(new):
        return None
    # The complete order also encodes deletions and page-boundary changes.
    return {"order": list(current), "updates": updates}


class Projection:
    def __init__(self):
        self.epoch = uuid4().hex
        self.revision = 0
        self.changed = {}
        self.edits = {}
        self.cursor = None
        self.full_at = self.clocks_at = 0.0

    def record(self, old, new, keys, now):
        if keys is None:
            self.full_at = now
        if keys is None or CLOCKS <= keys:
            self.clocks_at = now
        self.revision += 1
        for key in new:
            if old is None or key not in old or new[key] != old[key]:
                prior = self.changed.get(key, 0)
                self.changed[key] = self.revision
                self.edits.pop(key, None)
                if old is not None:
                    delta = row_delta(old.get(key), new[key])
                    if delta:
                        self.edits[key] = (prior, delta)
        new["projection_version"] = f"{self.epoch}:{self.revision}"

    def read(self, snapshot, since):
        prefix, _, value = since.partition(":")
        version = int(value) if value.isascii() and value.isdecimal() else -1
        if prefix != self.epoch or not 0 < version <= self.revision:
            result = copy.deepcopy(snapshot)
        else:
            result = {}
            for key, data in snapshot.items():
                if (
                    key not in {"projection_version", "provenance"}
                    and self.changed.get(key, 0) <= version
                ):
                    continue
                edit = self.edits.get(key)
                if edit and version >= edit[0]:
                    result.setdefault("row_edits", {})[key] = copy.deepcopy(edit[1])
                else:
                    result[key] = copy.deepcopy(data)
            result["patch_base"] = since
        age_provenance(result.get("provenance"))
        return result
