from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock
from uuid import UUID

import httpx
import pytest
from app.clients.retrieval import CanonicalRetrievalClient, RetrievalClientError
from app.schemas.retrieval import HybridRetrievalRequest
from app.services.evidence import EvidenceAccessContext
from app.services.retrieval import (
    PROJECTION_VERSION,
    _authorized_projections,
    build_projections,
    calibrated_rankings,
    corpus_digest,
    fuse_rankings,
    hashed_vector,
    hybrid_search,
    projection_status,
    score_channels,
    term_frequencies,
)
from fastapi import HTTPException
from pydantic import ValidationError

FIXTURE_ROOT = Path(__file__).parent / "fixtures/retrieval"
PROJECT = "systematic-research"
SCHEMA = "canonical-evidence-v1.0.0"


def projection(
    object_id: str,
    scientific_type: str,
    text: str,
    *,
    neighbors: list[str] | None = None,
    access_class: str = "internal",
    schema: str = SCHEMA,
):
    terms = term_frequencies(text)
    return SimpleNamespace(
        object_id=UUID(object_id),
        project=PROJECT,
        access_class=access_class,
        object_schema_version=schema,
        scientific_type=scientific_type,
        content_digest=(object_id[0] * 64),
        content_text=text,
        aliases=[f"fixture:{scientific_type}:{object_id}"],
        lexical_terms=terms,
        vector=hashed_vector(terms),
        graph_neighbors=[UUID(item) for item in (neighbors or [])],
    )


def golden_corpus() -> list:
    return [
        projection(
            "11111111-1111-4111-8111-111111111111",
            "section",
            "Transaction Cost Adjusted Momentum",
            neighbors=["22222222-2222-4222-8222-222222222222"],
        ),
        projection(
            "22222222-2222-4222-8222-222222222222",
            "paragraph",
            "Short horizon momentum loses predictive value after transaction costs.",
            neighbors=[
                "11111111-1111-4111-8111-111111111111",
                "33333333-3333-4333-8333-333333333333",
            ],
        ),
        projection(
            "33333333-3333-4333-8333-333333333333",
            "equation",
            "net_return = gross_return - transaction_cost",
            neighbors=["22222222-2222-4222-8222-222222222222"],
        ),
        projection(
            "44444444-4444-4444-8444-444444444444",
            "table",
            "regime sharpe drawdown weekend 0.4 0.2",
        ),
        projection(
            "55555555-5555-4555-8555-555555555555",
            "figure",
            "Figure 2 volatility regime performance",
        ),
        projection(
            "66666666-6666-4666-8666-666666666666",
            "citation",
            "doi: 10.1000/momentum.2026 source citation",
        ),
    ]


def test_independent_semantic_retrieval_reauthorizes_and_hydrates(monkeypatch):
    from app.services import retrieval

    db = MagicMock()
    item = golden_corpus()[0]
    request = HybridRetrievalRequest(
        query="Why are dealers unwilling to supply liquidity?", project=PROJECT
    )
    access = EvidenceAccessContext("irb-offline", frozenset({PROJECT}), "internal")
    state = SimpleNamespace(projection_version=PROJECTION_VERSION)
    monkeypatch.setattr(
        retrieval, "projection_status", lambda db: (state, "corpus", False)
    )
    monkeypatch.setattr(retrieval, "_authorized_projections", lambda *args: [])
    hydrate = MagicMock(
        return_value=SimpleNamespace(
            content_digest=item.content_digest, payload={"coordinates": {}}
        )
    )
    monkeypatch.setattr(retrieval, "get_evidence_object", hydrate)
    index = MagicMock()
    index.search.return_value = {item.object_id: 0.71}
    assert not retrieval._hybrid_search(db, request, access)["hits"]
    with pytest.raises(HTTPException, match="no longer authorized"):
        retrieval._hybrid_search(db, request, access, semantic_index=index)
    hydrate.assert_not_called()
    db.scalars.return_value = [item]
    trace = {item.object_id: ""}
    result = retrieval._hybrid_search(
        db, request, access, semantic_index=index, anchor_trace=trace
    )
    assert result["hits"][0]["object_id"] == item.object_id
    assert result["hits"][0]["channel_ranks"] == {"semantic": 1}
    assert result["hits"][0]["confidence"] == 0
    assert trace[item.object_id] == "returned"
    assert result["candidate_counts"]["semantic_only"] == 1
    hydrate.assert_called_once_with(db, item.object_id, access, audit=False)
    request.query = "liquidity in 2025"
    assert not retrieval._hybrid_search(
        db, request, access, semantic_index=index, anchor_trace=trace
    )["hits"]
    assert trace[item.object_id] == "explicit_term_filter"
    request.query = "liquidity"
    hydrate.return_value.content_digest = "changed"
    with pytest.raises(HTTPException, match="no longer matches"):
        retrieval._hybrid_search(db, request, access, semantic_index=index)


def test_cross_encoder_changes_order_not_membership_or_authority(monkeypatch):
    from app.services import retrieval

    items = golden_corpus()[:2]
    first, second = [item.object_id for item in items]
    request = HybridRetrievalRequest(query="dealer liquidity", project=PROJECT, limit=1)
    access = EvidenceAccessContext("irb-offline", frozenset({PROJECT}), "internal")
    db, index, reranker = MagicMock(), MagicMock(), MagicMock()
    db.scalars.return_value = items
    index.search.return_value = {first: 0.8, second: 0.7}
    reranker.score.return_value = [-10.0, 1.2]
    state = SimpleNamespace(projection_version=PROJECTION_VERSION)
    monkeypatch.setattr(
        retrieval, "projection_status", lambda db: (state, "corpus", False)
    )
    monkeypatch.setattr(retrieval, "_authorized_projections", lambda *args: [])

    def canonical(db, key, access, audit):
        assert not audit
        item = next(i for i in items if i.object_id == key)
        return SimpleNamespace(
            content_digest=item.content_digest, payload={"coordinates": {}}
        )

    monkeypatch.setattr(retrieval, "get_evidence_object", canonical)
    trace = {first: "", second: ""}

    def run(model):
        return retrieval._hybrid_search(
            db,
            request,
            access,
            semantic_index=index,
            anchor_trace=trace,
            reranker=model,
        )

    original = run(None)
    assert trace == {first: "returned", second: "outside_result_limit"}
    revised = run(reranker)
    assert revised["shortlist_digest"] == original["shortlist_digest"]
    assert trace == {first: "outside_result_limit", second: "returned"}
    assert revised["hits"][0]["confidence"] == 0
    reranker.score.assert_called_once_with(
        request.query, [item.content_text for item in items]
    )
    for bad in ([0.5], [float("nan"), 1]):
        reranker.score.return_value = bad
        with pytest.raises(ValueError, match="cross-encoder"):
            run(reranker)


def ranked(query: str) -> list[UUID]:
    scores = score_channels(golden_corpus(), query)
    return [
        item[0]
        for item in fuse_rankings(scores, ["exact", "lexical", "vector", "graph"], 10)
    ]


def test_versioned_golden_relevance_meets_declared_thresholds() -> None:
    fixture = json.loads(
        (FIXTURE_ROOT / "golden-evaluation-v1.json").read_text(encoding="utf-8")
    )
    reciprocal_ranks = []
    recalled = 0
    by_id = {str(item.object_id): item for item in golden_corpus()}
    for case in fixture["cases"]:
        results = ranked(case["query"])
        expected = UUID(case["expected_object_id"])
        rank = results.index(expected) + 1
        reciprocal_ranks.append(1 / rank)
        recalled += int(expected in results[:3])
        assert by_id[str(expected)].scientific_type == case["expected_type"]
    assert sum(reciprocal_ranks) / len(reciprocal_ranks) >= fixture["minimum_mrr"]
    assert recalled / len(reciprocal_ranks) >= fixture["minimum_recall_at_3"]


def test_exact_identity_and_graph_assisted_channels_are_explainable() -> None:
    corpus = golden_corpus()
    target = corpus[1]
    scores = score_channels(corpus, str(target.object_id))
    assert scores["exact"][target.object_id] == 1.0
    assert corpus[0].object_id in scores["graph"]


def test_vector_channel_adds_declared_synonym_recall() -> None:
    scores = score_channels(golden_corpus(), "trend following fees")
    paragraph_id = UUID("22222222-2222-4222-8222-222222222222")
    assert paragraph_id not in scores["lexical"]
    assert scores["vector"][paragraph_id] > 0


def test_equation_identifiers_match_natural_language_terms() -> None:
    scores = score_channels(golden_corpus(), "net return transaction cost")
    equation_id = UUID("33333333-3333-4333-8333-333333333333")
    assert scores["lexical"][equation_id] > 0


def test_rrf_ties_are_deterministic_by_object_id() -> None:
    first = UUID("11111111-1111-4111-8111-111111111111")
    second = UUID("22222222-2222-4222-8222-222222222222")
    scores = {
        "exact": {second: 1.0, first: 1.0},
        "lexical": {},
        "vector": {},
        "graph": {},
    }
    assert [item[0] for item in fuse_rankings(scores, ["exact"], 2)] == [
        first,
        second,
    ]


def test_calibrated_ranking_prioritizes_query_coverage() -> None:
    corpus = golden_corpus()
    scores = score_channels(
        corpus,
        "Does momentum retain predictive value after transaction costs?",
    )

    results = calibrated_rankings(
        corpus,
        scores,
        ["exact", "lexical", "vector", "graph"],
        "Does momentum retain predictive value after transaction costs?",
        10,
    )

    assert results[0][0] == UUID("22222222-2222-4222-8222-222222222222")
    assert results[0][2] >= 0.18


def test_anchor_diagnostics_distinguish_pool_and_filter_without_changing_order():
    corpus = golden_corpus()
    channels = ["exact", "lexical", "vector", "graph"]
    absent = UUID(int=0)
    known = UUID("22222222-2222-4222-8222-222222222222")
    for query, expected in [
        ("Does momentum retain predictive value after transaction costs?", "returned"),
        (
            "Does momentum retain predictive value after transaction costs ZQX-999?",
            "explicit_term_filter",
        ),
    ]:
        trace = {absent: "", known: ""}
        args = (corpus, score_channels(corpus, query), channels, query, 10)
        assert calibrated_rankings(*args, anchor_trace=trace) == calibrated_rankings(
            *args
        )
        assert trace == {absent: "outside_candidate_pool", known: expected}


def test_explicit_unknown_identifiers_force_abstention() -> None:
    corpus = golden_corpus()
    query = "What is the Sharpe ratio of nonexistent ZQX-999 in 2049?"
    scores = score_channels(corpus, query)

    results = calibrated_rankings(
        corpus,
        scores,
        ["exact", "lexical", "vector", "graph"],
        query,
        10,
    )

    assert results == []


def test_request_rejects_duplicate_channels_and_invalid_compatibility() -> None:
    with pytest.raises(ValidationError, match="channels must be unique"):
        HybridRetrievalRequest(query="momentum", channels=["exact", "exact"])
    with pytest.raises(ValidationError, match="schema versions are invalid"):
        HybridRetrievalRequest(
            query="momentum", compatible_schema_versions=["anything"]
        )


def test_project_access_is_denied_before_projection_query() -> None:
    access = EvidenceAccessContext(
        actor="reader",
        projects=frozenset({"allowed-project"}),
        max_access_class="internal",
    )
    with pytest.raises(HTTPException) as error:
        _authorized_projections(
            MagicMock(),
            HybridRetrievalRequest(query="momentum", project=PROJECT),
            access,
        )
    assert error.value.status_code == 403


@pytest.mark.parametrize("ranked", [False, True])
def test_access_and_compatibility_filters_are_applied_to_database_query(ranked) -> None:
    db = MagicMock()
    db.scalars.return_value.all.return_value = []
    access = EvidenceAccessContext(
        actor="reader",
        projects=frozenset({PROJECT}),
        max_access_class="internal",
    )
    _authorized_projections(
        db,
        HybridRetrievalRequest(
            query="momentum",
            project=PROJECT,
            compatible_schema_versions=[SCHEMA],
            scientific_types=["table"],
        ),
        access,
        ranked_pool=ranked,
    )
    statement = db.scalars.call_args.args[0]
    from app.services.retrieval import _DATABASE_CANDIDATE_LIMIT

    assert statement._limit == _DATABASE_CANDIDATE_LIMIT
    assert ("ORDER BY ts_rank_cd" in str(statement)) is ranked
    parameters = statement.compile().params
    flattened = repr(parameters)
    assert "protected" not in flattened
    assert PROJECT in flattened
    assert SCHEMA in flattened
    assert "table" in flattened


def test_stale_projection_fails_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    state = SimpleNamespace(
        projection_version=PROJECTION_VERSION,
        corpus_digest="1" * 64,
    )
    monkeypatch.setattr(
        "app.services.retrieval.projection_status",
        lambda db: (state, "2" * 64, True),
    )
    with pytest.raises(HTTPException, match="stale") as error:
        hybrid_search(
            MagicMock(),
            HybridRetrievalRequest(query="momentum"),
            EvidenceAccessContext(
                actor="reader",
                projects=frozenset({PROJECT}),
                max_access_class="internal",
            ),
        )
    assert error.value.status_code == 409


def test_projection_status_detects_digest_change(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state = SimpleNamespace(corpus_digest="1" * 64)
    db = MagicMock()
    db.get.return_value = state
    monkeypatch.setattr(
        "app.services.retrieval.freshness_snapshot", lambda db: ("2" * 64, 0)
    )
    assert projection_status(db) == (state, "2" * 64, True)


def test_corpus_digest_uses_constant_time_freshness_record() -> None:
    db = MagicMock()
    row = SimpleNamespace(epoch=42, corpus_digest="4" * 64)
    db.execute.return_value.one_or_none.return_value = row

    assert corpus_digest(db) == "4" * 64
    assert db.execute.call_count == 1


def test_projection_status_detects_epoch_change_without_rehashing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state = SimpleNamespace(corpus_digest="1" * 64, source_epoch=41)
    db = MagicMock()
    db.get.return_value = state
    monkeypatch.setattr(
        "app.services.retrieval.freshness_snapshot", lambda db: ("1" * 64, 42)
    )

    assert projection_status(db) == (state, "1" * 64, True)


def test_projection_rebuild_is_atomic_and_digest_bound(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    object_id = UUID("22222222-2222-4222-8222-222222222222")
    canonical = SimpleNamespace(
        id=object_id,
        project=PROJECT,
        access_class="internal",
        object_schema_version=SCHEMA,
        content_digest="2" * 64,
        payload={
            "scientific_type": "paragraph",
            "content_text": "Momentum after transaction costs",
        },
    )
    db = MagicMock()
    monkeypatch.setattr(
        "app.services.retrieval.freshness_snapshot", lambda _: ("3" * 64, 7)
    )

    def result(rows):
        value = MagicMock()
        value.all.return_value = rows
        value.__iter__.return_value = iter(rows)
        return value

    db.execute.side_effect = [
        MagicMock(),
        MagicMock(),
        result([canonical]),
        result([]),
        result([(object_id, "fixture", "paragraph", "native-2")]),
        MagicMock(),
        result([]),
    ]
    state = build_projections(db)
    insert_call = next(
        call for call in db.execute.call_args_list if len(call.args) == 2
    )
    projection_record = insert_call.args[1][0]
    assert projection_record["object_id"] == object_id
    assert projection_record["aliases"] == [
        "fixture:paragraph:native-2",
        "native-2",
    ]
    assert projection_record["vector"] == hashed_vector(
        term_frequencies("Momentum after transaction costs")
    )
    assert state.corpus_digest == "3" * 64
    assert state.source_epoch == 7
    assert db.commit.call_count == 1


def test_projection_queries_do_not_expand_corpus_ids_into_parameters(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    object_id = UUID("22222222-2222-4222-8222-222222222222")
    canonical = SimpleNamespace(
        id=object_id,
        project=PROJECT,
        access_class="internal",
        object_schema_version=SCHEMA,
        content_digest="2" * 64,
        payload={"scientific_type": "paragraph", "content_text": "Momentum"},
    )
    db = MagicMock()
    monkeypatch.setattr(
        "app.services.retrieval.freshness_snapshot", lambda _: ("3" * 64, 7)
    )
    db.scalars.return_value.all.return_value = [canonical]
    result = MagicMock()
    result.all.return_value = []
    db.execute.return_value = result

    build_projections(db)

    select_statements = [
        call.args[0]
        for call in db.execute.call_args_list
        if call.args and getattr(call.args[0], "is_select", False)
    ]
    assert select_statements
    for statement in select_statements:
        compiled = statement.compile()
        assert object_id not in compiled.params.values()
        assert "SELECT canonical_evidence_objects.id" in str(compiled)


def test_corpus_digest_queries_do_not_expand_corpus_ids_into_parameters() -> None:
    object_id = UUID("22222222-2222-4222-8222-222222222222")
    db = MagicMock()
    objects = MagicMock()
    objects.all.return_value = [
        SimpleNamespace(
            id=object_id,
            content_digest="2" * 64,
            object_schema_version=SCHEMA,
            project=PROJECT,
            access_class="internal",
        )
    ]
    empty = MagicMock()
    empty.all.return_value = []
    freshness = MagicMock()
    freshness.one_or_none.return_value = None
    db.execute.side_effect = [freshness, objects, empty, empty]

    corpus_digest(db)

    for call in db.execute.call_args_list[1:]:
        compiled = call.args[0].compile()
        assert object_id not in compiled.params.values()
        assert "SELECT canonical_evidence_objects.id" in str(compiled)


def test_result_is_reauthorized_against_canonical_object(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    item = golden_corpus()[1]
    state = SimpleNamespace(
        projection_version=PROJECTION_VERSION,
        corpus_digest="a" * 64,
    )
    canonical = SimpleNamespace(
        content_digest=item.content_digest,
        payload={"coordinates": {"page": 2, "line_start": 10, "line_end": 11}},
    )
    monkeypatch.setattr(
        "app.services.retrieval.projection_status",
        lambda db: (state, "a" * 64, False),
    )
    monkeypatch.setattr(
        "app.services.retrieval._authorized_projections",
        lambda db, request, access: [item],
    )
    canonical_fetch = MagicMock(return_value=canonical)
    monkeypatch.setattr("app.services.retrieval.get_evidence_object", canonical_fetch)
    response = hybrid_search(
        MagicMock(),
        HybridRetrievalRequest(query="momentum"),
        EvidenceAccessContext(
            actor="reader",
            projects=frozenset({PROJECT}),
            max_access_class="internal",
        ),
    )
    assert (
        response["hits"][0]["citation"]["coordinates"]
        == canonical.payload["coordinates"]
    )
    assert response["hits"][0]["citation"]["replay_path"].endswith("/replay")
    assert response["hits"][0]["confidence"] >= 0.18
    assert response["abstained"] is False
    assert response["calibration"] == "evidence-confidence-v1"
    assert response["candidate_counts"]["bounded"] == 1
    assert response["timings_ms"]["total"] >= 0
    assert canonical_fetch.call_args.kwargs == {"audit": False}


def test_projection_digest_mismatch_fails_closed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    item = golden_corpus()[1]
    state = SimpleNamespace(
        projection_version=PROJECTION_VERSION,
        corpus_digest="a" * 64,
    )
    monkeypatch.setattr(
        "app.services.retrieval.projection_status",
        lambda db: (state, "a" * 64, False),
    )
    monkeypatch.setattr(
        "app.services.retrieval._authorized_projections",
        lambda db, request, access: [item],
    )
    monkeypatch.setattr(
        "app.services.retrieval.get_evidence_object",
        lambda *args, **kwargs: SimpleNamespace(
            content_digest="f" * 64,
            payload={"coordinates": {"page": 1, "line_start": 1, "line_end": 1}},
        ),
    )
    with pytest.raises(HTTPException, match="no longer matches"):
        hybrid_search(
            MagicMock(),
            HybridRetrievalRequest(query="momentum"),
            EvidenceAccessContext(
                actor="reader",
                projects=frozenset({PROJECT}),
                max_access_class="internal",
            ),
        )


@pytest.mark.asyncio
async def test_typed_client_sends_bearer_and_parses_search() -> None:
    token = "secret-retrieval-token-value"

    async def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["Authorization"] == f"Bearer {token}"
        return httpx.Response(
            200,
            json={
                "query": "momentum",
                "projection_version": PROJECTION_VERSION,
                "corpus_digest": "a" * 64,
                "fusion": "rrf-v1",
                "stale": False,
                "confidence": 0.0,
                "abstained": True,
                "calibration": "evidence-confidence-v1",
                "hits": [],
            },
        )

    async with CanonicalRetrievalClient(
        "http://control-plane",
        token,
        transport=httpx.MockTransport(handler),
    ) as client:
        result = await client.search(HybridRetrievalRequest(query="momentum"))
    assert result.corpus_digest == "a" * 64


@pytest.mark.asyncio
async def test_typed_client_redacts_token_from_errors() -> None:
    token = "secret-retrieval-token-value"

    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={"detail": f"failure {token}"})

    async with CanonicalRetrievalClient(
        "http://control-plane",
        token,
        transport=httpx.MockTransport(handler),
    ) as client:
        with pytest.raises(RetrievalClientError) as error:
            await client.status()
    assert token not in str(error.value)
    assert "[REDACTED]" in str(error.value)


def test_openapi_exposes_authenticated_retrieval_surface() -> None:
    from app.main import app

    fixture = json.loads(
        (FIXTURE_ROOT / "openapi-surface-v1.json").read_text(encoding="utf-8")
    )
    document = app.openapi()
    paths = document["paths"]
    assert {path: sorted(paths[path]) for path in fixture["routes"]} == fixture[
        "routes"
    ]
    for path, methods in fixture["routes"].items():
        for method in methods:
            assert paths[path][method]["security"] == [{fixture["security_scheme"]: []}]
    schema = document["components"]["schemas"][fixture["schema"]]
    assert sorted(schema["required"]) == fixture["required_fields"]


def test_migration_owns_only_rebuildable_projection_tables() -> None:
    migration = (
        Path(__file__).parents[1]
        / "alembic/versions/e7a1c4d83b20_add_hybrid_retrieval.py"
    ).read_text(encoding="utf-8")
    assert "evidence_retrieval_projections" in migration
    assert "evidence_retrieval_states" in migration
    assert 'down_revision: str | None = "d6f9b2e53a70"' in migration
    assert "canonical_evidence_objects" in migration
    assert '"canonical_identity_aliases"' in migration
    assert 'server_default=sa.text("now()")' in migration


def test_ri011_migration_adds_transactional_freshness_and_indexes() -> None:
    migration = (
        Path(__file__).parents[1]
        / "alembic/versions/f1a6c8d42e70_optimize_retrieval_latency.py"
    ).read_text(encoding="utf-8")

    assert "evidence_corpus_freshness" in migration
    assert "FOR EACH STATEMENT" in migration
    assert "source_epoch" in migration
    assert "ix_retrieval_projection_content_fts" in migration
    assert 'postgresql_using="gin"' in migration


def test_capacity_exhaustion_fails_fast(monkeypatch: pytest.MonkeyPatch) -> None:
    capacity = SimpleNamespace(acquire=lambda timeout: False, release=lambda: None)
    monkeypatch.setattr("app.services.retrieval._SEARCH_CAPACITY", capacity)
    with pytest.raises(HTTPException, match="capacity") as error:
        hybrid_search(
            MagicMock(),
            HybridRetrievalRequest(query="momentum"),
            EvidenceAccessContext(
                actor="reader",
                projects=frozenset({PROJECT}),
                max_access_class="internal",
            ),
        )
    assert error.value.status_code == 503
