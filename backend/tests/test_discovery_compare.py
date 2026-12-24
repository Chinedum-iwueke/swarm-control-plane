import json
from types import SimpleNamespace

import pytest
from benchmarks import discovery_compare as dc


def test_blind_cards_exclude_assignments_and_evidence():
    answer = {k: "value" for k in dc.FIELDS}
    answer.update(
        decision="propose", limitations="model only", citations=["xyz"], arm="current"
    )
    cards = dc.blind_cards({"P1": "secret-id"}, {"secret-id": answer})
    assert list(cards) == ["P1"]
    assert set(cards["P1"]) == {"decision", *dc.FIELDS}
    assert "secret" not in json.dumps(cards)


def test_citations_bound_to_exact_supplied_pair():
    source = {"object_id": "a", "digest": "b", "text": "x"}
    answer = {
        "citations": [source, {**source, "digest": "c"}, {**source, "object_id": "d"}]
    }
    assert dc.citation_pairs({"evidence": [source]}, answer) == ["x", None, None]
    assert dc.citation_pairs({"evidence": []}, answer) == [None] * 3


def test_no_rebilling_or_unexpected_calls(tmp_path, monkeypatch):
    calls = []

    def emit(args, **kwargs):
        calls.append(args)
        events = [
            {"type": "item.completed", "item": {"type": "agent_message", "text": "{}"}},
            {"type": "turn.completed", "usage": {}},
        ]
        return SimpleNamespace(returncode=0, stdout="\n".join(map(json.dumps, events)))

    monkeypatch.setattr(dc.subprocess, "run", emit)
    path = tmp_path / "receipt.json"
    for _ in range(2):
        assert dc.infer(path, "prompt", {}) == {}
    with pytest.raises(ValueError, match="prior reservation"):
        dc.infer(path, "changed", {})
    path.write_text('{"status":"reserved"}')
    with pytest.raises(ValueError, match="prior reservation"):
        dc.infer(path, "prompt", {})
    assert len(calls) == 1
    assert "read-only" in calls[0] and "--ephemeral" in calls[0]
