"""No network, model or exchange connection."""

import json
from pathlib import Path
from uuid import uuid4

import pytest


def test_isolated_codex_and_durable_replay(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).parents[1] / "scripts"))
    import arm_a_decide as worker
    import disc010_reason

    for name, value in {
        "SWARM_CODEX_MODEL": "fixture",
        "SWARM_CODEX_HOME": str(tmp_path),
        "SWARM_OPENAI_BILLING_LANE": "subscription",
        "SWARM_AGENT_TOKEN": "private",
        "SWARM_API_URL": "https://unused.invalid",
        "ARM_A_DECISION_KEY_FILE": "private",
    }.items():
        monkeypatch.setenv(name, value)
    reservation = str(uuid4())
    agent = str(uuid4())
    calls = []
    context = {
        "account": {},
        "terms": {"model": "codex", "model_version": "fixture"},
        "deadline_ms": worker.now_ms() + 5000,
        "prompt_version": worker.VERSION,
    }

    async def permit():
        return True

    def invoke(command, env, cwd, payload, timeout):
        assert 0 < timeout <= 5
        assert set(env) == {"PATH", "HOME", "CODEX_HOME"}
        assert "private" not in env.values()
        assert {
            "--ephemeral",
            "--ignore-user-config",
            "read-only",
            "shell_tool",
            "unified_exec",
            "plugins",
            "apps",
            "multi_agent",
            'web_search="disabled"',
        } <= set(command)
        assert b"untrusted" in payload and b"strongest_objection" in payload
        calls.append(command)
        Path(command[command.index("--output-last-message") + 1]).write_text(
            json.dumps({"why_now": "private reasoning must not persist"})
        )

    monkeypatch.setattr(worker, "model_call_allowed", permit)
    monkeypatch.setattr(disc010_reason, "invoke", invoke)

    def send(client, ident, kind, packet):
        if kind == "reserve":
            return {
                "first_delivery": True,
                "context": context,
                "context_digest": worker.digest(context),
                "event_id": reservation,
                "output_schema": {"properties": {"why_now": {}}},
            }
        assert packet["json"]["answer"] is None
        assert packet["json"]["outcome"] == "invalid"
        assert "private reasoning" not in json.dumps(packet)
        return {"parent_event_id": reservation}

    monkeypatch.setattr(worker, "send", send)
    for _ in range(2):
        worker.run(None, tmp_path, agent, {}, b"x" * 32)
    assert len(calls) == 1
    monkeypatch.setenv("SWARM_OPENAI_BILLING_LANE", "api")
    with pytest.raises(ValueError, match="subscription"):
        worker.run(None, tmp_path, agent, {}, b"x" * 32)


def test_process_start_counts_only_spawned_children(monkeypatch, tmp_path):
    monkeypatch.syspath_prepend(str(Path(__file__).parents[1] / "scripts"))
    import disc010_reason as reason

    starts = []
    token = reason.process_started.set(lambda: starts.append(1))
    try:
        with pytest.raises(FileNotFoundError):
            reason.invoke(["/missing/codex"], {}, tmp_path, b"", 1)
        assert starts == []
        assert reason.invoke(["/bin/cat"], {}, tmp_path, b"fixture", 1) == b"fixture"
        with pytest.raises(reason.ChildFailure):
            reason.invoke(["/bin/false"], {}, tmp_path, b"", 1)
        assert starts == [1, 1]
    finally:
        reason.process_started.reset(token)
