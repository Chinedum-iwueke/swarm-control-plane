"""Append-only assistance reports and receipt-backed experiment recall."""

from typing import Literal, get_args
from uuid import UUID

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import String, and_, cast, or_, select
from sqlalchemy.orm import load_only

from app.models.alpha_campaign import (
    AlphaCampaignAttempt,
    AlphaCampaignEvent,
)
from app.models.alpha_discovery import (
    AlphaDiscoveryCycle as Cycle,
)
from app.models.alpha_discovery import (
    AlphaDiscoveryEvent as DiscoveryEvent,
)
from app.models.alpha_discovery import (
    AlphaResearchMandate as Mandate,
)
from app.services.graph import digest_document

ASSISTED = "research_intervention_recorded"
CONSUMED = "execution_task_consumed"
HEX = r"^[0-9a-f]{64}$"
DiscoveryCheck = Literal[
    "verify_field_availability",
    "check_point_in_time_alignment",
    "justify_numerical_choices",
    "define_replay_and_rounding",
    "check_support_and_partition_lengths",
    "specify_rival_and_discriminator",
    "verify_delivery_capacity",
]


class _Report(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    intervention_id: UUID
    stage: Literal[
        "discovery",
        "method",
        "representation",
        "engineering",
        "review",
        "execution",
        "publication",
        "memory",
    ]
    kind: Literal[
        "clarification",
        "scientific_correction",
        "implementation_repair",
        "infrastructure_recovery",
        "manual_reconciliation",
    ]
    reason: str = Field(min_length=10, max_length=1000)
    change: str = Field(min_length=10, max_length=1000)
    before_digest: str = Field(pattern=HEX)
    after_digest: str = Field(pattern=HEX)
    operator_seconds: int = Field(strict=True, ge=1)
    task_id: UUID | None = None
    expected_plan_digest: str | None = Field(default=None, pattern=HEX)
    expected_attempt: int | None = Field(default=None, ge=0, strict=True)
    discovery_check: DiscoveryCheck | None = None
    regression_test: str | None = Field(default=None, min_length=3, max_length=300)
    test_receipt_digest: str | None = Field(default=None, pattern=HEX)

    @model_validator(mode="after")
    def distinct_snapshots(self):
        bound = (
            self.expected_plan_digest is not None or self.expected_attempt is not None
        )
        if bound and not (
            self.task_id
            and self.expected_plan_digest
            and self.expected_attempt is not None
            and self.test_receipt_digest
            and self.regression_test
        ):
            raise ValueError(
                "Bound corrections need task, plan, attempt and regression evidence."
            )
        if self.discovery_check and not (
            self.task_id and self.test_receipt_digest and self.regression_test
        ):
            raise ValueError("A reminder requires a task and regression evidence.")
        if self.before_digest == self.after_digest:
            raise ValueError("report distinct before and after evidence")
        return self


class Intervention(_Report):
    expected_campaign_digest: str = Field(pattern=HEX)
    source_candidate_id: UUID
    source_candidate_digest: str = Field(pattern=HEX)


class DiscoveryIntervention(_Report):
    expected_handoff_rejection: str | None = Field(default=None, pattern=HEX)
    mandate_id: UUID
    expected_mandate_digest: str = Field(pattern=HEX)
    expected_cycle_digest: str = Field(pattern=HEX)
    discovery_stage: Literal["intelligence", "hypothesis", "representation", "data_admission"]
    stage: Literal["discovery", "representation"]
    task_id: UUID
    expected_attempt: int = Field(ge=0, strict=True)
    expected_plan_digest: str = Field(pattern=HEX)
    regression_test: str = Field(min_length=3, max_length=300)
    test_receipt_digest: str = Field(pattern=HEX)


def _failed_admission(db, task_id, lock):
    from app.models import Task
    from app.models.alpha_discovery import AlphaCandidateDataAdmission as Admission, AlphaDiscoveryCandidate as Candidate

    contract = Task.input_contract
    query = (
        select(Task.id, Task.task_number, Task.task_type, Task.status, Task.attempt_count,
               Task.plan_digest, Cycle.id.label("cycle_id"), Cycle.cycle_digest,
               Cycle.mandate_id, Mandate.mandate_digest, Mandate.mandate_key,
               Mandate.objective.label("mandate_objective"), Candidate.question,
               Candidate.candidate_digest, Admission.record_digest.label("admission_digest"))
        .select_from(Task)
        .join(Admission, Admission.task_id == Task.id)
        .join(Candidate, Candidate.id == Admission.candidate_id)
        .join(Cycle, Cycle.id == Candidate.cycle_id)
        .join(Mandate, Mandate.id == Cycle.mandate_id)
        .where(Task.id == task_id, Task.status == "failed", Admission.status == "failed",
               Task.task_type == "alpha_data_admission", Task.project == "bulletproof_bt",
               Task.created_by == "alpha-continuous-director", Task.plan_digest.is_not(None),
               Task.approval_policy["kind"].astext == "canonical_research_mandate",
               Task.approval_policy["mandate_digest"].astext == Mandate.mandate_digest,
               contract["candidate_id"].astext == cast(Candidate.id, String),
               contract["candidate_digest"].astext == Candidate.candidate_digest,
               contract["catalog_receipt_digest"].astext == Admission.catalog_receipt_digest,
               Cycle.status == "rejected", Cycle.phase == "complete", Cycle.campaign_id.is_(None))
    )
    if lock:
        query = query.with_for_update(of=(Task, Admission, Candidate, Cycle), skip_locked=True)
    row = db.execute(query).mappings().one_or_none()
    if row:
        return dict(row, binding_scope="discovery", discovery_stage="data_admission",
                    handoff_rejection=row["admission_digest"])


def _discovery_binding(db, task_id, *, lock=False):
    from app.models import Task

    contract = Task.input_contract
    stage = contract["stage"].astext
    receipt = Cycle.research_brief["investigation_handoff"]
    stages = {
        "intelligence": ("intelligence_synthesis", Cycle.intelligence_task_id),
        "hypothesis": ("hypothesis_generation", Cycle.hypothesis_task_id),
        "representation": ("representation_selection", Cycle.representation_task_id),
    }
    # Read only identity fields, never the (potentially large) research context.
    query = (
        select(
            Task.id,
            Task.task_number,
            Task.task_type,
            Task.status,
            Task.attempt_count,
            Task.plan_digest,
            stage.label("discovery_stage"),
            Cycle.id.label("cycle_id"),
            Cycle.cycle_digest,
            (Cycle.status == "rejected").label("closed_assessment"),
            receipt["receipt_digest"].astext.label("assessment_digest"),
            Cycle.mandate_id,
            Mandate.mandate_digest,
            Mandate.mandate_key,
            Mandate.objective.label("mandate_objective"),
            Cycle.context["founder_research_idea"]["idea"].astext.label("question"),
            Cycle.context["founder_research_idea"]["idea_digest"].astext.label(
                "founder_idea_digest"
            ),
        )
        .select_from(Task)
        .join(Cycle, contract["cycle_id"].astext == cast(Cycle.id, String))
        .join(Mandate, Mandate.id == Cycle.mandate_id)
        .where(
            Task.id == task_id,
            or_(
                Task.status == "failed",
                and_(
                    Task.status == "succeeded",
                    stage == "representation",
                    Cycle.next_action == "review_invalid_representation_output",
                ),
                and_(
                    Task.status == "succeeded",
                    stage == "intelligence",
                    or_(Cycle.next_action == "repair_discovery_evidence_access",
                        Cycle.status == "rejected"),
                ),
            ),
            Task.task_type == "alpha_discovery",
            Task.project == "systematic-research",
            Task.created_by == "alpha-continuous-director",
            Task.approval_policy["kind"].astext == "canonical_research_mandate",
            Task.approval_policy["mandate_digest"].astext == Mandate.mandate_digest,
            contract["mandate_id"].astext == cast(Mandate.id, String),
            contract["mandate_digest"].astext == Mandate.mandate_digest,
            Cycle.campaign_id.is_(None),
            or_(
                and_(Cycle.status == "needs_attention", or_(*(
                    and_(stage == name, Cycle.phase == phase, pointer == Task.id)
                    for name, (phase, pointer) in stages.items()
                ))),
                and_(
                    Cycle.status == "rejected", Cycle.phase == "complete",
                    Task.status == "succeeded", stage == "intelligence",
                    Cycle.intelligence_task_id == Task.id,
                    Cycle.hypothesis_task_id.is_(None), Cycle.representation_task_id.is_(None),
                    receipt["assessment_task"].astext == str(task_id),
                    receipt["summary"]["status"].astext == "insufficient",
                ),
            ),
        )
    )
    if lock:
        query = query.with_for_update(of=(Task, Cycle), skip_locked=True)
    row = db.execute(query).mappings().one_or_none()
    if not row:
        admission = _failed_admission(db, task_id, lock)
        if admission:
            return admission
    if not row or not row["plan_digest"]:
        raise HTTPException(
            409, "No current failed discovery binding. Re-inspect the task."
        )
    binding = {"binding_scope": "discovery", **row}
    closed = binding.pop("closed_assessment")
    assessment_digest = binding.pop("assessment_digest")
    if row["status"] == "succeeded":
        conditions = [DiscoveryEvent.event_type == "discovery_evidence_access_blocked"]
        if row["discovery_stage"] == "representation":
            conditions = [DiscoveryEvent.event_type == "representation_output_rejected"]
        elif closed:
            if not assessment_digest:
                raise HTTPException(409, "Missing assessment receipt.")
            conditions = [
                DiscoveryEvent.event_type == "discovery_investigation_assessed",
                DiscoveryEvent.payload["status"].astext == "insufficient",
                DiscoveryEvent.payload["receipt_digest"].astext == assessment_digest,
            ]
        rejection = db.scalar(
            select(DiscoveryEvent.event_digest).where(
                DiscoveryEvent.mandate_id == row["mandate_id"],
                DiscoveryEvent.cycle_id == row["cycle_id"],
                *conditions,
                DiscoveryEvent.payload["task_id"].astext == str(task_id),
            ).order_by(DiscoveryEvent.sequence.desc()).limit(1)
        )
        if not rejection:
            raise HTTPException(409, "Missing controller rejection for this task.")
        binding["handoff_rejection"] = rejection
    return binding


def record_discovery_intervention(db, cycle_id, report: DiscoveryIntervention):
    from app.services.alpha_discovery import _event

    # Serialize retries with the mandate event chain, before checking current state.
    mandate = db.scalar(
        select(Mandate)
        .options(load_only(Mandate.id))
        .where(
            Mandate.id == report.mandate_id,
            Mandate.mandate_digest == report.expected_mandate_digest,
        )
        .with_for_update()
    )
    if not mandate:
        raise HTTPException(409, "Mandate binding changed.")
    body = dict(
        report.model_dump(mode="json", exclude_none=True),
        binding_scope="discovery",
        cycle_id=str(cycle_id),
        task_type="alpha_data_admission" if report.discovery_stage == "data_admission" else "alpha_discovery",
    )
    existing = db.scalar(
        select(DiscoveryEvent).where(
            DiscoveryEvent.mandate_id == mandate.id,
            DiscoveryEvent.event_type == ASSISTED,
            DiscoveryEvent.payload["intervention_id"].astext
            == str(report.intervention_id),
        )
    )
    if existing:
        if existing.payload != body:
            raise HTTPException(
                409, "Intervention identity already has a different report."
            )
        return existing
    task = _discovery_binding(db, report.task_id, lock=True)
    if (
        task["cycle_id"] != cycle_id
        or task.get("handoff_rejection") != report.expected_handoff_rejection
        or task["mandate_id"] != mandate.id
        or task["cycle_digest"] != report.expected_cycle_digest
        or task["discovery_stage"] != report.discovery_stage
        or (report.stage == "representation")
        != (report.discovery_stage == "representation")
        or task["attempt_count"] != report.expected_attempt
        or task["plan_digest"] != report.expected_plan_digest
    ):
        raise HTTPException(
            409, "Discovery lineage, plan or attempt changed. Re-inspect."
        )
    cycle = db.get(Cycle, cycle_id, options=[load_only(Cycle.id)])
    event = _event(db, mandate, ASSISTED, body, cycle, actor="orchestrator-reported")
    db.flush()
    return event


def task_binding(db, task_id, *, lock=False):
    from app.models import Task
    from app.models.alpha_campaign import AlphaCampaign

    query = (
        select(
            Task.id,
            Task.task_number,
            Task.task_type,
            Task.status,
            Task.attempt_count,
            Task.plan_digest,
            Task.input_contract["source_candidate_id"].astext.label("source_id"),
            Task.input_contract["candidate_id"].astext.label("candidate_id"),
            AlphaCampaign.id.label("campaign_id"),
            AlphaCampaign.campaign_digest,
            AlphaCampaign.campaign_key,
            AlphaCampaign.specification["research_queue"].label("queue"),
        )
        .select_from(Task)
        .join(
            AlphaCampaign,
            Task.approval_policy["campaign_digest"].astext
            == AlphaCampaign.campaign_digest,
        )
        .where(Task.id == task_id)
    )
    if lock:
        query = query.with_for_update(of=Task, read=True, skip_locked=True)
    row = db.execute(query).mappings().one_or_none()
    if not row and not lock:
        return _discovery_binding(db, task_id)
    if not row:
        raise HTTPException(
            409, "Campaign task missing, busy or unbound. Check the task UUID."
        )
    data = dict(row)
    source_id = data.pop("source_id")
    candidate_id = data.pop("candidate_id")
    sources = [
        s
        for s in data.pop("queue") or []
        if (not source_id or s["source_candidate_id"] == source_id)
        and (
            not candidate_id
            or candidate_id
            in (s["source_candidate_id"], s.get("discovery_candidate_id"))
        )
    ]
    if len(sources) != 1:
        raise HTTPException(
            409, "No unique task-to-question binding. Do not infer one from titles."
        )
    return {
        **data,
        **{
            k: sources[0].get(k)
            for k in ("source_candidate_id", "source_candidate_digest", "question")
        },
    }


def record_intervention(db, campaign, report):
    """Caller holds the campaign lock. Reports never modify authority or science."""
    from app.services.alpha_campaign import _append_event

    if campaign.campaign_digest != report.expected_campaign_digest or not any(
        row["source_candidate_id"] == str(report.source_candidate_id)
        and row["source_candidate_digest"] == report.source_candidate_digest
        for row in campaign.specification["research_queue"]
    ):
        raise HTTPException(
            409, "Intervention does not match the frozen campaign question."
        )
    body = report.model_dump(mode="json", exclude_none=True)
    existing = db.scalar(
        select(AlphaCampaignEvent).where(
            AlphaCampaignEvent.campaign_id == campaign.id,
            AlphaCampaignEvent.event_type == ASSISTED,
            AlphaCampaignEvent.payload["intervention_id"].astext
            == str(report.intervention_id),
        )
    )
    if existing:
        if {
            k: v
            for k, v in existing.payload.items()
            if k not in ("task_type", "plan_digest")
        } != body:
            raise HTTPException(
                409, "Intervention identity already has a different report."
            )
        return existing
    if report.task_id:
        task = task_binding(db, report.task_id, lock=True)
        if (
            task["campaign_id"] != campaign.id
            or task["source_candidate_id"] != str(report.source_candidate_id)
            or (
                report.expected_plan_digest is not None
                and (
                    report.expected_plan_digest != task["plan_digest"]
                    or report.expected_attempt != task["attempt_count"]
                )
            )
        ):
            raise HTTPException(
                409,
                "Task, question, plan or attempt changed. Re-inspect before reporting.",
            )
        body.update(task_type=task["task_type"], plan_digest=task["plan_digest"])
    return _append_event(db, campaign, ASSISTED, "orchestrator-reported", body)


def publication_link(campaign, task, envelope, publication, payload):
    """A publication is not necessarily an answer to the scientific question."""
    if (
        publication["publication_state"] != "complete"
        or publication["bridge_state"] != "complete"
        or str(payload.governed_bridge_id) != publication["bridge_id"]
        or payload.expected_campaign_digest != campaign.campaign_digest
        or payload.dataset_digest != publication["dataset_digest"]
        or payload.source_commit != envelope["source_commit"]
        or envelope["task_id"] != str(task.id)
        or envelope["campaign_digest"] != campaign.campaign_digest
    ):
        raise HTTPException(409, "Incomplete or mismatched experiment lineage.")
    gates = payload.gate_report
    evaluation = envelope["trial"].get("hypothesis_evaluation") or {}
    conclusion = "unresolved"
    if (
        gates.execution_class == "qualification"
        and gates.qualification_authority is True
        and all(
            (
                gates.truth_certified,
                gates.point_in_time_valid,
                gates.reproducible,
                gates.out_of_sample_evaluated,
                gates.cost_stress_evaluated,
                gates.selection_bias_audited,
                gates.independent_review_complete,
                gates.required_trade_logging_complete,
            )
        )
        and envelope.get("qualification_authority", True) is True
        and envelope.get("execution_class", "qualification") == "qualification"
        and payload.outcome in ("negative", "positive")
        and evaluation.get("outcome") == payload.outcome
    ):
        conclusion = payload.outcome
    body = {
        "version": 1,
        "campaign_digest": campaign.campaign_digest,
        "source_candidate_id": str(payload.source_candidate_id),
        "source_candidate_digest": payload.source_candidate_digest,
        "question_digest": payload.question_digest,
        "task_id": str(task.id),
        "plan_digest": task.plan_digest,
        "attempt_key": payload.attempt_key,
        "bridge_outcome": payload.outcome,
        "source_commit": payload.source_commit,
        "dataset_digest": payload.dataset_digest,
        "envelope_digest": digest_document(envelope),
        "execution_class": gates.execution_class,
        "conclusion": conclusion,
        "execution_authority": False,
        **{
            k: publication[k]
            for k in (
                "execution_approval_id",
                "trial_id",
                "bridge_id",
                "publication_id",
                "result_id",
                "run_object_id",
                "decision_id",
                "memory_receipt_digest",
                "evidence_digests",
            )
        },
    }
    return {**body, "link_digest": digest_document(body)}


def discovery_reports(campaign_id):
    """Project the original event only through the cycle's explicit campaign link."""
    return (
        select(DiscoveryEvent)
        .join(Cycle, Cycle.id == DiscoveryEvent.cycle_id)
        .where(
            Cycle.campaign_id == campaign_id,
            Cycle.mandate_id == DiscoveryEvent.mandate_id,
            DiscoveryEvent.event_type == ASSISTED,
        )
        .order_by(DiscoveryEvent.created_at.desc(), DiscoveryEvent.id.desc())
    )


def _reminder_followup(db, queue, reports):
    from app.models.alpha_discovery import AlphaDiscoveryCandidate

    rows = []
    for source in queue:
        if not source.get("discovery_candidate_id"):
            continue
        candidate = db.get(AlphaDiscoveryCandidate, UUID(source["discovery_candidate_id"]))
        if not candidate or candidate.candidate_digest != source.get("discovery_candidate_digest"):
            continue
        record = candidate.document.get("scientific_design_evidence", {}).get("discovery_reasoning", {})
        for reminder in record.get("reminder_lineage", []):
            check = reminder["check"]
            matches = [
                event.event_digest for event in reports
                if event.payload.get("source_candidate_id") == source["source_candidate_id"]
                and event.payload.get("source_candidate_digest") == source["source_candidate_digest"]
                and event.payload.get("discovery_check") == check
                and event.event_digest != reminder["operator_report_digest"]
            ]
            rows.append({
                **reminder,
                "source_candidate_id": source["source_candidate_id"],
                "record_digest": record["record_digest"],
                "assessment": record["contrast"]["reminder_use"][check],
                "same_check_reports": matches,
            })
    return {
        "assessments": rows,
        "assessments_with_repeat_reports": sum(bool(row["same_check_reports"]) for row in rows),
        "boundary": "Author self-assessments. Same-check reports are not confirmed repeat defects. Missing reports do not prove prevention.",
    }


def campaign_ledger(db, campaign):
    events = db.scalars(
        select(AlphaCampaignEvent)
        .where(
            AlphaCampaignEvent.campaign_id == campaign.id,
            AlphaCampaignEvent.event_type.in_(
                [ASSISTED, CONSUMED, "smoke_outcome_published"]
            ),
        )
        .order_by(AlphaCampaignEvent.sequence)
    ).all()
    reports = list(reversed(db.scalars(discovery_reports(campaign.id)).all()))
    reports.extend(e for e in events if e.event_type == ASSISTED)
    links = {
        e.payload["attempt_key"]: e.payload["learning"]
        for e in events
        if e.event_type == CONSUMED and e.payload.get("learning")
    }
    attempts = db.scalars(
        select(AlphaCampaignAttempt)
        .where(AlphaCampaignAttempt.campaign_id == campaign.id)
        .order_by(AlphaCampaignAttempt.ordinal)
    ).all()
    return {
        "campaign_id": str(campaign.id),
        "campaign_digest": campaign.campaign_digest,
        "assistance": "reported" if reports else "unverified",
        "reminder_followup": _reminder_followup(db, campaign.specification["research_queue"], reports),
        "operator_seconds_reported": sum(
            e.payload["operator_seconds"] for e in reports
        ),
        "counts": {
            "selected_questions": len(campaign.specification["research_queue"]),
            "retained_attempts": len(attempts),
            "reported_interventions": len(reports),
            "linked_publications": len(links),
            "unmatched_attempts": sum(a.attempt_key not in links for a in attempts),
            "scientific_negatives": sum(
                link["conclusion"] == "negative" for link in links.values()
            ),
        },
        "interventions": [
            {"event_digest": e.event_digest, "recorded_at": e.created_at, **e.payload}
            for e in reports
        ],
        "smoke_events": [
            e.event_digest for e in events if e.event_type == "smoke_outcome_published"
        ],
        "attempts": [
            {
                "attempt_digest": a.attempt_digest,
                "outcome": a.outcome,
                "source_candidate_id": str(a.source_candidate_id),
                "question": a.question,
                "trial_count": a.trial_count,
                "failure_stage": a.failure_stage,
                "intervention_events": [
                    e.event_digest
                    for e in reports
                    if e.payload.get("source_candidate_id")
                    == str(a.source_candidate_id)
                ],
                "publication": links.get(a.attempt_key),
            }
            for a in attempts
        ],
        "execution_authority": False,
        "boundary": "Operator-reported assistance only. Missing reports do not prove autonomy. Missing links are unverified.",
    }


def correction_reminders(db):
    """One typed reminder per check. No operator prose, commands or inferred acceptance."""
    from app.models.alpha_campaign import AlphaCampaign

    event = AlphaCampaignEvent
    key = event.payload["discovery_check"].astext
    campaign = (
        select(key.label("check"), event.event_digest, event.created_at)
        .join(AlphaCampaign, AlphaCampaign.id == event.campaign_id)
        .where(
            AlphaCampaign.project == "bulletproof-bt",
            event.event_type == ASSISTED,
            key.in_(get_args(DiscoveryCheck)),
        )
    )
    discovery_key = DiscoveryEvent.payload["discovery_check"].astext
    pool = campaign.union_all(
        select(
            discovery_key, DiscoveryEvent.event_digest, DiscoveryEvent.created_at
        ).where(
            DiscoveryEvent.event_type == ASSISTED,
            discovery_key.in_(get_args(DiscoveryCheck)),
        )
    ).subquery()
    rows = db.execute(
        select(pool.c.check, pool.c.event_digest)
        .distinct(pool.c.check)
        .order_by(pool.c.check, pool.c.created_at.desc(), pool.c.event_digest)
    )
    return [{"check": check, "operator_report_digest": ref} for check, ref in rows]


def recent_lessons(db, limit=6):
    """Reserve space for contrary findings even when recent positives dominate."""
    lessons = []
    event = AlphaCampaignEvent
    for outcome in ("negative", "positive"):
        rows = db.execute(
            select(event.payload, AlphaCampaignAttempt)
            .join(
                AlphaCampaignAttempt,
                (AlphaCampaignAttempt.campaign_id == event.campaign_id)
                & (
                    AlphaCampaignAttempt.attempt_key
                    == event.payload["attempt_key"].astext
                ),
            )
            .where(
                event.event_type == CONSUMED,
                event.payload["learning"]["conclusion"].astext == outcome,
                AlphaCampaignAttempt.outcome == outcome,
            )
            .order_by(event.created_at.desc(), event.id.desc())
            .limit(limit)
        )
        for payload, attempt in rows:
            link = dict(payload["learning"])
            ref = link.pop("link_digest")
            if (
                digest_document(link) != ref
                or link["question_digest"] != attempt.question_digest
                or digest_document({"question": " ".join(attempt.question.split())})
                != attempt.question_digest
                or link["source_candidate_id"] != str(attempt.source_candidate_id)
                or link["attempt_key"] != attempt.attempt_key
                or link["bridge_id"] != str(attempt.governed_bridge_id)
                or link["conclusion"] != attempt.outcome
                or link["source_candidate_digest"] != attempt.source_candidate_digest
                or link["dataset_digest"] != attempt.dataset_digest
                or link["source_commit"] != attempt.source_commit
                or link["evidence_digests"] != attempt.evidence_digests
                or link["execution_class"] != "qualification"
            ):
                continue
            lessons.append(
                {
                    "lesson_digest": ref,
                    "question": attempt.question,
                    "outcome": outcome,
                    "attempt_digest": attempt.attempt_digest,
                    "failed_gates": attempt.gate_report.get("failed_gates", []),
                    **{
                        k: link[k]
                        for k in (
                            "dataset_digest",
                            "source_commit",
                            "publication_id",
                            "result_id",
                            "memory_receipt_digest",
                        )
                    },
                }
            )
    return lessons


def validate_recall(context, brief):
    """Verify claimed prior-result use against this cycle, never against a newer pool."""
    known = {
        item["lesson_digest"]
        for item in context.get("recent_research_memory", {}).get(
            "verified_publications", []
        )
    }
    assessments = brief.get("prior_result_assessments", [])
    if not known and not assessments:
        return
    if not isinstance(assessments, list) or not 1 <= len(assessments) <= 3:
        raise ValueError("Expected one to three assessments of delivered evidence")
    for row in assessments:
        if (
            not isinstance(row, dict)
            or not isinstance(row.get("lesson_digest"), str)
            or row["lesson_digest"] not in known
            or row.get("decision")
            not in ("adapt", "replicate", "distinguish", "not_applicable")
            or not isinstance(row.get("reason"), str)
            or len(row["reason"].strip()) < 20
        ):
            raise ValueError(
                "Invalid, duplicate or undelivered prior-result assessment"
            )
        known.remove(row["lesson_digest"])
