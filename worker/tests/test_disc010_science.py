import hashlib
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import disc010_reason as agent
import disc010_science as science

sys.path.pop(0)

TRIAL = {
    "status": "needs_independent_review",
    "trial_digest": "T",
    "contract": {
        "target_horizon_bars": 2,
        "minimum_support": 40,
        "minimum_effect": 0.001,
        "lookback_bars": 3,
    },
}
BIND = {"parent": "P", "assessment_hash": "A", "diagnostic_hash": "D", "science": "v1"}
REPORT = {"frame": "5m", "trials": [TRIAL]}
ROW = {
    "permission": "disc010_read",
    "trial": "T",
    "source": "approved_claim",
    "sha256": "a" * 64,
    "stance": "contrary",
    "excerpt": "Alternative explanation",
}


def decide(ctx, key):
    plans = ctx["scientific_contract"]["plans"]
    return {
        "action": key,
        "summary": "common shock versus directional association",
        "basis": [r["action"] for r in ctx["history"]],
        "plan": plans.get(key),
    }


def stat(value):
    return {"support": 42 if value is not None else 0, "mean_signed_return": value}


def test_bind_contrary_evidence_and_recover(tmp_path):
    path = tmp_path / "s"
    records = [
        ROW,
        dict(ROW, permission="private", excerpt="secret"),
        dict(ROW, trial="decoy", excerpt="secret"),
    ]

    def plan(ctx, _):
        assert "secret" not in json.dumps(ctx)
        if not ctx["history"]:
            return decide(ctx, "0:mechanism")
        contrary = ctx["history"][0]
        assert contrary["verdict"] == "contrary_found"
        assert (
            contrary["evidence"]["measurement"]["records"][0]["sha256"] == ROW["sha256"]
        )
        if len(ctx["history"]) == 1:
            return decide(ctx, "0:reverse_pair")
        assert ctx["history"][1]["verdict"] == "rival"
        return decide(ctx, "stop")

    def measure(request, _):
        checkpoint = json.loads(path.read_text())
        assert checkpoint["status"] == "measuring"
        assert checkpoint["history"][1]["frozen"]["contract"] == TRIAL["contract"]
        return {
            **request,
            "scope": "descriptive_exploration_only",
            "measurement": {"reverse": stat(0.001), "cutoff": 0.002},
        }

    permits = iter([True, True, False])
    args = (path, BIND, REPORT, lambda: True)
    assert (
        agent.session(*args, lambda: next(permits), plan, measure, records=records)
        == "await_capacity"
    )
    assert (
        agent.session(
            *args, lambda: True, plan, lambda *_: pytest.fail(), records=records
        )
        == "stopped"
    )
    state = json.loads(path.read_text())
    assert state["conclusion"]["basis"] == ["0:mechanism", "0:reverse_pair"]
    state["history"][1]["verdict"] = "primary"
    assert not agent.valid_checkpoint(state, [TRIAL], "5m", records)


def test_unmeasurable_prediction_rejected_before_tool(tmp_path):
    def vague(ctx, _):
        answer = decide(ctx, "0:reverse_pair")
        answer["plan"]["prediction"] = "materially smaller"
        return answer

    assert (
        agent.session(
            tmp_path / "s",
            BIND,
            REPORT,
            lambda: True,
            lambda: True,
            vague,
            lambda *_: pytest.fail(),
        )
        == "invalid_discriminator"
    )


@pytest.mark.parametrize("question", science.ROUTES)
def test_bound_lookup_filters_wrong_source(tmp_path, question):
    path = tmp_path / "catalog"
    path.write_text(
        json.dumps(
            {
                "parent": "P",
                "assessment_hash": "A",
                "schema": "disc010-evidence-v1",
                "records": [
                    dict(ROW, source=science.ROUTES[question]),
                    dict(ROW, source="decoy", excerpt="secret"),
                ],
            }
        )
    )
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    records = science.catalog(path, digest, BIND)
    assert science.search(records, "T", question)["contrary_found"]
    assert science.search(records, "other", question)["gap"]
    with pytest.raises(ValueError):
        science.catalog(path, digest, dict(BIND, parent="other"))
    path.write_text("{}")
    with pytest.raises(ValueError):
        science.catalog(path, digest, BIND)


def test_no_inference_from_overlapping_or_missing_episodes():
    req = {"trial": "T", "method": science.EPISODES}
    rule = science.freeze("0:" + science.EPISODES, TRIAL, "5m", BIND, [])
    first = {
        "at": "2025-03-01T00:00:00+00:00",
        "before": stat(-0.01),
        "after": stat(0.01),
    }
    m = {"status": "measured", "pairs": [first, dict(first)]}
    result = {**req, "scope": "descriptive_exploration_only", "measurement": m}

    def valid():
        return agent.valid_observation(result, req, TRIAL["contract"], "5m")

    assert not valid()
    m["pairs"][1]["at"] = "2025-03-16T00:00:00+00:00"
    assert valid() and science.classify(rule, result) == "primary"
    m["pairs"][1]["before"] = stat(0.01)
    assert science.classify(rule, result) == "indeterminate"
    m["pairs"][1]["after"] = stat(None)
    assert not valid()
    m["status"] = "missing_analogue"
    assert valid() and science.classify(rule, result) == "missing_analogue"


def test_auto_export_filters_before_delivery_and_rejects_changed_authority(
    tmp_path, monkeypatch
):
    folder = tmp_path / "published"
    folder.mkdir(mode=0o700)
    monkeypatch.setattr(science, "EXPORTS", folder)
    monkeypatch.setattr(science, "PUBLISHER_UID", folder.stat().st_uid)
    binding = BIND | {"parent": "a" * 64}
    path = folder / (binding["parent"] + ".json")
    assert science.approved_catalog(tmp_path, binding) == (None, [])
    rows = [
        dict(ROW, permission="private", excerpt="secret"),
        dict(ROW, trial="wrong", excerpt="secret"),
        dict(ROW, source="not-approved", excerpt="secret"),
        ROW,
    ]
    path.write_text(
        json.dumps(
            {
                "schema": "disc010-evidence-v1",
                "parent": binding["parent"],
                "assessment_hash": "A",
                "records": rows,
            }
        )
    )
    path.chmod(0o640)
    digest, records = science.approved_catalog(tmp_path, binding)
    binding["catalog"] = digest

    def planner(ctx, _):
        assert "secret" not in json.dumps(ctx)
        packet = ctx["scientific_contract"]
        assert packet["approved_excerpts"][0]["excerpt"] == ROW["excerpt"]
        assert packet["remaining_records"] == 0
        assert "0:reported_event" not in ctx["actions"]
        assert packet["evidence_coverage"]["T"]["reported_event"]["available"] == 0
        return decide(ctx, "stop")

    state = tmp_path / "s"
    assert (
        agent.session(
            state,
            binding,
            REPORT,
            lambda: True,
            lambda: True,
            planner,
            lambda *_: pytest.fail(),
            records=records,
        )
        == "stopped"
    )
    assert json.loads(state.read_text())["receipts"][0]["delivered"] == [
        {"trial": "T", "source": "approved_claim", "sha256": "a" * 64}
    ]
    assert "secret" not in state.read_text()
    path.chmod(0o666)
    with pytest.raises(ValueError, match="Untrusted"):
        science.approved_catalog(tmp_path, binding)
    path.unlink()
    path.symlink_to(state)
    with pytest.raises(ValueError, match="Untrusted"):
        science.approved_catalog(tmp_path, binding)


def test_missing_exports_dont_consume_lookup_slots(tmp_path):
    def planner(ctx, _):
        assert all("0:" + q not in ctx["actions"] for q in science.ROUTES)
        assert ctx["scientific_contract"]["approved_excerpts"] == []
        return decide(ctx, "request_method")

    assert (
        agent.session(
            tmp_path / "s",
            BIND,
            REPORT,
            lambda: True,
            lambda: True,
            planner,
            lambda *_: pytest.fail(),
        )
        == "method_requested"
    )
