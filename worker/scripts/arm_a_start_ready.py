"""Issue independent one-time Start commands for explicitly approved paper digests."""

import argparse
import re
import time
import httpx


def launch(client, approved, *, timeout, clock=time.monotonic, sleep=time.sleep):
    if not approved or any(not re.fullmatch("[a-f0-9]{64}", x) for x in approved):
        raise ValueError("Exact approved mandates required")
    pending = set(approved)
    deadline = clock() + timeout
    outcome = {}
    while pending and clock() < deadline:
        try:
            fleet = client.get("/api/arm-a/fleet").raise_for_status().json()
        except httpx.HTTPError:
            sleep(2)
            continue
        if fleet["mode"] != "paper_only":
            raise ValueError("Unexpected control plane")
        for row in fleet["agents"]:
            ref = row.get("mandate")
            if ref not in pending or not row["configured"]:
                continue
            if row["action"] != "pause" or row["revision"] != 0 or row["calls"]:
                outcome[ref] = "operator_controlled"
                pending.remove(ref)
                continue
            h = row.get("health") or {}
            if not (
                row["active"]
                and row["online"]
                and h.get("revision") == 0
                and all(
                    h.get(k)
                    for k in ("journal", "watchdog", "capacity", "competency_ok")
                )
                and h.get("specs_until", 0) > fleet["now_ms"]
                and not any(h.get(k) for k in ("fault", "pending", "halt"))
                and float(h.get("quantity", "nan")) == 0
            ):
                continue
            try:
                reply = (
                    client.post(
                        "/api/arm-a/command",
                        json=dict(action="start", mandate=ref, revision=0),
                        headers={"X-Hermes-Intent": "founder-action"},
                    )
                    .raise_for_status()
                    .json()
                )
                outcome[ref] = (
                    "recorded"
                    if reply.get("mandate") == ref and reply.get("action") == "start"
                    else "unconfirmed"
                )
            except httpx.HTTPStatusError as exc:
                if exc.response.status_code == 409:
                    continue
                outcome[ref] = "rejected"
            except (httpx.HTTPError, ValueError):
                outcome[ref] = "unconfirmed"
            pending.remove(ref)
            print(ref, outcome[ref], flush=True)
        if pending:
            sleep(2)
    return outcome | dict.fromkeys(pending, "not_ready")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("digest", nargs="+")
    p.add_argument("--timeout", type=int, default=180)
    args = p.parse_args()
    with httpx.Client(
        transport=httpx.HTTPTransport(uds="/socket/mission.sock"),
        base_url="http://localhost",
        timeout=10,
    ) as c:
        print(launch(c, args.digest, timeout=args.timeout))
