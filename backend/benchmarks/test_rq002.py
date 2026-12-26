from types import SimpleNamespace

import pytest
from benchmarks import rq001_review, rq002


@pytest.mark.parametrize(
    "query",
    [
        "prices in 2099 for bitcoin",
        "does BTC lead asset returns",
        "dealer inventory price reversal",
    ],
)
def test_no_unneeded_rewrite(query):
    assert rq002.rewrite(query, [{"text": "dealer inventory price reversal"}]) is None


@pytest.mark.parametrize("fault", [None, "corpus", "permission", "project"])
def test_adaptive_search_boundaries(fault):
    access = object()
    queries = []
    q = "dealer inventory price reversal"

    def request(query):
        return SimpleNamespace(
            project="systematic-research",
            query=query,
            scientific_types=["paragraph"],
            limit=18,
            model_copy=lambda update: request(**update),
        )

    def search(db, req, actor):
        assert actor is access
        queries.append(req.query)
        later = len(queries) > 1
        doc = str(len(queries))
        return {
            "stale": False,
            "corpus_digest": "different" if later and fault == "corpus" else "snapshot",
            "hits": [
                {
                    "object_id": doc,
                    "project": "other" if later and fault == "project" else req.project,
                    "access_class": "protected"
                    if later and fault == "permission"
                    else "internal",
                    "text": q if later else "prices",
                    "scientific_type": "paragraph",
                    "channel_ranks": {"graph": 1},
                    "citation": {
                        "object_id": doc,
                        "content_digest": doc,
                        "coordinates": {"page": 4},
                    },
                }
            ],
        }

    if fault:
        with pytest.raises(ValueError):
            rq002.adaptive(None, request(q), access, search)
    else:
        result = rq002.adaptive(None, request(q), access, search)
        assert result["hits"][0]["text"] == q
        assert result["adaptive_trace"][1]["sources"][0]["graph_rank"] == 1
    assert len(set(queries)) == 2


def test_masked_review_only_adjudicates_disputed_cards(tmp_path, monkeypatch):
    cards = [{"id": k} for k in ("A", "B")]
    monkeypatch.setattr(rq001_review.judge, "read", lambda p: {"cards": cards})
    monkeypatch.setattr(rq001_review.rq001, "mask", lambda *_: ({"cards": cards}, {}))
    monkeypatch.setattr(rq001_review.rq001, "score", lambda *_: {})
    seen = []

    def review(path, batch):
        seen.append([c["id"] for c in batch])
        return [{"A": 3, "B": 1}, {"B": 1, "A": 0}, {"A": 2}][len(seen) - 1]

    monkeypatch.setattr(rq001_review, "review", review)
    result = rq001_review.adjudicate(tmp_path)
    assert seen == [["A", "B"], ["B", "A"], ["A"]]
    assert result["labels"]["grades"] == {"A": 2, "B": 1}
    assert result["utility_disagreements"] == 1
