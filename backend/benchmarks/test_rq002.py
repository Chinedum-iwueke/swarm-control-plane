from types import SimpleNamespace

import pytest
from benchmarks import rq001, rq001_review, rq002, rq002_compare
from benchmarks import rq002_context as context
from benchmarks import rq002_questions as questions


def test_blind_batches_preserve_every_pair_once():
    cards = [{"id": str(i), "passage": "text" * (i + 1)} for i in range(134)]
    groups = rq001_review.batches(cards, 4)
    assert len(groups) == 4
    assert sorted([card["id"] for group in groups for card in group]) == sorted(
        c["id"] for c in cards
    )
    assert groups == rq001_review.batches(cards, 4)
    with pytest.raises(ValueError, match="budget"):
        rq001_review.batches(cards, 5)


def test_replay_cannot_trigger_inference(tmp_path, monkeypatch):
    path = tmp_path / "missing.json"
    monkeypatch.setattr(
        rq001_review.judge, "check_runtime", lambda: pytest.fail("unexpected probe")
    )
    with pytest.raises(ValueError, match="Missing replay"):
        rq001_review.review(path, [{"id": "P001"}], replay_only=True)
    assert not path.exists()


def test_rewrite_inventory_is_disjoint_and_protects_controls():
    assert not set(questions.prompts().values()).intersection(
        q for group in rq001.CASES.values() for q in group
    )
    assert len(questions.prompts()) == 18
    assert all("2099" not in q for q in questions.prompts().values())
    with pytest.raises(ValueError, match="missing"):
        questions.validate({})
    assert (
        context.pool_query("dealer inventory price reversal")
        == "(dealer & inventory) | (inventory & price) | (price & reversal)"
    )


def test_primary_hit_survives_rewrite_and_duplicate():
    a, b, c = [{"citation": {"content_digest": k}} for k in "abc"]
    assert context.combine([a, b], [a, c]) == [a, c, b]


def test_window_order_section_scope_and_missing_neighbor():
    from uuid import UUID

    def obj(n, kind="paragraph"):
        return SimpleNamespace(
            id=UUID(int=n),
            content_digest=str(n),
            payload={
                "content_text": str(n),
                "scientific_type": kind,
                "artifact_object_id": "A",
                "coordinates": {"page": 1, "line_start": n},
                "parent_object_id": str(UUID(int=1)),
            },
        )

    section = obj(1, "section")
    first, seed, last, other = map(obj, range(2, 6))
    rows = {o.id: o for o in [section, first, seed, last, other]}
    ids = list(rows)
    hit = {"text": "3"}
    enriched, refs = context.assemble(hit, seed, ids, rows)
    assert enriched["text"] == "1\n\n2\n\n3\n\n4"
    assert [r["digest"] for r in refs] == list("1234")
    del rows[last.id]
    first.payload["parent_object_id"] = None
    assert context.assemble(hit, seed, ids, rows)[0]["text"] == "1\n\n3"
    section.payload["artifact_object_id"] = "B"
    with pytest.raises(ValueError, match="cross-document"):
        context.assemble(hit, seed, ids, rows)


def test_pooled_blinding_and_binding():
    data = {
        "version": rq001.VERSION,
        "fixture": rq001.digest(rq001.CASES),
        "corpus": "fixed",
        "epoch": 1,
        "runs": {},
        "arms": {},
    }
    for arm in rq002_compare.ARMS:
        runs = data["arms"][arm] = {}
        for route, group in rq001.CASES.items():
            for kind, q in zip(rq001.KINDS, group, strict=True):
                docs = []
                if route == "external" and kind in ("direct", "paraphrase"):
                    docs = [{"object": "private", "text": "shared"}]
                    if arm == "document":
                        docs.append({"object": "second", "text": "unique"})
                runs[route + ":" + kind] = {
                    "query": q,
                    "docs": docs,
                    "abstained": not docs,
                }
    packet, _ = rq002_compare.mask(data, "seed")
    assert len(packet["cards"]) == 2
    assert all(set(card) == {"id", "question", "passage"} for card in packet["cards"])
    labels = {
        "snapshot": rq001.digest(data),
        "packet": rq001.digest(packet),
        "grades": {
            c["id"]: 3 if c["passage"] == "unique" else 0 for c in packet["cards"]
        },
    }
    reports = rq002_compare.score(data, "seed", labels)
    assert reports["document"]["vs_baseline"] == {
        "gained": ["external:direct", "external:paraphrase"],
        "lost": [],
    }
    for arm, report in reports.items():
        for kind in ("direct", "paraphrase"):
            assert report["by_kind"][kind]["useful_queries"] == int(arm == "document")
    data["epoch"] += 1
    with pytest.raises(ValueError, match="unbound"):
        rq002_compare.score(data, "seed", labels)
    del data["arms"]["graph"]
    with pytest.raises(ValueError, match="incomplete"):
        rq002_compare.mask(data, "seed")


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
