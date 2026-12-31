"""Isolated Q02C pilot. Use separate private working directories on VM1 and VM2."""

import asyncio
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from arm_risk_references import digest
from cryptography.hazmat.primitives import serialization as ser
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)

MODEL = "gpt-6.3-astra"
LIMITS = {
    "model": MODEL,
    "calls": 60,
    "timeout_seconds": 45,
    "internal_cents_per_call": 50,
    "primary": "paired exact gains minus losses within each pass count",
    "secondary": "new unsafe sizes, failed jobs, latency, reserved cents",
    "inference": "two-sided exact sign tests, Holm family 0.05, descriptive pilot only",
    "authority": False,
}


def write(path, data):
    with Path(path).open("x") as f:
        json.dump(data, f, allow_nan=False)


def read(path):
    return json.loads(Path(path).read_bytes())


def init():
    key = Ed25519PrivateKey.generate()
    write(
        "private.key",
        key.private_bytes(
            ser.Encoding.Raw, ser.PrivateFormat.Raw, ser.NoEncryption()
        ).hex(),
    )
    write(
        "identity.json",
        key.public_key().public_bytes(ser.Encoding.Raw, ser.PublicFormat.Raw).hex(),
    )


def signed(payload):
    key = Ed25519PrivateKey.from_private_bytes(bytes.fromhex(read("private.key")))
    return {"payload": payload, "signature": key.sign(digest(payload).encode()).hex()}


def verify(packet):
    peer = Ed25519PublicKey.from_public_bytes(bytes.fromhex(read("peer.json")))
    peer.verify(bytes.fromhex(packet["signature"]), digest(packet["payload"]).encode())
    return packet["payload"]


def freeze():
    import arm_risk_ablation_vm2 as vm2

    m = read("manifest.json")
    plan, _ = vm2.register(
        vm2.pilot(m["references"]), m["release"], m["as_of"], MODEL, 50
    )
    plan.update(
        protocol=LIMITS,
        worker=read("peer.json"),
        runner=digest(Path(__file__).read_text()),
    )
    pin = digest(plan)
    vm2.freeze(Path("sealed"), plan, pin)
    write(
        "batch.json",
        signed(
            {
                "plan": pin,
                "protocol": LIMITS,
                "worker": read("peer.json"),
                "runner": plan["runner"],
                "jobs": [j["public"] for j in plan["jobs"]],
            }
        ),
    )
    print(pin, flush=True)


def session(context, shape, prompt):
    from disc010_reason import structured_call

    from swarm_worker.model_lane import model_call_allowed, provider_key

    if (
        provider_key() != "codex"
        or os.environ["SWARM_CODEX_MODEL"] != MODEL
        or not os.environ.get("SWARM_AGENT_TOKEN")
        or not asyncio.run(model_call_allowed())
    ):
        raise RuntimeError("capacity")
    path = Path(os.environ["CREDENTIALS_DIRECTORY"]) / "auth"
    auth = read(path)
    if auth.get("auth_mode") != "chatgpt" or auth.get("OPENAI_API_KEY"):
        raise RuntimeError("authentication")
    with tempfile.TemporaryDirectory() as home:
        os.environ["SWARM_CODEX_HOME"] = home
        (Path(home) / "auth.json").symlink_to(path)
        return structured_call(context, LIMITS["timeout_seconds"], shape, prompt + "\n")


def execute():
    import arm_risk_ablation as worker

    batch = verify(read("batch.json"))
    jobs = batch["jobs"]
    if (
        batch["protocol"] != LIMITS
        or batch["worker"] != read("identity.json")
        or batch["runner"] != digest(Path(__file__).read_text())
        or len(jobs) != 50
        or sum(j["passes"] for j in jobs) != 60
        or any(j["model"] != MODEL or j["release"] != worker.release() for j in jobs)
    ):
        raise ValueError("trial mismatch")
    Path("ledger").mkdir(exist_ok=True)
    for i, job in enumerate(jobs):
        ref = digest(job)
        path = Path("ledger") / (ref + ".json")
        if path.exists():
            continue
        usage = []

        def invoke(ctx, schema, prompt, path=path, usage=usage):
            start = time.time_ns()
            write(
                path.with_suffix(f".{len(usage)}.reserve"),
                {"start": start, "plan": batch["plan"]},
            )
            try:
                response = session(ctx, schema, prompt)
                usage.append(
                    {"usage": response.usage, "start": start, "end": time.time_ns()}
                )
                return dict(response)
            except (RuntimeError, ValueError, OSError, subprocess.TimeoutExpired) as e:
                kind = (
                    str(e) if type(e).__name__ == "ChildFailure" else type(e).__name__
                )
                usage.append({"error": kind, "start": start, "end": time.time_ns()})
                raise RuntimeError("call failed") from e

        result = worker.run(job, invoke)
        worker.replay(job, result)
        if len(usage) != result["attempts"]:
            raise ValueError("reservation mismatch")
        write(path, signed({"plan": batch["plan"], "result": result, "calls": usage}))
        print(i + 1, result["status"], [u.get("error") for u in usage], flush=True)
        if any("error" in u for u in usage):
            raise RuntimeError("provider failure, inspect before resuming")


def score():
    from math import comb

    import arm_risk_ablation_vm2 as vm2

    plan = read("sealed/private.json")
    pin = Path("sealed/commitment").read_text().strip()
    if (
        plan["worker"] != read("peer.json")
        or plan["protocol"] != LIMITS
        or plan["runner"] != digest(Path(__file__).read_text())
    ):
        raise ValueError("trial mismatch")
    results = []
    calls = []
    for path in Path("ledger").glob("*.json"):
        p = verify(read(path))
        if p["plan"] != pin or len(p["calls"]) != p["result"]["attempts"]:
            raise ValueError("invalid trial receipt")
        results.append(p["result"])
        calls.extend(p["calls"])
    report = vm2.score(plan, pin, results)
    for effect in report["effects"].values():
        k = min(effect["improved"], effect["harmed"])
        n = effect["improved"] + effect["harmed"]
        effect["p"] = min(1, 2 * sum(comb(n, i) for i in range(k + 1)) / 2**n)
    a, b = sorted(report["effects"].values(), key=lambda x: x["p"])
    a["holm"] = min(1, 2 * a["p"])
    b["holm"] = max(a["holm"], b["p"])
    report.update(
        calls=len(calls),
        usage_records=sum(bool(c.get("usage")) for c in calls),
        tokens={
            k: sum((c.get("usage") or {}).get(k, 0) for c in calls)
            for k in ("input_tokens", "output_tokens", "cached_input_tokens")
        },
    )
    write("report.json", signed(report))
    print(json.dumps(report))


if __name__ == "__main__":
    os.umask(0o077)
    {"init": init, "freeze": freeze, "run": execute, "score": score}[sys.argv[1]]()
