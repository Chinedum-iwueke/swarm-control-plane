import json
from types import SimpleNamespace

import pytest
from app.api.routes import arm_a_pilot as pilot
from fastapi import HTTPException

DIGEST = "b" * 64


def cmd(action, rev):
    return pilot.Command(mandate=DIGEST, revision=rev, action=action)


@pytest.fixture
def configured(monkeypatch, tmp_path):
    monkeypatch.setenv("ARM_A_PILOT_STORE", str(tmp_path / "state.db"))
    monkeypatch.setattr(pilot, "millis", lambda: 100000)
    monkeypatch.setattr(pilot, "valid", lambda db, m: True)
    return SimpleNamespace(
        digest=lambda: DIGEST,
        terms=SimpleNamespace(
            max_quote_age_ms=5000, experiment=SimpleNamespace(competency_revision=None)
        ),
    )


def report(con, revision=0, **kw):
    health = {
        "watchdog": True,
        "journal": True,
        "quote_ms": 99991,
        "revision": revision,
    } | kw
    con.execute(
        "INSERT OR REPLACE INTO heartbeats VALUES(?,?,?)",
        (DIGEST, 100000, json.dumps(health)),
    )


def test_pause_resume_stop_and_late_retries(configured):
    with pilot.store() as con:
        assert pilot.state(con, DIGEST)["action"] == "pause"
        with pytest.raises(HTTPException):
            pilot.transition(con, cmd("start", 0), True)
        report(con)
        pilot.transition(con, cmd("start", 0), True)
    with pytest.raises(HTTPException):
        pilot.running(None, configured)
    with pilot.store() as con:
        report(con, 1)
    pilot.running(None, configured)
    with pilot.store() as con:
        pilot.transition(con, cmd("pause", 1), True)
        with pytest.raises(HTTPException):
            pilot.transition(con, cmd("start", 0), True)
        report(con, 2)
        pilot.transition(con, cmd("start", 2), True)
        pilot.transition(con, cmd("stop", 0), False)
    with pilot.store() as con:
        assert pilot.state(con, DIGEST)["action"] == "stop"
        assert pilot.state(con, "c" * 64)["action"] == "pause"
        for action in ("start", "pause"):
            with pytest.raises(HTTPException):
                pilot.transition(con, cmd(action, 4), True)


@pytest.mark.parametrize(
    "bad",
    [
        {"halt": "loss"},
        {"public_storage": {"ok": False}},
        {"watchdog": False},
        {"journal": False},
        {"competency_ok": False},
        {"specs_until": 100000},
    ],
)
def test_unhealthy_cannot_start(configured, bad):
    with pilot.store() as con:
        report(con, **bad)
        with pytest.raises(HTTPException):
            pilot.transition(con, cmd("start", 0), True)


def test_stale_health_and_expiry(configured, monkeypatch):
    with pilot.store() as con:
        report(con)
        with pytest.raises(HTTPException):
            pilot.transition(con, cmd("start", 0), False)
        pilot.transition(con, cmd("start", 0), True)
        report(con, 1, quote_ms=94000)
    with pytest.raises(HTTPException):
        pilot.running(None, configured)
    monkeypatch.setattr(pilot, "millis", lambda: 105000)
    with pilot.store() as con:
        assert not pilot.state(con, DIGEST)["online"]


def test_credentials_separated(tmp_path, monkeypatch):
    for role in ["CONTROL", "SUPERVISOR"]:
        file = tmp_path / role
        file.write_text(role * 6)
        monkeypatch.setenv("ARM_A_" + role + "_FILE", str(file))
    pilot.operator("CONTROL" * 6)
    pilot.worker("Bearer " + "SUPERVISOR" * 6)
    with pytest.raises(HTTPException):
        pilot.operator("SUPERVISOR" * 6)
    with pytest.raises(HTTPException):
        pilot.worker("Bearer " + "CONTROL" * 6)


def test_compressed_wake_rejects_malformed_and_oversized():
    import gzip

    for data in (
        b"bad",
        gzip.compress(b"{}"),
        gzip.compress(b"0" * (16 * 1024**2 + 1)),
    ):
        with pytest.raises(HTTPException, match="Invalid observation"):
            pilot.unpack(data)


@pytest.mark.parametrize("case", ["fresh", "pause", "stale"])
def test_discovery_permit_waits_for_fresh_heartbeat(configured, monkeypatch, case):
    configured.terms.listings = range(100)
    configured.terms.experiment.timing = True
    monkeypatch.setattr(pilot, "configured", lambda *args: configured)
    monkeypatch.setattr(pilot, "capacity", lambda db: True)
    with pilot.store() as con:
        report(con)
        pilot.transition(con, cmd("start", 0), True)
        report(con, 1, quote_ms=90000)

    def tick(delay):
        with pilot.store() as con:
            if case == "fresh":
                report(con, 1)
            elif case == "pause":
                pilot.transition(con, cmd("pause", 1), True)

    monkeypatch.setattr(pilot.time, "sleep", tick)
    if case == "fresh":
        assert pilot.permit(None, DIGEST)["allowed"]
    else:
        with pytest.raises(HTTPException):
            pilot.permit(None, DIGEST)
