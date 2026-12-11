"""Versioned stage orientation and delivery audit, not new scientific authority."""
import hashlib
import json
import re
from pathlib import Path


STAGES = {
    'intelligence': 'Ground mechanisms in attributable evidence and report data/capability gaps.',
    'hypothesis': 'Produce a falsifiable question using admitted inputs; distinguish requirements, proposed choices and empirical claims.',
    'representation': 'Specify causal feature timing, history, alignment, missing-data behavior and available inputs.',
    'method': 'Define computable estimands, estimators, controls, uncertainty and decision procedures; justify choices and check dependencies and workload before review.',
    'engineering': 'Implement the accepted method as runner-compatible YAML and strategy code with focused tests, causal state and declared logging.',
    'review': 'Check the complete current stage contract against original evidence; distinguish historical definitions and do not demand later-stage observations unless explicitly required.',
    'execution': 'Consume qualified, source-bound artifacts; preserve per-variant terminal outcomes, provenance and BT-009 publication evidence.',
}


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()).hexdigest()


def trace_artifacts(workspace):
    return sorted(path.relative_to(workspace.plan.attempt_directory).as_posix()
                  for path in workspace.artifacts.rglob('*.downstream-delivery.json')
                  if path.is_file() and not path.is_symlink())


def deliver(prompt, workspace, *, stage, name, binding=None, output_schema=None, consumer=None):
    """Persist exactly what was supplied, not a claim it was understood or accepted."""
    if stage not in STAGES or not re.fullmatch(r'[a-zA-Z0-9_-]+', name):
        raise ValueError('Unknown downstream contract stage or unsafe trace name')
    if output_schema is not None and (not isinstance(output_schema, dict) or not consumer):
        raise ValueError('Structured output requires its consuming validator identity')
    expectation = {
        'mode': 'structured_json' if output_schema is not None else 'task_bound_artifacts',
        'consumer': consumer or 'approved_task_contract_and_native_validation',
        'output_schema_digest': digest(output_schema) if output_schema is not None else None,
        'required_top_level_fields': sorted(output_schema.get('required', [])) if output_schema is not None else [],
        'semantics': 'Schema compliance is necessary, not scientific acceptance. Follow the complete approved definitions and stage-specific checks; later review and execution authority remain separate.',
    }
    contract = {
        'schema_version': 'downstream-deliverable-v2',
        'contract_implementation_sha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        'workspace_source_commit': workspace.plan.resolved_base_commit,
        'workspace_repository': workspace.plan.repository,
        'binding': binding or {},
        'stage': stage, 'stage_obligation': STAGES[stage],
        'output_expectation': expectation,
        'lifecycle': STAGES,
        'final_deliverable': 'Accepted scientific specification, runnable hypothesis YAML and native strategy implementation, tests, declared per-variant logs and terminal artifacts, followed by governed execution and BT-009 evidence.',
        'precedence': 'The approved task contract, current accepted definitions and bound native schemas are authoritative. This orientation adds no requirements or authority. Do not invent missing facts, weaken frozen requirements or infer execution permission.',
        'repair': 'Check definitions and dependencies before handoff. Revise only authorized design choices with justification; report unavailable data, contradictory requirements or exhausted capacity explicitly.',
        'examples': [],
        'example_policy': 'No examples injected in this increment. Historical implementations are not proof of current compatibility.',
        'execution_authority': False,
    }
    supplied = 'DOWNSTREAM DELIVERABLE ORIENTATION (not additional authority):\n' + json.dumps(contract, sort_keys=True) + '\n\n' + prompt
    trace = {'schema_version': 'downstream-delivery-trace-v2', 'contract': contract,
             'output_schema': output_schema,
             'contract_digest': digest(contract), 'task_id': str(workspace.plan.task_id),
             'attempt': workspace.plan.attempt_number, 'call': name,
             'input_prompt_sha256': hashlib.sha256(prompt.encode()).hexdigest(),
             'delivered_prompt_sha256': hashlib.sha256(supplied.encode()).hexdigest(),
             'qualification': 'Prepared for invocation; not proof of execution, comprehension or acceptance.'}
    path = workspace.artifacts / (name + '.downstream-delivery.json')
    if path.is_symlink():
        raise ValueError('Delivery trace must not be a symbolic link')
    with path.open('x', encoding='utf-8') as stream:
        json.dump(trace, stream, sort_keys=True)
    path.chmod(0o600)
    return supplied
