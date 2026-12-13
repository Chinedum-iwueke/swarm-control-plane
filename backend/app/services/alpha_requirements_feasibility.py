"""Bounded native planning task, reused by exact inputs before any paid review."""
from copy import deepcopy

from sqlalchemy import select

from app.models.task import Task
from app.schemas.task import TaskCreate
from app.services.graph import digest_document as digest
from app.services.tasks import build_task, persist_new_task


def recovery_inputs_from_review(planner, reviewer, mandate, source_commit):
    """Recover the exact prospective inputs reviewed, including coverage successors.

    Rejection does not erase the reviewed window. This creates no approval and
    callers must separately authorize a new recovery contract.
    """
    from app.services.alpha_requirements_handoff import bound_review_card
    if planner.status != 'succeeded' or reviewer.status != 'succeeded':
        raise ValueError('Completed planning and review evidence required')
    evidence = planner.input_contract['feasibility_evidence']
    report = verified_report(planner, evidence, source_commit)
    selected = (reviewed_successor_inputs(report, evidence, mandate, source_commit)
                if report['status'] != 'ready' else deepcopy(evidence))
    if selected is None:
        raise ValueError('No feasible reviewed planning inputs')
    contract = reviewer.input_contract
    subject = contract['subject']
    qualification = contract['qualification']
    artifact = qualification['artifact_bundle']
    if (subject.get('review_scope') != 'scientific_requirements'
            or subject.get('source_commit') != source_commit
            or subject.get('artifact_bundle_digest') != digest(artifact)
            or subject.get('card_digest') != digest(qualification['card'])
            or qualification['card'] != bound_review_card(
                selected['discovery_candidate'], selected['dataset_bindings'])
            or artifact.get('feasibility_task_id') != str(planner.id)
            or artifact.get('native_feasibility') != report
            or artifact.get('original_window') != evidence['window']):
        raise ValueError('Requirements recovery review custody mismatch')
    package = deepcopy(selected['validation_requirements'])
    package['native_feasibility_receipt'] = dict(task_id=str(planner.id),
        report_digest=report['report_digest'], feature_history=report['feature_history'])
    if (artifact.get('validation_requirements') != package
            or any(artifact.get(key) != selected[key] for key in
                   ('window', 'dataset_bindings', 'representation_plan'))):
        raise ValueError('Requirements recovery differs from reviewed planning inputs')
    fields = ('discovery_candidate', 'representation_plan', 'dataset_bindings',
              'window', 'validation_requirements')
    return dict(schema_version='requirements-repair-inputs-v1',
        source_commit=source_commit, inputs={key: deepcopy(selected[key]) for key in fields})


def planning_task(db, campaign, producer, evidence):
    from app.contracts.scientific_packet import STORAGE_BYTES, canonical
    if len(canonical(evidence)) > STORAGE_BYTES:
        raise ValueError("Native feasibility evidence exceeds bound")
    if evidence.get("representation_plan") != producer.input_contract.get("representation_plan"):
        raise ValueError("Planning representation differs from admitted contract")
    contract = deepcopy(producer.input_contract)
    contract["feasibility_evidence"] = deepcopy(evidence)
    number = "AF-" + digest({"campaign": str(campaign.id), "parent": str(producer.id), "contract": contract})[:40]
    existing = db.scalar(select(Task).where(Task.task_number == number))
    if existing is not None:
        if existing.input_contract != contract or existing.parent_task_id != producer.id:
            raise ValueError("Native feasibility task identity conflict")
        return existing
    task = build_task(TaskCreate(
        task_number=number, project=producer.project, task_type="alpha_data_admission",
        title="Plan native smoke and scientific feasibility",
        objective="Check composed history and retained coverage before independent requirements review; no lake scan, model or execution.",
        parent_task_id=producer.id, created_by="alpha-requirements-director",
        risk_level=0, max_attempts=1, input_contract=contract,
        required_capabilities=list(producer.required_capabilities),
        allowed_machines=list(producer.allowed_machines),
        expected_outputs=["native requirements feasibility receipt"],
        acceptance_criteria=["Exact pinned source", "Separate smoke/scientific plans", "No capital authority"],
    ))
    persist_new_task(db, task)
    return task


def verified_report(task, evidence, source_commit):
    report = (task.result or {}).get("summary", {}).get("native_requirements_feasibility", {})
    if (
        report.get("schema_version") != "native-requirements-feasibility-v1"
        or report.get("source_commit") != source_commit
        or report.get("input_digest") != digest(evidence)
        or report.get("report_digest") != digest({k: v for k, v in report.items() if k != "report_digest"})
        or report.get("scientific_certification") is not False
        or report.get("execution_authority") is not False
        or report.get("status") not in {"ready", "deferred"}
        or not isinstance(report.get("reasons"), list)
    ):
        raise ValueError("Native feasibility receipt differs from immutable inputs")
    history = report.get("feature_history", {})
    outputs = history.get("outputs")
    if (not isinstance(outputs, dict) or not outputs
            or any(type(value) is not int or value < 0 for value in outputs.values())
            or history.get("minimum_prior_bars") != max(outputs.values())
            or history.get("declared_warmup_bars") != evidence["validation_requirements"]["requirements"]["feature_warmup_bars"]):
        raise ValueError("Native composed history receipt is incomplete")
    plans = report.get("validation_plans", {})
    if set(plans) != {"smoke", "scientific"}:
        raise ValueError("Separate smoke and scientific plans are required")
    for mode, plan in plans.items():
        if (plan.get("mode") != mode or plan.get("source_commit") != source_commit
                or plan.get("execution_authority") is not False
                or plan.get("plan_digest") != digest({k: v for k, v in plan.items() if k != "plan_digest"})):
            raise ValueError("Native validation plan custody differs")
    if report.get("status") == "ready" and (report.get("reasons") or any(p.get("status") != "ready" for p in plans.values()) or history["minimum_prior_bars"] > history["declared_warmup_bars"]):
        raise ValueError("Native readiness contradicts retained plans")
    if "diagnostic_request" in evidence:
        from app.services.native_diagnostics import verify_diagnostic
        diagnostic = verify_diagnostic(report.get("native_diagnostic"), evidence["diagnostic_request"],
            evidence.get("diagnostic_evidence_catalog", {}), source_commit, digest(evidence["discovery_candidate"]))
        if diagnostic["result"].get("status") == "await_engineering" and report["status"] != "deferred":
            raise ValueError("unavailable diagnostic cannot be ready")
    elif "native_diagnostic" in report:
        raise ValueError("unrequested diagnostic receipt")
    return report


def reviewed_successor_inputs(report, evidence, mandate, source_commit):
    """Return proposed inputs for review, never execution or an in-place rewrite."""
    from app.services.alpha_coverage_successor import validate_native_proposal

    proposal = report.get("coverage_successor_proposal")
    if any(str(reason).startswith("event_support:") for reason in report.get("reasons", [])):
        return None
    if not isinstance(proposal, dict) or proposal.get("status") != "proposed":
        return None
    if (report["feature_history"]["minimum_prior_bars"] > report["feature_history"]["declared_warmup_bars"]
            or not report["reasons"]
            or any(reason not in {
                "smoke:insufficient_contiguous_eligible_basket_history",
                "scientific:insufficient_contiguous_eligible_basket_history",
            } for reason in report["reasons"])):
        raise ValueError("Only coverage failures can propose a pre-review successor")
    validate_native_proposal(evidence, report["validation_plans"]["scientific"], source_commit, mandate, proposal)
    parts = proposal["scientific_plan"]["partitions"]
    successor = deepcopy(evidence)
    successor["window"] = {"start": parts["feature_warmup"]["start"], "end": parts["target_tail"]["end"]}
    successor["validation_requirements"]["coverage"] = proposal["planning_inputs"]["coverage"]
    plans = report.get("successor_validation_plans") or {}
    if set(plans) != {"smoke", "scientific"}:
        raise ValueError("Successor requires both native validation plans")
    for mode, plan in plans.items():
        if (plan.get("status") != "ready" or plan.get("reasons") != []
                or plan.get("mode") != mode or plan.get("source_commit") != source_commit
                or plan.get("execution_authority") is not False
                or plan.get("plan_digest") != digest({k: v for k, v in plan.items() if k != "plan_digest"})):
            raise ValueError("Successor validation plan is not ready or digest-bound")
    if plans["scientific"]["partitions"] != parts:
        raise ValueError("Successor validation partitions differ from proposal")
    return successor
