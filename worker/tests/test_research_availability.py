from copy import deepcopy
import pytest
from swarm_worker.research_availability import availability_snapshot, assess_request


def snapshot(extra=()):
    return availability_snapshot([{'venue': 'bybit', 'instruments': ['BTCUSDT'],
        'timeframe': '1m', 'output_columns': ['open', 'high', 'low', 'close', 'volume'],
        'rows': 10000, 'dataset_digest': 'a'*64}],
        {'receipt_digest': 'b'*64, 'availability': list(extra)}, {'receipt_digest': 'c'*64})


def request(fields, instruments=None):
    return dict(venue='bybit', instruments=instruments or ['BTCUSDT'], timeframe='1m',
                required_fields=fields, minimum_history_observations=1000)


def test_ohlcv_does_not_imply_funding_or_other_asset():
    view = snapshot()
    assert assess_request(view, request(['close']))['status'] == 'eligible_for_admission'
    assert assess_request(view, request(['funding_rate']))['status'] == 'await_data'
    assert assess_request(view, request(['close'], ['BTCUSDT', 'TRBUSDT']))['status'] == 'await_data'
    assert assess_request(view, request(['unknown_column']))['status'] == 'requires_content_admission'
    assert not view['coverage_is_continuity_proof'] and not view['execution_authority']


@pytest.mark.parametrize('fetch_status', ['success', 'partial', 'unknown'])
def test_new_registered_type_visible_without_rewriting_previous_snapshot(fetch_status):
    old = snapshot()
    before = deepcopy(old)
    new = snapshot([{'exchange': 'bybit', 'symbol': 'BTCUSDT', 'timeframe': '1m',
        'dataset': 'funding', 'actual_rows': 2000, 'fetch_status': fetch_status}])
    result = assess_request(new, request(['funding_rate']))
    assert result['status'] == 'requires_content_admission'
    assert not result['execution_authority']
    assert new['snapshot_digest'] != old['snapshot_digest']
    assert old == before


def test_insufficient_history_and_snapshot_custody():
    view = snapshot()
    query = request(['close']) | {'minimum_history_observations': 10001}
    assert assess_request(view, query)['insufficient_history']
    view['panels'][0]['rows'] = 100000
    with pytest.raises(ValueError, match='digest'):
        assess_request(view, query)
