from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.services.decision_journal import digest, journal, receipt

SHA = "c" * 64
PAIR = {"object_id": str(uuid4()), "content_digest": SHA}


def event(output, *, review=False, citations=None, legacy=False):
    contract = {
        "stage": "hypothesis",
        "subject_digest": SHA,
        "context": {
            "research_intelligence": {
                "citations": [PAIR] if citations is None else citations
            },
            "reviewed_observations": [{"pin": SHA}],
        },
    }
    task = SimpleNamespace(
        id=uuid4(),
        attempt_count=2,
        input_contract=contract,
        task_type="alpha_strategy_review" if review else "alpha_discovery",
    )
    agent = uuid4()
    summary = (
        {"alpha_strategy_review": output, "review_digest": digest(output)}
        if review
        else {"alpha_discovery_output": output}
    )
    result = {
        "task_attempt": 2,
        "success": True,
        "summary": summary,
        "private_log": "not published",
    }
    payload = {"result": result}
    if not legacy:
        payload.update(receipt(task, agent, result))
    return SimpleNamespace(
        id=99,
        event_type="task_completed",
        attempt_number=2,
        task_id=task.id,
        agent_id=agent,
        created_at=None,
        payload=payload,
    ), task.task_type


def test_brief_only_binds_exact_revision_and_ignores_claimed_author():
    source, kind = event(
        {
            "research_brief": {
                "disposition": {
                    "recommendation": "defer",
                    "rationale": "weak",
                    "identification_limit": "small sample",
                    "agent_id": "other",
                    "authority": True,
                },
                "evidence_pairs": [
                    PAIR,
                    dict(PAIR, content_digest="d" * 64),
                    dict(PAIR, object_id=str(uuid4())),
                    {},
                ],
            }
        }
    )
    report = journal(source, kind)
    assert report["agent_id"] == str(source.agent_id) and not report["authority"]
    assert "not published" not in str(report)
    (entry,) = report["entries"]
    assert [ref["status"] for ref in entry["evidence"]] == [
        "bound",
        "unverified",
        "unverified",
        "invalid",
    ]
    assert entry["limitations"] == "small sample"


@pytest.mark.parametrize(
    "field", ["attempt_number", "agent_id", "task_id", "result", "digest"]
)
def test_conflicts_withhold_decisions(field):
    source, kind = event({"abstention": {"reason_code": "await_data"}})
    if field == "result":
        source.payload["result"]["summary"] = {}
    elif field == "digest":
        source.payload["decision_binding"]["digest"] = "f" * 64
    else:
        setattr(source, field, 3 if field == "attempt_number" else uuid4())
    assert journal(source, kind)["status"] == "unverified"
    assert not journal(source, kind)["entries"]


def test_legacy_sources_do_not_claim_reads_or_input_bindings():
    source, kind = event(
        {
            "research_brief": {
                "disposition": {"recommendation": "reject"},
                "evidence_pairs": [PAIR],
            }
        },
        legacy=True,
    )
    source.agent_id = None
    result = journal(source, kind)
    assert result["agent_id"] is None and result["status"] == "historical"
    assert result["entries"][0]["evidence"][0]["status"] == "unverified"


def test_design_requires_candidate_citation_and_disambiguates_scope():
    choice = {
        "classification": "empirical_assumption",
        "justification": "A",
        "alternatives": ["B"],
        "limitations": "C",
        "paths": ["horizon"],
        "evidence_digests": [SHA],
    }
    candidate = {
        "candidate_key": "key",
        "horizon": "1d",
        "evidence_object_ids": [PAIR["object_id"]],
        "evidence_digests": [SHA],
        "discovery_reasoning": {
            "decisions": [choice],
            "observation_use": [
                {
                    "decision": "adapt",
                    "rationale": "D",
                    "pin": SHA,
                    "test_implication": "E",
                }
            ],
        },
    }
    citations = [PAIR, dict(PAIR, object_id=str(uuid4()))]
    output = {
        "candidates": [candidate],
        "representation_plans": [{"design_decisions": [choice]}],
    }
    use, design, plan = journal(*event(output, citations=citations))["entries"]
    assert (
        use["next_action"] == "E" and use["evidence"][0]["status"] == "observation_pin"
    )
    assert design["alternatives"] == ["B"] and "1d" in design["decision"]
    assert design["evidence"][0]["status"] == "bound"
    assert plan["evidence"][0]["status"] == "ambiguous"
    candidate["evidence_object_ids"] = [str(uuid4())]
    assert (
        journal(*event(output))["entries"][1]["evidence"][0]["status"] == "unverified"
    )


def test_review_verifies_subject_and_review_digest():
    review = {
        "verdict": "reject",
        "subject_digest": SHA,
        "rationale": "weak",
        "blockers": ["costs"],
    }
    result = journal(*event(review, review=True))
    assert result["entries"][0]["limitations"] == "costs" and not result["authority"]
    assert not journal(*event(dict(review, subject_digest="f" * 64), review=True))[
        "entries"
    ]
    source, kind = event(review, review=True, legacy=True)
    review["verdict"] = "approve"
    assert not journal(source, kind)["entries"]


def test_no_fabricated_decision_or_next_step():
    assert (
        journal(*event({"research_brief": {"mechanisms": ["example"]}}))["entries"]
        == []
    )
    (entry,) = journal(
        *event(
            {
                "abstention": {
                    "reason_code": "await_data",
                    "recovery_condition": "New data",
                }
            }
        )
    )["entries"]
    assert (
        entry["next_action"] == "New data"
        and entry["evidence"] == []
        and entry["rationale"] is None
    )


def test_proposal_has_its_own_revisions_and_rivals():
    item = {
        "title": "Test a shorter horizon",
        "mechanism": "Decay",
        "rival_explanations": ["Noise"],
        "evidence_object_ids": [PAIR["object_id"]],
        "evidence_digests": [SHA],
    }
    (entry,) = journal(*event({"candidates": [item]}))["entries"]
    assert entry["rationale"] == "Decay" and entry["alternatives"] == ["Noise"]
    assert entry["evidence"] == [{**PAIR, "status": "bound"}]
    assert entry["next_action"] is None


def test_assessment_cannot_turn_a_citation_into_a_verified_lesson():
    output = {
        "research_brief": {
            "prior_result_assessments": [
                {
                    "decision": "adapt",
                    "reason": "Different horizon",
                    "lesson_digest": SHA,
                }
            ]
        }
    }
    (entry,) = journal(*event(output))["entries"]
    assert entry["evidence"][0]["status"] == "unverified"
