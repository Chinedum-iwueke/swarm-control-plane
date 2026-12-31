import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import disc010_memory as memory
import disc010_memory_store as store
import disc010_reason as agent
import disc010_science as science
sys.path.pop(0)


def encode(obj):
    return json.dumps(obj).encode()


@pytest.fixture
def episode(tmp_path, request):
    value = getattr(request, "param", 0.002)
    contract = dict(target_horizon_bars=2, minimum_support=40, minimum_effect=0.001,
                    lookback_bars=3, predictor_instrument="ETHUSDT", target_instrument="SOLUSDT")
    trial = dict(status="needs_independent_review", trial_digest="a"*64, contract=contract)
    report = dict(schema="disc010-assessment-v1", status="assessed", frame="5m",
                  trials=[trial], ticket={"parent": "b"*64}, execution_authority=False,
                  promotion_authority=False)
    binding = dict(parent="b"*64, assessment_hash=memory.digest(encode(report)),
                   science=agent.sha(Path(science.__file__)), policy=agent.sha(Path(agent.__file__)),
                   diagnostic_hash=science.NATIVE_SHA)
    record = dict(trial="a"*64, stance="contrary", permission="disc010_read",
                  source="approved_claim", sha256="d"*64, excerpt="Alternative explanation")
    catalog = tmp_path / "catalog"
    catalog.write_bytes(encode(dict(schema="disc010-evidence-v1", **binding,
                                    records=[record, dict(record, permission="private", sha256="e"*64)])))
    binding["catalog"] = memory.digest(catalog.read_bytes())
    records = science.catalog(catalog, binding["catalog"], binding)

    def plan(context, _):
        basis = [h["action"] for h in context["history"]]
        key = "stop" if basis else "0:reverse_pair"
        return dict(action=key, basis=basis, summary="Assess directional specificity",
                    plan=context["scientific_contract"]["plans"].get(key))

    def measure(request, _):
        return dict(**request, scope="descriptive_exploration_only",
                    measurement=dict(reverse=dict(support=42 if value is not None else 0, mean_signed_return=value),
                                     cutoff=0.002))

    path = tmp_path / "session"
    assert agent.session(path, binding, report, lambda: True, lambda: True,
                         plan, measure, records=records) == "stopped"
    state = json.loads(path.read_bytes())

    def publish(*, investigator="author", approved=True, sample="f"*64, raw=False, expires=200):
        review = encode(dict(version="disc010-review-v1", checkpoint=memory.digest(encode(state)),
                             sample=sample, trial="a"*64, reviewer="reviewer",
                             decision="accept_observation", prerequisites=["returns"],
                             limitation="Directional specificity not established.", expires_at=expires))
        inputs = dict(
            checkpoint=encode(state), assessment=encode(report), review=review,
            investigator=investigator, now=100,
            approved_reviews={memory.digest(review)} if approved else set(),
            catalog_path=catalog, allowed_catalogs={binding["catalog"]})
        return inputs if raw else memory.reviewed_observation(**inputs)

    return state, publish


def test_reviewed_negative_transfer(episode):
    state, publish = episode
    parent = publish()
    before = memory.identity(parent)
    contract = parent["contract"]
    args = dict(approved_memories={before}, now=150, frame="5m", available={"returns"},
                allowed_catalogs={state["binding"]["catalog"]}, sample="1"*64,
                contract=contract, prior_look_ids=[])
    child = memory.recall(parent, **args)
    assert child["relation"] == "replication_candidate"
    assert child["observations"][0]["outcome"] == "supports_rival"
    assert child["counterevidence"] == ["d"*64]
    assert "Alternative explanation" not in json.dumps(parent)
    assert not child["execution_authority"] and not child["promotion_authority"]
    child["observations"][0]["outcome"] = "edited"
    child["counterevidence"].clear()
    assert memory.recall(parent, **dict(args, sample=parent["sample"]))["relation"] == "duplicate"
    repeat = memory.recall(parent, **dict(args, prior_look_ids=[child["look_id"]]*2))
    assert repeat["relation"] == "duplicate" and repeat["prior_looks"] == 1
    variant = memory.recall(parent, **dict(args, contract=dict(contract, lookback_bars=8)))
    assert variant["relation"] == "timing_variant"
    for override in [dict(now=200), dict(frame="1h"), dict(available=set()),
                     dict(approved_memories=set()), dict(allowed_catalogs=set()),
                     dict(contract=dict(contract, minimum_support=10))]:
        assert memory.recall(parent, **dict(args, **override)) is None
    assert memory.identity(parent) == before


@pytest.mark.parametrize("episode,outcome", [(0.0001, "supports_primary"),
                                             (None, "inconclusive")], indirect=["episode"])
def test_preserve_descriptive_verdict(episode, outcome):
    _, publish = episode
    assert publish()["observations"][0]["outcome"] == outcome


def test_reject_self_review_or_untrusted_review(episode):
    _, publish = episode
    with pytest.raises(ValueError, match="scope"):
        publish(investigator="reviewer")
    with pytest.raises(ValueError, match="unapproved"):
        publish(approved=False)


@pytest.fixture
def indexed(episode, tmp_path):
    _, publish = episode
    original = store.Sample(population="0"*64, snapshot="1"*64, start=10, end=50)
    child = store.Sample(population="0"*64, snapshot="2"*64, start=50, end=90)
    inputs = publish(sample=original.key, raw=True)
    path = tmp_path / "observations.sqlite"
    with store.ledger(path) as db:
        with pytest.raises(ValueError, match="different sample"):
            store.publish(db, sample=child, **inputs)
        pin = store.publish(db, sample=original, **inputs)
        assert store.publish(db, sample=original, **inputs) == pin
    query = dict(sample=child, registry={s.key: s for s in (child, original)},
                 approved_memories={pin}, approved_reviews=inputs["approved_reviews"],
                 allowed_catalogs=inputs["allowed_catalogs"], now=150, frame="5m",
                 available={"returns"}, contract=publish()["contract"])
    return path, pin, query


def test_persistent_selection_and_revocation(indexed):
    path, pin, query = indexed
    with store.ledger(path) as db:
        first, = store.discover(db, **query)
        assert first["relation"] == "replication_candidate"
        assert first["prior_looks"] == 0 and not first["overlaps_parent"]
        assert first["observations"][0]["outcome"] == "supports_rival"
        for override in [dict(approved_reviews=set()), dict(now=200), dict(available=set()),
                         dict(allowed_catalogs=set()), dict(frame="1h")]:
            assert store.discover(db, **dict(query, **override)) == []
        assert store.record_look(db, parent_memory=pin, **query) == first
    with store.ledger(path) as db:
        with pytest.raises(ValueError, match="duplicate"):
            store.record_look(db, parent_memory=pin, **query)
        repeat, = store.discover(db, **query)
        assert repeat["prior_looks"] == 1 and repeat["relation"] == "duplicate"
        db.execute("UPDATE observations SET payload='{}'")
        db.commit()
        with pytest.raises(ValueError, match="altered"):
            store.discover(db, **query)


def test_overlap_and_snapshot_aliases(indexed):
    path, pin, query = indexed
    with store.ledger(path) as db:
        store.record_look(db, parent_memory=pin, **query)
        for start, end, expected in [(10, 50, "duplicate"), (50, 90, "duplicate"),
                                     (49, 52, "overlapping_sample"), (89, 100, "overlapping_sample"),
                                     (90, 100, "replication_candidate")]:
            new = store.Sample(population="0"*64, snapshot="3"*64, start=start, end=end)
            query["registry"][new.key] = new
            result, = store.discover(db, **dict(query, sample=new))
            assert result["relation"] == expected


def test_cannot_select_disjoint_parent_to_hide_overlap(indexed, episode):
    path, _, query = indexed
    _, publish = episode
    other = store.Sample(population="0"*64, snapshot="3"*64, start=85, end=105)
    inputs = publish(sample=other.key, raw=True)
    with store.ledger(path) as db:
        query["registry"][other.key] = other
        query["approved_memories"].add(store.publish(db, sample=other, **inputs))
        query["approved_reviews"].update(inputs["approved_reviews"])
        results = store.discover(db, **query)
        assert len(results) == 2
        assert {m["overlaps_parent"] for m in results} == {True, False}
        assert all(m["relation"] == "overlapping_sample" for m in results)


def test_concurrent_claims_count_once(indexed):
    from concurrent.futures import ThreadPoolExecutor
    path, pin, query = indexed

    def claim(_):
        with store.ledger(path) as db:
            try:
                return store.record_look(db, parent_memory=pin, **query)["relation"]
            except ValueError as exc:
                assert "duplicate" in str(exc)
                return "duplicate"

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(claim, range(2))) == ["duplicate", "replication_candidate"]


@pytest.mark.parametrize("fault", ["expired", "verdict", "basis", "receipt"])
def test_operational_failure_or_corruption_never_becomes_science(episode, fault):
    state, publish = episode
    if fault == "expired":
        state["status"] = "expired"
    elif fault == "verdict":
        state["history"][0]["verdict"] = "primary"
    elif fault == "basis":
        state["conclusion"]["basis"] = []
    else:
        state["receipts"][0]["status"] = "failed"
    with pytest.raises(ValueError):
        publish()
