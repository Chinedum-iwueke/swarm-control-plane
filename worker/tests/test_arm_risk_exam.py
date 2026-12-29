"""Scripted only. No network or model execution."""

import arm_risk_exam as worker
import arm_risk_policy as policy
import pytest


def test_revision_and_stale_attempts_block_inference(monkeypatch):
    monkeypatch.setenv("ARM_RISK_IDENTITY", "author")
    monkeypatch.setenv("ARM_A_MODEL_REVISION", "latest")
    monkeypatch.setenv("SWARM_CODEX_MODEL", "example")
    with pytest.raises(ValueError):
        policy.candidate()
    monkeypatch.setenv("ARM_A_MODEL_REVISION", "stable-01")
    identity = policy.candidate()
    doc = {
        "attempt": "a" * 64,
        "parent": "root",
        "paper": {
            "candidate": identity,
            "version": worker.VERSION,
            "issued_ms": 15,
            "deadline_ms": 20,
            "cases": {"q1": {}},
        },
    }

    def unexpected(*args, **kwargs):
        pytest.fail("unexpected call")

    for t in (14, 20):
        with pytest.raises(ValueError):
            worker.sit(doc, identity, lambda: t, unexpected, unexpected)
    monkeypatch.setattr(policy, "AUTHOR", "changed policy instructions")
    assert identity["revision"] != policy.candidate()["revision"]
    with pytest.raises(ValueError):
        worker.sit(doc, policy.candidate(), lambda: 16, unexpected, unexpected)


def test_cli_signs_once_for_bound_challenge(tmp_path, monkeypatch, capsys):
    import json
    import os
    import sys
    from pathlib import Path

    import arm_a_decide
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    signer = Ed25519PrivateKey.generate()
    secret = tmp_path / "key"
    secret.write_text(signer.private_bytes_raw().hex())
    secret.chmod(0o600)
    pub = tmp_path / "public"
    pub.write_text(signer.public_key().public_bytes_raw().hex())
    home = tmp_path / "codex"
    home.mkdir()
    (home / "auth.json").write_text(json.dumps({"auth_mode": "chatgpt"}))
    for name, value in {
        "ARM_RISK_ROLE": "architect",
        "ARM_RISK_IDENTITY": "author",
        "SWARM_CODEX_MODEL": "offline",
        "ARM_A_MODEL_REVISION": "test-v2",
        "SWARM_CODEX_HOME": str(home),
        "SWARM_AGENT_TOKEN": "offline",
        "SWARM_OPENAI_BILLING_LANE": "subscription",
        "SWARM_API_URL": "https://test.invalid",
        "ARM_RISK_ROLE_KEY_FILE": str(secret),
        "ARM_A_ARCHITECT_PUBLIC_FILE": str(pub),
    }.items():
        monkeypatch.setenv(name, value)
    calls = []

    def fake(context, deadline, shape, prompt, additional):
        calls.append(context)
        assert additional and deadline == 800
        return dict(q_value=20, q_action="accept", q_diagnosis="A", q_remedy="B")

    monkeypatch.setattr(arm_a_decide, "now_ms", lambda: 100)
    monkeypatch.setattr(arm_a_decide, "call", fake)
    old = os.umask(0o077)
    try:
        monkeypatch.setattr(sys, "argv", ["arm_risk_exam.py"])
        worker.main()
        identity = json.loads(capsys.readouterr().out)
        cases = {
            "q": {"question": "Example", "diagnosis": {"A": "a"}, "remedy": {"B": "b"}}
        }
        doc = {
            "attempt": "a" * 64,
            "parent": "root",
            "paper": {
                "candidate": identity,
                "version": worker.VERSION,
                "issued_ms": 15,
                "deadline_ms": 800,
                "cases": cases,
                "directions": "test",
            },
        }
        path = tmp_path / "challenge.json"
        path.write_text(json.dumps(doc))
        monkeypatch.setattr(sys, "argv", ["arm_risk_exam.py", str(path)])
        worker.main()
        packet = json.loads(Path(capsys.readouterr().out.strip()).read_bytes())
        signer.public_key().verify(
            bytes.fromhex(packet["signature"]),
            worker.digest([worker.VERSION, doc, packet["answers"]]).encode(),
        )
        with pytest.raises(FileExistsError):
            worker.main()
        assert len(calls) == 1
    finally:
        os.umask(old)
