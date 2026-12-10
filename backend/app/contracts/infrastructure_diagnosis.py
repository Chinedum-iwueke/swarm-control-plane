"""Explicit read-only infrastructure scope, shared by producer and consumer."""
import re
from pydantic import BaseModel, ConfigDict, Field, model_validator

TOOLS = {'inspect_infrastructure_source', 'inspect_diagnostic_boundary', 'propose_infrastructure_repair'}


def safe_source_path(component, path):
    roots = {'control_plane': ('worker/src/', 'worker/tests/', 'backend/app/', 'backend/tests/'),
             'bulletproof': ('src/bt/', 'scripts/', 'tests/')}
    return (isinstance(path, str) and len(path) <= 500 and component in roots
            and path.startswith(roots[component])
            and re.fullmatch(r'[A-Za-z0-9_/.-]+\.py', path) is not None
            and all(part not in {'.', '..', ''} for part in path.split('/')))


class InfrastructureDiagnosisScope(BaseModel):
    model_config = ConfigDict(extra='forbid', frozen=True)
    control_plane_commit: str = Field(pattern=r'^[a-f0-9]{40}$')
    source_files: dict[str, list[str]] = Field(min_length=1, max_length=2)

    @model_validator(mode='after')
    def paths(self):
        total = 0
        for component, paths in self.source_files.items():
            if not paths or len(paths) != len(set(paths)):
                raise ValueError('Unique explicit source paths required')
            total += len(paths)
            if any(not safe_source_path(component, path) for path in paths):
                raise ValueError('Only explicitly scoped implementation/test Python files are permitted')
        if total > 32:
            raise ValueError('Infrastructure inspection scope exceeds 32 files')
        return self


def validate_scope(scope, tools):
    if bool(set(tools) & TOOLS) != (scope is not None):
        raise ValueError('Infrastructure tools require an explicit exclusive source-bound scope')


class InfrastructureRepairProposal(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    diagnosis: str = Field(min_length=1, max_length=1000)
    component: str
    affected_paths: list[str] = Field(min_length=1, max_length=8)
    evidence_refs: list[str] = Field(min_length=1, max_length=16)
    proposed_change: str = Field(min_length=1, max_length=1000)
    regression_test: str = Field(min_length=1, max_length=1000)
    verification_plan: str = Field(min_length=1, max_length=1000)

    def check(self, scope, evidence):
        allowed = scope.source_files.get(self.component, [])
        if not set(self.affected_paths) <= set(allowed):
            raise ValueError('Repair proposal exceeds approved source scope')
        if not set(self.evidence_refs) <= set(evidence):
            raise ValueError('Repair proposal cites unavailable evidence')
        # A repair recommendation is not an observation or an accepted patch.
        return self.model_dump()

