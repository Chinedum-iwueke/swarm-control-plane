from __future__ import annotations

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class IntakeRequest(StrictModel):
    kind: Literal["task", "mission"]
    project: str = Field(
        min_length=1,
        max_length=100,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]*$",
    )
    title: str = Field(min_length=3, max_length=160)
    objective: str = Field(min_length=10, max_length=4000)
    risk_level: int = Field(default=0, ge=0, le=5)
    acceptance_criteria: list[str] = Field(default_factory=list, max_length=20)


class CampaignReference(StrictModel):
    id: UUID
    campaign_digest: str = Field(pattern=r"^[0-9a-f]{64}$")


class ConversationCreateRequest(StrictModel):
    campaign: CampaignReference | None = None
    title: str = Field(min_length=3, max_length=160)
    message: str = Field(min_length=1, max_length=12000)


class ConversationTurnRequest(StrictModel):
    message: str = Field(min_length=1, max_length=12000)


class ConversationTransitionRequest(StrictModel):
    action: Literal["finish", "stop", "resume", "archive"]
    reason: str = Field(min_length=3, max_length=500)


class ApprovalDecision(StrictModel):
    reason: str = Field(min_length=10, max_length=500)
    expires_in_seconds: int = Field(default=900, ge=60, le=3600)
    expected_review_digest: str = Field(pattern=r"^[a-f0-9]{64}$")


class ProposalDecision(StrictModel):
    reason: str = Field(min_length=10, max_length=1000)
    mandate_id: UUID | None = None
    mandate_digest: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")

    @model_validator(mode="after")
    def complete_mandate_binding(self):
        if (self.mandate_id is None) != (self.mandate_digest is None):
            raise ValueError("mandate ID and digest must be supplied together")
        return self


class MandateRenewalRequest(StrictModel):
    source_mandate_id: UUID
    expected_source_mandate_digest: str = Field(pattern=r"^[a-f0-9]{64}$")
    cadence: Literal["weekly", "monthly"]
    objective: str = Field(min_length=20, max_length=4000)


class SurveillanceNomination(StrictModel):
    expected_publication_digest: str = Field(pattern=r"^[a-f0-9]{64}$")
    rationale: str = Field(min_length=10, max_length=1000)


class ResearchCycleDecision(StrictModel):
    expected_question_digest: str = Field(pattern=r"^[a-f0-9]{64}$")
    decision: Literal["approved", "rejected"]
    rationale: str = Field(min_length=10, max_length=1000)


class KnowledgeIngestRequest(StrictModel):
    path: str = Field(min_length=1, max_length=2000)
    confidentiality: Literal["private", "internal"] = "private"


class WalkthroughSessionCreate(StrictModel):
    walkthrough_digest: str = Field(pattern=r"^[a-f0-9]{64}$")
    ready_steps: int = Field(ge=0, le=5)
    total_steps: Literal[5] = 5


class WalkthroughObservation(StrictModel):
    step_id: Literal["command", "workflow", "agent", "backtest", "venue"]
    kind: Literal[
        "opened",
        "completed",
        "question",
        "misunderstanding",
        "evidence_gap",
    ]
    elapsed_ms: int = Field(ge=0, le=86_400_000)
    note: str | None = Field(default=None, min_length=3, max_length=2000)


class WalkthroughSessionFinish(StrictModel):
    status: Literal["completed", "abandoned"]
    elapsed_ms: int = Field(ge=0, le=86_400_000)
    summary: str | None = Field(default=None, min_length=3, max_length=4000)


class KnowledgeSearchResult(StrictModel):
    source_id: int
    title: str
    path: str
    digest: str
    modified_at: str
    line_start: int
    line_end: int
    excerpt: str
    score: float
    citation: str


class KnowledgeIngestResult(StrictModel):
    source_id: int
    title: str
    path: str
    digest: str
    chunks: int
    entities: int
    unchanged: bool


class GraphNode(StrictModel):
    id: int
    name: str
    kind: str


class GraphEdge(StrictModel):
    source: int
    target: int
    relation: str


class KnowledgeGraph(StrictModel):
    nodes: list[GraphNode]
    edges: list[GraphEdge]


class ApprovalAction(StrictModel):
    approval_id: UUID
    action: Literal["approve", "reject"]
    reason: str
