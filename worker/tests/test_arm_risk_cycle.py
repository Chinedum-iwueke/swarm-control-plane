import json
import pytest
import arm_risk_cycle as cycle
from arm_risk_policy import digest, VERSION


def test_bounded_cycle(tmp_path, monkeypatch):
    a = dict(controls={"retries": 1}, start_ms=900, previous=None)
    ref = digest([VERSION, "authority", "root", a])
    source = tmp_path / "auth"
    source.write_text(json.dumps(dict(record=a, digest=ref, kind="authority")))
    root = tmp_path / ref
    root.mkdir()
    parent = "b" * 64
    job = root / ("proposal-" + parent + ".job")
    job.write_text(
        json.dumps(dict(parent=parent, authority=ref, due_ms=200, attempt=1))
    )
    job.with_suffix(".inputs").write_text("{}")

    def invoke(cmd, check, timeout):
        assert check and cmd[-1] == job
        cmd[4].write_text("signed")

    monkeypatch.setattr(cycle.subprocess, "run", invoke)

    def tick(t):
        return cycle.tick(source, tmp_path, "architect", lambda: t)

    assert tick(199) == "idle"
    assert tick(200) == "proposal"
    assert tick(201) == "idle"
    assert job.with_suffix(".signed").read_text() == "signed"
    assert tick(900) == "closed"
    job.with_suffix(".signed").unlink()
    with pytest.raises(FileExistsError):
        tick(202)
