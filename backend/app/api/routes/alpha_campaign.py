from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session
from pydantic import BaseModel, ConfigDict, Field

from app.core.security import require_orchestrator
from app.db.session import get_db
from app.models.alpha_campaign import AlphaCampaign
from app.schemas.alpha_campaign import (
    AlphaCampaignAction,
    AlphaCampaignActivation,
    AlphaCampaignAttemptCreate,
    AlphaCampaignCreate,
    AlphaCampaignResponse,
    AlphaDatasetBinding,
)
from app.services.alpha_data_prerequisites import (
    DataPrerequisites,
    assess_data_prerequisite_checkpoints,
)
from app.services.graph import digest_document
from app.services.research_learning import (
    DiscoveryIntervention, Intervention, campaign_ledger, record_discovery_intervention,
    record_intervention, task_binding,
)
from app.services import research_operations as operations
from app.services.alpha_campaign import (
    activate_campaign,
    cancel_campaign,
    reconcile_campaign,
    record_attempt,
    register_campaign,
    resume_campaign,
    serialize_campaign,
    campaign_summaries,
)

router = APIRouter(
    prefix="/v1/research/alpha-campaigns",
    tags=["real-data-alpha-campaigns"],
    dependencies=[Depends(require_orchestrator)],
)


class DataPrerequisiteAssessment(BaseModel):
    model_config = ConfigDict(extra="forbid")
    declaration: DataPrerequisites
    dataset_bindings: list[AlphaDatasetBinding] = Field(min_length=1, max_length=256)


@router.post("/data-prerequisites/assess")
def assess_data_prerequisites(
    payload: DataPrerequisiteAssessment,
    db: Annotated[Session, Depends(get_db)],
):
    """Prospective read-only assessment, not review or authority for a campaign."""
    declaration = payload.declaration.model_dump(mode="json")
    key = digest_document(declaration)
    return assess_data_prerequisite_checkpoints(
        db,
        {
            "source_commit": payload.declaration.source_commit,
            "dependencies": {"data_prerequisites": key},
            "evidence": {key: declaration},
        },
        payload.declaration.candidate_digest,
        [binding.model_dump(mode="json") for binding in payload.dataset_bindings],
    )


def _locked(db: Session, campaign_id: UUID) -> AlphaCampaign:
    campaign = db.scalar(
        select(AlphaCampaign).where(AlphaCampaign.id == campaign_id).with_for_update()
    )
    if campaign is None:
        raise HTTPException(404, "Alpha campaign not found.")
    return campaign


@router.get("/intervention-targets/{task_id}")
def intervention_target(task_id: UUID, db: Annotated[Session, Depends(get_db)]):
    return task_binding(db, task_id)


@router.get("/{campaign_id}/operation")
def operation(campaign_id: UUID, db: Annotated[Session, Depends(get_db)]):
    campaign = db.get(AlphaCampaign, campaign_id)
    if campaign is None:
        raise HTTPException(404, "Alpha campaign not found.")
    return operations.snapshot(db, campaign)


@router.post("/{campaign_id}/operation")
def operate(campaign_id: UUID, payload: operations.Command, db: Annotated[Session, Depends(get_db)]):
    event = operations.apply(db, _locked(db, campaign_id), payload)
    revision = event.event_digest
    db.commit()
    return {"revision": revision, "execution_authority": False}


@router.post("/discovery-cycles/{cycle_id}/interventions")
def report_discovery_intervention(
    cycle_id: UUID, payload: DiscoveryIntervention, db: Annotated[Session, Depends(get_db)]
):
    event = record_discovery_intervention(db, cycle_id, payload)
    receipt = {"event_digest": event.event_digest, "sequence": event.sequence,
               "execution_authority": False}
    db.commit()
    return receipt


@router.post("/{campaign_id}/interventions")
def report_intervention(
    campaign_id: UUID, payload: Intervention, db: Annotated[Session, Depends(get_db)]
):
    event = record_intervention(db, _locked(db, campaign_id), payload)
    db.commit()
    return {"event_digest": event.event_digest, "sequence": event.sequence,
            "execution_authority": False}


@router.get("/{campaign_id}/learning")
def learning(campaign_id: UUID, db: Annotated[Session, Depends(get_db)]):
    campaign = db.get(AlphaCampaign, campaign_id)
    if campaign is None:
        raise HTTPException(404, "Alpha campaign not found.")
    return campaign_ledger(db, campaign)


@router.post(
    "", response_model=AlphaCampaignResponse, status_code=status.HTTP_201_CREATED
)
def create(payload: AlphaCampaignCreate, db: Annotated[Session, Depends(get_db)]):
    campaign = register_campaign(db, payload)
    db.commit()
    db.refresh(campaign)
    return serialize_campaign(db, campaign)


@router.get("", response_model=list[AlphaCampaignResponse])
def list_campaigns(
    db: Annotated[Session, Depends(get_db)],
    campaign_status: str | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
    compact: bool = False,
):
    statement = select(AlphaCampaign)
    if campaign_status:
        statement = statement.where(AlphaCampaign.status == campaign_status)
    page = statement.order_by(AlphaCampaign.created_at.desc()).limit(limit)
    if compact:
        return campaign_summaries(db, page)
    campaigns = db.scalars(page).all()
    return [serialize_campaign(db, item) for item in campaigns]


@router.get("/backtests/activity")
def backtest_activity(
    db: Annotated[Session, Depends(get_db)],
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
    category: Literal["all", "waiting", "running", "finished"] = "all",
    tier: Literal["all", "Tier2A", "Tier2B", "Tier3"] = "all",
):
    from app.services.backtest_activity import overview

    return overview(db, limit, offset, category, tier)


@router.get("/candidates/blockers")
def candidate_blockers(
    db: Annotated[Session, Depends(get_db)],
    category: Literal["all", "deferred", "blocked"] = "all",
    query: Annotated[str, Query(max_length=200)] = "",
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=50)] = 25,
):
    from app.services.alpha_candidate_blockers import overview

    return overview(db, category=category, query=query, offset=offset, limit=limit)


@router.get("/{campaign_id}", response_model=AlphaCampaignResponse)
def get(campaign_id: UUID, db: Annotated[Session, Depends(get_db)]):
    campaign = db.get(AlphaCampaign, campaign_id)
    if campaign is None:
        raise HTTPException(404, "Alpha campaign not found.")
    return serialize_campaign(db, campaign)


@router.post("/{campaign_id}/activate", response_model=AlphaCampaignResponse)
def activate(
    campaign_id: UUID,
    payload: AlphaCampaignActivation,
    db: Annotated[Session, Depends(get_db)],
):
    campaign = _locked(db, campaign_id)
    activate_campaign(db, campaign, payload)
    db.commit()
    db.refresh(campaign)
    return serialize_campaign(db, campaign)


@router.post("/{campaign_id}/attempts", response_model=AlphaCampaignResponse)
def retain_attempt(
    campaign_id: UUID,
    payload: AlphaCampaignAttemptCreate,
    db: Annotated[Session, Depends(get_db)],
):
    campaign = _locked(db, campaign_id)
    record_attempt(db, campaign, payload)
    db.commit()
    db.refresh(campaign)
    return serialize_campaign(db, campaign)


@router.post("/{campaign_id}/reconcile", response_model=AlphaCampaignResponse)
def reconcile(campaign_id: UUID, db: Annotated[Session, Depends(get_db)]):
    campaign = _locked(db, campaign_id)
    reconcile_campaign(db, campaign)
    db.commit()
    db.refresh(campaign)
    return serialize_campaign(db, campaign)


@router.post("/{campaign_id}/resume", response_model=AlphaCampaignResponse)
def resume(
    campaign_id: UUID,
    payload: AlphaCampaignAction,
    db: Annotated[Session, Depends(get_db)],
):
    campaign = _locked(db, campaign_id)
    resume_campaign(db, campaign, payload)
    db.commit()
    db.refresh(campaign)
    return serialize_campaign(db, campaign)


@router.post("/{campaign_id}/cancel", response_model=AlphaCampaignResponse)
def cancel(
    campaign_id: UUID,
    payload: AlphaCampaignAction,
    db: Annotated[Session, Depends(get_db)],
):
    campaign = _locked(db, campaign_id)
    cancel_campaign(db, campaign, payload)
    db.commit()
    db.refresh(campaign)
    return serialize_campaign(db, campaign)
