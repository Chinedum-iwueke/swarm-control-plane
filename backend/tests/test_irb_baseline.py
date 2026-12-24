import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from benchmarks import retrieval_baseline as irb


def packet():
    return json.loads(Path(irb.__file__).with_name("irb1-development.json").read_text())


def test_frozen_development_pairs_and_no_sealed_execution():
    data = packet()
    irb.validate(data)
    assert len(data["cases"]) == 15
    with pytest.raises(ValueError):
        irb.validate(data | {"split": "sealed"})
    with pytest.raises(ValueError):
        irb.validate(data | {"cases": data["cases"] * 2})


def test_rank_boundaries_and_partial_coverage():
    hits = [str(i) for i in range(1, 21)]
    assert irb.score({"10", "20", "21"}, hits) == {
        "recall10": 1 / 3,
        "recall20": 2 / 3,
        "rr20": 0.1,
        "complete20": 0,
    }
    assert irb.score({"10"}, [])["rr20"] == 0
    with pytest.raises(ValueError):
        irb.score({"10"}, hits + hits)


def test_contextual_requires_digest_and_rerank_requires_context():
    with pytest.raises(ValueError,match="digest"):
        irb.run(packet(),semantic_model="model",contextual_index="index")
    with pytest.raises(ValueError,match="contextual"):
        irb.run(packet(),cross_encoder="cross")


def test_pooled_metrics_do_not_assume_unjudged_are_irrelevant():
    grades = {"primary": 3, "secondary": 1, "irrelevant": 0}
    with pytest.raises(ValueError):
        irb.graded_scores(grades, ["missing"])
    assert irb.graded_scores(grades, ["primary", "secondary"], 2) == {
        "precision": 1,
        "ndcg": 1,
    }
    assert irb.graded_scores(grades, ["secondary", "primary"], 2)["ndcg"] < 1


def test_no_comparison_on_wrong_epoch(monkeypatch):
    data = packet()
    monkeypatch.setattr(
        irb,
        "projection_status",
        lambda db: (SimpleNamespace(source_epoch=1), data["corpus"], False),
    )
    with pytest.raises(ValueError):
        irb.check(None, data)


@pytest.mark.parametrize("diagnostic", [False, True])
def test_paired_comparison_uses_same_authorized_snapshot_without_seeding(
    monkeypatch, diagnostic
):
    from unittest.mock import MagicMock

    data = packet()
    case = data["cases"][0]
    data["cases"] = [case]
    key, value = next(iter(case["anchors"].items()))
    sessions = []
    calls = []

    def session():
        result = MagicMock()
        sessions.append(result.__enter__.return_value)
        return result

    def search(db, req, access, *, anchor_trace, ranked_pool):
        calls.append((db, req.query, access, ranked_pool))
        anchor_trace[irb.UUID(key)] = (
            "returned" if ranked_pool else "outside_candidate_pool"
        )
        return {
            "hits": [{"object_id": key}] if ranked_pool else [],
            "timings_ms": {"total": 3 if ranked_pool else 2},
            "candidate_counts": {"bounded": 12},
            "projection_version": "v1",
            "calibration": "unchanged",
        }

    monkeypatch.setattr(irb, "SessionLocal", session)
    monkeypatch.setattr(irb, "_hybrid_search", search)
    monkeypatch.setattr(
        irb,
        "projection_status",
        lambda db: (SimpleNamespace(source_epoch=data["epoch"]), data["corpus"], False),
    )
    monkeypatch.setattr(
        irb,
        "get_evidence_object",
        lambda *a, **k: SimpleNamespace(content_digest=value),
    )
    report = irb.run(data, compare=True, diagnostic=diagnostic)
    assert report["diagnostic_only"] is diagnostic
    seconds = 60 if diagnostic else 8
    assert report["statement_timeout_seconds"] == seconds
    for db in sessions:
        assert (
            str(db.execute.call_args_list[1].args[0])
            == f"SET LOCAL statement_timeout = '{seconds}s'"
        )
    assert [row[3] for row in calls] == [False, True, True, False]
    assert len(sessions) == 2
    for i, kind in enumerate(("direct", "paraphrase")):
        assert all(
            row[:3] == (sessions[i], case[kind], irb.ACCESS)
            for row in calls[2 * i : 2 * i + 2]
        )
    result = report["summary"]["all"]["ranked_pool"]
    assert result["deltas"]["recall20"] == 1
    assert result["transitions"] == {"outside_candidate_pool->returned": 2}
    assert key not in json.dumps(report)
    assert case["direct"] not in json.dumps(report)
