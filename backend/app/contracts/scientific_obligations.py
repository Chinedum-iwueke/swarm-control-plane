"""SCI-001..004: deterministic probes plus independent semantic obligations.

Mirrored in worker and control plane. This is not a parser for arbitrary science.
An unrecognised operation still requires a definition-level adversarial review.
"""
import json
import math
import re

from pydantic import BaseModel, ConfigDict, Field
from typing import Annotated, Literal

KEY = 'scientific_completeness_v1'
RULE = ('Resolve every obligation against the current proposal, including computations not '
        'recognized by automated probes. Try two competing implementations and give a '
        'counterexample or explain equivalence. Reject all unresolved pre-engineering choices. '
        'For UTC hour controls explicitly bind utc_hour := hour_utc(<timestamp>) in an '
        'authorized definition, using bucket_start or decision_at only if justified. '
        'For additional computed variables declare direct dependencies alongside prose as '
        '[[sci:name <- field_name,other_name]] using method fields or other declared names. '
        'Never redefine a frozen control. Escalate incompatible semantics.')

# Each trigger adds a separate check, not a claim that prose proves correctness.
TOPICS = {
    'clock': (r'\butc[-_ ]hour\b|\bhour[-_ ]of[-_ ]day\b', 'Which instant supplies the hour, including midnight rollover?'),
    'liquidity': (r'\blog1p\b', 'Define input domain, units, precision, exceptional values and serialization.'),
    'matching': (r'\b(?:caliper|matching|matched)\b', 'Resolve equality at the boundary, rounding, ties and reuse.'),
    'factorization': (r'\b(?:qr|ols|regression)\b', 'Check column order, rank, reference levels and solver failure.'),
    'history': (r'\b(?:lagged|rolling|prior.only|warmup)\b', 'Check window endpoints, availability, gaps and leakage.'),
    'randomness': (r'\b(?:bootstrap|resampling|monte carlo)\b', 'Bind streams, iteration order, bounds, retries and failure outcomes.'),
    'precision': (r'\b(?:binary64|ulp|rounding|serialization)\b', 'Construct a boundary value and check rounding and replay identity.'),
}


def declared_dependencies(method, nodes, issues):
    """Bind declared intermediate quantities without evaluating arbitrary equations."""
    declarations = {}
    name = r'[A-Za-z_][A-Za-z0-9_]{0,63}'
    syntax = re.compile(r'\[\[sci:(' + name + r')\s*<-\s*(' + name + r'(?:\s*,\s*' + name + r')*)\s*\]\]')
    for field, text in sorted(method.items()):
        if not isinstance(text, str) or 'definition.' + field not in nodes:
            continue
        matches = syntax.findall(text)
        if len(matches) != text.count('[[sci:'):
            issues.append('Malformed scientific dependency in ' + field)
        for symbol, raw in matches:
            if symbol in declarations or symbol in method:
                issues.append('Duplicate or shadowed scientific name: ' + symbol)
            declarations[symbol] = field, [dep.strip() for dep in raw.split(',')]
    for symbol, (field, names) in declarations.items():
        links = [('definition.' if dep in method else 'variable.') + dep for dep in names]
        nodes['variable.' + symbol] = dict(fields=[field], requires=links,
            test='Reconstruct this intermediate from the declared inputs and verify availability and units.')
    try:
        closure(nodes, {k: v['requires'] for k, v in nodes.items()})
    except ValueError as exc:
        issues.append(str(exc))


def inventory(proposal):
    method = proposal['method']
    nodes = {}
    issues = []
    for field in sorted(method):
        if field == 'schema_version' or field.endswith('_digest'):
            continue
        nodes['definition.' + field] = dict(fields=[field], requires=[],
            test='Resolve all symbols, input sources, boundary cases and computational choices.')
    for topic, (pattern, question) in TOPICS.items():
        fields = sorted(k for k, value in method.items() if 'definition.' + k in nodes
                        and re.search(pattern, str(value), re.I))
        if fields:
            nodes[topic] = dict(fields=fields, requires=['definition.' + k for k in fields], test=question)
    if 'clock' in nodes:
        # Operational bindings are declarations, never inferred from bar labels.
        choices = set()
        for key, value in sorted(method.items()):
            if not isinstance(value, str):
                continue
            matches = re.findall(r'\butc_hour\s*:=\s*hour_utc\(\s*([a-zA-Z_]\w*)\s*\)', value)
            if len(matches) != len(re.findall(r'\butc_hour\s*:=', value)):
                issues.append('clock: malformed hour declaration in ' + key)
            if matches:
                choices.update(matches)
                if key not in nodes['clock']['fields']:
                    nodes['clock']['fields'].append(key)
                    nodes['clock']['requires'].append('definition.' + key)
        if len(choices) != 1 or not choices <= {'bucket_start', 'decision_at'}:
            issues.append('clock: missing, conflicting or unsupported UTC hour binding. ' + RULE)
        else:
            nodes['clock']['operation'] = 'hour:' + next(iter(choices))
    for i, item in enumerate(method.get('quantile_support_plan', [])):
        policy = item['threshold_policy']
        nodes[f'threshold.{i}'] = dict(fields=['quantile_support_plan', 'threshold_rule'],
            requires=['definition.quantile_support_plan', 'definition.threshold_rule'],
            test=f"Verify {item['gate']} / {item['partition']} / q={item['quantile']}, equality and both sides.",
            operation=policy)
    if 'liquidity' in nodes:
        nodes['liquidity']['operation'] = 'log1p'
    if 'factorization' in nodes:
        nodes['factorization']['operation'] = 'rank'
    if 'precision' in nodes:
        nodes['precision']['operation'] = 'rounding'
    declared_dependencies(method, nodes, issues)
    if not nodes or len(nodes) > 64:
        issues.append('Scientific inventory outside supported review capacity (1..64); retain and escalate, never omit checks.')
    return nodes, issues


def probe(operation):
    """Return a public synthetic challenge and its private-to-validator expected values."""
    if operation.startswith('hour:'):
        rows = [{'bucket_start': '2026-01-01T23:00:00Z', 'decision_at': '2026-01-02T00:00:00Z'},
                {'bucket_start': '2026-01-02T13:00:00Z', 'decision_at': '2026-01-02T14:00:00Z'}]
        from datetime import datetime
        return rows, [datetime.fromisoformat(row[operation.split(':')[1]]).hour for row in rows]
    if operation == 'log1p':
        return 'log1p of [0, 1, 3], decimal values within 1e-10', [math.log1p(x) for x in (0, 1, 3)]
    if operation == 'rank':
        matrices = [[[1,0,1],[1,1,0],[1,1,0]], [[1,0,0],[1,1,0],[1,0,1]]]
        # Integer row elimination for these intercept/dummy matrices.
        ranks = []
        for (_, a, b), (_, c, d), (_, e, f) in matrices:
            independent = (c-a)*(f-b) != (d-b)*(e-a)
            ranks.append(3 if independent else 2)
        return {'compute':'Exact column rank of each dummy matrix', 'matrices':matrices}, ranks
    if operation == 'rounding':
        return ('Binary64 ties-to-even: [(1 + 2^-53) - 1, (1 + 2^-52) - 1] in units of 2^-52',
                [round(((1.0 + 2.0**-n) - 1.0) * 2**52) for n in (53,52)])
    if operation in {'fixed_training_linear_strict_upper_tail', 'fixed_training_linear_strict_lower_tail'}:
        return 'Threshold 2; indicators for [1,2,3]', [0, 0, 1] if operation.endswith('upper_tail') else [1, 0, 0]
    raise ValueError('No registered constructive fixture')


class DependencyCycle(ValueError):
    pass


def closure(nodes, links):
    if set(links) != set(nodes):
        raise ValueError('Incomplete obligation coverage')
    remaining = {}
    for key, edges in links.items():
        if (len(set(edges)) != len(edges) or not set(nodes[key]['requires']) <= set(edges)
                or not set(edges) <= nodes.keys()):
            raise ValueError('Missing, duplicate or unknown definition dependency')
        remaining[key] = set(edges)
    while remaining:
        ready = {k for k, edges in remaining.items() if not edges}
        if not ready:
            raise DependencyCycle('Cyclic definition dependencies')
        remaining = {k: edges - ready for k, edges in remaining.items() if k not in ready}


class Proof(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)
    obligation: str = Field(min_length=1, max_length=160)
    depends_on: list[str] = Field(max_length=64)
    references: list[str] | None = Field(default=None, max_length=64, exclude_if=lambda v: v is None)
    disposition: Literal['verified', 'justified', 'unresolved', 'contradictory']
    field: str = Field(min_length=1, max_length=160)
    quote: str = Field(min_length=1, max_length=240)
    alternative: str = Field(min_length=12, max_length=256)
    resolution: str = Field(min_length=12, max_length=384)
    outputs: list[Annotated[float, Field(strict=True)]] = Field(max_length=8)


def check_ready(proposal):
    nodes, issues = inventory(proposal)
    if issues:
        raise ValueError('; '.join(issues))
    closure(nodes, {k: v['requires'] for k, v in nodes.items()})
    for item in nodes.values():
        if 'operation' in item:
            probe(item['operation'])
    return nodes


def guide(proposal):
    nodes = check_ready(proposal)
    for node in nodes.values():
        if 'operation' in node:
            node['challenge'] = probe(node['operation'])[0]
    return dict(obligations=nodes, instructions=RULE + ' Submit one scientific_checks entry per ID. '
        'Include requires plus only direct computational prerequisites in depends_on: computing '
        'this value consumes the other output. These must be acyclic. Put explanatory links, '
        'shared notation and cross-checks in references (use [] if none). References can be '
        'reciprocal but cannot replace required inputs. Report genuinely circular computation '
        'as a contradictory finding, not as an executable dependency graph. '
        'Quote an exact nonempty substring of a listed current field (compact sorted JSON for structured fields). '
        'Use unique comparisons specific to each obligation. For variable obligations quote the '
        '[[sci:name declaration; for clock quote the explicit utc_hour binding. Explain a materially '
        'distinct alternative and why the definition excludes it or fails. Fixture verification '
        'covers only the challenge, not validity of the general method. '
        'For each challenge independently compute outputs in order and mark verified if resolved; '
        'otherwise use justified with [] for a reasoned definition. Report every unresolved or '
        'contradictory item with a matching finding prefixed by its obligation ID and colon. '
        'Include other defects too. Do not treat pending empirical observations as passed.')


def verify(proposal, verdict):
    nodes, issues = inventory(proposal)
    checks = verdict.scientific_checks or []
    if issues or len(checks) != len(nodes):
        raise ValueError('Incomplete or ambiguous scientific inventory')
    if len({(c.alternative.strip(), c.resolution.strip()) for c in checks}) != len(checks):
        raise ValueError('Reused generic scientific justification')
    links = {c.obligation: c.depends_on for c in checks}
    for c in checks:
        refs = c.references or []
        if (len(set(refs)) != len(refs) or not set(refs) <= nodes.keys()
                or c.obligation in refs or set(refs).intersection(c.depends_on)):
            raise ValueError('Invalid or overlapping scientific references')
    try:
        closure(nodes, links)
    except DependencyCycle:
        # Pre-typed negative evidence can block but never authorize progression.
        # Preserve raw edges; only tolerate ambiguity between whole prose fields.
        if verdict.verdict != 'reject' or any(c.references is not None for c in checks):
            raise
        closure(nodes, {key: [edge for edge in edges if edge in nodes[key]['requires']
            or not (key.startswith('definition.') and edge.startswith('definition.') and edge != key)]
            for key, edges in links.items()})
    for c in checks:
        node = nodes[c.obligation]
        if c.field not in node['fields']:
            raise ValueError('Unrelated definition evidence')
        value = proposal['method'][c.field]
        text = value if isinstance(value, str) else json.dumps(value, sort_keys=True, separators=(',', ':'))
        if (not c.quote.strip() or c.quote not in text or len(c.quote.strip()) < min(8, len(text.strip()))
                or (c.obligation.startswith('variable.') and '[[sci:' + c.obligation[9:] not in c.quote)
                or (c.obligation == 'clock' and not re.search(r'\butc_hour\s*:=\s*hour_utc\(', c.quote))
                or c.resolution.strip() == c.alternative.strip()):
            raise ValueError('Missing current definition evidence or adversarial comparison')
        if c.disposition in {'unresolved', 'contradictory'}:
            if verdict.verdict != 'reject' or not any(
                    f.violation.startswith(c.obligation + ':') for f in verdict.findings):
                raise ValueError('Unresolved obligation requires a linked rejection')
        elif 'operation' in node:
            expected = probe(node['operation'])[1]
            if (c.disposition != 'verified' or len(c.outputs) != len(expected)
                    or any(not math.isclose(x, y, rel_tol=0, abs_tol=1e-10 if node['operation']=='log1p' else 0)
                           for x, y in zip(c.outputs, expected))):
                raise ValueError('Constructive fixture mismatch')
        elif c.disposition != 'justified' or c.outputs:
            raise ValueError('Prose requires justification, not unobserved verification')
