"""Source provenance and fail-closed freshness for Mission Control projections."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

FactClass = Literal["canonical", "derived", "cached", "inferred", "unavailable"]
FreshnessState = Literal["current", "stale", "unknown", "unavailable", "partial"]


class SourceFreshness(BaseModel):
    """The truth boundary for one source contributing to a dashboard snapshot."""

    model_config = ConfigDict(extra="forbid")

    source_key: str
    source_identity: str
    fact_class: FactClass
    freshness: FreshnessState
    freshness_threshold_seconds: int = Field(gt=0)
    activity_timestamp: Optional[str] = None  # noqa: UP045
    expires_at: Optional[str] = None  # noqa: UP045
    source_timestamp: Optional[str] = None  # noqa: UP045 - Python 3.9 support.
    reason: Optional[str] = None  # noqa: UP045 - Python 3.9 support.


class SnapshotProvenance(BaseModel):
    """Versioned metadata shared by every aggregate Mission Control response."""

    model_config = ConfigDict(extra="forbid")

    schema_version: Literal["mission-control-provenance-v1"] = (
        "mission-control-provenance-v1"
    )
    generated_at: str
    source_identity: Literal["mission-control/dashboard"] = "mission-control/dashboard"
    fact_class: Literal["derived"] = "derived"
    freshness: FreshnessState
    freshness_threshold_seconds: int = Field(gt=0)
    reason: Optional[str] = None  # noqa: UP045 - Python 3.9 support.
    sources: dict[str, SourceFreshness]


class SourceRule(BaseModel):
    source_identity: str
    fact_class: Literal["canonical", "derived"] = "canonical"
    freshness_threshold_seconds: int
    timestamp_fields: tuple[str, ...] = ()


# These rules are intentionally conservative. A collection with no generated,
# observation, heartbeat, or update timestamp is not treated as fresh merely
# because a request happened to succeed.
SOURCE_RULES: dict[str, SourceRule] = {
    "health": SourceRule(
        source_identity="control-plane:/health",
        freshness_threshold_seconds=60,
        timestamp_fields=("timestamp", "generated_at"),
    ),
    "tasks": SourceRule(
        source_identity="control-plane:/v1/tasks",
        freshness_threshold_seconds=120,
        timestamp_fields=("updated_at", "last_execution_heartbeat_at"),
    ),
    "agents": SourceRule(
        source_identity="control-plane:/v1/agents",
        freshness_threshold_seconds=120,
        timestamp_fields=("last_heartbeat_at", "updated_at"),
    ),
    "fleet_health": SourceRule(
        source_identity="control-plane:/v1/fleet/health",
        freshness_threshold_seconds=180,
        timestamp_fields=("generated_at", "last_observed_at"),
    ),
    "observability": SourceRule(
        source_identity="control-plane:/v1/observability/overview",
        freshness_threshold_seconds=180,
        timestamp_fields=("generated_at", "evaluated_at", "updated_at"),
    ),
    "execution_telemetry": SourceRule(
        source_identity="control-plane:/v1/execution/overview",
        freshness_threshold_seconds=300,
        timestamp_fields=("generated_at", "observed_at"),
    ),
    "backtest_activity": SourceRule(
        source_identity="control-plane:/v1/research/alpha-campaigns/backtests/activity",
        freshness_threshold_seconds=300,
        timestamp_fields=("generated_at", "heartbeat_at", "updated_at"),
    ),
    "research_utilization": SourceRule(
        source_identity="control-plane:/v1/research/utilization/current",
        freshness_threshold_seconds=180,
        timestamp_fields=("generated_at", "observed_at"),
    ),
    "alpha_discovery": SourceRule(
        source_identity="control-plane:/v1/research/alpha-discovery/overview",
        freshness_threshold_seconds=300,
        timestamp_fields=("generated_at", "heartbeat_at", "updated_at"),
    ),
}


def build_snapshot_provenance(
    snapshot: dict[str, Any],
    *,
    now: datetime | None = None,
    tasks_observed_at: str | None = None,
) -> SnapshotProvenance:
    """Describe freshness without inventing timestamps or source confidence."""

    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)

    sources = {
        key: _source_freshness(key, rule, snapshot.get(key), now, tasks_observed_at)
        for key, rule in SOURCE_RULES.items()
    }
    states = {item.freshness for item in sources.values()}
    if "stale" in states:
        freshness: FreshnessState = "stale"
        reason = "one_or_more_required_sources_stale"
    elif "unavailable" in states or "unknown" in states:
        freshness = "partial"
        reason = "one_or_more_required_sources_not_freshness_verified"
    else:
        freshness = "current"
        reason = None

    return SnapshotProvenance(
        generated_at=now.isoformat(),
        freshness=freshness,
        freshness_threshold_seconds=45,
        reason=reason,
        sources=sources,
    )


def _source_freshness(
    key: str, rule: SourceRule, value: Any, now: datetime, tasks_observed_at: str | None
) -> SourceFreshness:
    if _is_unavailable(value):
        return SourceFreshness(
            source_key=key,
            source_identity=rule.source_identity,
            fact_class="unavailable",
            freshness="unavailable",
            freshness_threshold_seconds=rule.freshness_threshold_seconds,
            reason="source_unavailable",
        )

    source = SourceFreshness(
        source_key=key,
        source_identity=rule.source_identity,
        fact_class=rule.fact_class,
        freshness="unknown",
        freshness_threshold_seconds=rule.freshness_threshold_seconds,
    )
    deadlines = []

    def observe(stamp, seconds):
        parsed = _parse_timestamp(stamp) if isinstance(stamp, str) else None
        if parsed is None:
            source.reason = (
                "source_timestamp_missing"
                if stamp is None
                else "source_timestamp_invalid"
            )
        elif parsed > now:
            source.reason = "source_timestamp_in_future"
        else:
            deadlines.append(parsed + timedelta(seconds=seconds))

    if key == "tasks" and isinstance(value, list):
        rows = [row for row in value if isinstance(row, dict)]
        source.activity_timestamp = _latest_timestamp(rows, rule.timestamp_fields)
        observations = [row.get("execution_observation") or {} for row in rows]
        if tasks_observed_at is None and rows:
            # Agent history and older APIs include a per-row canonical observation.
            stamps = [
                obs.get("observed_at") for obs in observations if isinstance(obs, dict)
            ]
            if len(stamps) == len(rows) and all(
                isinstance(t, str) and _parse_timestamp(t) for t in stamps
            ):
                tasks_observed_at = min(stamps, key=_parse_timestamp)
        source.source_timestamp = tasks_observed_at
        observe(tasks_observed_at, rule.freshness_threshold_seconds)
        if len(rows) != len(value):
            source.reason = "invalid_task_record"
        for row, obs in zip(rows, observations):
            if not isinstance(obs, dict):
                source.reason = "invalid_task_observation"
                continue
            if row.get("status") in {"leased", "running", "executing", "in_progress"}:
                if obs:
                    observe(obs.get("observed_at"), 180)
                observe(
                    row.get(
                        "last_execution_heartbeat_at", obs.get("execution_heartbeat_at")
                    ),
                    180,
                )
                lease = _parse_timestamp(
                    str(row.get("lease_expires_at", obs.get("lease_expires_at")))
                )
                if lease is None:
                    source.reason = "missing_or_invalid_lease"
                else:
                    deadlines.append(lease)
        # Legacy time-only samples give an upper bound, never proof of a live read.
        if (
            tasks_observed_at is None
            and source.activity_timestamp
            and any("status" not in r for r in rows)
        ):
            observe(source.activity_timestamp, rule.freshness_threshold_seconds)
    elif key == "agents" and isinstance(value, list):
        # A recent registry edit is never a heartbeat. Disabled agents are historical.
        rows = [
            row
            for row in value
            if isinstance(row, dict) and row.get("is_enabled", True)
        ]
        source.source_timestamp = _latest_timestamp(rows, ("last_heartbeat_at",))
        observe(source.source_timestamp, rule.freshness_threshold_seconds)
        for row in rows:
            if row.get("status") in {
                "busy",
                "running",
                "executing",
                "idle",
                "degraded",
            }:
                observe(row.get("last_heartbeat_at"), rule.freshness_threshold_seconds)
    elif isinstance(value, dict):
        # Only the producer's declared top-level clock can date its projection.
        stamp = next((value[k] for k in rule.timestamp_fields if k in value), None)
        source.source_timestamp = stamp if isinstance(stamp, str) else None
        observe(stamp, rule.freshness_threshold_seconds)
        if key == "health" and value.get("status", "ok") != "ok":
            source.freshness = "unavailable"
            source.reason = "health_check_failed"
            return source
        samples = {
            "research_utilization": ("items", "observed_at"),
            "fleet_health": ("machines", "last_observed_at"),
            "execution_telemetry": ("venues", "observed_at"),
        }
        if key in samples:
            collection, field = samples[key]
            samples_present = value.get(collection)
            if samples_present == [] and key != "execution_telemetry":
                source.reason = "no_observations"
            for row in samples_present or []:
                observe(
                    row.get(field) if isinstance(row, dict) else None,
                    rule.freshness_threshold_seconds,
                )
    else:
        source.reason = "source_timestamp_missing"

    if deadlines:
        source.expires_at = min(deadlines).isoformat()
        if min(deadlines) <= now:
            source.freshness = "stale"
            source.reason = "source_timestamp_stale"
        elif not source.reason:
            source.freshness = "current"
    return source


def age_provenance(provenance, *, now=None):
    """Age a returned copy without refreshing its generation time or the shared cache."""
    if not provenance:
        return
    now = now or datetime.now(timezone.utc)
    generated = _parse_timestamp(provenance["generated_at"])
    for item in provenance["sources"].values():
        deadline = item.get("expires_at")
        if (
            item["freshness"] == "current"
            and deadline
            and _parse_timestamp(deadline) <= now
        ):
            item.update(freshness="stale", reason="source_timestamp_stale")
            provenance.update(
                freshness="stale", reason="one_or_more_required_sources_stale"
            )
    if generated is None or generated > now:
        provenance.update(freshness="unknown", reason="invalid_snapshot_time")
    elif (now - generated).total_seconds() >= provenance["freshness_threshold_seconds"]:
        provenance.update(freshness="stale", reason="snapshot_expired")


def _is_unavailable(value: Any) -> bool:
    return isinstance(value, dict) and bool(value.get("unavailable"))


def _latest_timestamp(value: Any, fields: tuple[str, ...]) -> str | None:
    stamps = [item.get(field) for item in value for field in fields]
    valid = [
        (_parse_timestamp(stamp), stamp) for stamp in stamps if isinstance(stamp, str)
    ]
    return max(((dt, stamp) for dt, stamp in valid if dt), default=(None, None))[1]


def _parse_timestamp(value: str) -> Optional[datetime]:  # noqa: UP045 - Python 3.9.
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo is not None else None
