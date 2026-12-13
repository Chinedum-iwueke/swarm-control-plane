"""Exercise the pinned native consumer on the final serialized task, before enqueue."""
from pathlib import Path
from tempfile import TemporaryDirectory

from app.contracts.engineering_evidence import decode_engineering_evidence
from app.contracts.native_scaffold import SOURCE
from app.contracts.native_scaffold.data_requirements import preflight_evidence
from app.contracts.native_scaffold.strategy_authoring import compile_strategy_intent, scaffold_strategy_package


def campaign_authority(specification):
    boundary = specification.get("authority_boundary")
    required = {"capital", "orders", "production_promotion", "self_approval"}
    if (not isinstance(boundary, dict) or not required <= boundary.keys()
            or any(value is not False for value in boundary.values())
            or specification.get("authority") != "no_capital"
            or any(specification.get(key) is not False for key in
                   ("may_place_orders", "may_promote_live", "may_self_approve"))):
        raise ValueError("Incomplete or conflicting campaign research-only authority")
    return dict(boundary)


def verify_scaffold(contract, specification):
    source = contract["base_ref"]
    if source != SOURCE or specification["bulletproof_source_commit"] != source:
        raise ValueError("Pinned native scaffold unavailable for campaign source")
    evidence = decode_engineering_evidence(contract["evidence_context"])
    if evidence.get("authority") != campaign_authority(specification):
        raise ValueError("Native scaffold authority differs from campaign")
    try:
        plans = preflight_evidence(evidence, source_commit=source)
        if set(plans) != {"scientific", "smoke"} or any(p["status"] != "ready" for p in plans.values()):
            raise ValueError("Both native plans must be ready")
        handoff = evidence.get("accepted_method_handoff")
        if handoff is not None:
            registered = handoff["packet"]["evidence"][handoff["plan_evidence_digest"]]
            if plans != registered["validation_plans"]:
                raise ValueError("Native scaffold plans differ from reviewed plans")
        intent = compile_strategy_intent(evidence)
        with TemporaryDirectory(prefix="native-preflight-") as directory:
            return scaffold_strategy_package(Path(directory), intent)
    except (AttributeError, KeyError, TypeError, ValueError, OSError, OverflowError) as exc:
        raise ValueError(f"Native scaffold preflight rejected: {str(exc)[:200]}") from exc
