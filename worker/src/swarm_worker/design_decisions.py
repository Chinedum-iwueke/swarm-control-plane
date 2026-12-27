"""Pre-freeze design accountability. A rationale is not scientific acceptance."""
from copy import deepcopy
from typing import Annotated, Literal
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter
from .scientific_definitions import digest, require_resource_budget


class DesignDecision(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    paths: list[str] = Field(min_length=1)
    classification: Literal["proposed_design_choice", "empirical_assumption", "retained_requirement"]
    justification: str = Field(min_length=20)
    alternatives: list[Annotated[str, Field(min_length=1)]] = Field(min_length=1)
    evidence_digests: list[Annotated[str, Field(pattern="^[a-f0-9]{64}$")]]
    limitations: str = Field(min_length=20)


def decision_schema():
    return {"type": "array", "minItems": 1, "maxItems": 128, "items": {
        "type": "object", "additionalProperties": False,
        "required": ["paths", "classification", "justification", "alternatives", "evidence_digests", "limitations"],
        "properties": {
            "paths": {"type": "array", "minItems": 1, "items": {"type": "string"}},
            "classification": {"type": "string", "enum": ["proposed_design_choice", "empirical_assumption", "retained_requirement"]},
            "justification": {"type": "string", "minLength": 20},
            "alternatives": {"type": "array", "minItems": 1, "items": {"type": "string", "minLength": 1}},
            "evidence_digests": {"type": "array", "items": {"type": "string", "pattern": "^[a-f0-9]{64}$"}},
            "limitations": {"type": "string", "minLength": 20},
        }}}


def bind_decisions(plan, decisions, evidence_digests, retained=None):
    """Cover every scientific field, bind exact values, and disallow invented authority."""
    decisions = [d.model_dump() for d in TypeAdapter(
        Annotated[list[DesignDecision], Field(min_length=1, max_length=128)]).validate_python(decisions)]
    values = {f"{section}.{key}": value
              for section in ("scientific_requirements", "scientific_specification")
              for key, value in (plan.get(section) or {}).items()
              if key not in {"schema_version", "basis_digest"}}
    old = {f"{section}.{key}": value
           for section in ("scientific_requirements", "scientific_specification")
           for key, value in (retained or {}).get(section, {}).items()}
    if not values:
        raise ValueError("Design decisions need complete scientific documents")
    # Report the whole coverage failure in one pass. Never echo arbitrary model
    # strings into a diagnostic which can enter the next correction prompt.
    seen, duplicates, unknown = set(), set(), []
    for i, item in enumerate(decisions):
        for j, path in enumerate(item["paths"]):
            if path not in values:
                unknown.append(f"decisions[{i}].paths[{j}]")
            elif path in seen:
                duplicates.add(path)
            else:
                seen.add(path)
    defects = []
    for label, items in (("duplicate", sorted(duplicates)), ("unknown", unknown),
                         ("missing", sorted(set(values) - seen))):
        if items:
            extra = f" (+{len(items) - 5} more)" if len(items) > 5 else ""
            defects.append(label + ": " + ", ".join(items[:5]) + extra)
    if defects:
        reason = ("Design decisions omit scientific definitions" if seen != set(values)
                  else "Design decisions have duplicate or unknown definition paths")
        raise ValueError(reason + "; " + "; ".join(defects))
    records = []
    for item in decisions:
        paths = item["paths"]
        if not set(item["evidence_digests"]).issubset(evidence_digests):
            raise ValueError("Design decision cites evidence outside supplied context")
        if item["classification"] == "empirical_assumption" and not item["evidence_digests"]:
            raise ValueError("Empirical assumptions need evidence, not invented observations")
        if item["classification"] == "retained_requirement" and any(
                p not in old or digest(values[p]) != digest(old[p]) for p in paths):
            raise ValueError("A model cannot declare a new choice to be a retained requirement")
        records.append({**deepcopy(item), "value_digests": {p: digest(values[p]) for p in paths}})
    result = dict(schema_version="prospective-design-decisions-v1", decisions=records,
        scientific_approval=False, execution_authority=False,
        revision_policy="Proposed choices require justification and fresh independent review within current authority. Frozen history and external requirements cannot be silently amended.")
    require_resource_budget(result)
    return {**result, "record_digest": digest(result)}
