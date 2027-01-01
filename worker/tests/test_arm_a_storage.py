import json
import sqlite3
from contextlib import closing
from types import SimpleNamespace as NS

import pytest

pytest.importorskip("bt.institutional.arm_a_archive")

import arm_a_reflect as observer
import arm_a_storage as store
import arm_a_supervisor as runner
from bt.institutional.arm_a import Coverage, coverage_receipt
from bt.institutional.arm_a_archive import DAY, clock
from bt.institutional.receipt import digest

NAME = "bybit:linear:ETHUSDT"
SECRET = b"k" * 32
COMMIT = "a" * 40


def sample(stamp):
    c = Coverage(lambda: stamp)
    c.health["linear"] = "ok"
    c.last_scan["linear"] = stamp
    c.rows[NAME] = {
        "listing_id": NAME,
        "status": "Trading",
        "revision": "d" * 64,
        "product": "linear_usdt_perpetual",
        "category": "linear",
        "stream": "subscribed",
        "event": None,
        "quote": {"exchange_time": stamp, "view": {"bid": "101", "ask": "102"}},
    }
    return coverage_receipt(c, COMMIT, SECRET)


@pytest.fixture
def storage(monkeypatch, tmp_path):
    key = tmp_path / "key"
    key.write_bytes(SECRET)
    monkeypatch.setenv("ARM_A_DATA_ROOT", str(tmp_path / "public"))
    monkeypatch.setenv("ARM_A_BULLETPROOF_COMMIT", COMMIT)
    monkeypatch.setenv("ARM_A_SIGNING_KEY_FILE", str(key))
    monkeypatch.setattr(runner, "ARCHIVE", tmp_path)
    monkeypatch.setattr(store, "_last_gc", 0)
    return store.archive()


def test_registered_pins_only_public_data(storage, tmp_path):
    packet = sample(clock())
    store.observe(packet)
    ref = runner.remember(packet)
    assert store.status()["ok"]
    assert runner.archived_frame(ref) == packet
    private = {"receipt": {"receipt_digest": "a" * 64, "milestone": "ARM-A-003"}}
    path = tmp_path / (runner.remember(private) + ".json")
    assert json.loads(path.read_bytes()) == private
    with closing(storage.connect()) as db:
        assert db.execute("SELECT ref,pin FROM raw").fetchall() == [(ref, 1)]
    with pytest.raises(ValueError):
        runner.archived_frame("../secret")
    storage.limit = 1
    assert not store.status()["ok"]
    with pytest.raises(OSError):
        store.observe(sample(clock()))
    assert runner.archived_frame(ref) == packet


def test_private_reflection_paths_survive_public_expiry(storage, tmp_path, monkeypatch):
    stamp = clock() - 2 * DAY
    frame = tmp_path / "frame"
    job = {
        "schema": observer.VERSION,
        "decision_id": "decision",
        "phase": "horizon",
        "agent_id": "a",
        "mandate": "trial",
        "answer": {"listing": NAME},
        "start": stamp,
        "due": stamp + 2000,
    }
    payload = {
        "job": job,
        "input_digest": digest(job),
        "previous": None,
        "terminal_only": False,
        "tracking": False,
        "capture_only": True,
    }

    def request(url, headers):
        assert url.endswith("&paths=true")
        return NS(
            raise_for_status=lambda: NS(
                json=lambda: {
                    "mandate": "trial",
                    "agent": "a",
                    "work": [payload],
                    "retire": False,
                }
            )
        )

    client = NS(get=request)
    with closing(sqlite3.connect(tmp_path / "observer")) as db:
        observer.initialize(db)
        for i in range(3):
            packet = sample(stamp + i * 1000)
            storage.put(packet, sample=True)
            frame.write_text(json.dumps(packet))
            assert observer.capture(db, frame, SECRET, COMMIT)[NAME] == stamp + i * 1000
            assert observer.cycle(
                client, db, "a", "trial", SECRET, SECRET, COMMIT, None
            )
        assert db.execute("SELECT count(*) FROM points").fetchone()[0] == 0
        assert db.execute("SELECT count(*) FROM segments").fetchone()[0] == 3
        storage.collect(clock())
        assert not list(storage.points(NAME, stamp, stamp + 1000))
        assert [p["ms"] for p in observer.observations(db, job, SECRET, COMMIT)] == [
            stamp,
            stamp + 1000,
            stamp + 2000,
        ]
        db.execute("UPDATE segments SET proof='changed'")
        with pytest.raises(ValueError):
            list(observer.observations(db, job, SECRET, COMMIT))


def test_capacity_bounds_and_monotonicity():
    sizes = {
        "raw": 310000,
        "paths": 79000,
        "minute": 80000,
        "vm2": 340000,
        "private": 180,
    }
    base = store.simulate(sizes)
    assert base["distinct_pins_daily"] == 480 and len(base["days"]) == 30
    full = store.simulate(sizes, exposed_bp=10000)
    assert full["distinct_pins_daily"] == 86400 and full["first_limit_day"] == 1
    assert store.simulate(sizes, shared=False)["distinct_pins_daily"] == 2880
    assert base["days"][-1]["vm1"] < full["days"][-1]["vm1"]
    with pytest.raises(ValueError):
        store.simulate(sizes, wake_seconds=0)
    with pytest.raises(ValueError):
        store.simulate(sizes, exposed_bp=-1)


def test_thirty_daily_rollovers(storage, monkeypatch):
    from bt.institutional import arm_a_archive as api

    now = (clock() // DAY - 62) * DAY
    monkeypatch.setattr(api, "clock", lambda: now)
    pins = []
    for _ in range(30):
        item = sample(now)
        ref = storage.put(item, sample=True)
        for _ in range(6):
            assert storage.put(item, pin=True) == ref
        pins.append((ref, item))
        now += 1000
        storage.put(sample(now), sample=True)
        storage.collect(now)
        now += DAY - 1000
    storage.collect(now)
    with closing(storage.connect()) as db:
        assert db.execute("SELECT count(*) FROM raw WHERE pin=1").fetchone()[0] == 30
        assert db.execute("SELECT count(*) FROM raw WHERE pin=0").fetchone()[0] <= 2
    assert all(storage.read(ref) == item for ref, item in pins)
    now += 2 * DAY
    storage.collect(now)
    assert len(list(storage.history(0, now))) == 28
    now += 30 * DAY
    storage.collect(now)
    assert list(storage.history(0, now)) == []
    assert storage.read(pins[0][0]) == pins[0][1]
