from datetime import datetime, timezone
from types import SimpleNamespace as Obj
from app.services.arm_a_resilience import allowance, continuity, heartbeat
from app.api.routes.arm_a_pilot import store


def test_lapse_reboot_exhaustion(tmp_path, monkeypatch):
    monkeypatch.setenv("ARM_A_PILOT_STORE", str(tmp_path / "pilot"))
    healthy = dict(
        watchdog=True, journal=True, capacity=True, pending=0, halt="", fault=""
    )
    with store() as con:
        heartbeat(con, "a", 1000, healthy)
        heartbeat(con, "a", 7000, dict(healthy, pending=4))
        heartbeat(con, "a", 6000, healthy)
    with store() as con:
        assert continuity(con, "a", 8000)["unavailable_ms"] == 3000
        heartbeat(con, "a", 9000, healthy)
        assert continuity(con, "a", 9000)["unavailable_ms"] == 4000
        assert continuity(con, "a", 9000)["peak_pending"] == 4
        assert continuity(con, "b", 9000) is None
    m = Obj(
        terms=Obj(
            start=datetime.fromtimestamp(0, timezone.utc),
            end=datetime.fromtimestamp(120, timezone.utc),
            experiment=Obj(paced=True, challenge=Obj(seats=["blind", "bull", "bear"])),
            max_calls=100,
            max_cost_usd_cents=750,
        )
    )
    assert allowance(m, 0, 10, 50)["flat_allowed"]
    assert allowance(m, 5, 10, 50)["next_flat_ms"] == 60000
    assert allowance(m, 5, 60000, 50)["flat_allowed"]
    assert not allowance(m, 15, 100000, 50)["review_allowed"]
    assert not allowance(m, 0, 120000, 50)["flat_allowed"]
