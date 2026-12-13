from copy import deepcopy
from types import SimpleNamespace as NS
from uuid import uuid4

import pytest

from app.contracts import numerical_gate as gate
from app.contracts.engineering_evidence import encode_engineering_evidence
from app.schemas.alpha_discovery import HandoffReviewRepair
from app.services import engineering_feedback as feedback, alpha_method_tasks as tasks
from app.services.alpha_method_recovery import RecoveryDeferred
from app.services.graph import digest_document as digest
from .test_alpha_method_tasks import fixture, ready_task
from .test_requirements_repair import fixture as requirements


def setup(monkeypatch, enabled=True):
    db, campaign, _, _, raw, mandate, _ = fixture()
    proposal, catalog = requirements()
    permission = dict(max_model_calls=32, max_tool_calls=8, max_repairs=2, max_work_units=2000000,
                      engineering_feedback=enabled)
    boundary = dict(authority=HandoffReviewRepair(**permission).model_dump(mode="json"), handoff_digest="d"*64)
    mandate.specification["accepted_requirements_successor"] = dict(review_repair=permission,
        method_task_id=str(uuid4()), coverage_task_id=str(uuid4()), handoff_digest="d"*64)
    raw.update(proposal=proposal, evidence_catalog={**catalog, digest(boundary):boundary},
               diagnostic="requirements_feasibility_v1", dependencies={"handoff_review_repair":digest(boundary)})
    raw["requirements"][gate.KEY] = gate.RULE
    field = "uncertainty_procedure"
    raw["policy"].update(allowed_method_fields=[field], max_repairs=2, max_model_calls=6)
    parent = ready_task(raw=raw)
    parent.approval_policy = dict(campaign_digest=campaign.campaign_digest)
    result = tasks.verified_method_result(parent)
    packet = result["review_packet"]
    doc = dict(accepted_method_handoff={"packet":packet})
    contract = dict(evidence_context=encode_engineering_evidence(doc))
    finding = dict(kind="method", field=field, quote=proposal["method"][field][:80],
                   observed="Synthetic interval labels disagree", verification="Check endpoints and tie semantics")
    key = uuid4()
    entry = dict(task_id=str(key), contract_digest=digest(contract), receipt="f"*64,
                 code_digest="c"*64, report=dict(outcome="blocked", findings=[finding]))
    episode = dict(open_findings=entry, terminal_receipt_id=entry["receipt"], stage="author", status="blocked")
    engineering = NS(id=key, parent_task_id=parent.id, status="failed", task_type="engineering_mission",
        input_contract=contract, approval_policy=dict(kind="accepted_method_engineering",
            campaign_digest=campaign.campaign_digest, method_packet_digest=digest(packet), method_task_id=str(parent.id)),
        failure=dict(error_category="engineering_episode_upstream_method",
                     execution_evidence=dict(summary=dict(engineering_episode=episode))))
    monkeypatch.setattr(tasks, "require_current_method_authority", lambda *_: None)
    return db, campaign, parent, result, engineering, parent.started_at


def test_method_feedback_reuses_only_remaining_authority(monkeypatch):
    args = setup(monkeypatch)
    parent, result = args[2:4]
    before = deepcopy(result)
    successor = feedback.feedback_contract(*args)
    assert before == result
    assert successor["proposal"] == result["state"]["proposal"]
    assert successor["policy"]["max_tool_calls"] == 3
    report = successor["evidence_catalog"][successor["findings_digest"]]
    assert report["schema_version"] == "engineering-feedback-v1"
    assert report["reviews"] == [] and not report["scientific_approval"]
    assert "definition.uncertainty_procedure" in report["feedback"]["affected"]
    contract = tasks.MethodTaskContract.model_validate(successor)
    packet = deepcopy(result["review_packet"])
    with pytest.raises(ValueError, match="unresolved"):
        feedback.verify_resolution(contract, packet)
    packet["proposal"]["method"]["uncertainty_procedure"] += " Explicit tie handling."
    feedback.verify_resolution(contract, packet)
    assert parent.input_contract["proposal"] != packet["proposal"]


def test_no_implicit_feedback_authority(monkeypatch):
    with pytest.raises(RecoveryDeferred, match="not_authorized"):
        feedback.feedback_contract(*setup(monkeypatch, False))


def test_wrong_packet_blocked(monkeypatch):
    args = setup(monkeypatch)
    args[4].approval_policy["method_packet_digest"] = "0"*64
    with pytest.raises(ValueError, match="Unverified"):
        feedback.feedback_contract(*args)


def test_exact_numerical_gate_rejects_drift_and_distinguishes_signed_zero():
    inventory = dict(schema_version="numerical-runtime-observation-v1", machine="x86_64",
        numpy_version="2", python_version="3", executable="/test/python", loaded_binaries=[{"sha256":"a"*64}])
    catalog = {digest(inventory):inventory}
    proposal = dict(method={"estimator":"Use inventory in "+digest(inventory),
                            "test":"X=I_7. Require Q=I_7 bit-for-bit"})
    spec = gate.obligations(proposal)
    assert spec == {"identity_qr":[7], "inventories":[digest(inventory)]}
    row = dict(dimension=7, q_bytes_equal=False, r_bytes_equal=True, solutions_equal=True,
               q_sha256="bad", r_sha256=gate.identity_digest(7))
    observation = dict(inventory, identity_qr=[row], binding=dict(source_commit="a"*40))
    assert len(gate.assess(spec, catalog, dict(observation, loaded_binaries=[]), digest)) == 2
    record = dict(schema_version=gate.VERSION, proposal_digest=digest(proposal), source_commit="a"*40,
        obligations=spec, observation=observation, issues=[], execution_authority=False, scientific_approval=False)
    packet = dict(source_commit="a"*40, proposal=proposal, requirements={gate.KEY:gate.RULE},
                  evidence={**catalog, digest(record):record})
    with pytest.raises(ValueError, match="unresolved"):
        gate.validate(packet, digest)
    row["q_bytes_equal"] = True
    packet["evidence"] = {**catalog, digest(record):record}
    with pytest.raises(ValueError, match="unresolved"):
        gate.validate(packet, digest)
    row["q_sha256"] = gate.identity_digest(7)
    packet["evidence"] = {**catalog, digest(record):record}
    gate.validate(packet, digest)
    packet["source_commit"] = "b"*40
    with pytest.raises(ValueError, match="source-bound"):
        gate.validate(packet, digest)


def test_feedback_materializes_once_and_preserves_campaign(monkeypatch):
    from app.services import alpha_campaign, alpha_method_recovery as recovery
    db, campaign, parent, result, engineering, _ = setup(monkeypatch)
    created, events = [], []
    monkeypatch.setattr(recovery, "persist_new_task", lambda db, task: created.append(task))
    monkeypatch.setattr(alpha_campaign, "_append_event", lambda db, c, kind, actor, payload: events.append(kind))
    db.scalar.side_effect = None
    db.scalar.return_value = None
    task = feedback.route_failure(db, campaign, parent, result, engineering)
    assert created == [task] and task.parent_task_id == parent.id
    assert events == ["method_correction_created", "engineering_feedback_routed"]
    assert campaign.next_action == "await_bounded_method_correction"
    assert task.approval_policy["kind"] == "bounded_method_correction"
    db.scalar.return_value = NS(payload=dict(task_id=task.id, contract=task.input_contract,
                                            contract_digest=digest(task.input_contract)))
    db.get.return_value = task
    assert recovery.recorded_successor(db, campaign, parent) is task
    assert len(created) == 1


def test_mixed_runtime_method_finding_prevents_scientific_retry(monkeypatch):
    from app.services import alpha_campaign
    from app.services.alpha_requirements_handoff import RequirementsPending
    db, campaign, parent, result, engineering, _ = setup(monkeypatch)
    entry = engineering.failure["execution_evidence"]["summary"]["engineering_episode"]["open_findings"]
    findings = entry["report"]["findings"]
    findings.append(dict(findings[0], kind="runtime"))
    engineering.failure["error_category"] = "engineering_episode_upstream_runtime"
    monkeypatch.setattr(alpha_campaign, "_append_event", lambda *_: None)
    with pytest.raises(RequirementsPending):
        feedback.route_failure(db, campaign, parent, result, engineering)
    assert campaign.next_action == "verify_numerical_runtime"
    assert campaign.status == "needs_attention"


def test_partial_correction_retains_other_findings():
    from app.contracts.engineering_findings import unresolved
    fields = {"estimator":"first", "falsification_rule":"second"}
    findings = [dict(field=k, kind="method", observed="ambiguity", verification="check") for k in fields]
    report = dict(schema_version="engineering-feedback-v1", feedback=dict(report=dict(findings=findings),
                  field_digests={k:digest(v) for k,v in fields.items()}))
    fields["estimator"] = "revised"
    pending = unresolved({digest(report):report}, {"method":fields}, digest)
    assert [p["requirement_ref"] for p in pending] == ["falsification_rule"]
