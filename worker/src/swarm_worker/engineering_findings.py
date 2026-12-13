"""Engineering observations are evidence for investigation, never scientific decisions."""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Finding(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    kind: Literal['method', 'runtime', 'data', 'authority', 'implementation']
    field: str = Field(pattern=r'^[a-zA-Z_][a-zA-Z_0-9]{0,79}$')
    quote: str = Field(min_length=8, max_length=240)
    observed: str = Field(min_length=8, max_length=500)
    verification: str = Field(min_length=8, max_length=300)


class AuthorOutcome(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    outcome: Literal['implemented', 'partial', 'blocked']
    findings: list[Finding] = Field(max_length=8)

    @model_validator(mode='after')
    def consistent(self):
        if bool(self.findings) != (self.outcome != 'implemented'):
            raise ValueError('Report all blockers, or explicitly declare implementation')
        return self


def classify(report, packet):
    outcome = AuthorOutcome.model_validate(report)
    method = packet['proposal']['method']
    owners = set()
    for item in outcome.findings:
        definition = method.get(item.field)
        if not isinstance(definition, str) or item.quote not in definition:
            raise ValueError('Finding not grounded in current method')
        owners.add(item.kind)
    return next((owner for owner in ('authority', 'runtime', 'data', 'method', 'implementation')
                 if owner in owners), 'implemented')


def unresolved(catalog, proposal, digest):
    """Only a change to the cited field can send that finding for fresh verification."""
    pending = []
    for ref, report in catalog.items():
        if report.get("schema_version") != "engineering-feedback-v1":
            continue
        feedback = report["feedback"]
        if digest(report) != ref:
            raise ValueError("Engineering feedback custody mismatch")
        for item in feedback["report"]["findings"]:
            field = item["field"]
            if item["kind"] != "method":
                continue
            if field not in proposal["method"] or digest(proposal["method"][field]) == feedback["field_digests"][field]:
                pending.append(dict(requirement_ref=field, evidence_digest=ref,
                                    message=item["observed"], verification=item["verification"]))
    return pending
