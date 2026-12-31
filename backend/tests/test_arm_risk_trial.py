"""Offline VM2/VM1 protocol exercise. No subscription access."""

import importlib
import json
import shutil
import sys
from pathlib import Path

import pytest
from app.services import arm_risk_ablation as scorer

pytest.importorskip("cryptography")
from cryptography.exceptions import InvalidSignature


def test_protocol_and_tamper_checks(monkeypatch, tmp_path):
    monkeypatch.syspath_prepend(
        str(Path(__file__).resolve().parents[2] / "worker/scripts")
    )
    monkeypatch.setitem(sys.modules, "arm_risk_ablation_vm2", scorer)
    trial = importlib.import_module("arm_risk_trial")
    audit = importlib.import_module("arm_risk_trial_audit")
    vm1 = audit.vm1
    date = "2026-12-30"
    worker = tmp_path / "worker"
    grader = tmp_path / "grader"
    for root in (worker, grader):
        root.mkdir()
        monkeypatch.chdir(root)
        trial.init()
    trial.write(
        "manifest.json",
        {
            "references": {
                t: vm1.refs.lookup(t, date)["citation"] for t in vm1.refs.CARDS
            },
            "as_of": date,
            "release": vm1.release(),
        },
    )
    key = trial.read(worker / "identity.json")
    vm2 = trial.read("identity.json")
    trial.write("peer.json", key)
    trial.freeze()
    with pytest.raises(FileExistsError):
        trial.freeze()
    pin = Path("sealed/commitment").read_text().strip()
    monkeypatch.chdir(worker)
    trial.write("peer.json", vm2)
    shutil.copy(grader / "batch.json", worker)

    class Answer(dict):
        @property
        def usage(self):
            return {"input_tokens": 10, "output_tokens": 5, "cached_input_tokens": 0}

    def call(ctx, shape, prompt):
        answer = Answer(capacity_cents=0)
        if "probe" in shape["required"]:
            answer["probe"] = "margin"
        return answer

    monkeypatch.setattr(trial, "session", call)
    trial.execute()

    def reject(*args):
        pytest.fail("duplicate invocation")

    monkeypatch.setattr(trial, "session", reject)
    trial.execute()
    summary = audit.verify(worker, pin, vm2, key)
    assert summary["calls"] == summary["usage_records"] == 60
    assert summary["tokens"]["input_tokens"] == 600
    shutil.copytree(worker / "ledger", grader / "ledger")
    marker = next((worker / "ledger").glob("*.reserve"))
    marker.write_text("{}")
    with pytest.raises(ValueError):
        audit.verify(worker, pin, vm2, key)
    monkeypatch.chdir(grader)
    trial.score()
    report = audit.unpack(trial.read("report.json"), vm2)
    assert report["arms"]["deterministic"]["correct"] == 10
    assert report["calls"] == 60
    assert report["effects"]["combined"]["holm"] == 1
    target = next((grader / "ledger").glob("*.json"))
    packet = trial.read(target)
    packet["payload"]["result"]["elapsed_ms"] += 1
    target.write_text(json.dumps(packet))
    with pytest.raises(InvalidSignature):
        trial.score()
