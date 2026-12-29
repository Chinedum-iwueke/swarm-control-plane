"""Single VM1 public collector for the union of pinned paper universes."""

import fcntl
import os
import threading
import time
from pathlib import Path

from arm_a_coverage import run, vps1
from arm_a_supervisor import now, pinned_commit, write
from bt.institutional import arm_a_competency as competency


def collect_specs(path, symbols, key):
    while True:
        try:
            with vps1() as tunnel:
                data = competency.capture(tunnel, symbols, now, key)
            write(path, data)
        except Exception as exc:  # noqa: BLE001 - invalidate the snapshot on any collection error
            write(path, {"blocked": True, "stamp": now()})
            print("Specification collection blocked", type(exc).__name__, flush=True)
            time.sleep(30)
        else:
            time.sleep(competency.REFRESH_MS / 1000)


def main():
    path = Path(os.environ["ARM_A_SHARED_FRAME"])
    symbols = sorted(set(os.environ["ARM_A_SHARED_SYMBOLS"].split(",")))
    key = Path(os.environ["ARM_A_SIGNING_KEY_FILE"]).read_bytes().strip()
    commit = pinned_commit()
    with path.with_suffix(".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        threading.Thread(
            target=collect_specs,
            args=(path.with_suffix(".specs"), symbols, key),
            daemon=True,
        ).start()
        with vps1() as tunnel:
            run(
                tunnel,
                key,
                commit,
                symbols,
                lambda frame: write(path, frame),
            )


if __name__ == "__main__":
    main()
