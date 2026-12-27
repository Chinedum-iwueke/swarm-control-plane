import pytest
from benchmarks import rq001 as b


@pytest.fixture
def snapshot():
    runs = {}
    for route, items in b.CASES.items():
        for kind, query in zip(b.KINDS, items, strict=True):
            docs = (
                []
                if kind == "absent"
                else [
                    {"object": "1", "text": "figure annotation"},
                    {"object": "2", "text": "mechanism and test"},
                ]
            )
            runs[route + ":" + kind] = {
                "docs": docs,
                "query": query,
                "abstained": not docs,
            }
    return {
        "version": b.VERSION,
        "fixture": b.digest(b.CASES),
        "runs": runs,
        "epoch": 1,
        "corpus": "test",
    }


def test_paired_mask_and_complete_review(snapshot):
    packet, index = b.mask(snapshot, "seed")
    assert len(index) == 24
    assert all(set(c) == {"id", "question", "passage"} for c in packet["cards"])
    grades = {
        c["id"]: 2 if c["passage"].startswith("mechanism") else 0
        for c in packet["cards"]
    }
    result = b.score(
        snapshot,
        "seed",
        {"packet": b.digest(packet), "snapshot": b.digest(snapshot), "grades": grades},
    )
    assert result["by_kind"]["direct"] == result["by_kind"]["paraphrase"]
    assert result["by_kind"]["rival"]["useful_queries"] == 6
    assert result["by_kind"]["absent"]["abstained"] == 6


@pytest.mark.parametrize(
    "fault",
    ["missing", "binding", "boolean", "duplicate", "query", "epoch", "abstention"],
)
def test_invalid_packets_fail_closed(snapshot, fault):
    packet, index = b.mask(snapshot, "seed")
    labels = {
        "packet": b.digest(packet),
        "snapshot": b.digest(snapshot),
        "grades": dict.fromkeys(index, 1),
    }
    run = next(iter(snapshot["runs"].values()))
    if fault == "missing":
        labels["grades"].popitem()
    elif fault == "binding":
        labels["packet"] = "unbound"
    elif fault == "boolean":
        labels["grades"]["P001"] = True
    elif fault == "duplicate":
        run["docs"][1] = run["docs"][0]
    elif fault == "epoch":
        snapshot["epoch"] += 1
    elif fault == "abstention":
        run["abstained"] = True
    else:
        run["query"] = "replacement"
    with pytest.raises(ValueError):
        b.score(snapshot, "seed", labels)
