"""Relay signed Bulletproof stdout to the existing receipt registry. No venue access."""

import json
import os
import sys
from pathlib import Path

import httpx


def publish(client, frame):
    receipt = frame["receipt"]
    if receipt["milestone"] not in {"ARM-A-002", "ARM-A-003"} or set(frame) != {
        "signature",
        "receipt",
    }:
        raise ValueError("Expected a signed Arm A receipt")
    producer = "arm-a-risk" if receipt["milestone"] == "ARM-A-003" else "arm-a-coverage"
    response = client.post(
        "/v1/research/quantitative-receipts",
        json={**frame, "registered_by": producer},
    )
    response.raise_for_status()
    registered = response.json()
    if (
        registered["receipt"] != receipt
        or registered["receipt_digest"] != receipt["receipt_digest"]
    ):
        raise RuntimeError("Receipt replay mismatch")
    return registered["receipt_digest"]


def main():
    base = os.environ["SWARM_API_URL"].rstrip("/").removesuffix("/v1")
    token = Path(os.environ["ARM_A_PUBLISH_TOKEN_FILE"]).read_text().strip()
    with httpx.Client(
        base_url=base,
        headers={"Authorization": f"Bearer {token}"},
        timeout=15,
        trust_env=False,
    ) as client:
        for line in sys.stdin:
            frame = json.loads(line)
            print(publish(client, frame), flush=True)


if __name__ == "__main__":
    main()
