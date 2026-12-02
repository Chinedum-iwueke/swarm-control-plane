"""An assessment of an author claim, never method acceptance or restart authority."""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


ASSESSMENT_CHECKS = frozenset({
    'authority_boundary', 'remaining_capacity', 'scientific_support', 'permitted_alternatives',
})


class MethodEscalationAssessment(BaseModel):
    model_config = ConfigDict(extra='forbid')
    schema_version: Literal['method-escalation-assessment-v1'] = 'method-escalation-assessment-v1'
    packet_digest: str = Field(pattern=r'^[a-f0-9]{64}$')
    escalation_digest: str = Field(pattern=r'^[a-f0-9]{64}$')
    decision: Literal['confirm_deferral', 'repair_path_identified', 'insufficient_evidence']
    check_evidence: dict[str, list[str]] = Field(min_length=4, max_length=4)
    rationale: str = Field(min_length=20, max_length=4000)
    recommended_next_action: str = Field(min_length=20, max_length=4000)
    scientific_approval: Literal[False] = False
    execution_authority: Literal[False] = False


def validate_escalation_assessment(assessment, packet, digest):
    """Validate binding only; routing must separately verify independence/authority.

    The caller must construct the packet from a verified terminal method result.
    A repair recommendation is advisory and cannot reopen that closed episode.
    """
    expected = {'schema_version', 'task_id', 'result_digest', 'source_commit',
                'proposal', 'escalation', 'findings', 'policy', 'accounting', 'evidence',
                'requirements', 'dependencies',
                'scientific_approval', 'execution_authority'}
    if (set(packet) != expected
            or packet['schema_version'] != 'method-escalation-assessment-packet-v1'
            or packet['scientific_approval'] is not False
            or packet['execution_authority'] is not False
            or packet['escalation'].get('action') != 'escalate'):
        raise ValueError('Exact non-authorizing escalation packet required')
    if (assessment.packet_digest != digest(packet)
            or assessment.escalation_digest != digest(packet['escalation'])
            or set(assessment.check_evidence) != ASSESSMENT_CHECKS):
        raise ValueError('Assessment must cover the exact claim and all required checks')
    evidence = packet['evidence']
    if not evidence or any(digest(document) != ref for ref, document in evidence.items()):
        raise ValueError('Escalation assessment evidence digest mismatch')
    for refs in assessment.check_evidence.values():
        if (not refs or len(refs) > 16 or len(refs) != len(set(refs))
                or not set(refs) <= set(evidence)):
            raise ValueError('Every assessment check requires retained evidence')
