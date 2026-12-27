"""Explicitly pinned worker lanes. A roster slot alone never enables a worker."""

import hmac
import json
import os
import re
from pathlib import Path
from typing import Annotated
from uuid import UUID

from fastapi import Depends, HTTPException, Request
from sqlalchemy.orm import Session

from app.core.config import read_secret
from app.db.session import get_db
from app.models.arm_a import Approval, DecisionEvent


def lanes(setting="ARM_A_FLEET_FILE"):
    path = os.getenv(setting)
    if not path:
        digest = os.getenv("ARM_A_PILOT_DIGEST")
        return {digest: os.getenv("ARM_A_SUPERVISOR_FILE")} if digest else {}
    try:
        data = json.loads(Path(path).read_text())
        if (
            not isinstance(data, dict)
            or not 1 <= len(data) <= 5
            or not all(
                re.fullmatch("[0-9a-f]{64}", k)
                and isinstance(v, str)
                and Path(v).is_absolute()
                for k, v in data.items()
            )
        ):
            raise ValueError
        return data
    except (OSError, ValueError):
        raise HTTPException(503, "Invalid paper roster") from None


def authenticate(authorization):
    if not authorization.startswith("Bearer "):
        raise HTTPException(403, "Worker authentication required")
    secrets = {k: read_secret(path) for k, path in lanes().items()}
    if any(not value or len(value) < 32 for value in secrets.values()) or len(
        set(secrets.values())
    ) != len(secrets):
        raise HTTPException(503, "Require unique paper worker credentials")
    for digest, value in secrets.items():
        if hmac.compare_digest(value.encode(), authorization[7:].encode()):
            return digest
    raise HTTPException(403, "Unknown paper worker")


async def session_scope(
    agent_id: UUID, request: Request, db: Annotated[Session, Depends(get_db)]
):
    if not os.getenv("ARM_A_FLEET_FILE"):
        return
    digest = authenticate(request.headers.get("Authorization", ""))
    approval = db.get(Approval, digest)
    if not approval or approval.agent_id != agent_id:
        raise HTTPException(403, "Foreign paper account")
    data = await request.json()
    if not isinstance(data, dict):
        raise HTTPException(422, "Expected a session envelope")
    action = request.url.path.rsplit("/", 1)[-1]
    if action == "finish":
        try:
            row = db.get(DecisionEvent, UUID(str(data.get("reservation"))))
        except ValueError:
            row = None
        bound = (
            row
            and row.agent_id == agent_id
            and row.kind == "reserve"
            and row.record["mandate"]
        )
    elif action == "execution":
        event = data.get("event")
        bound = isinstance(event, dict) and event.get("mandate")
    else:
        bound = data.get("mandate")
    if bound != digest:
        raise HTTPException(403, "Foreign mandate")


def parallel_allowed(first, second):
    if not os.getenv("ARM_A_FLEET_FILE"):
        return False
    configured = lanes()
    return (
        first.agent_id != second.agent_id
        and first.digest() in configured
        and second.digest() in configured
        and bool(
            first.terms.experiment
            and second.terms.experiment
            and first.terms.paper_risk
            and second.terms.paper_risk
            and first.terms.paper_risk.portfolio != second.terms.paper_risk.portfolio
        )
    )
