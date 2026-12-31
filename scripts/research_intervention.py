"""VS Code assisted research: bind, capture, test and report. Never requeue work."""

import argparse
import hashlib
import json
import os
import shlex
import subprocess
import sys
import time
from pathlib import Path
from uuid import UUID, uuid4

ROOT = Path.home() / ".local/state/invariance/interventions"
CHECKS = (
    "verify_field_availability",
    "check_point_in_time_alignment",
    "justify_numerical_choices",
    "define_replay_and_rounding",
    "check_support_and_partition_lengths",
    "specify_rival_and_discriminator",
    "verify_delivery_capacity",
)


def request(path, body=None):
    # Only UUID paths generated here reach the fixed loopback API. No tokens on disk.
    cmd = ["curl", "-q", "--noproxy", "127.0.0.1", "-fsS", "--max-time", "25"]
    if body is not None:
        cmd.extend(
            [
                "-H",
                "Content-Type:application/json",
                "-H",
                "X-Hermes-Intent:founder-action",
                "--data-binary",
                "@-",
            ]
        )
    cmd.append("http://127.0.0.1:8790/api/research/" + path)
    if sys.platform != "darwin":
        cmd = [
            "ssh",
            "-T",
            "-o",
            "BatchMode=yes",
            "-o",
            "ConnectTimeout=8",
            "mac2",
            shlex.join(cmd),
        ]
    response = subprocess.run(
        cmd,
        input=json.dumps(body).encode() if body else b"",
        stdout=subprocess.PIPE,
        check=True,
        timeout=40,
    )
    return json.loads(response.stdout)


def fingerprint(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def snapshot(root, files):
    result = {}
    for name in files:
        path = root / name
        if (
            Path(name).is_absolute()
            or ".." in Path(name).parts
            or path.is_symlink()
            or not path.resolve().is_relative_to(root)
            or ".git" in Path(name).parts
        ):
            raise ValueError("Supply explicit repository-relative regular files.")
        result[name] = (
            hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else None
        )
    return result


def save(path, data):
    temp = path.with_name(str(uuid4()))
    temp.write_text(json.dumps(data, indent=2))
    os.replace(temp, path)


def begin(task, files):
    target = request("intervention-targets/" + str(task))
    if target.get("binding_scope") == "discovery":
        valid = (target.get("status") == "failed" or (
            target.get("status") == "succeeded"
            and target.get("discovery_stage") in {"intelligence", "representation"}
            and target.get("handoff_rejection")
        )) and all(
            target.get(k)
            for k in (
                "mandate_id",
                "mandate_digest",
                "cycle_id",
                "cycle_digest",
                "discovery_stage",
                "plan_digest",
            )
        )
        if target.get("discovery_stage") == "data_admission":
            valid = valid and target.get("handoff_rejection") and target.get("candidate_digest")
    else:
        valid = target.get("source_candidate_digest")
    if str(task) != target["id"] or not valid:
        raise ValueError("Unexpected task binding.")
    root = Path.cwd().resolve()
    before = snapshot(root, files)
    if not any(before.values()):
        raise ValueError("Include at least one existing file.")
    session = uuid4()
    directory = ROOT / str(session)
    directory.mkdir(mode=0o700, parents=True)
    save(
        directory / "start.json",
        {"root": str(root), "target": target, "before": before, "started": time.time()},
    )
    return {"session": str(session), "target": target, "files": list(before)}


def test(directory, start, cmd):
    if not cmd or (directory / "report.json").exists():
        raise ValueError("Supply a regression command for an unpublished session.")
    (directory / "passed.json").unlink(missing_ok=True)
    root = Path(start["root"])
    before = start["before"]
    after = snapshot(root, before)
    if before == after:
        raise ValueError("No tracked intervention file has changed.")
    log = directory / "test.log"
    with log.open("wb") as out:
        result = subprocess.run(
            cmd,
            cwd=root,
            stdout=out,
            stderr=subprocess.STDOUT,
            timeout=1800,
            check=False,
        )
    if result.returncode or after != snapshot(root, before):
        raise ValueError(f"Regression failed or changed inputs; inspect {log}.")
    receipt = {
        "after": after,
        "command": cmd,
        "exit_code": 0,
        "output_digest": hashlib.sha256(log.read_bytes()).hexdigest(),
        "binding": fingerprint(start),
    }
    save(directory / "passed.json", receipt)
    return {"test_receipt_digest": fingerprint(receipt), "log": str(log)}


def prepare(directory, start, args):
    receipt = json.loads((directory / "passed.json").read_text())
    if (
        receipt["binding"] != fingerprint(start)
        or receipt["exit_code"] != 0
        or receipt["output_digest"]
        != hashlib.sha256((directory / "test.log").read_bytes()).hexdigest()
        or receipt["after"] != snapshot(Path(start["root"]), start["before"])
    ):
        raise ValueError("Evidence changed. Retest the correction.")
    t = start["target"]
    report = {
        "intervention_id": directory.name,
        "expected_plan_digest": t["plan_digest"],
        "expected_attempt": t["attempt_count"],
        "task_id": t["id"],
        "before_digest": fingerprint(start["before"]),
        "after_digest": fingerprint(receipt["after"]),
        "test_receipt_digest": fingerprint(receipt),
        "regression_test": args.test_id,
        "reason": args.reason,
        "change": args.change,
        "stage": args.stage,
        "kind": args.kind,
        "operator_seconds": args.seconds,
    }
    if t.get("binding_scope") == "discovery":
        stage = (
            "representation"
            if t["discovery_stage"] == "representation"
            else "discovery"
        )
        if args.stage != stage:
            raise ValueError(f"Use --stage {stage} for this discovery task.")
        if t.get("handoff_rejection"):
            report["expected_handoff_rejection"] = t["handoff_rejection"]
        report.update(
            mandate_id=t["mandate_id"],
            expected_mandate_digest=t["mandate_digest"],
            expected_cycle_digest=t["cycle_digest"],
            discovery_stage=t["discovery_stage"],
        )
    else:
        report.update(
            expected_campaign_digest=t["campaign_digest"],
            source_candidate_id=t["source_candidate_id"],
            source_candidate_digest=t["source_candidate_digest"],
        )
    if args.check:
        report["discovery_check"] = args.check
    if not (
        10 <= len(args.reason.strip()) <= 1000
        and 10 <= len(args.change.strip()) <= 1000
        and 3 <= len(args.test_id.strip()) <= 300
        and args.seconds > 0
    ):
        raise ValueError("Check report lengths and positive operator time.")
    return report


def main():
    os.umask(0o077)
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="action", required=True)
    lookup = sub.add_parser("inspect")
    lookup.add_argument("task", type=UUID)
    new = sub.add_parser("begin")
    new.add_argument("task", type=UUID)
    new.add_argument("files", nargs="+")
    run = sub.add_parser("test")
    run.add_argument("session", type=UUID)
    run.add_argument("command", nargs=argparse.REMAINDER)
    report = sub.add_parser("report")
    report.add_argument("session", type=UUID)
    report.add_argument(
        "--stage",
        choices=[
            "discovery",
            "representation",
            "method",
            "engineering",
            "review",
            "execution",
            "publication",
            "memory",
        ],
        required=True,
    )
    report.add_argument(
        "--kind",
        choices=[
            "clarification",
            "scientific_correction",
            "implementation_repair",
            "infrastructure_recovery",
            "manual_reconciliation",
        ],
        required=True,
    )
    for flag in ("test-id", "reason", "change"):
        report.add_argument("--" + flag, required=True)
    report.add_argument("--seconds", type=int, required=True)
    report.add_argument("--check", choices=CHECKS)
    sub.add_parser("retry").add_argument("session", type=UUID)
    args = p.parse_args()
    if args.action == "inspect":
        return request("intervention-targets/" + str(args.task))
    if args.action == "begin":
        return begin(args.task, args.files)
    directory = ROOT / str(args.session)
    start = json.loads((directory / "start.json").read_text())
    if args.action == "test":
        return test(directory, start, args.command)
    path = directory / "report.json"
    if args.action == "report":
        if path.exists():
            raise ValueError("Report already frozen. Use retry.")
        body = prepare(directory, start, args)
        save(path, body)
    body = json.loads(path.read_text())
    target = start["target"]
    if target.get("binding_scope") == "discovery":
        endpoint = f"discovery-cycles/{UUID(target['cycle_id'])}/interventions"
    else:
        endpoint = f"campaigns/{UUID(target['campaign_id'])}/interventions"
    ack = request(endpoint, body)
    if not ack.get("event_digest") or ack.get("execution_authority") is not False:
        raise ValueError("Missing ledger acknowledgement. Inspect before retry.")
    save(directory / "ack.json", ack)
    return ack


if __name__ == "__main__":
    try:
        print(json.dumps(main(), indent=2))
    except (ValueError, KeyError, OSError, subprocess.SubprocessError) as exc:
        raise SystemExit(str(exc)) from exc
