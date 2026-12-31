"""Bounded, prospective discovery support. Not scientific or execution approval."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, model_validator

from .discovery_reasoning import PROGRAMS


class Support(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)
    grade: Literal["direct", "partial", "none"]
    basis: str = Field(min_length=5)


class GroundedInference(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)
    role: Literal["mechanism", "rival", "discriminator"]
    quote: str = Field(min_length=10, max_length=320)
    inference: str = Field(min_length=15)


class PassageAnalysis(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)
    kind: Literal["finding", "theory", "method", "proxy", "mention", "navigation", "unrelated"]
    transfer_limit: str = Field(min_length=10)
    supports: list[GroundedInference] = Field(max_length=3)


def ground_assessment(assessment, analysis, texts):
    """Verify attribution and role coverage, not the truth of a model's inference."""
    notes = TypeAdapter(dict[str, PassageAnalysis]).validate_python(analysis)
    verdict = Assessment.model_validate(assessment)
    if set(notes) != set(texts) or set(verdict.windows) != set(texts):
        raise ValueError("incomplete passage analysis")
    for label, note in notes.items():
        grade = verdict.windows[label].grade
        if note.kind in {"mention", "navigation", "unrelated"} and grade != "none":
            raise ValueError("non-evidence cannot support a scientific claim")
        if note.kind == "proxy" and grade == "direct":
            raise ValueError("proxy cannot provide direct support")
        roles = {role for role in ("mechanism", "rival", "discriminator")
                 if label in getattr(verdict, role)}
        if (len(roles) != len(note.supports) or roles != {s.role for s in note.supports}
                or (roles and grade == "none")):
            raise ValueError("unsubstantiated passage role")
        text = " ".join(texts[label].split())
        for support in note.supports:
            if len(support.quote.split()) < 3 or " ".join(support.quote.split()) not in text:
                raise ValueError("unverified passage quotation")
    return {label: note.model_dump() for label, note in notes.items()}


class Assessment(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)
    windows: dict[str, Support]
    mechanism: list[str]
    rival: list[str]
    discriminator: list[str]
    limitation: str = Field(min_length=10)


class GapPlan(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)
    target: Literal["mechanism", "rival", "discriminator", "counterevidence"]
    strategy: Literal["terminology", "measurement", "replication", "boundary", "alternative"]
    missing: str = Field(min_length=12, max_length=500)
    expected_observation: str = Field(min_length=12, max_length=500)


class MissingInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)
    input_name: str = Field(min_length=1, max_length=160)
    purpose: Literal["prediction", "mandatory_control", "mandatory_requirement",
                     "causal_identification", "optional_robustness"]
    impact: str = Field(min_length=20, max_length=500)
    response: str = Field(min_length=20, max_length=500)


class Challenge(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)
    window: str
    quote: str = Field(min_length=10, max_length=320)
    conflict: str = Field(min_length=15, max_length=500)
    dependency: MissingInput | None = None
    # Optional only for replay of assessments created before disposition v1.
    kind: Literal["competing_prediction", "transfer_limit", "measurement_confound",
                  "missing_data", "fatal_contradiction"] | None = None


class DispositionProposal(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)
    recommendation: Literal["specify", "explore", "defer", "await_data", "reject"]
    rationale: str = Field(min_length=20, max_length=500)
    observable: str = Field(min_length=12, max_length=600)
    control: str = Field(min_length=12, max_length=500)
    identification_limit: str = Field(min_length=15, max_length=500)


def apply_disposition(summary, proposal, *, missing_input_policy=None):
    """Choose a specification path, never grant scientific or execution approval."""
    decision = DispositionProposal.model_validate(proposal)
    challenges = [
        {"role": role, "window": item["window"], "kind": item.get("kind"),
         "conflict": item["conflict"],
         **({"dependency": item["dependency"]} if "dependency" in item else {})}
        for role, claim in summary["claims"].items() for item in claim["contrary"]
    ]
    kinds = {item["kind"] for item in challenges}
    if None in kinds:
        raise ValueError("unclassified scientific objection")
    if missing_input_policy not in (None, "purpose-v1"):
        raise ValueError("invalid missing input policy")
    blocked = False
    for item in challenges:
        missing = item["kind"] == "missing_data"
        if ("dependency" in item) != (missing and missing_input_policy == "purpose-v1"):
            raise ValueError("invalid missing input dependency")
        if missing:
            # Older receipts cannot establish that a missing input was optional.
            blocked |= not missing_input_policy or MissingInput.model_validate(
                item["dependency"]).purpose not in {"causal_identification", "optional_robustness"}
    action = decision.recommendation
    base = summary["status"]
    if "fatal_contradiction" in kinds or action == "reject":
        action = "reject"
    elif blocked or action == "await_data":
        action = "await_data"
    elif base == "insufficient" or action == "defer":
        action = "defer"
    elif kinds or base == "partial":
        action = "explore"

    if action == "explore":
        summary["status"] = "partial"
        summary["research_track"] = ("empirical_exploratory" if summary.get("empirical_origin")
                                     else "predictive_exploratory")
    elif action != "specify":
        summary["status"] = "insufficient"
        summary["research_track"] = "contested" if challenges else "deferred"
    summary["disposition"] = {
        **decision.model_dump(), "version": 1, "action": action,
        **({"missing_input_policy": missing_input_policy} if missing_input_policy else {}),
        "evidence_status": base, "challenges": challenges,
        "claim_scope": "prediction_only", "independent_review_required": True,
    }


class Claim(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)
    proposition: str = Field(min_length=12, max_length=600)
    scope: str = Field(min_length=10, max_length=500)
    transfer: str = Field(min_length=10, max_length=500)
    gap: str = Field(min_length=5, max_length=500)
    contrary: list[Challenge] = Field(max_length=4)


def map_claims(summary, claims, texts, *, classified=False):
    """Use verified role assignments, never a second self-reported support list."""
    parsed = TypeAdapter(dict[str, Claim]).validate_python(claims)
    if set(parsed) != set(summary["roles"]):
        raise ValueError("incomplete scientific claim map")
    if len({" ".join(v.proposition.casefold().split()) for v in parsed.values()}) != 3:
        raise ValueError("indistinguishable claims")
    conflicts = []
    mapped = {}
    for role, claim in parsed.items():
        for objection in claim.contrary:
            text = texts.get(objection.window, "")
            kind = summary["passage_analysis"].get(objection.window, {}).get("kind")
            if (kind in {"mention", "navigation", "unrelated"}
                    or len(objection.quote.split()) < 3
                    or " ".join(objection.quote.split()) not in " ".join(text.split())):
                raise ValueError("unverified contrary evidence")
            conflicts.append(role)
        mapped[role] = {**claim.model_dump(exclude_none=True), "support": summary["roles"][role]}
    track = {"supported": "literature_supported", "partial": "partial_support",
             "insufficient": "exploratory_lead"}[summary["status"]]
    if conflicts and not classified:
        track = "contested"
        summary["status"] = "insufficient"
    summary.update(claims=mapped, research_track=track,
                   unresolved_conflicts=sorted(set(conflicts)))


class Reference(BaseModel):
    model_config = ConfigDict(extra="forbid")
    object: str = Field(pattern=r"^[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}$")
    digest: str = Field(pattern=r"^[a-f0-9]{64}$")


class Investigation(BaseModel):
    """Prospective, mandate-bound receipt. No caller-supplied source text."""

    model_config = ConfigDict(extra="forbid")
    program: str
    question: str = Field(min_length=20, max_length=1000)
    corpus: str = Field(pattern=r"^[a-f0-9]{64}$")
    epoch: int = Field(ge=0)
    trace_digest: str = Field(pattern=r"^[a-f0-9]{64}$")
    windows: dict[str, list[Reference]] = Field(min_length=1, max_length=4)
    assessment: Assessment

    @model_validator(mode="after")
    def valid(self):
        if set(self.windows) - {"W1", "W2", "W3", "W4"} or any(
            not 1 <= len(refs) <= 4 or len({r.object for r in refs}) != len(refs)
            for refs in self.windows.values()
        ):
            raise ValueError("invalid reading windows")
        qualify(self.program, self.windows, self.assessment)
        return self


def qualify(program, available, assessment):
    if program not in PROGRAMS:
        raise ValueError("unregistered discovery program")
    verdict = Assessment.model_validate(assessment)
    if set(verdict.windows) != set(available):
        raise ValueError("incomplete window assessment")
    roles = {}
    for role in ("mechanism", "rival", "discriminator"):
        ids = getattr(verdict, role)
        if len(ids) != len(set(ids)) or not set(ids) <= set(available):
            raise ValueError("unbound support")
        roles[role] = [k for k in ids if verdict.windows[k].grade != "none"]
    direct = any(verdict.windows[k].grade == "direct" for k in roles["mechanism"])
    status = (
        "insufficient"
        if not roles["mechanism"]
        else "supported"
        if direct and all(roles.values())
        else "partial"
    )
    return {
        "program": program,
        "roles": roles,
        "status": status,
        "limitation": verdict.limitation,
        "missing": [role for role, ids in roles.items() if not ids],
        "direct_mechanism": direct,
        "scientific_approval": False,
        "execution_authority": False,
    }
