"""Read-only VM1 comparison bridge. No order, risk grant or inference client."""

import argparse
import json
import os
import sqlite3
import ssl
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

import httpx
from arm_a_reflect import observations, reconcile
from bt.exec.shadow import replay_journal
from bt.institutional.arm_a_comparison import VERSION, evaluate
from bt.institutional.arm_a_risk import mac
from bt.institutional.receipt import digest


def signed(key, cohort, kind, data):
    return {"X-Comparison-Signature": mac(key, digest([VERSION, cohort, kind, data]))}


def endpoint(cohort):
    if len(cohort) != 64 or not all(c in "abcdef0123456789" for c in cohort):
        raise ValueError("Invalid cohort")
    return f"/v1/arm-a/comparisons/{cohort}/"


def score(client, cohort, key, feed, commit, mandate, cache, book):
    base = endpoint(cohort)
    data = (
        client.get(base + "inputs", headers=signed(key, cohort, "inputs", {}))
        .raise_for_status()
        .json()
    )
    if (
        data["plan"]["mandate"] != mandate
        or data["plan"]["commit"] != commit
        or data["cohort"] != cohort
    ):
        raise ValueError("Unrelated experiment")
    reconcile(book, data["events"])
    with closing(
        sqlite3.connect(cache.resolve().as_uri() + "?mode=ro", uri=True)
    ) as db:

        def read_points(listing, start, end):
            job = {
                "phase": "horizon",
                "answer": {"listing": listing},
                "start": start,
                "due": end,
            }
            return observations(db, job, feed, commit)

        report = evaluate(data, read_points)
    receipt = (
        client.post(
            base + "reports",
            json=report,
            headers=signed(key, cohort, "reports", report),
        )
        .raise_for_status()
        .json()
    )
    if receipt["digest"] != digest([cohort, "report", report["input_digest"], report]):
        raise ValueError("Unrelated report acknowledgement")
    return receipt


def signal(path, cohort, role):
    """Read one sealed SHADOW-001 segment. Never reconstruct an unrecorded decision."""
    raw = path.read_bytes()
    with TemporaryDirectory() as folder:
        snapshot = Path(folder) / "segment"
        snapshot.write_bytes(raw)
        replay = replay_journal(snapshot)
    if (
        not replay["sealed"]
        or replay["capital_or_order_authority"]
        or replay["event_count"] != 3
    ):
        raise ValueError("Sealed comparison segment required")
    event = json.loads(raw.splitlines()[1])
    payload = event["payload"]
    if (
        event["event_type"] != "comparison_signal"
        or payload["cohort"] != cohort
        or payload["route"] != role
        or payload["candidate"] != replay["bindings"]["candidate_digest"]
        or payload["snapshot"] != replay["bindings"]["dataset_digest"]
        or replay["bindings"]["cost_model_digest"] != cohort
    ):
        raise ValueError("Unbound comparative signal")
    return {
        k: payload[k]
        for k in (
            "route",
            "anchor",
            "candidate",
            "snapshot",
            "side",
            "action",
            "listing",
            "probability_ppm",
        )
    } | {"journal_digest": replay["journal_digest"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("role", choices=["B", "C", "EVALUATOR"])
    parser.add_argument("--segment", type=Path)
    args = parser.parse_args()
    env = os.environ
    cohort = env["ARM_A_COMPARISON_COHORT"]
    url = env["ARM_A_COMPARISON_URL"]
    if not url.startswith("https://"):
        raise ValueError("Private HTTPS transport required")
    key = Path(env[f"ARM_A_COMPARISON_{args.role}_FILE"]).read_bytes().strip()
    with httpx.Client(
        base_url=url,
        verify=ssl.create_default_context(cafile=env["SSL_CERT_FILE"]),
        trust_env=False,
        timeout=60,
    ) as client:
        if args.role == "EVALUATOR":
            result = score(
                client,
                cohort,
                key,
                Path(env["ARM_A_SIGNING_KEY_FILE"]).read_bytes().strip(),
                env["ARM_A_BULLETPROOF_COMMIT"],
                env["ARM_A_REFLECTION_MANDATE"],
                Path(env["ARM_A_REFLECTION_DB"]),
                Path(env["ARM_A_RESERVATION_DB"]),
            )
        elif args.segment:
            body = signal(args.segment, cohort, args.role)
            result = (
                client.post(
                    endpoint(cohort) + "signal",
                    json=body,
                    headers=signed(key, cohort, "signal", body),
                )
                .raise_for_status()
                .json()
            )
        else:
            body = {"route": args.role}
            result = (
                client.get(
                    endpoint(cohort) + "opportunity",
                    params=body,
                    headers=signed(key, cohort, "opportunity", body),
                )
                .raise_for_status()
                .json()
            )
        print(json.dumps(result))


if __name__ == "__main__":
    main()
