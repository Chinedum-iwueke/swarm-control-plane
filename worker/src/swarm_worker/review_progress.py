"""Content-free Codex event telemetry for independent reviews."""
import json
from datetime import UTC, datetime


class ReviewProgress:
    def __init__(self, path, error_log=None):
        self.path = path
        self.error_log = error_log
        self.first_response_at = None
        self.last_progress_at = None
        self.tool_events = 0
        self.provider_errors = 0

    def observe(self, event):
        kind = event.get('type')
        item = event.get('item') or {}
        if not isinstance(item, dict):
            return
        label = None
        if kind in {'thread.started', 'turn.started'}:
            label = kind
        elif kind in {'error', 'turn.failed'}:
            label = 'provider_error'
            self.provider_errors += 1
            from swarm_worker.provider_capacity import CAPACITY_MARKERS
            message = str(event.get('message', '')) + str(event.get('error', ''))
            if self.error_log and any(marker in message.lower() for marker in CAPACITY_MARKERS):
                # Preserve circuit detection without retaining free-form provider text.
                with self.error_log.open('a', encoding='utf-8') as output:
                    output.write('Provider usage limit reported in structured event.\n')
        elif kind == 'turn.completed':
            label = 'turn_completed'
        elif kind in {'item.started', 'item.updated', 'item.completed'}:
            if item.get('type') in {'command_execution', 'mcp_tool_call', 'web_search'}:
                label = 'tool_activity'
                self.tool_events += 1
            elif item.get('type') == 'agent_message':
                label = 'response_activity'
        if label is None:
            return
        now = datetime.now(UTC).isoformat()
        if label in {'tool_activity', 'response_activity', 'turn_completed'}:
            self.first_response_at = self.first_response_at or now
            self.last_progress_at = now
        with self.path.open('a', encoding='utf-8') as output:
            output.write(json.dumps({'at': now, 'milestone': label}) + '\n')

    def snapshot(self):
        return {'first_response_at': self.first_response_at,
                'last_progress_at': self.last_progress_at,
                'tool_events': self.tool_events, 'provider_errors': self.provider_errors}

    def timeout_reason(self):
        if self.provider_errors:
            return 'review_timeout_after_provider_error'
        return ('review_timeout_after_progress' if self.first_response_at
                else 'review_timeout_no_observable_response')


async def consume_review_events(stream, progress):
    # Bounded chunks avoid StreamReader's line limit for large tool results.
    pending = bytearray()
    oversized = False
    while chunk := await stream.read(8192):
        for part in chunk.splitlines(keepends=True):
            if not oversized:
                pending.extend(part)
                if len(pending) > 262144:
                    pending.clear()
                    oversized = True
            if part.endswith(b'\n'):
                if not oversized:
                    try:
                        event = json.loads(pending)
                        if isinstance(event, dict):
                            progress.observe(event)
                    except (ValueError, UnicodeError):
                        pass
                pending.clear()
                oversized = False
