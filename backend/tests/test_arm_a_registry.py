import json

from app.services import arm_a_registry as registry


def test_exact_columns():
    rows = [
        {},
        None,
        {"x": None},
        {"x": []},
        {"x": {}},
        {"x": [0]},
        {"x": {"y": "1.00"}},
        {"x": {"y": False}},
    ] * 6
    columns = json.loads(registry.encode(registry.group(rows)))
    assert registry.encode(registry.ungroup(columns)) == registry.encode(rows)


def test_health_failure_and_projection(tmp_path, monkeypatch):
    from contextlib import closing

    path = tmp_path / "external"
    monkeypatch.setenv("ARM_A_EVIDENCE_FILE", str(path))
    monkeypatch.setattr(
        registry.shutil,
        "disk_usage",
        lambda path: type("Sample", (), {"free": 100 * registry.GIB}),
    )
    assert registry.status()["ok"]
    with closing(registry.connect(path, True)) as db, db:
        now = registry.time.time_ns() // 1000000
        db.execute(
            "INSERT INTO signed_frames VALUES(?,?,?,?)",
            ("a", now - 600000, 100, b"x" * 100),
        )
    state = registry.status()
    assert state["forecast"] > state["used"]
    monkeypatch.setenv("ARM_A_EVIDENCE_LIMIT_MIB", "0")
    assert not registry.status()["ok"]
    monkeypatch.setenv("ARM_A_EVIDENCE_FILE", "relative")
    assert not registry.status()["ok"]
