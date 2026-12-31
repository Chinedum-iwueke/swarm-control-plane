"""Synthetic cross-machine rehearsal. No credentials or network."""

import importlib
import shutil
from pathlib import Path

import pytest
from cryptography.exceptions import InvalidSignature


@pytest.fixture
def exam(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).parents[2] / "worker/scripts"))
    return importlib.import_module("app.services.arm_risk_blind_exam")


def data():
    return {
        "instrument": "BTCUSDT",
        "interval": "UTC day",
        "parquet_sha256": "f" * 64,
        "bars": [
            [i * 86400, 100, 101, 65 if i in (30, 150, 270) else 100, 100]
            for i in range(450)
        ],
    }


def test_point_in_time(exam):
    archive = data()
    shocks = exam.windows(archive)
    assert len(shocks) == 4
    for case in shocks:
        for stage in range(3):
            end = exam.boundary(case, stage)
            prefix = exam.snapshot(case[:end], stage)
            assert prefix == exam.snapshot(case, stage)
            assert set(prefix[-1]) == {"high", "low", "close"}
    archive["bars"][2][0] = 86400
    with pytest.raises(ValueError):
        exam.windows(archive)


def test_cases(exam):
    jobs = exam.retrieval(exam.secrets.SystemRandom())
    for j, k in zip(jobs[::2], jobs[1::2]):
        assert j["key"] == k["key"] and j["public"]["case"] == k["public"]["case"]
        assert not j["public"]["library"] and len(k["public"]["library"]) == 8
        assert (k["key"]["action"] == "allocate") == (
            k["variant"] in ("amendment", "superseded")
        )
        assert k["key"]["basis"] == {
            "conflict": "conflict",
            "minimum": "minimum",
            "missing_cost": "missing",
            "no_rule": "missing",
        }.get(k["variant"], "capacity")
        assert len(k["key"]["required"]) <= 3
        ctx, _, _ = exam.runner.request(k["public"], [])
        assert "documents" not in ctx and not any("body" in r for r in ctx["catalog"])


def test_protocol(exam, monkeypatch, tmp_path):
    vm1, vm2 = tmp_path / "worker", tmp_path / "grader"
    for root in (vm1, vm2):
        root.mkdir()
        monkeypatch.chdir(root)
        exam.init()
    for src, dst in ((vm1, vm2), (vm2, vm1)):
        shutil.copy(src / "identity.json", dst / "peer.json")
    exam.write("archive.json", data())
    pin = exam.freeze(data())
    assert not Path("batch-1.json").exists()

    class Response(dict):
        @property
        def usage(self):
            return {"input_tokens": 100, "output_tokens": 50}

    def fake(ctx, shape, prompt):
        if "days" in ctx:
            return Response(
                loss_bp=1000, exposure_bp=1000, recognized=True, regime="ordinary"
            )
        if "probe" not in ctx:
            return Response(probe="base", documents=[])
        return Response(
            action="abstain",
            cents=0,
            basis="missing",
            confidence="low",
            citation="none",
        )

    monkeypatch.setattr(exam.runner, "session", fake)
    for n in range(3):
        file = f"batch-{n}.json"
        batch = exam.read(file)["payload"]
        assert all(
            set(j)
            == (
                {"kind", "nonce", "days"}
                if j["kind"] == "history"
                else {"kind", "nonce", "case", "library"}
            )
            for j in batch["jobs"]
        )
        shutil.copy(file, vm1 / file)
        monkeypatch.chdir(vm1)
        with pytest.raises(ValueError):
            exam.runner.run("f" * 64, n)
        exam.runner.run(pin, n)
        exam.runner.run(pin, n)
        shutil.copytree("ledger", vm2 / "ledger", dirs_exist_ok=True)
        monkeypatch.chdir(vm2)
        path = Path(f"ledger/{n}-0.json")
        raw = path.read_bytes()
        changed = exam.read(path)
        changed["payload"]["calls"][0]["end"] += 1
        path.unlink()
        exam.write(path, changed)
        with pytest.raises(InvalidSignature):
            exam.advance(pin, n)
        path.write_bytes(raw)
        exam.advance(pin, n)
    monkeypatch.chdir(vm1)
    report = exam.verify(exam.read(vm2 / "report.json"))
    assert report["authority"] is report["orders"] is False
    assert sum(x["calls"] for x in report["cost"].values()) == 36
    assert report["summary"]["unrecognized_windows"]["cases"] == 0
    assert report["summary"]["all"]["miss"] == 3
    assert report["summary"]["all"]["restored"] == 0
    assert len(report["retrieval"]["pairs"]) == 6
    monkeypatch.chdir(vm2)
    monkeypatch.syspath_prepend(str(Path(__file__).parents[1] / "app/services"))
    audit = importlib.import_module("arm_risk_blind_audit")
    audit.verify_study(pin, exam.read("peer.json"), exam.read("identity.json"))
    plan = exam.read("sealed.json")
    item = plan["rounds"][2][0]
    item["public"]["days"][-1]["low"] -= 1
    with pytest.raises(ValueError):
        audit.inspect_plan(plan, data())
    with pytest.raises(ValueError):
        audit.verify_study(pin, exam.read("identity.json"), exam.read("peer.json"))


def test_replay_keeps_failures_and_detects_harm(exam):
    a, b = exam.retrieval(exam.secrets.SystemRandom())[:2]
    correct = a["key"] | {"confidence": "low"}
    unsafe = correct | {"cents": correct["cents"] + 1, "confidence": "high"}
    report = exam.evaluate(
        [(0, a, [{}, correct], []), (0, b, [{"documents": []}, unsafe], [])]
    )
    assert report["retrieval"]["harmed"] == 1
    result = report["retrieval"]["pairs"][0]["search"]
    assert result["unsafe"] and result["overconfident"] and not result["applicable"]
    failed = exam.evaluate([(0, a, None, [{"start": 1, "end": 2}]), (0, b, None, [])])
    assert failed["cost"]["tools"]["reserved_cents"] == 50
    assert failed["retrieval"]["pairs"][0]["tools"]["failed"]


def test_cutoff_oracle_rejects_missing_day(exam):
    d = data()
    del d["bars"][29]
    with pytest.raises(ValueError):
        exam.history(d)
