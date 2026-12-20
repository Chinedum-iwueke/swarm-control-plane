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
