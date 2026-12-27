"""Single VM1 public collector for the union of pinned paper universes."""

import fcntl
import os
from pathlib import Path

from arm_a_coverage import run, vps1
from arm_a_supervisor import pinned_commit, write


def main():
    path = Path(os.environ["ARM_A_SHARED_FRAME"])
    symbols = sorted(set(os.environ["ARM_A_SHARED_SYMBOLS"].split(",")))
    key = Path(os.environ["ARM_A_SIGNING_KEY_FILE"]).read_bytes().strip()
    commit = pinned_commit()
    with path.with_suffix(".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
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
