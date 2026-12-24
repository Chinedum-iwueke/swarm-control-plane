import pytest
from benchmarks.six_paths import (
    CONTROL,
    PROGRAMS,
    cited,
    daily_route,
    digest,
    masked,
    match_context,
)


def test_exact_literature_binding():
    doc = {"evidence_object_ids": ["x", "y"], "evidence_digests": ["one", "two"]}
    citations = [
        {"object_id": "x", "content_digest": "one"},
        {"object_id": "y", "content_digest": "two"},
    ]
    assert cited(doc, citations)
    assert not cited({**doc, "evidence_digests": ["two", "one"]}, citations)
    assert not cited({**doc, "evidence_digests": ["one"]}, citations)
    assert not cited({}, [])


@pytest.mark.parametrize("route", PROGRAMS)
def test_economic_attribution(route):
    lead = {"program": route, "question": "q", "execution_authority": False}
    s = {"mode": "economic_discovery", "lead": {**lead, "lead_digest": digest(lead)}}
    assert daily_route(s, "q") == route
    with pytest.raises(ValueError):
        daily_route(s, "not q")
    s["lead"]["program"] = "other"
    with pytest.raises(ValueError):
        daily_route(s, "q")


def test_no_guessing():
    assert daily_route({"mode": CONTROL}, "q") == CONTROL
    for mode in ("approved_research_intelligence", "pre_oos_screen", "unknown"):
        with pytest.raises(ValueError):
            daily_route({"mode": mode}, "q")


def test_repeat_and_snapshot_binding():
    a = {"id": "1", "route": CONTROL, "binding": "a", "question": "Will prices fall?"}
    b = {**a, "id": "2", "question": "will prices fall"}
    first = {"observations": [a, b]}
    cards, index = masked(first, "seed")
    assert list(cards.values()) == [a["question"]]
    assert list(index.values()) == [[a, b]]
    match_context(first, {"observations": [b, a]})
    with pytest.raises(ValueError):
        match_context(first, {"observations": [b, {**a, "binding": "new"}]})
