from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class KnowledgeActivityEvent(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: UUID
    kind: Literal[
        "knowledge.published",
        "evidence.retrieved",
        "context.prepared",
        "relationship.published",
    ]
    occurred_at: datetime
    observed_at: datetime
    object_id: UUID
    object_type: str = Field(max_length=100)
    project: str = Field(max_length=100)
    correlation_id: UUID | None
    agent_id: UUID | None
    task_id: UUID | None
    manifest_id: UUID | None
    edge_id: UUID | None
    target_id: UUID | None = None
    predicate: str | None = Field(default=None, max_length=100)
    channels: list[Literal["exact", "lexical", "vector", "graph"]] = Field(max_length=4)


class KnowledgeActivityPage(BaseModel):
    model_config = ConfigDict(extra="forbid")
    schema_version: Literal["knowledge-activity-v1"]
    items: list[KnowledgeActivityEvent] = Field(max_length=100)
    next_cursor: str = Field(max_length=512)
    replay_cursor: str = Field(max_length=512)
    has_more: bool
    observed_at: datetime
    replay_boundary: str
    claim_boundary: str
