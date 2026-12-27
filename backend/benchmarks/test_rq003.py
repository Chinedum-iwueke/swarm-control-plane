from collections import Counter
from copy import deepcopy

import pytest

from benchmarks import rq002_matched, rq003 as study


def test_balance_and_freshness():
    topics = study.cohort()
    assert Counter(t["program"] for t in topics.values()) == {
        program: 10 for program in study.PROGRAMS
    }
    questions = {t["question"] for t in topics.values()}
    assert len(questions) == 60
    assert not questions.intersection(q for _, q in rq002_matched.QUESTIONS.values())
    for row in topics.values():
        assert len({row["question"], row["rival"], row["discriminator"]}) == 3


def test_selection_respects_shared_search_budget():
    pools = [[{"object_id": "1", "text": "Market activity"},
              {"object_id": "2", "text": "Different evidence"}],
             [{"object_id": "3", "text": "Market   activity"},
              {"object_id": "4", "text": "A new rival"}], []]
    old, _ = study.select(pools, "incumbent")
    new, _ = study.select(pools, "grounded")
    assert old["W3"] == "Market   activity"
    assert new["W3"] == "A new rival"
    with pytest.raises(ValueError, match="budget"):
        study.select(pools + [[]], "grounded")


def test_paired_blind_flow_and_ties(tmp_path, monkeypatch):
    sentence = "Trading volume reflects investor attention."
    for k, topic in study.cohort().items():
        study.write(tmp_path / f"{k}.json", dict(
            key=k, topic=topic, epoch=1, corpus="c", pools=[
                [dict(object_id="hidden-id", text=sentence,
                      citation=dict(object_id="hidden-id", content_digest="d"))], [], []]))
    cards, stamp = study.freeze(tmp_path)
    assert study.freeze(tmp_path)[1] == stamp
    calls = Counter()

    def simulate(root, name, prompt, items, shapes, generate):
        assert not generate
        calls[name.split("-")[0]] += 1
        assert "hidden-id" not in str(items)
        if name.startswith("read"):
            answer = dict(windows={"W1": dict(grade="direct", basis="Observed volume")},
                          mechanism=["W1"], rival=[], discriminator=[], limitation="No rival specified")
            if "grounded" in name:
                answer["passage_analysis"] = {"W1": dict(kind="finding",
                    transfer_limit="Different market structure.", supports=[
                        dict(role="mechanism", quote=sentence, inference="Volume reflects attention.")])}
        elif name.startswith("draft"):
            answer = dict(decision="draft", citations=["W1"])
        else:
            assert "passage_analysis" not in str(items)
            assert "grounded" not in str(items)
            assert len({item["question"] for item in items.values()}) == len(items)
            answer = dict.fromkeys(study.CRITERIA, True)
            answer.update(complete=True, comprehension=not name.endswith("-b"))
        return {key: deepcopy(answer) for key in items}

    monkeypatch.setattr(study, "call", simulate)
    output = study.author(tmp_path, cards, False)
    groups, labels = study.mask(tmp_path, output)
    assert len(groups) == 20 and len(labels) == 120
    assert all(len(g) == 6 for g in groups.values())
    assert study.mask(tmp_path, output) == (groups, labels)
    votes = study.review(tmp_path, groups, labels, False)
    assert calls == {"read": 20, "draft": 20, "review": 60}
    output["incumbent"]["P1-01"]["proposal"] = {"decision": "abstain"}
    votes["grounded"]["P1-02"]["complete"] = False
    summary = study.report(output, votes)
    assert summary["all"]["gained"] == ["P1-01"]
    assert summary["all"]["lost"] == ["P1-02"]
    assert len(summary["all"]["both"]) == 58
    assert summary["external"]["counts"]["grounded"]["n"] == 10
