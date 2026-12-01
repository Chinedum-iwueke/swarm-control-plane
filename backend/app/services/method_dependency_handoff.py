"""Prospective dependency closure; historical contracts remain readable unchanged."""

from copy import deepcopy
import re

from app.services.graph import digest_document as digest


def require_dependency_closure(contract):
    catalog = contract['evidence_catalog']
    unresolved = sorted(name for name, key in contract['dependencies'].items()
                        if key not in catalog or digest(catalog[key]) != key)
    if unresolved:
        raise ValueError('Unresolved active method dependencies: ' + ', '.join(unresolved))


def _scientific_references(contract):
    """Follow content-addressed definitions without treating history as operative."""
    refs = set()

    def visit(value):
        if isinstance(value, str):
            refs.update(re.findall(r'(?<![a-f0-9])[a-f0-9]{64}(?![a-f0-9])', value))
        elif isinstance(value, dict):
            for child in value.values():
                visit(child)
        elif isinstance(value, list):
            for child in value:
                visit(child)

    visit(contract['proposal'])
    visit(contract['requirements'])
    visited = set()
    while refs - visited:
        key = next(iter(refs - visited))
        visited.add(key)
        if key in contract['evidence_catalog']:
            visit(contract['evidence_catalog'][key])
    return refs


def compile_dependency_successor(contract, *, replacements, retired_documents):
    """Explicitly rebind current inputs and archive retired metadata, never approve.

    The caller retrieves and verifies historical documents before invoking this
    compiler. No missing dependency is silently discarded or guessed.
    """
    result = deepcopy(contract)
    dependencies = result['dependencies']
    if set(replacements) & set(retired_documents):
        raise ValueError('A dependency cannot be replaced and retired')
    for name, document in replacements.items():
        if name not in dependencies:
            raise ValueError('Unknown dependency replacement: ' + name)
        key = digest(document)
        result['evidence_catalog'][key] = deepcopy(document)
        dependencies[name] = key
    if retired_documents:
        active_science = _scientific_references(contract)
        for name, document in retired_documents.items():
            key = contract['dependencies'].get(name)
            if key != digest(document):
                raise ValueError('Retired dependency custody mismatch: ' + name)
            if key in active_science:
                raise ValueError('Cannot retire a dependency referenced by current science: ' + name)
            dependencies.pop(name)
        archive = dict(schema_version='method-retired-dependencies-v1',
            parent_contract_digest=digest(contract),
            dependencies={name: contract['dependencies'][name] for name in retired_documents},
            documents={digest(doc): deepcopy(doc) for doc in retired_documents.values()},
            execution_authority=False, scientific_approval=False)
        result['evidence_catalog'][digest(archive)] = archive
    require_dependency_closure(result)
    return result
