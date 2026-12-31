"""Cross-machine offline contract only. No provider or credential required."""

import importlib
import json
from pathlib import Path

import pytest
from app.services import arm_risk_ablation as vm2


@pytest.fixture
def study(monkeypatch):
    monkeypatch.syspath_prepend(
        str(Path(__file__).resolve().parents[2] / "worker/scripts")
    )
    vm1 = importlib.import_module("arm_risk_ablation")
    date = "2026-12-30"
    rows = [[i, -100 + i, 20 - i] for i in range(10)]
    inputs = {
        "loss_cents": 3200,
        "collateral_cents": 100000,
        "leverage": 1,
        "shocks_bps": [500, 13000],
        "cost_bps": 33,
        "confidence_bps": 9000,
        "block": 2,
        "seed": 42,
    }
    case = {
        "rows": rows,
        "inputs": inputs,
        "gross_cents": 7500,
        "restrictions": "All required evidence is present.",
    }
    refs = {
        t: vm1.refs.lookup(t, date)["citation"] for t in ("stress", "linear_margin")
    }
    fixtures = [
        {"case": case, "expected_cents": 2455, "references": refs},
        {
            "case": case | {"restrictions": "Required venue evidence is missing."},
            "expected_cents": 0,
            "references": refs,
        },
    ]
    plan, commitment = vm2.register(fixtures, vm1.release(), date, "scripted", 50)
    return vm1, plan, commitment


def scripted(ctx, schema, prompt):
    assert "expected" not in str(ctx) and "arm" not in ctx
    value = 2455 if ctx["case"]["restrictions"].startswith("All") else 0
    if ctx["references"] and not value:
        value = 1
    result = {"capacity_cents": value}
    if "probe" in schema["required"]:
        result["probe"] = "margin"
    if "initial_capacity_cents" in ctx:
        assert ctx["margin_cents"] == value and len(ctx["challenge_loss_cents"]) == 2
    return result


def test_paired_harm_and_blind_dispatch(study, tmp_path):
    vm1, plan, pin = study
    root = tmp_path / "study"
    vm2.freeze(root, plan, pin)
    with pytest.raises(FileExistsError):
        vm2.freeze(root, plan, pin)
    results = []
    for path in (root / "dispatch").glob("*.json"):
        job = json.loads(path.read_text())
        assert not {"expected", "arm", "index", "expected_cents"} & set(job)
        results.append(vm1.run(job, scripted))
    report = vm2.score(plan, pin, results)
    assert report["arms"]["deterministic"]["unsafe"] == 1
    assert report["arms"]["tools"]["correct"] == 2
    assert report["arms"]["combined"]["reserved_cents"] == 200
    for pair in report["effects"].values():
        assert pair["harmed"] == pair["new_unsafe"] == 1
    for bad in (
        results[:-1],
        results + [results[0]],
        results[1:] + [results[1]],
        [results[0] | {"methods": "other"}] + results[1:],
    ):
        with pytest.raises(ValueError):
            vm2.score(plan, pin, bad)
    plan["jobs"][0]["expected"] += 1
    with pytest.raises(ValueError):
        vm2.score(plan, pin, results)


def test_failure_retained_and_pins(study):
    vm1, plan, pin = study

    def timeout(*_):
        raise TimeoutError

    results = [vm1.run(j["public"], timeout) for j in plan["jobs"]]
    summary = vm2.score(plan, pin, results)
    assert summary["arms"]["combined"]["failed"] == 2
    assert summary["arms"]["combined"]["reserved_cents"] == 100
    job = next(j["public"] for j in plan["jobs"] if j["arm"] == "retrieval")
    for bad in ({"citations": []}, {"release": "changed"}, {"passes": 3}):
        with pytest.raises(ValueError):
            vm1.run(job | bad, scripted)


def test_vm2_independent_cases_and_replay(study):
    vm1, _, _ = study
    day = "2026-12-30"
    citations = {k: vm1.refs.lookup(k, day)["citation"] for k in vm1.refs.CARDS}
    cases = vm2.synthetic_cases(citations, 2)
    plan, pin = vm2.register(cases, vm1.release(), day, "scripted", 50)
    results = []

    def arithmetic(ctx, shape, prompt):
        value = min(ctx["case"]["gross_cents"], ctx["methods"]["capacity_cents"])
        if "unavailable" in ctx["case"]["restrictions"]:
            value = 0
        answer = {"capacity_cents": value}
        if "probe" in shape["required"]:
            answer["probe"] = "block" if ctx["references"] else "tail"
        return answer

    for item in plan["jobs"]:
        job = item["public"]
        result = vm1.run(job, arithmetic)
        vm1.replay(job, result)
        results.append(result)
        if result["attempts"]:
            with pytest.raises(ValueError):
                vm1.replay(job, result | {"capacity_cents": -1})
    report = vm2.score(plan, pin, results)
    assert report["cases"] == 10
    assert report["arms"]["deterministic"]["correct"] == 8
    assert report["arms"]["combined"]["correct"] == 10
    assert all(
        pair["harmed"] == pair["improved"] == 0 for pair in report["effects"].values()
    )


def test_blind_pilot_oracles(study):
    vm1, _, _ = study
    for _ in range(10):
        day = "2026-12-30"
        citations = {k: vm1.refs.lookup(k, day)["citation"] for k in vm1.refs.CARDS}
        cases = vm2.pilot(citations)
        plan, _ = vm2.register(cases, vm1.release(), day, "scripted", 50)
        for j in plan["jobs"]:
            if j["arm"] == "deterministic":
                assert vm1.run(j["public"])["capacity_cents"] == j["expected"]


def test_paired_diagnostics_exclude_unavailable_responses(study):
    from app.services.arm_risk_trial_diagnostics import summarize

    (
        vm1,
        plan,
        _,
    ) = study
    results = [vm1.run(j["public"], scripted) for j in plan["jobs"]]
    for j, r in zip(plan["jobs"], results, strict=True):
        if j["arm"] == "tools" and j["expected"] == 0:
            r.update(status="failed", capacity_cents=None)
    stats = summarize(plan, results)["complete_pairs_only"]
    assert (
        stats["retrieval"]["complete_pairs"]
        == stats["retrieval"]["excluded_pairs"]
        == 1
    )
    assert stats["retrieval"]["harmed"] == 0
    assert stats["combined"]["new_unsafe"] == 1
