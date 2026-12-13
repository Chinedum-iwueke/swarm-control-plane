"""Frozen method-design work; readiness never implies scientific acceptance."""
from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator
from app.contracts.infrastructure_diagnosis import InfrastructureDiagnosisScope, validate_scope

from app.services.graph import digest_document as canonical_digest
from pydantic import field_validator
import json


def bounded(value, maximum=1048576):
    if len(json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()) > maximum:
        raise ValueError('method contract exceeds bound')


class MethodEpisodePolicy(BaseModel):
    model_config = ConfigDict(extra='forbid', frozen=True)
    version: Literal[1] = 1
    deadline_only: bool = Field(default=False, strict=True, exclude_if=lambda value: not value)
    max_repairs: int | None = Field(default=2, ge=0, le=4)
    max_model_calls: int | None = Field(default=3, ge=0, le=32)
    max_tool_calls: int | None = Field(default=4, ge=1, le=12)
    max_work_units: int | None = Field(default=1000000, ge=1, le=10000000)
    tool_work_limit: int = Field(default=250000, ge=1, le=10000000)
    max_duration_seconds: int = Field(default=1800, ge=1, le=7200)
    max_context_bytes: int = Field(default=48000, ge=1024, le=262144)
    allowed_method_fields: list[str] = Field(min_length=1, max_length=20)
    investigation_tools: list[str] = Field(default_factory=list, max_length=12, exclude_if=lambda value: not value)
    reconsider_escalation: bool = Field(default=False, strict=True, exclude_if=lambda value: not value)
    investigation_only: bool = Field(default=False, strict=True, exclude_if=lambda value: not value)
    author_continuity: Literal['reconstructed', 'session'] = Field(
        default='reconstructed', exclude_if=lambda value: value == 'reconstructed')
    evidence_processing: Literal['inline', 'staged'] = Field(
        default='inline', exclude_if=lambda value: value == 'inline')

    @model_validator(mode='after')
    def processing_mode(self):
        caps = (self.max_repairs, self.max_model_calls, self.max_tool_calls, self.max_work_units)
        if self.deadline_only:
            if (any(v is not None for v in caps) or self.investigation_only
                    or self.evidence_processing != 'staged'):
                raise ValueError('Deadline-only recovery requires staged correction with explicit null caps')
        elif None in caps:
            raise ValueError('Counted recovery requires all caps')
        if self.evidence_processing == 'inline' and self.max_model_calls > 8:
            raise ValueError('Inline method episodes retain their eight-call ceiling')
        if self.evidence_processing == 'staged' and self.author_continuity != 'reconstructed':
            raise ValueError('Staged evidence requires reconstructed, separately charged calls')
        return self

    @field_validator('allowed_method_fields', 'investigation_tools')
    @classmethod
    def fields(cls, values):
        if len(values) != len(set(values)) or any(not v.isidentifier() for v in values):
            raise ValueError('unique explicit method fields required')
        return values


class EvidenceRetrievalScope(BaseModel):
    model_config = ConfigDict(extra='forbid', frozen=True)
    project: str = Field(pattern=r'^[a-z][a-z0-9._-]{0,99}$')
    max_access_class: Literal['public', 'internal'] = 'public'
    max_results: int = Field(default=3, ge=1, le=5)
    max_excerpt_chars: int = Field(default=2000, ge=200, le=4000)
    include_parent_context: bool = Field(default=False, strict=True, exclude_if=lambda value: not value)
    scientific_types: list[Literal['section', 'paragraph', 'table', 'figure', 'equation', 'citation', 'note']] = Field(
        default_factory=list, max_length=7, exclude_if=lambda value: not value)


class MethodTaskContract(BaseModel):
    model_config = ConfigDict(extra='forbid')
    repository: Literal['bulletproof_bt']
    workflow: Literal['alpha-method-design']
    base_ref: str = Field(pattern=r'^[a-f0-9]{40}$')
    candidate_id: UUID
    candidate_digest: str = Field(pattern=r'^[a-f0-9]{64}$')
    mandate_id: UUID
    mandate_digest: str = Field(pattern=r'^[a-f0-9]{64}$')
    valid_until: datetime
    proposal: dict
    requirements: dict[str, str] = Field(min_length=1, max_length=64)
    evidence_catalog: dict[str, dict] = Field(min_length=1)
    dependencies: dict[str, str] = Field(min_length=1, max_length=32)
    findings_digest: str = Field(pattern=r'^[a-f0-9]{64}$')
    reading_carry: dict | None = Field(default=None, exclude_if=lambda value: value is None)
    policy: MethodEpisodePolicy
    investigation_obligations: list[dict[str, str]] = Field(default_factory=list, max_length=64, exclude_if=lambda value: not value)
    infrastructure_diagnosis: InfrastructureDiagnosisScope | None = Field(
        default=None, exclude_if=lambda value: value is None)
    retrieval_scope: EvidenceRetrievalScope | None = Field(default=None, exclude_if=lambda value: value is None)
    reasoning_effort: Literal['low', 'medium', 'high', 'xhigh'] | None = Field(
        default=None, exclude_if=lambda value: value is None)
    diagnostic: Literal['design_adequacy_v1', 'requirements_feasibility_v1']
    authority: Literal['method_design_no_execution']

    @model_validator(mode='after')
    def exact(self):
        from app.contracts.recovery_investigation import catalog
        catalog(self.policy.investigation_tools)
        validate_scope(self.infrastructure_diagnosis, self.policy.investigation_tools)
        if self.policy.investigation_only and (
                self.policy.max_repairs != 0 or not self.policy.investigation_tools):
            raise ValueError('Read-only investigation requires zero repairs and explicit tools')
        from app.contracts.investigation_capabilities import preflight
        preflight(self.model_dump(mode='json'))
        if ('search_evidence' in self.policy.investigation_tools) != (self.retrieval_scope is not None):
            raise ValueError('Evidence search requires an explicit, exclusive retrieval scope')
        if self.valid_until.tzinfo is None:
            raise ValueError('timezone-aware authority expiry required')
        if set(self.proposal) != {'scientific_identity', 'support_minima', 'method'}:
            raise ValueError('frozen scientific identity and support minima required')
        if any(not isinstance(v, dict) for v in self.proposal.values()):
            raise ValueError('proposal sections must be objects')
        from app.contracts.method_evidence import validate_catalog
        validate_catalog(self.evidence_catalog)
        from app.contracts.design_choice_revision import validate_revision
        validate_revision(self.model_dump(mode='json'))
        from app.contracts.method_initial_investigation import initial_findings
        initial_findings(self.model_dump(mode='json'), canonical_digest)
        import re
        if any(not re.fullmatch('[a-f0-9]{64}', v) for v in self.dependencies.values()):
            raise ValueError('dependencies must be immutable digests')
        # The estimand belongs to the frozen question, not to method repair.
        if self.diagnostic == 'requirements_feasibility_v1':
            from app.contracts.requirements_repair import REPAIR_FIELDS, diagnostic_payload
            if not set(self.policy.allowed_method_fields) <= REPAIR_FIELDS:
                raise ValueError('Unsupported requirements repair scope')
            diagnostic_payload(self.proposal, self.evidence_catalog, self.dependencies, self.base_ref, canonical_digest)
            bounded(self.proposal)
            for document in self.evidence_catalog.values():
                bounded(document)
            from app.contracts.method_result_transport import EXPANDED_LIMIT
            bounded(self.model_dump(mode='json'), EXPANDED_LIMIT)
            return self
        allowed = {'estimator_id', 'meaningful_effect', 'dependence_assumptions',
                   'multiplicity', 'eligibility_policy', 'undefined_replicate_policy', 'calibration', 'calibration_design', 'assurance'}
        if not set(self.policy.allowed_method_fields) <= allowed:
            raise ValueError('unsupported design repair scope')
        method = self.proposal['method']
        if ('experiment' in method) != ('calibration_design' in method):
            raise ValueError('Structured calibration requires both experiment and calibration_design')
        if 'calibration_design' in self.policy.allowed_method_fields and 'experiment' not in method:
            raise ValueError('Calibration design repair requires a frozen experiment')
        if (method.get('schema_version') not in {'design-adequacy-contract-v1', 'design-adequacy-contract-v2'}
                or not isinstance(method.get('estimand'), str) or not method['estimand'].strip()):
            raise ValueError('frozen native design identity required')
        if method['schema_version'] == 'design-adequacy-contract-v2':
            assurance = method.get('assurance', {})
            if (not isinstance(assurance, dict) or not assurance.get('required_outputs')
                    or not isinstance(assurance.get('workload'), dict)
                    or not assurance['workload'].get('caps') or 'experiment' not in method):
                raise ValueError('V2 requires frozen output obligations, resource caps and experiment')
            outputs, caps = assurance['required_outputs'], assurance['workload']['caps']
            if (not isinstance(outputs, list) or not 1 <= len(outputs) <= 128
                    or any(not isinstance(v, str) or not re.fullmatch('[a-zA-Z][a-zA-Z0-9_]{0,79}', v) for v in outputs)
                    or len(set(outputs)) != len(outputs)
                    or not isinstance(caps, dict) or not 1 <= len(caps) <= 16
                    or any(not isinstance(k, str) or not re.fullmatch('[a-z][a-z0-9_]{0,79}', k)
                           or type(v) is not int or not 1 <= v <= 10**15 for k, v in caps.items())
                    or not isinstance(method.get('calibration'), dict)
                    or type(method['calibration'].get('max_work_units')) is not int
                    or caps.get('statistic_evaluation') != method['calibration']['max_work_units']):
                raise ValueError('Invalid frozen assurance outputs or resource caps')
        elif 'assurance' in method or 'assurance' in self.policy.allowed_method_fields:
            raise ValueError('Assurance requires an explicitly approved V2 successor')
        amendment_digest = self.dependencies.get('prospective_budget_amendment')
        if amendment_digest is not None:
            amendment = self.evidence_catalog.get(amendment_digest, {})
            if (method.get('schema_version') != 'design-adequacy-contract-v2'
                    or amendment.get('schema_version') != 'method-budget-amendment-v1'
                    or amendment.get('mandate_digest') != self.mandate_digest
                    or amendment.get('execution_authority') is not False
                    or amendment.get('prospective_caps') != method['assurance']['workload']['caps']):
                raise ValueError('Budget amendment must bind the exact initial frozen caps and mandate')
            parent_digest = amendment.get('parent_proposal_digest')
            if not isinstance(parent_digest, str) or not re.fullmatch('[a-f0-9]{64}', parent_digest):
                raise ValueError('Budget amendment requires immutable parent proposal provenance')
        bounded(self.proposal)
        for document in self.evidence_catalog.values():
            bounded(document)
        from app.contracts.method_result_transport import EXPANDED_LIMIT
        bounded(self.model_dump(mode='json'), EXPANDED_LIMIT)
        return self
