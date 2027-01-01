"""Capture a finite public VPS1 sample for offline ARM-DATA-007 replay. No fleet or API client."""

import hashlib
import os
import secrets
import threading
import time
from pathlib import Path


def main():
    from arm_a_coverage import refresh, vps1
    from arm_a_shared_feed import HistoryWorker
    from arm_a_supervisor import pinned_commit
    from bt.institutional.arm_a_surveillance import observe
    from bt.institutional.receipt import canonical_bytes

    os.umask(0o077)
    if any(Path.cwd().iterdir()):
        raise ValueError("use a new empty sample directory")
    commit = pinned_commit()
    key = secrets.token_hex(32).encode()
    (Path.cwd() / "sample.key").write_bytes(key)
    Path("release").write_text(commit)
    os.environ.update(
        ARM_A_DATA_ROOT=str(Path.cwd()),
        ARM_A_SIGNING_KEY_FILE=str(Path.cwd() / "sample.key"),
    )
    stop = threading.Event()
    started = time.monotonic()
    with Path("samples").open("x") as log:

        def record(frame):
            receipt = frame["receipt"]
            result = receipt["result"]
            group = result["groups"]["linear_usdt_perpetual"]
            print(
                receipt["receipt_digest"],
                hashlib.sha256(canonical_bytes(frame)).hexdigest(),
                result["as_of"],
                time.time_ns() // 1000000,
                group["subscribed"],
                group["fresh"],
                file=log,
                flush=True,
            )
            if time.monotonic() - started >= 165:
                stop.set()

        worker = HistoryWorker(Path("rolling.sqlite"))
        try:
            with vps1() as tunnel:
                observe(
                    tunnel,
                    refresh,
                    key,
                    commit,
                    record,
                    frame_worker=worker,
                    event_db=Path("events.sqlite"),
                    stop=stop,
                )
        finally:
            worker.close()


if __name__ == "__main__":
    main()
