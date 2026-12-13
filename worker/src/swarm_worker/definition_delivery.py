"""Read-only segmented delivery with complete custody, not a summarization step."""
import json
from pathlib import Path
from .scientific_definitions import (
    ARTIFACT_BYTES, canonical, definition_artifact, digest, hydrate_artifact, partition_artifact,
)


def write_delivery(directory: Path, fields: dict):
    if directory.is_symlink():
        raise ValueError('Unsafe definition delivery directory')
    directory.mkdir(mode=0o700, exist_ok=True)
    if (set(fields) == {'evidence'} and isinstance(fields['evidence'], dict)
            and isinstance(fields['evidence'].get('accepted_method_handoff'), dict)
            and len(canonical(fields)) > ARTIFACT_BYTES - 1024):
        from .engineering_evidence import _parts
        if any(len(canonical(part)) > ARTIFACT_BYTES for part in _parts(fields['evidence'])):
            raise ValueError('Oversized engineering section')
        raw = canonical(fields)
        # Canonical ASCII fragments fit even with JSON string escaping.
        stride = ARTIFACT_BYTES // 3
        parts = [write_delivery(directory / str(i), {'fragment':raw[start:start+stride].decode('ascii')})
                 for i, start in enumerate(range(0, len(raw), stride))]
        return dict(schema_version='engineering-file-delivery-v2', parts=parts,
                    instruction='Concatenate decoded fragment strings in order, then parse the complete JSON.',
                    digest=digest(fields), scientific_approval=False, execution_authority=False)
    artifact = definition_artifact(fields)
    manifest, chunks = partition_artifact(artifact)
    contents = {**chunks, "manifest": manifest}
    for key, value in contents.items():
        path = directory / (key + ".json")
        if path.is_symlink():
            raise ValueError('Unsafe definition delivery file')
        if path.exists():
            if not path.is_file() or path.stat().st_size != len(canonical(value)) or path.read_bytes() != canonical(value):
                raise ValueError('Retained definition delivery changed')
            continue
        with path.open("xb") as handle:
            handle.write(canonical(value))
        path.chmod(0o400)
    descriptor = dict(schema_version="definition-file-delivery-v1",
        artifact_digest=digest(artifact), manifest_digest=digest(manifest),
        directory=str(directory.resolve()), manifest_file=str((directory / "manifest.json").resolve()),
        dependency_policy="Read every field and its segments before making a whole-contract judgment.",
        scientific_approval=False, execution_authority=False)
    return descriptor


def verify_delivery(descriptor):
    if descriptor.get('schema_version') == 'engineering-file-delivery-v2':
        parts = descriptor['parts']
        if not 1 <= len(parts) <= 10 or any(
                part.get('schema_version') != 'definition-file-delivery-v1' for part in parts):
            raise ValueError('Invalid engineering delivery parts')
        raw = ''.join(verify_delivery(part)['fragment'] for part in parts)
        fields = json.loads(raw)
        if digest(fields) != descriptor['digest'] or canonical(fields) != raw.encode():
            raise ValueError('Engineering delivery integrity failure')
        return fields
    directory = Path(descriptor["directory"])
    if directory.is_symlink() or not directory.is_dir():
        raise ValueError("Definition delivery directory custody mismatch")

    def read(key):
        path = directory / (key + ".json")
        if path.is_symlink() or not path.is_file() or path.stat().st_size > ARTIFACT_BYTES:
            raise ValueError("Missing or oversized definition delivery file")
        return json.loads(path.read_bytes())

    manifest = read("manifest")
    if digest(manifest) != descriptor["manifest_digest"]:
        raise ValueError("Definition manifest custody mismatch")
    keys = {key for field in manifest["fields"] for key in field["segments"]}
    # Segment names come from a bound manifest and must not become arbitrary paths.
    if any(len(key) != 64 or any(c not in "0123456789abcdef" for c in key) for key in keys):
        raise ValueError("Invalid definition segment reference")
    artifact = hydrate_artifact(manifest, {key: read(key) for key in keys})
    if digest(artifact) != descriptor["artifact_digest"]:
        raise ValueError("Definition delivery artifact custody mismatch")
    return artifact["fields"]
