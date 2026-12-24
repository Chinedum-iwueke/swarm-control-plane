from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from app.contracts.scientific_definitions import digest
from app.services.daily_signals import screen_design
from benchmarks.discovery_intake import shortlist
from benchmarks.intake_review import cards


def pub(key, title):
    return SimpleNamespace(
        id=key,
        canonical_url="https://arxiv.org/abs/" + key,
        title=title,
        published_at=datetime(2026, 1, 1, tzinfo=UTC),
        provenance={"fetch_receipt_digest": "a" * 64, "source_key": "feed"},
        content_digest="c" * 64,
    )


def test_external_metadata_versioning_and_scope():
    result = shortlist(
        [
            pub("2601.12345v1", "Stock return prediction"),
            pub("2601.12345v2", "Predicting stock returns"),
            pub("2601.12346v1", "Momentum in compression"),
            pub("2601.12347v1", "Order book price impact"),
        ]
    )
    assert {p["publication_id"] for p in result["shortlist"]} == {
        "2601.12345v2",
        "2601.12347v1",
    }
    assert result["counts"]["duplicate_versions"] == 1
    assert all(p["status"] == "needs_source_review" for p in result["shortlist"])


@pytest.mark.parametrize("relation", ["same_direction", "opposite_direction"])
def test_discriminator_is_trial_bound_and_review_is_paired(relation):
    spec = {
        "predictor_instrument": "AAA",
        "target_instrument": "BBB",
        "relation": relation,
    }
    design = screen_design(spec, "5m", "t")
    assert "AAA" in design["mechanism"] and "BBB" in design["mechanism"]
    assert design["execution_authority"] is False
    selection = {"design": design, "design_digest": digest(design), "trial_digest": "t"}
    row = {"selection": selection, "question": "same frozen question"}
    data = {"external": {"shortlist": []}, "statistical": {"unused": [row]}}
    _, pairs = cards(data)
    assert {flag for flag, _ in pairs.values()} == {True, False}
    assert {r["question"] for _, r in pairs.values()} == {row["question"]}
    selection["trial_digest"] = "other"
    with pytest.raises(ValueError, match="unbound"):
        cards(data)
