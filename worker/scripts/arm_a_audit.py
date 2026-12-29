"""One independent VM1 audit. No provider or execution credentials."""

import json
import os
import sqlite3
import ssl
from contextlib import closing
from itertools import zip_longest
from pathlib import Path

import httpx
from arm_a_reflect import observations
from bt.institutional.arm_a_audit import VERSION, evaluate
from bt.institutional.arm_a_risk import mac
from bt.institutional.receipt import digest


def sign(key, mandate, kind, body):
    return {"X-Audit-Signature": mac(key, digest([VERSION, mandate, kind, body]))}


def run(client, mandate, key, feed, commit, cache, book):
    if len(mandate) != 64 or not all(x in "0123456789abcdef" for x in mandate):
        raise ValueError("Invalid mandate")
    url = "/v1/arm-a/audits/" + mandate + "/"
    data = (
        client.get(url + "inputs", headers=sign(key, mandate, "inputs", {}))
        .raise_for_status()
        .json()
    )
    if data["plan"]["mandate"] != mandate or data["plan"]["commit"] != commit:
        raise ValueError("Wrong audit scope")
    if data["gate"]["status"] != "eligible":
        return data["gate"]
    with closing(
        sqlite3.connect(book.resolve().as_uri() + "?mode=ro", uri=True)
    ) as ledger:
        local = ledger.execute(
            "SELECT event,payload,proof FROM paper_events LEFT JOIN paper_ack USING(event) WHERE portfolio=? ORDER BY seq",
            (data["plan"]["portfolio"],),
        )
        for row, event in zip_longest(local, data["events"]):
            if (
                not row
                or not event
                or row[0] != event["event_id"]
                or json.loads(row[1]) != event
                or not row[2]
            ):
                raise ValueError("Unreconciled VM1/VM2 ledger")
    with closing(
        sqlite3.connect(cache.resolve().as_uri() + "?mode=ro", uri=True)
    ) as db:
        db.execute("BEGIN")

        def read(name, start, end):
            return observations(
                db,
                {
                    "phase": "horizon",
                    "answer": {"listing": name},
                    "start": start,
                    "due": end,
                },
                feed,
                commit,
            )

        report = evaluate(data, read)
    response = (
        client.post(
            url + "reports", json=report, headers=sign(key, mandate, "reports", report)
        )
        .raise_for_status()
        .json()
    )
    if response["digest"] != digest(
        [VERSION, mandate, "audit_report", report["input_digest"], report]
    ):
        raise ValueError("Unbound audit receipt")
    return response


def main():
    env = os.environ
    url = env["ARM_A_AUDIT_URL"]
    if not url.startswith("https://"):
        raise ValueError("Private HTTPS required")
    with httpx.Client(
        base_url=url,
        trust_env=False,
        verify=ssl.create_default_context(cafile=env["SSL_CERT_FILE"]),
        timeout=120,
    ) as client:
        print(
            json.dumps(
                run(
                    client,
                    env["ARM_A_REFLECTION_MANDATE"],
                    Path(env["ARM_A_AUDIT_KEY_FILE"]).read_bytes().strip(),
                    Path(env["ARM_A_SIGNING_KEY_FILE"]).read_bytes().strip(),
                    env["ARM_A_BULLETPROOF_COMMIT"],
                    Path(env["ARM_A_REFLECTION_DB"]),
                    Path(env["ARM_A_RESERVATION_DB"]),
                )
            )
        )


if __name__ == "__main__":
    main()
