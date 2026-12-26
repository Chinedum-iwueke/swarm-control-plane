from datetime import datetime, timezone

from hermes_mission_control.freshness import build_snapshot_provenance

NOW = datetime(2026, 10, 22, 12, 0, tzinfo=timezone.utc)


def _snapshot(**overrides):
    snapshot = {
        "health": {"status": "ok"},
        "tasks": [{"updated_at": "2026-10-22T11:59:30Z"}],
        "agents": [{"last_heartbeat_at": "2026-10-22T11:59:30Z"}],
        "fleet_health": {"generated_at": "2026-10-22T11:59:30Z"},
        "observability": {"generated_at": "2026-10-22T11:59:30Z"},
        "execution_telemetry": {"generated_at": "2026-10-22T11:59:30Z"},
        "backtest_activity": {"generated_at": "2026-10-22T11:59:30Z"},
        "research_utilization": {"generated_at": "2026-10-22T11:59:30Z"},
        "alpha_discovery": {"generated_at": "2026-10-22T11:59:30Z"},
    }
    snapshot.update(overrides)
    return snapshot


def test_missing_source_time_fails_closed_to_unknown_and_partial_snapshot() -> None:
    provenance = build_snapshot_provenance(_snapshot(), now=NOW)

    assert provenance.sources["health"].freshness == "unknown"
    assert provenance.sources["health"].reason == "source_timestamp_missing"
    assert provenance.freshness == "partial"


def test_current_stale_future_and_unavailable_sources_are_classified() -> None:
    provenance = build_snapshot_provenance(
        _snapshot(
            health={"generated_at": "2026-10-22T11:59:30Z"},
            tasks=[{"updated_at": "2026-10-22T11:55:00Z"}],
            agents=[{"last_heartbeat_at": "2026-10-22T12:01:00Z"}],
            execution_telemetry={"unavailable": True},
        ),
        now=NOW,
    )

    assert provenance.sources["health"].freshness == "current"
    assert provenance.sources["tasks"].freshness == "stale"
    assert provenance.sources["agents"].freshness == "unknown"
    assert provenance.sources["agents"].reason == "source_timestamp_in_future"
    assert provenance.sources["execution_telemetry"].freshness == "unavailable"
    assert provenance.freshness == "stale"


def test_provenance_has_stable_schema_and_explicit_source_identities() -> None:
    provenance = build_snapshot_provenance(
        _snapshot(health={"generated_at": "2026-10-22T11:59:30Z"}), now=NOW
    )

    assert provenance.schema_version == "mission-control-provenance-v1"
    assert provenance.source_identity == "mission-control/dashboard"
    assert provenance.sources["backtest_activity"].source_identity.endswith(
        "/backtests/activity"
    )
    assert provenance.sources["execution_telemetry"].freshness_threshold_seconds == 300


def test_idle_and_empty_task_pages_and_real_health_clock():
    for tasks in ([], [{"status": "succeeded", "updated_at": "2020-01-01T00:00:00Z"}]):
        snapshot = _snapshot(
            health={"status": "ok", "timestamp": NOW.isoformat()}, tasks=tasks
        )
        result = build_snapshot_provenance(
            snapshot, tasks_observed_at=NOW.isoformat(), now=NOW
        )
        assert result.freshness == "current"
        assert result.sources["tasks"].source_timestamp == NOW.isoformat()
        if tasks:
            assert result.sources["tasks"].activity_timestamp == tasks[0]["updated_at"]
    assert (
        build_snapshot_provenance(_snapshot(tasks=[]), now=NOW)
        .sources["tasks"]
        .freshness
        == "unknown"
    )


def test_recent_read_cannot_hide_silent_work_or_expired_lease():
    active = {
        "status": "running",
        "last_execution_heartbeat_at": NOW.isoformat(),
        "lease_expires_at": "2026-10-22T12:01:00Z",
    }
    for patch, expected in [
        ({"last_execution_heartbeat_at": "2026-10-22T11:00:00Z"}, "stale"),
        ({"last_execution_heartbeat_at": None}, "unknown"),
        ({"lease_expires_at": NOW.isoformat()}, "stale"),
        ({"last_execution_heartbeat_at": "2026-10-22T13:00:00Z"}, "unknown"),
    ]:
        result = build_snapshot_provenance(
            _snapshot(tasks=[active, {**active, **patch}]),
            now=NOW,
            tasks_observed_at=NOW.isoformat(),
        )
        assert result.sources["tasks"].freshness == expected


def test_nested_clocks_cannot_mask_stale_producers_and_cache_expires():
    from datetime import timedelta

    from hermes_mission_control.freshness import age_provenance

    old = "2020-01-01T00:00:00Z"
    snap = _snapshot(
        observability={"generated_at": old, "rows": [{"updated_at": NOW.isoformat()}]},
        research_utilization={
            "generated_at": NOW.isoformat(),
            "items": [{"observed_at": old}, {"observed_at": NOW.isoformat()}],
        },
    )
    result = build_snapshot_provenance(snap, now=NOW)
    assert result.sources["observability"].freshness == "stale"
    assert result.sources["research_utilization"].freshness == "stale"
    data = build_snapshot_provenance(
        _snapshot(health={"timestamp": NOW.isoformat()}),
        now=NOW,
        tasks_observed_at=NOW.isoformat(),
    ).model_dump()
    assert data["freshness"] == "current"
    age_provenance(data, now=NOW + timedelta(seconds=46))
    assert data["freshness"] == "stale"
    assert data["generated_at"] == NOW.isoformat()


def test_registry_update_and_newer_worker_do_not_hide_old_heartbeat():
    fresh = {"last_heartbeat_at": NOW.isoformat(), "status": "idle"}
    old = {
        "last_heartbeat_at": "2020-01-01T00:00:00Z",
        "updated_at": NOW.isoformat(),
        "status": "busy",
    }

    def agents(*rows):
        return build_snapshot_provenance(_snapshot(agents=list(rows)), now=NOW).sources[
            "agents"
        ]

    assert agents(old, fresh).freshness == "stale"
    assert agents({**old, "is_enabled": False}, fresh).freshness == "current"
    assert agents({**old, "last_heartbeat_at": None}, fresh).freshness == "unknown"


def test_cached_source_expires_before_snapshot_and_invalid_clock_is_unknown():
    from datetime import timedelta

    from hermes_mission_control.freshness import age_provenance

    snap = _snapshot(
        health={"timestamp": "not-a-time", "generated_at": NOW.isoformat()}
    )
    assert (
        build_snapshot_provenance(snap, now=NOW).sources["health"].reason
        == "source_timestamp_invalid"
    )
    snap["health"] = {"timestamp": "2026-10-22T11:59:01Z"}
    data = build_snapshot_provenance(
        snap, now=NOW, tasks_observed_at=NOW.isoformat()
    ).model_dump()
    assert data["freshness"] == "current"
    age_provenance(data, now=NOW + timedelta(seconds=2))
    assert data["sources"]["health"]["freshness"] == "stale"
    assert data["freshness"] == "stale"
