"""ASD-006 offline replay. Trust pins must come from outside the investigator."""

import hashlib
import json
import re
from copy import deepcopy
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

import disc010_reason as agent
import disc010_science as science


Digest = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]


class Review(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", str_strip_whitespace=True)
    version: Literal["disc010-review-v1"]
    checkpoint: Digest
    sample: Digest
    trial: Digest
    reviewer: str = Field(min_length=1, max_length=100)
    decision: Literal["accept_observation"]
    prerequisites: list[str] = Field(min_length=1, max_length=16)
    limitation: str = Field(min_length=15, max_length=500)
    expires_at: int


def digest(data):
    return hashlib.sha256(data).hexdigest()


def identity(value):
    return digest(json.dumps(value, sort_keys=True, separators=(",", ":"),
                             allow_nan=False).encode())


def reviewed_observation(checkpoint, assessment, review, *, approved_reviews,
                         investigator, catalog_path, allowed_catalogs, now):
    """Replay immutable bytes; no auto-publication or raw source excerpts."""
    pin = digest(review)
    if pin not in approved_reviews:
        raise ValueError("unapproved review")
    audit = Review.model_validate_json(review)
    if (not investigator.strip() or audit.reviewer == investigator.strip()
            or audit.checkpoint != digest(checkpoint) or now >= audit.expires_at
            or any(not key.strip() for key in audit.prerequisites)):
        raise ValueError("invalid review scope")
    state, report = json.loads(checkpoint), json.loads(assessment)
    binding = state["binding"]
    if (state["status"] != "stopped" or "choice" in state
            or report["status"] != "assessed" or report["schema"] != "disc010-assessment-v1"
            or report["execution_authority"] is not False or report["promotion_authority"] is not False
            or binding["assessment_hash"] != digest(assessment)
            or binding["parent"] != report["ticket"]["parent"]
            or binding["science"] != agent.sha(Path(science.__file__))
            or binding["policy"] != agent.sha(Path(agent.__file__))
            or binding["diagnostic_hash"] != science.NATIVE_SHA):
        raise ValueError("not a completed source-bound investigation")
    catalog = binding["catalog"]
    if catalog and catalog not in allowed_catalogs:
        raise ValueError("catalog access revoked")
    records = science.catalog(catalog_path, catalog, binding)
    trials, history = report["trials"], state["history"]
    conclusion = state["conclusion"]
    # Reconstruct the saved 'chosen' state immediately before terminal dispatch.
    pending = dict(state, status="chosen", choice=conclusion)
    if (not 1 <= len(trials) <= 8 or len({t["trial_digest"] for t in trials}) != len(trials)
            or not agent.valid_checkpoint(pending, trials, report["frame"], records)
            or conclusion["action"] != "stop"
            or not agent.valid_choice(conclusion, agent.options(trials, history, True), history)
            or state["calls"] != len(state["receipts"])
            or any(r["status"] != "returned" or r["call"] != i + 1
                   or r["objective"] != agent.objective(report, history[:i])
                   for i, r in enumerate(state["receipts"]))):
        raise ValueError("invalid scientific replay")
    observations = []
    for entry in history:
        rule = entry["frozen"]
        if rule["trial"] != audit.trial or rule["method"] in science.ROUTES:
            continue
        observations.append({
            "action": entry["action"], "method": rule["method"],
            "outcome": {"primary": "supports_primary", "rival": "supports_rival"}
                       .get(entry["verdict"], "inconclusive"),
            "verdict": entry["verdict"], "evidence": identity(entry["evidence"]),
            "primary": rule["primary"], "rival": rule["rival"],
        })
    if not observations:
        raise ValueError("no measured observation for reviewed trial")
    contract = next(t["contract"] for t in trials if t["trial_digest"] == audit.trial)
    return {
        "schema": "disc010-memory-v1", "review": pin, "trial": audit.trial,
        "checkpoint": audit.checkpoint, "sample": audit.sample, "binding": binding,
        "frame": report["frame"], "contract": contract, "observations": observations,
        "counterevidence": sorted({r["sha256"] for r in records
                                   if r.get("permission") == "disc010_read"
                                   and r.get("trial") == audit.trial
                                   and r.get("source") in science.ROUTES.values()
                                   and r.get("stance") == "contrary"}),
        "prerequisites": audit.prerequisites, "limitation": audit.limitation,
        "expires_at": audit.expires_at, "scope": "descriptive_exploration_only",
        "execution_authority": False, "promotion_authority": False,
    }


def recall(parent, *, approved_memories, allowed_catalogs, now, frame, available,
           contract, sample, prior_look_ids):
    """Compare a proposed follow-up against a trusted immutable observation.

    Sample IDs identify registered data slices, not question titles. A changed
    slice is only a replication candidate; independence still requires review.
    """
    key = identity(parent)
    binding = parent["binding"]
    if (key not in approved_memories or now >= parent["expires_at"]
            or (binding["catalog"] and binding["catalog"] not in allowed_catalogs)
            or frame != parent["frame"] or not set(parent["prerequisites"]) <= set(available)):
        return None
    original = parent["contract"]
    if set(contract) != set(original) or not re.fullmatch("[0-9a-f]{64}", sample):
        return None
    changed = sorted(k for k in original if identity(original[k]) != identity(contract[k]))
    # Do not treat a loosened gate or a changed symbol alone as novel science.
    if not changed:
        relation = "duplicate" if sample == parent["sample"] else "replication_candidate"
    elif set(changed) <= {"target_horizon_bars", "lookback_bars"} and all(
            type(contract[k]) is int and contract[k] > 0 for k in changed):
        relation = "timing_variant"
    else:
        return None
    look = identity([binding["parent"], sample, frame, contract])
    previous = set(prior_look_ids)
    return {
        "parent_memory": key, "trial": parent["trial"], "look_id": look,
        "relation": "duplicate" if look in previous else relation,
        "changed_fields": changed, "prior_looks": len(previous),
        "observations": deepcopy(parent["observations"]),
        "counterevidence": list(parent["counterevidence"]),
        "limitation": parent["limitation"], "independent_review_required": True,
        "execution_authority": False, "promotion_authority": False,
    }
