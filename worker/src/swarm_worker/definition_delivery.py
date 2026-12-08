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
