"""Lossless method artifacts and byte-budgeted transport; never scientific approval.

Keep API/worker copies identical. Budgets constrain processing, not prose fields.
"""
from copy import deepcopy
import hashlib
import json

ARTIFACT_BYTES = 3 * 1048576
PROCESS_BYTES = 262144


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False).encode()


def digest(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def require_resource_budget(value, maximum=ARTIFACT_BYTES):
    if len(canonical(value)) > maximum:
        raise ValueError("method_resource_budget_exceeded: partition or retrieve complete definitions; never truncate")
    return value


def definition_artifact(method):
    if not isinstance(method, dict) or not method:
        raise ValueError("Complete method object required")
    require_resource_budget(method)
    fields = {name: deepcopy(value) for name, value in method.items()}
    # Conservative dependency closure: no inferred semantic independence.
    document = dict(schema_version="scientific-definitions-v1", method_digest=digest(method),
        fields=fields, dependency_policy="all_other_fields",
        scientific_approval=False, execution_authority=False)
    require_resource_budget(document)
    return document

def resolve_artifact(document, expected_digest):
    if digest(document) != expected_digest or set(document) != {
        "schema_version", "method_digest", "fields", "dependency_policy",
        "scientific_approval", "execution_authority"
    } or document["schema_version"] != "scientific-definitions-v1":
        raise ValueError("Definition artifact custody mismatch")
    if (document["dependency_policy"] != "all_other_fields"
            or document["scientific_approval"] is not False
            or document["execution_authority"] is not False
            or digest(document["fields"]) != document["method_digest"]):
        raise ValueError("Definition artifact content mismatch")
    require_resource_budget(document)
    return deepcopy(document["fields"])


def partition_artifact(document, *, payload_bytes=8192):
    """Lossless byte segments, not summaries or independently reviewable fragments."""
    if type(payload_bytes) is not int or not 256 <= payload_bytes <= PROCESS_BYTES:
        raise ValueError("Invalid processing payload budget")
    require_resource_budget(document)
    ref = digest(document)
    method = resolve_artifact(document, ref)
    chunks, fields = {}, []
    for name in sorted(method):
        encoded = canonical(method[name])  # ASCII JSON makes byte boundaries unambiguous.
        parts = []
        for offset in range(0, len(encoded), payload_bytes):
            chunk = dict(schema_version="definition-segment-v1", artifact_digest=ref,
                field=name, offset=offset, content=encoded[offset:offset+payload_bytes].decode("ascii"))
            key = digest(chunk)
            chunks[key] = chunk
            parts.append(key)
        fields.append(dict(field=name, value_digest=digest(method[name]), byte_count=len(encoded), segments=parts))
    return dict(schema_version="definition-transport-v1", artifact_digest=ref,
        fields=fields, dependency_policy="all_other_fields",
        scientific_approval=False, execution_authority=False), chunks


def hydrate_artifact(manifest, chunks):
    """A missing dependency is an error, never an empty/default definition."""
    if (manifest.get("schema_version") != "definition-transport-v1"
            or manifest.get("dependency_policy") != "all_other_fields"
            or manifest.get("scientific_approval") is not False
            or manifest.get("execution_authority") is not False):
        raise ValueError("Invalid definition transport")
    method = {}
    for entry in manifest["fields"]:
        name, data = entry["field"], b""
        if name in method:
            raise ValueError("Duplicate definition field")
        for key in entry["segments"]:
            chunk = chunks.get(key)
            if (not isinstance(chunk, dict) or digest(chunk) != key
                    or chunk.get("schema_version") != "definition-segment-v1"
                    or chunk.get("artifact_digest") != manifest["artifact_digest"]
                    or chunk.get("field") != name or chunk.get("offset") != len(data)):
                raise ValueError("Missing, stale or reordered definition segment")
            data += chunk["content"].encode("ascii")
            if len(data) > ARTIFACT_BYTES:
                raise ValueError("Definition transport exceeds artifact resource budget")
        if len(data) != entry["byte_count"]:
            raise ValueError("Incomplete definition field")
        value = json.loads(data)
        if digest(value) != entry["value_digest"]:
            raise ValueError("Definition field digest mismatch")
        method[name] = value
    document = definition_artifact(method)
    if digest(document) != manifest["artifact_digest"]:
        raise ValueError("Incomplete definition dependency closure")
    return document
