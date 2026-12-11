import asyncio
import json

import pytest

from swarm_worker.review_progress import ReviewProgress, consume_review_events


@pytest.mark.asyncio
async def test_progress_never_retains_event_contents(tmp_path):
    progress = ReviewProgress(tmp_path / 'progress.jsonl')
    stream = asyncio.StreamReader()
    events = [
        {'type': 'thread.started'},
        {'type': 'item.completed', 'item': {'type': 'reasoning', 'text': 'PRIVATE'}},
        {'type': 'item.started', 'item': {'type': 'command_execution', 'command': 'SECRET'}},
        {'type': 'item.completed', 'item': {'type': 'agent_message', 'text': 'SECRET'}},
        {'type': 'error', 'message': 'SECRET'},
    ]
    data = b'\n'.join(json.dumps(e).encode() for e in events) + b'\n'
    for i in range(0, len(data), 13):
        stream.feed_data(data[i:i+13])
    stream.feed_eof()
    await consume_review_events(stream, progress)
    text = progress.path.read_text()
    assert 'SECRET' not in text and 'PRIVATE' not in text
    assert progress.first_response_at and progress.last_progress_at
    assert progress.tool_events == 1 and progress.provider_errors == 1
    assert progress.timeout_reason() == 'review_timeout_after_provider_error'


@pytest.mark.asyncio
async def test_oversized_event_does_not_block_following_progress(tmp_path):
    progress = ReviewProgress(tmp_path / 'progress.jsonl')
    stream = asyncio.StreamReader()
    stream.feed_data(json.dumps({'type': 'item.completed', 'text': 'x' * 300000}).encode() + b'\n')
    stream.feed_data(b'{"type":"turn.completed"}\n')
    stream.feed_eof()
    await consume_review_events(stream, progress)
    assert progress.timeout_reason() == 'review_timeout_after_progress'


def test_startup_is_not_model_progress(tmp_path):
    progress = ReviewProgress(tmp_path / 'progress.jsonl')
    progress.observe({'type': 'thread.started'})
    progress.observe({'type': 'turn.started'})
    assert progress.first_response_at is None
    assert progress.timeout_reason() == 'review_timeout_no_observable_response'


def test_capacity_errors_preserve_circuit_signal_without_contents(tmp_path):
    error_log = tmp_path / 'stderr.log'
    progress = ReviewProgress(tmp_path / 'progress.jsonl', error_log)
    progress.observe({'type': 'turn.failed', 'error': {'message': 'usage limit SECRET'}})
    assert 'usage limit' in error_log.read_text()
    assert 'SECRET' not in error_log.read_text()
