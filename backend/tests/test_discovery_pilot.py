import pytest
from benchmarks.discovery_pilot import FIXTURE, TOPICS, VERSION, assemble, mask


def sample():
    data = {"seed": "test", "fixture": FIXTURE, "version": VERSION, "topics": {}}
    for key, (_, query, *expanded) in TOPICS.items():
        data["topics"][key] = {
            "query": query,
            "runs": [
                {"query": q, "ids": [str(i), "3", "4"]}
                for i, q in enumerate([query, *expanded])
            ],
            "docs": {
                str(i): {"text": f"passage {i}", "digest": "private"} for i in range(5)
            },
        }
    packet, index = mask(data)
    assert "private" not in str(packet)
    return data, {
        "packet_digest": packet["packet_digest"],
        "reviews": [
            {
                "id": label,
                "ratings": {"relevance": "select" if ids == ["4"] else "unclear"},
                "reason": "test",
            }
            for label, (_, ids) in index.items()
        ],
    }


def test_paired_arms():
    data, review = sample()
    result = assemble(data, review)
    assert len(result["jobs"]) == 12
    assert len({job["instructions"] for job in result["jobs"].values()}) == 1
    expected = {
        "current": ["0", "3", "4"],
        "expanded": ["0", "1", "2"],
        "model_only": [],
        "curated": ["4"],
    }
    for uid, job in result["jobs"].items():
        assert "arm" not in job
        assert [p["object_id"] for p in job["evidence"]] == expected[
            result["private_mapping"][uid]["arm"]
        ]


def test_no_fabricated_curated_control():
    data, review = sample()
    for row in review["reviews"]:
        row["ratings"]["relevance"] = "unclear"
    assert not assemble(data, review)["jobs"]
    for row in review["reviews"]:
        row["ratings"]["relevance"] = "select"
    with pytest.raises(ValueError, match="three"):
        assemble(data, review)


def test_incomplete_or_changed_evidence():
    data, review = sample()
    with pytest.raises(ValueError, match="one rating"):
        assemble(data, {**review, "reviews": review["reviews"][:-1]})
    data["topics"]["R5"]["docs"]["0"]["text"] = "changed"
    with pytest.raises(ValueError, match="snapshot"):
        assemble(data, review)
