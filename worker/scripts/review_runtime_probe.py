"""One explicitly operator-authorized, bounded read-only reviewer runtime probe."""
import asyncio
import json
import os
from pathlib import Path
import time

from swarm_worker.review_progress import ReviewProgress, consume_review_events


async def main():
    root = Path(os.environ['REVIEW_PROBE_DIRECTORY'])
    root.mkdir(mode=0o700, parents=True, exist_ok=False)
    schema = root / 'schema.json'
    schema.write_text(json.dumps({'type': 'object', 'additionalProperties': False,
        'properties': {'status': {'type': 'string', 'enum': ['ready']}}, 'required': ['status']}))
    progress = ReviewProgress(root / 'progress.jsonl')
    start = time.monotonic()
    with (root / 'stderr.log').open('wb') as stderr:
        proc = await asyncio.create_subprocess_exec('codex', 'exec', '--json',
            '--ignore-user-config', '--ephemeral', '--sandbox', 'read-only',
            '-c', 'features.plugins=false', '-c', 'features.apps=false',
            '-c', 'features.remote_plugin=false',
            '-c', 'sandbox_workspace_write.network_access=false',
            '--model', 'gpt-6.3-astra', '--output-schema', str(schema),
            '--output-last-message', str(root / 'response.json'), '-',
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=stderr)
        proc.stdin.write(b'Read-only connectivity diagnostic. Do not call tools or inspect files. Return status ready.\n')
        await proc.stdin.drain()
        proc.stdin.close()
        reader = asyncio.create_task(consume_review_events(proc.stdout, progress))
        timed_out = False
        try:
            await asyncio.wait_for(proc.wait(), 120)
        except TimeoutError:
            timed_out = True
            proc.terminate()
            try:
                await asyncio.wait_for(proc.wait(), 5)
            except TimeoutError:
                proc.kill()
                await proc.wait()
        await reader
    output = root / 'response.json'
    ready = False
    if output.exists() and not timed_out and proc.returncode == 0:
        try:
            ready = json.loads(output.read_text()) == {'status': 'ready'}
        except ValueError:
            pass
    receipt = {'ready': ready, 'timed_out': timed_out, 'return_code': proc.returncode,
        'elapsed_seconds': time.monotonic() - start, 'progress': progress.snapshot(),
        'scope': 'single_call_read_only_connectivity_not_scientific_validation'}
    (root / 'receipt.json').write_text(json.dumps(receipt, indent=2))
    print(json.dumps(receipt), flush=True)


asyncio.run(main())
