from __future__ import annotations

import re
from collections import Counter
from copy import deepcopy
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import UUID

from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import case, func, select
from sqlalchemy.orm import Session, defer

from app.models.agent import Agent
from app.models.alpha_campaign import AlphaCampaign, AlphaCampaignAttempt
from app.models.alpha_discovery import (
    AlphaCandidateDataAdmission,
    AlphaDiscoveryCandidate,
    AlphaDiscoveryCycle,
    AlphaDiscoveryEvent,
    AlphaFounderResearchIdea,
    AlphaResearchMandate,
)
from app.models.authority import AuthorityDelegation
from app.models.control import ControlScope
from app.models.discovery_portfolio import DiscoveryPortfolioCandidate
from app.models.execution_telemetry import ExecutionTelemetryReplay
from app.models.quantitative_receipt import QuantitativeProducerReceipt
from app.services.alpha_admission_authority import admission_authority, require_approved_panel_bytes
from app.models.surveillance import SurveillancePublication, SurveillanceSource
from app.models.task import Task
from app.models.task_event import TaskEvent
from app.schemas.alpha_campaign import (
    AlphaCampaignActivation,
    AlphaCampaignBudget,
    AlphaCampaignCreate,
)
from app.schemas.alpha_discovery import (
    AlphaDataAdmissionRecovery,
    AlphaDiscoveryCampaignPreparation,
    AlphaDiscoveryStageRetry,
    AlphaFounderResearchIdeaCreate,
    AlphaMandateCanonicalization,
    AlphaPredictiveCandidate,
    AlphaRepresentationPlan,
    AlphaResearchMandateApproval,
    AlphaResearchMandateCreate,
    AlphaResearchMandateRenewal,
)
from app.schemas.authority import AuthorityResolutionRequest
from app.schemas.discovery_portfolio import (
    DiscoveryAttentionCandidate,
    DiscoveryAttentionPolicy,
    DiscoveryPortfolioCreate,
)
from app.schemas.retrieval import HybridRetrievalRequest
from app.schemas.task import TaskCreate
from app.services.alpha_campaign import (
    activate_campaign,
    register_campaign,
    validate_real_data_bindings,
)
from app.services.alpha_data_admission import register_selected_panel_receipt
from app.services.alpha_coverage_policy import discovery_panels, coverage_window
from app.services.economic_discovery import economic_slate
from app.services.research_learning import ASSISTED, correction_reminders, recent_lessons, validate_recall
from app.contracts import discovery_reasoning
from app.services.authority import resolve_authority
from app.services.discovery_portfolio import register_portfolio
from app.services.evidence import ORCHESTRATOR_ACCESS
from app.services import discovery_investigation as investigation
from app.services.graph import digest_document
from app.services.quantitative_receipt import lake_inventory_summary
from app.services.retrieval import hybrid_search
from app.services.alpha_method_evidence import retrieve_method_evidence, method_evidence_context
from app.services.tasks import build_task, persist_new_task

CLAIM_BOUNDARY = (
    "An active ALPHA-004 mandate authorizes bounded historical no-capital research only. "
    "It cannot change strategy code, enter shadow, place orders, allocate capital, approve "
    "its own evaluation or promote a candidate."
)
_TERMINAL_CYCLE = {"completed", "rejected", "needs_attention", "shadow_candidate"}
_TERMINAL_CAMPAIGN = {"cancelled", "completed_no_candidate", "shadow_candidate"}
_PARALLEL_SLOT_CAMPAIGN = {"running"}
_MAX_AUTOMATIC_REPRESENTATION_CORRECTIONS = 2
_PREDICTIVE_TERMS = {
    "predict",
    "predicts",
    "forecast",
    "forecasts",
    "lead",
    "leads",
    "subsequent",
    "next",
    "future",
}
_IMPERATIVE_PREFIXES = (
    "run ",
    "exercise ",
    "implement ",
    "build ",
    "deploy ",
    "start ",
    "finish ",
    "test ",
)
_BINDING_KEYS = {
    "dataset_build_id",
    "catalog_id",
    "lake_governance_snapshot_id",
    "producer_receipt_id",
    "dataset_key",
    "partition_digests",
    "evidence_class",
    "research_principal",
}
_LIQUIDITY_FIELDS = {
    "volume",
    "quote_volume",
    "turnover",
    "volume_usd",
    "bid_size",
    "ask_size",
}


def now() -> datetime:
    return datetime.now(UTC)


def _mandate_kind(mandate: AlphaResearchMandate) -> str:
    return mandate.specification.get("mandate_kind", "canonical_weekly")


def _is_canonical_mandate(mandate: AlphaResearchMandate) -> bool:
    return _mandate_kind(mandate) in {"canonical_weekly", "canonical_monthly"}


def _event(
    db: Session,
    mandate: AlphaResearchMandate,
    kind: str,
    payload: dict,
    cycle: AlphaDiscoveryCycle | None = None,
    *,
    actor: str = "alpha-continuous-director",
) -> AlphaDiscoveryEvent:
    db.scalar(
        select(AlphaResearchMandate.id)
        .where(AlphaResearchMandate.id == mandate.id)
        .with_for_update()
    )
    db.flush()
    prior = db.scalar(
        select(AlphaDiscoveryEvent)
        .where(AlphaDiscoveryEvent.mandate_id == mandate.id)
        .order_by(AlphaDiscoveryEvent.sequence.desc())
        .limit(1)
    )
    sequence = (prior.sequence if prior else 0) + 1
    previous = prior.event_digest if prior else None
    document = {
        "mandate_id": str(mandate.id),
        "cycle_id": str(cycle.id) if cycle else None,
        "sequence": sequence,
        "event_type": kind,
        "actor": actor,
        "payload": payload,
        "previous_digest": previous,
    }
    event = AlphaDiscoveryEvent(
        mandate_id=mandate.id,
        cycle_id=cycle.id if cycle else None,
        sequence=sequence,
        event_type=kind,
        actor=actor,
        payload=payload,
        previous_digest=previous,
        event_digest=digest_document(document),
    )
    db.add(event)
    return event


def _admitted_bindings(db: Session, payload: AlphaResearchMandateCreate) -> list[dict]:
    compatible = SimpleNamespace(
        allowed_venues=payload.allowed_venues,
        allowed_instruments=payload.allowed_instruments,
        dataset_bindings=payload.dataset_bindings,
        bulletproof_source_commit=payload.bulletproof_source_commit,
    )
    return validate_real_data_bindings(db, compatible)


def _discovery_catalog(db: Session, payload: AlphaResearchMandateCreate) -> dict | None:
    binding = payload.discovery_catalog
    if binding is None:
        return None
    record = db.get(QuantitativeProducerReceipt, binding.producer_receipt_id)
    if (
        record is None
        or record.milestone != "DATA-002"
        or record.producer != "bt.institutional.lake_manifest.manifest_catalog_receipt"
        or record.receipt_digest != binding.receipt_digest
        or record.source_commit != binding.source_commit
        or any(record.receipt.get("authority", {}).values())
    ):
        raise HTTPException(
            422,
            "Discovery catalog binding is not an immutable no-authority manifest receipt.",
        )
    result = record.receipt.get("result", {})
    if (
        result.get("schema_version")
        not in {
            "data002-manifest-catalog-v1.0.0",
            "data002-manifest-catalog-v1.1.0",
        }
        or not set(binding.allowed_venues).issubset(set(result.get("venue_scope", [])))
        or result.get("execution_eligible") is not False
    ):
        raise HTTPException(
            422, "Discovery catalog does not cover the requested venue scope."
        )
    return binding.model_dump(mode="json") | {
        "one_year_candidate_count": len(result.get("one_year_coverage_candidates", [])),
        "execution_authority": False,
    }


def register_mandate(
    db: Session, payload: AlphaResearchMandateCreate
) -> AlphaResearchMandate:
    if payload.valid_until <= now():
        raise HTTPException(422, "Research mandate must end in the future.")
    strategy_catalog = payload.strategy_catalog
    if payload.mandate_kind == "thematic":
        parent = db.scalar(
            select(AlphaResearchMandate).where(
                AlphaResearchMandate.mandate_digest == payload.parent_mandate_digest,
                AlphaResearchMandate.status == "active",
            )
        )
        if parent is None or not _is_canonical_mandate(parent):
            raise HTTPException(
                422, "Thematic mandate parent must be the active canonical mandate."
            )
    if (
        strategy_catalog.source_commit != payload.bulletproof_source_commit
        or digest_document(
            strategy_catalog.model_dump(mode="json", exclude={"catalog_digest"})
        )
        != strategy_catalog.catalog_digest
    ):
        raise HTTPException(
            422, "Strategy capability catalog is not bound to the reviewed source."
        )
    admitted = _admitted_bindings(db, payload)
    discovery_catalog = _discovery_catalog(db, payload)
    specification = payload.model_dump(
        mode="json", exclude={"budget", "created_by", "dataset_bindings"}
    )
    specification["dataset_bindings"] = admitted
    if discovery_catalog is not None:
        specification["discovery_catalog"] = discovery_catalog
    specification["authority_boundary"] = {
        "capital": False,
        "orders": False,
        "shadow": False,
        "code_changes": False,
        "self_evaluation": False,
    }
    budget = payload.budget.model_dump(mode="json")
    mandate_digest = digest_document({"specification": specification, "budget": budget})
    existing = db.scalar(
        select(AlphaResearchMandate).where(
            AlphaResearchMandate.mandate_key == payload.mandate_key,
            AlphaResearchMandate.version == payload.version,
        )
    )
    if existing:
        if existing.mandate_digest != mandate_digest:
            raise HTTPException(
                409, "Mandate key and version are already bound to different content."
            )
        return existing
    mandate = AlphaResearchMandate(
        mandate_key=payload.mandate_key,
        version=payload.version,
        objective=payload.objective,
        specification=specification,
        budget=budget,
        mandate_digest=mandate_digest,
        status="awaiting_approval",
        created_by=payload.created_by,
        valid_from=payload.valid_from,
        valid_until=payload.valid_until,
        heartbeat_at=now(),
    )
    db.add(mandate)
    db.flush()
    _event(db, mandate, "mandate_registered", {"mandate_digest": mandate_digest})
    return mandate


def renew_mandate(
    db: Session, payload: AlphaResearchMandateRenewal
) -> AlphaResearchMandate:
    source = db.scalar(
        select(AlphaResearchMandate)
        .where(AlphaResearchMandate.id == payload.source_mandate_id)
        .with_for_update()
    )
    if source is None:
        raise HTTPException(404, "Mandate template not found.")
    if source.mandate_digest != payload.expected_source_mandate_digest:
        raise HTTPException(409, "Mandate template digest changed before renewal.")
    if not _is_canonical_mandate(source):
        raise HTTPException(422, "Only a canonical mandate can be used as a template.")
    boundary = source.specification.get("authority_boundary", {})
    if source.specification.get("authority") != "no_capital_research" or any(
        boundary.get(key) is not False
        for key in ("capital", "orders", "shadow", "code_changes", "self_evaluation")
    ):
        raise HTTPException(422, "Mandate template exceeds no-capital authority.")

    moment = now()
    duration = timedelta(days=7 if payload.cadence == "weekly" else 30)
    kind = f"canonical_{payload.cadence}"
    key = f"ALPHA004-{payload.cadence.upper()}-{moment:%Y%m%dT%H%M%S}"
    specification = deepcopy(source.specification)
    if specification.get("investigation") or specification.get("external_seed"):
        raise HTTPException(409, "A new objective requires fresh investigation evidence.")
    specification.setdefault("investigation_mode", "adaptive_v1")
    specification.update(
        {
            "mandate_key": key,
            "version": "1.0.0",
            "objective": payload.objective,
            "valid_from": moment.isoformat(),
            "valid_until": (moment + duration).isoformat(),
            "mandate_kind": kind,
            "parent_mandate_digest": None,
            "created_by": payload.created_by,
        }
    )
    budget = deepcopy(source.budget)
    mandate_digest = digest_document({"specification": specification, "budget": budget})
    mandate = AlphaResearchMandate(
        mandate_key=key,
        version="1.0.0",
        objective=payload.objective,
        specification=specification,
        budget=budget,
        mandate_digest=mandate_digest,
        status="awaiting_approval",
        created_by=payload.created_by,
        valid_from=moment,
        valid_until=moment + duration,
        heartbeat_at=moment,
    )
    db.add(mandate)
    db.flush()
    _event(
        db,
        mandate,
        "mandate_renewal_prepared",
        {
            "source_mandate_id": str(source.id),
            "source_mandate_digest": source.mandate_digest,
            "cadence": payload.cadence,
            "mandate_digest": mandate_digest,
        },
    )
    return mandate


def approve_mandate(
    db: Session, mandate: AlphaResearchMandate, payload: AlphaResearchMandateApproval
) -> None:
    if mandate.status != "awaiting_approval":
        raise HTTPException(409, "Only an awaiting mandate can be approved.")
    if mandate.mandate_digest != payload.expected_mandate_digest:
        raise HTTPException(409, "Mandate digest changed before approval.")
    moment = now()
    if not (mandate.valid_from <= moment < mandate.valid_until):
        raise HTTPException(409, "Mandate is outside its validity interval.")
    decision = resolve_authority(
        db,
        AuthorityResolutionRequest(
            actor=payload.actor,
            decision_type="research-program-charter",
            action="approve",
            object_type="alpha-research-mandate",
            object_id=str(mandate.id),
            object_digest=mandate.mandate_digest,
            scope={
                "authority": mandate.specification["authority"],
                "mandate_key": mandate.mandate_key,
                "bulletproof_source_commit": mandate.specification[
                    "bulletproof_source_commit"
                ],
                "capital": False,
                "orders": False,
                "shadow": False,
            },
            risk_level=0,
            environment="internal",
            requester=mandate.created_by,
        ),
        now=moment,
    )
    if payload.actor != "founder-operator":
        delegation = (
            db.get(AuthorityDelegation, decision.delegation_id)
            if decision.delegation_id is not None
            else None
        )
        scope = delegation.scope if delegation is not None else {}
        if (
            scope.get("mandate_approval") is not True
            or scope.get("authority") != "no_capital_research"
            or scope.get("capital") is not False
            or scope.get("orders") is not False
            or scope.get("shadow") is not False
            or scope.get("code_changes") is not False
            or scope.get("promotion") is not False
            or mandate.mandate_digest not in scope.get("mandate_digests", [])
        ):
            raise HTTPException(
                403, "Delegation does not cover this exact no-capital mandate."
            )
    mandate.status = "active"
    mandate.approved_by = payload.actor
    mandate.approved_at = mandate.heartbeat_at = moment
    _event(
        db,
        mandate,
        "mandate_approved",
        {"reason": payload.reason, "expires_at": mandate.valid_until.isoformat()},
    )
    if _is_canonical_mandate(mandate):
        _supersede_other_canonical_mandates(
            db,
            mandate,
            reason=f"Atomic activation: {payload.reason}",
        )


def _supersede_other_canonical_mandates(
    db: Session,
    mandate: AlphaResearchMandate,
    *,
    reason: str,
) -> list[AlphaResearchMandate]:
    """Enforce one current canonical mandate while retaining thematic mandates."""
    replaceable = db.scalars(
        select(AlphaResearchMandate)
        .where(
            AlphaResearchMandate.status.in_({"active", "awaiting_approval"}),
            AlphaResearchMandate.id != mandate.id,
        )
        .order_by(AlphaResearchMandate.created_at)
        .with_for_update()
    ).all()
    superseded = []
    moment = now()
    for item in replaceable:
        if not _is_canonical_mandate(item):
            continue
        item.status = "superseded"
        item.heartbeat_at = moment
        _event(
            db,
            item,
            "mandate_superseded_by_canonical_authority",
            {
                "canonical_mandate_id": str(mandate.id),
                "canonical_mandate_digest": mandate.mandate_digest,
                "reason": reason,
            },
        )
        superseded.append(item)
    return superseded


def canonicalize_mandates(
    db: Session,
    mandate: AlphaResearchMandate,
    payload: AlphaMandateCanonicalization,
) -> list[AlphaResearchMandate]:
    """Retain one canonical mandate without disturbing explicit themes."""
    if mandate.mandate_digest != payload.expected_mandate_digest:
        raise HTTPException(409, "Mandate digest changed before reconciliation.")
    if mandate.status != "active" or not _is_canonical_mandate(mandate):
        raise HTTPException(
            409, "Canonical reconciliation requires an active canonical mandate."
        )
    decision = resolve_authority(
        db,
        AuthorityResolutionRequest(
            actor=payload.actor,
            decision_type="research-program-charter",
            action="approve",
            object_type="alpha-research-mandate",
            object_id=str(mandate.id),
            object_digest=mandate.mandate_digest,
            scope={
                "authority": mandate.specification["authority"],
                "mandate_key": mandate.mandate_key,
                "bulletproof_source_commit": mandate.specification[
                    "bulletproof_source_commit"
                ],
                "capital": False,
                "orders": False,
                "shadow": False,
            },
            risk_level=0,
            environment="internal",
            requester=mandate.created_by,
        ),
        now=now(),
    )
    if payload.actor != "founder-operator":
        delegation = (
            db.get(AuthorityDelegation, decision.delegation_id)
            if decision.delegation_id is not None
            else None
        )
        scope = delegation.scope if delegation is not None else {}
        if (
            scope.get("mandate_approval") is not True
            or scope.get("authority") != "no_capital_research"
            or mandate.mandate_digest not in scope.get("mandate_digests", [])
            or any(
                scope.get(key) is not False for key in ("capital", "orders", "shadow")
            )
        ):
            raise HTTPException(
                403, "Delegation does not cover canonical reconciliation."
            )
    superseded = _supersede_other_canonical_mandates(db, mandate, reason=payload.reason)
    _event(
        db,
        mandate,
        "canonical_week_reconciled",
        {
            "superseded_mandate_ids": [str(item.id) for item in superseded],
            "thematic_mandates_preserved": True,
            "reason": payload.reason,
        },
    )
    return superseded


def _dataset_inventory(mandate: AlphaResearchMandate) -> list[dict]:
    inventory = []
    for index, item in enumerate(mandate.specification["dataset_bindings"]):
        inventory.append(
            {
                "binding_index": index,
                "dataset_build_id": item["dataset_build_id"],
                "dataset_digest": item["dataset_digest"],
                "dataset_key": item["dataset_key"],
                "venue": item["venue"],
                "instruments": item["instruments"],
                "output_columns": item["output_columns"],
                "rows": item["rows"],
                "timeframe": "1m",
                "availability": "admitted",
            }
        )
    return inventory


def _navigation_excerpt(text: str) -> bool:
    """Conservative discovery-only filter; never deletes canonical source evidence."""
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if lines and re.match(r"^(bibliography|index|table of contents)(?:\s+\d+)?$", lines[0], re.I):
        return True
    # PDF extraction can collapse a bibliography into one line. Require repeated
    # author/year records, not merely the word "references" in ordinary prose.
    if re.match(r"^\s*references\b", text, re.I) and len(re.findall(
        r"\b[A-Z][A-Za-z'-]+,\s+(?:[A-Z]\.\s*)+\(\d{4}[a-z]?\)", text
    )) >= 3:
        return True
    if len(lines) < 6:
        return False
    index_lines = sum(bool(re.search(r",\s*\d+(?:[\s,\d\u2013\u2014-]*)$", line)) for line in lines)
    if index_lines >= 6 and index_lines / len(lines) >= 0.5:
        return True
    page_entries = sum(bool(re.fullmatch(
        r"[^.!?=]{2,80}\s+\d+(?:[\s,\d\u2013\u2014-]*)", line
    )) and len(line.split()) <= 12 for line in lines)
    cross_references = sum(bool(re.match(r"^see(?:\s+also)?\b", line, re.I)) for line in lines)
    if page_entries >= 6 and cross_references >= 2 and (page_entries + cross_references) / len(lines) >= 0.4:
        return True
    return (sum(line.lower() == "further reading" for line in lines) >= 2
            and sum(len(line) < 90 for line in lines) / len(lines) >= 0.9)


def _passage_fingerprint(text: str) -> str:
    return digest_document(" ".join(text[:1600].casefold().split()))


def _recovery_passage_matches(text: str, query: str) -> bool:
    words = re.findall(r"[a-z]+", text[:1600].casefold())
    return len(words) >= 40 and set(query.casefold().split()).issubset(words)


def _discovery_retrieval_recovery(db, mandate) -> dict:
    # Only the latest cycle with identical admitted data authority can steer recovery.
    catalog = mandate.specification.get("discovery_catalog")
    catalog_scope = (AlphaResearchMandate.specification["discovery_catalog"] == catalog
                     if catalog is not None else AlphaResearchMandate.specification["discovery_catalog"].astext.is_(None))
    cycle = db.scalar(select(AlphaDiscoveryCycle).join(AlphaResearchMandate)
        .where(AlphaResearchMandate.specification["dataset_bindings"] == mandate.specification["dataset_bindings"],
               catalog_scope)
        .order_by(AlphaDiscoveryCycle.created_at.desc(), AlphaDiscoveryCycle.id.desc()).limit(1))
    if cycle is None or not isinstance(cycle.context, dict):
        return {}
    event = db.scalar(select(AlphaDiscoveryEvent).where(
        AlphaDiscoveryEvent.cycle_id == cycle.id,
        AlphaDiscoveryEvent.event_type == "hypothesis_generation_abstained"
    ).order_by(AlphaDiscoveryEvent.id.desc()).limit(1))
    if event is None or not isinstance(event.payload, dict):
        return {}
    reason = event.payload.get("abstention", {}).get("reason_code")
    if reason not in {"duplicate_only", "insufficient_evidence"}:
        return {}
    past = db.scalars(select(AlphaDiscoveryCycle.context["research_intelligence"]["citations"])
        .join(AlphaResearchMandate)
        .where(AlphaResearchMandate.specification["dataset_bindings"] == mandate.specification["dataset_bindings"],
               catalog_scope)
        .order_by(AlphaDiscoveryCycle.created_at.desc(), AlphaDiscoveryCycle.id.desc()).limit(32)).all()
    passages = [*cycle.context.get("research_intelligence", {}).get("citations", []),
                *(c for citations in past if isinstance(citations, list) for c in citations)]
    pairs = sorted({(c["object_id"], c["content_digest"]) for c in passages})
    return {"policy": "abstention-aware-retrieval-v1", "source_cycle_id": str(cycle.id),
            "event_digest": event.event_digest, "reason_code": reason,
            "reason_verified": False,
            "prior_evidence": [{"object_id": oid, "content_digest": digest} for oid, digest in pairs],
            "prior_passage_fingerprints": sorted({_passage_fingerprint(c["text"]) for c in passages if c.get("text")}),
            "execution_authority": False}


def _discovery_queries(mandate, *, previous_queries=(), recovery=False) -> list[str]:
    if mandate.specification.get("external_seed"):
        return [mandate.objective[:1000]]
    columns = {
        column
        for binding in mandate.specification["dataset_bindings"]
        for column in binding["output_columns"]
    }
    facets = []
    if "close" in columns:
        facets.extend(["momentum transaction costs", "mean reversion short horizon"])
    if {"high", "low", "close"}.issubset(columns):
        facets.append("volatility return predictability")
    if "volume" in columns:
        facets.extend(["liquidity price impact", "volume return predictability"])
    if "funding_rate" in columns:
        facets.append("funding carry reversal")
    broad_facets = []
    if mandate.specification.get("discovery_catalog"):
        broad_facets = [
            "crypto cross asset lead lag predictability",
            "cross sectional liquidity return predictability",
            "common factor residual relative value",
            "funding open interest cross asset spillover",
        ]
    usage = Counter(previous_queries)
    if recovery:
        # Search seeds, not claims of predictability or permission to use new fields.
        alternatives = []
        if "close" in columns:
            alternatives.extend(["intraday seasonality", "autocorrelation asymmetry", "trend persistence"])
        if {"high", "low", "close"}.issubset(columns):
            alternatives.extend(["range volatility", "range expansion"])
        if "volume" in columns:
            alternatives.extend(["volume seasonality", "volume asymmetry"])
        if "funding_rate" in columns:
            alternatives.append("funding persistence")
        return sorted(alternatives, key=lambda query: usage[query])[:4]
    if facets:
        offset = mandate.cycle_count % len(facets)
        rotated = facets[offset:] + facets[:offset]
        facets = sorted(rotated, key=lambda query: usage[query])[: 2 if broad_facets else 3]
    if broad_facets:
        offset = mandate.cycle_count % len(broad_facets)
        rotated = broad_facets[offset:] + broad_facets[:offset]
        facets.insert(0, min(rotated, key=lambda query: usage[query]))
    methods = []
    if any(term in mandate.objective.lower() for term in ("precision", "scientific support", "feasibility", "requirements")):
        methods = ["statistical power sample size", "Newey West standard errors"]
    return list(dict.fromkeys([mandate.objective[:1000], *methods, *facets]))


def _discovery_corpus(db, mandate) -> dict:
    if getattr(mandate, "specification", {}).get("investigation"):
        from app.services.discovery_investigation import replay_investigation

        return replay_investigation(db, mandate, _navigation_excerpt)
    # Renewing a one-cycle mandate must not reset evidence exploration to the
    # same facets. Read only retained query receipts, never target outcomes.
    history = db.execute(
        select(AlphaDiscoveryCycle.context["research_intelligence"]["query_receipts"])
        .order_by(AlphaDiscoveryCycle.created_at.desc(), AlphaDiscoveryCycle.id.desc())
        .limit(32)
    ).scalars().all()
    previous_queries = [
        item["query"] for receipt in history if isinstance(receipt, list)
        for item in receipt if isinstance(item, dict) and isinstance(item.get("query"), str)
    ]
    recovery = _discovery_retrieval_recovery(db, mandate)
    queries = _discovery_queries(mandate, previous_queries=previous_queries, recovery=bool(recovery))
    prior_evidence = {(c["object_id"], c["content_digest"]) for c in recovery.get("prior_evidence", [])}
    prior_text = set(recovery.get("prior_passage_fingerprints", []))
    selected_text = set()
    citations = {}
    receipts = []
    corpus_digest = None
    mode = getattr(mandate, "specification", {}).get("investigation_mode")
    adaptive = mode in ("adaptive_v1", "adaptive_v2")
    try:
        for query in queries:
            retrieval = hybrid_search(
                db, HybridRetrievalRequest(query=query, limit=18 if mode == "adaptive_v2" else 6),
                investigation.DISCOVERY_ACCESS if adaptive else ORCHESTRATOR_ACCESS
            )
            current_digest = retrieval["corpus_digest"]
            if corpus_digest is not None and corpus_digest != current_digest:
                raise HTTPException(409, "Corpus changed during discovery grounding.")
            corpus_digest = current_digest
            receipts.append(
                {
                    "query": query,
                    "abstained": retrieval["abstained"],
                    "confidence": retrieval["confidence"],
                    "corpus_digest": current_digest,
                }
            )
            if adaptive:
                support, selection = investigation.select_passages(
                    [] if retrieval["abstained"] else retrieval["hits"], citations.values(), _navigation_excerpt
                )
                receipts[-1].update(selection)
            else:
                navigation = [hit for hit in retrieval["hits"] if _navigation_excerpt(hit["text"])]
                receipts[-1]["navigation_only_object_ids"] = [str(hit["object_id"]) for hit in navigation]
                receipts[-1]["passage_selection_policy"] = "discovery-navigation-filter-v1"
                support = [hit for hit in retrieval["hits"] if not _navigation_excerpt(hit["text"])]
            if recovery:
                excluded = [hit for hit in support if not _recovery_passage_matches(hit["text"], query)
                            or _passage_fingerprint(hit["text"]) in prior_text | selected_text]
                receipts[-1]["recovery_excluded_object_ids"] = [str(hit["object_id"]) for hit in excluded]
                support = [hit for hit in support if hit not in excluded]
                support.sort(key=lambda hit: (str(hit["object_id"]), hit["citation"]["content_digest"]) in prior_evidence)
            for hit in support[:3]:
                fingerprint = _passage_fingerprint(hit["text"])
                if recovery and fingerprint in selected_text:
                    continue
                selected_text.add(fingerprint)
                key = str(hit["object_id"])
                if key in citations:
                    citations[key]["retrieved_for"].append(query)
                    continue
                citations[key] = {
                    "object_id": key,
                    "content_digest": hit["citation"]["content_digest"],
                    "coordinates": hit["citation"]["coordinates"],
                    "text": hit["text"][:1600],
                    "confidence": hit["confidence"],
                    "retrieved_for": [query],
                }
        fresh = [key for key, hit in citations.items() if (key, hit["content_digest"]) not in prior_evidence]
        unchanged = bool(recovery) and not fresh
        return {
            "digest": corpus_digest,
            "abstained": not citations or unchanged,
            "citations": list(citations.values()),
            "query_receipts": receipts,
            "retrieval_recovery": {**recovery, "new_evidence_object_ids": fresh,
                "claim_boundary": "New passages are not proof of a novel or valid hypothesis."} if recovery else {},
            **({"error": "Recovery found no changed mechanism evidence; defer paid discovery until evidence changes."} if unchanged else {}),
        }
    except HTTPException as exc:
        return {
            "digest": None,
            "abstained": True,
            "citations": [],
            "query_receipts": receipts,
            "error": str(exc.detail),
        }


def _recent_research_memory(db: Session, *, limit: int = 30) -> dict:
    items = db.scalars(
        select(AlphaDiscoveryCandidate)
        .order_by(AlphaDiscoveryCandidate.created_at.desc())
        .limit(limit)
    ).all()
    instrument_counts: Counter[str] = Counter()
    timeframe_counts: Counter[str] = Counter()
    transformation_counts: Counter[str] = Counter()
    basket_size_counts: Counter[str] = Counter()
    candidates = []
    for item in items:
        document = item.document if isinstance(item.document, dict) else {}
        data = (
            document.get("data", {}) if isinstance(document.get("data"), dict) else {}
        )
        instruments = data.get("instruments") or [data.get("instrument")]
        instruments = [str(value) for value in instruments if value]
        timeframe = data.get("research_timeframe")
        representation = document.get("representation_plan", {})
        transformations = (
            representation.get("transformations", [])
            if isinstance(representation, dict)
            else []
        )
        operations = sorted(
            {
                str(value.get("operation"))
                for value in transformations
                if isinstance(value, dict) and value.get("operation")
            }
        )
        instrument_counts.update(instruments)
        if timeframe:
            timeframe_counts[str(timeframe)] += 1
        transformation_counts.update(operations)
        basket_size_counts[str(len(instruments))] += 1
        candidates.append(
            {
                "question": item.question,
                "instruments": instruments,
                "research_timeframe": timeframe,
                "transformations": operations,
                "disposition": item.disposition,
                "reason_codes": item.reason_codes[:10],
            }
        )
    return {
        "recent_candidates": candidates,
        "coverage": {
            "instrument_counts": dict(sorted(instrument_counts.items())),
            "research_timeframe_counts": dict(sorted(timeframe_counts.items())),
            "transformation_counts": dict(sorted(transformation_counts.items())),
            "basket_size_counts": dict(sorted(basket_size_counts.items())),
        },
        "claim_boundary": (
            "Underrepresentation raises exploration priority but never overrides causal "
            "sufficiency, point-in-time availability, liquidity or novelty gates."
        ),
    }


def _recent_signal_surveillance(db: Session, *, limit: int = 12) -> dict:
    """Expose authoritative pre-OOS screens to the next discovery cycle."""
    records = db.scalars(
        select(QuantitativeProducerReceipt)
        .where(QuantitativeProducerReceipt.milestone == "DISC-010")
        .order_by(QuantitativeProducerReceipt.registered_at.desc())
        .limit(max(100, limit * 10))
    ).all()
    candidate_records = []
    null_records = []
    for record in records:
        trials = record.receipt.get("result", {}).get("trials", [])
        target = (
            candidate_records
            if any(item.get("question_candidate") is True for item in trials)
            else null_records
        )
        target.append(record)
    records = [*candidate_records, *null_records][:limit]
    screens = []
    for record in records:
        result = record.receipt.get("result", {})
        trials = []
        for trial in result.get("trials", []):
            trials.append(
                {
                    "trial_digest": trial.get("trial_digest"),
                    "contract": trial.get("trial_contract"),
                    "status": trial.get("status"),
                    "reason": trial.get("reason"),
                    "exploration_effect": trial.get("exploration_effect"),
                    "validation_effect": trial.get("validation_effect"),
                    "validation_empirical_p_value": trial.get(
                        "validation_empirical_p_value"
                    ),
                    "family_adjusted_discovery": trial.get("family_adjusted_discovery"),
                    "direction_stable": trial.get("direction_stable"),
                    "question_candidate": trial.get("question_candidate"),
                }
            )
        screens.append(
            {
                "receipt_id": str(record.id),
                "receipt_digest": record.receipt_digest,
                "family_id": result.get("family_id"),
                "basket": result.get("basket", []),
                "research_timeframe": result.get("research_timeframe"),
                "trials": trials,
                "final_oos_opened": False,
            }
        )
    return {
        "screens": screens,
        "claim_boundary": (
            "A question_candidate may seed hypothesis generation, but cannot bypass "
            "novelty, causal timing, data admission, independent review or sealed OOS gates."
        ),
    }


def _new_signal_candidate(db: Session, cycle: AlphaDiscoveryCycle) -> dict | None:
    """Return a newly registered pre-OOS question seed after this cycle began."""
    records = db.scalars(
        select(QuantitativeProducerReceipt)
        .where(
            QuantitativeProducerReceipt.milestone == "DISC-010",
            QuantitativeProducerReceipt.registered_at > cycle.created_at,
        )
        .order_by(QuantitativeProducerReceipt.registered_at.desc())
        .limit(50)
    ).all()
    for record in records:
        result = record.receipt.get("result", {})
        if result.get("final_oos_opened") is not False:
            continue
        candidates = [
            item
            for item in result.get("trials", [])
            if item.get("question_candidate") is True
        ]
        if candidates:
            return {
                "receipt_id": str(record.id),
                "receipt_digest": record.receipt_digest,
                "family_id": result.get("family_id"),
                "trial_digests": sorted(
                    item["trial_digest"]
                    for item in candidates
                    if item.get("trial_digest")
                ),
                "final_oos_opened": False,
            }
    return None


def _recent_external_surveillance(db: Session, *, limit: int = 20) -> dict:
    """Expose sanitized public-source metadata as question seeds, never evidence."""
    records = db.execute(
        select(SurveillancePublication, SurveillanceSource)
        .join(
            SurveillanceSource,
            SurveillancePublication.source_id == SurveillanceSource.id,
        )
        .where(SurveillancePublication.project == "systematic-research")
        .where(SurveillancePublication.publication_status != "retracted")
        .where(SurveillanceSource.is_enabled.is_(True))
        .where(SurveillanceSource.access_class == "public")
        .order_by(SurveillancePublication.created_at.desc())
        .limit(limit)
    ).all()
    return {
        "question_seeds": [
            {
                "publication_id": str(publication.id),
                "content_digest": publication.content_digest,
                "title": publication.title,
                "canonical_url": publication.canonical_url,
                "published_at": publication.published_at.isoformat(),
                "source_key": source.source_key,
                "domains": source.domains,
                "novelty_score": publication.assessment.get("novelty_score"),
                "evidence_quality": publication.assessment.get("evidence_quality"),
                "proposed_question": publication.routing.get("proposed_question"),
                "fetch_receipt_digest": publication.provenance.get(
                    "fetch_receipt_digest"
                ),
                "trust_class": (
                    "social_observation_only"
                    if getattr(source, "feed_kind", None) == "public_social_search"
                    else "public_metadata_question_seed"
                ),
            }
            for publication, source in records
        ],
        "claim_boundary": (
            "Public metadata may seed a falsifiable question after injection screening. "
            "It is not scientific support, mathematical verification, code authority, "
            "execution approval or promotion evidence."
        ),
    }


def _exploration_frontier(catalog: dict, memory: dict, *, ordinal: int) -> list[dict]:
    recent = {
        instrument
        for item in memory.get("recent_candidates", [])
        for instrument in item.get("instruments", [])
    }
    eligible = [
        item
        for item in discovery_panels(catalog)
        if item.get("fetch_status") == "success"
        and item.get("timeframe") == "1m"
    ]
    underexplored = [item for item in eligible if item.get("instrument") not in recent]
    pool = underexplored or eligible
    if not pool:
        return []
    width = min(16, len(pool))
    offset = ((max(1, ordinal) - 1) * width) % len(pool)
    selected = (pool[offset:] + pool[:offset])[:width]
    return [
        {
            key: item.get(key)
            for key in (
                "venue",
                "market",
                "instrument",
                "timeframe",
                "first_ts",
                "last_ts",
                "actual_rows",
            )
        }
        for item in selected
    ]


def _mechanism_primitive_catalog(mandate: AlphaResearchMandate) -> dict:
    primitives = []
    for capability in mandate.specification["strategy_catalog"]["capabilities"]:
        contract = capability.get("research_contract") or {}
        primitives.append(
            {
                "hypothesis_id": capability["hypothesis_id"],
                "title": capability["title"],
                "hypothesis_family": capability["hypothesis_family"],
                "description": capability["description"],
                "market_mechanism": contract.get("market_mechanism"),
                "required_indicators": contract.get("required_indicators", []),
                "indicator_defaults": contract.get("indicator_defaults", {}),
                "csi": contract.get("csi", {}),
                "gates": contract.get("gates", []),
                "mechanism_definition": contract.get("mechanism_definition", {}),
                "data_requirements": contract.get("data_requirements", {}),
                "falsification_criteria": contract.get("falsification_criteria", []),
                "expected_failure_modes": contract.get("expected_failure_modes", []),
                "reuse_blockers": capability["reuse_blockers"],
                "contract_digest": capability["contract_digest"],
                "research_contract_digest": capability.get("research_contract_digest"),
            }
        )
    return {
        "primitives": primitives,
        "claim_boundary": (
            "A primitive is a falsifiable prior design from the pinned Bulletproof "
            "catalog. It may seed, condition or rival a question, but is not a true "
            "market state, reusable edge or automatic trading gate without new evidence."
        ),
    }


def _bounded_context(db: Session, mandate: AlphaResearchMandate) -> dict:
    corpus = _discovery_corpus(db, mandate)
    attempts = db.scalars(
        select(AlphaCampaignAttempt)
        .order_by(AlphaCampaignAttempt.created_at.desc())
        .limit(40)
    ).all()
    telemetry = db.scalars(
        select(ExecutionTelemetryReplay)
        .order_by(ExecutionTelemetryReplay.observed_at.desc())
        .limit(5)
    ).all()
    catalog_binding = mandate.specification.get("discovery_catalog")
    catalog = (
        lake_inventory_summary(
            db,
            receipt_id=catalog_binding["producer_receipt_id"],
            receipt_digest=catalog_binding["receipt_digest"],
        )
        if catalog_binding
        else lake_inventory_summary(db)
    )
    catalog["discovery_authority"] = bool(catalog_binding)
    from app.contracts.research_availability import availability_snapshot
    # New visibility must never mutate the mandate's admitted execution bindings.
    latest_catalog = lake_inventory_summary(db) if catalog_binding else catalog
    data_availability = availability_snapshot(_dataset_inventory(mandate), latest_catalog, catalog,
                                              source_commit=mandate.specification["bulletproof_source_commit"])
    research_memory = _recent_research_memory(db)
    research_memory["verified_publications"] = recent_lessons(db)
    research_memory["operator_check_reminders"] = correction_reminders(db)
    research_memory["exploration_frontier"] = _exploration_frontier(
        catalog, research_memory, ordinal=getattr(mandate, "cycle_count", 0) + 1
    )
    return {
        "schema_version": "alpha004-research-context-v1.0.0",
        "mandate_digest": mandate.mandate_digest,
        "objective": mandate.objective,
        "research_intelligence": corpus,
        "prior_attempts": [
            {
                "question": item.question,
                "outcome": item.outcome,
                "failed_gates": item.gate_report.get("failed_gates", []),
                "attempt_digest": item.attempt_digest,
            }
            for item in attempts
        ],
        "recent_research_memory": research_memory,
        "economic_discovery": economic_slate(
            catalog if catalog_binding else {},
            maximum_assets=(catalog_binding or {}).get("maximum_assets_per_hypothesis", 1),
            window=coverage_window(mandate.specification),
            ordinal=getattr(mandate, "cycle_count", 0),
            recent={symbol for item in research_memory.get("recent_candidates", [])
                    for symbol in item.get("instruments", [])},
        ),
        "native_signal_surveillance": _recent_signal_surveillance(db),
        "external_research_surveillance": _recent_external_surveillance(db),
        "execution_observations": [
            {
                "venue": item.venue,
                "environment": item.environment,
                "status": item.status,
                "projection_digest": item.projection_digest,
                "summary": item.projection.get("summary", {}),
            }
            for item in telemetry
        ],
        "portfolio_gaps": ["no_current_risk004_admitted_candidate"],
        "datasets": _dataset_inventory(mandate),
        "lake_catalog": catalog,
        "data_availability": data_availability,
        "method_design_policy": {
            "version": 1,
            "discovery_reasoning_version": 1,
            "reminder_assessment_version": 1,
            "discovery_programs": list(discovery_reasoning.PROGRAMS),
            "discovery_choice_paths": list(discovery_reasoning.PATHS),
            "require_choice_classification": True,
            "scope": "new_candidates_only_not_historical_recovery",
            "model_choices_are_not_founder_requirements": True,
            "revision_requires_fresh_review": True,
            "preserve_historical_frozen_requirements": True,
        },
        "strategy_catalog": mandate.specification["strategy_catalog"],
        "mechanism_primitive_catalog": _mechanism_primitive_catalog(mandate),
        "research_constraints": {
            "minimum_liquidity_usd": mandate.specification["minimum_liquidity_usd"],
            "liquidity_measurement_fields": sorted(_LIQUIDITY_FIELDS),
            "historical_group_labels_are_not_mandatory_universes": True,
            "maximum_variants_per_hypothesis": mandate.budget[
                "maximum_variants_per_hypothesis"
            ],
            "execution_window_start": mandate.specification["execution_window_start"],
            "execution_window_end": mandate.specification["execution_window_end"],
            "bulletproof_source_commit": mandate.specification[
                "bulletproof_source_commit"
            ],
            "universe_selection": (
                "preregister before outcomes; manifest-visible assets may be proposed, "
                "but only content-admitted panels may execute"
            ),
            "maximum_assets_per_hypothesis": (
                catalog_binding.get("maximum_assets_per_hypothesis", 1)
                if catalog_binding
                else 1
            ),
            "large_basket_threshold": (
                catalog_binding.get("large_basket_threshold", 20)
                if catalog_binding
                else 20
            ),
            "large_basket_policy": (
                catalog_binding.get(
                    "large_basket_policy",
                    "point_in_time_overlap_liquidity_and_compute_admission",
                )
                if catalog_binding
                else "point_in_time_overlap_liquidity_and_compute_admission"
            ),
            "historical_window_policy": mandate.specification.get(
                "historical_window_policy"
            ),
            "catalog_visibility_is_not_execution_admission": True,
            "new_code_requires_explicit_approval": True,
            "capital_or_order_authority": False,
        },
        "equation_policy": {
            "llm_output_is_never_ground_truth": True,
            "allowed_statuses": [
                "source_replayed",
                "deterministically_verified",
                "pending_independent_verification",
            ],
            "campaign_use_requires": "bound_deterministic_or_independent_verification_receipt",
        },
    }


def _task(
    db: Session,
    mandate: AlphaResearchMandate,
    cycle: AlphaDiscoveryCycle,
    stage: str,
    context: dict,
    *,
    task_number: str | None = None,
) -> Task:
    from app.contracts.discovery_delivery import plan_delivery

    # Run before task creation on initial dispatch, follow-ups and replacements.
    _, delivery = plan_delivery(context)
    stage_code = {"intelligence": "I", "hypothesis": "H", "representation": "R"}[stage]
    titles = {
        "intelligence": "Synthesize evidence for an alpha discovery cycle",
        "hypothesis": "Propose falsifiable predictive hypotheses",
        "representation": "Select causal data representations for predictive hypotheses",
    }
    objectives = {
        "intelligence": "Synthesize cited mechanisms, contradictions, failures and testable gaps without proposing trades.",
        "hypothesis": "Produce typed, evidence-grounded predictive hypotheses that fit visible point-in-time data.",
        "representation": "Select point-in-time baskets, transformations and complete-bar timeframes without inspecting outcomes.",
    }
    capabilities = {
        "intelligence": ["research-intelligence", "knowledge-retrieval"],
        "hypothesis": ["research-proposal", "prior-art"],
        "representation": ["data-representation", "market-data-read"],
    }
    task = build_task(
        TaskCreate(
            task_number=task_number
            or f"A4-{str(mandate.id)[:8]}-{cycle.ordinal:03d}-{stage_code}",
            project="systematic-research",
            task_type="alpha_discovery",
            title=titles[stage],
            objective=objectives[stage],
            priority=80,
            risk_level=0,
            created_by="alpha-continuous-director",
            input_contract={
                "repository": "swarm-control-plane",
                "workflow": "alpha-discovery",
                "base_ref": "main",
                "stage": stage,
                "mandate_id": str(mandate.id),
                "mandate_digest": mandate.mandate_digest,
                "cycle_id": str(cycle.id),
                "maximum_candidates": mandate.budget["maximum_candidates_per_cycle"],
                "context": context,
                "authority": "no_capital_research",
            },
            expected_outputs=[
                {
                    "intelligence": "structured cited research brief",
                    "hypothesis": "typed falsifiable candidates",
                    "representation": "pre-outcome data representation plans",
                }[stage]
            ],
            acceptance_criteria=[
                "all claims cite supplied immutable evidence",
                "operational instructions and vague topics are rejected",
                "no hidden holdout, capital, order, shadow or self-approval authority exists",
            ],
            approval_policy={
                "kind": "canonical_research_mandate",
                "mandate_digest": mandate.mandate_digest,
                **({"discovery_delivery": delivery} if delivery else {}),
            },
            approval_required=False,
            required_capabilities=capabilities[stage],
            allowed_machines=["vm1-developer"],
            max_attempts=3,
        )
    )
    persist_new_task(db, task)
    return task


def retry_invalid_discovery_stage(
    db: Session,
    mandate: AlphaResearchMandate,
    payload: AlphaDiscoveryStageRetry,
) -> AlphaDiscoveryCycle:
    if mandate.mandate_digest != payload.expected_mandate_digest:
        raise HTTPException(409, "Mandate digest changed before stage recovery.")
    if (
        mandate.status != "active"
        or not mandate.valid_from <= now() < mandate.valid_until
    ):
        raise HTTPException(409, "Stage recovery requires an active mandate.")
    cycle = db.scalar(
        select(AlphaDiscoveryCycle)
        .where(AlphaDiscoveryCycle.mandate_id == mandate.id)
        .order_by(AlphaDiscoveryCycle.ordinal.desc())
        .with_for_update()
        .limit(1)
    )
    if cycle is None or cycle.id != payload.expected_cycle_id:
        raise HTTPException(409, "The expected discovery cycle is no longer current.")
    invalid_stages = {
        "review_invalid_intelligence_output": (
            "intelligence",
            "intelligence_task_id",
            "intelligence_synthesis",
            "await_recovered_intelligence",
        ),
        "review_invalid_hypothesis_output": (
            "hypothesis",
            "hypothesis_task_id",
            "hypothesis_generation",
            "await_recovered_hypothesis",
        ),
        "review_invalid_representation_output": (
            "representation",
            "representation_task_id",
            "representation_selection",
            "await_recovered_representation",
        ),
    }
    failed_stages = {
        "repair_research_intelligence_worker": (
            "intelligence",
            "intelligence_task_id",
            "intelligence_synthesis",
            "await_recovered_intelligence",
        ),
        "repair_senior_researcher": (
            "hypothesis",
            "hypothesis_task_id",
            "hypothesis_generation",
            "await_recovered_hypothesis",
        ),
        "repair_representation_worker": (
            "representation",
            "representation_task_id",
            "representation_selection",
            "await_recovered_representation",
        ),
    }
    recovery = (
        invalid_stages.get(cycle.next_action) or failed_stages.get(cycle.next_action)
        if cycle.status == "needs_attention"
        else None
    )
    if recovery is None:
        raise HTTPException(409, "The current cycle has no recoverable stage to retry.")
    stage, task_attribute, phase, next_action = recovery
    previous = db.get(Task, getattr(cycle, task_attribute))
    failed_recovery = cycle.next_action in failed_stages
    expected_statuses = {"failed", "cancelled"} if failed_recovery else {"succeeded"}
    if previous is None or previous.status not in expected_statuses:
        raise HTTPException(409, "Stage recovery requires retained terminal evidence.")
    contract = previous.input_contract or {}
    if any(
        contract.get(key) != value
        for key, value in {
            "mandate_id": str(mandate.id),
            "mandate_digest": mandate.mandate_digest,
            "cycle_id": str(cycle.id),
            "stage": stage,
        }.items()
    ):
        raise HTTPException(
            409, "The retained stage contract no longer matches the cycle."
        )
    recovery_context = deepcopy(contract.get("context", {}))
    if stage == "representation" and not failed_recovery:
        # Legacy retries carried only the last error. Recover the whole cycle's
        # rejection chain from the controller, not from model-supplied text.
        findings = db.scalars(
            select(AlphaDiscoveryEvent.payload)
            .where(
                AlphaDiscoveryEvent.mandate_id == mandate.id,
                AlphaDiscoveryEvent.cycle_id == cycle.id,
                AlphaDiscoveryEvent.event_type == "representation_output_rejected",
            )
            .order_by(AlphaDiscoveryEvent.sequence)
        ).all()
        if not findings or findings[-1].get("task_id") != str(previous.id):
            raise HTTPException(
                409,
                "Representation recovery requires its retained validation failure.",
            )
        recovery_context["recovery_feedback"] = {
            "previous_task_id": str(previous.id),
            "validation_error": findings[-1]["detail"][:2000],
            "validation_history": [
                {"task_id": item["task_id"], "error": item["detail"][:2000]}
                for item in findings
            ],
            "correction_requirements": [
                "preserve the frozen hypothesis and metadata-only selection boundary",
                "return a complete plan that validates against the supplied schema",
                "use only declared operations and their bounded parameter contracts",
                "do not inspect outcomes or silently weaken the research question",
            ],
        }
    replacement = _task(
        db,
        mandate,
        cycle,
        stage,
        recovery_context,
        task_number=f"{previous.task_number}-R{previous.id.hex[:8]}",
    )
    setattr(cycle, task_attribute, replacement.id)
    cycle.status = "running"
    cycle.phase = phase
    cycle.next_action = next_action
    cycle.completed_at = None
    cycle.heartbeat_at = now()
    _event(
        db,
        mandate,
        (
            "failed_discovery_stage_superseded"
            if failed_recovery
            else "invalid_discovery_stage_superseded"
        ),
        {
            "stage": stage,
            "actor": payload.actor,
            "reason": payload.reason,
            "previous_task_id": str(previous.id),
            "previous_result_digest": digest_document(previous.result or {}),
            "validation_feedback_digest": digest_document(
                recovery_context.get("recovery_feedback", {})
            ),
            "replacement_task_id": str(replacement.id),
        },
        cycle,
    )
    return cycle


def _automatically_correct_invalid_representation(
    db: Session,
    mandate: AlphaResearchMandate,
    cycle: AlphaDiscoveryCycle,
    previous: Task,
    detail: str,
) -> bool:
    """Create a bounded successor for a structurally invalid representation."""
    correction_count = int(
        db.scalar(
            select(func.count(AlphaDiscoveryEvent.id)).where(
                AlphaDiscoveryEvent.cycle_id == cycle.id,
                AlphaDiscoveryEvent.event_type
                == "invalid_representation_automatically_superseded",
            )
        )
        or 0
    )
    if correction_count >= _MAX_AUTOMATIC_REPRESENTATION_CORRECTIONS:
        return False
    contract = previous.input_contract or {}
    recovery_context = deepcopy(contract.get("context", {}))
    prior = recovery_context.get("recovery_feedback") or {}
    history = prior.get("validation_history", [])
    # A predecessor created before history tracking has only its last rejection.
    if not history and prior.get("previous_task_id") and prior.get("validation_error"):
        history = [{"task_id": prior["previous_task_id"], "error": prior["validation_error"]}]
    recovery_context["recovery_feedback"] = {
        "previous_task_id": str(previous.id),
        "validation_error": detail[:2000],
        "validation_history": [*history, {"task_id": str(previous.id), "error": detail[:2000]}],
        "correction_requirements": [
            "recheck every validation_history finding against the complete revised output",
            "preserve the frozen hypothesis and metadata-only selection boundary",
            "return one complete schema-valid plan for every frozen candidate",
            "preserve instruments and basket members in the same declared order",
            "use only catalog-evidenced membership labels and declared operations",
            "do not inspect outcomes or silently weaken the research question",
        ],
    }
    replacement = _task(
        db,
        mandate,
        cycle,
        "representation",
        recovery_context,
        task_number=f"{previous.task_number}-A{correction_count + 1}",
    )
    cycle.representation_task_id = replacement.id
    cycle.status = "running"
    cycle.phase = "representation_selection"
    cycle.next_action = "await_recovered_representation"
    cycle.completed_at = None
    cycle.heartbeat_at = now()
    _event(
        db,
        mandate,
        "invalid_representation_automatically_superseded",
        {
            "stage": "representation",
            "previous_task_id": str(previous.id),
            "previous_result_digest": digest_document(previous.result or {}),
            "validation_feedback_digest": digest_document(
                recovery_context["recovery_feedback"]
            ),
            "replacement_task_id": str(replacement.id),
            "correction_ordinal": correction_count + 1,
            "maximum_corrections": _MAX_AUTOMATIC_REPRESENTATION_CORRECTIONS,
            "authority": "bounded_no_capital_contract_correction",
        },
        cycle,
    )
    return True


def _automatically_retry_failed_discovery_stage(
    db: Session,
    mandate: AlphaResearchMandate,
    cycle: AlphaDiscoveryCycle,
    previous: Task,
    stage: str,
) -> bool:
    """Retry a terminal discovery-worker failure without expanding authority."""
    failure = previous.failure if isinstance(previous.failure, dict) else {}
    quotation = failure.get("error_category") == "invalid_reading_quotation"
    query_repair = failure.get("error_category") == "invalid_search_concepts"
    if quotation or query_repair:
        binding = previous.input_contract or {}
        if not (
            stage == "intelligence" and previous.status == "failed"
            and previous.id == cycle.intelligence_task_id
            and mandate.status == "active" and mandate.valid_from <= now() < mandate.valid_until
            and binding.get("stage") == stage and binding.get("cycle_id") == str(cycle.id)
            and binding.get("mandate_digest") == mandate.mandate_digest
            and binding.get("context", {}).get("investigation_round", {}).get("windows")
        ):
            return False
        if query_repair:
            state = binding["context"]["investigation_round"]
            if state.get("query_policy") != "concepts-v1" or state.get("step") != "gap":
                return False
    elif failure.get("retryable") is False:
        return False
    retry_count = int(
        db.scalar(
            select(func.count(AlphaDiscoveryEvent.id)).where(
                AlphaDiscoveryEvent.cycle_id == cycle.id,
                AlphaDiscoveryEvent.event_type
                == "failed_discovery_stage_automatically_superseded",
            )
        )
        or 0
    )
    if retry_count >= 2:
        return False
    contract = previous.input_contract or {}
    recovery_context = deepcopy(contract.get("context", {}))
    recovery_context["recovery_feedback"] = {
        "previous_task_id": str(previous.id),
        "failure_category": failure.get("error_category", "unknown"),
        "failure_detail": str(failure.get("detail", ""))[:2000],
        "correction_requirements": [
            "preserve the frozen stage input and mandate digest",
            "retry only within the original no-capital read-only authority",
            "return a complete schema-valid bounded result",
        ],
    }
    if query_repair:
        recovery_context["recovery_feedback"]["correction_requirements"].append(
            "Reformulate with distinct, short search concepts. Do not repeat earlier terms in a new order."
        )
    if quotation:
        recovery_context["recovery_feedback"]["correction_requirements"].append(
            "Verify every reading sample against its own window: copy 3-6 contiguous words "
            "verbatim (entire text if shorter), at most 120 characters. Never invent unavailable text."
        )
    replacement = _task(
        db,
        mandate,
        cycle,
        stage,
        recovery_context,
        task_number=f"{previous.task_number}-F{retry_count + 1}",
    )
    task_attributes = {
        "intelligence": "intelligence_task_id",
        "hypothesis": "hypothesis_task_id",
        "representation": "representation_task_id",
    }
    phases = {
        "intelligence": ("intelligence_synthesis", "await_recovered_intelligence"),
        "hypothesis": ("hypothesis_generation", "await_recovered_hypothesis"),
        "representation": (
            "representation_selection",
            "await_recovered_representation",
        ),
    }
    setattr(cycle, task_attributes[stage], replacement.id)
    cycle.status = "running"
    cycle.phase, cycle.next_action = phases[stage]
    cycle.completed_at = None
    cycle.heartbeat_at = now()
    _event(
        db,
        mandate,
        "failed_discovery_stage_automatically_superseded",
        {
            "stage": stage,
            "previous_task_id": str(previous.id),
            "failure_digest": digest_document(failure),
            "replacement_task_id": str(replacement.id),
            "retry_ordinal": retry_count + 1,
            "maximum_retries": 2,
            "authority": "bounded_no_capital_runtime_recovery",
        },
        cycle,
    )
    return True


def _retire_superseded_discovery_stalls(
    db: Session,
    mandate: AlphaResearchMandate,
    newest_cycle: AlphaDiscoveryCycle,
    moment: datetime,
) -> None:
    """Remove false operator stalls after a newer cycle has replenished the queue."""
    newest_ordinal = getattr(newest_cycle, "ordinal", None)
    if not isinstance(newest_ordinal, int):
        return
    superseded = db.scalars(
        select(AlphaDiscoveryCycle).where(
            AlphaDiscoveryCycle.mandate_id == mandate.id,
            AlphaDiscoveryCycle.ordinal < newest_ordinal,
            AlphaDiscoveryCycle.campaign_id.is_(None),
            AlphaDiscoveryCycle.status == "needs_attention",
            AlphaDiscoveryCycle.next_action.in_(
                {
                    "repair_research_intelligence_worker",
                    "repair_senior_researcher",
                    "repair_data_representation_agent",
                    "review_invalid_intelligence_output",
                    "review_invalid_hypothesis_output",
                    "review_invalid_representation_output",
                }
            ),
        )
    ).all()
    for cycle in superseded:
        retained_next_action = cycle.next_action
        cycle.status = "rejected"
        cycle.phase = "complete"
        cycle.next_action = "schedule_next_discovery_cycle"
        cycle.completed_at = moment
        cycle.heartbeat_at = moment
        _event(
            db,
            mandate,
            "invalid_discovery_cycle_superseded_by_replenishment",
            {
                "retained_next_action": retained_next_action,
                "successor_cycle_id": str(newest_cycle.id),
                "successor_ordinal": newest_cycle.ordinal,
                "authority": "no_capital_queue_reconciliation",
            },
            cycle,
        )


def recover_data_admission(
    db: Session,
    mandate: AlphaResearchMandate,
    payload: AlphaDataAdmissionRecovery,
) -> AlphaDiscoveryCycle:
    if mandate.mandate_digest != payload.expected_mandate_digest:
        raise HTTPException(409, "Mandate digest changed before admission recovery.")
    if (
        mandate.status != "active"
        or not mandate.valid_from <= now() < mandate.valid_until
    ):
        raise HTTPException(409, "Admission recovery requires an active mandate.")
    cycle = db.get(AlphaDiscoveryCycle, payload.expected_cycle_id)
    if cycle is None or cycle.mandate_id != mandate.id:
        raise HTTPException(409, "Admission recovery cycle does not match the mandate.")
    admission = db.scalar(
        select(AlphaCandidateDataAdmission).where(
            AlphaCandidateDataAdmission.task_id == payload.expected_task_id
        )
    )
    candidate = (
        db.get(AlphaDiscoveryCandidate, admission.candidate_id)
        if admission is not None
        else None
    )
    if (
        admission is None
        or candidate is None
        or candidate.cycle_id != cycle.id
        or admission.status != "failed"
        or cycle.status != "rejected"
    ):
        raise HTTPException(
            409, "Admission recovery ledger is not the expected failure."
        )
    task = db.get(Task, payload.expected_task_id)
    contract = task.input_contract if task is not None else {}
    catalog = admission_authority(db, mandate.specification, candidate.document["data"])
    if (
        task is None
        or task.status != "succeeded"
        or contract.get("candidate_id") != str(candidate.id)
        or contract.get("candidate_digest") != candidate.candidate_digest
        or contract.get("catalog_receipt_digest") != catalog.get("receipt_digest")
        or contract.get("source_commit")
        != mandate.specification.get("bulletproof_source_commit")
    ):
        raise HTTPException(
            409, "Successful admission task does not match frozen scope."
        )
    prior_failure = admission.failure
    admission.status = "queued"
    admission.failure = {}
    admission.completed_at = None
    candidate.disposition = "awaiting_data_admission"
    candidate.reason_codes = [r for r in candidate.reason_codes if r != "selected_panel_admission_failed"]
    cycle.status = "awaiting_data_admission"
    cycle.phase = "data_admission"
    cycle.next_action = "await_selected_panel_admission"
    cycle.completed_at = None
    founder_idea = db.scalar(
        select(AlphaFounderResearchIdea).where(
            AlphaFounderResearchIdea.cycle_id == cycle.id
        )
    )
    if founder_idea is not None:
        founder_idea.status = "processing"
    _event(
        db,
        mandate,
        "selected_panel_admission_recovered",
        {
            "actor": payload.actor,
            "reason": payload.reason,
            "cycle_id": str(cycle.id),
            "candidate_id": str(candidate.id),
            "task_id": str(task.id),
            "task_plan_digest": task.plan_digest,
            "prior_failure": prior_failure,
        },
        cycle,
    )
    if not _reconcile_data_admissions(db, mandate, cycle):
        raise HTTPException(409, "Recovered admission did not reconcile.")
    return cycle


def queue_founder_idea(
    db: Session, mandate: AlphaResearchMandate, payload: AlphaFounderResearchIdeaCreate
) -> AlphaFounderResearchIdea:
    if getattr(mandate, "specification", {}).get("external_seed"):
        raise HTTPException(409, "External investigation objective is already bound.")
    if getattr(mandate, 'specification', {}).get('discovery_enabled', True) is not True:
        raise HTTPException(409, 'This mandate does not authorize discovery; retain the idea outside execution until separately authorized.')
    if mandate.status not in {"active", "awaiting_approval"} or not (
        mandate.valid_from <= now() < mandate.valid_until
    ):
        raise HTTPException(
            409, "Founder research ideas require a current active or proposed mandate."
        )
    if mandate.mandate_digest != payload.expected_mandate_digest:
        raise HTTPException(409, "Mandate digest changed before the idea was queued.")
    constraints = {
        "minimum_history_days": payload.minimum_history_days,
        "maximum_variants": payload.maximum_variants,
        "minimum_instruments": payload.minimum_instruments,
        "maximum_instruments": payload.maximum_instruments,
        "universe_selection_policy": payload.universe_selection_policy,
        "universe_slices": payload.universe_slices,
        "selection_timing": "frozen_before_outcome_evaluation",
    }
    if payload.recovery_candidate_id is not None:
        from app.services.alpha_candidate_recovery import recovery_scope
        try:
            constraints["retained_candidate_recovery"] = recovery_scope(
                db, mandate, payload.recovery_candidate_id, payload.expected_recovery_candidate_digest,
                schema_version=(4 if payload.native_feasibility_task_id is not None else
                                3 if payload.requirements_rejection_event_id is not None else 2),
                rejection_event_id=payload.requirements_rejection_event_id,
                expected_rejection_digest=payload.expected_requirements_rejection_digest,
                native_task_id=payload.native_feasibility_task_id,
                expected_native_digest=payload.expected_native_feasibility_digest,
            )
            if constraints["retained_candidate_recovery"].get("schema_version") == 3:
                from app.services.alpha_requirements_correction import correction_worklist
                constraints["requirements_correction_worklist"] = correction_worklist(
                    constraints["retained_candidate_recovery"])
        except (KeyError, TypeError, ValueError) as exc:
            raise HTTPException(409, str(exc)) from exc
    idea_digest = digest_document(
        {
            "mandate_digest": mandate.mandate_digest,
            "idea": payload.idea,
            "constraints": constraints,
            "conversation_id": str(payload.conversation_id)
            if payload.conversation_id
            else None,
        }
    )
    existing = db.scalar(
        select(AlphaFounderResearchIdea).where(
            AlphaFounderResearchIdea.idea_digest == idea_digest
        )
    )
    if existing:
        return existing
    idea = AlphaFounderResearchIdea(
        mandate_id=mandate.id,
        conversation_id=payload.conversation_id,
        submitted_by=payload.submitted_by,
        idea=payload.idea,
        constraints=constraints,
        idea_digest=idea_digest,
        status="queued",
    )
    db.add(idea)
    db.flush()
    _event(
        db,
        mandate,
        "founder_research_idea_queued",
        {
            "idea_id": str(idea.id),
            "idea_digest": idea.idea_digest,
            "constraints": constraints,
        },
    )
    return idea


def _next_founder_idea(
    db: Session, mandate: AlphaResearchMandate
) -> AlphaFounderResearchIdea | None:
    if getattr(mandate, "specification", {}).get("external_seed"):
        return None
    queued = db.scalar(
        select(AlphaFounderResearchIdea)
        .where(
            AlphaFounderResearchIdea.mandate_id == mandate.id,
            AlphaFounderResearchIdea.status == "queued",
        )
        .order_by(AlphaFounderResearchIdea.created_at)
        .with_for_update(skip_locked=True)
        .limit(1)
    )
    if queued is not None:
        return queued
    from app.services.alpha_requirements_correction import queue_requirements_correction
    return queue_requirements_correction(db, mandate)


def _new_cycle(
    db: Session,
    mandate: AlphaResearchMandate,
    founder_idea: AlphaFounderResearchIdea | None = None,
    *,
    prepared_context: dict | None = None,
) -> AlphaDiscoveryCycle | None:
    if getattr(mandate, 'specification', {}).get('discovery_enabled', True) is not True:
        return None
    external_seed = getattr(mandate, "specification", {}).get("external_seed")
    if external_seed:
        if founder_idea or prepared_context or mandate.cycle_count:
            raise HTTPException(409, "External session cannot replace an existing cycle or objective.")
        locked = db.scalar(select(AlphaResearchMandate).where(
            AlphaResearchMandate.id == mandate.id).with_for_update().execution_options(populate_existing=True))
        if not locked or locked.cycle_count or locked.status != "active" or locked.valid_until <= now():
            return None
    ordinal = mandate.cycle_count + 1
    context = (
        prepared_context
        if prepared_context is not None
        else _bounded_context(db, mandate)
    )
    grounding = context.get("research_intelligence", {})
    if external_seed:
        from app.services.external_research import external_context
        try:
            context["external_session"] = external_context(db, mandate, context, now())
        except HTTPException:
            if not db.scalar(select(AlphaDiscoveryEvent.id).where(
                AlphaDiscoveryEvent.mandate_id == mandate.id,
                AlphaDiscoveryEvent.event_type == "external_nomination_unavailable").limit(1)):
                _event(db, mandate, "external_nomination_unavailable", {"cycle_created": False})
            return None
        context["method_design_policy"]["discovery_programs"] = ["external"]
    if founder_idea and grounding.get("investigation"):
        raise HTTPException(409, "Investigation cannot replace founder or recovery grounding.")
    if grounding.get("investigation"):
        context["method_design_policy"]["discovery_programs"] = [
            grounding["investigation"]["program"]
        ]
    if grounding.get("abstained") or not grounding.get("citations"):
        grounding_digest = digest_document(grounding)
        existing = db.scalar(select(AlphaDiscoveryEvent.id).where(
            AlphaDiscoveryEvent.mandate_id == mandate.id,
            AlphaDiscoveryEvent.event_type == "discovery_grounding_deferred",
            AlphaDiscoveryEvent.payload["grounding_digest"].astext == grounding_digest,
        ).limit(1))
        if existing is None:
            _event(db, mandate, "discovery_grounding_deferred", {
                "grounding_digest": grounding_digest,
                "reason": grounding.get("error") or "No current admissible citations.",
                "retry_condition": "Current retrieval projection and admissible citations are available.",
                "cycle_budget_consumed": False,
                "model_task_created": False,
            })
        return None
    if founder_idea:
        context = _focus_founder_context(context, founder_idea.idea)
        context["founder_research_idea"] = {
            "id": str(founder_idea.id),
            "idea": founder_idea.idea,
            "idea_digest": founder_idea.idea_digest,
            "constraints": founder_idea.constraints,
            "instruction": (
                "This is explicit source recovery, not novel discovery. Preserve the supplied scientific_identity fields verbatim; do not paraphrase the question, predictor, target, horizon, null, direction, falsification criteria, features or data scope. Reassess representation and scientific requirements independently at the new source. Fresh admission and independent review remain mandatory."
                if founder_idea.constraints.get("retained_candidate_recovery") else
                "Challenge this idea first. Reject it if it is not predictive, causal-timing-safe, "
                "novel, or testable with admitted data; otherwise formalize it as a candidate."
            ),
        }
    if (discovery_reasoning.required(context)
            and "statistical" in context.get("method_design_policy", {}).get("discovery_programs", [])):
        from app.services.statistical_memory import select_lessons
        lessons = select_lessons(db, context, mandate.valid_until)
        if lessons:
            context = {**context, "reviewed_observations": lessons}
    if (mandate.specification.get("investigation_mode") in ("adaptive_v1", "adaptive_v2")
            and not grounding.get("investigation")
            and not (founder_idea and founder_idea.constraints.get("retained_candidate_recovery"))):
        context = {**context, "investigation_round": investigation.start_investigation(
            context, gap_driven=mandate.specification["investigation_mode"] == "adaptive_v2")}
    cycle_digest = digest_document(
        {
            "mandate_digest": mandate.mandate_digest,
            "ordinal": ordinal,
            "context": context,
        }
    )
    cycle = AlphaDiscoveryCycle(
        mandate_id=mandate.id,
        ordinal=ordinal,
        status="running",
        phase="intelligence_synthesis",
        next_action="await_research_intelligence_director",
        context=context,
        research_brief={},
        metrics={"generated": 0, "rejected": 0, "accepted": 0, "duplicated": 0},
        cycle_digest=cycle_digest,
        heartbeat_at=now(),
    )
    db.add(cycle)
    db.flush()
    if founder_idea:
        founder_idea.status = "processing"
        founder_idea.cycle_id = cycle.id
    task = _task(db, mandate, cycle, "intelligence", context)
    cycle.intelligence_task_id = task.id
    mandate.cycle_count = ordinal
    _event(
        db,
        mandate,
        "cycle_started",
        {
            "cycle_digest": cycle_digest,
            "task_id": str(task.id),
            "founder_idea_id": str(founder_idea.id) if founder_idea else None,
        },
        cycle,
    )
    return cycle


def _focus_founder_context(context: dict, idea: str) -> dict:
    """Keep explicit founder challenges inside the model's useful context window."""
    focused = deepcopy(context)
    normalized_idea = idea.upper()
    idea_tokens = set(re.findall(r"[A-Z0-9]+(?:[-_][A-Z0-9]+)*", normalized_idea))

    lake_catalog = focused.get("lake_catalog", {})
    assets = lake_catalog.get("assets", [])
    named_instruments = {
        str(item[-1]).upper()
        for item in assets
        if item and str(item[-1]).upper() in idea_tokens
    }
    if named_instruments:
        lake_catalog["assets"] = [
            item
            for item in assets
            if item and str(item[-1]).upper() in named_instruments
        ]
        candidates = lake_catalog.get("one_year_coverage_candidates", [])
        lake_catalog["one_year_coverage_candidates"] = [
            item
            for item in candidates
            if str(item.get("instrument") or item.get("symbol") or "").upper()
            in named_instruments
        ]

    strategy_catalog = focused.get("strategy_catalog", {})
    capabilities = strategy_catalog.get("capabilities", [])
    selected_capabilities = [
        capability
        for capability in capabilities
        if str(capability.get("hypothesis_id", "")).upper() in idea_tokens
        or (
            capability.get("contract_digest")
            and str(capability["contract_digest"]).upper() in normalized_idea
        )
        or (
            capability.get("research_contract_digest")
            and str(capability["research_contract_digest"]).upper() in normalized_idea
        )
    ]
    if selected_capabilities:
        strategy_catalog["capabilities"] = selected_capabilities

    focused["founder_context_focus"] = {
        "named_instruments": sorted(named_instruments),
        "strategy_hypothesis_ids": [
            item["hypothesis_id"] for item in selected_capabilities
        ],
        "selection_basis": "explicit_founder_idea_references",
        "server_side_validation_unchanged": True,
    }
    return focused


def _candidate_reasons(
    candidate: AlphaPredictiveCandidate,
    cycle: AlphaDiscoveryCycle,
    mandate: AlphaResearchMandate,
    prior_questions: list[str],
    db: Session | None = None,
) -> tuple[list[str], int | None]:
    reasons: list[str] = []
    if cycle.context.get("data_availability"):
        from app.contracts.research_availability import assess_request
        preflight = assess_request(cycle.context["data_availability"], candidate.data.model_dump(mode="json"))
        if preflight["status"] == "await_data":
            reasons.append("discovery_data_requirements_not_demonstrated")
    founder_constraints = cycle.context.get("founder_research_idea", {}).get(
        "constraints", {}
    )
    catalog_policy = mandate.specification.get("discovery_catalog") or {}
    maximum_assets = int(catalog_policy.get("maximum_assets_per_hypothesis", 128))
    if len(candidate.data.instruments) > maximum_assets:
        reasons.append("mandate_maximum_assets_exceeded")
    mandate_id = getattr(mandate, "id", None)
    cycle_id = getattr(cycle, "id", None)
    if db is not None and mandate_id is not None and cycle_id is not None:
        active_instrument_sets = _active_parallel_instrument_sets(
            db,
            mandate_id=mandate_id,
            exclude_cycle_id=cycle_id,
        )
        instrument_set = tuple(
            sorted({instrument.upper() for instrument in candidate.data.instruments})
        )
        if instrument_set and instrument_set in active_instrument_sets:
            reasons.append("parallel_instrument_set_saturated")
    if founder_constraints:
        maximum_variants = int(founder_constraints.get("maximum_variants", 8))
        minimum_history_days = int(founder_constraints.get("minimum_history_days", 365))
        minimum_instruments = int(founder_constraints.get("minimum_instruments", 1))
        maximum_instruments = int(
            founder_constraints.get("maximum_instruments", maximum_assets)
        )
        if candidate.parameter_budget.maximum_variants > maximum_variants:
            reasons.append("founder_variant_budget_exceeded")
        if candidate.data.minimum_history_observations < minimum_history_days * 1440:
            reasons.append("founder_minimum_history_not_requested")
        if len(candidate.data.instruments) < minimum_instruments:
            reasons.append("founder_minimum_instruments_not_met")
        if len(candidate.data.instruments) > maximum_instruments:
            reasons.append("founder_maximum_instruments_exceeded")
        window_start = datetime.fromisoformat(
            mandate.specification["execution_window_start"]
        )
        window_end = datetime.fromisoformat(
            mandate.specification["execution_window_end"]
        )
        if (window_end - window_start).total_seconds() < minimum_history_days * 86400:
            reasons.append("mandate_window_below_founder_minimum")
    question = " ".join(candidate.question.lower().split())
    words = set(question.replace("?", "").split())
    if question.startswith(_IMPERATIVE_PREFIXES):
        reasons.append("imperative_or_operational_instruction")
    if "?" not in candidate.question or not words.intersection(_PREDICTIVE_TERMS):
        reasons.append("not_explicitly_predictive")
    if len(words) < 10:
        reasons.append("vague_or_underspecified")
    evidence = method_evidence_context(cycle.context, getattr(cycle, "research_brief", None)).get("research_intelligence", {}).get("citations", [])
    allowed_pairs = {(item["object_id"], item["content_digest"]) for item in evidence}
    citation_text = {
        (item["object_id"], item["content_digest"]): item.get("text", "")
        for item in evidence
    }
    supplied_pairs = {
        (str(object_id), digest)
        for object_id, digest in zip(
            candidate.evidence_object_ids, candidate.evidence_digests, strict=True
        )
    }
    if not supplied_pairs.issubset(allowed_pairs):
        reasons.append("unreplayable_evidence_citation")
    for equation in candidate.equations:
        if (
            str(equation.source_object_id),
            equation.source_content_digest,
        ) not in allowed_pairs:
            reasons.append("unreplayable_equation_source")
        if equation.verification == "pending_independent_verification":
            reasons.append("equation_verification_pending")
        if equation.verification == "source_replayed":
            compact_expression = "".join(equation.expression.split())
            compact_source = "".join(equation.source_excerpt.split())
            compact_citation = "".join(
                citation_text.get(
                    (str(equation.source_object_id), equation.source_content_digest),
                    "",
                ).split()
            )
            if (
                compact_expression not in compact_source
                or compact_source not in compact_citation
            ):
                reasons.append("equation_source_replay_mismatch")
            reasons.append("equation_verification_required_for_campaign")
        if equation.verification in {
            "deterministically_verified",
            "independently_verified",
        }:
            valid_receipt = False
            if db is not None and equation.verification_receipt_digest:
                from app.services.scientific_assurance import receipt_matches_equation

                valid_receipt = receipt_matches_equation(
                    db,
                    equation.verification_receipt_digest,
                    source_object_id=equation.source_object_id,
                    source_content_digest=equation.source_content_digest,
                    expression=equation.expression,
                    required_level=(
                        "independently_verified"
                        if equation.verification == "independently_verified"
                        else "machine_verified"
                    ),
                )
            if not valid_receipt:
                reasons.append("equation_assurance_receipt_invalid_or_unbound")
    binding_index = None
    for item in cycle.context.get("datasets", []):
        required_fields = set(candidate.data.required_fields)
        output_columns = set(item.get("output_columns", []))
        if (
            item["venue"] == candidate.data.venue
            and set(candidate.data.instruments).issubset(set(item["instruments"]))
            and item["timeframe"] == candidate.data.timeframe
            and item["rows"] >= candidate.data.minimum_history_observations
            and required_fields.issubset(output_columns)
            and bool(required_fields & _LIQUIDITY_FIELDS)
        ):
            binding_index = item["binding_index"]
            break
    if binding_index is None:
        catalog = cycle.context.get("lake_catalog", {})
        visible = {
            (
                str(item.get("venue", "")).lower(),
                str(item.get("instrument", "")).upper(),
            )
            for item in discovery_panels(catalog)
            if item.get("fetch_status") == "success"
            and item.get("timeframe") == candidate.data.timeframe
            and item.get("venue") in catalog_policy.get(
                "allowed_venues", mandate.specification.get("allowed_venues", [])
            )
        }
        requested = {
            (candidate.data.venue, instrument)
            for instrument in candidate.data.instruments
        }
        if (
            catalog.get("discovery_authority") is True
            and requested
            and requested.issubset(visible)
            and len(requested) <= maximum_assets
        ):
            reasons.append("data_admission_required")
        else:
            reasons.append("data002_003_availability_not_demonstrated")
    if (
        candidate.data.liquidity_floor_usd
        < mandate.specification["minimum_liquidity_usd"]
    ):
        reasons.append("liquidity_floor_below_mandate")
    if candidate.reusable_hypothesis_id is not None:
        capability = next(
            (
                item
                for item in mandate.specification["strategy_catalog"]["capabilities"]
                if item["hypothesis_id"] == candidate.reusable_hypothesis_id
            ),
            None,
        )
        if capability is None:
            reasons.append("reusable_hypothesis_not_in_frozen_catalog")
        elif not capability["bounded_weekly_reuse_eligible"]:
            reasons.append("reusable_hypothesis_exceeds_weekly_variant_budget")
        elif len(candidate.data.instruments) > capability["maximum_instruments"]:
            reasons.append("reusable_hypothesis_input_cardinality_mismatch")
        elif candidate.data.research_timeframe not in capability["signal_timeframes"]:
            reasons.append("reusable_hypothesis_timeframe_mismatch")
    normalized_prior = {" ".join(item.lower().split()) for item in prior_questions}
    from app.services.alpha_candidate_recovery import matching_recovery, normalized
    try:
        recovery = matching_recovery(db, mandate, cycle, candidate)
    except (KeyError, TypeError, ValueError) as exc:
        reasons.append("retained_source_recovery_invalid")
        if hasattr(exc, "reason_code"):
            from app.services.alpha_disposition import retain_disposition
            retain_disposition(db, mandate, exc.reason_code,
                {"cycle_id": str(cycle.id), "detail": str(exc)})
        recovery = None
    if recovery is not None:
        # Exempt only this exact, still-untested question. Other novelty checks
        # and every representation, data, review and execution gate remain.
        normalized_prior.discard(normalized(recovery["scientific_identity"]["question"]))
    if question in normalized_prior:
        reasons.append("duplicate_prior_question")
    if any(_question_similarity(question, item) >= 0.8 for item in normalized_prior):
        reasons.append("semantic_duplicate_prior_question")
    return sorted(set(reasons)), binding_index


def _active_parallel_instrument_sets(
    db: Session,
    *,
    mandate_id: UUID,
    exclude_cycle_id: UUID,
) -> set[tuple[str, ...]]:
    candidates = db.scalars(
        select(AlphaDiscoveryCandidate)
        .join(
            AlphaDiscoveryCycle,
            AlphaDiscoveryCycle.id == AlphaDiscoveryCandidate.cycle_id,
        )
        .join(AlphaCampaign, AlphaCampaign.id == AlphaDiscoveryCycle.campaign_id)
        .where(
            AlphaDiscoveryCycle.mandate_id == mandate_id,
            AlphaDiscoveryCycle.id != exclude_cycle_id,
            AlphaCampaign.status.in_(_PARALLEL_SLOT_CAMPAIGN),
            AlphaDiscoveryCandidate.disposition == "accepted",
        )
    ).all()
    instrument_sets = set()
    for item in candidates:
        document = item.document if isinstance(item.document, dict) else {}
        data = document.get("data", {}) if isinstance(document, dict) else {}
        instruments = data.get("instruments") or [data.get("instrument")]
        normalized = tuple(
            sorted({str(value).upper() for value in instruments if value})
        )
        if normalized:
            instrument_sets.add(normalized)
    return instrument_sets


def _question_similarity(first: str, second: str) -> float:
    left = {word for word in first.replace("?", "").split() if len(word) > 2}
    right = {word for word in second.replace("?", "").split() if len(word) > 2}
    return len(left & right) / len(left | right) if left or right else 1.0


def _validate_support_gate_dependencies(candidate: dict) -> None:
    """Reject dangling support references before registering new candidate evidence."""
    specification = candidate.get("scientific_specification") or {}
    requirements = candidate.get("scientific_requirements") or {}
    available = requirements.get("minimum_event_support") or {}
    missing = sorted({entry["gate"] for entry in specification.get("quantile_support_plan", [])
                      if entry["gate"] not in available})
    if missing:
        raise ValueError(
            "quantile support gates must exactly reference minimum_event_support keys; "
            f"undefined gates: {missing}. Quantile variants belong in the quantile field, "
            "not an invented gate suffix. Preserve the declared support minima."
        )


def _apply_representation_plans(
    raw_candidates: list[dict], raw_plans: list[dict], context: dict | None = None
) -> tuple[list[dict], dict]:
    """Bind one independently selected, outcome-blind representation per candidate."""
    candidates = {
        item.get("candidate_key"): dict(item)
        for item in raw_candidates
        if isinstance(item, dict) and isinstance(item.get("candidate_key"), str)
    }
    if len(candidates) != len(raw_candidates):
        raise ValueError("candidate keys must be present and unique")
    plans: dict[str, AlphaRepresentationPlan] = {}
    for document in raw_plans:
        plan = AlphaRepresentationPlan.model_validate(document)
        if plan.candidate_key in plans:
            raise ValueError("representation plans must have unique candidate keys")
        plans[plan.candidate_key] = plan
    if set(plans) != set(candidates):
        raise ValueError(
            "representation plans must cover exactly the frozen candidates"
        )
    bound = []
    audit = {}
    for key, candidate in candidates.items():
        plan = plans[key]
        reasoning = discovery_reasoning.bind_reasoning(candidate, context)
        if reasoning is not None:
            candidate.pop("discovery_reasoning")
        membership_records = (
            (context or {}).get("lake_catalog", {}).get("membership_records", [])
        )
        if membership_records:
            for member in plan.basket_members:
                evidenced_groups = {
                    item.get("group")
                    for item in membership_records
                    if item.get("venue") == plan.venue
                    and item.get("instrument") == member.instrument
                    and item.get("available") is True
                }
                if not set(member.legacy_groups).issubset(evidenced_groups):
                    raise ValueError(
                        f"basket membership labels are not catalog-evidenced for "
                        f"{plan.venue}:{member.instrument}"
                    )
        candidate["data"] = {
            "venue": plan.venue,
            "instrument": plan.instrument,
            "instruments": plan.instruments,
            "timeframe": plan.source_timeframe,
            "research_timeframe": plan.research_timeframe,
            "resampling_policy": plan.resampling_policy,
            "required_fields": plan.required_fields,
            "minimum_history_observations": plan.minimum_history_observations,
            "liquidity_floor_usd": plan.liquidity_floor_usd,
        }
        representation_plan = {
            "schema_version": plan.schema_version,
            "candidate_key": plan.candidate_key,
            "instruments": plan.instruments,
            "basket_members": [
                item.model_dump(mode="json") for item in plan.basket_members
            ],
            "source_timeframe": plan.source_timeframe,
            "research_timeframe": plan.research_timeframe,
            "resampling_policy": plan.resampling_policy,
            "transformations": [
                item.model_dump(mode="json") for item in plan.transformations
            ],
            "transformation_rationale": plan.transformation_rationale,
            "rejected_alternatives": plan.rejected_alternatives,
            "selection_data_boundary": plan.selection_data_boundary,
            "outcome_data_consulted": plan.outcome_data_consulted,
        }
        candidate["representation_plan"] = representation_plan
        if plan.scientific_requirements is not None:
            candidate["scientific_requirements"] = plan.scientific_requirements.model_dump(mode="json")
        if plan.scientific_specification is not None:
            candidate["scientific_specification"] = plan.scientific_specification.model_dump(mode="json")
        from app.services.alpha_candidate_recovery import apply_recovered_methods

        recovery = (context or {}).get("founder_research_idea", {}).get("constraints", {}).get("retained_candidate_recovery")
        method_reuse = apply_recovered_methods(candidate, recovery)
        _validate_support_gate_dependencies(candidate)
        if not recovery and (context or {}).get("method_design_policy", {}).get("require_choice_classification"):
            from app.contracts.design_decisions import bind_decisions
            from app.contracts.scientific_definitions import definition_artifact
            allowed = {c["content_digest"] for c in (context or {}).get(
                "research_intelligence", {}).get("citations", [])}
            # Historical frozen requirements remain binding; classification cannot thaw them.
            retained = (recovery or {}).get("rejected_method_identity", (recovery or {}).get("method_identity"))
            candidate["scientific_design_evidence"] = {
                "scope": "initial_candidate_proposal_not_current_method_after_correction",
                **({"discovery_reasoning": reasoning} if reasoning else {}),
                "scientific_approval": False,
                "design_decision_record": bind_decisions(candidate, plan.design_decisions, allowed, retained),
                "definition_artifact": definition_artifact({
                    "scientific_requirements": candidate["scientific_requirements"],
                    "scientific_specification": candidate["scientific_specification"],
                }),
            }
        bound.append(candidate)
        audit[key] = {
            "data": candidate["data"],
            "representation_plan": candidate["representation_plan"],
            "outcome_data_consulted": False,
            **({"scientific_design_evidence": candidate["scientific_design_evidence"]}
               if "scientific_design_evidence" in candidate else {}),
            **({"method_reuse": method_reuse} if method_reuse else {}),
        }
    return bound, audit


def _candidate_enters_novelty_memory(item: AlphaDiscoveryCandidate) -> bool:
    # Duplicate-only rejections point back to an existing question. Treating
    # every paraphrase as a fresh exclusion makes the exclusion radius grow.
    if (item.disposition == "rejected" and item.reason_codes
            and set(item.reason_codes) <= {"duplicate_prior_question", "semantic_duplicate_prior_question"}):
        return False
    return not (
        item.disposition == "rejected"
        and "candidate_schema_invalid" in item.reason_codes
    )


def _normalize_candidate_input(
    raw_candidate: dict,
    cycle: AlphaDiscoveryCycle,
) -> tuple[dict, list[str]]:
    normalized = deepcopy(raw_candidate)
    changes: list[str] = []
    allowed_pairs = {
        (str(item["object_id"]), item["content_digest"])
        for item in method_evidence_context(cycle.context, getattr(cycle, "research_brief", None)).get("research_intelligence", {}).get("citations", [])
    }
    object_ids = normalized.get("evidence_object_ids")
    digests = normalized.get("evidence_digests")
    if isinstance(object_ids, list) and isinstance(digests, list):
        supplied = list(zip(object_ids, digests, strict=False))
        replayable = [pair for pair in supplied if pair in allowed_pairs]
        if replayable != supplied:
            normalized["evidence_object_ids"] = [item[0] for item in replayable]
            normalized["evidence_digests"] = [item[1] for item in replayable]
            changes.append("discarded_non_replayable_evidence_pairs")
    constraints = cycle.context.get("founder_research_idea", {}).get("constraints", {})
    minimum = int(constraints.get("minimum_history_days", 0)) * 1440
    data = normalized.get("data")
    if (
        minimum
        and isinstance(data, dict)
        and isinstance(data.get("minimum_history_observations"), int)
        and data["minimum_history_observations"] < minimum
    ):
        data["minimum_history_observations"] = minimum
        changes.append("raised_history_to_founder_minimum")
    return normalized, changes


def _materialize_candidates(
    db: Session,
    mandate: AlphaResearchMandate,
    cycle: AlphaDiscoveryCycle,
    raw: list[dict],
) -> list[AlphaDiscoveryCandidate]:
    prior_candidates = db.scalars(select(AlphaDiscoveryCandidate)).all()
    prior_questions = [
        item.question for item in db.scalars(select(AlphaCampaignAttempt)).all()
    ] + [
        item.question
        for item in prior_candidates
        if _candidate_enters_novelty_memory(item)
    ]
    records = []
    for raw_candidate in raw[: mandate.budget["maximum_candidates_per_cycle"]]:
        try:
            normalized_candidate, deterministic_normalizations = (
                _normalize_candidate_input(raw_candidate, cycle)
            )
            representation_plan = normalized_candidate.pop("representation_plan", None)
            scientific_requirements = normalized_candidate.pop("scientific_requirements", None)
            scientific_specification = normalized_candidate.pop("scientific_specification", None)
            scientific_design_evidence = normalized_candidate.pop("scientific_design_evidence", None)
            candidate = AlphaPredictiveCandidate.model_validate(normalized_candidate)
            assured_equations = []
            for equation in candidate.equations:
                if equation.verification == "source_replayed":
                    from app.services.scientific_assurance import assure_source_equation

                    receipt = assure_source_equation(
                        db,
                        source_object_id=equation.source_object_id,
                        source_content_digest=equation.source_content_digest,
                        expression=equation.expression,
                        purpose=f"ALPHA-004 candidate {candidate.candidate_key}",
                        requested_by="alpha-continuous-director",
                    )
                    if receipt:
                        equation = equation.model_copy(
                            update={
                                "verification": "deterministically_verified",
                                "verification_receipt_digest": receipt.record_digest,
                            }
                        )
                assured_equations.append(equation)
            candidate = candidate.model_copy(update={"equations": assured_equations})
            reasons, binding_index = _candidate_reasons(
                candidate, cycle, mandate, prior_questions, db
            )
            document = candidate.model_dump(mode="json") | {
                **({"scientific_design_evidence": scientific_design_evidence}
                   if scientific_design_evidence is not None else {}),
                "dataset_binding_index": binding_index,
                "deterministic_normalizations": deterministic_normalizations,
                "representation_plan": representation_plan,
                "reusable_strategy_capability": next(
                    (
                        item
                        for item in mandate.specification["strategy_catalog"][
                            "capabilities"
                        ]
                        if item["hypothesis_id"] == candidate.reusable_hypothesis_id
                    ),
                    None,
                ),
                "large_basket_governance": {
                    "required": len(candidate.data.instruments)
                    >= (mandate.specification.get("discovery_catalog") or {}).get(
                        "large_basket_threshold", 20
                    ),
                    "policy": (mandate.specification.get("discovery_catalog") or {}).get(
                        "large_basket_policy",
                        "point_in_time_overlap_liquidity_and_compute_admission",
                    ),
                    "selection_is_pre_outcome": True,
                    "content_admission_required_before_execution": True,
                },
            }
            if scientific_specification is not None:
                from app.schemas.alpha_discovery import AlphaScientificSpecification

                document["scientific_specification"] = AlphaScientificSpecification.model_validate(
                    scientific_specification
                ).model_dump(mode="json")
            if scientific_requirements is not None:
                from app.schemas.alpha_discovery import AlphaScientificRequirements

                proposal = AlphaScientificRequirements.model_validate(scientific_requirements).model_dump(mode="json")
                document["scientific_requirements"] = proposal
                document["scientific_requirements_basis_digest"] = digest_document({
                    "candidate": candidate.model_dump(mode="json"),
                    "representation_plan": representation_plan,
                    "scientific_requirements": proposal,
                    "scientific_specification": document.get("scientific_specification"),
                })
                # Byte admission is reusable; a new representation's eligible
                # research clock is not. Do not skip its native coverage producer.
                if not reasons:
                    reasons = ["data_admission_required"]
            recovery = cycle.context.get("founder_research_idea", {}).get("constraints", {}).get("retained_candidate_recovery")
            if recovery is not None and "retained_source_recovery_invalid" not in reasons:
                document["retained_candidate_recovery"] = deepcopy(recovery)
        except ValidationError as exc:
            candidate = None
            reasons = ["candidate_schema_invalid"]
            document = {
                "raw": raw_candidate,
                "validation_error": {
                    "type": type(exc).__name__,
                    "errors": exc.errors(include_url=False, include_input=False),
                },
            }
        key = (
            candidate.candidate_key if candidate else f"invalid-{len(records) + 1:03d}"
        )
        question = (
            candidate.question
            if candidate
            else str(raw_candidate.get("question", "invalid candidate"))[:2000]
        )
        disposition = (
            "accepted"
            if not reasons
            else "awaiting_data_admission"
            if reasons == ["data_admission_required"]
            else "rejected"
        )
        digest = digest_document(
            {
                "cycle_digest": cycle.cycle_digest,
                "candidate_key": key,
                "document": document,
                "disposition": disposition,
                "reason_codes": reasons,
            }
        )
        record = AlphaDiscoveryCandidate(
            cycle_id=cycle.id,
            candidate_key=key,
            question=question,
            document=document,
            disposition=disposition,
            reason_codes=reasons,
            candidate_digest=digest,
        )
        db.add(record)
        records.append(record)
    db.flush()
    if isinstance(db, Session):
        from app.services.research_evidence import publish_research_record

        for record in records:
            if record.disposition in {"accepted", "awaiting_data_admission", "rejected"} and "evidence_object_ids" in record.document:
                publish_research_record(db, record)
    for record in records:
        if record.disposition == "awaiting_data_admission":
            _ensure_data_admission_task(db, mandate, record)
    return records


def _ensure_data_admission_task(
    db: Session,
    mandate: AlphaResearchMandate,
    candidate: AlphaDiscoveryCandidate,
) -> AlphaCandidateDataAdmission:
    existing = db.scalar(
        select(AlphaCandidateDataAdmission).where(
            AlphaCandidateDataAdmission.candidate_id == candidate.id
        )
    )
    if existing is not None:
        return existing
    data = candidate.document["data"]
    catalog = admission_authority(db, mandate.specification, data)
    shared_fields = {field for field in data["required_fields"] if "__" not in field}
    assets = [
        {
            "venue": data["venue"],
            "instrument": instrument,
            "timeframe": data["timeframe"],
            "required_fields": sorted(
                shared_fields
                | {
                    field.removeprefix(f"{instrument}__")
                    for field in data["required_fields"]
                    if field.startswith(f"{instrument}__")
                }
            ),
        }
        for instrument in data["instruments"]
    ]
    task = build_task(
        TaskCreate(
            task_number=f"A7-DATA-{str(candidate.id)[:12]}",
            project="bulletproof_bt",
            task_type="alpha_data_admission",
            title=f"Admit selected panels: {', '.join(data['instruments'])}",
            objective=(
                "Content-hash and quality-check only the preregistered manifest-visible "
                "panels, retaining native no-authority admission receipts."
            ),
            priority=88,
            risk_level=0,
            created_by="alpha-continuous-director",
            input_contract={
                "repository": "bulletproof_bt",
                "workflow": "alpha-data-admission",
                "base_ref": mandate.specification["bulletproof_source_commit"],
                "candidate_id": str(candidate.id),
                "candidate_digest": candidate.candidate_digest,
                "catalog_receipt_id": catalog["producer_receipt_id"],
                "catalog_receipt_digest": catalog["receipt_digest"],
                "source_commit": mandate.specification["bulletproof_source_commit"],
                "data_root": "/home/omenka/Projects/bulletproof_bt/research_data",
                "backup_root": "/home/omenka/.local/share/invariance-swarm/alpha-data-backups",
                "assets": assets,
                "authority": "no_capital_data_admission",
                **({
                    "representation_plan": candidate.document["representation_plan"],
                    "coverage_window": coverage_window(mandate.specification),
                } if candidate.document.get("scientific_requirements") is not None else {}),
            },
            expected_outputs=[
                "content-bound ALPHA-001 receipts for each selected panel",
                "verified content-addressed recovery copies",
            ],
            acceptance_criteria=[
                "only preregistered manifest-visible panels are read",
                "DATA-002/003 quality checks and exact bytes are retained",
                "no code, shadow, order, capital or promotion authority exists",
            ],
            approval_policy={
                "kind": "canonical_research_mandate",
                "mandate_digest": mandate.mandate_digest,
                "catalog_receipt_digest": catalog["receipt_digest"],
                "risk": 0,
                "admission_basis": catalog["basis"],
                "approved_panels": catalog.get("panels", []),
            },
            approval_required=False,
            required_capabilities=[
                "alpha-data-admission",
                "market-data-read",
                "research-audit",
            ],
            allowed_machines=["vm1-developer"],
            max_attempts=3,
        )
    )
    persist_new_task(db, task)
    document = {
        "candidate_id": str(candidate.id),
        "candidate_digest": candidate.candidate_digest,
        "task_id": str(task.id),
        "catalog_receipt_id": catalog["producer_receipt_id"],
        "catalog_receipt_digest": catalog["receipt_digest"],
        "assets": assets,
        "authority": "no_capital_data_admission",
    }
    admission = AlphaCandidateDataAdmission(
        candidate_id=candidate.id,
        task_id=task.id,
        catalog_receipt_id=catalog["producer_receipt_id"],
        catalog_receipt_digest=catalog["receipt_digest"],
        assets=assets,
        status="queued",
        receipt_ids=[],
        dataset_bindings=[],
        failure={},
        record_digest=digest_document(document),
    )
    db.add(admission)
    db.flush()
    return admission


def _missing_admission_fields(
    receipts: list[dict], assets: list[dict]
) -> tuple[dict, list[str]] | None:
    receipts_by_identity = {
        (
            item.get("result", {}).get("venue"),
            item.get("result", {}).get("instrument"),
            item.get("result", {}).get("timeframe"),
        ): item
        for item in receipts
    }
    for asset in assets:
        identity = (asset["venue"], asset["instrument"], asset["timeframe"])
        result = receipts_by_identity[identity].get("result", {})
        missing = sorted(
            set(asset["required_fields"]) - set(result.get("output_columns", []))
        )
        if missing:
            return asset, missing
    return None


def _portfolio_and_campaign(
    db: Session,
    mandate: AlphaResearchMandate,
    cycle: AlphaDiscoveryCycle,
    accepted: list[AlphaDiscoveryCandidate],
    *, activate: bool = True,
) -> None:
    if not accepted:
        cycle.status = "rejected"
        cycle.phase = "complete"
        cycle.next_action = "schedule_next_discovery_cycle"
        cycle.completed_at = now()
        _event(
            db,
            mandate,
            "cycle_insufficient_candidates",
            {"accepted": len(accepted)},
            cycle,
        )
        return
    if mandate.specification.get('campaign_activation_policy') == 'explicit_founder':
        activate = False
    candidates = [
        DiscoveryAttentionCandidate(
            candidate_key=item.candidate_key,
            domain_key=item.document["domain_key"],
            cluster_key=item.document["cluster_key"],
            source_type="alpha_discovery_candidate",
            source_id=item.id,
            source_digest=item.candidate_digest,
            question=item.question,
            decision_relevance=item.document["expected_information_gain"],
            feasibility=item.document["feasibility"],
            attention_cost=1,
        )
        for item in accepted
    ]
    maximum = min(len(candidates), mandate.budget["maximum_candidates_per_cycle"])
    portfolio = register_portfolio(
        db,
        DiscoveryPortfolioCreate(
            portfolio_key=f"ALPHA004-{str(mandate.id)[:8]}-{cycle.ordinal:03d}",
            version="1.0.0",
            project="bulletproof-bt",
            objective=mandate.objective,
            source_epoch=now(),
            policy=DiscoveryAttentionPolicy(
                attention_budget=maximum,
                maximum_selected=maximum,
                minimum_distinct_domains=1,
                maximum_per_domain=maximum,
                maximum_per_cluster=maximum,
            ),
            candidates=candidates,
            created_by="alpha-continuous-director",
        ),
    )
    selected = db.scalars(
        select(DiscoveryPortfolioCandidate).where(
            DiscoveryPortfolioCandidate.portfolio_id == portfolio.id,
            DiscoveryPortfolioCandidate.selected.is_(True),
        )
    ).all()
    campaign_bindings = [
        {key: value for key, value in binding.items() if key in _BINDING_KEYS}
        for binding in mandate.specification["dataset_bindings"]
    ]
    selected_instruments: list[str] = []
    selected_venues: list[str] = []
    for item in accepted:
        admission = db.scalar(
            select(AlphaCandidateDataAdmission).where(
                AlphaCandidateDataAdmission.candidate_id == item.id,
                AlphaCandidateDataAdmission.status == "admitted",
            )
        )
        admitted = admission.dataset_bindings if admission is not None else []
        for binding in admitted:
            if binding not in campaign_bindings:
                campaign_bindings.append(binding)
        data = item.document.get("data", {})
        selected_venues.append(str(data.get("venue", "")))
        selected_instruments.extend(data.get("instruments", []))
    campaign = register_campaign(
        db,
        AlphaCampaignCreate(
            campaign_key=f"ALPHA004-{str(mandate.id)[:8]}-{cycle.ordinal:03d}",
            version="1.0.0",
            project="bulletproof-bt",
            objective=mandate.objective,
            discovery_portfolio_id=portfolio.id,
            dataset_bindings=campaign_bindings,
            bulletproof_source_commit=mandate.specification[
                "bulletproof_source_commit"
            ],
            allowed_venues=sorted(
                set(
                    filter(
                        None,
                        [*mandate.specification["allowed_venues"], *selected_venues],
                    )
                )
            ),
            allowed_instruments=sorted(
                {*mandate.specification["allowed_instruments"], *selected_instruments}
            ),
            budget=AlphaCampaignBudget(
                max_hypotheses=len(selected),
                max_total_trials=min(
                    mandate.budget["maximum_total_trials"] - mandate.trial_count,
                    len(selected) * mandate.budget["maximum_variants_per_hypothesis"],
                ),
                max_variants_per_hypothesis=mandate.budget[
                    "maximum_variants_per_hypothesis"
                ],
                max_duration_seconds=min(
                    604800,
                    max(3600, int((mandate.valid_until - now()).total_seconds())),
                ),
                max_consecutive_failures=mandate.budget["maximum_consecutive_failures"],
            ),
            execution_protocol="alpha004-delegated-v1",
            execution_window_start=mandate.specification["execution_window_start"],
            execution_window_end=mandate.specification["execution_window_end"],
            research_mandate_id=mandate.id,
            research_mandate_digest=mandate.mandate_digest,
            created_by="alpha-continuous-director",
        ),
    )
    if activate:
        activate_campaign(
            db,
            campaign,
            AlphaCampaignActivation(
                expected_campaign_digest=campaign.campaign_digest,
                actor="alpha-continuous-director",
                reason="Activated within the exact founder-approved canonical no-capital mandate.",
            ),
        )
    cycle.discovery_portfolio_id = portfolio.id
    cycle.campaign_id = campaign.id
    cycle.phase = "campaign"
    cycle.next_action = "await_bounded_bulletproof_results" if activate else "founder_campaign_activation"
    _event(
        db,
        mandate,
        "campaign_replenished" if activate else "campaign_prepared_awaiting_activation",
        {
            "portfolio_id": str(portfolio.id),
            "campaign_id": str(campaign.id),
            "campaign_digest": campaign.campaign_digest,
        },
        cycle,
    )


def recover_discovery_grounding(db: Session, mandate, payload):
    moment = now()
    if mandate.status != "active" or not (
        mandate.valid_from <= moment < mandate.valid_until
    ):
        raise HTTPException(409, "Grounding recovery requires an active mandate.")
    if mandate.mandate_digest != payload.expected_mandate_digest:
        raise HTTPException(409, "Mandate digest changed before grounding recovery.")
    cycle = db.scalar(
        select(AlphaDiscoveryCycle)
        .where(AlphaDiscoveryCycle.mandate_id == mandate.id)
        .order_by(AlphaDiscoveryCycle.ordinal.desc())
        .limit(1)
    )
    if cycle is None or cycle.id != payload.expected_cycle_id:
        raise HTTPException(409, "Discovery cycle changed before grounding recovery.")
    if (
        cycle.status not in {"completed", "rejected", "needs_attention"}
        or cycle.campaign_id
    ):
        raise HTTPException(
            409, "Only a terminal ungrounded discovery cycle can be recovered."
        )
    if cycle.context.get("research_intelligence", {}).get("citations"):
        raise HTTPException(409, "Grounded discovery cannot use grounding recovery.")
    for task_id in (
        cycle.intelligence_task_id,
        cycle.hypothesis_task_id,
        cycle.representation_task_id,
    ):
        if task_id:
            task = db.get(Task, task_id)
            if task is None or task.status not in {"succeeded", "failed", "cancelled"}:
                raise HTTPException(409, "Discovery stage is still active.")
    if db.scalar(
        select(AlphaFounderResearchIdea).where(
            AlphaFounderResearchIdea.cycle_id == cycle.id
        )
    ):
        raise HTTPException(
            409, "Founder ideas require explicit new intake, not automatic recovery."
        )
    for consumed, limit in (
        (mandate.cycle_count, "maximum_cycles"),
        (mandate.hypothesis_count, "maximum_hypotheses"),
        (mandate.trial_count, "maximum_total_trials"),
    ):
        if consumed >= mandate.budget[limit]:
            raise HTTPException(409, "Mandate research budget is exhausted.")
    context = _bounded_context(db, mandate)
    if not context.get("research_intelligence", {}).get("citations"):
        raise HTTPException(409, "Grounding recovery still has no current citations.")
    recovered = _new_cycle(db, mandate, prepared_context=context)
    _event(
        db,
        mandate,
        "ungrounded_discovery_recovered_by_operator",
        {
            "actor": payload.actor,
            "reason": payload.reason,
            "previous_cycle_id": str(cycle.id),
            "previous_cycle_digest": cycle.cycle_digest,
            "new_cycle_id": str(recovered.id),
            "new_cycle_digest": recovered.cycle_digest,
            "automatic_cadence_unchanged": True,
        },
        recovered,
    )
    return recovered


def _recover_resumed_stage(db: Session, mandate, cycle) -> bool:
    if cycle.status != "needs_attention" or cycle.campaign_id:
        return False
    stage = {
        "intelligence_synthesis": "intelligence",
        "hypothesis_generation": "hypothesis",
        "representation_selection": "representation",
    }.get(cycle.phase)
    if stage is None:
        return False
    task = db.get(Task, getattr(cycle, f"{stage}_task_id"))
    if task is None or task.status not in {"queued", "leased", "running", "succeeded"}:
        return False
    contract = task.input_contract or {}
    if any(
        contract.get(key) != value
        for key, value in {
            "cycle_id": str(cycle.id),
            "mandate_id": str(mandate.id),
            "mandate_digest": mandate.mandate_digest,
            "stage": stage,
        }.items()
    ):
        return False
    failed = db.scalar(
        select(AlphaDiscoveryEvent)
        .where(
            AlphaDiscoveryEvent.cycle_id == cycle.id,
            AlphaDiscoveryEvent.event_type == f"{stage}_stage_failed",
        )
        .order_by(AlphaDiscoveryEvent.sequence.desc())
        .limit(1)
    )
    resumed = db.scalar(
        select(TaskEvent)
        .where(TaskEvent.task_id == task.id, TaskEvent.event_type == "task_resumed")
        .order_by(TaskEvent.id.desc())
        .limit(1)
    )
    if failed is None or resumed is None or resumed.created_at <= failed.created_at:
        return False
    cycle.status = "running"
    cycle.completed_at = None
    cycle.next_action = "await_recovered_discovery_stage"
    _event(
        db,
        mandate,
        "discovery_stage_resumed_by_operator",
        {
            "task_id": str(task.id),
            "task_resume_event_id": resumed.id,
            "requested_by": (resumed.payload or {}).get("requested_by"),
        },
        cycle,
    )
    return True


def _mark_admission_failed(candidate):
    if candidate.disposition == "awaiting_data_admission":
        candidate.disposition = "admission_failed"
        candidate.reason_codes = [
            *(r for r in candidate.reason_codes if r != "data_admission_required"),
            "selected_panel_admission_failed",
        ]


def _reconcile_data_admissions(
    db: Session,
    mandate: AlphaResearchMandate,
    cycle: AlphaDiscoveryCycle,
    *, activate_campaign_after_admission: bool = True,
) -> bool:
    if cycle.status != "awaiting_data_admission":
        return False
    candidates = db.scalars(
        select(AlphaDiscoveryCandidate).where(
            AlphaDiscoveryCandidate.cycle_id == cycle.id
        )
    ).all()
    pending = [
        item for item in candidates if item.disposition == "awaiting_data_admission"
    ]
    if not pending:
        cycle.status = "running"
        _portfolio_and_campaign(
            db,
            mandate,
            cycle,
            [item for item in candidates if item.disposition == "accepted"],
            activate=activate_campaign_after_admission,
        )
        return True
    active = False
    for candidate in pending:
        admission = db.scalar(
            select(AlphaCandidateDataAdmission).where(
                AlphaCandidateDataAdmission.candidate_id == candidate.id
            )
        )
        if admission is None:
            raise HTTPException(409, "Candidate admission ledger is missing.")
        if admission.status == "failed":
            _mark_admission_failed(candidate)
            continue
        if admission.status == "admitted":
            continue
        task = db.get(Task, admission.task_id)
        if task is None:
            raise HTTPException(409, "Candidate admission task is missing.")
        if task.status in {"queued", "leased", "running", "pending_approval"}:
            admission.status = task.status
            active = True
            continue
        if task.status != "succeeded":
            admission.status = "failed"
            admission.failure = task.failure or {"category": "admission_task_failed"}
            admission.completed_at = now()
            _mark_admission_failed(candidate)
            _event(db, mandate, "candidate_data_admission_failed", {
                "candidate_id": str(candidate.id), "task_id": str(task.id),
                "scientific_rejection": False, "execution_authority": False,
            }, cycle)
            continue
        document = task.result.get("summary", {}).get("alpha_data_admission", {})
        catalog = admission_authority(db, mandate.specification, candidate.document["data"])
        if (
            document.get("schema_version")
            != "alpha007-selected-panel-admission-batch-v1.0.0"
            or document.get("candidate_id") != str(candidate.id)
            or document.get("candidate_digest") != candidate.candidate_digest
            or document.get("catalog_receipt_digest") != catalog.get("receipt_digest")
            or document.get("capital_or_order_authority") is not False
        ):
            raise HTTPException(409, "Selected-panel admission result changed scope.")
        receipts = document.get("receipts")
        if not isinstance(receipts, list) or len(receipts) != len(admission.assets):
            raise HTTPException(409, "Selected-panel admission receipt count changed.")
        expected = {
            (item["venue"], item["instrument"], item["timeframe"])
            for item in admission.assets
        }
        observed = {
            (
                item.get("result", {}).get("venue"),
                item.get("result", {}).get("instrument"),
                item.get("result", {}).get("timeframe"),
            )
            for item in receipts
        }
        if observed != expected:
            raise HTTPException(409, "Selected-panel admission assets changed.")
        require_approved_panel_bytes(catalog, receipts)
        missing_contract = _missing_admission_fields(receipts, admission.assets)
        if missing_contract is not None:
            asset, missing = missing_contract
            admission.status = "failed"
            admission.failure = {
                "category": "required_fields_missing",
                "asset": {
                    "venue": asset["venue"],
                    "instrument": asset["instrument"],
                    "timeframe": asset["timeframe"],
                },
                "missing_fields": missing,
            }
            admission.completed_at = now()
            candidate.disposition = "rejected"
            candidate.reason_codes = [
                *candidate.reason_codes,
                "selected_panel_required_fields_missing",
            ]
            continue
        bindings = [
            register_selected_panel_receipt(
                db,
                receipt_document=receipt,
                registered_at=task.completed_at or now(),
            ).model_dump(mode="json")
            for receipt in receipts
        ]
        admission.status = "admitted"
        admission.receipt_ids = [item["producer_receipt_id"] for item in bindings]
        admission.dataset_bindings = bindings
        admission.completed_at = now()
        candidate.disposition = "accepted"
        candidate.reason_codes = [
            *candidate.reason_codes,
            "selected_panel_data_admitted",
        ]
        _event(
            db,
            mandate,
            "candidate_data_admitted",
            {
                "candidate_id": str(candidate.id),
                "task_id": str(task.id),
                "dataset_bindings": bindings,
                "execution_authority": False,
            },
            cycle,
        )
    if active:
        cycle.next_action = "await_selected_panel_admission"
        return True
    cycle.status = "running"
    admitted_candidate_ids = set(
        db.scalars(
            select(AlphaCandidateDataAdmission.candidate_id).where(
                AlphaCandidateDataAdmission.candidate_id.in_(
                    [item.id for item in candidates]
                ),
                AlphaCandidateDataAdmission.status == "admitted",
            )
        ).all()
    )
    accepted = [
        item
        for item in candidates
        if item.disposition == "accepted" or item.id in admitted_candidate_ids
    ]
    cycle.metrics = {
        **cycle.metrics,
        "accepted": len(accepted),
        "awaiting_data_admission": 0,
        "rejected": len(candidates) - len(accepted) + cycle.metrics.get("reasoning_rejected", 0),
    }
    _portfolio_and_campaign(db, mandate, cycle, accepted, activate=activate_campaign_after_admission)
    return True


def prepare_discovery_campaign(
    db: Session,
    mandate: AlphaResearchMandate,
    payload: AlphaDiscoveryCampaignPreparation,
) -> AlphaDiscoveryCycle:
    """Retain admission and register a proposal; never activate or dispatch it."""
    if mandate.mandate_digest != payload.expected_mandate_digest:
        raise HTTPException(409, "Mandate digest changed before campaign preparation.")
    if mandate.status != "active" or not mandate.valid_from <= now() < mandate.valid_until:
        raise HTTPException(409, "Campaign preparation requires current mandate authority.")
    cycle = db.scalar(select(AlphaDiscoveryCycle).where(
        AlphaDiscoveryCycle.id == payload.expected_cycle_id,
        AlphaDiscoveryCycle.mandate_id == mandate.id,
    ).with_for_update())
    if cycle is None:
        raise HTTPException(409, "Discovery cycle does not belong to this mandate.")
    if cycle.campaign_id is not None:
        return cycle
    if cycle.status != "awaiting_data_admission":
        raise HTTPException(409, "Campaign preparation requires retained discovery and admission tasks.")
    _reconcile_data_admissions(db, mandate, cycle, activate_campaign_after_admission=False)
    _event(db, mandate, "campaign_preparation_requested", {
        "actor": payload.actor, "reason": payload.reason,
        "campaign_id": str(cycle.campaign_id) if cycle.campaign_id else None,
        "execution_authority": False,
    }, cycle)
    return cycle


def _duplicate_only_cycle(cycle: AlphaDiscoveryCycle) -> bool:
    metrics_value = getattr(cycle, "metrics", None)
    metrics = metrics_value if isinstance(metrics_value, dict) else {}
    generated = metrics.get("generated", 0)
    duplicated = metrics.get("duplicated", 0)
    return (
        cycle.status == "rejected"
        and cycle.campaign_id is None
        and isinstance(generated, int)
        and not isinstance(generated, bool)
        and generated > 0
        and duplicated == generated
        and metrics.get("accepted", 0) == 0
        and metrics.get("awaiting_data_admission", 0) == 0
    )


def _question_pipeline_state(
    db: Session, mandate: AlphaResearchMandate
) -> tuple[int, int]:
    cycles = db.scalars(
        select(AlphaDiscoveryCycle).where(AlphaDiscoveryCycle.mandate_id == mandate.id)
    ).all()
    active_cycle_ids = []
    for cycle in cycles:
        if cycle.campaign_id is None:
            continue
        campaign = db.get(AlphaCampaign, cycle.campaign_id)
        if campaign is not None and campaign.status in _PARALLEL_SLOT_CAMPAIGN:
            active_cycle_ids.append(cycle.id)
    if not active_cycle_ids:
        return 0, 0
    depth = (
        db.scalar(
            select(func.count())
            .select_from(AlphaDiscoveryCandidate)
            .where(
                AlphaDiscoveryCandidate.cycle_id.in_(active_cycle_ids),
                AlphaDiscoveryCandidate.disposition.in_(
                    ["accepted", "awaiting_data_admission"]
                ),
            )
        )
        or 0
    )
    return int(depth), len(active_cycle_ids)


def _mandate_budget_exhausted(mandate: AlphaResearchMandate) -> bool:
    return (
        mandate.cycle_count >= mandate.budget["maximum_cycles"]
        or mandate.hypothesis_count >= mandate.budget["maximum_hypotheses"]
        or mandate.trial_count >= mandate.budget["maximum_total_trials"]
    )


def _unfinished_mandate_campaigns(db: Session, mandate: AlphaResearchMandate) -> list:
    return list(db.scalars(
        select(AlphaCampaign.id)
        .join(AlphaDiscoveryCycle, AlphaDiscoveryCycle.campaign_id == AlphaCampaign.id)
        .where(
            AlphaDiscoveryCycle.mandate_id == mandate.id,
            AlphaCampaign.status.in_({"running", "needs_attention"}),
        )
    ).all())


def _unfinished_discovery_stages(db: Session, mandate: AlphaResearchMandate) -> list:
    return list(db.scalars(select(AlphaDiscoveryCycle.id).where(
        AlphaDiscoveryCycle.mandate_id == mandate.id,
        AlphaDiscoveryCycle.campaign_id.is_(None),
        AlphaDiscoveryCycle.status.in_({"running", "needs_attention"}),
        AlphaDiscoveryCycle.phase.in_({"intelligence_synthesis", "hypothesis_generation", "representation_selection"}),
    )).all())


def _recover_premature_cycle_completion(db, mandate, moment):
    """Repair a scheduler projection, never renew or enlarge founder authority."""
    if (
        mandate.status != "completed" or not mandate.approved_at
        or not mandate.valid_from <= moment < mandate.valid_until
        or mandate.cycle_count < mandate.budget["maximum_cycles"]
        or mandate.hypothesis_count >= mandate.budget["maximum_hypotheses"]
        or mandate.trial_count >= mandate.budget["maximum_total_trials"]
    ):
        return
    # Reporting assistance is not a lifecycle transition.
    last = db.scalar(select(AlphaDiscoveryEvent).where(
        AlphaDiscoveryEvent.mandate_id == mandate.id,
        AlphaDiscoveryEvent.event_type != ASSISTED,
    ).order_by(AlphaDiscoveryEvent.sequence.desc()).limit(1))
    if last is None or last.event_type != "mandate_budget_exhausted":
        return
    newer = db.scalars(select(AlphaResearchMandate).where(
        AlphaResearchMandate.id != mandate.id,
        AlphaResearchMandate.approved_at > mandate.approved_at,
    )).all()
    if _is_canonical_mandate(mandate) and any(_is_canonical_mandate(item) for item in newer):
        return
    unfinished = _unfinished_mandate_campaigns(db, mandate)
    stages = _unfinished_discovery_stages(db, mandate)
    if not unfinished and not stages:
        return
    mandate.status = "active"
    _event(db, mandate, "premature_cycle_completion_reconciled", {
        "prior_event_digest": last.event_digest,
        "campaign_ids": sorted(str(item) for item in unfinished),
        "discovery_cycle_ids": sorted(str(item) for item in stages),
        "budget_changed": False, "approval_changed": False,
        "new_discovery_cycles_allowed": False,
    })


def _reconcile_campaign_cycle(
    db: Session,
    mandate: AlphaResearchMandate,
    cycle: AlphaDiscoveryCycle,
    moment: datetime,
) -> None:
    campaign = db.get(AlphaCampaign, cycle.campaign_id)
    if campaign is None:
        return
    cycle.heartbeat_at = moment
    if campaign.status == "shadow_candidate":
        if cycle.status != "shadow_candidate":
            cycle.status = "shadow_candidate"
            cycle.phase = "complete"
            cycle.next_action = "founder_shadow_review"
            cycle.completed_at = moment
            mandate.status = "paused_for_shadow_review"
            mandate.hypothesis_count += campaign.hypothesis_count
            mandate.trial_count += campaign.trial_count
            _event(
                db,
                mandate,
                "shadow_candidate_reached",
                {
                    "campaign_id": str(campaign.id),
                    "hypotheses": campaign.hypothesis_count,
                    "trials": campaign.trial_count,
                },
                cycle,
            )
    elif campaign.status == "completed_no_candidate":
        if cycle.status != "completed":
            cycle.status = "completed"
            cycle.phase = "complete"
            cycle.next_action = "schedule_next_discovery_cycle"
            cycle.completed_at = moment
            mandate.hypothesis_count += campaign.hypothesis_count
            mandate.trial_count += campaign.trial_count
            _event(
                db,
                mandate,
                "campaign_completed_without_candidate",
                {
                    "campaign_id": str(campaign.id),
                    "hypotheses": campaign.hypothesis_count,
                    "trials": campaign.trial_count,
                },
                cycle,
            )
    elif campaign.status == "cancelled":
        if cycle.status != "rejected":
            cycle.status = "rejected"
            cycle.phase = "complete"
            cycle.next_action = "schedule_next_discovery_cycle"
            cycle.completed_at = moment
            mandate.hypothesis_count += campaign.hypothesis_count
            mandate.trial_count += campaign.trial_count
            _event(
                db,
                mandate,
                "campaign_cancelled_without_candidate",
                {
                    "campaign_id": str(campaign.id),
                    "terminal_reason": campaign.terminal_reason,
                    "hypotheses": campaign.hypothesis_count,
                    "trials": campaign.trial_count,
                },
                cycle,
            )
    elif campaign.status == "needs_attention":
        cycle.status = "needs_attention"
        cycle.phase = "campaign"
        cycle.next_action = campaign.next_action
    elif cycle.status == "needs_attention":
        cycle.status = "running"
        cycle.phase = "campaign"
        cycle.next_action = "await_bounded_bulletproof_results"


def _reconcile_campaign_cycles(
    db: Session, mandate: AlphaResearchMandate, moment: datetime
) -> set[UUID]:
    cycles = db.scalars(
        select(AlphaDiscoveryCycle)
        .where(
            AlphaDiscoveryCycle.mandate_id == mandate.id,
            AlphaDiscoveryCycle.campaign_id.is_not(None),
        )
        .order_by(AlphaDiscoveryCycle.ordinal)
    ).all()
    reconciled = set()
    for cycle in cycles:
        _reconcile_campaign_cycle(db, mandate, cycle, moment)
        reconciled.add(cycle.id)
    return reconciled


def _discovery_creation_paused(db: Session) -> bool:
    scopes = db.scalars(select(ControlScope).where(ControlScope.is_paused.is_(True))).all()
    return any(
        scope.is_paused is True and (scope.scope_type, scope.scope_key) in {
            ("global", "all"), ("workflow", "autonomous-research")
        }
        for scope in scopes
    )


def _recover_reading_checkpoint(db, mandate, cycle):
    """Resume only a verified formatting rejection. Normal advance rechecks all evidence."""
    from app.contracts.discovery_delivery import reading_repairs

    if cycle.phase != "intelligence_synthesis" or cycle.campaign_id or cycle.hypothesis_task_id:
        return False
    task = db.get(Task, cycle.intelligence_task_id)
    if task is None or task.status != "succeeded":
        return False
    contract = task.input_contract or {}
    if (contract.get("stage") != "intelligence"
            or contract.get("cycle_id") != str(cycle.id)
            or contract.get("mandate_id") != str(mandate.id)
            or contract.get("mandate_digest") != mandate.mandate_digest):
        return False
    try:
        context = contract["context"]
        brief = task.result["summary"]["alpha_discovery_output"]["research_brief"]
        repairs = reading_repairs(context["investigation_round"], context["research_intelligence"], brief)
    except (KeyError, ValueError, TypeError, AttributeError):
        return False
    if not repairs or _discovery_creation_paused(db):
        return False
    last = db.scalar(select(AlphaDiscoveryEvent).where(
        AlphaDiscoveryEvent.mandate_id == mandate.id,
        AlphaDiscoveryEvent.cycle_id == cycle.id,
        AlphaDiscoveryEvent.event_type.in_(("discovery_evidence_access_blocked",
                                            "discovery_reading_checkpoint_recovered")),
    ).order_by(AlphaDiscoveryEvent.sequence.desc()).limit(1))
    if (not last or last.event_type != "discovery_evidence_access_blocked"
            or last.payload.get("task_id") != str(task.id)
            or last.payload.get("reason") != "unverified_reading_sample"
            or last.payload.get("search_dispatched") is not False):
        return False
    _event(db, mandate, "discovery_reading_checkpoint_recovered", {
        "task_id": str(task.id), "rejection_digest": last.event_digest,
        "repairs": repairs, "scientific_assessment": False, "model_calls": 0,
    }, cycle)
    cycle.status = "running"
    cycle.next_action = "await_research_intelligence_director"
    return True


def reconcile_mandate(db: Session, mandate: AlphaResearchMandate) -> None:
    moment = now()
    mandate.heartbeat_at = moment
    _recover_premature_cycle_completion(db, mandate, moment)
    if mandate.status != "active":
        return
    if moment >= mandate.valid_until:
        mandate.status = "expired"
        _event(db, mandate, "mandate_expired", {"expired_at": moment.isoformat()})
        return
    reconciled_cycles = _reconcile_campaign_cycles(db, mandate, moment)
    if mandate.status != "active":
        return
    if getattr(mandate, 'specification', {}).get('discovery_enabled', True) is not True:
        if (mandate.specification.get('campaign_activation_policy') == 'explicit_founder'
                and not _discovery_creation_paused(db)):
            from app.services.alpha_accepted_successor import reconcile_successor
            reconcile_successor(db, mandate)
        return
    cycle = db.scalar(
        select(AlphaDiscoveryCycle)
        .where(AlphaDiscoveryCycle.mandate_id == mandate.id)
        .order_by(AlphaDiscoveryCycle.ordinal.desc())
        .limit(1)
    )
    if cycle is None:
        if not _discovery_creation_paused(db):
            _new_cycle(db, mandate, _next_founder_idea(db, mandate))
        return
    _retire_superseded_discovery_stalls(db, mandate, cycle, moment)
    if cycle.campaign_id is not None and cycle.id not in reconciled_cycles:
        _reconcile_campaign_cycle(db, mandate, cycle, moment)
        if mandate.status != "active":
            return
    cycle.heartbeat_at = moment
    if cycle.status == "needs_attention" and cycle.next_action == "repair_discovery_evidence_access":
        if not _recover_reading_checkpoint(db, mandate, cycle):
            return
    pipeline_depth, active_campaigns = _question_pipeline_state(db, mandate)
    if cycle.campaign_id and cycle.status not in _TERMINAL_CYCLE:
        if _mandate_budget_exhausted(mandate) or _discovery_creation_paused(db):
            return
        low_watermark = mandate.budget.get("question_queue_low_watermark", 2)
        maximum_parallel = mandate.budget.get("maximum_parallel_campaigns", 1)
        if pipeline_depth < low_watermark and active_campaigns < maximum_parallel:
            _event(
                db,
                mandate,
                "question_queue_low_watermark_replenished",
                {
                    "pipeline_depth": pipeline_depth,
                    "low_watermark": low_watermark,
                    "active_campaigns": active_campaigns,
                    "maximum_parallel_campaigns": maximum_parallel,
                    "cadence_bypassed": True,
                },
                cycle,
            )
            _new_cycle(db, mandate, _next_founder_idea(db, mandate))
        return
    if _reconcile_data_admissions(db, mandate, cycle):
        return
    _recover_resumed_stage(db, mandate, cycle)
    if cycle.status in _TERMINAL_CYCLE:
        founder_idea = db.scalar(
            select(AlphaFounderResearchIdea).where(
                AlphaFounderResearchIdea.cycle_id == cycle.id
            )
        )
        if founder_idea and founder_idea.status == "processing":
            founder_idea.status = (
                "completed" if cycle.status == "completed" else cycle.status
            )
        elapsed = (moment - (cycle.completed_at or cycle.created_at)).total_seconds()
        if _mandate_budget_exhausted(mandate):
            from app.services.alpha_disposition import retain_disposition
            retain_disposition(db, mandate, "mandate_budget_exhausted", {
                "mandate_id": str(mandate.id), "cycles": mandate.cycle_count,
                "hypotheses": mandate.hypothesis_count, "trials": mandate.trial_count})
            # Discovery exhaustion does not revoke already commissioned work.
            # Keep reconciling it, but do not create another discovery cycle.
            if _unfinished_mandate_campaigns(db, mandate):
                return
            if (mandate.hypothesis_count < mandate.budget["maximum_hypotheses"]
                    and mandate.trial_count < mandate.budget["maximum_total_trials"]
                    and _unfinished_discovery_stages(db, mandate)):
                return
            mandate.status = "completed"
            _event(
                db,
                mandate,
                "mandate_budget_exhausted",
                {
                    "cycles": mandate.cycle_count,
                    "hypotheses": mandate.hypothesis_count,
                    "trials": mandate.trial_count,
                },
            )
        elif _discovery_creation_paused(db):
            return
        elif (queued := _next_founder_idea(db, mandate)) is not None:
            _new_cycle(db, mandate, queued)
        elif _duplicate_only_cycle(cycle):
            _event(
                db,
                mandate,
                "duplicate_only_cycle_replenished",
                {
                    "previous_cycle_id": str(cycle.id),
                    "generated": cycle.metrics.get("generated", 0),
                    "duplicated": cycle.metrics.get("duplicated", 0),
                    "cadence_bypassed": True,
                },
                cycle,
            )
            _new_cycle(db, mandate)
        elif signal_candidate := _new_signal_candidate(db, cycle):
            _event(
                db,
                mandate,
                "signal_candidate_replenished",
                {
                    "previous_cycle_id": str(cycle.id),
                    "signal_candidate": signal_candidate,
                    "cadence_bypassed": True,
                    "authority": "question_seed_only",
                },
                cycle,
            )
            _new_cycle(db, mandate)
        elif pipeline_depth < mandate.budget.get(
            "question_queue_low_watermark", 2
        ) and active_campaigns < mandate.budget.get("maximum_parallel_campaigns", 1):
            _event(
                db,
                mandate,
                "question_queue_low_watermark_replenished",
                {
                    "pipeline_depth": pipeline_depth,
                    "low_watermark": mandate.budget.get(
                        "question_queue_low_watermark", 2
                    ),
                    "active_campaigns": active_campaigns,
                    "maximum_parallel_campaigns": mandate.budget.get(
                        "maximum_parallel_campaigns", 1
                    ),
                    "cadence_bypassed": True,
                },
                cycle,
            )
            _new_cycle(db, mandate)
        elif elapsed >= mandate.budget["cadence_seconds"] and active_campaigns == 0:
            _new_cycle(db, mandate)
        return
    if cycle.context.get("reviewed_observations"):
        from app.services.statistical_memory import current
        if not current(db, cycle.context, moment):
            cycle.status = "needs_attention"
            cycle.next_action = "revalidate_statistical_observations"
            return
    intelligence = db.get(Task, cycle.intelligence_task_id)
    if intelligence is None or intelligence.status not in {
        "succeeded",
        "failed",
        "cancelled",
    }:
        return
    if intelligence.status != "succeeded":
        _event(
            db,
            mandate,
            "intelligence_stage_failed",
            {"task_id": str(intelligence.id)},
            cycle,
        )
        if _automatically_retry_failed_discovery_stage(
            db, mandate, cycle, intelligence, "intelligence"
        ):
            return
        cycle.status = "needs_attention"
        cycle.next_action = "repair_research_intelligence_worker"
        return
    output = intelligence.result.get("summary", {}).get("alpha_discovery_output", {})
    brief = output.get("research_brief")
    if not isinstance(brief, dict):
        cycle.status = "needs_attention"
        cycle.next_action = "review_invalid_intelligence_output"
        return
    brief = {k: v for k, v in brief.items() if k not in {"method_evidence_handoff", "investigation_handoff"}}
    try:
        validate_recall(cycle.context, brief)
    except ValueError:
        cycle.status = "needs_attention"
        cycle.next_action = "review_invalid_prior_result_assessment"
        return
    if cycle.context.get("investigation_round"):
        if cycle.context.get("external_session"):
            from app.services.external_research import external_context
            try:
                external_context(db, mandate, cycle.context, moment)
            except HTTPException:
                cycle.status = "needs_attention"
                cycle.next_action = "revalidate_external_nomination"
                _event(db, mandate, "external_nomination_unavailable", {"cycle_id": str(cycle.id)}, cycle)
                return
        if cycle.hypothesis_task_id is not None:
            brief = cycle.research_brief
        else:
            try:
                contract = intelligence.input_contract
                if (contract["cycle_id"] != str(cycle.id)
                        or contract["mandate_digest"] != mandate.mandate_digest
                        or contract["stage"] != "intelligence"):
                    raise ValueError("wrong investigation task")
                following, receipt = investigation.advance(
                    cycle.context, contract["context"], brief,
                    lambda request: hybrid_search(db, request, investigation.DISCOVERY_ACCESS,
                        activity_task_id=intelligence.id), _navigation_excerpt, intelligence.id)
            except investigation.EvidenceUnavailable as exc:
                cycle.status = "needs_attention"
                cycle.next_action = "repair_discovery_evidence_access"
                _event(db, mandate, "discovery_evidence_access_blocked", {
                    "task_id": str(intelligence.id), "reason": str(exc),
                    "step": contract["context"]["investigation_round"]["step"],
                    "scientific_assessment": False, "search_dispatched": False}, cycle)
                return
            except (ValueError, HTTPException, KeyError, TypeError) as exc:
                cycle.status = "needs_attention"
                cycle.next_action = "resolve_discovery_investigation"
                _event(db, mandate, "discovery_investigation_deferred", {
                    "task_id": str(intelligence.id), "error_type": type(exc).__name__,
                    "step": intelligence.input_contract.get("context", {}).get("investigation_round", {}).get("step"),
                }, cycle)
                return
            if following is not None:
                state = following["investigation_round"]
                task = _task(db, mandate, cycle, "intelligence", following,
                    task_number=f"A4-{str(mandate.id)[:8]}-{cycle.ordinal:03d}-I{len(state['queries'])+1}")
                cycle.intelligence_task_id = task.id
                cycle.next_action = "await_investigation_" + state["step"]
                _event(db, mandate, "discovery_investigation_advanced", {
                    "checkpoint_digest": digest_document(following),
                    "search_count": len(state["queries"]),
                    "session_key": following.get("external_session", {}).get("session_key"),
                    "previous_task": str(intelligence.id), "task_id": str(task.id),
                    "previous_attempt": getattr(intelligence, "attempt_count", None),
                    "step": state["step"], "window_count": len(state["windows"])}, cycle)
                return
            brief = {**brief, "investigation_handoff": receipt}
            cycle.research_brief = brief
            _event(db, mandate, "discovery_investigation_assessed", {
                "receipt_digest": receipt["receipt_digest"], "status": receipt["summary"]["status"],
                "research_track": receipt["summary"].get("research_track"),
                "disposition": receipt["summary"].get("disposition", {}).get("action"),
                "task_id": str(intelligence.id)}, cycle)
            if receipt["summary"]["status"] == "insufficient":
                _portfolio_and_campaign(db, mandate, cycle, [])
                return
    saved = (getattr(cycle, "research_brief", None) or {}).get("method_evidence_handoff")
    if saved:
        brief = {**brief, "method_evidence_handoff": saved}
    elif brief.get("method_evidence_requests") and cycle.hypothesis_task_id is None:
        try:
            receipt = retrieve_method_evidence(cycle.context, brief,
                lambda request: hybrid_search(db, request, ORCHESTRATOR_ACCESS), _navigation_excerpt)
        except (ValueError, HTTPException) as exc:
            cycle.status = "needs_attention"
            cycle.next_action = "resolve_method_evidence_handoff"
            _event(db, mandate, "method_evidence_handoff_deferred", {
                "reason": str(exc), "scientific_approval": False,
                "execution_authority": False}, cycle)
            return
        brief = {**brief, "method_evidence_handoff": receipt}
        _event(db, mandate, "method_evidence_handoff_recorded", {
            "receipt_digest": receipt["receipt_digest"],
            "query_count": len(receipt["query_receipts"]),
            "citation_count": len(receipt["citations"]),
            "abstained": receipt["abstained"], "scientific_approval": False}, cycle)
    cycle.research_brief = brief
    if cycle.hypothesis_task_id is None:
        task = _task(
            db, mandate, cycle, "hypothesis", {**method_evidence_context(cycle.context, brief), "research_brief": brief}
        )
        cycle.hypothesis_task_id = task.id
        cycle.phase = "hypothesis_generation"
        cycle.next_action = "await_senior_researcher"
        _event(db, mandate, "hypothesis_task_created", {
            "task_id": str(task.id), "previous_task": str(cycle.intelligence_task_id),
            "previous_attempt": getattr(intelligence, "attempt_count", None),
        }, cycle)
        return
    hypothesis = db.get(Task, cycle.hypothesis_task_id)
    if hypothesis is None or hypothesis.status not in {
        "succeeded",
        "failed",
        "cancelled",
    }:
        return
    if hypothesis.status != "succeeded":
        _event(
            db,
            mandate,
            "hypothesis_stage_failed",
            {"task_id": str(hypothesis.id)},
            cycle,
        )
        if _automatically_retry_failed_discovery_stage(
            db, mandate, cycle, hypothesis, "hypothesis"
        ):
            return
        cycle.status = "needs_attention"
        cycle.next_action = "repair_senior_researcher"
        return
    raw = (
        hypothesis.result.get("summary", {})
        .get("alpha_discovery_output", {})
        .get("candidates", [])
    )
    if not isinstance(raw, list):
        cycle.status = "needs_attention"
        cycle.next_action = "review_invalid_hypothesis_output"
        return
    proposal_context = method_evidence_context(cycle.context, brief)
    reasoning_failures = []
    if discovery_reasoning.required(proposal_context):
        eligible = []
        for candidate in raw:
            try:
                discovery_reasoning.bind_reasoning(candidate, proposal_context)
            except (TypeError, ValueError) as exc:
                finding = {
                    "task_id": str(hypothesis.id),
                    "candidate_key": candidate.get("candidate_key") if isinstance(candidate, dict) else None,
                    "candidate_digest": digest_document(candidate), "detail": str(exc),
                    "owner": "senior_researcher", "representation_skipped": True,
                }
                reasoning_failures.append(finding)
                if cycle.representation_task_id is None:
                    _event(db, mandate, "discovery_reasoning_rejected", finding, cycle)
            else:
                eligible.append(candidate)
        raw = eligible
    availability_deferrals = []
    snapshot = cycle.context.get("data_availability")
    if snapshot:
        from app.contracts.research_availability import assess_request
        available = []
        for candidate in raw:
            assessment = assess_request(snapshot, candidate.get("data", {}))
            if assessment["status"] != "await_data":
                available.append(candidate)
            else:
                availability_deferrals.append(assessment)
                if cycle.representation_task_id is None:
                    _event(db, mandate, "discovery_candidate_awaiting_data", {
                        "candidate": candidate, "assessment": assessment,
                        "owner": "data_admission",
                        "recovery_condition": "Require native verification support at the approved source and inventory evidence for each field; reconsider in a new cycle without rewriting this snapshot.",
                        "representation_skipped": True,
                    }, cycle)
        raw = available
    if not raw and cycle.representation_task_id is None:
        output = hypothesis.result.get("summary", {}).get("alpha_discovery_output", {})
        abstention = output.get("abstention")
        if availability_deferrals:
            abstention = {
                "reason_code": "data_requirements_not_demonstrated",
                "reason": "All generated candidates require inputs not demonstrated by the registered inventory.",
                "evidence": availability_deferrals,
                "owner": "data_admission",
                "recovery_condition": "Reconsider against a new inventory snapshot with verified missing inputs.",
            }
        if reasoning_failures:
            abstention = {
                "reason_code": "discovery_reasoning_incomplete",
                "reason": "No candidate cleared both reasoning and inventory checks.",
                "evidence": reasoning_failures + availability_deferrals,
                "owner": "senior_researcher",
                "recovery_condition": "Resolve recorded contrast or assumption findings before reconsideration.",
            }
        if not isinstance(abstention, dict):
            abstention = {
                "reason_code": "legacy_reason_not_recorded",
                "reason": "Historical empty output did not record an abstention explanation.",
                "evidence": [str(hypothesis.id)],
                "owner": "senior_researcher",
                "recovery_condition": "Inspect retained inputs and output; do not infer a scientific reason or retry unchanged evidence.",
            }
        cycle.metrics = {"generated": len(availability_deferrals) + len(reasoning_failures), "accepted": 0, "awaiting_data_admission": len(availability_deferrals),
                         "rejected": len(reasoning_failures), "duplicated": 0}
        _event(db, mandate, "hypothesis_generation_abstained", {
            "task_id": str(hypothesis.id), "candidate_count": len(availability_deferrals) + len(reasoning_failures),
            "representation_skipped": True, "execution_authority": False,
            "abstention": abstention, "abstention_verified": False,
        }, cycle)
        _portfolio_and_campaign(db, mandate, cycle, [])
        return
    if cycle.representation_task_id is None:
        task = _task(
            db,
            mandate,
            cycle,
            "representation",
            {
                **proposal_context,
                "research_brief": brief,
                "raw_candidates": raw,
                "outcome_data_available": False,
            },
        )
        cycle.representation_task_id = task.id
        cycle.phase = "representation_selection"
        cycle.next_action = "await_data_representation_agent"
        _event(
            db,
            mandate,
            "representation_task_created",
            {"task_id": str(task.id), "candidate_count": len(raw),
             "previous_task": str(hypothesis.id),
             "previous_attempt": getattr(hypothesis, "attempt_count", None)},
            cycle,
        )
        return
    representation = db.get(Task, cycle.representation_task_id)
    if representation is None or representation.status not in {
        "succeeded",
        "failed",
        "cancelled",
    }:
        return
    if representation.status != "succeeded":
        _event(
            db,
            mandate,
            "representation_stage_failed",
            {"task_id": str(representation.id)},
            cycle,
        )
        if _automatically_retry_failed_discovery_stage(
            db, mandate, cycle, representation, "representation"
        ):
            return
        cycle.status = "needs_attention"
        cycle.next_action = "repair_data_representation_agent"
        return
    raw_plans = (
        representation.result.get("summary", {})
        .get("alpha_discovery_output", {})
        .get("representation_plans", [])
    )
    try:
        represented, representation_brief = _apply_representation_plans(
            raw,
            raw_plans if isinstance(raw_plans, list) else [],
            proposal_context,
        )
    except (ValidationError, ValueError) as exc:
        detail = str(exc)[:2000]
        if hasattr(exc, "reason_code"):
            from app.services.alpha_disposition import retain_disposition
            retain_disposition(db, mandate, exc.reason_code,
                {"cycle_id": str(cycle.id), "task_id": str(representation.id), "detail": detail})
        _event(
            db,
            mandate,
            "representation_output_rejected",
            {"task_id": str(representation.id), "detail": detail},
            cycle,
        )
        if _automatically_correct_invalid_representation(
            db, mandate, cycle, representation, detail
        ):
            return
        cycle.status = "needs_attention"
        cycle.next_action = "review_invalid_representation_output"
        return
    cycle.representation_brief = representation_brief
    records = _materialize_candidates(db, mandate, cycle, represented)
    accepted = [item for item in records if item.disposition == "accepted"]
    awaiting_data = [
        item for item in records if item.disposition == "awaiting_data_admission"
    ]
    cycle.metrics = {
        "generated": len(records) + len(reasoning_failures),
        **({"reasoning_rejected": len(reasoning_failures)} if reasoning_failures else {}),
        "accepted": len(accepted),
        "awaiting_data_admission": len(awaiting_data),
        "rejected": len(records) - len(accepted) - len(awaiting_data) + len(reasoning_failures),
        "duplicated": sum(
            bool(
                {"duplicate_prior_question", "semantic_duplicate_prior_question"}
                & set(item.reason_codes)
            )
            for item in records
        ),
    }
    if awaiting_data:
        cycle.status = "awaiting_data_admission"
        cycle.phase = "data_admission"
        cycle.next_action = "admit_selected_manifest_panels"
        _event(
            db,
            mandate,
            "candidate_data_admission_required",
            {
                "candidate_ids": [str(item.id) for item in awaiting_data],
                "candidate_digests": [item.candidate_digest for item in awaiting_data],
                "catalog_receipt_digest": (mandate.specification.get(
                    "discovery_catalog"
                ) or {}).get("receipt_digest"),
                "execution_authority": False,
            },
            cycle,
        )
        return
    _portfolio_and_campaign(db, mandate, cycle, accepted)


def mandate_counter_projection(
    events: list[AlphaDiscoveryEvent],
) -> dict[str, int | list[str]]:
    """Rebuild mandate counters from one immutable terminal event per cycle."""
    started_cycles: set[str] = set()
    completed_cycles: set[str] = set()
    hypothesis_count = 0
    trial_count = 0
    duplicate_completion_events = 0

    for event in events:
        cycle_id = str(event.cycle_id) if event.cycle_id else None
        if event.event_type == "cycle_started" and cycle_id:
            started_cycles.add(cycle_id)
            continue
        if (
            event.event_type
            not in {
                "campaign_completed_without_candidate",
                "campaign_cancelled_without_candidate",
                "shadow_candidate_reached",
            }
            or not cycle_id
        ):
            continue
        if cycle_id in completed_cycles:
            duplicate_completion_events += 1
            continue
        hypotheses = event.payload.get("hypotheses")
        trials = event.payload.get("trials")
        if (
            not isinstance(hypotheses, int)
            or isinstance(hypotheses, bool)
            or hypotheses < 0
            or not isinstance(trials, int)
            or isinstance(trials, bool)
            or trials < 0
        ):
            raise ValueError(
                "Terminal campaign event contains invalid mandate counter evidence."
            )
        completed_cycles.add(cycle_id)
        hypothesis_count += hypotheses
        trial_count += trials

    return {
        "cycle_count": len(started_cycles),
        "hypothesis_count": hypothesis_count,
        "trial_count": trial_count,
        "completed_cycle_ids": sorted(completed_cycles),
        "duplicate_completion_events": duplicate_completion_events,
    }


def reconstruct_mandate_counters(
    db: Session,
    mandate: AlphaResearchMandate,
    *,
    actor: str,
    reason: str,
    apply: bool,
) -> dict:
    db.scalar(
        select(AlphaResearchMandate.id)
        .where(AlphaResearchMandate.id == mandate.id)
        .with_for_update()
    )
    events = db.scalars(
        select(AlphaDiscoveryEvent)
        .where(AlphaDiscoveryEvent.mandate_id == mandate.id)
        .order_by(AlphaDiscoveryEvent.sequence)
    ).all()
    projection = mandate_counter_projection(events)
    cycle_rows = db.scalar(
        select(func.count(AlphaDiscoveryCycle.id)).where(
            AlphaDiscoveryCycle.mandate_id == mandate.id
        )
    )
    if projection["cycle_count"] != cycle_rows:
        raise ValueError(
            "Immutable cycle-start evidence does not match the canonical cycle ledger."
        )

    before = {
        "cycle_count": mandate.cycle_count,
        "hypothesis_count": mandate.hypothesis_count,
        "trial_count": mandate.trial_count,
    }
    after = {
        "cycle_count": projection["cycle_count"],
        "hypothesis_count": projection["hypothesis_count"],
        "trial_count": projection["trial_count"],
    }
    report = {
        "schema_version": "alpha-mandate-counter-repair-v1.0.0",
        "mandate_id": str(mandate.id),
        "mandate_digest": mandate.mandate_digest,
        "actor": actor,
        "reason": reason,
        "applied": apply and before != after,
        "before": before,
        "after": after,
        "completed_cycle_ids": projection["completed_cycle_ids"],
        "duplicate_completion_events": projection["duplicate_completion_events"],
    }
    report["report_digest"] = digest_document(report)
    if apply and before != after:
        mandate.cycle_count = int(after["cycle_count"])
        mandate.hypothesis_count = int(after["hypothesis_count"])
        mandate.trial_count = int(after["trial_count"])
        _event(
            db,
            mandate,
            "mandate_counter_projection_repaired",
            report,
        )
    return report


def reconcile_all(db: Session) -> list[AlphaResearchMandate]:
    mandates = db.scalars(
        select(AlphaResearchMandate)
        .where(AlphaResearchMandate.status == "active")
        .order_by(AlphaResearchMandate.created_at)
        .with_for_update(skip_locked=True)
    ).all()
    for mandate in mandates:
        reconstruct_mandate_counters(
            db,
            mandate,
            actor="alpha-discovery-director",
            reason="Continuous immutable terminal-event projection reconciliation.",
            apply=True,
        )
        reconcile_mandate(db, mandate)
    return mandates


def serialize_mandate(mandate: AlphaResearchMandate, *, specification=None) -> dict:
    return {
        key: specification if key == "specification" and specification is not None
        else getattr(mandate, key)
        for key in (
            "id",
            "mandate_key",
            "version",
            "objective",
            "specification",
            "budget",
            "mandate_digest",
            "status",
            "cycle_count",
            "hypothesis_count",
            "trial_count",
            "created_by",
            "approved_by",
            "created_at",
            "valid_from",
            "valid_until",
            "approved_at",
            "heartbeat_at",
        )
    }


def overview(db: Session, *, compact: bool = False) -> dict:
    mandate_page = (
        select(AlphaResearchMandate)
        .order_by(AlphaResearchMandate.created_at.desc())
        .limit(30)
    )
    if compact:
        model = AlphaResearchMandate
        # Never shorten a mandate awaiting founder review.
        rows = db.execute(mandate_page.options(defer(model.specification)).add_columns(
            case((model.status == "awaiting_approval", model.specification),
                 else_=func.jsonb_build_object(
                     "mandate_kind", model.specification["mandate_kind"], "summary_only", True
                 ))
        )).all()
        mandates = [item for item, _ in rows]
        summaries = [serialize_mandate(item, specification=spec) for item, spec in rows]
    else:
        mandates = db.scalars(mandate_page).all()
        summaries = [serialize_mandate(item) for item in mandates]
    cycles = db.scalars(
        select(AlphaDiscoveryCycle)
        .options(defer(AlphaDiscoveryCycle.context), defer(AlphaDiscoveryCycle.research_brief))
        .order_by(AlphaDiscoveryCycle.created_at.desc())
        .limit(100)
    ).all()
    mandate_by_id = {item.id: item for item in mandates}
    founder_ideas = db.scalars(
        select(AlphaFounderResearchIdea)
        .order_by(AlphaFounderResearchIdea.created_at.desc())
        .limit(100)
    ).all()
    counts = dict(
        db.execute(
            select(AlphaDiscoveryCandidate.disposition, func.count()).group_by(
                AlphaDiscoveryCandidate.disposition
            )
        ).all()
    )
    attempted = dict(
        db.execute(
            select(AlphaCampaignAttempt.outcome, func.count()).group_by(
                AlphaCampaignAttempt.outcome
            )
        ).all()
    )
    compiled = (
        db.scalar(
            select(func.count())
            .select_from(Task)
            .where(Task.task_number.like("A3-%-Q"), Task.status == "succeeded")
        )
        or 0
    )
    agents = db.scalars(
        select(Agent).where(
            Agent.slug.in_(
                [
                    "vm1-research-intelligence-director",
                    "vm1-m13-senior-research-specialist",
                    "vm1-alpha004-research-intelligence-director",
                    "vm1-alpha004-senior-researcher",
                    "vm1-alpha-data-representation-scientist",
                    "vm1-alpha-research-executor-v2",
                    "vm1-alpha-research-executor-capacity-2",
                ]
            )
        )
    ).all()
    stalls = [
        {
            "cycle_id": str(item.id),
            "phase": item.phase,
            "next_action": item.next_action,
            "heartbeat_at": item.heartbeat_at,
        }
        for item in cycles
        if mandate_by_id.get(item.mandate_id) is not None
        and mandate_by_id[item.mandate_id].status == "active"
        and (
            item.status == "needs_attention"
            or (
                item.status == "running"
                and (now() - item.heartbeat_at).total_seconds() > 300
            )
        )
    ]
    return {
        "generated_at": now(),
        "mandates": summaries,
        "cycles": [
            {
                "id": str(item.id),
                "mandate_id": str(item.mandate_id),
                "mandate_key": (
                    mandate_by_id[item.mandate_id].mandate_key
                    if item.mandate_id in mandate_by_id
                    else "retained-history"
                ),
                "mandate_status": (
                    mandate_by_id[item.mandate_id].status
                    if item.mandate_id in mandate_by_id
                    else "retained"
                ),
                "actionable": (
                    item.mandate_id in mandate_by_id
                    and mandate_by_id[item.mandate_id].status == "active"
                ),
                "ordinal": item.ordinal,
                "status": item.status,
                "phase": item.phase,
                "next_action": item.next_action,
                "metrics": item.metrics,
                "representation_task_id": (
                    str(item.representation_task_id)
                    if item.representation_task_id
                    else None
                ),
                "representation_count": len(item.representation_brief or {}),
                "campaign_id": str(item.campaign_id) if item.campaign_id else None,
                "heartbeat_at": item.heartbeat_at,
            }
            for item in cycles
        ],
        "founder_ideas": [
            {
                "id": str(item.id),
                "mandate_id": str(item.mandate_id),
                "cycle_id": str(item.cycle_id) if item.cycle_id else None,
                "idea": item.idea,
                "idea_digest": item.idea_digest,
                "constraints": {
                    key: item.constraints[key]
                    for key in ("minimum_history_days", "maximum_variants", "universe_slices")
                    if key in item.constraints
                } if compact else item.constraints,
                "status": item.status,
                "created_at": item.created_at,
            }
            for item in founder_ideas
        ],
        "throughput": {
            "generated": sum(counts.values()),
            "rejected": counts.get("rejected", 0),
            "accepted": counts.get("accepted", 0),
            "duplicated": db.scalar(
                select(func.count())
                .select_from(AlphaDiscoveryCandidate)
                .where(
                    AlphaDiscoveryCandidate.reason_codes.contains(
                        ["semantic_duplicate_prior_question"]
                    )
                )
            )
            or 0,
            "compiled": compiled,
            "tested": sum(attempted.values()),
            "falsified": attempted.get("negative", 0),
            "invalid": attempted.get("invalid", 0),
            "failed": attempted.get("failed", 0),
            "shadow_candidates": attempted.get("candidate", 0),
            "awaiting_engineering": db.scalar(
                select(func.count())
                .select_from(AlphaCampaign)
                .where(
                    AlphaCampaign.status == "needs_attention",
                    AlphaCampaign.phase == "strategy_engineering",
                )
            )
            or 0,
        },
        "stalls": stalls,
        "agents": [
            {
                "slug": item.slug,
                "status": item.status,
                "presence": "online"
                if item.last_heartbeat_at
                and (now() - item.last_heartbeat_at).total_seconds() <= 90
                else "offline",
                "last_heartbeat_at": item.last_heartbeat_at,
            }
            for item in agents
        ],
        "claim_boundary": CLAIM_BOUNDARY,
    }
