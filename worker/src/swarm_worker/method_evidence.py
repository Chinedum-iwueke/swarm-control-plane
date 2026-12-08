"""Byte-bounded evidence catalogs; cardinality is not a scientific constraint.

Mirror in the worker. Preserve the logical mapping and all existing digests;
large wire/file payloads use the existing segmented delivery adapters.
"""
import hashlib
import json

DOCUMENT_BYTES = 1048576
CATALOG_BYTES = 3 * 1048576


def validate_catalog(catalog):
    if not isinstance(catalog, dict) or not catalog:
        raise ValueError('Nonempty method evidence catalog required')
    # Charge JSON key/structure bytes too, so many tiny entries cannot bypass
    # storage bounds. Check incrementally before hashing the complete catalog.
    size = 2
    for index, (key, document) in enumerate(catalog.items()):
        if (not isinstance(key, str) or len(key) != 64
                or any(c not in '0123456789abcdef' for c in key)
                or not isinstance(document, dict)):
            raise ValueError('Invalid method evidence identity or document')
        raw = json.dumps(document, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()
        if len(raw) > DOCUMENT_BYTES:
            raise ValueError('Method evidence document exceeds byte budget')
        size += 67 + len(raw) + bool(index)
        if size > CATALOG_BYTES:
            raise ValueError('Method evidence catalog exceeds byte budget; preserve content and await capacity')
        if hashlib.sha256(raw).hexdigest() != key:
            raise ValueError('Method evidence catalog digest mismatch')
    return catalog
