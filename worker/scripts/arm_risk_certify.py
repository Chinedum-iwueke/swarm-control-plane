"""Offline seal for one stopped, expired Arm A paper service. No network client."""

import fcntl
import json
import os
import subprocess
import sys
from contextlib import ExitStack
from decimal import Decimal
from pathlib import Path

from arm_a_supervisor import STOP, now, open_book, pinned_commit
from bt.institutional.arm_a_risk import mac
from bt.institutional.receipt import digest


def drills(root):
    # No supervisor credentials in the test process. Only committed test inputs.
    paths = ["scripts/arm_risk_drills.py", "tests", "src/bt"]
    if subprocess.check_output(
        ["git", "status", "--porcelain", "--", *paths], cwd=root
    ):
        raise ValueError("Unpinned fault injection harness")
    output = subprocess.check_output(
        [sys.executable, paths[0]],
        cwd=root,
        env={
            "PYTHONPATH": os.pathsep.join([str(root / "src"), str(root)]),
            "PATH": os.defpath,
        },
        timeout=120,
    )
    return json.loads(output)


def seal(book, at, commit, results):
    if at < book.end or commit != book.policy["source_commit"] or not STOP.exists():
        raise ValueError("Require expired stopped paper book and pinned revision")
    head = book.reconcile(shutdown=True)
    if (
        Decimal(head["quantity"])
        or Decimal(head["remaining"])
        or head["protecting"]
        or list(book.pending())
    ):
        raise ValueError("Pending paper exposure or acknowledgements")
    body = {
        "mandate": book.mandate,
        "at": at,
        "commit": commit,
        "head": head["event_id"],
        "sequence": head["sequence"],
        "net": head["net"],
        "drills": results,
        "stopped": True,
        "order_rights": False,
    }
    return {
        "body": body,
        "signature": mac(book.keys["execution"], "shutdown:" + digest(body)),
    }


def main():
    with ExitStack() as locks:
        for role in ("runner", "feed", "watch"):
            handle = locks.enter_context(open(role + ".lock", "a"))
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if not STOP.exists():
            raise ValueError("Missing emergency stop latch")
        book = open_book()
        spool = Path(os.environ["ARM_A_DECISION_SPOOL"]) / book.agent
        if any(not p.with_suffix(".ack").is_file() for p in spool.glob("*.json")):
            raise ValueError("Pending decisions")
        results = drills(Path(os.environ["BT_ROOT"]).resolve())
        print(json.dumps(seal(book, now(), pinned_commit(), results), sort_keys=True))


if __name__ == "__main__":
    main()
