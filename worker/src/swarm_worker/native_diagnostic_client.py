"""Fixed-command AEP-003 transport for trusted method-episode tool adapters."""
import asyncio
import json
import os
from pathlib import Path
import signal
import re
import subprocess

from swarm_worker.engineering_episode import EpisodeIntegrityError, canonical_digest
from swarm_worker.method_episode import bounded
from swarm_worker.diagnostic_resources import CONTRACT, DiagnosticCapacityError, validate_resources


TOOLS = frozenset({'design_adequacy_v1', 'event_support_v1',
                   'requirements_feasibility_v1', 'residual_calibration_v1',
                   'reproducibility_fixtures_v1'})


class NativeDiagnosticProcessFailure(EpisodeIntegrityError):
    """Sanitized process evidence; never expose raw logs to the model."""

    def __init__(self, *, tool, source_commit, subject_digest, returncode, stderr_digest):
        self.receipt = dict(schema_version='native-diagnostic-process-failure-v1',
            tool=tool, source_commit=source_commit, subject_digest=subject_digest,
            returncode=returncode, stderr_digest=stderr_digest,
            scientific_approval=False, execution_authority=False)
        super().__init__(f'native diagnostic exited {returncode}; stderr digest={stderr_digest}')


def referenced_catalog(payload, catalog):
    """Keep the transitive hash-reference closure; full history stays in the episode."""
    if any(canonical_digest(value) != key for key, value in catalog.items()):
        raise EpisodeIntegrityError('diagnostic catalog custody mismatch')
    selected = {}
    pending = [payload]
    while pending:
        value = pending.pop()
        if isinstance(value, dict):
            pending.extend(value.values())
            pending.extend(value.keys())
        elif isinstance(value, list):
            pending.extend(value)
        elif isinstance(value, str):
            for key in re.findall(r'(?<![a-f0-9])[a-f0-9]{64}(?![a-f0-9])', value):
                if key in catalog and key not in selected:
                    selected[key] = catalog[key]
                    pending.append(catalog[key])
    return selected


class NativeDiagnosticClient:
    def __init__(self, repository: Path, python: Path, source_commit: str):
        self.repository, self.python, self.source = repository.resolve(), python.absolute(), source_commit
        self._resources = None

    def resource_contract(self):
        if self._resources is not None:
            return self._resources
        path = 'src/bt/governance/diagnostic_resources.py'
        try:
            listing = subprocess.check_output(['git', '-C', str(self.repository),
                'ls-tree', self.source, '--', path], stderr=subprocess.PIPE, timeout=10)
            if not listing.strip():
                # Old immutable sources retain their actual 16-document boundary.
                self._resources = {**CONTRACT, 'schema_version': 'native-diagnostic-resources-legacy',
                                   'max_documents': 16}
            else:
                source = subprocess.check_output(['git', '-C', str(self.repository),
                    'show', f'{self.source}:{path}'], stderr=subprocess.PIPE, timeout=10)
                from swarm_worker import diagnostic_resources
                if source != Path(diagnostic_resources.__file__).read_bytes():
                    raise DiagnosticCapacityError('Pinned native resource contract differs; await compatible source/worker release')
                self._resources = dict(CONTRACT)
        except (subprocess.SubprocessError, OSError) as exc:
            raise DiagnosticCapacityError('Cannot verify pinned native resource contract; await source availability') from exc
        return self._resources

    def check_resources(self, *, tool, subject_digest, payload, catalog):
        request = dict(schema_version='native-diagnostic-request-v1', tool=tool,
            source_commit=self.source, subject_digest=subject_digest, payload=payload)
        return validate_resources(request, catalog, self.resource_contract())

    async def run(self, *, tool, subject_digest, payload, catalog, work_limit, timeout):
        if tool not in TOOLS:
            raise EpisodeIntegrityError('unregistered native diagnostic tool')
        if type(work_limit) is not int or not 1 <= work_limit <= 10000000 or not 0 < timeout <= 7200:
            raise EpisodeIntegrityError('invalid diagnostic execution bound')
        if tool == 'residual_calibration_v1':
            declared = payload.get('design', {}).get('calibration', {}).get('max_work_units')
            if type(declared) is not int or declared > work_limit:
                raise EpisodeIntegrityError('calibration exceeds episode reservation')
        if tool == 'reproducibility_fixtures_v1':
            declared = payload.get('max_work_units')
            if type(declared) is not int or not 1 <= declared <= work_limit:
                raise EpisodeIntegrityError('fixture computation exceeds episode reservation')
        request = dict(schema_version='native-diagnostic-request-v1', tool=tool,
            source_commit=self.source, subject_digest=subject_digest, payload=payload)
        if tool == 'design_adequacy_v1':
            catalog = referenced_catalog(payload, catalog)
        self.check_resources(tool=tool, subject_digest=subject_digest, payload=payload, catalog=catalog)
        from swarm_worker.scientific_packet import canonical, pack, STORAGE_BYTES, WIRE_BYTES, unpack, FORMAT
        envelope = bounded(dict(request=request, evidence_catalog=catalog), STORAGE_BYTES)
        if len(canonical(envelope)) > 262144:
            envelope = pack(envelope, purpose='native-diagnostic-input')
        # No shell, model-provided command, network tool or inherited auth variables.
        process = await asyncio.create_subprocess_exec(str(self.python),
            str(self.repository/'scripts/run_native_diagnostic.py'), cwd=self.repository,
            env={'PATH': '/usr/bin:/bin', 'PYTHONPATH':str(self.repository/'src'),
                 'PYTHONDONTWRITEBYTECODE':'1', 'LANG':'C.UTF-8'},
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE, start_new_session=True)

        async def read(stream):
            chunks, size = [], 0
            while chunk := await stream.read(8192):
                size += len(chunk)
                if size > WIRE_BYTES:
                    raise EpisodeIntegrityError('diagnostic output exceeds bound')
                chunks.append(chunk)
            return b''.join(chunks)

        async def exchange():
            process.stdin.write(json.dumps(envelope, sort_keys=True, separators=(',', ':'), allow_nan=False).encode())
            await process.stdin.drain()
            process.stdin.close()
            stdout, stderr = await asyncio.gather(read(process.stdout), read(process.stderr))
            await process.wait()
            return stdout, stderr

        task = asyncio.create_task(exchange())
        try:
            stdout, stderr = await asyncio.wait_for(task, timeout)
            if process.returncode:
                # Do not reinterpret an infrastructure traceback as scientific evidence.
                raise NativeDiagnosticProcessFailure(tool=tool, source_commit=self.source,
                    subject_digest=subject_digest, returncode=process.returncode,
                    stderr_digest=canonical_digest(stderr.decode(errors="replace")))
            try:
                receipt = json.loads(stdout)
            except ValueError as exc:
                raise EpisodeIntegrityError('Native diagnostic returned invalid JSON') from exc
            if receipt.get('schema_version') == FORMAT:
                receipt = unpack(receipt, purpose='native-diagnostic-output')
            elif len(stdout) > 262144:
                raise EpisodeIntegrityError('Large diagnostic output requires segmented transport')
            if (receipt.get('schema_version') != 'native-diagnostic-receipt-v1'
                    or receipt.get('receipt_digest') != canonical_digest({k:v for k,v in receipt.items() if k!='receipt_digest'})
                    or receipt.get('request_digest') != canonical_digest(request)
                    or receipt.get('evidence_catalog_digest') != canonical_digest(catalog)
                    or receipt.get('source_commit') != self.source
                    or receipt.get('subject_digest') != subject_digest
                    or receipt.get('tool') != tool
                    or any(receipt.get(key) is not False for key in
                           ('execution_authority','scientific_certification','market_data_used'))):
                raise EpisodeIntegrityError('native diagnostic custody mismatch')
            return receipt
        finally:
            if process.returncode is None:
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                await process.wait()
            if not task.done():
                task.cancel()
            await asyncio.gather(task, return_exceptions=True)
