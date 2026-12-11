from datetime import datetime
from functools import lru_cache
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import require_orchestrator
from app.db.session import get_db
from app.ingestion import ScientificIngestionPipeline
from app.schemas.ingestion import CoordinateReplayResponse
from app.schemas.knowledge_activity import KnowledgeActivityPage
from app.schemas.retrieval import (
    HybridRetrievalRequest,
    HybridRetrievalResponse,
    ProjectionBuildResponse,
    ProjectionStatusResponse,
)
from app.services.evidence import ORCHESTRATOR_ACCESS
from app.services.object_store import FilesystemEvidenceObjectStore
from app.services.retrieval import (
    build_projections,
    hybrid_search,
    projection_status,
)
from app.services.scientific_ingestion import replay_coordinate

router = APIRouter(
    prefix="/v1/research/retrieval",
    tags=["canonical-retrieval"],
    dependencies=[Depends(require_orchestrator)],
)


@lru_cache
def _store() -> FilesystemEvidenceObjectStore:
    return FilesystemEvidenceObjectStore(get_settings().evidence_object_root)


@lru_cache
def _pipeline() -> ScientificIngestionPipeline:
    settings = get_settings()
    return ScientificIngestionPipeline(
        max_bytes=settings.scientific_ingestion_max_bytes
    )


@router.post("/projections/rebuild", response_model=ProjectionBuildResponse)
def rebuild_retrieval_projections(db: Annotated[Session, Depends(get_db)]):
    return build_projections(db)


@router.get("/projections/status", response_model=ProjectionStatusResponse)
def read_retrieval_projection_status(db: Annotated[Session, Depends(get_db)]):
    state, current, stale = projection_status(db)
    return ProjectionStatusResponse(
        projection_name=state.projection_name,
        projection_version=state.projection_version,
        corpus_digest=state.corpus_digest,
        current_corpus_digest=current,
        object_count=state.object_count,
        source_epoch=state.source_epoch,
        built_at=state.built_at,
        stale=stale,
    )


@router.post("/query", response_model=HybridRetrievalResponse)
def query_canonical_evidence(
    payload: HybridRetrievalRequest,
    db: Annotated[Session, Depends(get_db)],
):
    result = hybrid_search(db, payload, ORCHESTRATOR_ACCESS)
    db.commit()
    return result


@router.get("/activity", response_model=KnowledgeActivityPage)
def knowledge_activity(
    db: Annotated[Session, Depends(get_db)],
    cursor: str | None = Query(default=None, max_length=512),
    limit: int = Query(default=50, ge=1, le=100),
):
    from app.services.knowledge_activity import read_activity

    return read_activity(db, ORCHESTRATOR_ACCESS, cursor=cursor, limit=limit)


@router.get("/cognition")
def cognitive_activity(
    db: Annotated[Session, Depends(get_db)],
    window: str = Query(default="current", pattern="^(current|1h|1d|7d|30d)$"),
    as_of: datetime | None = None,
    metric: str | None = Query(default=None, max_length=40),
    offset: int = Query(default=0, ge=0, le=1000000),
):
    from app.services.cognitive_activity import read_cognition

    return read_cognition(db, ORCHESTRATOR_ACCESS, window=window, as_of=as_of, metric=metric, offset=offset)


@router.get(
    "/objects/{object_id}/replay", response_model=CoordinateReplayResponse
)
def replay_retrieval_citation(
    object_id: UUID,
    db: Annotated[Session, Depends(get_db)],
):
    return replay_coordinate(
        db,
        object_id,
        ORCHESTRATOR_ACCESS,
        _store(),
        _pipeline(),
    )
