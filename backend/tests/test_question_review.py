import json

import pytest
from benchmarks.question_review import (
    CRITERIA,
    digest,
    export_review,
    prepare,
    question_digest,
    summarize,
)


def cycle(identity, question, mode="static_fallback"):
    return {
        "id": identity,
        "question": question,
        "question_digest": question_digest(question),
        "digest": {"selection": {"mode": mode}, "rationale": "hidden rationale"},
        "status": "hidden outcome",
    }


def test_export_keeps_assignment_private(tmp_path):
    directory = tmp_path / "review"
    rows = [cycle("private-cycle", "Does the effect persist?")]
    assert export_review(directory, rows) == {"cycles": 1, "cards": 1}
    assert directory.stat().st_mode & 0o077 == 0
    assert "private-cycle" not in (directory / "masked.json").read_text()
    assert json.loads((directory / "private.json").read_text())["cycles"] == rows
    with pytest.raises(FileExistsError):
        export_review(directory, rows)


def test_blind_packet_deduplicates_but_preserves_all_origins():
    cycles = [
        cycle("a", "Will reversal persist?"),
        cycle("b", "Will reversal persist!", "pre_oos_screen"),
        cycle("c", "Will spreads widen?"),
    ]
    packet, index = prepare(cycles, "seed")
    assert prepare(cycles[::-1], "seed") == (packet, index)
    assert len(packet["cards"]) == 2
    for text in ("static_fallback", "pre_oos_screen", "hidden"):
        assert text not in json.dumps(packet)
    reviews = {
        "packet_digest": digest(packet),
        "reviews": [
            {
                "id": key,
                "ratings": dict.fromkeys(CRITERIA, "unclear"),
                "reason": "Need timing.",
            }
            for key in index
        ],
    }
    result = summarize(packet, index, reviews)
    assert result["cycles_by_mode"] == {"static_fallback": 2, "pre_oos_screen": 1}
    assert result["repeat_cycles"] == 1
    assert result["ratings"]["mechanism"] == {"unclear": 2}
    reviews["reviews"].pop()
    with pytest.raises(ValueError, match="one review"):
        summarize(packet, index, reviews)
    cycles[0]["digest"]["selection"]["mode"] = "approved_research_intelligence"
    updated, new_index = prepare(cycles, "seed")
    with pytest.raises(ValueError, match="another packet"):
        summarize(updated, new_index, reviews)


def test_frontier_evidence_checks_do_not_invent_missing_science():
    row = cycle("a", "Will reversal persist?", "economic_discovery")
    lead = {
        "program": "market_microstructure",
        "question": row["question"],
        "mechanism": "absorption",
    }
    row["digest"]["selection"]["lead"] = dict(lead, lead_digest=digest(lead))
    _, index = prepare([row], "seed")
    assert index["Q001"]["records"][0]["missing_fields"] == [
        "rival",
        "discriminator",
        "limitation",
    ]
    row["digest"]["selection"]["lead"]["mechanism"] = "changed"
    with pytest.raises(ValueError, match="binding"):
        prepare([row], "seed")
    row["question"] = "Changed?"
    with pytest.raises(ValueError, match="question"):
        prepare([row], "seed")
