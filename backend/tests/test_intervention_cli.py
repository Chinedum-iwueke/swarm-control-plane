import importlib.util
import json
import shlex
import sys
from pathlib import Path
from uuid import uuid4

import pytest
from app.services.research_learning import Intervention

spec = importlib.util.spec_from_file_location(
    "cli", Path(__file__).resolve().parents[2] / "scripts/research_intervention.py"
)
cli = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cli)


def test_controller_rejected_representation_requires_receipt(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(cli, "ROOT", tmp_path / "sessions")
    task = str(uuid4())
    target = dict(id=task, status="succeeded", binding_scope="discovery",
                  discovery_stage="representation", cycle_id=str(uuid4()), mandate_id=str(uuid4()),
                  cycle_digest="a"*64, mandate_digest="b"*64, plan_digest="c"*64)
    monkeypatch.setattr(cli, "request", lambda path: target)
    (tmp_path / "example.py").touch()
    with pytest.raises(ValueError, match="Unexpected task"):
        cli.begin(task, ["example.py"])
    target["handoff_rejection"] = "d"*64
    assert cli.begin(task, ["example.py"])["target"] == target
    target["discovery_stage"] = "hypothesis"
    with pytest.raises(ValueError, match="Unexpected task"):
        cli.begin(task, ["example.py"])


def test_ssh_preserves_loopback_and_keeps_report_off_command_line(monkeypatch):
    from types import SimpleNamespace

    def send(cmd, **kwargs):
        remote = shlex.split(cmd[-1])
        assert cmd[-2] == "mac2"
        assert remote[remote.index("--noproxy") + 1] == "127.0.0.1"
        assert "*" not in remote and "private" not in cmd[-1]
        assert json.loads(kwargs["input"]) == {"reason": "private"}
        assert remote[-1] == "http://127.0.0.1:8790/api/research/test"
        return SimpleNamespace(stdout=b"{}")

    monkeypatch.setattr(cli.sys, "platform", "linux")
    monkeypatch.setattr(cli.subprocess, "run", send)
    cli.request("test", {"reason": "private"})


@pytest.mark.parametrize("discovery", [False, True])
def test_assistance_capture_and_replay(tmp_path, monkeypatch, discovery):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(cli, "ROOT", tmp_path / "sessions")
    task = str(uuid4())
    calls = []
    cycle = str(uuid4())

    def request(path, body=None):
        if not body:
            if discovery:
                return {
                    "binding_scope": "discovery",
                    "id": task,
                    "cycle_id": cycle,
                    "mandate_id": str(uuid4()),
                    "mandate_digest": "f" * 64,
                    "discovery_stage": "intelligence",
                    "status": "failed",
                    "cycle_digest": "b" * 64,
                    "plan_digest": "c" * 64,
                    "attempt_count": 2,
                }
            return {
                "id": task,
                "campaign_id": str(uuid4()),
                "campaign_digest": "a" * 64,
                "source_candidate_id": str(uuid4()),
                "source_candidate_digest": "b" * 64,
                "plan_digest": "c" * 64,
                "attempt_count": 2,
            }
        if discovery:
            assert path == f"discovery-cycles/{cycle}/interventions"
        calls.append(body)
        if len(calls) == 1:
            raise TimeoutError
        return {"event_digest": "d" * 64, "execution_authority": False}

    monkeypatch.setattr(cli, "request", request)

    def run(*args):
        monkeypatch.setattr(sys, "argv", ["cli", *args])
        return cli.main()

    code = tmp_path / "a.py"
    code.write_text("old")
    session = run("begin", task, "a.py")["session"]
    with pytest.raises(ValueError):
        run("test", session, sys.executable, "-V")
    code.write_text("new")
    cmd = ["test", session, sys.executable, "-c", "print('local only')"]
    run(*cmd)
    args = [
        "report",
        session,
        "--kind",
        "implementation_repair",
        "--stage",
        "discovery" if discovery else "engineering",
        "--test-id",
        "test_example",
        "--seconds",
        "240",
        "--reason",
        "A reproducible failure",
        "--change",
        "Repair alignment logic",
        "--check",
        "check_point_in_time_alignment",
    ]
    code.write_text("edited")
    with pytest.raises(ValueError):
        run(*args)
    with pytest.raises(ValueError):
        run("test", session, sys.executable, "-c", "exit(1)")
    assert not (cli.ROOT / session / "passed.json").exists()
    run(*cmd)
    with pytest.raises(TimeoutError):
        run(*args)
    assert run("retry", session)["event_digest"] == "d" * 64
    assert calls[0] == calls[1]
    assert "local only" not in json.dumps(calls)
    if discovery:
        from app.services.research_learning import DiscoveryIntervention

        report = DiscoveryIntervention.model_validate(calls[0])
        assert report.expected_cycle_digest == "b" * 64
        assert report.expected_mandate_digest == "f" * 64
        assert report.expected_attempt == 2
    else:
        assert Intervention.model_validate(calls[0]).expected_attempt == 2
