from __future__ import annotations

import json
from copy import deepcopy
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import String, cast, func, select
from sqlalchemy.orm import Session, defer, load_only

from app.contracts.engineering_evidence import decode_engineering_evidence
from app.models import Agent
from app.models.alpha_campaign import (
    AlphaCampaign,
    AlphaCampaignAttempt,
    AlphaCampaignEvent,
)
from app.models.alpha_discovery import (
    AlphaCandidateDataAdmission,
    AlphaDiscoveryCandidate,
    AlphaResearchMandate,
)
from app.models.data_contract import ResearchDatasetBuild, ResearchDatasetManifest
from app.models.discovery_portfolio import (
    DiscoveryPortfolio,
    DiscoveryPortfolioCandidate,
)
from app.models.evaluator_routing import (
    EvaluationRoute,
    EvaluatorAssignment,
    EvaluatorProfile,
)
from app.models.governance import FounderNotification, TaskApproval
from app.models.lake_operations import LakeGovernanceSnapshot
from app.models.market_data_catalog import MarketDataCatalogSnapshot
from app.models.quantitative_receipt import QuantitativeProducerReceipt
from app.models.research_bridge import GovernedResearchBridge
from app.models.task import Task
from app.models.task_event import TaskEvent
from app.schemas.alpha_campaign import (
    AlphaCampaignAction,
    AlphaCampaignActivation,
    AlphaCampaignAttemptCreate,
    AlphaCampaignCreate,
    AlphaCompletedExecutionRecovery,
)
from app.schemas.evaluator_routing import EvaluationRouteCreate, ProducerIdentity
from app.schemas.task import TaskCreate
from app.services.evaluator_routing import (
    alpha_strategy_reviews_approved,
    create_route,
    require_independence,
    retry_blocked_route,
    task_producer_identity,
    validated_alpha_strategy_reviews,
)
from app.services.evaluator_routing import append_event as append_evaluation_event
from app.services.governance import (
    append_approval_event,
    consume_task_approval,
    decide_task,
)
from app.services.graph import digest_document
from app.services.tasks import (
    append_task_event,
    build_task,
    clear_lease,
    persist_new_task,
)

TERMINAL = {
    "shadow_candidate",
    "completed_no_candidate",
    "needs_attention",
    "cancelled",
}
CLAIM_BOUNDARY = (
    "ALPHA-001 coordinates no-capital research only. Bulletproof is the quantitative "
    "producer; candidate status permits prospective shadow review, never orders, "
    "capital allocation, production promotion or self-approval."
)
STRATEGY_ENGINEERING_STAGE = "G3"
STRATEGY_CORRECTION_STAGES = (
    "G4",
    "G5",
    "G6",
    "G7",
    "G8",
    "G9",
    "G10",
    "G11",
    "G12",
)
OBSOLETE_STRATEGY_ENGINEERING_STAGES = ("G2", "G")
EXECUTION_STAGES = ("E2", "E")
STRATEGY_ENGINEERING_ALLOWED_PATHS = (
    "research/hypotheses",
    "src/bt/strategy",
    "docs/hypotheses",
    "tests",
    "src/bt/governance/alpha_strategy_pipeline.py",
    "scripts/run_alpha_research_assignment.py",
)
TRUSTED_DATASET_BINDING_FIELDS = (
    "dataset_build_id",
    "dataset_digest",
    "catalog_digest",
    "manifest_digest",
    "producer_receipt_digest",
    "lake_governance_digest",
    "partition_digest",
)
STRATEGY_ENGINEERING_CONTEXT_PATHS = [
    "docs/hypothesis_strategy_generation_prompt_instructions.md",
    "docs/backtest_truth_certification.md",
    "docs/timeframe_resampler.md",
    "src/bt/governance/alpha_strategy_pipeline.py",
    "scripts/run_alpha_research_assignment.py",
]
CANONICAL_RESAMPLING_POLICY = "left_closed_left_labeled_complete_bars"
LEGACY_RESAMPLING_POLICY = "right_closed_left_labeled_complete_bars"


def now() -> datetime:
    return datetime.now(UTC)


def _canonical_resampling_policy(source: dict) -> str:
    policy = source.get("resampling_policy", CANONICAL_RESAMPLING_POLICY)
    if policy == LEGACY_RESAMPLING_POLICY:
        return CANONICAL_RESAMPLING_POLICY
    if policy != CANONICAL_RESAMPLING_POLICY:
        raise HTTPException(409, f"Unsupported research resampling policy: {policy}")
    return policy


def _append_event(
    db: Session, campaign: AlphaCampaign, kind: str, actor: str, payload: dict
) -> AlphaCampaignEvent:
    prior = db.scalar(
        select(AlphaCampaignEvent)
        .where(AlphaCampaignEvent.campaign_id == campaign.id)
        .order_by(AlphaCampaignEvent.sequence.desc())
        .limit(1)
    )
    sequence = (prior.sequence if prior else 0) + 1
    previous = prior.event_digest if prior else None
    document = {
        "campaign_id": str(campaign.id),
        "sequence": sequence,
        "event_type": kind,
        "actor": actor,
        "payload": payload,
        "previous_digest": previous,
    }
    event = AlphaCampaignEvent(
        campaign_id=campaign.id,
        sequence=sequence,
        event_type=kind,
        actor=actor,
        payload=payload,
        previous_digest=previous,
        event_digest=digest_document(document),
    )
    db.add(event)
    db.flush()
    return event


def validate_real_data_bindings(
    db: Session, payload: AlphaCampaignCreate
) -> list[dict]:
    admitted: list[dict] = []
    allowed_venues = set(payload.allowed_venues)
    allowed_instruments = {item.upper() for item in payload.allowed_instruments}
    forbidden_markers = {"synthetic", "fixture", "mock", "example", "test-data"}
    seen_builds: set = set()
    for binding in payload.dataset_bindings:
        if binding.dataset_build_id in seen_builds:
            raise HTTPException(422, "A dataset build may be bound only once.")
        seen_builds.add(binding.dataset_build_id)
        build = db.get(ResearchDatasetBuild, binding.dataset_build_id)
        manifest_record = (
            db.get(ResearchDatasetManifest, build.manifest_id) if build else None
        )
        catalog = db.get(MarketDataCatalogSnapshot, binding.catalog_id)
        lake = db.get(LakeGovernanceSnapshot, binding.lake_governance_snapshot_id)
        producer_receipt = db.get(
            QuantitativeProducerReceipt, binding.producer_receipt_id
        )
        if not all((build, manifest_record, catalog, lake, producer_receipt)):
            raise HTTPException(
                422,
                "Every real-data binding requires existing build, manifest, catalog, lake governance and Bulletproof admission records.",
            )
        manifest = manifest_record.manifest
        provider = manifest.get("provider", {})
        venue = str(provider.get("venue", "")).lower()
        identity = " ".join(
            str(provider.get(key, "")).lower() for key in ("name", "dataset", "venue")
        )
        uris = [
            str(item.get("uri", "")).lower()
            for item in manifest.get("source_objects", [])
        ]
        if venue not in allowed_venues or any(
            marker in identity for marker in forbidden_markers
        ):
            raise HTTPException(
                422,
                "Campaign data must identify an allowed live exchange and cannot be synthetic or fixture data.",
            )
        if any(any(marker in uri for marker in forbidden_markers) for uri in uris):
            raise HTTPException(
                422,
                "Campaign source URIs cannot identify synthetic, fixture or test data.",
            )
        if build.builder_repository not in {"bulletproof_bt", "bulletproof-bt"}:
            raise HTTPException(
                422, "The immutable dataset build must be produced by Bulletproof."
            )
        receipt = producer_receipt.receipt
        admission = receipt.get("result", {})
        output_columns = admission.get("output_columns")
        manifest_output_columns = manifest.get("output_columns", [])
        if (
            producer_receipt.milestone != "ALPHA-001"
            or producer_receipt.dataset_digest != build.content_digest
            or not producer_receipt.producer.startswith("bt.")
            or admission.get("evidence_class") != "live_exchange_history"
            or admission.get("admitted") is not True
            or str(admission.get("venue", "")).lower() != venue
            or str(admission.get("instrument", "")).upper() not in allowed_instruments
            or not isinstance(output_columns, list)
            or not output_columns
            or any(not isinstance(item, str) or not item for item in output_columns)
            or len(output_columns) != len(set(output_columns))
            or any(receipt.get("authority", {}).values())
        ):
            raise HTTPException(
                422,
                "Bulletproof real-data admission receipt does not match the frozen dataset or authority boundary.",
            )
        if not set(manifest_output_columns).issubset(output_columns):
            raise HTTPException(
                422,
                "Native admission output columns are incompatible with the immutable manifest.",
            )
        if provider.get("dataset") != binding.dataset_key:
            raise HTTPException(
                422, "Dataset binding key does not match its immutable manifest."
            )
        manifest_instruments = {
            str(item).upper() for item in manifest.get("instruments", [])
        }
        if not manifest_instruments or not manifest_instruments.issubset(
            allowed_instruments
        ):
            raise HTTPException(
                422, "Dataset instruments exceed the frozen campaign scope."
            )
        if lake.catalog_digest != catalog.catalog_digest:
            raise HTTPException(
                422, "Lake governance does not bind the selected market-data catalog."
            )
        partitions = {
            item["content_digest"]: item
            for item in catalog.catalog.get("partitions", [])
            if item.get("dataset_key") == binding.dataset_key
        }
        selected = [partitions.get(item) for item in binding.partition_digests]
        if any(item is None for item in selected):
            raise HTTPException(
                422,
                "A bound partition is absent from the immutable market-data catalog.",
            )
        if build.content_digest not in binding.partition_digests:
            raise HTTPException(
                422,
                "The bound catalog partitions do not contain the admitted panel digest.",
            )
        if any(
            item.get("layer") != "curated"
            or str(item.get("venue_id", "")).lower() != venue
            or item.get("duplicate_count") != 0
            or item.get("gap_count") != 0
            or item.get("access_mode") != "read_only"
            for item in selected
        ):
            raise HTTPException(
                422,
                "Campaign partitions must be curated, read-only, gap-free, duplicate-free and venue-consistent.",
            )
        available_sources = {
            item.get("source_key")
            for item in catalog.catalog.get("source_availability", [])
            if item.get("status") == "available"
        }
        if any(item.get("source_key") not in available_sources for item in selected):
            raise HTTPException(
                422, "A campaign partition lacks an available source ledger entry."
            )
        snapshot = lake.snapshot
        quality = next(
            (
                item
                for item in snapshot.get("quality_slos", [])
                if item.get("dataset_key") == binding.dataset_key
                and item.get("layer") == "curated"
            ),
            None,
        )
        entitlement = next(
            (
                item
                for item in snapshot.get("entitlements", [])
                if item.get("principal") == binding.research_principal
                and binding.dataset_key in item.get("dataset_keys", [])
                and "read" in item.get("actions", [])
                and item.get("purpose") == "research"
            ),
            None,
        )
        if quality is None or entitlement is None:
            raise HTTPException(
                422,
                "Real-data research requires a curated quality SLO and an explicit read-only research entitlement.",
            )
        admitted.append(
            {
                **binding.model_dump(mode="json"),
                "dataset_digest": build.content_digest,
                "manifest_digest": manifest_record.manifest_digest,
                "catalog_digest": catalog.catalog_digest,
                "lake_governance_digest": lake.snapshot_digest,
                "venue": venue,
                "instruments": sorted(manifest_instruments),
                "output_columns": output_columns,
                "rows": build.rows,
                "builder_commit": build.builder_commit,
                "admission_source_commit": producer_receipt.source_commit,
                "producer_receipt_digest": producer_receipt.receipt_digest,
            }
        )
    return admitted


def _bind_scientific_review(specification):
    """Apply the review floor before signing new native requirements campaigns."""
    from app.contracts.scientific_obligations import KEY, RULE
    from app.schemas.method_task import MethodTaskContract
    for request in (specification.get('method_design_requests') or {}).values():
        if request.get('diagnostic') != 'requirements_feasibility_v1':
            continue
        requirements = request['requirements']
        if requirements.get(KEY, RULE) != RULE:
            raise HTTPException(422, 'Scientific review obligations cannot be overridden.')
        request['requirements'] = {**requirements, KEY: RULE}
        try:
            MethodTaskContract.model_validate(request)
        except ValueError as exc:
            raise HTTPException(422, 'Cannot bind complete scientific review obligations.') from exc


def register_campaign(db: Session, payload: AlphaCampaignCreate) -> AlphaCampaign:
    from app.services.method_initial_investigation import require_registered_initial_reviews
    for request in (payload.method_design_requests or {}).values():
        require_registered_initial_reviews(db, request.model_dump(mode='json'))
    portfolio = db.get(DiscoveryPortfolio, payload.discovery_portfolio_id)
    if (
        portfolio is None
        or portfolio.project != payload.project
        or portfolio.status != "allocated"
        or portfolio.selected_count < 1
    ):
        raise HTTPException(
            422,
            "Campaign requires an allocated discovery portfolio with a selected inquiry.",
        )
    admitted = validate_real_data_bindings(db, payload)
    selected = db.scalars(
        select(DiscoveryPortfolioCandidate)
        .where(
            (DiscoveryPortfolioCandidate.portfolio_id == portfolio.id)
            & (DiscoveryPortfolioCandidate.selected.is_(True))
        )
        .order_by(DiscoveryPortfolioCandidate.rank)
    ).all()
    if len(selected) != portfolio.selected_count:
        raise HTTPException(
            409,
            "Discovery portfolio selection is incomplete or internally inconsistent.",
        )
    if payload.budget.max_hypotheses < len(selected):
        raise HTTPException(
            422, "Campaign hypothesis budget cannot cover its selected research queue."
        )
    specification = payload.model_dump(
        mode="json",
        exclude={"budget", "created_by", "dataset_bindings"},
        exclude_none=True,
    )
    specification["dataset_bindings"] = admitted
    for key, request in (payload.method_design_requests or {}).items():
        if request.policy.deadline_only:
            # Explicit null counters are signed, not default counted limits.
            specification['method_design_requests'][key] = request.model_dump(mode='json')
    specification["discovery_allocation_digest"] = portfolio.allocation_digest
    research_queue = []
    for item in selected:
        entry = {
            "source_candidate_id": str(item.id),
            "source_candidate_digest": item.candidate_digest,
            "question": item.question,
            "domain_key": item.domain_key,
            "rank": item.rank,
        }
        if getattr(item, "source_type", None) == "alpha_discovery_candidate":
            source = db.get(AlphaDiscoveryCandidate, item.source_id)
            if source is None or source.candidate_digest != item.source_digest:
                raise HTTPException(409, "ALPHA-004 source candidate is unavailable.")
            binding_index = source.document["dataset_binding_index"]
            binding_indices = []
            if binding_index is None:
                admission = db.scalar(
                    select(AlphaCandidateDataAdmission).where(
                        AlphaCandidateDataAdmission.candidate_id == source.id,
                        AlphaCandidateDataAdmission.status == "admitted",
                    )
                )
                if admission is None:
                    raise HTTPException(
                        409, "ALPHA-004 candidate data admission is incomplete."
                    )
                for binding in admission.dataset_bindings:
                    index = next(
                        (
                            position
                            for position, admitted_binding in enumerate(admitted)
                            if admitted_binding["dataset_build_id"]
                            == binding["dataset_build_id"]
                        ),
                        None,
                    )
                    if index is None:
                        raise HTTPException(
                            409,
                            "Admitted candidate dataset is absent from the campaign.",
                        )
                    binding_indices.append(index)
                binding_index = binding_indices[0]
            else:
                binding_indices = [int(binding_index)]
            entry["dataset_binding_index"] = int(binding_index)
            entry["dataset_binding_indices"] = binding_indices
            entry["instrument"] = source.document["data"]["instrument"]
            entry["instruments"] = source.document["data"]["instruments"]
            entry["research_timeframe"] = source.document["data"]["research_timeframe"]
            entry["resampling_policy"] = _canonical_resampling_policy(
                source.document["data"]
            )
            entry["reusable_strategy"] = source.document.get(
                "reusable_strategy_capability"
            )
            entry["representation_plan"] = source.document.get("representation_plan")
            entry["discovery_candidate_id"] = str(source.id)
            entry["discovery_candidate_digest"] = source.candidate_digest
        research_queue.append(entry)
    for entry in research_queue:
        entry["resampling_policy"] = _canonical_resampling_policy(entry)
    specification["research_queue"] = research_queue
    specification["authority_boundary"] = {
        "capital": False,
        "orders": False,
        "production_promotion": False,
        "self_approval": False,
    }
    existing = db.scalar(
        select(AlphaCampaign).where(
            (AlphaCampaign.campaign_key == payload.campaign_key)
            & (AlphaCampaign.version == payload.version)
        )
    )
    # Exact replays of historical registrations retain the original digest.
    if existing is None or any('scientific_completeness_v1' in item['requirements']
            for item in (existing.specification.get('method_design_requests') or {}).values()):
        _bind_scientific_review(specification)
    campaign_digest = digest_document(
        {
            "specification": specification,
            "budget": payload.budget.model_dump(mode="json"),
        }
    )
    if existing is not None:
        if existing.campaign_digest != campaign_digest:
            raise HTTPException(
                409, "Campaign key and version are already bound to different content."
            )
        return existing
    campaign = AlphaCampaign(
        campaign_key=payload.campaign_key,
        version=payload.version,
        project=payload.project,
        objective=payload.objective,
        discovery_portfolio_id=payload.discovery_portfolio_id,
        campaign_digest=campaign_digest,
        specification=specification,
        budget=payload.budget.model_dump(mode="json"),
        status="awaiting_activation",
        phase="approval",
        next_action="founder_activation",
        terminal_reason={},
        created_by=payload.created_by,
        heartbeat_at=now(),
    )
    db.add(campaign)
    db.flush()
    _append_event(
        db,
        campaign,
        "campaign_registered",
        payload.created_by,
        {
            "campaign_digest": campaign_digest,
            "discovery_allocation_digest": portfolio.allocation_digest,
            "dataset_digests": [item["dataset_digest"] for item in admitted],
            "authority": "no_capital",
        },
    )
    return campaign


def activate_campaign(
    db: Session, campaign: AlphaCampaign, payload: AlphaCampaignActivation
) -> None:
    if campaign.status != "awaiting_activation":
        raise HTTPException(409, "Only an awaiting campaign can be activated.")
    if campaign.campaign_digest != payload.expected_campaign_digest:
        raise HTTPException(409, "Campaign digest changed before activation.")
    requests = campaign.specification.get('method_design_requests') or {}
    for request in requests.values():
        if request['policy'].get('deadline_only'):
            from app.services.alpha_method_tasks import verify_reading_parent
            mandate = db.scalar(select(AlphaResearchMandate).where(
                AlphaResearchMandate.id == campaign.specification['research_mandate_id']).with_for_update())
            if (payload.actor != 'founder-operator' or not mandate or mandate.status != 'active'
                    or len(requests) != 1 or campaign.budget['max_hypotheses'] != 1
                    or campaign.budget['max_duration_seconds'] > 7200
                    or any(campaign.specification.get(k) for k in (
                        'method_engineering_requests', 'method_execution_preparation_requests',
                        'method_dispute_policy', 'method_escalation_assessment_requests'))
                    or db.scalar(select(AlphaCampaign.id).where(
                        AlphaCampaign.specification['research_mandate_id'].astext == str(mandate.id),
                        AlphaCampaign.activated_at.is_not(None)).limit(1))):
                raise HTTPException(409, 'Deadline recovery requires an unused single-method mandate')
            try:
                verify_reading_parent(db, request)
            except ValueError as exc:
                raise HTTPException(409, 'Deadline recovery evidence mismatch') from exc
    if (campaign.specification.get('method_design_requests') or
            campaign.specification.get('method_escalation_assessment_requests')) and payload.actor != 'founder-operator':
        raise HTTPException(403, 'Method episode commissioning requires explicit campaign activation.')
    if payload.actor == "alpha-continuous-director":
        if campaign.specification.get("execution_protocol") != "alpha004-delegated-v1":
            raise HTTPException(403, "Director activation requires ALPHA-004 protocol.")
        mandate = db.get(
            AlphaResearchMandate, campaign.specification.get("research_mandate_id")
        )
        if (
            mandate is None
            or mandate.status != "active"
            or mandate.mandate_digest
            != campaign.specification.get("research_mandate_digest")
            or not (mandate.valid_from <= now() < mandate.valid_until)
        ):
            raise HTTPException(
                403, "Weekly research mandate is absent, expired or changed."
            )
        if mandate.specification.get('campaign_activation_policy') == 'explicit_founder':
            raise HTTPException(403, 'This mandate requires explicit founder campaign activation.')
    campaign.status = "running"
    campaign.phase = "hypothesis"
    campaign.next_action = "compile_evidence_grounded_hypothesis"
    campaign.activated_at = campaign.heartbeat_at = now()
    _append_event(
        db,
        campaign,
        "campaign_activated",
        payload.actor,
        {
            "reason": payload.reason,
            "campaign_digest": campaign.campaign_digest,
            "authority": "no_capital",
        },
    )
    _ensure_execution_task(db, campaign)


def _execution_task_number(campaign: AlphaCampaign, source: dict) -> str:
    return f"A2-{str(campaign.id)[:8]}-{int(source['rank']):03d}"


def _stage_task_number(campaign: AlphaCampaign, source: dict, stage: str) -> str:
    return f"A3-{str(campaign.id)[:8]}-{int(source['rank']):03d}-{stage}"


def _execution_task(db: Session, campaign: AlphaCampaign, source: dict) -> Task | None:
    """Return the newest immutable execution contract, including a repaired successor."""
    for stage in EXECUTION_STAGES:
        task = db.scalar(
            select(Task).where(
                Task.task_number == _stage_task_number(campaign, source, stage)
            )
        )
        if task is not None:
            return task
    return None


def _retire_stale_execution_tasks(
    db: Session,
    campaign: AlphaCampaign,
    source: dict,
    *,
    qualification_task_id: UUID,
) -> list[Task]:
    """Retain but make unleaseable execution contracts with stale DATA evidence."""
    retired: list[Task] = []
    reason = (
        "Execution contract superseded because its native strategy qualification "
        "does not match the campaign's admitted DATA-002/003 evidence."
    )
    for stage in EXECUTION_STAGES:
        task = db.scalar(
            select(Task).where(
                Task.task_number == _stage_task_number(campaign, source, stage)
            )
        )
        if task is None or task.status in {"succeeded", "failed", "cancelled"}:
            continue

        approval = db.scalar(
            select(TaskApproval).where(TaskApproval.task_id == task.id)
        )
        if approval is not None and approval.status in {"pending", "approved"}:
            decide_task(
                db,
                approval,
                actor="alpha-campaign-director",
                reason=reason,
                action="reject" if approval.status == "pending" else "revoke",
            )

        stamp = now()
        task.cancel_requested_at = stamp
        task.cancel_reason = reason
        cooperative = task.status in {"leased", "in_progress", "running"}
        if not cooperative:
            from app.services.agent_context import discard_working_memory

            task.status = "cancelled"
            task.completed_at = stamp
            clear_lease(task)
            discard_working_memory(db, task.id)
        append_task_event(
            db,
            task,
            "task_cancellation_requested" if cooperative else "task_cancelled",
            reason,
            payload={
                "cooperative": cooperative,
                "campaign_id": str(campaign.id),
                "qualification_task_id": str(qualification_task_id),
                "retirement_category": "qualification_dataset_binding_mismatch",
            },
        )
        retired.append(task)

    if retired:
        _append_event(
            db,
            campaign,
            "stale_execution_contracts_retired",
            "alpha-campaign-director",
            {
                "qualification_task_id": str(qualification_task_id),
                "task_ids": [str(task.id) for task in retired],
                "task_numbers": [task.task_number for task in retired],
                "reason": "qualification_dataset_binding_mismatch",
            },
        )
    return retired


def _stage_contract(
    db: Session,
    campaign: AlphaCampaign,
    source: dict,
    *,
    stage: str,
    hypothesis_card: dict | None = None,
    card_approval: dict | None = None,
    qualification: dict | None = None,
    research_context: dict | None = None,
) -> dict:
    bindings = _source_bindings(campaign, source)
    full_native_bindings = stage == "prepare_execution" or isinstance(
        ((qualification or {}).get("artifact_bundle") or {}).get("released_execution_binding"), dict
    )
    binding = bindings[0]
    binding_instruments = [
        item.get(
            "instruments",
            [
                source.get(
                    "instrument", campaign.specification["allowed_instruments"][0]
                )
            ],
        )[0]
        for item in bindings
    ]
    question = " ".join(source["question"].split())
    return {
        "repository": "bulletproof_bt",
        "workflow": "alpha-research-execution",
        "base_ref": campaign.specification["bulletproof_source_commit"],
        "campaign_id": str(campaign.id),
        "campaign_digest": campaign.campaign_digest,
        "source_candidate_id": source["source_candidate_id"],
        "source_candidate_digest": source["source_candidate_digest"],
        "question": question,
        "question_digest": digest_document({"question": question}),
        "domain_key": source["domain_key"],
        "dataset_build_id": binding["dataset_build_id"],
        "dataset_digest": binding["dataset_digest"],
        "dataset_path": _dataset_path(db, campaign, binding),
        "memory_database": "/home/omenka/.local/state/invariance-swarm/alpha002-memory.sqlite",
        "bundle_root": "/home/omenka/.local/share/invariance-swarm/alpha002-bundles",
        "dataset_key": binding["dataset_key"],
        "dataset_bindings": [
            {
                **(item if full_native_bindings else {}),
                "dataset_build_id": item["dataset_build_id"],
                "dataset_digest": item["dataset_digest"],
                "dataset_path": _dataset_path(db, campaign, item),
                "dataset_key": item["dataset_key"],
                "instrument": item.get(
                    "instruments",
                    [
                        source.get(
                            "instrument",
                            campaign.specification["allowed_instruments"][0],
                        )
                    ],
                )[0],
                "venue": item["venue"],
                **{
                    key: item[key]
                    for key in (
                        "catalog_digest",
                        "manifest_digest",
                        "producer_receipt_digest",
                        "lake_governance_digest",
                    )
                    if key in item
                },
                **(
                    {"partition_digest": item["partition_digests"][0]}
                    if len(item.get("partition_digests", [])) == 1
                    else {}
                ),
            }
            for item in bindings
        ],
        "instrument": source.get(
            "instrument", campaign.specification["allowed_instruments"][0]
        ),
        "instruments": binding_instruments,
        "timeframe": "1m",
        "research_timeframe": source.get("research_timeframe", "1m"),
        "resampling_policy": _canonical_resampling_policy(source),
        "representation_plan": source.get("representation_plan"),
        "reusable_strategy": source.get("reusable_strategy"),
        "tier": "Tier2B",
        "max_variants": campaign.budget["max_variants_per_hypothesis"],
        "research_context": deepcopy(research_context) if research_context is not None else _research_context(db, question),
        "authority": "no_capital",
        "stage": stage,
        "venue": binding["venue"],
        "window_start": campaign.specification["execution_window_start"],
        "window_end": campaign.specification["execution_window_end"],
        **({"hypothesis_card": hypothesis_card} if hypothesis_card else {}),
        **({"card_approval": card_approval} if card_approval else {}),
        **({"qualification": qualification} if qualification else {}),
    }


def _source_bindings(campaign: AlphaCampaign, source: dict) -> list[dict]:
    indices = source.get("dataset_binding_indices")
    if indices is None:
        indices = [source.get("dataset_binding_index", 0)]
    if not isinstance(indices, list) or not indices:
        raise HTTPException(409, "Research queue has no admitted dataset bindings.")
    try:
        bindings = [
            campaign.specification["dataset_bindings"][int(item)] for item in indices
        ]
    except (IndexError, TypeError, ValueError) as exc:
        raise HTTPException(409, "Research queue dataset bindings changed.") from exc
    if len({item["dataset_build_id"] for item in bindings}) != len(bindings):
        raise HTTPException(409, "Research queue dataset bindings are duplicated.")
    primary_instrument = source.get("instrument")
    if primary_instrument:
        primary_bindings = [
            item
            for item in bindings
            if primary_instrument in item.get("instruments", [])
        ]
        if len(primary_bindings) != 1:
            raise HTTPException(
                409,
                "Research queue primary instrument does not identify exactly one "
                "admitted dataset binding.",
            )
        primary = primary_bindings[0]
        bindings = [primary, *(item for item in bindings if item is not primary)]
    return bindings


def _research_context(db: Session, question: str) -> dict:
    from app.schemas.retrieval import HybridRetrievalRequest
    from app.services.evidence import ORCHESTRATOR_ACCESS
    from app.services.retrieval import hybrid_search

    try:
        result = hybrid_search(
            db, HybridRetrievalRequest(query=question, limit=5), ORCHESTRATOR_ACCESS
        )
        return {
            "corpus_digest": result["corpus_digest"],
            "abstained": result["abstained"],
            "citations": [
                {
                    "object_id": str(hit["object_id"]),
                    "content_digest": hit["citation"]["content_digest"],
                    "coordinates": hit["citation"]["coordinates"],
                    "text": hit["text"][:1200],
                    "confidence": hit["confidence"],
                }
                for hit in result["hits"]
            ],
        }
    except HTTPException as exc:
        return {
            "corpus_digest": None,
            "abstained": True,
            "citations": [],
            "error": str(exc.detail),
        }


def _create_stage_task(
    db: Session,
    campaign: AlphaCampaign,
    source: dict,
    *,
    suffix: str,
    title: str,
    contract: dict,
    approval_required: bool,
) -> Task:
    task = build_task(
        TaskCreate(
            task_number=_stage_task_number(campaign, source, suffix),
            project="bulletproof_bt",
            task_type="alpha_research_execution",
            title=title,
            objective="Advance one selected real-data hypothesis through the governed Bulletproof research bridge without capital or order authority.",
            priority=90,
            risk_level=0,
            created_by="alpha-campaign-director",
            input_contract=contract,
            expected_outputs=["digest-bound hypothesis or execution evidence"],
            acceptance_criteria=[
                "exact question, dataset, window, tier and grid remain immutable",
                "classic Bulletproof and truth gates remain authoritative",
                "no capital, order, promotion or self-approval authority exists",
            ],
            approval_policy={
                "kind": "explicit" if approval_required else "registry_gate",
                "risk": 0,
                "campaign_digest": campaign.campaign_digest,
            },
            approval_required=approval_required,
            required_capabilities=(
                ["founder-confirmation"]
                if suffix == "C"
                else ["alpha-research-execution", "backtesting", "research-audit"]
            ),
            allowed_machines=["vm1-developer"],
            max_attempts=3,
        )
    )
    persist_new_task(db, task)
    return task


def _create_strategy_engineering_task(
    db: Session,
    campaign: AlphaCampaign,
    source: dict,
    requirement: dict,
    *,
    stage: str = STRATEGY_ENGINEERING_STAGE,
    correction_feedback: dict | None = None,
    parent_task_id: UUID | None = None,
) -> Task:
    question = " ".join(source["question"].split())
    bindings = _source_bindings(campaign, source)
    binding = bindings[0]
    primary_instrument = source.get(
        "instrument", campaign.specification["allowed_instruments"][0]
    )
    binding_instruments = list(
        dict.fromkeys(
            [
                primary_instrument,
                *(
                    instrument
                    for item in bindings
                    for instrument in item.get("instruments", [primary_instrument])
                ),
            ]
        )
    )
    research_context = _research_context(db, question)
    candidate_document = None
    selected_panel_admission = None
    if source.get("discovery_candidate_id"):
        candidate = db.get(AlphaDiscoveryCandidate, source["discovery_candidate_id"])
        if (
            candidate is None
            or candidate.candidate_digest != source["discovery_candidate_digest"]
            or " ".join(candidate.question.split()) != question
        ):
            raise HTTPException(
                409, "Engineering discovery evidence is absent or changed."
            )
        candidate_document = candidate.document
        selected_panel_admission = _selected_panel_admission_evidence(
            db, source, bindings
        )
    evidence = {
        "schema_version": "alpha-strategy-engineering-evidence-v1.0.0",
        "campaign_digest": campaign.campaign_digest,
        "question": question,
        "question_digest": digest_document({"question": question}),
        "source_candidate_id": source["source_candidate_id"],
        "source_candidate_digest": source["source_candidate_digest"],
        "discovery_candidate": candidate_document,
        "dataset_binding": binding,
        "dataset_bindings": bindings,
        "instrument": source.get(
            "instrument", campaign.specification["allowed_instruments"][0]
        ),
        "instruments": binding_instruments,
        "research_timeframe": source.get("research_timeframe", "1m"),
        "resampling_policy": _canonical_resampling_policy(source),
        "representation_plan": source.get("representation_plan"),
        "window": {
            "start": campaign.specification["execution_window_start"],
            "end": campaign.specification["execution_window_end"],
        },
        "maximum_variants": campaign.budget["max_variants_per_hypothesis"],
        "tier": "Tier2B",
        "research_context": research_context,
        "engineering_requirement": requirement,
        "authority": campaign.specification["authority_boundary"],
    }
    binding_context = json.dumps(
        {
            "question": question,
            "discovery_candidate": candidate_document,
            "representation_plan": source.get("representation_plan"),
        },
        sort_keys=True,
        allow_nan=False,
    )
    compact_bindings = []
    core_columns = {
        "ts",
        "symbol",
        "canonical_symbol",
        "exchange",
        "open",
        "high",
        "low",
        "close",
        "volume",
        "quote_volume",
    }
    for item in evidence["dataset_bindings"]:
        compact = dict(item)
        output_columns = compact.pop("output_columns", None)
        if isinstance(output_columns, list):
            relevant = [
                column
                for column in output_columns
                if column in core_columns
                or f'"{column}"' in binding_context
                or f"__{column}" in binding_context
            ]
            compact["output_columns_count"] = len(output_columns)
            compact["output_columns_digest"] = digest_document(output_columns)
            compact["relevant_output_columns"] = relevant
        compact_bindings.append(compact)
    evidence["dataset_bindings"] = compact_bindings
    if "dataset_binding" in evidence:
        evidence["dataset_binding"] = compact_bindings[0]
    if selected_panel_admission is not None:
        # Multi-panel discovery candidates are admitted after their initial
        # representation is written. Prefer this compact, digest-bound final
        # authority snapshot over the legacy singular binding alias.
        evidence.pop("dataset_binding")
        evidence["selected_panel_admission"] = selected_panel_admission
    if correction_feedback is not None:
        # Correction stages already carry the complete ordered binding list. Drop
        # legacy singular aliases before adding review evidence so the typed
        # mission contract remains within its 20-key top-level safety bound. A
        # selected-panel handoff has already replaced dataset_binding, making the
        # singular instrument alias the remaining redundant field.
        evidence.pop("dataset_binding", None)
        if selected_panel_admission is not None:
            evidence.pop("instrument", None)
        evidence["independent_review_correction"] = correction_feedback
        encoded_evidence = json.dumps(evidence, sort_keys=True, allow_nan=False)
        if len(encoded_evidence) > 46_000:
            # Prior task records retain the complete review chain. Successor tasks
            # need the latest unresolved findings plus an immutable custody link,
            # not an ever-growing copy of every historical review message.
            cumulative = correction_feedback.get("cumulative_findings", [])
            compact_feedback = dict(correction_feedback)
            compact_feedback["cumulative_findings"] = correction_feedback.get(
                "latest_findings", []
            )
            compact_feedback["retained_history_count"] = len(cumulative)
            compact_feedback["retained_history_digest"] = digest_document(cumulative)
            compact_feedback["review_summary"] = str(
                correction_feedback.get("review_summary", "")
            )[:1000]
            evidence["independent_review_correction"] = compact_feedback
    from app.services.alpha_requirements_handoff import (
        encode_engineering_evidence,
        ensure_reviewed_requirements,
    )

    evidence["validation_requirements"] = ensure_reviewed_requirements(
        db, campaign, evidence
    )
    evidence.pop("dataset_binding", None)
    evidence.pop("instrument", None)
    # The task contract already declares Tier2B; reserve bounded evidence keys
    # for the reviewed requirements rather than a redundant display label.
    evidence.pop("tier", None)
    if len(evidence) > 20:
        # The frozen candidate parameter budget is authoritative.
        evidence.pop("maximum_variants", None)
    from app.schemas.proposal import ProposalEngineeringMissionContract

    contract = {
        "repository": "bulletproof_bt",
        "workflow": "engineering-mission",
        "base_ref": campaign.specification["bulletproof_source_commit"],
        "milestone_id": "ALPHA-003",
        "work_item_id": f"strategy-{source['source_candidate_id'][:12]}",
        "objective": (
            (
                "Correct the rejected native Bulletproof implementation and resolve "
                "every retained finding for this admitted Research "
                "Intelligence question: "
            )
            if correction_feedback is not None
            else (
                "Implement a causal native Bulletproof hypothesis card, YAML contract, "
                "and strategy for this admitted Research Intelligence question: "
            )
        )
        + question,
        "allowed_paths": list(STRATEGY_ENGINEERING_ALLOWED_PATHS),
        "evidence_context": encode_engineering_evidence(evidence),
        "context_paths": STRATEGY_ENGINEERING_CONTEXT_PATHS,
        "acceptance_criteria": [
            "The exact Research Intelligence question is represented without proxy substitution.",
            "The implementation follows the canonical hypothesis/strategy generation and backtest-truth instructions in full.",
            "The hypothesis YAML declares immutable data, window, tier, grid, costs, falsification and logging contracts.",
            "The native strategy uses only point-in-time inputs and passes causality, leakage, schema and independent-review gates.",
            "When an adaptive representation plan exists, the strategy declares and consumes its exact ordered output fields and plan digest at causal decision timestamps.",
            "Adaptive-representation acceptance requires at least one causally valid consumed decision; warmup-only or rejected-only runs cannot satisfy actual-consumption evidence.",
            "Tests cover deterministic compilation and execution while retaining negative, invalid and failed outcomes.",
            "The existing native draft/qualification runner discovers the generated card without mapping its question to a different template.",
            "Runner integration tests invoke execute_registered and verify trusted evidence binding plus per-variant artifact retention; source-text assertions are insufficient.",
            "Deterministic tests exercise positive or test-open selection, negative, invalid and failed terminal outcome paths.",
            "Portable fixtures use a separate immutable test contract and identity, never the production registration with relabeled or spoofed bytes. A bounded run_native_case smoke crosses the real execute_registered boundary; run_scientific_case separately proves positive, negative, invalid and failed outcomes using full-length synthetic data under unchanged scientific requirements.",
            "Mark native smoke tests with pytest.mark.native_smoke and full-length scientific outcome tests with pytest.mark.scientific_terminal; unmarked unit tests must not invoke either native harness. All validation stages remain bounded by the mission deadline.",
            "Use Bulletproof's canonical materialize_grid ordering and validate_strategy_intent_evaluation in fast contract tests before native engine execution; retain every exact parameter tuple in the compiler's order.",
            "Lagged or rival features require the source row itself to pass timestamp, continuity and admissibility gates before it can affect later state.",
            "Prior-only controls are explicitly lagged, rolling-window continuity counts bars versus gaps correctly, and train/validation/test boundaries apply every frozen purge and embargo duration.",
            "Completed-window liquidity and other aggregate gates are computed over the exact frozen window, not substituted with a latest-bar proxy.",
            "Declared interactions are estimated as genuine treated-versus-control or model interaction effects rather than prevalence-weighted treated returns.",
            "Matched-control falsifications define causal matching covariates, calipers and balance diagnostics, fail closed for unmatched treated observations, and test poor-match rejection.",
            "Every confidence interval is computed for the exact declared estimand rather than a pooled or support-weighted proxy.",
            "Metrics declared engine-authoritative are consumed from and reconciled to canonical engine accounting artifacts, never relabeled local approximations.",
            "Invalid decision-row evidence remains retained in terminal artifacts even when the overall evaluation continues successfully.",
            "Rows with missing provenance or representation identity are validated into retained invalid evidence before any eligibility filter can discard them.",
            "Logging validation distinguishes row-level fields from aggregate evaluation metrics and checks each at its declared artifact level.",
            "Every per-variant runner artifact binds its exact parameter tuple, fixture or production identity, compiler/evaluator provenance, complete declared metrics and terminal outcome.",
            "Before coding, window/timeframe arithmetic proves every production minimum-history and support threshold is achievable without lowering frozen gates in tests.",
            "Every immutable catalog, manifest, producer, governance and partition digest exactly matches its admitted source evidence.",
            "No capital, order, promotion or self-approval authority is introduced.",
        ],
        "stop_conditions": [
            "Required market data is not admitted by DATA-002/003.",
            "The question cannot be represented without look-ahead or proxy substitution.",
            "The requested change exceeds the bounded file or diff budget.",
        ],
        "max_files_changed": 12,
        # A complete strategy bundle includes the immutable card, YAML, native
        # implementation, runner integration, and deterministic terminal-path
        # tests. Keep it tightly path/file bounded while allowing that evidence
        # to fit without forcing scientific omissions during review correction.
        "max_diff_lines": 2400,
        "max_duration_seconds": 7200,
        "engineering_requirement": requirement,
        "research_context": research_context,
    }
    if correction_feedback is not None:
        contract["acceptance_criteria"].insert(
            0,
            "Every retained correction finding is explicitly resolved and regression tested.",
        )
    # The engineering worker contract forbids undeclared fields. Preserve the
    # diagnostic in the task evidence while keeping its executable input typed.
    executable_contract = {
        key: value
        for key, value in contract.items()
        if key not in {"engineering_requirement", "research_context"}
    }
    ProposalEngineeringMissionContract.model_validate(executable_contract)
    from app.services.scaffold_preflight import verify_scaffold
    verify_scaffold(executable_contract, campaign.specification)
    task = build_task(
        TaskCreate(
            task_number=_stage_task_number(campaign, source, stage),
            project="bulletproof_bt",
            task_type="engineering_mission",
            title=f"Engineer native strategy: {question[:120]}",
            objective=executable_contract["objective"],
            priority=88,
            risk_level=1,
            parent_task_id=parent_task_id,
            created_by="alpha-campaign-director",
            input_contract=executable_contract,
            expected_outputs=["patch", "validation", "review", "pr_bundle"],
            acceptance_criteria=executable_contract["acceptance_criteria"],
            approval_policy={
                "kind": "bounded_hypothesis_engineering",
                "founder_approval_exempt": True,
                "campaign_digest": campaign.campaign_digest,
                "engineering_requirement": requirement,
                "research_context": contract["research_context"],
                "correction_feedback": correction_feedback,
                "retained_gates": [
                    "bounded_scope",
                    "deterministic_validation",
                    "independent_strategy_review",
                    "independent_causality_leakage_review",
                    "founder_shadow_admission",
                    "founder_capital_authority",
                ],
            },
            approval_required=False,
            required_capabilities=[
                "alpha-strategy-engineering",
                "git",
                "python",
                "testing",
            ],
            allowed_machines=["vm1-developer"],
            max_attempts=2,
        )
    )
    persist_new_task(db, task)
    return task


def _is_bounded_hypothesis_engineering_task(task: Task) -> bool:
    contract = task.input_contract if isinstance(task.input_contract, dict) else {}
    try:
        evidence = decode_engineering_evidence(contract.get("evidence_context", "{}"))
        authority = evidence.get("authority", {})
    except (TypeError, ValueError, json.JSONDecodeError):
        return False
    return (
        task.project == "bulletproof_bt"
        and task.task_type == "engineering_mission"
        and task.created_by == "alpha-campaign-director"
        and task.risk_level <= 1
        and contract.get("workflow") == "engineering-mission"
        and contract.get("milestone_id") == "ALPHA-003"
        and set(contract.get("allowed_paths", []))
        <= set(STRATEGY_ENGINEERING_ALLOWED_PATHS)
        and "alpha-strategy-engineering" in task.required_capabilities
        and authority.get("capital") is False
        and authority.get("orders") is False
        and authority.get("production_promotion") is False
        and authority.get("self_approval") is False
    )


def _release_legacy_hypothesis_engineering_approval(db: Session, task: Task) -> bool:
    """Queue a previously approval-gated task under the narrow ALPHA-003 policy."""
    if (
        getattr(task, "approval_required", False) is not True
        or task.status != "pending_approval"
    ):
        return False
    if not _is_bounded_hypothesis_engineering_task(task):
        return False
    approval = db.scalar(
        select(TaskApproval).where(TaskApproval.task_id == task.id).with_for_update()
    )
    if approval is None or approval.status != "pending":
        return False
    moment = datetime.now(UTC)
    reason = (
        "Founder-authorized bounded hypothesis-spec engineering exemption; independent "
        "review and every capital, order, promotion, and external engineering gate remain."
    )
    approval.status = "revoked"
    approval.decided_by = "alpha-campaign-authority-policy"
    approval.decision_reason = reason
    approval.updated_at = moment
    append_approval_event(
        db,
        approval,
        "approval_requirement_waived",
        "alpha-campaign-authority-policy",
        reason,
        {"task_id": str(task.id), "plan_digest": task.plan_digest},
    )
    notifications = db.scalars(
        select(FounderNotification)
        .where(
            FounderNotification.kind == "approval_required",
            FounderNotification.entity_id == approval.id,
            FounderNotification.state.in_(["pending", "waiting"]),
        )
        .with_for_update()
    ).all()
    for notification in notifications:
        notification.state = "superseded"
        notification.superseded_at = moment
        notification.updated_at = moment
    task.approval_required = False
    task.status = "queued"
    task.approval_policy = {
        **(task.approval_policy or {}),
        "kind": "bounded_hypothesis_engineering",
        "founder_approval_exempt": True,
        "policy_transition_at": moment.isoformat(),
    }
    append_task_event(
        db,
        task,
        "approval_requirement_waived",
        "Bounded hypothesis engineering queued under the founder-authorized exemption.",
        payload={"plan_digest": task.plan_digest, "approval_id": str(approval.id)},
    )
    return True


def _selected_panel_admission_evidence(
    db: Session, source: dict, bindings: list[dict]
) -> dict | None:
    candidate_id = source.get("discovery_candidate_id")
    if not candidate_id:
        return None
    try:
        candidate_uuid = UUID(str(candidate_id))
    except (TypeError, ValueError) as exc:
        raise HTTPException(409, "Engineering candidate identity is invalid.") from exc
    admission = db.scalar(
        select(AlphaCandidateDataAdmission).where(
            AlphaCandidateDataAdmission.candidate_id == candidate_uuid,
            AlphaCandidateDataAdmission.status == "admitted",
        )
    )
    if admission is None:
        return None
    admitted_bindings = admission.dataset_bindings
    if not isinstance(admitted_bindings, list) or not admitted_bindings:
        raise HTTPException(409, "Selected-panel admission has no DATA bindings.")

    def admission_identities(items: list[dict]) -> list[dict]:
        return sorted(
            [
                {
                    "dataset_build_id": str(item["dataset_build_id"]),
                    "catalog_id": str(item["catalog_id"]),
                    "lake_governance_snapshot_id": str(
                        item["lake_governance_snapshot_id"]
                    ),
                    "producer_receipt_id": str(item["producer_receipt_id"]),
                    "dataset_key": item["dataset_key"],
                    "partition_digests": sorted(item["partition_digests"]),
                    "evidence_class": item["evidence_class"],
                    "research_principal": item["research_principal"],
                }
                for item in items
            ],
            key=lambda item: (item["dataset_build_id"], item["producer_receipt_id"]),
        )

    try:
        expected = admission_identities(bindings)
        admitted = admission_identities(admitted_bindings)
    except (KeyError, TypeError) as exc:
        raise HTTPException(
            409, "Selected-panel admission binding identity is incomplete."
        ) from exc
    if admitted != expected:
        raise HTTPException(
            409, "Selected-panel admission does not match campaign DATA bindings."
        )
    enriched_bindings = sorted(
        [
            {
                "dataset_build_id": str(item["dataset_build_id"]),
                "dataset_digest": item["dataset_digest"],
                "producer_receipt_id": str(item["producer_receipt_id"]),
                "producer_receipt_digest": item["producer_receipt_digest"],
            }
            for item in bindings
        ],
        key=lambda item: (item["dataset_build_id"], item["producer_receipt_id"]),
    )
    document = {
        "schema_version": "alpha-selected-panel-engineering-handoff-v1.0.0",
        "candidate_id": str(candidate_uuid),
        "candidate_digest": source["discovery_candidate_digest"],
        "admission_id": str(admission.id),
        "admission_task_id": str(admission.task_id),
        "admission_record_digest": admission.record_digest,
        "status": "admitted",
        "assets": admission.assets,
        "bindings": enriched_bindings,
        "precedence": (
            "This final admission supersedes only earlier pre-admission status "
            "statements; it does not alter the frozen question, representation, "
            "window, costs, or scientific gates."
        ),
        "capital_or_order_authority": False,
    }
    document["handoff_digest"] = digest_document(document)
    return document


def _requires_admission_handoff_recovery(task: Task) -> bool:
    if getattr(task, "status", None) != "failed":
        return False
    failure = getattr(task, "failure", {}) or {}
    try:
        evidence = decode_engineering_evidence(task.input_contract.get("evidence_context", "{}"))
    except (AttributeError, ValueError, TypeError):
        return False
    if not isinstance(evidence, dict) or not isinstance(evidence.get("discovery_candidate"), dict):
        return False
    if failure.get("error_category") == "strategy_feasibility_rejected":
        diagnostic = failure.get("execution_evidence", {}).get("summary", {}).get("failure_diagnostic", {})
        return (
            failure.get("failed_step") == "strategy-feasibility-scaffold"
            and "validation_requirements" not in evidence
            and "data_requirements_missing:" in str(diagnostic.get("stderr_tail", ""))
        )
    return (
        failure.get("error_category") == "executor_ExecutionPolicyError"
        and failure.get("detail") == "Coding agent produced no changes."
        and "selected_panel_admission" not in evidence
    )


def _invalid_representation_contract(campaign: AlphaCampaign, task: Task) -> str | None:
    """Identify immutable representation plans that cannot encode their question."""
    failure = getattr(task, "failure", {})
    if (
        getattr(task, "status", None) != "failed"
        or failure.get("error_category") != "executor_ExecutionPolicyError"
        or failure.get("detail") != "Coding agent produced no changes."
    ):
        return None
    queue = campaign.specification.get("research_queue", [])
    if campaign.hypothesis_count >= len(queue):
        return None
    plan = queue[campaign.hypothesis_count].get("representation_plan", {})
    for transform in plan.get("transformations", []):
        if transform.get("operation") != "cross_sectional_rank":
            continue
        inputs = transform.get("input_fields", [])
        parameters = transform.get("parameters", {})
        target_index = parameters.get("target_index")
        if (
            set(parameters) != {"target_index"}
            or not isinstance(target_index, int)
            or isinstance(target_index, bool)
            or not 0 <= target_index < len(inputs)
        ):
            return (
                "The immutable cross_sectional_rank representation does not bind its "
                "single output to one target input. Averaging a complete row of "
                "percentile ranks is mechanically constant and loses asset identity."
            )
    return None


def _retain_invalid_representation_contract(
    db: Session,
    campaign: AlphaCampaign,
    task: Task,
    finding: str,
) -> None:
    """Retain a pre-execution invalid result and advance without operator repair."""
    queue = campaign.specification.get("research_queue", [])
    source = queue[campaign.hypothesis_count]
    binding = _source_bindings(campaign, source)[0]
    question = " ".join(source["question"].split())
    failure_digest = digest_document(
        {
            "task_id": str(task.id),
            "task_number": task.task_number,
            "plan_digest": task.plan_digest,
            "representation_plan": source.get("representation_plan"),
            "finding": finding,
        }
    )
    record_attempt(
        db,
        campaign,
        AlphaCampaignAttemptCreate(
            attempt_key=f"representation-contract-invalid-{task.id}",
            expected_campaign_digest=campaign.campaign_digest,
            question=question,
            question_digest=digest_document({"question": question}),
            source_candidate_id=source["source_candidate_id"],
            source_candidate_digest=source["source_candidate_digest"],
            hypothesis_id=f"representation-invalid-{source['source_candidate_id']}",
            hypothesis_digest=digest_document(
                {
                    "campaign_digest": campaign.campaign_digest,
                    "source_candidate_digest": source["source_candidate_digest"],
                    "representation_failure_digest": failure_digest,
                }
            ),
            dataset_build_id=binding["dataset_build_id"],
            dataset_digest=binding["dataset_digest"],
            trial_count=0,
            outcome="invalid",
            gate_report={
                "truth_certified": False,
                "point_in_time_valid": False,
                "reproducible": False,
                "out_of_sample_evaluated": False,
                "cost_stress_evaluated": False,
                "selection_bias_audited": False,
                "independent_review_complete": True,
                "required_trade_logging_complete": False,
                "execution_class": None,
                "qualification_authority": False,
                "shadow_eligible": False,
                "production_eligible": False,
                "capital_authority": False,
                "failed_gates": [finding],
            },
            evidence_digests=sorted({task.plan_digest, failure_digest}),
            produced_by="bulletproof_bt",
            source_commit=campaign.specification["bulletproof_source_commit"],
        ),
    )
    _append_event(
        db,
        campaign,
        "representation_contract_invalid_retained",
        "alpha-campaign-director",
        {
            "task_id": str(task.id),
            "task_number": task.task_number,
            "failure_digest": failure_digest,
            "outcome": "invalid",
            "finding": finding,
        },
    )


def _independent_review_correction(task: Task) -> dict | None:
    if task.status != "failed" or task.failure.get("error_category") != (
        "independent_review_rejected"
    ):
        return None
    evidence = task.failure.get("execution_evidence")
    if not isinstance(evidence, dict):
        return None
    summary = evidence.get("summary")
    review = summary.get("independent_review") if isinstance(summary, dict) else None
    if not isinstance(review, dict) or review.get("approved") is not False:
        return None
    findings = review.get("findings")
    if not isinstance(findings, list) or not findings:
        return None
    normalized = []
    for finding in findings:
        if not isinstance(finding, dict):
            return None
        severity = finding.get("severity")
        message = finding.get("message")
        if severity not in {"low", "medium", "high"} or not isinstance(message, str):
            return None
        normalized.append({"severity": severity, "message": message})
    prior_findings: list[dict] = []
    try:
        prior = decode_engineering_evidence(
            getattr(task, "input_contract", {}).get("evidence_context", "{}")
        ).get("independent_review_correction")
    except (AttributeError, ValueError, TypeError):
        prior = None
    if isinstance(prior, dict):
        candidates = prior.get("cumulative_findings", prior.get("findings", []))
        if isinstance(candidates, list):
            prior_findings = [
                item
                for item in candidates
                if isinstance(item, dict)
                and item.get("severity") in {"low", "medium", "high"}
                and isinstance(item.get("message"), str)
            ]
    cumulative = []
    seen = set()
    for finding in [*prior_findings, *normalized]:
        key = (finding["severity"], finding["message"])
        if key not in seen:
            cumulative.append(finding)
            seen.add(key)
    return {
        "rejected_task_id": str(task.id),
        "rejected_plan_digest": task.plan_digest,
        "review_summary": str(review.get("summary", ""))[:2000],
        "latest_findings": normalized,
        "cumulative_findings": cumulative,
        "artifact_paths": evidence.get("artifacts", []),
        "disposition": "correct_without_weakening_scientific_gates",
    }


def _retain_exhausted_strategy_engineering(
    db: Session,
    campaign: AlphaCampaign,
    task: Task,
    correction: dict,
) -> None:
    """Retain a review-rejected strategy after its bounded correction budget ends."""
    queue = campaign.specification.get("research_queue", [])
    if campaign.hypothesis_count >= len(queue):
        raise HTTPException(
            409, "Exhausted engineering has no current research question."
        )
    source = queue[campaign.hypothesis_count]
    binding = _source_bindings(campaign, source)[0]
    question = " ".join(source["question"].split())
    findings = correction.get("latest_findings", [])
    failed_gates = [
        str(item.get("message", "")).strip()
        for item in findings
        if isinstance(item, dict) and str(item.get("message", "")).strip()
    ]
    failure_digest = digest_document(
        {
            "task_id": str(task.id),
            "task_number": task.task_number,
            "plan_digest": task.plan_digest,
            "failure": task.failure,
            "correction": correction,
        }
    )
    record_attempt(
        db,
        campaign,
        AlphaCampaignAttemptCreate(
            attempt_key=f"engineering-review-exhausted-{task.id}",
            expected_campaign_digest=campaign.campaign_digest,
            question=question,
            question_digest=digest_document({"question": question}),
            source_candidate_id=source["source_candidate_id"],
            source_candidate_digest=source["source_candidate_digest"],
            hypothesis_id=f"engineering-review-{source['source_candidate_id']}",
            hypothesis_digest=digest_document(
                {
                    "campaign_digest": campaign.campaign_digest,
                    "source_candidate_digest": source["source_candidate_digest"],
                    "engineering_failure_digest": failure_digest,
                }
            ),
            dataset_build_id=binding["dataset_build_id"],
            dataset_digest=binding["dataset_digest"],
            trial_count=0,
            outcome="invalid",
            gate_report={
                "truth_certified": False,
                "point_in_time_valid": False,
                "reproducible": False,
                "out_of_sample_evaluated": False,
                "cost_stress_evaluated": False,
                "selection_bias_audited": False,
                "independent_review_complete": True,
                "required_trade_logging_complete": False,
                "execution_class": None,
                "qualification_authority": False,
                "shadow_eligible": False,
                "production_eligible": False,
                "capital_authority": False,
                "failed_gates": failed_gates[:50]
                or ["bounded_strategy_engineering_exhausted"],
            },
            evidence_digests=sorted({task.plan_digest, failure_digest}),
            produced_by="bulletproof_bt",
            source_commit=campaign.specification["bulletproof_source_commit"],
        ),
    )
    _append_event(
        db,
        campaign,
        "strategy_engineering_exhausted",
        "alpha-campaign-director",
        {
            "task_id": str(task.id),
            "task_number": task.task_number,
            "failure_digest": failure_digest,
            "outcome": "invalid",
            "next_action": campaign.next_action,
        },
    )


def _scope_budget_correction(task: Task) -> dict | None:
    """Return bounded correction evidence for an otherwise valid oversized patch."""
    failure = getattr(task, "failure", {})
    detail = failure.get("detail")
    if (
        task.status != "failed"
        or failure.get("error_category") != "executor_ExecutionPolicyError"
        or detail
        not in {"Changed-file budget exceeded.", "Diff-line budget exceeded."}
    ):
        return None
    prior_findings: list[dict] = []
    try:
        prior = decode_engineering_evidence(task.input_contract.get("evidence_context", "{}")).get(
            "independent_review_correction"
        )
    except (AttributeError, ValueError, TypeError):
        prior = None
    if isinstance(prior, dict):
        candidates = prior.get("cumulative_findings", prior.get("findings", []))
        if isinstance(candidates, list):
            prior_findings = [
                item
                for item in candidates
                if isinstance(item, dict)
                and item.get("severity") in {"low", "medium", "high"}
                and isinstance(item.get("message"), str)
            ]
    budget_description = (
        "immutable 12-file engineering budget"
        if detail == "Changed-file budget exceeded."
        else "immutable 2,400-line strategy engineering budget"
    )
    review_summary = (
        "Engineering output exceeded the bounded changed-file scope."
        if detail == "Changed-file budget exceeded."
        else "Engineering output exceeded the bounded strategy diff scope."
    )
    finding = {
        "severity": "medium",
        "message": (
            f"The rejected patch exceeded the {budget_description}. "
            "Consolidate the correction within that bound without removing "
            "scientific behavior, tests, evidence bindings, or retained findings."
        ),
    }
    cumulative = [*prior_findings]
    if finding not in cumulative:
        cumulative.append(finding)
    return {
        "rejected_task_id": str(task.id),
        "rejected_plan_digest": task.plan_digest,
        "review_summary": review_summary,
        "latest_findings": [finding],
        "cumulative_findings": cumulative,
        "artifact_paths": [],
        "disposition": "consolidate_without_expanding_scope_or_weakening_gates",
    }


def _validation_runtime_correction(task: Task) -> dict | None:
    """Recognize a completed-suite worker shutdown without masking test failures."""
    failure = getattr(task, "failure", {})
    if (
        getattr(task, "status", None) != "failed"
        or failure.get("error_category") != "step_failed"
        or failure.get("failed_step") != "run-tests"
        or failure.get("retryable") is not True
    ):
        return None
    evidence = failure.get("execution_evidence")
    summary = evidence.get("summary") if isinstance(evidence, dict) else None
    diagnostic = (
        summary.get("failure_diagnostic") if isinstance(summary, dict) else None
    )
    stdout = diagnostic.get("stdout_tail") if isinstance(diagnostic, dict) else None
    if not isinstance(stdout, str) or not all(
        marker in stdout
        for marker in (
            "[100%]",
            "scripts/queue_alpha_capacity_assignment.py:63: SystemExit",
            "SystemExit: 143",
        )
    ):
        return None
    finding = {
        "severity": "medium",
        "message": (
            "The validation worker was terminated by its prior per-step runtime "
            "boundary after the suite reached 100%. Revalidate the unchanged "
            "scientific contract under the corrected bounded runtime; do not "
            "weaken, remove, or bypass any test or gate."
        ),
    }
    return {
        "rejected_task_id": str(task.id),
        "rejected_plan_digest": task.plan_digest,
        "review_summary": "Validation infrastructure ended after suite completion.",
        "latest_findings": [finding],
        "cumulative_findings": [finding],
        "artifact_paths": [],
        "disposition": "revalidate_after_bounded_worker_timeout",
    }


def _legacy_strategy_engineering_task(
    db: Session, campaign: AlphaCampaign, source: dict
) -> Task | None:
    for stage in OBSOLETE_STRATEGY_ENGINEERING_STAGES:
        legacy = db.scalar(
            select(Task).where(
                Task.task_number == _stage_task_number(campaign, source, stage)
            )
        )
        if legacy is None or legacy.status in {"cancelled", "failed"}:
            continue
        if legacy.status == "succeeded":
            return legacy
        if legacy.status != "pending_approval":
            raise HTTPException(
                409,
                "Obsolete strategy-engineering task is already active; cancel it "
                "before creating the corrected contract.",
            )
        approval = db.scalar(
            select(TaskApproval).where(TaskApproval.task_id == legacy.id)
        )
        if approval is None or approval.status != "pending":
            raise HTTPException(
                409,
                "Obsolete strategy-engineering approval cannot be superseded safely.",
            )
        decide_task(
            db,
            approval,
            actor="alpha-campaign-director",
            reason=(
                "Superseded by the production-rehearsed strategy-engineering contract "
                "with exclusive worker routing."
            ),
            action="reject",
        )
        append_task_event(
            db,
            legacy,
            "task_contract_superseded",
            "The immutable engineering contract was replaced by its rehearsed G3 revision.",
            payload={"successor_stage": STRATEGY_ENGINEERING_STAGE},
        )
    return None


def _review_input(subject, qualification, kind, subject_digest, *, route=None, assignment=None, profile=None):
    # Before routing, reserve the exact width of each UUID and SHA-256.
    placeholder = "00000000-0000-0000-0000-000000000000"
    return {
        "repository": "bulletproof_bt",
        "workflow": "alpha-strategy-review",
        "base_ref": subject["source_commit"],
        "route_id": str(route.id) if route else placeholder,
        "assignment_id": str(assignment.id) if assignment else placeholder,
        "evaluator_agent_id": str(profile.agent_id) if profile else placeholder,
        "evaluator_profile_digest": profile.profile_digest if profile else "0" * 64,
        "evaluator_package_digest": profile.package_digest if profile else "0" * 64,
        "review_kind": kind,
        "subject_digest": subject_digest,
        "subject": deepcopy(subject),
        "qualification": deepcopy(qualification),
        "max_duration_seconds": 900,
        "authority": "review_only_no_execution",
    }


def preflight_requirements_review(subject, qualification, subject_digest):
    from app.services.review_context import review_context

    for kind in ("strategy_spec", "causality_leakage"):
        review_context(_review_input(subject, qualification, kind, subject_digest))


def _materialize_strategy_review_tasks(
    db: Session,
    route: EvaluationRoute,
    subject: dict,
    qualification: dict,
) -> None:
    if route.status != "assigned":
        return
    assignments = db.scalars(
        select(EvaluatorAssignment).where(
            EvaluatorAssignment.route_id == route.id,
            EvaluatorAssignment.status == "assigned",
        )
    ).all()
    for assignment in assignments:
        profile = db.get(EvaluatorProfile, assignment.evaluator_profile_id)
        if profile is None:
            raise HTTPException(409, "Routed strategy reviewer profile is missing.")
        number = f"AR-{assignment.id}"
        if db.scalar(select(Task).where(Task.task_number == number)) is not None:
            continue
        task = build_task(
            TaskCreate(
                task_number=number,
                project="bulletproof-bt",
                task_type="alpha_strategy_review",
                title=f"Independent {assignment.review_kind} review",
                objective="Review the exact frozen native card/implementation; retain explicit findings without execution authority.",
                risk_level=0,
                created_by="alpha-campaign-director",
                max_attempts=1 if subject.get("review_scope") in {"method_design", "method_adjudication", "method_escalation_assessment"} else 2,
                required_capabilities=[
                    f"alpha-strategy-review-{assignment.review_kind}"
                ],
                allowed_machines=[profile.machine],
                input_contract=_review_input(
                    subject, qualification, assignment.review_kind, route.subject_digest,
                    route=route, assignment=assignment, profile=profile,
                ),
                expected_outputs=[
                    "typed strategy review verdict",
                    "retained review logs",
                ],
                acceptance_criteria=[
                    "Exact subject/source binding",
                    "No producer self-review",
                    "No execution authority",
                ],
            )
        )
        from app.services.review_context import review_context
        try:
            review_context(task.input_contract)
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
        persist_new_task(db, task)

    from app.services.evaluator_readiness import reconcile_dispatch
    reconcile_dispatch(db, route)


def _current_agent_runtime(agent: Agent | None) -> str:
    if agent is None:
        return ""
    return "/".join(filter(None, [agent.runtime, agent.runtime_version]))


def _supersede_stale_strategy_review_route(
    db: Session,
    route: EvaluationRoute,
    subject: dict,
) -> EvaluationRoute:
    """Retain an invalid routed identity and issue a digest-distinct successor."""
    if route.status != "assigned":
        return route
    assignments = list(
        db.scalars(
            select(EvaluatorAssignment).where(EvaluatorAssignment.route_id == route.id)
        ).all()
    )
    stale = []
    for assignment in assignments:
        profile = db.get(EvaluatorProfile, assignment.evaluator_profile_id)
        agent = db.get(Agent, profile.agent_id) if profile is not None else None
        if (
            profile is None
            or profile.status != "active"
            or agent is None
            or not agent.is_enabled
            or profile.machine != agent.machine
            or profile.runtime != _current_agent_runtime(agent)
        ):
            stale.append(assignment)
    if not stale:
        return route

    stamp = now()
    stale_ids = {assignment.id for assignment in stale}
    for assignment in assignments:
        if assignment.status == "assigned":
            assignment.status = "superseded"
            assignment.completed_at = stamp
        task = db.scalar(select(Task).where(Task.task_number == f"AR-{assignment.id}"))
        if task is not None and task.status not in {
            "succeeded",
            "failed",
            "cancelled",
        }:
            task.status = "failed"
            task.failure = {
                "category": "stale_evaluator_profile",
                "route_id": str(route.id),
                "assignment_id": str(assignment.id),
                "profile_stale": assignment.id in stale_ids,
            }
            task.completed_at = stamp
            append_task_event(
                db,
                task,
                "task_failed",
                "Review task retained after its routed evaluator identity became stale.",
                agent_id=task.assigned_agent_id,
                payload=task.failure,
            )
            clear_lease(task)

    revision = int(route.policy.get("routing_revision", 1))
    route.status = "superseded"
    route.completed_at = stamp
    route.blocked_reason = {
        "category": "stale_evaluator_profile",
        "assignment_ids": sorted(str(item.id) for item in stale),
    }
    append_evaluation_event(
        db,
        route,
        "route_superseded",
        "alpha-campaign-director",
        route.blocked_reason,
    )
    routed_producers = [
        ProducerIdentity(actor=identity["agent_id"], **identity)
        for identity in subject["producer_identities"]
    ]
    return create_route(
        db,
        EvaluationRouteCreate(
            subject_type=route.subject_type,
            subject_id=route.subject_id,
            subject_digest=route.subject_digest,
            producer=routed_producers[1],
            excluded_producers=routed_producers,
            required_review_kinds=route.policy["required_review_kinds"],
            required_capabilities=route.policy.get("required_capabilities", []),
            max_pairwise_shared_dimensions=route.policy[
                "max_pairwise_shared_dimensions"
            ],
            requested_by=route.requested_by,
            routing_revision=revision + 1,
            supersedes_route_id=route.id,
        ),
    )


def _supersede_failed_strategy_review_route(
    db: Session,
    route: EvaluationRoute,
    subject: dict,
) -> EvaluationRoute:
    """Issue a successor when reviewer infrastructure exhausted without a verdict."""
    if route.status != "assigned":
        return route
    assignments = list(
        db.scalars(
            select(EvaluatorAssignment).where(EvaluatorAssignment.route_id == route.id)
        ).all()
    )
    failed = []
    for assignment in assignments:
        task = db.scalar(select(Task).where(Task.task_number == f"AR-{assignment.id}"))
        if (
            assignment.status == "assigned"
            and task is not None
            and task.status in {"failed", "cancelled"}
            and assignment.review_id is None
        ):
            failed.append((assignment, task))
    if not failed:
        return route

    stamp = now()
    for assignment in assignments:
        if assignment.status == "assigned":
            assignment.status = "superseded"
            assignment.completed_at = stamp
    route.status = "superseded"
    route.completed_at = stamp
    route.blocked_reason = {
        "category": "reviewer_task_exhausted_without_verdict",
        "tasks": [
            {
                "assignment_id": str(assignment.id),
                "task_id": str(task.id),
                "task_status": task.status,
                "failure": task.failure,
            }
            for assignment, task in failed
        ],
    }
    append_evaluation_event(
        db,
        route,
        "route_superseded",
        "alpha-campaign-director",
        route.blocked_reason,
    )
    routed_producers = [
        ProducerIdentity(actor=identity["agent_id"], **identity)
        for identity in subject["producer_identities"]
    ]
    revision = int(route.policy.get("routing_revision", 1))
    return create_route(
        db,
        EvaluationRouteCreate(
            subject_type=route.subject_type,
            subject_id=route.subject_id,
            subject_digest=route.subject_digest,
            producer=routed_producers[1],
            excluded_producers=routed_producers,
            required_review_kinds=route.policy["required_review_kinds"],
            required_capabilities=route.policy.get("required_capabilities", []),
            max_pairwise_shared_dimensions=route.policy[
                "max_pairwise_shared_dimensions"
            ],
            requested_by=route.requested_by,
            routing_revision=revision + 1,
            supersedes_route_id=route.id,
        ),
    )


def _retain_strategy_review_rejection(
    db: Session,
    campaign: AlphaCampaign,
    source: dict,
    qualification: dict,
    route: EvaluationRoute,
    reviews: list,
) -> None:
    """Retain a pre-execution invalid result and advance the bounded campaign."""
    artifact_bundle = qualification["artifact_bundle"]
    bounded_contract = qualification.get("hypothesis_contract")
    hypothesis = bounded_contract
    if not isinstance(bounded_contract, dict):
        hypothesis = artifact_bundle.get("hypothesis_spec")
        if not isinstance(hypothesis, dict):
            hypothesis = artifact_bundle.get("engine_hypothesis_yaml")
    hypothesis_id = (
        hypothesis.get("hypothesis_id") if isinstance(hypothesis, dict) else None
    )
    source_card_hash = None
    if isinstance(hypothesis, dict):
        source_card_hash = hypothesis.get("source_card_hash")
        provenance = hypothesis.get("generation_provenance")
        if source_card_hash is None and isinstance(provenance, dict):
            source_card_hash = provenance.get("source_card_hash")
    if (
        not isinstance(hypothesis_id, str)
        or not hypothesis_id.strip()
        or source_card_hash != qualification.get("card_digest")
    ):
        raise HTTPException(
            409, "Rejected strategy evidence lacks its immutable hypothesis contract."
        )
    hypothesis_digest = (
        bounded_contract.get("hypothesis_digest")
        if isinstance(bounded_contract, dict)
        else digest_document(hypothesis)
    )
    if not isinstance(hypothesis_digest, str) or len(hypothesis_digest) != 64:
        raise HTTPException(
            409, "Rejected strategy evidence has an invalid hypothesis digest."
        )
    binding = _source_bindings(campaign, source)[0]
    independence = require_independence(db, route)
    assignments = list(
        db.scalars(
            select(EvaluatorAssignment).where(EvaluatorAssignment.route_id == route.id)
        ).all()
    )
    evidence_digests = sorted(
        {
            route.route_digest,
            independence.receipt_digest,
            *(item.review_digest for item in assignments if item.review_digest),
        }
    )
    blockers = sorted({blocker for review in reviews for blocker in review.blockers})
    record_attempt(
        db,
        campaign,
        AlphaCampaignAttemptCreate(
            attempt_key=f"strategy-review-rejected-{route.id}",
            expected_campaign_digest=campaign.campaign_digest,
            question=" ".join(source["question"].split()),
            question_digest=digest_document(
                {"question": " ".join(source["question"].split())}
            ),
            source_candidate_id=source["source_candidate_id"],
            source_candidate_digest=source["source_candidate_digest"],
            hypothesis_id=hypothesis_id,
            hypothesis_digest=hypothesis_digest,
            dataset_build_id=binding["dataset_build_id"],
            dataset_digest=binding["dataset_digest"],
            trial_count=0,
            outcome="invalid",
            gate_report={
                "truth_certified": False,
                "point_in_time_valid": False,
                "reproducible": False,
                "out_of_sample_evaluated": False,
                "cost_stress_evaluated": False,
                "selection_bias_audited": False,
                "independent_review_complete": True,
                "shadow_eligible": False,
                "production_eligible": False,
                "capital_authority": False,
                "failed_gates": blockers[:50] or ["independent_strategy_review"],
            },
            evidence_digests=evidence_digests,
            produced_by="bulletproof_bt",
            source_commit=campaign.specification["bulletproof_source_commit"],
        ),
    )


def _advance_governed_pipeline(db: Session, campaign: AlphaCampaign) -> Task | None:
    from app.services.alpha_requirements_handoff import RequirementsPending
    from app.services.alpha_data_prerequisites import DataPrerequisiteUnavailable

    try:
        return _advance_governed_pipeline_ready(db, campaign)
    except DataPrerequisiteUnavailable as exc:
        campaign.status = "needs_attention"
        campaign.next_action = exc.reason_code
        campaign.terminal_reason = {"category": exc.reason_code, "detail": exc.detail}
        _retain_pre_authoring_deferral(db, campaign)
        return None
    except RequirementsPending:
        # Preserve the durable publication and review tasks in this transaction.
        # HTTP errors would roll them back and repeatedly rediscover the gate.
        if getattr(campaign, "status", None) == "needs_attention" and campaign.next_action in PRE_AUTHORING_DEFERRALS:
            _retain_pre_authoring_deferral(db, campaign)
        return None


PRE_AUTHORING_DEFERRALS = {
    "produce_admitted_method_data": "Obtain trusted candidate/source-bound data checkpoint evidence; unchanged paid retries are prohibited.",
    "assess_method_data_prerequisites": "Publish reviewed structured data prerequisites before reconsideration; coverage alone does not establish eligibility.",
    "method_design_deferred": "Retain the method episode and its blocker; reconsider only with changed evidence or explicitly renewed bounded authority.",
    "method_dependency_deferred": "Require verified source/candidate-bound native plans, a successor packet containing them, fresh review and explicit successor authority; do not retry unchanged planning evidence.",
    "scientific_requirements_rejected": "Preserve the independent rejection; submit a changed, evidence-bound method successor and obtain fresh independent review. Never retry unchanged inputs.",
    "propose_scientific_specification": "Produce a complete immutable statistical method successor, then obtain independent review; do not retry unchanged inputs.",
    "resolve_native_requirements_feasibility": "Publish a bounded requirements or coverage successor with feasible native smoke/scientific plans, then obtain independent review; do not retry unchanged inputs.",
    "produce_admitted_predictor_coverage": "Obtain candidate-specific native predictor coverage and independent requirements review.",
    "propose_scientific_requirements": "Produce explicit requirements in a reviewed immutable successor.",
    "repair_scientific_requirements_evidence": "Repair producer custody or coverage in a reviewed immutable successor.",
}


PRE_AUTHORING_PLATFORM_BLOCKERS = {
    "requirements_engineering_context_exceeds_bound",
    "requirements_review_context_exceeds_bound",
}


def _retain_pre_authoring_deferral(db: Session, campaign: AlphaCampaign) -> None:
    from app.services.alpha_disposition import disposition_for
    action = campaign.next_action
    source = campaign.specification["research_queue"][campaign.hypothesis_count]
    binding = _source_bindings(campaign, source)[0]
    document = {
        "source_candidate_id": source["source_candidate_id"],
        "source_candidate_digest": source["source_candidate_digest"],
        "reason": action, "detail": campaign.terminal_reason,
        "disposition": disposition_for(action, (campaign.terminal_reason or {}).get("detail")),
        "retry_condition": PRE_AUTHORING_DEFERRALS[action],
        "automatic_unchanged_retry_allowed": False,
        "scientific_result": False, "trial_count": 0,
    }
    event = _append_event(db, campaign, "candidate_deferred", "alpha-campaign-director", document)
    campaign.status = "running"
    question = " ".join(source["question"].split())
    record_attempt(db, campaign, AlphaCampaignAttemptCreate(
        attempt_key=f"pre-authoring-deferred-{source['source_candidate_id']}",
        expected_campaign_digest=campaign.campaign_digest,
        question=question, question_digest=digest_document({"question": question}),
        source_candidate_id=source["source_candidate_id"],
        source_candidate_digest=source["source_candidate_digest"],
        hypothesis_id=f"deferred-{source['source_candidate_id']}",
        hypothesis_digest=digest_document(document),
        dataset_build_id=binding["dataset_build_id"], dataset_digest=binding["dataset_digest"],
        trial_count=0, outcome="deferred", produced_by="control_plane",
        source_commit=campaign.specification["bulletproof_source_commit"],
        evidence_digests=[event.event_digest],
        gate_report={
            **{key: False for key in (
                "truth_certified", "point_in_time_valid", "reproducible",
                "out_of_sample_evaluated", "cost_stress_evaluated", "selection_bias_audited",
                "independent_review_complete", "required_trade_logging_complete",
                "qualification_authority", "shadow_eligible",
            )},
            "execution_class": None,
            "failed_gates": [action, PRE_AUTHORING_DEFERRALS[action]],
        },
    ))


def _advance_governed_pipeline_ready(db: Session, campaign: AlphaCampaign) -> Task | None:
    delegated = (
        campaign.specification.get("execution_protocol") == "alpha004-delegated-v1"
    )
    if delegated:
        mandate = db.get(
            AlphaResearchMandate, campaign.specification.get("research_mandate_id")
        )
        if (
            mandate is None
            or mandate.status != "active"
            or mandate.mandate_digest
            != campaign.specification.get("research_mandate_digest")
            or not (mandate.valid_from <= now() < mandate.valid_until)
        ):
            campaign.status = "needs_attention"
            campaign.next_action = ("prepare_authorized_successor" if mandate is not None
                                    and mandate.status == "superseded"
                                    else "renew_weekly_research_mandate")
            campaign.terminal_reason = {"category": "research_mandate_unavailable",
                                        "bound_mandate_status": mandate.status if mandate else "missing"}
            return None
    queue = campaign.specification["research_queue"]
    if campaign.hypothesis_count >= len(queue):
        return None
    source = queue[campaign.hypothesis_count]
    campaign.terminal_reason = {}
    candidate_key = str(source.get('discovery_candidate_id', source['source_candidate_id']))
    request = (campaign.specification.get('method_design_requests') or {}).get(candidate_key)
    if (request and getattr(campaign, 'phase', None) == 'method_handoff'
            and campaign.next_action == 'authorize_accepted_requirements_successor'
            and now() >= datetime.fromisoformat(request['valid_until'])):
        campaign.status = 'needs_attention'
        campaign.next_action = 'prepare_authorized_successor'
        campaign.terminal_reason = {'category': 'method_authority_expired'}
        return None
    if candidate_key in (campaign.specification.get('method_escalation_assessment_requests') or {}):
        from app.services.method_escalation_assessment import advance_assessment_request
        return advance_assessment_request(db, campaign, candidate_key)
    draft = db.scalar(
        select(Task).where(
            Task.task_number == _stage_task_number(campaign, source, "D")
        )
    )
    if draft is None:
        campaign.phase = "hypothesis_draft"
        campaign.next_action = "draft_evidence_grounded_hypothesis"
        return _create_stage_task(
            db,
            campaign,
            source,
            suffix="D",
            title="Draft an evidence-grounded hypothesis card",
            contract=_stage_contract(db, campaign, source, stage="draft"),
            approval_required=False,
        )
    if draft.status != "succeeded":
        campaign.phase = "hypothesis_draft"
        campaign.next_action = "await_vm1_hypothesis_drafter"
        return draft
    candidate_key = str(source.get('discovery_candidate_id', source['source_candidate_id']))
    method_request = (campaign.specification.get('method_design_requests') or {}).get(candidate_key)
    if method_request is not None:
        from app.services.alpha_method_tasks import advance_method_task
        return advance_method_task(db, campaign, source, draft, method_request)
    summary = draft.result.get("summary", {})
    card = summary.get("hypothesis_card")
    if not isinstance(card, dict):
        requirement = summary.get(
            "engineering_requirement", {"category": "hypothesis_draft_missing"}
        )
        stages = (STRATEGY_ENGINEERING_STAGE, *STRATEGY_CORRECTION_STAGES)
        engineering = db.scalar(
            select(Task)
            .where(
                Task.task_number.in_(
                    [_stage_task_number(campaign, source, stage) for stage in stages]
                )
            )
            .order_by(Task.created_at.desc())
        )
        if engineering is None:
            engineering = _legacy_strategy_engineering_task(db, campaign, source)
        if engineering is None:
            engineering = _create_strategy_engineering_task(
                db, campaign, source, requirement
            )
        elif (
            _requires_admission_handoff_recovery(engineering)
            and (current_stage := engineering.task_number.rsplit("-", 1)[-1])
            in stages[:-1]
        ):
            next_stage = stages[stages.index(current_stage) + 1]
            rejected = engineering
            engineering = _create_strategy_engineering_task(
                db,
                campaign,
                source,
                requirement,
                stage=next_stage,
                parent_task_id=rejected.id,
            )
            _append_event(
                db,
                campaign,
                "strategy_admission_handoff_correction_created",
                "alpha-campaign-director",
                {
                    "rejected_task_id": str(rejected.id),
                    "correction_task_id": str(engineering.id),
                    "correction_plan_digest": engineering.plan_digest,
                    "correction_stage": next_stage,
                },
            )
        elif (
            correction := (
                _independent_review_correction(engineering)
                or _scope_budget_correction(engineering)
                or _validation_runtime_correction(engineering)
            )
        ) is not None and (
            current_stage := engineering.task_number.rsplit("-", 1)[-1]
        ) in stages[:-1]:
            next_stage = stages[stages.index(current_stage) + 1]
            rejected = engineering
            engineering = _create_strategy_engineering_task(
                db,
                campaign,
                source,
                requirement,
                stage=next_stage,
                correction_feedback=correction,
                parent_task_id=rejected.id,
            )
            _append_event(
                db,
                campaign,
                "strategy_correction_created",
                "alpha-campaign-director",
                {
                    "rejected_task_id": str(rejected.id),
                    "correction_task_id": str(engineering.id),
                    "correction_plan_digest": engineering.plan_digest,
                    "correction_stage": next_stage,
                },
            )
        from app.services.alpha_coverage_successor import reconcile_coverage_successor

        coverage_task, coverage_handled = reconcile_coverage_successor(db, campaign, engineering)
        if coverage_handled and coverage_task is None:
            # Returning the failed parent would make reconcile_campaign overwrite
            # the durable review/pending state with a generic terminal failure.
            return None
        if coverage_task is not None:
            engineering = coverage_task
        _release_legacy_hypothesis_engineering_approval(db, engineering)
        campaign.phase = "strategy_engineering"
        if engineering.status == "pending_approval":
            campaign.next_action = "founder_strategy_engineering_approval"
        elif engineering.status in {"queued", "in_progress", "running"}:
            campaign.status = "running"
            campaign.next_action = "await_bounded_strategy_engineering"
        elif engineering.status == "succeeded":
            campaign.status = "needs_attention"
            campaign.next_action = "founder_merge_strategy_and_rebind_source_commit"
            campaign.terminal_reason = {
                "category": "strategy_engineering_completed",
                "task_id": str(engineering.id),
                "result": engineering.result,
            }
        else:
            campaign.status = "needs_attention"
            campaign.next_action = "strategy_engineering_failed"
            campaign.terminal_reason = {
                "category": "strategy_engineering_failed",
                "task_id": str(engineering.id),
                "status": engineering.status,
                "result": engineering.result,
            }
        return engineering
    if delegated:
        approval_receipt = {
            "actor": mandate.approved_by,
            "approved_at": mandate.approved_at.isoformat(),
            "plan_digest": mandate.mandate_digest,
            "delegation": "weekly_no_capital_research_mandate",
        }
    else:
        confirmation = db.scalar(
            select(Task).where(
                Task.task_number == _stage_task_number(campaign, source, "C")
            )
        )
        if confirmation is None:
            campaign.phase = "hypothesis_approval"
            campaign.next_action = "founder_hypothesis_card_approval"
            return _create_stage_task(
                db,
                campaign,
                source,
                suffix="C",
                title=f"Approve hypothesis card: {card['title']}",
                contract=_stage_contract(
                    db, campaign, source, stage="draft", hypothesis_card=card
                ),
                approval_required=True,
            )
        if confirmation.status == "succeeded":
            approved = confirmation.result["summary"]
            approval_receipt = {
                "actor": approved["approved_by"],
                "approved_at": approved["approved_at"],
                "plan_digest": approved["plan_digest"],
            }
        else:
            approval = db.scalar(
                select(TaskApproval).where(TaskApproval.task_id == confirmation.id)
            )
            if approval is None or approval.status != "approved":
                campaign.phase = "hypothesis_approval"
                campaign.next_action = "founder_hypothesis_card_approval"
                return confirmation
            consume_task_approval(db, confirmation, now())
            confirmation.status = "succeeded"
            confirmation.completed_at = now()
            confirmation.result = {
                "summary": {
                    "card_digest": digest_document(card),
                    "approved_by": approval.decided_by,
                    "approved_at": approval.issued_at.isoformat(),
                    "plan_digest": approval.plan_digest,
                }
            }
            append_task_event(
                db,
                confirmation,
                "task_succeeded",
                "Founder approved the immutable hypothesis card.",
                payload=confirmation.result["summary"],
            )
            approval_receipt = {
                "actor": approval.decided_by,
                "approved_at": approval.issued_at.isoformat(),
                "plan_digest": approval.plan_digest,
            }
    qualification_task = db.scalar(
        select(Task).where(
            Task.task_number == _stage_task_number(campaign, source, "Q")
        )
    )
    if qualification_task is None:
        campaign.phase = "strategy_qualification"
        campaign.next_action = "compile_and_independently_review_strategy"
        return _create_stage_task(
            db,
            campaign,
            source,
            suffix="Q",
            title="Compile and qualify the approved Bulletproof strategy",
            contract=_stage_contract(
                db,
                campaign,
                source,
                stage="qualify",
                hypothesis_card=card,
                card_approval=approval_receipt,
            ),
            approval_required=False,
        )
    if qualification_task.status != "succeeded":
        campaign.phase = "strategy_qualification"
        campaign.next_action = "await_vm1_strategy_qualification"
        return qualification_task
    qualification = _qualification_from_result(qualification_task.result)
    if (
        not isinstance(qualification, dict)
        or not _qualification_ready_for_independent_review(qualification)
        or not isinstance(qualification.get("card"), dict)
        or not isinstance(qualification.get("artifact_bundle"), dict)
    ):
        campaign.status = "needs_attention"
        campaign.phase = "strategy_engineering"
        campaign.next_action = "bounded_strategy_engineering"
        campaign.terminal_reason = {
            "category": "strategy_not_qualified",
            "qualification": qualification,
        }
        return qualification_task
    expected_card = deepcopy(card)
    expected_card.update(
        {
            "status": "confirmed",
            "confirmed_by": approval_receipt["actor"],
            "confirmed_at": approval_receipt["approved_at"],
        }
    )
    for field in ("claim", "entry", "exit"):
        if field in expected_card.get("field_provenance", {}):
            expected_card["field_provenance"][field]["state"] = "confirmed"
    frozen = qualification_task.input_contract
    expected_dataset = {
        key: frozen.get(key)
        for key in (
            "dataset_build_id",
            "dataset_digest",
            "venue",
            "instrument",
            "timeframe",
        )
    }
    expected_window = {
        "start": frozen.get("window_start"),
        "end": frozen.get("window_end"),
    }
    if (
        qualification["card"] != expected_card
        or qualification.get("card_digest") != digest_document(expected_card)
        or expected_card.get("research_question")
        != " ".join(source["question"].split())
        or expected_card.get("dataset_binding") != expected_dataset
        or expected_card.get("execution_window") != expected_window
        or qualification.get("dataset") != expected_dataset
        or qualification.get("window") != expected_window
        or qualification.get("parameter_grid") != expected_card.get("parameters")
    ):
        campaign.status = "needs_attention"
        campaign.phase = "strategy_qualification"
        campaign.next_action = "repair_qualification_approval_binding"
        campaign.terminal_reason = {
            "category": "qualification_differs_from_approved_card"
        }
        return qualification_task
    if not _qualification_dataset_bindings_match(campaign, source, qualification):
        retired = _retire_stale_execution_tasks(
            db,
            campaign,
            source,
            qualification_task_id=qualification_task.id,
        )
        campaign.status = "needs_attention"
        campaign.phase = "strategy_qualification"
        campaign.next_action = "rebind_native_strategy_to_admitted_data_evidence"
        campaign.terminal_reason = {
            "category": "qualification_dataset_binding_mismatch",
            "qualification_task_id": str(qualification_task.id),
            "retired_execution_task_ids": [str(task.id) for task in retired],
        }
        return qualification_task
    if not _qualification_overlap_admission_matches(campaign, source, qualification):
        retired = _retire_stale_execution_tasks(
            db,
            campaign,
            source,
            qualification_task_id=qualification_task.id,
        )
        campaign.status = "needs_attention"
        campaign.phase = "strategy_qualification"
        campaign.next_action = "requalify_native_strategy_with_overlap_admission"
        campaign.terminal_reason = {
            "category": "qualification_overlap_admission_missing_or_invalid",
            "qualification_task_id": str(qualification_task.id),
            "retired_execution_task_ids": [str(task.id) for task in retired],
        }
        return qualification_task
    identities = [
        task_producer_identity(db, task) for task in (draft, qualification_task)
    ]
    if any(identity is None for identity in identities):
        campaign.phase = "independent_strategy_review"
        campaign.next_action = "repair_strategy_producer_provenance"
        campaign.terminal_reason = {"category": "strategy_producer_identity_missing"}
        return qualification_task
    producers = [UUID(identity["agent_id"]) for identity in identities]
    subject = {
        "campaign_digest": campaign.campaign_digest,
        "question_digest": digest_document(
            {"question": " ".join(source["question"].split())}
        ),
        "source_commit": campaign.specification["bulletproof_source_commit"],
        "qualification_task_id": str(qualification_task.id),
        "card_digest": digest_document(qualification["card"]),
        "artifact_bundle_digest": digest_document(qualification["artifact_bundle"]),
        "producer_agent_ids": sorted({str(actor) for actor in producers}),
        "producer_identities": identities,
        "qualifier_identity": identities[1],
    }
    subject_digest = digest_document(subject)
    review_route = db.scalar(
        select(EvaluationRoute)
        .where(
            EvaluationRoute.subject_type == "alpha_strategy_qualification",
            EvaluationRoute.subject_id == str(qualification_task.id),
            EvaluationRoute.subject_digest == subject_digest,
        )
        .order_by(EvaluationRoute.created_at.desc())
        .limit(1)
    )
    if review_route is None:
        routed_producers = [
            ProducerIdentity(actor=identity["agent_id"], **identity)
            for identity in identities
        ]
        review_route = create_route(
            db,
            EvaluationRouteCreate(
                subject_type="alpha_strategy_qualification",
                subject_id=str(qualification_task.id),
                subject_digest=subject_digest,
                producer=routed_producers[1],
                excluded_producers=routed_producers,
                required_review_kinds=["strategy_spec", "causality_leakage"],
                requested_by="alpha-campaign-director",
            ),
        )
    elif review_route.status == "assigned":
        review_route = _supersede_stale_strategy_review_route(db, review_route, subject)
        review_route = _supersede_failed_strategy_review_route(
            db, review_route, subject
        )
    elif review_route.status == "blocked":
        review_route = retry_blocked_route(db, review_route)
    _materialize_strategy_review_tasks(db, review_route, subject, qualification)
    review_arguments = {
        "subject_digest": subject_digest,
        "producer_agent_id": producers[1],
        "excluded_agent_ids": producers,
        "excluded_identities": identities,
        "qualifier_identity": identities[1],
    }
    reviews = validated_alpha_strategy_reviews(
        db,
        review_route,
        **review_arguments,
    )
    if review_route.status == "completed" and reviews is None:
        campaign.status = "needs_attention"
        campaign.phase = "complete"
        campaign.next_action = "operator_review"
        campaign.terminal_reason = {
            "category": "independent_strategy_review_invalid",
            "route_id": str(review_route.id),
        }
        return qualification_task
    if reviews is not None and any(item.verdict == "reject" for item in reviews):
        _retain_strategy_review_rejection(
            db, campaign, source, qualification, review_route, reviews
        )
        return None
    if not alpha_strategy_reviews_approved(db, review_route, **review_arguments):
        campaign.phase = "independent_strategy_review"
        campaign.next_action = ("restore_independent_reviewer_capacity"
            if review_route.blocked_reason.get('category') == 'evaluator_dispatch_stalled'
            else "route_independent_strategy_review")
        campaign.terminal_reason = {
            "category": "independent_strategy_review_pending",
            "subject": subject,
            "subject_digest": subject_digest,
            "route_id": str(review_route.id) if review_route else None,
            "route_status": review_route.status,
            "routing_blockers": review_route.blocked_reason,
        }
        return qualification_task
    independence = require_independence(db, review_route)
    qualification = _complete_independent_qualification(
        qualification,
        review_route=review_route,
        independence=independence,
        subject=subject,
    )
    campaign.terminal_reason = {}
    execution = _execution_task(db, campaign, source)
    execution_stage = "E"
    if (
        execution is not None
        and execution.input_contract.get("qualification", {}).get("qualified")
        is not True
    ):
        _supersede_malformed_execution_task(db, execution, successor_stage="E2")
        execution = None
        execution_stage = "E2"
    if execution is None:
        campaign.phase = "execution" if delegated else "execution_approval"
        campaign.next_action = (
            "await_native_bulletproof_execution"
            if delegated
            else "founder_execution_approval"
        )
        return _create_stage_task(
            db,
            campaign,
            source,
            suffix=execution_stage,
            title=f"Approve bounded Tier2B execution: {card['title']}",
            contract=_stage_contract(
                db,
                campaign,
                source,
                stage="execute",
                hypothesis_card=qualification["card"],
                qualification=qualification,
            ),
            approval_required=not delegated,
        )
    campaign.phase = (
        "execution" if execution.status != "pending_approval" else "execution_approval"
    )
    campaign.next_action = (
        "founder_execution_approval"
        if execution.status == "pending_approval"
        else "await_native_bulletproof_execution"
    )
    return execution


def _dataset_path(db: Session, campaign: AlphaCampaign, binding: dict) -> str:
    build = db.get(ResearchDatasetBuild, binding["dataset_build_id"])
    manifest = db.get(ResearchDatasetManifest, build.manifest_id) if build else None
    if manifest is None:
        raise HTTPException(409, "Admitted campaign dataset manifest is unavailable.")
    uris = [
        str(item.get("uri", ""))
        for item in manifest.manifest.get("source_objects", [])
        if str(item.get("uri", "")).startswith("file://")
    ]
    if len(uris) != 1:
        raise HTTPException(
            409, "Alpha execution requires exactly one immutable local panel URI."
        )
    path = Path(uris[0].removeprefix("file://")).resolve(strict=False)
    allowed_root = Path("/home/omenka/Projects/bulletproof_bt/research_data").resolve(
        strict=False
    )
    if not path.is_relative_to(allowed_root) or path.suffix != ".parquet":
        raise HTTPException(409, "Admitted panel path is outside the read-only lake.")
    return str(path)


def _ensure_execution_task(db: Session, campaign: AlphaCampaign) -> Task | None:
    if campaign.status != "running":
        return None
    if campaign.specification.get("execution_protocol") in {
        "alpha003-governed-v1",
        "alpha004-delegated-v1",
    }:
        return _advance_governed_pipeline(db, campaign)
    if campaign.specification.get("execution_protocol") != "alpha002-native-v1":
        return None
    queue = campaign.specification["research_queue"]
    if campaign.hypothesis_count >= len(queue):
        return None
    source = queue[campaign.hypothesis_count]
    task_number = _execution_task_number(campaign, source)
    existing = db.scalar(select(Task).where(Task.task_number == task_number))
    if existing is not None:
        return existing
    binding = campaign.specification["dataset_bindings"][0]
    question = " ".join(source["question"].split())
    from app.schemas.retrieval import HybridRetrievalRequest
    from app.services.evidence import ORCHESTRATOR_ACCESS
    from app.services.retrieval import hybrid_search

    try:
        retrieval = hybrid_search(
            db,
            HybridRetrievalRequest(query=question, limit=5),
            ORCHESTRATOR_ACCESS,
        )
        citations = [
            {
                "object_id": str(hit["object_id"]),
                "content_digest": hit["citation"]["content_digest"],
                "coordinates": hit["citation"]["coordinates"],
                "text": hit["text"][:1200],
                "confidence": hit["confidence"],
            }
            for hit in retrieval["hits"]
        ]
        corpus_digest = retrieval["corpus_digest"]
        retrieval_abstained = retrieval["abstained"]
    except HTTPException as exc:
        citations = []
        corpus_digest = None
        retrieval_abstained = True
        retrieval_error = str(exc.detail)
    task = build_task(
        TaskCreate(
            task_number=task_number,
            project="bulletproof_bt",
            task_type="alpha_research_execution",
            title=f"ALPHA-002 question {source['rank']}: {question[:180]}",
            objective=(
                "Produce a reproducible, no-capital answer using the exact admitted "
                "dataset and Bulletproof classic engine, or retain a bounded "
                "strategy-engineering requirement without substituting a proxy."
            ),
            priority=85,
            risk_level=0,
            created_by="alpha-campaign-director",
            input_contract={
                "repository": "bulletproof_bt",
                "workflow": "alpha-research-execution",
                "base_ref": campaign.specification["bulletproof_source_commit"],
                "campaign_id": str(campaign.id),
                "campaign_digest": campaign.campaign_digest,
                "source_candidate_id": source["source_candidate_id"],
                "source_candidate_digest": source["source_candidate_digest"],
                "question": question,
                "question_digest": digest_document({"question": question}),
                "domain_key": source["domain_key"],
                "dataset_build_id": binding["dataset_build_id"],
                "dataset_digest": binding["dataset_digest"],
                "dataset_path": _dataset_path(db, campaign, binding),
                "memory_database": (
                    "/home/omenka/.local/state/invariance-swarm/alpha002-memory.sqlite"
                ),
                "bundle_root": (
                    "/home/omenka/.local/share/invariance-swarm/alpha002-bundles"
                ),
                "dataset_key": binding["dataset_key"],
                "instrument": campaign.specification["allowed_instruments"][0],
                "timeframe": "1m",
                "tier": "Tier2B",
                "max_variants": campaign.budget["max_variants_per_hypothesis"],
                "research_context": {
                    "corpus_digest": corpus_digest,
                    "abstained": retrieval_abstained,
                    "citations": citations,
                    **(
                        {"error": retrieval_error}
                        if "retrieval_error" in locals()
                        else {}
                    ),
                },
                "authority": "no_capital",
            },
            expected_outputs=[
                "cited hypothesis card or bounded engineering requirement",
                "classic-engine truth receipt when executable",
                "digest-finalized evidence bundle",
            ],
            acceptance_criteria=[
                "exact question and immutable dataset bindings are preserved",
                "unsupported questions are not mapped to similar strategies",
                "no capital, order, promotion or self-approval authority exists",
            ],
            approval_policy={
                "kind": "registry_gate",
                "risk": 0,
                "campaign_activation_digest": campaign.campaign_digest,
            },
            approval_required=False,
            required_capabilities=[
                "alpha-research-execution",
                "backtesting",
                "research-audit",
            ],
            allowed_machines=["vm1-developer"],
            max_attempts=3,
        )
    )
    persist_new_task(db, task)
    db.add(
        FounderNotification(
            kind="alpha_campaign_update",
            entity_id=task.id,
            deduplication_key=f"alpha-task-ready:{task.id}:{task.plan_digest}",
            state="pending",
            payload={
                "campaign_id": str(campaign.id),
                "task_id": str(task.id),
                "state": "queued",
                "phase": "await_vm1_executor",
                "summary": question[:500],
            },
        )
    )
    _append_event(
        db,
        campaign,
        "execution_task_created",
        "alpha-campaign-director",
        {
            "task_id": str(task.id),
            "task_number": task.task_number,
            "source_candidate_id": source["source_candidate_id"],
            "question_digest": task.input_contract["question_digest"],
        },
    )
    return task


def _publication_envelope_from_result(result: dict) -> dict | None:
    from app.contracts.research_handoff import decode as decode_handoff
    summary = result.get("summary", {})
    handoff = decode_handoff(result.get("downstream_handoff", {}) or {})
    publication_envelope = (
        handoff.get("publication_envelope") if isinstance(handoff, dict) else None
    )
    if publication_envelope is None and isinstance(summary, dict):
        publication_envelope = summary.get("publication_envelope")
    return publication_envelope if isinstance(publication_envelope, dict) else None


def _qualification_from_result(result: dict) -> dict | None:
    from app.contracts.research_handoff import decode as decode_handoff
    summary = result.get("summary", {})
    handoff = decode_handoff(result.get("downstream_handoff", {}) or {})
    qualification = handoff.get("qualification") if isinstance(handoff, dict) else None
    if qualification is None and isinstance(summary, dict):
        qualification = summary.get("qualification")
    return qualification if isinstance(qualification, dict) else None


def _qualification_ready_for_independent_review(qualification: dict) -> bool:
    """Accept deterministic compilation while preserving the independent gate."""
    if qualification.get("qualified") is True:
        return True
    card = qualification.get("card")
    review = qualification.get("review")
    if (
        not isinstance(card, dict)
        or card.get("independent_review_required") is not True
        or not isinstance(review, dict)
        or review.get("blockers") not in ([], ())
    ):
        return False
    gates = review.get("gates")
    required = {
        "schema_valid",
        "causality_valid",
        "strategy_compilable",
        "leakage_review_passed",
        "auxiliary_joins_backward",
        "independent_review_complete",
    }
    if not isinstance(gates, dict) or not required.issubset(gates):
        return False
    return gates["independent_review_complete"] is False and all(
        value is True
        for name, value in gates.items()
        if name != "independent_review_complete"
    )


def _qualification_dataset_bindings_match(
    campaign: AlphaCampaign, source: dict, qualification: dict
) -> bool:
    """Require native provenance to equal the campaign's DATA admission identities."""
    artifact_bundle = qualification.get("artifact_bundle")
    hypothesis = (
        artifact_bundle.get("engine_hypothesis_yaml")
        if isinstance(artifact_bundle, dict)
        else None
    )
    immutable = (
        hypothesis.get("immutable_contract") if isinstance(hypothesis, dict) else None
    )
    expected = (
        immutable.get("dataset_bindings") if isinstance(immutable, dict) else None
    )
    if expected in (None, []):
        return True
    if not isinstance(expected, list):
        return False
    actual = {}
    for binding in _source_bindings(campaign, source):
        instruments = binding.get("instruments", [])
        if len(instruments) != 1:
            return False
        normalized = dict(binding)
        if len(normalized.get("partition_digests", [])) == 1:
            normalized["partition_digest"] = normalized["partition_digests"][0]
        actual[instruments[0]] = normalized
    expected_by_instrument = {
        item.get("instrument"): item for item in expected if isinstance(item, dict)
    }
    if None in expected_by_instrument or set(actual) != set(expected_by_instrument):
        return False
    return all(
        all(field in item for field in TRUSTED_DATASET_BINDING_FIELDS)
        and all(
            str(actual[instrument].get(field)) == str(item[field])
            for field in TRUSTED_DATASET_BINDING_FIELDS
        )
        for instrument, item in expected_by_instrument.items()
    )


def _qualification_overlap_admission_matches(
    campaign: AlphaCampaign, source: dict, qualification: dict
) -> bool:
    """Require Bulletproof's file-backed overlap proof for multi-asset execution."""
    bindings = _source_bindings(campaign, source)
    if len(bindings) < 2:
        return True
    receipt = qualification.get("overlap_admission_receipt")
    if not isinstance(receipt, dict):
        return False
    document = {key: value for key, value in receipt.items() if key != "record_digest"}
    expected_bindings = [
        {
            "instrument": item["instruments"][0],
            "dataset_build_id": str(item["dataset_build_id"]),
            "dataset_digest": item["dataset_digest"],
        }
        for item in bindings
        if len(item.get("instruments", [])) == 1
    ]
    if len(expected_bindings) != len(bindings):
        return False
    try:
        admitted_start = datetime.fromisoformat(
            str(receipt["admitted_start"]).replace("Z", "+00:00")
        )
        admitted_end = datetime.fromisoformat(
            str(receipt["admitted_end"]).replace("Z", "+00:00")
        )
        window_start = datetime.fromisoformat(
            str(campaign.specification["execution_window_start"]).replace("Z", "+00:00")
        )
        window_end = datetime.fromisoformat(
            str(campaign.specification["execution_window_end"]).replace("Z", "+00:00")
        )
        minimum_days = int(receipt["minimum_contiguous_days"])
    except (KeyError, TypeError, ValueError):
        return False
    timestamps = (admitted_start, admitted_end, window_start, window_end)
    if any(value.utcoffset() != timedelta(0) for value in timestamps):
        return False
    return (
        receipt.get("schema_version") == "alpha-basket-overlap-admission-v1.0.0"
        and receipt.get("authority") == "DATA-002/003"
        and receipt.get("record_digest") == digest_document(document)
        and receipt.get("dataset_bindings") == expected_bindings
        and receipt.get("instruments")
        == sorted(item["instrument"] for item in expected_bindings)
        and minimum_days >= 365
        and admitted_start <= window_start
        and admitted_end >= window_end
    )


def _complete_independent_qualification(
    qualification: dict,
    *,
    review_route: EvaluationRoute,
    independence,
    subject: dict,
) -> dict:
    """Apply Bulletproof's independent-review promotion contract verbatim."""
    result = deepcopy(qualification)
    packet = {
        "route_id": str(review_route.id),
        "receipt_digest": independence.receipt_digest,
        "assertion": independence.assertion,
        "subject": subject,
        "verdict": independence.verdict,
    }
    result["governed_review"] = packet
    review = result.get("review")
    gates = review.get("gates") if isinstance(review, dict) else None
    if not isinstance(gates, dict) or "independent_review_complete" not in gates:
        raise HTTPException(409, "Qualification lacks its independent-review gate.")
    gates["independent_review_complete"] = True
    review["independent_of_drafter"] = True
    review["governed_review_receipt_digest"] = digest_document(packet)
    review["review_digest"] = digest_document(
        {key: value for key, value in review.items() if key != "review_digest"}
    )
    result["qualified"] = all(value is True for value in gates.values())
    result["qualification_scope"] = "independently_reviewed_execution"
    if result["qualified"] is not True:
        raise HTTPException(409, "Independent review did not satisfy every gate.")
    return result


def _supersede_malformed_execution_task(
    db: Session,
    task: Task,
    *,
    successor_stage: str,
) -> None:
    """Retain a never-started malformed contract and cancel its pending approval."""
    embedded = task.input_contract.get("qualification", {})
    if embedded.get("qualified") is True:
        return
    if task.status != "pending_approval":
        raise HTTPException(
            409,
            "Malformed execution contract is not safely supersedable while active.",
        )
    approval = db.scalar(select(TaskApproval).where(TaskApproval.task_id == task.id))
    if approval is None or approval.status != "pending":
        raise HTTPException(
            409, "Malformed execution approval is not safely supersedable."
        )
    decide_task(
        db,
        approval,
        actor="alpha-campaign-director",
        reason=(
            "Superseded by an immutable execution contract that incorporates the "
            "completed independent-review qualification."
        ),
        action="reject",
    )
    append_task_event(
        db,
        task,
        "task_contract_superseded",
        "Malformed execution qualification was retained and replaced.",
        payload={"successor_stage": successor_stage},
    )


def _consume_completed_execution_task(
    db: Session, campaign: AlphaCampaign, task: Task
) -> bool:
    if task.status != "succeeded":
        return False
    summary = task.result.get("summary", {})
    raw_attempt = summary.get("alpha_campaign_attempt")
    if not isinstance(raw_attempt, dict):
        raise HTTPException(
            409, "Completed alpha task lacks a campaign attempt receipt."
        )
    publication_envelope = _publication_envelope_from_result(task.result)
    learning = None
    if publication_envelope is not None:
        from app.services.alpha_publication import publish_execution
        from app.services.research_learning import publication_link

        governed = publication_envelope.get("schema_version") == "alpha003-publication-envelope-v1.0.0"
        if governed and (
            publication_envelope.get("task_id") != str(task.id)
            or publication_envelope.get("campaign_digest") != campaign.campaign_digest
            or publication_envelope.get("source_commit") != campaign.specification["bulletproof_source_commit"]
            or raw_attempt.get("expected_campaign_digest") != campaign.campaign_digest
        ):
            raise HTTPException(409, "Publication envelope does not match the retained task.")
        publication = publish_execution(db, publication_envelope)
        raw_attempt = {
            **raw_attempt,
            "governed_bridge_id": publication["bridge_id"],
            "outcome": publication["outcome"],
            "failure_stage": None,
            "gate_report": publication["gate_report"],
            "evidence_digests": publication["evidence_digests"],
        }
    payload = AlphaCampaignAttemptCreate.model_validate(raw_attempt)
    if publication_envelope is not None and governed:
        learning = publication_link(campaign, task, publication_envelope, publication, payload)
        # Publication commits its own checkpoints. Reacquire the campaign lock
        # before deduplication, budget accounting and appending the next event.
        db.refresh(campaign, with_for_update=True)
    existing = db.scalar(
        select(AlphaCampaignAttempt).where(
            (AlphaCampaignAttempt.campaign_id == campaign.id)
            & (AlphaCampaignAttempt.attempt_key == payload.attempt_key)
        )
    )
    if existing is not None:
        record_attempt(db, campaign, payload)
        if learning is not None:
            prior = db.scalar(select(AlphaCampaignEvent).where(
                AlphaCampaignEvent.campaign_id == campaign.id,
                AlphaCampaignEvent.event_type == "execution_task_consumed",
                AlphaCampaignEvent.payload["attempt_key"].astext == payload.attempt_key,
            ))
            if prior is not None and prior.payload.get("learning", learning) != learning:
                raise HTTPException(409, "Attempt already links different publication evidence.")
        return True
    record_attempt(db, campaign, payload, reconcile=False)
    _append_event(
        db,
        campaign,
        "execution_task_consumed",
        "alpha-campaign-director",
        {"task_id": str(task.id), "attempt_key": payload.attempt_key,
         **({"learning": learning} if learning is not None else {})},
    )
    db.add(
        FounderNotification(
            kind="alpha_campaign_update",
            entity_id=campaign.id,
            deduplication_key=(
                f"alpha-attempt:{campaign.id}:{payload.attempt_key}:"
                f"{payload.evidence_digests[0]}"
            ),
            state="pending",
            payload={
                "campaign_id": str(campaign.id),
                "task_id": str(task.id),
                "state": payload.outcome,
                "phase": payload.failure_stage or "terminal_evidence",
                "summary": payload.question[:500],
            },
        )
    )
    reconcile_campaign(db, campaign)
    return True


def _consume_execution_task(db: Session, campaign: AlphaCampaign) -> bool:
    queue = campaign.specification["research_queue"]
    if campaign.hypothesis_count >= len(queue):
        return False
    source = queue[campaign.hypothesis_count]
    if campaign.specification.get("execution_protocol") in {
        "alpha003-governed-v1",
        "alpha004-delegated-v1",
    }:
        task = _execution_task(db, campaign, source)
    else:
        number = _execution_task_number(campaign, source)
        task = db.scalar(select(Task).where(Task.task_number == number))
    if task is None:
        return False
    return _consume_completed_execution_task(db, campaign, task)


_IN_FLIGHT_EXECUTION_STATUSES = {"queued", "leased", "in_progress", "running"}


def _current_execution_task(db: Session, campaign: AlphaCampaign) -> Task | None:
    """Return the immutable execution task for the campaign's current question."""
    queue = campaign.specification.get("research_queue", [])
    if campaign.hypothesis_count >= len(queue):
        return None
    source = queue[campaign.hypothesis_count]
    protocol = campaign.specification.get("execution_protocol")
    if protocol in {"alpha003-governed-v1", "alpha004-delegated-v1"}:
        return _execution_task(db, campaign, source)
    elif protocol == "alpha002-native-v1":
        number = _execution_task_number(campaign, source)
    else:
        return None
    return db.scalar(select(Task).where(Task.task_number == number))


def _bound_dataset(campaign: AlphaCampaign, build_id, digest: str) -> bool:
    return any(
        item["dataset_build_id"] == str(build_id) and item["dataset_digest"] == digest
        for item in campaign.specification["dataset_bindings"]
    )


def record_attempt(
    db: Session, campaign: AlphaCampaign, payload: AlphaCampaignAttemptCreate, *,
    reconcile: bool = True,
) -> AlphaCampaignAttempt:
    if campaign.campaign_digest != payload.expected_campaign_digest:
        raise HTTPException(409, "Campaign digest changed before attempt publication.")
    if payload.source_commit != campaign.specification["bulletproof_source_commit"]:
        raise HTTPException(
            422, "Bulletproof source commit is outside the frozen campaign."
        )
    if not _bound_dataset(campaign, payload.dataset_build_id, payload.dataset_digest):
        raise HTTPException(
            422, "Attempt dataset is outside the admitted real-data campaign scope."
        )
    existing = db.scalar(
        select(AlphaCampaignAttempt).where(
            (AlphaCampaignAttempt.campaign_id == campaign.id)
            & (AlphaCampaignAttempt.attempt_key == payload.attempt_key)
        )
    )
    if existing is not None:
        existing_document = {
            key: value
            for key, value in payload.model_dump(
                mode="json", exclude={"expected_campaign_digest"}
            ).items()
        }
        stored_document = {key: getattr(existing, key) for key in existing_document}
        stored_document = AlphaCampaignAttemptCreate.model_validate(
            {**stored_document, "expected_campaign_digest": campaign.campaign_digest}
        ).model_dump(mode="json", exclude={"expected_campaign_digest"})
        if existing_document != stored_document:
            raise HTTPException(
                409, "Attempt key is already bound to different evidence."
            )
        return existing
    if campaign.status != "running":
        raise HTTPException(409, "Attempts are accepted only for running campaigns.")
    if payload.trial_count > campaign.budget["max_variants_per_hypothesis"]:
        raise HTTPException(422, "Attempt exceeds its frozen variant budget.")
    if campaign.hypothesis_count + 1 > campaign.budget["max_hypotheses"]:
        raise HTTPException(409, "Campaign hypothesis budget is exhausted.")
    if campaign.trial_count + payload.trial_count > campaign.budget["max_total_trials"]:
        raise HTTPException(409, "Campaign trial budget is exhausted.")
    actual_question_digest = digest_document(
        {"question": " ".join(payload.question.split())}
    )
    if actual_question_digest != payload.question_digest:
        raise HTTPException(409, "Question digest does not match normalized content.")
    source = next(
        (
            item
            for item in campaign.specification["research_queue"]
            if item["source_candidate_id"] == str(payload.source_candidate_id)
        ),
        None,
    )
    if (
        source is None
        or source["source_candidate_digest"] != payload.source_candidate_digest
        or " ".join(source["question"].split()) != " ".join(payload.question.split())
    ):
        raise HTTPException(
            422, "Attempt is not bound to a selected immutable discovery question."
        )
    prior_source_attempt = db.scalar(
        select(AlphaCampaignAttempt).where(
            (AlphaCampaignAttempt.campaign_id == campaign.id)
            & (AlphaCampaignAttempt.source_candidate_id == payload.source_candidate_id)
        )
    )
    if prior_source_attempt is not None:
        raise HTTPException(
            409, "Selected discovery question already has a retained campaign answer."
        )
    bridge = (
        db.get(GovernedResearchBridge, payload.governed_bridge_id)
        if payload.governed_bridge_id
        else None
    )
    if payload.outcome == "candidate":
        if bridge is None or bridge.state != "complete":
            raise HTTPException(
                422,
                "Candidate publication requires a complete governed Bulletproof bridge.",
            )
        dataset_document = bridge.proposal.get("dataset", {})
        bridge_dataset = next(
            (
                dataset_document.get(key)
                for key in ("dataset_digest", "content_digest", "digest")
                if dataset_document.get(key)
            ),
            None,
        )
        if bridge_dataset != payload.dataset_digest:
            raise HTTPException(
                422, "Candidate bridge is not bound to the admitted dataset digest."
            )
        if (
            "independently_reviewed" not in bridge.receipts
            or "published" not in bridge.receipts
        ):
            raise HTTPException(
                422,
                "Candidate bridge lacks independent-review or publication receipts.",
            )
    document = payload.model_dump(
        mode="json", exclude={"expected_campaign_digest", "attempt_key"}
    )
    ordinal = campaign.hypothesis_count + 1
    attempt_digest = digest_document(
        {
            "campaign_digest": campaign.campaign_digest,
            "ordinal": ordinal,
            "attempt_key": payload.attempt_key,
            "attempt": document,
        }
    )
    attempt = AlphaCampaignAttempt(
        campaign_id=campaign.id,
        ordinal=ordinal,
        attempt_key=payload.attempt_key,
        attempt_digest=attempt_digest,
        **document,
    )
    db.add(attempt)
    db.flush()
    campaign.hypothesis_count += 1
    campaign.trial_count += payload.trial_count
    campaign.heartbeat_at = now()
    campaign.terminal_reason = {}
    if payload.outcome == "candidate":
        campaign.status = "shadow_candidate"
        campaign.phase = "complete"
        campaign.next_action = "founder_shadow_review"
        campaign.candidate_attempt_id = attempt.id
        campaign.completed_at = campaign.heartbeat_at
        campaign.consecutive_failures = 0
    else:
        campaign.consecutive_failures = (
            campaign.consecutive_failures + 1 if payload.outcome == "failed" else 0
        )
        campaign.phase = "hypothesis"
        campaign.next_action = "compile_evidence_grounded_hypothesis"
    _append_event(
        db,
        campaign,
        "attempt_retained",
        "alpha-campaign-director" if payload.outcome == "deferred" else "alpha-research-runner",
        {
            "attempt_id": str(attempt.id),
            "attempt_digest": attempt.attempt_digest,
            "outcome": attempt.outcome,
            "evidence_digests": attempt.evidence_digests,
        },
    )
    if reconcile:
        reconcile_campaign(db, campaign)
    return attempt


def reconcile_campaign(db: Session, campaign: AlphaCampaign) -> None:
    # Receipt collection does not grant fresh execution authority. BT-009 still
    # verifies the consumed approval of the completed task before publication.
    from app.services.alpha_execution_preparation import reconcile_completed_smoke
    if reconcile_completed_smoke(db, campaign):
        return
    if campaign.status == "needs_attention" and campaign.next_action == "scientific_requirements_rejected":
        from app.services.alpha_requirements_handoff import hydrate_retained_rejection
        if hydrate_retained_rejection(db, campaign, verify_current=True):
            _retain_pre_authoring_deferral(db, campaign)
        return
    if (
        campaign.status == "needs_attention"
        and campaign.phase == "scientific_requirements_review"
        and campaign.next_action in {*PRE_AUTHORING_DEFERRALS, *PRE_AUTHORING_PLATFORM_BLOCKERS, "renew_weekly_research_mandate", "restore_requirements_producer_identity"}
    ):
        # Re-enter the normal mandate check and requirements gate. Do not
        # manufacture an outcome directly from a stale operator-status label.
        _append_event(db, campaign, "requirements_recovery_reconciled", "alpha-campaign-director", {
            "prior_action": campaign.next_action,
            "prior_reason": campaign.terminal_reason,
        })
        campaign.status = "running"
        campaign.completed_at = None
    campaign.heartbeat_at = now()
    terminal = campaign.terminal_reason or {}
    execution = _current_execution_task(db, campaign)
    if campaign.status == "needs_attention" and terminal.get("category") in {
        "qualification_dataset_binding_mismatch",
        "qualification_overlap_admission_missing_or_invalid",
    }:
        queue = campaign.specification.get("research_queue", [])
        qualification_task_id = terminal.get("qualification_task_id")
        try:
            qualification_uuid = UUID(str(qualification_task_id))
        except (TypeError, ValueError):
            qualification_uuid = None
        if campaign.hypothesis_count < len(queue) and qualification_uuid is not None:
            retired = _retire_stale_execution_tasks(
                db,
                campaign,
                queue[campaign.hypothesis_count],
                qualification_task_id=qualification_uuid,
            )
            if retired:
                prior_ids = terminal.get("retired_execution_task_ids", [])
                campaign.terminal_reason = {
                    **terminal,
                    "retired_execution_task_ids": sorted(
                        {
                            *(str(item) for item in prior_ids if isinstance(item, str)),
                            *(str(task.id) for task in retired),
                        }
                    ),
                }
    if (
        campaign.status == "needs_attention"
        and terminal.get("category") == "strategy_not_qualified"
        and isinstance(terminal.get("qualification"), dict)
        and _qualification_ready_for_independent_review(terminal["qualification"])
    ):
        campaign.status = "running"
        campaign.completed_at = None
        campaign.terminal_reason = {}
        _append_event(
            db,
            campaign,
            "deterministic_qualification_recovered",
            "alpha-campaign-director",
            {
                "prior_terminal_category": "strategy_not_qualified",
                "next_gate": "independent_strategy_review",
            },
        )
    if (
        campaign.status == "completed_no_candidate"
        and terminal.get("category") == "duration_budget_exhausted"
        and execution is not None
        and execution.status in {*_IN_FLIGHT_EXECUTION_STATUSES, "succeeded"}
    ):
        campaign.status = "running"
        campaign.phase = "execution"
        campaign.next_action = "await_native_bulletproof_execution"
        campaign.completed_at = None
        campaign.terminal_reason = {}
        _append_event(
            db,
            campaign,
            "inflight_execution_recovered",
            "alpha-campaign-director",
            {
                "task_id": str(execution.id),
                "task_number": execution.task_number,
                "task_status": execution.status,
                "prior_terminal_category": "duration_budget_exhausted",
            },
        )
    if campaign.status == "needs_attention" and terminal.get("category") in {
        "governed_pipeline_task_failed",
        "strategy_engineering_failed",
    }:
        try:
            failed_task_id = UUID(str(terminal.get("task_id")))
        except (TypeError, ValueError):
            failed_task_id = None
        failed_task = db.get(Task, failed_task_id) if failed_task_id else None
        failed_task_status = getattr(failed_task, "status", None)
        if (
            terminal.get("category") == "governed_pipeline_task_failed"
            and failed_task is not None
            and failed_task_status
            in {
            "pending_approval",
            "queued",
            "leased",
            "in_progress",
            "running",
            "succeeded",
            }
        ):
            prior_terminal_reason = dict(campaign.terminal_reason)
            campaign.status = "running"
            campaign.phase = "recovery"
            campaign.next_action = "reconcile_recovered_pipeline_task"
            campaign.completed_at = None
            campaign.terminal_reason = {}
            _append_event(
                db,
                campaign,
                "pipeline_task_resume_reconciled",
                "alpha-campaign-director",
                {
                    "task_id": str(failed_task.id),
                    "task_number": getattr(
                        failed_task, "task_number", terminal.get("task_number")
                    ),
                    "task_status": failed_task_status,
                    "prior_terminal_reason": prior_terminal_reason,
                },
            )
            return
        representation_failure = (
            _invalid_representation_contract(campaign, failed_task)
            if failed_task is not None
            else None
        )
        if failed_task is not None and representation_failure is not None:
            campaign.status = "running"
            campaign.completed_at = None
            campaign.terminal_reason = {}
            _retain_invalid_representation_contract(
                db, campaign, failed_task, representation_failure
            )
            return
        correction = (
            (
                _independent_review_correction(failed_task)
                or _scope_budget_correction(failed_task)
                or _validation_runtime_correction(failed_task)
            )
            if failed_task is not None
            else None
        )
        admission_recovery = (
            failed_task is not None
            and correction is None
            and _requires_admission_handoff_recovery(failed_task)
        )
        failed_stage = (
            failed_task.task_number.rsplit("-", 1)[-1]
            if failed_task is not None
            and isinstance(getattr(failed_task, "task_number", None), str)
            else None
        )
        if (
            failed_task is not None
            and correction is not None
            and failed_stage == STRATEGY_CORRECTION_STAGES[-1]
            and failed_task.failure.get("error_category")
            == "independent_review_rejected"
        ):
            campaign.status = "running"
            campaign.completed_at = None
            campaign.terminal_reason = {}
            _retain_exhausted_strategy_engineering(
                db, campaign, failed_task, correction
            )
        elif failed_task is not None and (correction or admission_recovery):
            campaign.status = "running"
            campaign.phase = "strategy_engineering"
            campaign.next_action = (
                "create_admission_bound_strategy_correction"
                if admission_recovery
                else "create_review_bound_strategy_correction"
            )
            campaign.completed_at = None
            campaign.terminal_reason = {}
            _append_event(
                db,
                campaign,
                (
                    "strategy_admission_handoff_recovery"
                    if admission_recovery
                    else "strategy_correction_recovery"
                ),
                "alpha-campaign-director",
                {"rejected_task_id": str(failed_task.id)},
            )
    if (
        campaign.status == "needs_attention"
        and terminal.get("category") == "strategy_engineering_failed"
    ):
        try:
            engineering_task_id = UUID(str(terminal.get("task_id")))
        except (TypeError, ValueError):
            engineering_task_id = None
        engineering = db.get(Task, engineering_task_id) if engineering_task_id else None
        if engineering is not None and engineering.status in {
            "pending_approval",
            "queued",
            "leased",
            "in_progress",
            "running",
            "succeeded",
        }:
            campaign.status = "running"
            campaign.completed_at = None
            campaign.terminal_reason = {}
    if campaign.status != "running":
        return
    if _consume_execution_task(db, campaign):
        return
    execution = _current_execution_task(db, campaign)
    if execution is not None and execution.status in _IN_FLIGHT_EXECUTION_STATUSES:
        campaign.phase = "execution"
        campaign.next_action = {
            "queued": "await_vm1_executor",
            "leased": "executor_lease_acquired",
            "in_progress": "native_bulletproof_execution",
            "running": "native_bulletproof_execution",
        }[execution.status]
        return
    deadline = campaign.activated_at + timedelta(
        seconds=campaign.budget["max_duration_seconds"]
    )
    reason = None
    if campaign.heartbeat_at >= deadline:
        reason = {"category": "duration_budget_exhausted"}
    elif campaign.consecutive_failures >= campaign.budget["max_consecutive_failures"]:
        campaign.status = "needs_attention"
        campaign.phase = "complete"
        campaign.next_action = "operator_review"
        campaign.completed_at = campaign.heartbeat_at
        campaign.terminal_reason = {"category": "consecutive_failure_limit"}
        from app.services.task_expiry import reconcile_expired_tasks
        reconcile_expired_tasks(db)
        _append_event(
            db,
            campaign,
            "campaign_needs_attention",
            "alpha-campaign-director",
            campaign.terminal_reason,
        )
        return
    elif campaign.hypothesis_count >= len(campaign.specification["research_queue"]):
        reason = {"category": "selected_research_queue_exhausted"}
    elif campaign.hypothesis_count >= campaign.budget["max_hypotheses"]:
        reason = {"category": "hypothesis_budget_exhausted"}
    elif campaign.trial_count >= campaign.budget["max_total_trials"]:
        reason = {"category": "trial_budget_exhausted"}
    if reason:
        campaign.status = "completed_no_candidate"
        campaign.phase = "complete"
        campaign.next_action = "founder_closeout_review"
        campaign.completed_at = campaign.heartbeat_at
        campaign.terminal_reason = reason
        from app.services.task_expiry import reconcile_expired_tasks
        reconcile_expired_tasks(db)
        _append_event(
            db,
            campaign,
            "campaign_completed_no_candidate",
            "alpha-campaign-director",
            reason,
        )
        return
    if campaign.specification.get("execution_protocol") in {
        "alpha003-governed-v1",
        "alpha004-delegated-v1",
    }:
        task = _advance_governed_pipeline(db, campaign)
        if task is not None and task.status in {"failed", "cancelled"}:
            campaign.status = "needs_attention"
            campaign.phase = "complete"
            campaign.next_action = "operator_review"
            campaign.completed_at = campaign.heartbeat_at
            campaign.terminal_reason = {
                "category": f"governed_pipeline_task_{task.status}",
                "task_id": str(task.id),
                "task_number": task.task_number,
                "failure": task.failure,
            }
            _append_event(
                db,
                campaign,
                "campaign_needs_attention",
                "alpha-campaign-director",
                campaign.terminal_reason,
            )
        return
    task = _ensure_execution_task(db, campaign)
    if task is not None:
        if task.status in {"failed", "cancelled"}:
            campaign.status = "needs_attention"
            campaign.phase = "complete"
            campaign.next_action = "operator_review"
            campaign.completed_at = campaign.heartbeat_at
            campaign.terminal_reason = {
                "category": f"execution_task_{task.status}",
                "task_id": str(task.id),
                "task_number": task.task_number,
                "failure": task.failure,
            }
            _append_event(
                db,
                campaign,
                "campaign_needs_attention",
                "alpha-campaign-director",
                campaign.terminal_reason,
            )
            return
        campaign.phase = "execution"
        campaign.next_action = {
            "queued": "await_vm1_executor",
            "leased": "executor_lease_acquired",
            "running": "native_bulletproof_execution",
            "failed": "operator_review_failed_execution",
            "cancelled": "operator_review_cancelled_execution",
        }.get(task.status, "await_executor_terminal_receipt")


def recover_completed_execution(
    db: Session,
    task: Task,
    agent: Agent,
    payload: AlphaCompletedExecutionRecovery,
) -> AlphaCampaign:
    """Recover a native run attested by the agent that executed the failed attempt."""
    contract = task.input_contract if isinstance(task.input_contract, dict) else {}
    try:
        campaign_id = UUID(str(contract.get("campaign_id")))
    except (TypeError, ValueError) as exc:
        raise HTTPException(
            409, "Task lacks an immutable alpha campaign binding."
        ) from exc
    campaign = db.scalar(
        select(AlphaCampaign).where(AlphaCampaign.id == campaign_id).with_for_update()
    )
    if campaign is None:
        raise HTTPException(404, "Task-bound alpha campaign not found.")
    if campaign.campaign_digest != payload.expected_campaign_digest:
        raise HTTPException(409, "Campaign digest changed before execution recovery.")
    if (
        task.task_type != "alpha_research_execution"
        or contract.get("workflow") != "alpha-research-execution"
        or contract.get("campaign_digest") != campaign.campaign_digest
    ):
        raise HTTPException(409, "Task is not the immutable campaign execution task.")

    recovered_event = db.scalar(
        select(TaskEvent)
        .where(
            TaskEvent.task_id == task.id,
            TaskEvent.event_type == "task_completed_result_recovered",
        )
        .order_by(TaskEvent.id.desc())
        .limit(1)
    )
    if task.status == "succeeded":
        if (
            recovered_event is None
            or recovered_event.agent_id != agent.id
            or recovered_event.payload.get("receipt_digest")
            != payload.expected_receipt_digest
            or recovered_event.payload.get("receipt_file_sha256")
            != payload.receipt_file_sha256
            or recovered_event.payload.get("receipt_file_size")
            != payload.receipt_file_size
        ):
            raise HTTPException(409, "Recovered task attestation does not match.")
    else:
        failure_event = db.scalar(
            select(TaskEvent)
            .where(
                TaskEvent.task_id == task.id,
                TaskEvent.event_type == "task_failed",
                TaskEvent.attempt_number == task.attempt_count,
            )
            .order_by(TaskEvent.id.desc())
            .limit(1)
        )
        failure_payload = failure_event.payload if failure_event is not None else {}
        detail = str(
            failure_payload.get("detail", (task.failure or {}).get("detail", ""))
        )
        error_category = failure_payload.get(
            "error_category", (task.failure or {}).get("error_category")
        )
        if (
            task.status != "failed"
            or failure_event is None
            or failure_event.agent_id != agent.id
            or error_category != "executor_ValidationError"
            or "downstream handoff exceeds 32 KiB" not in detail
        ):
            raise HTTPException(
                409,
                "Execution recovery requires the original agent's recorded bounded-handoff failure.",
            )

    result = payload.result
    summary = result.get("summary")
    handoff = result.get("downstream_handoff")
    envelope = (
        handoff.get("publication_envelope") if isinstance(handoff, dict) else None
    )
    expected_commit = contract.get("base_ref")
    if not isinstance(summary, dict) or not isinstance(envelope, dict):
        raise HTTPException(
            422, "Recovered result lacks its bounded publication handoff."
        )
    if len(json.dumps(summary, ensure_ascii=True, sort_keys=True)) > 16_384:
        raise HTTPException(422, "Recovered execution summary exceeds 16 KiB.")
    if len(json.dumps(handoff, ensure_ascii=True, sort_keys=True)) > 32_768:
        raise HTTPException(422, "Recovered downstream handoff exceeds 32 KiB.")
    trial = envelope.get("trial")
    if (
        not isinstance(trial, dict)
        or not isinstance(trial.get("bundle_digest"), str)
        or len(trial["bundle_digest"]) != 64
    ):
        raise HTTPException(422, "Recovered result lacks its bundle digest.")
    if (
        result.get("workflow") != "alpha-research-execution"
        or result.get("repository") != "bulletproof_bt"
        or result.get("success") is not True
        or result.get("task_attempt") != task.attempt_count
        or result.get("base_commit") != expected_commit
        or summary.get("receipt_digest") != payload.expected_receipt_digest
        or envelope.get("receipt_digest") != payload.expected_receipt_digest
        or envelope.get("task_id") != str(task.id)
        or envelope.get("campaign_digest") != campaign.campaign_digest
        or envelope.get("source_commit") != expected_commit
    ):
        raise HTTPException(
            422, "Recovered execution identity does not match the task."
        )
    raw_attempt = summary.get("alpha_campaign_attempt")
    if not isinstance(raw_attempt, dict):
        raise HTTPException(422, "Recovered result lacks its campaign attempt receipt.")
    if raw_attempt.get("expected_campaign_digest") != campaign.campaign_digest:
        raise HTTPException(422, "Recovered attempt is not bound to this campaign.")
    if envelope.get("producer_gate_report", {}).get("capital_authority") is not False:
        raise HTTPException(422, "Recovered result violates the no-capital boundary.")

    if task.status == "failed":
        prior_failure = dict(task.failure)
        task.status = "succeeded"
        task.result = result
        task.failure = {}
        task.completed_at = now()
        clear_lease(task)
        append_task_event(
            db,
            task,
            "task_completed_result_recovered",
            "Completed native execution recovered from a bounded-handoff encoding failure.",
            agent_id=agent.id,
            payload={
                "reason": payload.reason,
                "receipt_digest": payload.expected_receipt_digest,
                "receipt_file_sha256": payload.receipt_file_sha256,
                "receipt_file_size": payload.receipt_file_size,
                "bundle_digest": trial["bundle_digest"],
                "prior_error_category": prior_failure.get("error_category"),
            },
        )
        prior_terminal = dict(campaign.terminal_reason or {})
        _append_event(
            db,
            campaign,
            "completed_execution_handoff_recovered",
            f"agent:{agent.id}",
            {
                "task_id": str(task.id),
                "receipt_digest": payload.expected_receipt_digest,
                "receipt_file_sha256": payload.receipt_file_sha256,
                "receipt_file_size": payload.receipt_file_size,
                "prior_terminal_reason": prior_terminal,
            },
        )
    elif task.result != result:
        raise HTTPException(
            409, "Recovered task is already bound to different evidence."
        )

    campaign.status = "running"
    campaign.phase = "recovery"
    campaign.next_action = "publish_recovered_native_execution"
    campaign.completed_at = None
    campaign.terminal_reason = {}
    _consume_completed_execution_task(db, campaign, task)
    return campaign


def resume_campaign(
    db: Session, campaign: AlphaCampaign, payload: AlphaCampaignAction
) -> None:
    if campaign.status != "needs_attention":
        raise HTTPException(409, "Only a campaign needing attention can be resumed.")
    if campaign.campaign_digest != payload.expected_campaign_digest:
        raise HTTPException(409, "Campaign digest changed before recovery.")
    terminal = campaign.terminal_reason or {}
    if not str(terminal.get("category", "")).startswith("governed_pipeline_task_"):
        raise HTTPException(
            409, "Campaign recovery is limited to governed pipeline task failures."
        )
    failed_task_id = terminal.get("task_id")
    try:
        task_id = UUID(str(failed_task_id))
    except (TypeError, ValueError):
        task_id = None
    task = db.get(Task, task_id) if task_id else None
    if task is None:
        raise HTTPException(409, "Recorded pipeline task is unavailable.")
    recorded_task_number = terminal.get("task_number")
    if recorded_task_number and recorded_task_number != task.task_number:
        raise HTTPException(
            409, "Recorded pipeline task no longer matches its campaign."
        )
    if (task.status == "failed" and (getattr(task, "approval_policy", None) or {}).get("kind")
            == "accepted_method_engineering"):
        from app.services.alpha_method_engineering import recover_scaffold
        try:
            with db.begin_nested():
                successor = recover_scaffold(db, campaign, task)
                campaign.phase = "strategy_engineering"
                campaign.next_action = "founder_strategy_engineering_approval"
                campaign.completed_at = None
                campaign.terminal_reason = {}
                campaign.heartbeat_at = now()
                _append_event(db, campaign, "engineering_scaffold_recovered", payload.actor, {
                    "reason": payload.reason, "failed_task_id": str(task.id),
                    "successor_task_id": str(successor.id), "plan_digest": successor.plan_digest,
                    "method_packet_digest": task.approval_policy["method_packet_digest"],
                })
        except (KeyError, TypeError, ValueError) as exc:
            raise HTTPException(409, f"Cannot recover engineering scaffold: {exc}") from exc
        return
    superseded_obsolete_engineering = False
    if (
        task.status in {"failed", "cancelled"}
        and task.task_number.rsplit("-", 1)[-1] in OBSOLETE_STRATEGY_ENGINEERING_STAGES
    ):
        supersession = db.scalar(
            select(TaskEvent)
            .where(
                TaskEvent.task_id == task.id,
                TaskEvent.event_type == "task_contract_superseded",
            )
            .order_by(TaskEvent.id.desc())
            .limit(1)
        )
        superseded_obsolete_engineering = bool(
            supersession
            and supersession.payload.get("successor_stage")
            in {"G2", STRATEGY_ENGINEERING_STAGE}
        )
    if task.status in {"failed", "cancelled"} and not superseded_obsolete_engineering:
        raise HTTPException(
            409, "Resume the recorded pipeline task before resuming its campaign."
        )

    prior_reason = campaign.terminal_reason
    campaign.status = "running"
    campaign.phase = "recovery"
    campaign.next_action = "reconcile_recovered_pipeline_task"
    campaign.completed_at = None
    campaign.terminal_reason = {}
    campaign.heartbeat_at = now()
    _append_event(
        db,
        campaign,
        "campaign_resumed",
        payload.actor,
        {
            "reason": payload.reason,
            "recovered_task_id": str(task.id),
            "recovered_task_status": task.status,
            "obsolete_task_retained": superseded_obsolete_engineering,
            "prior_terminal_reason": prior_reason,
        },
    )
    reconcile_campaign(db, campaign)


def cancel_campaign(
    db: Session, campaign: AlphaCampaign, payload: AlphaCampaignAction
) -> None:
    if campaign.status in TERMINAL and campaign.status != "needs_attention":
        raise HTTPException(409, "Terminal campaigns cannot be cancelled again.")
    if campaign.campaign_digest != payload.expected_campaign_digest:
        raise HTTPException(409, "Campaign digest changed before cancellation.")
    campaign.status = "cancelled"
    campaign.phase = "complete"
    campaign.next_action = "none"
    campaign.completed_at = campaign.heartbeat_at = now()
    campaign.terminal_reason = {
        "category": "operator_cancelled",
        "reason": payload.reason,
    }
    from app.services.task_expiry import reconcile_expired_tasks
    reconcile_expired_tasks(db)
    task = db.scalar(
        select(Task)
        .where(Task.task_number.like(f"A%-{str(campaign.id)[:8]}-%"))
        .order_by(Task.created_at.desc())
        .limit(1)
    )
    if task is not None and task.status not in {"succeeded", "failed", "cancelled"}:
        stamp = now()
        task.cancel_requested_at = stamp
        task.cancel_reason = payload.reason
        if task.status not in {"leased", "running"}:
            from app.services.agent_context import discard_working_memory
            from app.services.tasks import append_task_event, clear_lease

            task.status = "cancelled"
            task.completed_at = stamp
            clear_lease(task)
            discard_working_memory(db, task.id)
            cooperative = False
            event_type = "task_cancelled"
        else:
            from app.services.tasks import append_task_event

            cooperative = True
            event_type = "task_cancellation_requested"
        append_task_event(
            db,
            task,
            event_type,
            "ALPHA-002 campaign cancellation propagated to its executor.",
            payload={"cooperative": cooperative, "campaign_id": str(campaign.id)},
        )
    _append_event(
        db, campaign, "campaign_cancelled", payload.actor, campaign.terminal_reason
    )


def campaign_summaries(db: Session, page) -> list[dict]:
    """Resolve lifecycle observations without fetching evidence or full task documents."""
    from app.services.campaign_observation import OUTCOMES

    digest = Task.approval_policy["campaign_digest"].astext
    prefix = func.left(cast(AlphaCampaign.id, String), 8)
    latest = select(Task.id).where(
        (digest == AlphaCampaign.campaign_digest)
        | (Task.task_number.like("A%-" + prefix + "-%") & digest.is_(None))
    ).order_by(Task.created_at.desc()).limit(1).correlate(AlphaCampaign).scalar_subquery()
    rows = db.execute(page.options(defer(AlphaCampaign.specification)).add_columns(
        func.jsonb_array_length(AlphaCampaign.specification["dataset_bindings"]),
        latest,
    )).all()
    if not rows:
        return []
    events = {}
    for event in db.scalars(select(AlphaCampaignEvent).where(
        AlphaCampaignEvent.campaign_id.in_([c.id for c, _, _ in rows]),
        AlphaCampaignEvent.event_type.in_(OUTCOMES),
    ).order_by(AlphaCampaignEvent.sequence)):
        events[event.campaign_id] = [event]
    tasks = {
        task.id: (task, disposition)
        for task, disposition in db.execute(select(
            Task, Task.result["summary"]["disposition"]
        ).where(Task.id.in_([tid for _, _, tid in rows if tid])).options(load_only(
            Task.id, Task.task_number, Task.status, Task.task_type, Task.attempt_count,
            Task.max_attempts, Task.last_execution_heartbeat_at, raiseload=True,
        )))
    }
    summaries = []
    for campaign, count, task_id in rows:
        task, disposition = tasks.get(task_id, (None, None))
        summaries.append(_campaign_view(
            campaign, [], events.get(campaign.id, []), task,
            summary={"summary_only": True, "dataset_count": count or 0},
            disposition=disposition,
        ))
    return summaries


def serialize_campaign(db: Session, campaign: AlphaCampaign) -> dict:
    attempts = db.scalars(
        select(AlphaCampaignAttempt)
        .where(AlphaCampaignAttempt.campaign_id == campaign.id)
        .order_by(AlphaCampaignAttempt.ordinal)
    ).all()
    events = db.scalars(
        select(AlphaCampaignEvent)
        .where(AlphaCampaignEvent.campaign_id == campaign.id)
        .order_by(AlphaCampaignEvent.sequence)
    ).all()
    execution_task = db.scalar(
        select(Task)
        .where((Task.approval_policy['campaign_digest'].astext == campaign.campaign_digest)
               | (Task.task_number.like(f"A%-{str(campaign.id)[:8]}-%")
                  & Task.approval_policy['campaign_digest'].astext.is_(None)))
        .order_by(Task.created_at.desc())
        .limit(1)
    )
    return _campaign_view(campaign, attempts, events, execution_task)


def _campaign_view(campaign, attempts, events, execution_task, *, summary=None, disposition=None):
    from app.services.campaign_observation import campaign_observation
    observation = campaign_observation(campaign, events, execution_task=execution_task)
    return {
        "id": campaign.id,
        "campaign_key": campaign.campaign_key,
        "version": campaign.version,
        "project": campaign.project,
        "objective": campaign.objective,
        "discovery_portfolio_id": campaign.discovery_portfolio_id,
        "campaign_digest": campaign.campaign_digest,
        "specification": summary if summary is not None else campaign.specification,
        "budget": campaign.budget,
        "status": observation['state'] if observation['state'] != 'recorded' else campaign.status,
        "observation": observation,
        "phase": observation['phase'],
        "next_action": observation['next_action'],
        "hypothesis_count": campaign.hypothesis_count,
        "trial_count": campaign.trial_count,
        "consecutive_failures": campaign.consecutive_failures,
        "terminal_reason": campaign.terminal_reason if summary is None else {
            "category": (campaign.terminal_reason or {}).get("category")
        },
        "candidate_attempt_id": campaign.candidate_attempt_id,
        "created_by": campaign.created_by,
        "created_at": campaign.created_at,
        "activated_at": campaign.activated_at,
        "heartbeat_at": campaign.heartbeat_at,
        "completed_at": campaign.completed_at,
        "attempts": [
            {
                "id": item.id,
                "ordinal": item.ordinal,
                "attempt_key": item.attempt_key,
                "attempt_digest": item.attempt_digest,
                "question": item.question,
                "question_digest": item.question_digest,
                "source_candidate_id": item.source_candidate_id,
                "source_candidate_digest": item.source_candidate_digest,
                "hypothesis_id": item.hypothesis_id,
                "hypothesis_digest": item.hypothesis_digest,
                "dataset_build_id": item.dataset_build_id,
                "dataset_digest": item.dataset_digest,
                "governed_bridge_id": item.governed_bridge_id,
                "trial_count": item.trial_count,
                "outcome": item.outcome,
                "failure_stage": item.failure_stage,
                "gate_report": item.gate_report,
                "evidence_digests": item.evidence_digests,
                "produced_by": item.produced_by,
                "source_commit": item.source_commit,
                "created_at": item.created_at,
            }
            for item in attempts
        ],
        "events": [
            {
                "sequence": item.sequence,
                "event_type": item.event_type,
                "actor": item.actor,
                "payload": item.payload,
                "previous_digest": item.previous_digest,
                "event_digest": item.event_digest,
                "created_at": item.created_at,
            }
            for item in (events if summary is None else [])
        ],
        "execution": (
            {
                "task_id": str(execution_task.id),
                "task_number": execution_task.task_number,
                "status": execution_task.status,
                "attempt_count": execution_task.attempt_count,
                "max_attempts": execution_task.max_attempts,
                "heartbeat_at": execution_task.last_execution_heartbeat_at,
                "failure": execution_task.failure if summary is None else None,
                "disposition": disposition if summary is not None else execution_task.result.get("summary", {}).get(
                    "disposition"
                ),
            }
            if execution_task is not None
            else None
        ),
        "claim_boundary": CLAIM_BOUNDARY,
    }
