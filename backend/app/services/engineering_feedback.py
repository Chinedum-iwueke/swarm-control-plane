"""Transfer findings, never an author's authority, across the scientific boundary."""
from app.contracts.engineering_findings import classify
from app.schemas.method_task import MethodTaskContract
from app.services.alpha_method_recovery import RecoveryDeferred, _remaining_policy, _review_packet_contract
from app.services.graph import digest_document as digest


def impact(proposal, fields):
    from app.contracts.scientific_obligations import inventory
    nodes, issues = inventory(proposal)
    if issues:
        raise RecoveryDeferred("invalid_scientific_inventory")
    affected = {k for k, node in nodes.items() if set(node["fields"]) & fields}
    while True:
        expanded = affected | {k for k, node in nodes.items() if set(node["requires"]) & affected}
        if expanded == affected:
            return sorted(affected)
        affected = expanded


def verify_resolution(contract, packet):
    """Changed definitions invalidate downstream obligations, never historical records."""
    from app.contracts.numerical_gate import obligations
    current = packet["proposal"]
    from app.contracts.engineering_findings import unresolved
    if unresolved(contract.evidence_catalog, current, digest):
        raise ValueError("Engineering finding still unresolved")
    if obligations(contract.proposal) != obligations(current):
        raise ValueError("Numerical obligations changed without separate authorization")


def observation(engineering, parent, packet):
    from app.contracts.engineering_evidence import decode_engineering_evidence
    failure = engineering.failure
    episode = failure["execution_evidence"]["summary"]["engineering_episode"]
    entry = episode["open_findings"]
    policy = engineering.approval_policy
    handoff = decode_engineering_evidence(engineering.input_contract["evidence_context"])["accepted_method_handoff"]
    owner = classify(entry["report"], packet)
    if (engineering.status != "failed" or engineering.task_type != "engineering_mission"
            or policy["kind"] != "accepted_method_engineering"
            or engineering.parent_task_id != parent.id or policy["method_task_id"] != str(parent.id)
            or policy["campaign_digest"] != parent.approval_policy["campaign_digest"]
            or policy["method_packet_digest"] != digest(packet) or handoff["packet"] != packet
            or entry["task_id"] != str(engineering.id)
            or entry["contract_digest"] != digest(engineering.input_contract)
            or not entry["receipt"] or entry["receipt"] != episode["terminal_receipt_id"]
            or episode["stage"] != "author" or episode["status"] != "blocked"
            or failure["error_category"] != "engineering_episode_upstream_" + owner):
        raise ValueError("Unverified engineering feedback")
    return owner, entry


def feedback_contract(db, campaign, parent, result, engineering, now):
    from app.services.alpha_method_tasks import require_current_method_authority, verified_method_result
    from app.models.alpha_discovery import AlphaResearchMandate
    from app.schemas.alpha_discovery import AcceptedRequirementsSuccessor
    from app.contracts.engineering_findings import AuthorOutcome
    require_current_method_authority(db, engineering)
    contract = MethodTaskContract.model_validate(parent.input_contract)
    if (result != verified_method_result(parent)
            or campaign.campaign_digest != parent.approval_policy["campaign_digest"]):
        raise ValueError("Stale engineering parent")
    owner, entry = observation(engineering, parent, result["review_packet"])
    if owner != "method":
        raise RecoveryDeferred("requires_" + owner)
    mandate = db.get(AlphaResearchMandate, contract.mandate_id)
    scope = AcceptedRequirementsSuccessor.model_validate(mandate.specification["accepted_requirements_successor"])
    permission = scope.review_repair
    ref = contract.dependencies.get("handoff_review_repair")
    notice = contract.evidence_catalog.get(ref, {})
    if (not permission or not permission.engineering_feedback or digest(notice) != ref
            or notice["handoff_digest"] != scope.handoff_digest
            or notice["authority"] != permission.model_dump(mode="json")
            or contract.policy.deadline_only or contract.diagnostic != "requirements_feasibility_v1"):
        raise RecoveryDeferred("engineering_feedback_not_authorized")
    findings = AuthorOutcome.model_validate(entry["report"]).findings
    fields = {item.field for item in findings if item.kind == "method"}
    if not fields or not fields <= set(contract.policy.allowed_method_fields):
        raise RecoveryDeferred("frozen_method_field")
    state = result["state"]
    policy = _remaining_policy(contract, state)
    deadline = min(state["deadline"], contract.valid_until.timestamp(),
                   parent.started_at.timestamp() + contract.policy.max_duration_seconds,
                   campaign.activated_at.timestamp() + campaign.budget["max_duration_seconds"])
    policy["max_duration_seconds"] = min(policy["max_duration_seconds"], int(deadline-now.timestamp()))
    if policy["max_duration_seconds"] < 1:
        raise RecoveryDeferred("deadline_exhausted")
    feedback = dict(entry, affected=impact(state["proposal"], fields),
                    field_digests={k:digest(state["proposal"]["method"][k]) for k in sorted(fields)})
    return _review_packet_contract(parent, result, [], contract, policy, deadline, False, None, feedback=feedback)


def route_failure(db, campaign, parent, result, engineering):
    from app.services.alpha_method_recovery import materialize_correction
    from app.services.alpha_campaign import _append_event
    from app.services.alpha_requirements_handoff import RequirementsPending
    owner, entry = observation(engineering, parent, result["review_packet"])
    detail = dict(task_id=str(engineering.id), method_task_id=str(parent.id), owner=owner,
                  receipt=entry["receipt"], findings_digest=digest(entry), execution_authority=False)
    try:
        if owner != "method":
            raise RecoveryDeferred("requires_" + owner)
        if any(v.get("schema_version") == "engineering-feedback-v1"
               for v in parent.input_contract["evidence_catalog"].values()):
            raise RecoveryDeferred("engineering_feedback_limit")
        correction = materialize_correction(db, campaign, parent, result, [], engineering=engineering)
    except RecoveryDeferred as exc:
        campaign.status = "needs_attention"
        campaign.next_action = {"data":"await_data", "runtime":"verify_numerical_runtime",
                                "authority":"await_authority_or_capacity"}.get(owner, "authorize_method_correction")
        campaign.terminal_reason = dict(category="engineering_feedback_deferred", detail=dict(detail, reason=str(exc)))
        _append_event(db, campaign, "engineering_feedback_deferred", "alpha-campaign-director", campaign.terminal_reason)
        raise RequirementsPending() from exc
    campaign.phase = "method_design"
    campaign.next_action = "await_bounded_method_correction"
    _append_event(db, campaign, "engineering_feedback_routed", "alpha-campaign-director",
                  dict(detail, correction_task_id=str(correction.id)))
    return correction
