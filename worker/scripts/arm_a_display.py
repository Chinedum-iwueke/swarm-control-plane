"""Optional non-authorizing VM1 public display relay. No decision or account credentials."""

import os, ssl, hmac, gzip, time, json
from pathlib import Path
import httpx


def packet(frame, key):
    data = gzip.compress(
        json.dumps(
            dict(frame, registered_by="arm-a-coverage"), separators=(",", ":")
        ).encode(),
        1,
    )
    return dict(
        content=data,
        headers={
            "Content-Type": "application/octet-stream",
            "X-Arm-Signature": hmac.digest(
                key, b"arm-display-v1:" + data, "sha256"
            ).hex(),
        },
    )


def relay(path, key):
    tls = ssl.create_default_context(cafile=os.environ["SSL_CERT_FILE"])
    with httpx.Client(timeout=6, trust_env=False, verify=tls) as client:
        while True:
            try:
                frame = json.loads(Path(path).read_bytes())
                result = (
                    client.post(os.environ["ARM_A_DISPLAY_URL"], **packet(frame, key))
                    .raise_for_status()
                    .json()
                )
                if result != {
                    "receipt": frame["receipt"]["receipt_digest"],
                    "order_rights": False,
                }:
                    raise ValueError("unexpected receipt")
            except (OSError, ValueError, KeyError, httpx.HTTPError) as exc:
                print("public display unavailable", type(exc).__name__, flush=True)
            time.sleep(5)
