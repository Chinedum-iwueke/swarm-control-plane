import json
import os
import sqlite3
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import disc010_cycle as worker

sys.path.pop(0)


def test_admission_requires_fresh_unblocked_headroom():
    stamp = "1970-01-01T00:00:00Z"
    drain = {
        "synchronized_at": stamp,
        "new_native_jobs_blocked": False,
        "new_control_plane_leases_blocked": False,
    }
    capacity = {
        "updated_at": stamp,
        "memory": {"available_gb": 11},
        "admission": {"mode": "active", "paused": False},
        "worker_slots": {"target": 4, "running": 1, "external_locked": 1, "paused": 1},
    }
    assert worker.admitted(capacity, drain, 119)
    assert not worker.admitted(dict(capacity, queue_counts={"PENDING": 1}), drain, 1)
    assert not worker.admitted(capacity, drain, 120)
    assert not worker.admitted(capacity, drain, -1)
    assert not worker.admitted(capacity, dict(drain, new_native_jobs_blocked=True), 1)
    assert not worker.admitted(dict(capacity, memory={"available_gb": 10}), drain, 1)
    capacity["worker_slots"]["running"] += 1
    assert not worker.admitted(capacity, drain, 1)


def test_daily_reservations_allow_resume_and_reset(tmp_path):
    for key in "abcd":
        assert worker.reserve(tmp_path, key, 10)
    assert worker.reserve(tmp_path, "a", 11)
    assert not worker.reserve(tmp_path, "e", 11)
    assert worker.reserve(tmp_path, "e", 86400)


def test_date_bound_commissioning_only_charges_named_slate(tmp_path, monkeypatch):
    parents = [k * 64 for k in "abcd"]
    original = list("1234")
    for k in original:
        assert worker.reserve(tmp_path, k, 100)
    enqueue(tmp_path, "e" * 64, "needs_independent_review", 1)
    target = enqueue(tmp_path, parents[0], "inconsistent_incremental_forecast", 2)
    assert worker.allocate(tmp_path, 100, None)[1] == "daily_limit"
    monkeypatch.setenv("SWARM_DISC010_EXTRA_DAY", "1970-01-01")
    monkeypatch.setenv("SWARM_DISC010_EXTRA_PARENTS", ",".join(parents))
    assert worker.allocate(tmp_path, 100, None)[0] == target
    assert not worker.reserve(tmp_path, "e" * 64, 100)
    for k in parents:
        assert worker.reserve(tmp_path, k, 100)
        assert worker.reserve(tmp_path, k, 100)
    assert worker.daily(tmp_path, 100)[1] == original + parents
    assert not worker.commissioning(86400)
    assert not worker.reserve(tmp_path, "f" * 64, 100)


def test_pending_screens_never_hide_backtests(tmp_path):
    path = tmp_path / "queue.sqlite"
    assert worker.pending_screens(path) is None
    assert not path.exists()
    db = sqlite3.connect(path)
    db.execute("CREATE TABLE queues(queue_name,status,item_type)")
    for kind, expected in (
        ("disc010_signal_screen", 1),
        ("disc010_signal_screen", 2),
        ("governed_alpha_assignment", None),
    ):
        db.execute(
            "INSERT INTO queues VALUES ('approved_backtests','PENDING',?)", (kind,)
        )
        db.commit()
        assert worker.pending_screens(path) == expected
    db.close()


def test_peer_admission_needs_agreement_and_capacity_for_next_screen():
    stamp = "1970-01-01T00:00:00Z"
    drain = {
        "synchronized_at": stamp,
        "new_native_jobs_blocked": False,
        "new_control_plane_leases_blocked": False,
    }
    capacity = {
        "updated_at": stamp,
        "memory": {"available_gb": 15},
        "admission": {"mode": "active", "paused": False},
        "queue_counts": {"PENDING": 2},
        "worker_slots": {"target": 16, "running": 6, "external_locked": 0, "paused": 0},
    }
    assert worker.admitted(capacity, drain, 1, screens=2)
    for screens in (None, 0, 1):
        assert not worker.admitted(capacity, drain, 1, screens=screens)
    capacity["worker_slots"]["running"] = 10
    assert not worker.admitted(capacity, drain, 1, screens=2)


def test_release_preflight_preserves_pins_before_charge(tmp_path, monkeypatch):
    monkeypatch.setenv("SWARM_DISC010_SCIENCE", "v1")
    monkeypatch.setattr(worker, "QUEUE", tmp_path)
    monkeypatch.setattr(worker, "available", lambda: True)
    monkeypatch.setattr(
        worker,
        "sha",
        lambda path: (
            worker.science.NATIVE_SHA
            if worker.SCIENCE_BT in path.parents
            else worker.LEGACY_SHA
        ),
    )
    assert worker.release(None) == (worker.SCIENCE_BT, True)
    path = tmp_path / "reasoning" / "a.json"
    worker.atomic_json(path, {"diagnostic_hash": worker.LEGACY_SHA})
    assert worker.release(path) == (worker.BT, False)
    worker.atomic_json(path, {"diagnostic_hash": "bad"})
    with pytest.raises(ValueError, match="Unrecognized native pin"):
        worker.cycle()
    assert not (tmp_path / "daily").exists()


def test_cycle_deferral_and_failure_cooldown(tmp_path, monkeypatch):
    monkeypatch.setattr(worker, "QUEUE", tmp_path)
    assert worker.cycle() == "idle"
    ticket = tmp_path / "reasoning" / "test.json"
    ticket.parent.mkdir()
    ticket.touch()
    monkeypatch.setattr(worker, "available", lambda: False)
    assert worker.cycle() == "await_admission"
    assert not (tmp_path / "daily").exists()
    monkeypatch.setattr(worker, "available", lambda: True)

    def failed(*args, **kwargs):
        assert kwargs["ticket"] == ticket
        assert kwargs["admission"]()
        return "planner_failed"

    monkeypatch.setattr(worker, "tick", failed)
    assert worker.cycle() == "planner_failed"
    assert worker.cycle() == "provider_cooldown"


def enqueue(queue, key, status, stamp):
    source = queue / "assessments" / (key + ".json")
    ticket = queue / "reasoning" / source.name
    worker.atomic_json(source, {"trials": [{"status": status}]})
    worker.atomic_json(ticket, {"parent": key, "assessment_hash": worker.sha(source)})
    os.utime(ticket, (stamp, stamp))
    return ticket


def test_bounded_allocation_age_and_recovery(tmp_path):
    old = enqueue(tmp_path, "a", "inconsistent_incremental_forecast", 1)
    new = enqueue(tmp_path, "b", "needs_independent_review", 2)
    assert worker.allocate(tmp_path, 3, True) == (None, "assess")
    assert worker.allocate(tmp_path, 3, False) == (new, "decision_value")
    assert worker.allocate(tmp_path, 86401, True) == (old, "age_reserve")
    for key in "xyz":
        assert worker.reserve(tmp_path, key, 3)
    assert worker.allocate(tmp_path, 3, False) == (old, "age_reserve")
    assert worker.reserve(tmp_path, "b", 3)
    assert worker.allocate(tmp_path, 3, False) == (new, "resume")
    new.unlink()
    assert worker.allocate(tmp_path, 3, False) == (None, "daily_limit")
    assert worker.allocate(tmp_path, 3, True) == (None, "assess")
    for key in "efg":
        enqueue(tmp_path, key, "needs_independent_review", 1)
    assert worker.allocate(tmp_path, 3, True) == (None, "daily_limit")
    worker.atomic_json(tmp_path / "sessions" / old.name, {"status": "calling"})
    assert worker.allocate(tmp_path, 3, True) == (old, "resume")


def test_matched_nulls_and_fifo(tmp_path):
    # Identical acquisition times/call allowances, single trial per family.
    # Outcome is a synthetic label unavailable to rank(), not a financial return.
    for status in ("await_support", "reproduction_mismatch"):
        ticket = enqueue(tmp_path, "a", status, 1)
        assert worker.allocate(tmp_path, 2, False) == (ticket, "native_only")
        ticket.unlink()
    for key, status in zip(
        "abcd",
        [
            "inconsistent_incremental_forecast",
            "needs_independent_episode_replication",
            "needs_independent_review",
            "needs_independent_review",
        ],
    ):
        enqueue(tmp_path, key, status, 1)
    assert worker.allocate(tmp_path, 3, True)[0].stem == "c"
    trace = json.loads((tmp_path / "allocation.json").read_text())
    assert trace["fifo"] == "a"
    assert len(trace["slate"]) == worker.SLATE
    rows = trace["slate"]
    ranked = [worker.rank(rows, 0)[0]]
    ranked.append(worker.rank([r for r in rows if r not in ranked], 1)[0])
    for labels, expected in [
        ({"c", "d"}, (2, 0)),
        ({"a", "b"}, (0, 2)),
        (set(), (0, 0)),
    ]:
        assert (
            tuple(
                sum(r["parent"] in labels for r in selection)
                for selection in (ranked, rows[:2])
            )
            == expected
        )


def test_cycle_reentry_and_resume_no_double_reservation(tmp_path, monkeypatch):
    monkeypatch.setenv("SWARM_DISC010_ALLOCATION", "decision-v1")
    monkeypatch.setattr(worker, "QUEUE", tmp_path)
    monkeypatch.setattr(worker, "available", lambda: True)
    ticket = enqueue(tmp_path, "a", "needs_independent_review", 1)

    def paused(*args, **kwargs):
        assert kwargs["ticket"] == ticket
        assert worker.cycle() == "busy"
        return "paused"

    monkeypatch.setattr(worker, "tick", paused)
    assert worker.cycle() == worker.cycle() == "paused"
    assert worker.daily(tmp_path, worker.time.time())[1] == ["a"]
    (trace,) = (tmp_path / "allocations").glob("*.json")
    assert json.loads(trace.read_text())["selected"] == "a"


def test_expired_without_admission_preserves_paid_work(tmp_path, monkeypatch):
    monkeypatch.setattr(worker, "QUEUE", tmp_path)
    monkeypatch.setattr(worker, "available", lambda: False)
    ticket = enqueue(tmp_path, "b" * 64, "needs_independent_review", 1)
    binding = json.loads(ticket.read_text()) | {"diagnostic_hash": "d" * 64}
    worker.atomic_json(ticket, binding)
    path = tmp_path / "sessions" / ticket.name
    state = {
        "clock": "active-v1",
        "binding": binding,
        "started_at": 1,
        "deadline": 2401,
        "active_seconds": 51,
        "calls": 1,
        "status": "chosen",
        "choice": {"action": "0:reverse_pair"},
    }
    worker.atomic_json(path, state)
    monkeypatch.setattr(worker.time, "time", lambda: 2400)
    assert worker.cycle() == "await_admission"
    monkeypatch.setattr(worker.time, "time", lambda: 2500)
    assert worker.cycle() == "expired"
    saved = json.loads(path.read_text())
    assert saved["choice"] == state["choice"] and saved["calls"] == 1
    assert saved["wait_seconds"] == 2349 and saved["expiry_reason"] == "wall_limit"
    assert worker.cycle() == "idle"
    assert not (tmp_path / "daily").exists()


def test_asd003_common_diagnostic_replay():
    # Bible ASD-003-20261224: both volatility groups and 1/3/7-day deletion
    # in bp. Never expose outcomes to rank(). Acquisition order proxies FIFO.
    trials = [
        (
            "39712d89",
            "needs_independent_episode_replication",
            [0.3752, 1.2459, 0.7128, -0.4025, 1.4116],
        ),
        (
            "7c946dc9",
            "inconsistent_incremental_forecast",
            [2.1538, 2.2789, 1.3477, 1.3206, 1.3753],
        ),
        (
            "91475cf9",
            "needs_independent_review",
            [2.4027, 3.8615, 2.5611, 2.5782, 2.5876],
        ),
        (
            "938bce03",
            "needs_independent_episode_replication",
            [5.8736, -0.2977, -0.5279, -0.513, -0.4968],
        ),
    ]
    rows = [
        {"parent": k, "age_seconds": 1200 - 300 * i, "value": worker.VALUE[status]}
        for i, (k, status, _) in enumerate(trials)
    ]
    fifo = [row["parent"] for row in rows]
    ranked = []
    for i in range(4):
        pick, _ = worker.rank(rows, i)
        ranked.append(pick["parent"])
        rows.remove(pick)
    robust = {k for k, _, values in trials if min(values) >= 0.1}
    assert ranked[0] in robust and fifo[0] not in robust
    assert (
        len(robust.intersection(ranked[:2])) == len(robust.intersection(fifo[:2])) == 1
    )
    assert set(ranked) == set(fifo)


def test_replayed_ticket_next_day_not_recharged(tmp_path, monkeypatch):
    monkeypatch.setenv("SWARM_DISC010_ALLOCATION", "decision-v1")
    monkeypatch.setattr(worker, "QUEUE", tmp_path)
    monkeypatch.setattr(worker, "available", lambda: True)
    ticket = enqueue(tmp_path, "a", "needs_independent_review", 1)
    worker.atomic_json(tmp_path / "sessions" / ticket.name, {"status": "calling"})
    monkeypatch.setattr(
        worker, "tick", lambda *args, **kwargs: "interrupted_reservation"
    )
    assert worker.cycle() == "interrupted_reservation"
    assert not (tmp_path / "daily").exists()
    assert json.loads((tmp_path / "queue-health.json").read_text())["reasoning"] == 1
