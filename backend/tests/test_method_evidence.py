from copy import deepcopy
from pathlib import Path

import pytest

from app.contracts.method_evidence import validate_catalog
from app.services.graph import digest_document as digest


def test_api_worker_catalog_resource_policy_is_identical():
    root = Path(__file__).parents[2]
    assert (root / 'backend/app/contracts/method_evidence.py').read_bytes() == (
        root / 'worker/src/swarm_worker/method_evidence.py').read_bytes()


@pytest.mark.parametrize('count', [1, 64, 66, 300, 1000])
def test_catalog_custody_and_segmented_delivery_preserve_every_entry(monkeypatch, tmp_path, count):
    monkeypatch.syspath_prepend(str(Path(__file__).parents[2] / 'worker/src'))
    from swarm_worker.definition_delivery import write_delivery, verify_delivery
    from app.contracts.scientific_packet import pack, unpack
    documents = [{'ordinal': index, 'text': 'complete definition'} for index in range(count)]
    catalog = {digest(doc): doc for doc in documents}
    before = deepcopy(catalog)
    assert validate_catalog(catalog) is catalog
    assert unpack(pack(catalog, purpose='catalog-test'), purpose='catalog-test') == catalog
    assert verify_delivery(write_delivery(tmp_path / 'evidence', catalog)) == catalog
    assert catalog == before


@pytest.mark.parametrize('defect', ['empty', 'key', 'digest', 'document', 'aggregate'])
def test_catalog_fails_closed_without_mutating_content(defect):
    documents = [{'text': 'x', 'ordinal': 0}]
    if defect == 'document':
        documents = [{'text': 'x' * 1048576}]
    if defect == 'aggregate':
        documents = [{'text': 'x' * 900000, 'ordinal': i} for i in range(4)]
    catalog = {digest(doc): doc for doc in documents}
    if defect == 'empty':
        catalog = {}
    if defect == 'key':
        catalog = {'../outside': documents[0]}
    if defect == 'digest':
        catalog = {'a' * 64: documents[0]}
    before = deepcopy(catalog)
    with pytest.raises(ValueError):
        validate_catalog(catalog)
    assert catalog == before
