"""Lossless evidence inventory, bounded completion references, verified page reads."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
from pathlib import Path, PurePosixPath
import zipfile

COMPLETION_REFERENCE_LIMIT = 20
MANIFEST_PAGE_SIZE = 100
SCHEMA = 'execution-artifact-manifest-v1'
MANIFEST_PATH = 'artifacts/publication/manifest.json'


def canonical_bytes(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=True).encode()


def atomic_write(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + '.pending')
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, 'wb') as stream:
        os.fchmod(stream.fileno(), 0o600)
        stream.write(content)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temporary, path)


def safe_path(root, relative):
    relative_path = PurePosixPath(relative)
    if (not relative or relative_path.is_absolute() or '..' in relative_path.parts
            or relative_path.as_posix() != relative or '\\' in relative):
        raise ValueError('Artifact path escapes workspace or is not canonical')
    root = Path(root).resolve()
    path = root
    for part in relative_path.parts:
        path = path / part
        if path.is_symlink():
            raise ValueError('Artifact symlinks are not permitted')
    if not path.resolve().is_relative_to(root):
        raise ValueError('Artifact path escapes workspace')
    return path


def file_record(root, relative, purpose):
    path = safe_path(root, relative)
    checksum = hashlib.sha256()
    size = 0
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            checksum.update(chunk)
            size += len(chunk)
    return dict(path=relative, sha256=checksum.hexdigest(), size_bytes=size, purpose=purpose)


def verify_record(root, entry):
    if file_record(root, entry['path'], entry['purpose']) != entry:
        raise ValueError('Artifact content differs from publication manifest: ' + entry['path'])


def purpose_for(relative):
    if relative.endswith('.downstream-delivery.json'):
        return 'downstream_contract_delivery_trace'
    if relative.endswith('method-episode-result.json'):
        return 'method_episode_result_and_review_packet'
    if relative.endswith('.log'):
        return 'execution_log'
    return 'executor_evidence'


def check_transport_contract(remote=None):
    # The inventory is paged, not constrained by the completion reference count.
    if COMPLETION_REFERENCE_LIMIT < 3 or MANIFEST_PAGE_SIZE < 1:
        raise ValueError('Publication transport cannot carry result, manifest and archive')
    contract = dict(schema_version=SCHEMA, completion_reference_limit=COMPLETION_REFERENCE_LIMIT,
                manifest_page_size=MANIFEST_PAGE_SIZE, inventory_truncation=False,
                artifact_size_bytes=10_000_000_000, artifact_metadata_bytes=16_384,
                artifact_name_chars=200, artifact_location_chars=2000)
    if remote is not None and remote != contract:
        raise ValueError('Producer/consumer artifact transport contract mismatch; preserve work and await rollout')
    return contract


def publish_inventory(root, paths, *, primary=None):
    """Package every unique file; page and archive contents are deterministic on replay."""
    check_transport_contract()
    root = Path(root).resolve()
    paths = sorted(set(paths))
    if any(path.startswith('artifacts/publication/') for path in paths):
        raise ValueError('Publication output cannot be used as a fresh evidence input')
    entries = [file_record(root, path, purpose_for(path)) for path in paths]
    pages = []
    for start in range(0, len(entries), MANIFEST_PAGE_SIZE):
        payload = canonical_bytes(dict(schema_version=SCHEMA, offset=start,
                                       artifacts=entries[start:start + MANIFEST_PAGE_SIZE]))
        relative = 'artifacts/publication/page-' + hashlib.sha256(payload).hexdigest() + '.json'
        atomic_write(safe_path(root, relative), payload)
        pages.append(file_record(root, relative, 'artifact_manifest_page'))
    archive_relative = 'artifacts/publication/evidence.zip'
    archive = safe_path(root, archive_relative)
    archive.parent.mkdir(parents=True, exist_ok=True)
    temporary = archive.with_suffix('.pending')
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, 'w+b') as archive_stream, zipfile.ZipFile(archive_stream, 'w', compression=zipfile.ZIP_DEFLATED) as bundle:
        os.fchmod(archive_stream.fileno(), 0o600)
        for entry in entries + pages:
            info = zipfile.ZipInfo(entry['path'])
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o600 << 16
            checksum, size = hashlib.sha256(), 0
            with safe_path(root, entry['path']).open('rb') as source, bundle.open(info, 'w', force_zip64=True) as target:
                for chunk in iter(lambda: source.read(1024 * 1024), b''):
                    checksum.update(chunk)
                    size += len(chunk)
                    target.write(chunk)
            if size != entry['size_bytes'] or checksum.hexdigest() != entry['sha256']:
                raise ValueError('Artifact changed during publication: ' + entry['path'])
    os.replace(temporary, archive)
    manifest = dict(schema_version=SCHEMA, artifact_count=len(entries),
                    inventory_sha256=hashlib.sha256(canonical_bytes(entries)).hexdigest(),
                    page_size=MANIFEST_PAGE_SIZE, pages=pages,
                    archive=file_record(root, archive_relative, 'complete_evidence_archive'))
    atomic_write(safe_path(root, MANIFEST_PATH), canonical_bytes(manifest))
    references = [MANIFEST_PATH, archive_relative]
    if primary is not None:
        if primary not in paths:
            raise ValueError('Primary result is absent from evidence inventory')
        references.insert(0, primary)
    return references


def manifest_registration_metadata(root):
    manifest = json.loads(safe_path(root, MANIFEST_PATH).read_bytes())
    return dict(artifact_count=manifest['artifact_count'], inventory_sha256=manifest['inventory_sha256'],
                manifest_sha256=file_record(root, MANIFEST_PATH, 'artifact_manifest')['sha256'],
                schema_version=SCHEMA)


def read_manifest_page(root, *, page=0, expected_sha256=None):
    """Verified bounded consumer API; no archive extraction or arbitrary filesystem reads."""
    raw = safe_path(root, MANIFEST_PATH).read_bytes()
    if expected_sha256 is not None and hashlib.sha256(raw).hexdigest() != expected_sha256:
        raise ValueError('Manifest identity mismatch')
    manifest = json.loads(raw)
    if manifest.get('schema_version') != SCHEMA or manifest.get('page_size') != MANIFEST_PAGE_SIZE:
        raise ValueError('Unsupported artifact manifest contract')
    if page < 0 or page >= len(manifest['pages']):
        raise ValueError('Manifest page out of range')
    entry = manifest['pages'][page]
    verify_record(root, entry)
    document = json.loads(safe_path(root, entry['path']).read_bytes())
    if (document.get('schema_version') != SCHEMA or document.get('offset') != page * MANIFEST_PAGE_SIZE
            or len(document['artifacts']) > MANIFEST_PAGE_SIZE):
        raise ValueError('Invalid artifact manifest page')
    for artifact in document['artifacts']:
        verify_record(root, artifact)
    return dict(artifacts=document['artifacts'], total=manifest['artifact_count'],
                next_page=page + 1 if page + 1 < len(manifest['pages']) else None)


def publication_records(root):
    """Expand transport references for registration without losing individual discoverability."""
    manifest = json.loads(safe_path(root, MANIFEST_PATH).read_bytes())
    count, seen = 0, set()
    for page in range(len(manifest['pages'])):
        for entry in read_manifest_page(root, page=page)['artifacts']:
            if entry['path'] in seen:
                raise ValueError('Duplicate manifest artifact')
            seen.add(entry['path'])
            count += 1
            yield entry
    if count != manifest['artifact_count']:
        raise ValueError('Incomplete artifact manifest')
    for entry in manifest['pages'] + [manifest['archive']]:
        verify_record(root, entry)
        yield entry
    yield file_record(root, MANIFEST_PATH, 'artifact_manifest')


def save_publication_checkpoint(root, binding, result):
    document = dict(binding=binding, result=result,
                    manifest=file_record(root, MANIFEST_PATH, 'artifact_manifest'))
    atomic_write(Path(root) / 'publication-checkpoint.json', canonical_bytes(dict(
        digest=hashlib.sha256(canonical_bytes(document)).hexdigest(), document=document)))
    atomic_write(pending_pointer(root, binding), canonical_bytes(dict(
        directory=Path(root).name, checkpoint_digest=hashlib.sha256(canonical_bytes(document)).hexdigest())))


def pending_pointer(root, binding):
    stable = {key: value for key, value in binding.items() if key != 'attempt'}
    return Path(root).parent / ('publication-pending-' + hashlib.sha256(canonical_bytes(stable)).hexdigest() + '.json')


def acknowledge_publication(root, binding):
    pending_pointer(root, binding).unlink(missing_ok=True)


def load_publication_checkpoint(root, binding):
    source = Path(root)
    pointer = pending_pointer(root, binding)
    expected_digest = None
    if pointer.exists():
        saved = json.loads(pointer.read_bytes())
        directory = saved['directory']
        if Path(directory).name != directory:
            raise ValueError('Invalid publication checkpoint directory')
        source = safe_path(Path(root).parent, directory)
        expected_digest = saved['checkpoint_digest']
    path = source / 'publication-checkpoint.json'
    if not path.exists():
        return None
    envelope = json.loads(path.read_bytes())
    document = envelope['document']
    stable = lambda value: {key: child for key, child in value.items() if key != 'attempt'}
    if (hashlib.sha256(canonical_bytes(document)).hexdigest() != envelope['digest']
            or (expected_digest is not None and expected_digest != envelope['digest'])
            or stable(document['binding']) != stable(binding)):
        raise ValueError('Publication checkpoint integrity or task binding mismatch')
    verify_record(source, document['manifest'])
    # Verify the complete inventory before using a saved completion.
    for entry in publication_records(source):
        if source != Path(root):
            destination = safe_path(root, entry['path'])
            destination.parent.mkdir(parents=True, exist_ok=True)
            with safe_path(source, entry['path']).open('rb') as original:
                fd = os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
                with os.fdopen(fd, 'wb') as target:
                    shutil.copyfileobj(original, target)
            verify_record(root, entry)
    result = document['result']
    if source != Path(root):
        result = result | {'task_attempt': binding['attempt'], 'publication_replay': dict(
            original_attempt=document['binding']['attempt'], checkpoint_digest=envelope['digest'])}
    return result
