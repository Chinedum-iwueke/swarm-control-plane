"""Lossless review-context deduplication. Keep mirrored worker/API copies identical."""
import hashlib
import json
from collections import Counter

RAW_LIMIT = 262144
METHOD_CONTEXT_LIMIT = 3 * 1048576
CONTEXT_LIMIT = 100000
REFERENCE = "$review_ref"


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def review_context(value, *, context_limit=CONTEXT_LIMIT, retained_history=False):
    """Bound original evidence, then replace exact repeated subtrees with hash refs."""
    method = value.get("subject", {}).get("review_scope") in {
        "method_design", "method_adjudication", "method_escalation_assessment"}
    if type(context_limit) is not int or not 1024 <= context_limit <= (262144 if method else 128000):
        raise ValueError("Invalid context transport bound")
    raw = canonical(value)
    qualification = value.get('qualification', {})
    subject = value.get('subject', {})
    bound_artifacts = (not method and isinstance(qualification, dict) and all(
        isinstance(qualification.get(field), dict) and
        hashlib.sha256(canonical(qualification[field]).encode()).hexdigest() == subject.get(field + '_digest')
        for field in ('card', 'artifact_bundle')))
    ordinary_bound = METHOD_CONTEXT_LIMIT if method or bound_artifacts else CONTEXT_LIMIT
    # Episode history may repeat retained documents. Larger inputs may only
    # leave this function as an inline DAG within the unchanged context limit.
    if retained_history and not method:
        raise ValueError("Retained history requires method scope")
    if len(raw.encode()) > (3000000 if retained_history else ordinary_bound):
        raise ValueError("Review evidence exceeds the bounded contract")
    if len(raw.encode()) <= context_limit:
        return value
    counts = Counter()

    def count(item):
        if isinstance(item, dict) and REFERENCE in item:
            raise ValueError("Reserved review reference in source evidence")
        encoded = canonical(item)
        if len(encoded.encode()) >= 512:
            counts[encoded] += 1
        children = item.values() if isinstance(item, dict) else item if isinstance(item, list) else ()
        for child in children:
            count(child)

    count(value)
    objects = {}

    def pack(item, inline=False):
        encoded = canonical(item)
        if not inline and counts[encoded] > 1:
            key = hashlib.sha256(encoded.encode()).hexdigest()
            if key not in objects:
                objects[key] = pack(item, inline=True)
            return {REFERENCE: key}
        if isinstance(item, dict):
            return {key: pack(child) for key, child in item.items()}
        if isinstance(item, list):
            return [pack(child) for child in item]
        return item

    root = pack(value)
    result = {"schema_version": "review-context-dag-v1",
              "original_digest": hashlib.sha256(raw.encode()).hexdigest(),
              "root": root, "objects": objects}
    if len(canonical(result).encode()) > context_limit:
        if len(raw.encode()) > ordinary_bound:
            raise ValueError("Review evidence exceeds the bounded contract")
        if bound_artifacts:
            return {'schema_version': 'review-context-file-v1',
                    'original_digest': hashlib.sha256(raw.encode()).hexdigest(),
                    'byte_count': len(raw.encode()), 'file': 'review-evidence.json',
                    'subject': subject, 'packet_digest': hashlib.sha256(canonical(qualification).encode()).hexdigest(),
                    'requirements': ['complete_card', 'complete_artifact_bundle'],
                    'evidence_digests': sorted({subject['card_digest'], subject['artifact_bundle_digest']}),
                    'sections': sorted(value)}
        bundle = value.get("qualification", {}).get("artifact_bundle", {})
        if value.get('subject', {}).get('review_scope') == 'method_escalation_assessment':
            packet = bundle.get('method_escalation_packet', {})
            requirements = ['authority_boundary', 'remaining_capacity',
                            'scientific_support', 'permitted_alternatives']
        else:
            packet = bundle.get('method_review_packet', {})
            requirements = packet.get('requirements')
        evidence = packet.get("evidence")
        if not requirements or not evidence or len(requirements) > 64:
            raise ValueError("Review context exceeds the bounded contract after lossless deduplication")
        if any(hashlib.sha256(canonical(item).encode()).hexdigest() != key
               for key, item in evidence.items()):
            raise ValueError("Review evidence digest mismatch")
        result = {"schema_version": "review-context-file-v1",
                  "original_digest": hashlib.sha256(raw.encode()).hexdigest(),
                  "byte_count": len(raw.encode()),
                  "file": "review-evidence.json",
                  "subject": value["subject"],
                  "packet_digest": hashlib.sha256(canonical(packet).encode()).hexdigest(),
                  "requirements": requirements, "evidence_digests": sorted(evidence),
                  "sections": sorted(value)}
        if len(canonical(result).encode()) > context_limit:
            raise ValueError("Review evidence index exceeds the bounded contract")
    return result
