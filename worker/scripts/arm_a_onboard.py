"""One explicit subscription call per new paper agent/model revision on VM1."""

import argparse
import fcntl
import json
import os
import secrets
import ssl
import time
from pathlib import Path
from uuid import UUID, uuid4

import httpx
from bt.institutional import arm_a_competency as competency
from bt.institutional.receipt import digest


def revision():
    from arm_a_decide import PROMPT

    release = os.environ["ARM_A_MODEL_REVISION"].strip()
    if not release or release.lower() in ("latest", "auto", "current"):
        raise ValueError("Pin the model release")
    return digest(
        [competency.VERSION, os.environ["SWARM_CODEX_MODEL"], release, PROMPT]
    )


def register(agent, model, version, attempt, key, exam=None):
    body = {
        "agent": agent,
        "model": model,
        "revision": version,
        "attempt": attempt,
        "stamp": time.time_ns() // 1000000,
        "exam": exam,
    }
    origin = os.environ["SWARM_API_URL"].rstrip("/").removesuffix("/v1")
    if not origin.startswith("https://"):
        raise ValueError("Private HTTPS transport required")
    signature = competency.signature(key, "arm-a-onboarding/v1", body)
    with httpx.Client(
        timeout=10,
        trust_env=False,
        verify=ssl.create_default_context(cafile=os.environ["SSL_CERT_FILE"]),
    ) as client:
        reply = (
            client.post(
                origin + "/v1/arm-a/pilot/onboarding",
                json=body,
                headers={"X-Arm-Signature": signature},
            )
            .raise_for_status()
            .json()
        )
    if reply != {"attempt": attempt, "exam": exam, "allowed": exam is None}:
        raise ValueError("Unbound onboarding response")


def onboard(agent):
    from arm_a_decide import call, now_ms, provider_key
    from disc010_reason import atomic_json

    model = os.environ["SWARM_CODEX_MODEL"]
    version = revision()
    root = Path.cwd().resolve()
    home = Path(os.environ["SWARM_CODEX_HOME"]).resolve()
    if root.name != agent or root not in home.parents:
        raise ValueError("Use this agent's private state directory and Codex home")
    key = Path(os.environ["ARM_A_RISK_KEY_FILE"]).read_bytes().strip()
    if len(key) < 32:
        raise ValueError("Risk signing key unavailable")
    cache = Path("competency")
    cache.mkdir(mode=0o700, exist_ok=True)
    path = cache / (version + ".json")
    with (cache / "lock").open("a+b") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if path.exists():
            saved = json.loads(path.read_bytes())
            cert = saved["competency"]
            request = saved["attempt"]
        else:
            auth = json.loads((home / "auth.json").read_bytes())
            if (
                os.getenv("SWARM_OPENAI_BILLING_LANE") != "subscription"
                or provider_key() != "codex"
                or auth.get("auth_mode") != "chatgpt"
                or auth.get("OPENAI_API_KEY")
                or not os.environ.get("SWARM_API_URL", "").startswith("https://")
            ):
                raise ValueError(
                    "Authenticated subscription and capacity lane required"
                )
            units = 11 + secrets.randbelow(89)
            questions = competency.questions(units)
            schema = {
                "type": "object",
                "properties": {k: {"type": "string"} for k in questions},
                "required": list(questions),
                "additionalProperties": False,
            }
            request = str(uuid4())
            attempt = cache / (request + ".attempt")
            atomic_json(
                attempt,
                {
                    "agent": agent,
                    "revision": version,
                    "units": units,
                    "status": "unfinished",
                },
            )
            register(agent, model, version, request, key)
            answer = call(
                questions,
                now_ms() + 120000,
                schema,
                "Answer the following paper derivatives competency questions yourself without tools. Return each answer as a string. Use decimal numbers without units and the offered labels verbatim. ",
            )
            tested = now_ms()
            result = {
                "agent": agent,
                "revision": version,
                "units": units,
                "answers": answer,
                "tested_ms": tested,
            }
            try:
                cert = competency.certify(
                    agent, model, version, units, answer, tested, key
                )
            except (ValueError, ArithmeticError):
                atomic_json(attempt, result | {"status": "failed"})
                raise
            atomic_json(path, {"competency": cert, "attempt": request})
            atomic_json(attempt, result | {"status": "passed"})
        terms = {
            "model_version": model,
            "experiment": {"competency_revision": version},
            "paper_risk": {"exam": digest(cert)},
        }
        competency.verify_certificate(cert, agent, terms, now_ms(), key)
        register(agent, model, version, request, key, digest(cert))
        return {
            "agent_id": agent,
            "model": model,
            "competency_revision": version,
            "exam": digest(cert),
        }


if __name__ == "__main__":
    os.umask(0o077)
    parser = argparse.ArgumentParser()
    parser.add_argument("agent", type=UUID)
    args = parser.parse_args()
    print(json.dumps(onboard(str(args.agent))))
