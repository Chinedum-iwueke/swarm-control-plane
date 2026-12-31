import json
from types import SimpleNamespace
import pytest
from swarm_worker.executors import alpha_discovery as executor


def test_lossless_discovery_recovery(tmp_path):
    context = {
        "objective": "Test the original question",
        "research_intelligence": {
            "investigation": {"step": "assessment"},
            "citations": [{"text": "contrary evidence"}],
        },
        "datasets": [{"instruments": ["A"]}],
        "raw_candidates": [{"data": {"instruments": ["B"]}}],
        "lake_catalog": {
            "discovery_authority": True,
            "availability": [{"symbol": "C", "text": "detail" * 400}] * 1500
            + [{"symbol": "B"}, {"symbol": "A"}],
            "one_year_coverage_candidates": [{"instrument": "D"}],
        },
        "data_availability": {
            "panels": [{"instrument": "E", "visibility": "content_admitted"}]
        },
    }
    original = json.dumps(context)
    contract = SimpleNamespace(
        context=context,
        stage="intelligence",
        mandate_digest="a" * 64,
        maximum_candidates=2,
    )
    from swarm_worker.definition_delivery import verify_delivery

    with pytest.raises(executor.AlphaDiscoveryError, match="plans differ"):
        executor._prepare_prompt(contract, tmp_path, {"context_digest": "wrong"})
    prompt, pages = executor._prepare_prompt(contract, tmp_path)
    assert len(prompt) < 900000 and json.dumps(context) == original
    packet = json.loads(prompt.rsplit("\n", 2)[-2])
    assert packet["research_intelligence"] == context["research_intelligence"]
    assert packet["lake_catalog"]["availability"] == [{"symbol": "B"}, {"symbol": "A"}]
    assert (
        packet["data_availability"]["panels"] == context["data_availability"]["panels"]
    )
    assert packet["lake_catalog"]["one_year_coverage_candidates"] == [
        {"instrument": "D"}
    ]
    assert (
        json.loads("".join(verify_delivery(page)["fragment"] for page in pages))
        == context
    )
    assert executor._prepare_prompt(contract, tmp_path)[0] == prompt
    from pathlib import Path

    manifest = Path(pages[0]["manifest_file"])
    manifest.chmod(0o600)
    manifest.write_text("{}")
    with pytest.raises(ValueError):
        executor._prepare_prompt(contract, tmp_path)


def test_secondary_recovery_keeps_eligible_index_and_all_named_venues():
    from swarm_worker.discovery_delivery import plan_delivery

    named = [{"symbol": "Z", "venue": v} for v in ("alpha", "beta")]
    eligible = [{"instrument": "Y"}]
    context = {
        "founder_context_focus": {"named_instruments": ["Z"]},
        "lake_catalog": {
            "discovery_authority": True,
            "one_year_coverage_candidates": eligible,
            "availability": [{"symbol": "Y", "extra": "x" * 900000}] + named,
        },
    }
    packet, receipt = plan_delivery(context)
    assert not receipt["includes_eligible_detail"]
    assert packet["lake_catalog"]["one_year_coverage_candidates"] == eligible
    assert packet["lake_catalog"]["availability"] == named


def test_nonadaptive_file_transport_preserves_all_fields(tmp_path):
    context = {"objective": "test", "definitions": "abc" * 300000}
    contract = SimpleNamespace(
        context=context,
        stage="intelligence",
        mandate_digest="a" * 64,
        maximum_candidates=2,
    )
    prompt, descriptor = executor._prepare_prompt(contract, tmp_path)
    assert descriptor["schema_version"] == "definition-file-delivery-v1"
    assert len(prompt) < 900000
    executor._verify_snapshot(context, descriptor)
