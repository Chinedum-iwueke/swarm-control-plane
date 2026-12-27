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
