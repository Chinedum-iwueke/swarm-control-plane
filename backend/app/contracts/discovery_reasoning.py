"""Prospective competing predictions, not a certificate of scientific validity."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .design_decisions import DesignDecision
from .scientific_definitions import digest, require_resource_budget

PROGRAMS = (
    "literature",
    "external",
    "statistical",
    "market_microstructure",
    "structural_relative_value",
    "regime_portfolio",
)
PATHS = (
    "predictor",
    "target",
    "horizon",
    "parameter_budget",
    "data.research_timeframe",
    "data.minimum_history_observations",
    "data.liquidity_floor_usd",
    "falsification_criteria",
)


def required(context):
    context = context or {}
    recovery = (
        context.get("founder_research_idea", {})
        .get("constraints", {})
        .get("retained_candidate_recovery")
    )
    return (
        not recovery
        and context.get("method_design_policy", {}).get("discovery_reasoning_version")
        == 1
    )


class Contrast(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)
    program: str
    rival_index: int = Field(ge=0)
    falsifier_index: int = Field(ge=0)
    observable: str = Field(min_length=20)
    primary_prediction: Literal["higher", "lower", "unchanged"]
    rival_prediction: Literal["higher", "lower", "unchanged"]
    discriminator: str = Field(min_length=20)
    rejection_rule: str = Field(min_length=20)
    decisions: list[DesignDecision] = Field(min_length=1, max_length=128)


def bind_reasoning(candidate, context):
    if not required(context):
        return None
    if not isinstance(candidate, dict):
        raise TypeError("invalid discovery candidate")
    try:
        contrast = Contrast.model_validate(candidate.get("discovery_reasoning"))
    except ValidationError as exc:
        raise ValueError(
            "invalid discovery reasoning: "
            + ", ".join(
                ".".join(map(str, err["loc"])) or "missing record"
                for err in exc.errors()
            )
        ) from exc
    if contrast.program not in PROGRAMS:
        raise ValueError("unknown discovery program")
    investigation = context.get("research_intelligence", {}).get("investigation")
    if investigation and investigation["program"] != contrast.program:
        raise ValueError("investigation program mismatch")
    if contrast.primary_prediction == contrast.rival_prediction:
        raise ValueError("predictions must differ on the same observable")
    try:
        if not all(
            isinstance(candidate[name], list)
            for name in (
                "rival_explanations",
                "falsification_criteria",
                "evidence_object_ids",
                "evidence_digests",
            )
        ):
            raise ValueError("malformed discovery arrays")
        rival = candidate["rival_explanations"][contrast.rival_index]
        falsifier = candidate["falsification_criteria"][contrast.falsifier_index]
        values = {
            path: (
                candidate["data"][path[5:]]
                if path.startswith("data.")
                else candidate[path]
            )
            for path in PATHS
        }
        mechanism = candidate["mechanism"]
        question = candidate["question"]
    except (KeyError, IndexError, TypeError) as exc:
        raise ValueError(
            "missing hypothesis definition or invalid contrast reference"
        ) from exc
    texts = [mechanism, rival, falsifier]
    if not all(isinstance(t, str) and t.strip() for t in texts) or len(
        {" ".join(t.casefold().split()) for t in texts}
    ) != len(texts):
        raise ValueError("distinct mechanism, rival and falsifier required")
    allowed = {
        (str(c["object_id"]), c["content_digest"])
        for c in context.get("research_intelligence", {}).get("citations", [])
    }
    cited = {
        d
        for key, d in zip(
            candidate["evidence_object_ids"], candidate["evidence_digests"], strict=True
        )
        if isinstance(d, str) and (str(key), d) in allowed
    }
    if not cited:
        raise ValueError("candidate evidence outside supplied citations")
    if investigation:
        mechanism_ids = {
            obj for window in investigation["roles"]["mechanism"]
            for obj in investigation["window_objects"][window]
        }
        pairs = set(zip(candidate["evidence_object_ids"],candidate["evidence_digests"],strict=True))
        if not pairs <= allowed or not any(obj in mechanism_ids for obj, _ in pairs):
            raise ValueError("investigated candidate requires bound mechanism evidence")
    seen = set()
    for choice in contrast.decisions:
        if choice.classification == "retained_requirement":
            raise ValueError("new proposals cannot self-declare frozen requirements")
        if (
            choice.classification == "empirical_assumption"
            and not choice.evidence_digests
        ):
            raise ValueError("empirical assumption needs replayable evidence")
        if not set(choice.evidence_digests) <= cited:
            raise ValueError(
                "assumption cites evidence outside candidate and supplied citations"
            )
        if (
            len(choice.justification.strip()) < 20
            or len(choice.limitations.strip()) < 20
            or not all(a.strip() for a in choice.alternatives)
        ):
            raise ValueError(
                "substantive justification, alternatives and limitations required"
            )
        for path in choice.paths:
            if path not in values or path in seen:
                raise ValueError("duplicate or unknown assumption path")
            seen.add(path)
    if seen != set(values):
        raise ValueError(
            "unclassified choices: " + ", ".join(sorted(values.keys() - seen))
        )
    record = {
        "version": 1,
        "scope": "initial_proposal_only",
        "question": question,
        "contrast": contrast.model_dump(mode="json"),
        "values": values,
        "mechanism": mechanism,
        "rival": rival,
        "falsifier": falsifier,
        "scientific_approval": False,
        "execution_authority": False,
        "revision_rule": "Prospective choices may change only with justification and fresh review. Preserve external constraints and frozen history.",
    }
    require_resource_budget(record)
    return {**record, "record_digest": digest(record)}
