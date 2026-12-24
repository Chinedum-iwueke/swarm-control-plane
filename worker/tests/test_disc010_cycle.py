import sys
from pathlib import Path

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
