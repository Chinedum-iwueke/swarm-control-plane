from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.contracts import scientific_obligations as sci
from app.schemas.method_verdict import MethodVerdict, validate_method_review
from app.services.graph import digest_document as digest


def test_contract_source_parity():
    worker = Path(__file__).resolve().parents[2] / 'worker/src/swarm_worker/scientific_obligations.py'
    assert worker.read_bytes() == Path(sci.__file__).read_bytes()


def test_accepted_then_rejected_clock_regression():
    # Minimal fragments of c4255940 / 6488c5bd, not the original approval.
    method = dict(control_rule='UTC-hour indicators 01 through 23 with 00 as reference',
                  falsification_rule='With a=|r|, h UTC hour, B=beta[0]+a*beta[2]')
    proposal = dict(method=method)
    for _ in range(2):
        with pytest.raises(ValueError, match='clock'):
            sci.check_ready(proposal)
    method['estimator'] = 'Synthetic: utc_hour := hour_utc(bucket_start)'
    assert sci.check_ready(proposal)['clock']['operation'] == 'hour:bucket_start'
    method['estimator'] += ' or utc_hour := hour_utc(decision_at)'
    with pytest.raises(ValueError, match='clock'):
        sci.check_ready(proposal)


@pytest.mark.parametrize('definition', [
    '[[sci:spread <- missing]]', '[[sci:spread <- spread]]',
    '[[sci:a <- b]] [[sci:b <- a]]', '[[sci:x <- price]] [[sci:x <- price]]',
    '[[sci:price <- price]]', '[[sci:broken]]'])
def test_declared_dependency_errors(definition):
    with pytest.raises(ValueError):
        sci.check_ready(dict(method=dict(price='closing auction', estimator=definition)))


def test_new_formula_and_unrelated_design():
    proposal = dict(method=dict(price='closing price of two assets',
        estimator='[[sci:spread <- price]] [[sci:rank <- spread]]'))
    nodes = sci.check_ready(proposal)
    assert nodes['variable.rank']['requires'] == ['variable.spread']
    assert 'clock' not in nodes
    assert 'randomness' in sci.check_ready(dict(method={'uncertainty':'block bootstrap'}))
    assert sci.probe('fixed_training_linear_strict_lower_tail')[1] == [1,0,0]
    assert sci.probe('rounding')[1] == [0,1]
    assert sci.probe('rank')[1] == [2,3]


def example():
    method = dict(control_rule='Same UTC hour as the sample, with log1p volume',
                  estimator='Synthetic utc_hour := hour_utc(decision_at)',
                  threshold_rule='Strict exceedance relative to training.',
                  quantile_support_plan=[dict(gate='event', partition='training', quantile=.9,
                    threshold_policy='fixed_training_linear_strict_upper_tail')])
    evidence = {'type':'synthetic'}
    packet = dict(requirements={sci.KEY:sci.RULE}, proposal={'method':method},
                  evidence={digest(evidence):evidence})
    checks = []
    for key, node in sci.guide(packet['proposal'])['obligations'].items():
        field = 'estimator' if key == 'clock' else node['fields'][0]
        quote = method[field] if field != 'quantile_support_plan' else '"gate":"event"'
        checks.append(dict(obligation=key, depends_on=node['requires'], field=field,
            quote=quote, alternative='Different boundary for ' + key,
            resolution='Explicit definition resolves ' + key,
            disposition='verified' if 'challenge' in node else 'justified',
            outputs={'clock':[0,14], 'threshold.0':[0,0,1],
                     'liquidity':[0,.69314718056,1.38629436112]}.get(key, [])))
    verdict = dict(packet_digest=digest(packet), checks=[sci.KEY], scientific_checks=checks,
                   verdict='accept', findings=[], rationale='Synthetic fixture only')
    return packet, verdict


def validate(packet, raw):
    v = MethodVerdict.model_validate(raw)
    review = SimpleNamespace(method_verdict=v, verdict='approve' if v.verdict=='accept' else 'reject',
                             blockers=[f.violation for f in v.findings])
    validate_method_review(review, packet, digest)


def test_positive_and_evidenced_rejection():
    packet, raw = example()
    validate(packet, raw)
    raw['scientific_checks'][0]['disposition'] = 'unresolved'
    raw.update(verdict='reject', findings=[dict(criterion=sci.KEY, evidence_digests=list(packet['evidence']),
        violation='definition.control_rule: unresolved units', verification='Verify volume units')])
    validate(packet, raw)
    raw['findings'][0]['violation'] = 'Unrelated'
    with pytest.raises(ValueError):
        validate(packet, raw)


def test_reciprocal_prose_links_are_not_executable_edges():
    packet, raw = example()
    a, b = raw['scientific_checks'][:2]
    a['references'], b['references'] = [b['obligation']], [a['obligation']]
    validate(packet, raw)
    a['references'] = ['missing']
    with pytest.raises(ValueError, match='references'):
        validate(packet, raw)
    for row, other in ((a,b),(b,a)):
        row['depends_on'] = [other['obligation']]
        row['references'] = []
    with pytest.raises(sci.DependencyCycle):
        validate(packet, raw)
    raw.update(verdict='reject', findings=[dict(criterion=sci.KEY, evidence_digests=list(packet['evidence']),
        violation='Ambiguous definition', verification='Inspect the declaration')])
    with pytest.raises(sci.DependencyCycle):
        validate(packet, raw)
    del a['references'], b['references']
    validate(packet, raw)
    raw.update(verdict='accept', findings=[])
    with pytest.raises(sci.DependencyCycle):
        validate(packet, raw)


@pytest.mark.parametrize('fault', ['omission','duplicate','stale','reuse','wrong_time','tie',
                                   'log','unlinked','cycle','fabricated','unknown','bypass'])
def test_no_silent_acceptance(fault):
    packet, raw = example()
    checks = raw['scientific_checks']
    rows = {r['obligation']:r for r in checks}
    if fault == 'omission': checks.pop()
    if fault == 'duplicate': checks[0] = deepcopy(checks[-1])
    if fault == 'stale': packet['proposal']['method']['estimator'] += ' with changed semantics'
    if fault == 'reuse':
        checks[0].update({k:checks[1][k] for k in ('alternative','resolution')})
    if fault == 'wrong_time': rows['clock']['outputs'] = [23,13]
    if fault == 'tie': rows['threshold.0']['outputs'] = [0,1,1]
    if fault == 'log': rows['liquidity']['outputs'] = [0,1,2]
    if fault == 'unlinked': rows['clock']['depends_on'] = []
    if fault == 'cycle': rows['definition.control_rule']['depends_on'] = ['clock']
    if fault == 'fabricated': checks[0]['quote'] = 'absent text'
    if fault == 'unknown': checks[0]['disposition'] = 'unresolved'
    if fault == 'bypass': raw.pop('scientific_checks')
    with pytest.raises(ValueError):
        validate(packet, raw)
