"""Read a bounded diagnostic without exposing any operator data."""

from datetime import datetime, timezone

import httpx

if __name__ == "__main__":
    with httpx.Client(
        transport=httpx.HTTPTransport(uds="/socket/mission.sock"), timeout=4
    ) as client:
        summary = (
            client.get("http://localhost/api/hosted/summary").raise_for_status().json()
        )
    stamp = datetime.fromisoformat(summary["provenance"]["generated_at"])
    if (
        not 0 <= (datetime.now(timezone.utc) - stamp).total_seconds() < 60
        or not summary["replay_available"]
    ):
        raise SystemExit(1)
