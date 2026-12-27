import io
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import disc010_reason as agent

sys.path.pop(0)


def run(path, planner, *, permit=lambda: True, active=lambda: True, tool=None):
    report = {
        "frame": "5m",
        "trials": [
            {
                "status": "inconsistent_incremental_forecast",
                "trial_digest": "T",
                "contract": {"target_horizon_bars": 2, "minimum_support": 40},
            }
        ],
    }

    def measure(request, timeout):
        assert 0 < timeout <= 90
        return observation(request)

    return agent.session(
        path, {"parent": "P"}, report, active, permit, planner, tool or measure
    )


def test_observation_changes_choices_and_full_budget_stops(tmp_path):
    path = tmp_path / "state"
    seen = []

    def choose(ctx, timeout):
        assert timeout <= 90
        if seen:
            assert (
                ctx["history"][-1]["evidence"]["measurement"]
                == observation(ctx["history"][-1]["evidence"])["measurement"]
            )
            assert seen[-1] not in ctx["actions"]
        action = next((a for a in ctx["actions"] if a not in agent.TERMINAL), "stop")
        seen.append(action)
        return decision(ctx, action)

    assert run(path, choose) == "stopped"
    assert run(path, choose) == "stopped"
    assert len(seen) == 4 and seen[-1] == "stop"
    state = json.loads(path.read_text())
    assert (state["calls"], state["tools"]) == (4, 3)
    assert not state["execution_authority"] and not state["promotion_authority"]


@pytest.mark.parametrize(
    "answer",
    [
        {"action": "shell", "summary": "x"},
        {"action": "0:reverse_pair", "summary": "x", "path": "file"},
        {"action": "1:reverse_pair", "summary": "x"},
    ],
)
def test_no_arbitrary_actions(tmp_path, answer):
    assert (
        run(
            tmp_path / "state",
            lambda ctx, _: decision(ctx, "0:reverse_pair") | answer,
            tool=lambda *_: pytest.fail(),
        )
        == "invalid_choice"
    )


def test_paused_after_choice_resumes_without_repaying(tmp_path):
    path = tmp_path / "state"
    paused = False

    def choose(ctx, timeout):
        nonlocal paused
        paused = not ctx["history"]
        return decision(ctx, "0:reverse_pair" if paused else "stop")

    assert run(path, choose, permit=lambda: False) == "await_capacity"
    assert run(path, choose, active=lambda: not paused) == "chosen"
    assert run(path, choose) == "stopped"
    state = json.loads(path.read_text())
    assert state["calls"] == 2 and state["tools"] == 1


def test_ambiguous_call_and_timeout_do_not_retry(tmp_path):
    path = tmp_path / "state"

    def lost(*args):
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        run(path, lost)
    assert run(path, lost) == "interrupted_reservation"
    assert json.loads(path.read_text())["calls"] == 1
    path = tmp_path / "expired"
    assert run(path, lost, permit=lambda: False) == "await_capacity"
    state = json.loads(path.read_text())
    path.write_text(json.dumps(state | {"deadline": 0}))
    assert run(path, lost) == "expired"


def test_wrong_trial_or_repeated_action_stops(tmp_path):
    def choose(ctx, timeout):
        return decision(ctx, "0:reverse_pair")

    assert (
        run(tmp_path / "state", choose, tool=lambda *_: {"trial": "other"})
        == "invalid_measurement"
    )
    assert run(tmp_path / "second", choose) == "invalid_choice"


def test_model_boundary_has_no_worker_token_or_open_choice(monkeypatch, tmp_path):
    monkeypatch.setenv("SWARM_OPENAI_BILLING_LANE", "subscription")
    monkeypatch.setenv("SWARM_AGENT_TOKEN", "mock")
    monkeypatch.setenv("SWARM_CODEX_HOME", str(tmp_path))
    monkeypatch.setenv("SWARM_CODEX_MODEL", "test-model")

    def fake(command, env, cwd, payload, timeout):
        assert "SWARM_AGENT_TOKEN" not in env
        assert command[command.index("--sandbox") + 1] == "read-only"
        disabled = {
            command[i + 1] for i, arg in enumerate(command) if arg == "--disable"
        }
        assert {
            "shell_tool",
            "unified_exec",
            "multi_agent",
            "apps",
            "plugins",
        } <= disabled
        schema = json.loads(
            Path(command[command.index("--output-schema") + 1]).read_text()
        )
        assert schema["properties"]["action"]["enum"] == ["stop"]
        assert not schema["additionalProperties"]
        Path(command[command.index("--output-last-message") + 1]).write_text(
            json.dumps(decision({"history": []}, "stop"))
        )

    monkeypatch.setattr(agent, "invoke", fake)
    assert agent.choose({"actions": {"stop": "Stop"}}, 10)["action"] == "stop"


def decision(ctx, action):
    return {
        "action": action,
        "summary": "Check whether a common shock explains the observed association.",
        "basis": [entry["action"] for entry in ctx["history"]],
        "plan": None
        if action in {"stop", "request_method"}
        else {
            "observable": "Mean signed return for the specified control.",
            "prediction": "A directional effect weakens in the control.",
            "rival_prediction": "A common shock preserves the association.",
        },
    }


@pytest.mark.parametrize(
    "support,next_action", [(5, "request_method"), (140, "0:volatility_split")]
)
def test_evidence_adapts_method_or_requests_a_gap(tmp_path, support, next_action):
    def choose(ctx, timeout):
        if not ctx["history"]:
            return decision(ctx, "0:reverse_pair")
        if len(ctx["history"]) == 1:
            observed = ctx["history"][0]["evidence"]["measurement"]["reverse"][
                "support"
            ]
            choice = decision(
                ctx, "request_method" if observed < 40 else "0:volatility_split"
            )
            if observed < 40:
                choice["summary"] = (
                    "Need an independent episode with sufficient reverse support."
                )
            return choice
        return decision(ctx, "stop")

    def tool(request, timeout):
        assert set(request) == {"trial", "method"}
        return observation(request, support)

    path = tmp_path / "state"
    status = run(path, choose, tool=tool)
    assert status == ("method_requested" if support < 40 else "stopped")
    state = json.loads(path.read_text())
    assert [h["action"] for h in state["history"]] == (
        ["0:reverse_pair"] if support < 40 else ["0:reverse_pair", next_action]
    )
    assert state["conclusion"]["basis"] == [h["action"] for h in state["history"]]
    assert state["tools"] == len(state["history"])


def observation(request, support=123):
    stats = {"support": support, "mean_signed_return": None if support < 40 else 0.001}
    return {
        **request,
        "scope": "descriptive_exploration_only",
        "measurement": {
            "reverse_pair": {"reverse": stats, "cutoff": 0.1},
            "volatility_split": {"high": stats, "other": stats, "threshold": 0.2},
            "event_sensitivity": {
                "end": "2025-02-01T00:00:00+00:00",
                "1": stats,
                "3": stats,
                "7": stats,
            },
            "overlap_phases": {"0": stats, "1": stats},
        }[request["method"]],
    }


@pytest.mark.parametrize(
    "fault", ["same_prediction", "unknown_basis", "extra", "missing_plan"]
)
def test_bad_plan_never_reaches_native_code(tmp_path, fault):
    def choose(ctx, timeout):
        result = decision(ctx, "0:reverse_pair")
        if fault == "same_prediction":
            result["plan"]["prediction"] = result["plan"]["rival_prediction"]
        if fault == "unknown_basis":
            result["basis"] = ["0:volatility_split"]
        if fault == "extra":
            result["plan"]["shell"] = "anything"
        if fault == "missing_plan":
            result["plan"] = None
        return result

    assert (
        run(tmp_path / "state", choose, tool=lambda *_: pytest.fail())
        == "invalid_choice"
    )


def test_wall_time_cannot_be_replenished_by_clock_jump(tmp_path, monkeypatch):
    now = [1000]
    monkeypatch.setattr(agent.time, "time", lambda: now[0])

    def choose(ctx, timeout):
        now[0] -= 500
        return decision(ctx, "0:reverse_pair")

    assert run(tmp_path / "state", choose, tool=lambda *_: pytest.fail()) == "expired"


@pytest.mark.parametrize(
    "fault", ["nonfinite", "scope", "unsupported", "extra", "wrong_shape"]
)
def test_rejects_unusable_observations(tmp_path, fault):
    def measure(request, timeout):
        result = observation(request)
        if fault == "nonfinite":
            result["measurement"]["cutoff"] = float("nan")
        if fault == "scope":
            result["scope"] = "accepted"
        if fault == "unsupported":
            result["measurement"]["reverse"]["support"] = 1
        if fault == "extra":
            result["execution_authority"] = True
        if fault == "wrong_shape":
            result["measurement"] = {}
        return result

    result = run(
        tmp_path / "session",
        lambda ctx, _: decision(ctx, "0:reverse_pair"),
        tool=measure,
    )
    assert result == "invalid_measurement"


def test_cannot_reopen_trial_by_invalidating_counter(tmp_path):
    path = tmp_path / "session"
    assert run(path, lambda *_: pytest.fail(), permit=lambda: False) == "await_capacity"
    state = json.loads(path.read_text())
    path.write_text(json.dumps(state | {"tools": -1}))
    assert run(path, lambda *_: pytest.fail()) == "invalid_checkpoint"


@pytest.mark.parametrize(
    "change_source,revoke", [(False, False), (True, False), (False, True)]
)
def test_queue_to_limited_native_child(tmp_path, monkeypatch, change_source, revoke):
    monkeypatch.setenv("SWARM_CODEX_MODEL", "test")
    monkeypatch.setenv("SWARM_AGENT_TOKEN", "test")
    monkeypatch.setenv("SWARM_API_URL", "http://unused.invalid")
    monkeypatch.setenv("SWARM_OPENAI_BILLING_LANE", "subscription")

    async def permit():
        return True

    monkeypatch.setattr(agent, "model_call_allowed", permit)
    parent = "b" * 64
    run_name = "disc010-cycle-1-0123456789abcdef"
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    (scripts / "__init__.py").touch()
    diagnostic = scripts / "disc010_diagnostic.py"
    diagnostic.write_text("""
import json, os, resource, sys
assert 'SWARM_AGENT_TOKEN' not in os.environ
assert resource.getrlimit(resource.RLIMIT_AS)[0] == 2**31
assert resource.getrlimit(resource.RLIMIT_CPU)[0] <= 90
assert resource.getrlimit(resource.RLIMIT_FSIZE)[0] == 8192
request = json.load(sys.stdin)
assert request == {"parent": "b"*64, "trial": "a"*64, "method": "reverse_pair"}
del request["parent"]
print(json.dumps(dict(request, scope='descriptive_exploration_only',
    measurement={"cutoff": 0.3, "reverse": {"support": 1, "mean_signed_return": None}})))
""")
    native = tmp_path / "src/bt/institutional/ohlcv_surveillance.py"
    native.parent.mkdir(parents=True)
    for path in (
        native,
        scripts / "disc010_followup.py",
        scripts / "exploratory_lake_scan.py",
    ):
        path.touch()
    queue = tmp_path / "queue"
    drain = tmp_path / "drain"
    agent.atomic_json(
        drain, {"schema_version": "alpha-autonomy-drain-v1.0.0", "paused": False}
    )
    name = parent + ".json"
    report = queue / "assessments" / name
    agent.atomic_json(
        report,
        {
            "ticket": {
                "schema": "disc010-followup-v1",
                "run": run_name,
                "registration": "test",
                "parent": parent,
            },
            "schema": "disc010-assessment-v1",
            "status": "assessed",
            "frame": "5m",
            "source": agent.sha(native),
            "native": agent.sha(native),
            "scanner": agent.sha(native),
            "execution_authority": False,
            "promotion_authority": False,
            "trials": [
                {
                    "trial_digest": "a" * 64,
                    "status": "needs_independent_review",
                    "contract": {"target_horizon_bars": 2, "minimum_support": 40},
                }
            ],
        },
    )
    ticket = queue / "reasoning" / name
    agent.atomic_json(
        ticket,
        {
            "parent": parent,
            "assessment_hash": agent.sha(report),
            "diagnostic_hash": agent.sha(diagnostic),
        },
    )

    export = tmp_path / "exports" / name
    if revoke:
        monkeypatch.setattr(agent.science, "NATIVE_SHA", agent.sha(diagnostic))
        monkeypatch.setattr(agent.science, "EXPORTS", export.parent)
        monkeypatch.setattr(agent.science, "PUBLISHER_UID", tmp_path.stat().st_uid)
        monkeypatch.setenv("SWARM_DISC010_SCIENCE", "v1")
        agent.atomic_json(
            export,
            {
                "schema": "disc010-evidence-v1",
                "parent": parent,
                "assessment_hash": agent.sha(report),
                "records": [
                    {
                        "trial": "a" * 64,
                        "source": "public_primary",
                        "stance": "contrary",
                        "excerpt": "disputed",
                        "permission": "disc010_read",
                        "sha256": "f" * 64,
                    }
                ],
            },
        )

    def choose(ctx, timeout):
        if revoke:
            assert (
                ctx["scientific_contract"]["approved_excerpts"][0]["excerpt"]
                == "disputed"
            )
            export.unlink()
            return decision(ctx, "0:reported_event") | {
                "plan": agent.science.expected("0:reported_event")
            }
        if change_source:
            native.write_text("changed")
        return decision(ctx, "stop" if ctx["history"] else "0:reverse_pair")

    monkeypatch.setattr(agent, "choose", choose)
    args = (
        queue,
        tmp_path,
        tmp_path,
        tmp_path / "pause",
        drain,
        tmp_path,
        Path(sys.executable),
    )
    if revoke:
        assert agent.tick(*args) == "blocked"
        assert (queue / "blocked" / "catalog_changed" / name).is_file()
        assert agent.tick(*args) == "idle"
        assert json.loads((queue / "sessions" / name).read_text())["tools"] == 0
        return
    assert agent.tick(*args) == ("diagnostic_failed" if change_source else "stopped")
    state = json.loads((queue / "sessions" / name).read_text())
    assert state["tools"] == 1
    assert ("evidence" in state["history"][0]) is not change_source
    assert agent.tick(*args) == "idle"


def test_planner_selects_nonfirst_trial_and_stops_early(tmp_path):
    trials = [
        {
            "status": status,
            "trial_digest": str(i),
            "contract": {"minimum_support": 40, "target_horizon_bars": 1},
        }
        for i, status in enumerate(
            [
                "needs_independent_review",
                "await_support",
                "needs_independent_episode_replication",
            ]
        )
    ]
    requests = []

    def choose(ctx, timeout):
        assert "0:reverse_pair" in ctx["actions"]
        assert not any(
            key.startswith("1:") or key.endswith("overlap_phases")
            for key in ctx["actions"]
        )
        return decision(ctx, "stop" if ctx["history"] else "2:volatility_split")

    def measure(request, timeout):
        requests.append(request)
        return observation(request)

    path = tmp_path / "session"
    assert (
        agent.session(
            path,
            {"parent": "P"},
            {"frame": "5m", "trials": trials},
            lambda: True,
            lambda: True,
            choose,
            measure,
        )
        == "stopped"
    )
    assert requests == [{"method": "volatility_split", "trial": "2"}]
    assert json.loads(path.read_text())["calls"] == 2


def test_cannot_omit_negative_evidence_from_conclusion(tmp_path):
    def choose(ctx, timeout):
        if not ctx["history"]:
            return decision(ctx, "0:reverse_pair")
        return decision(ctx, "stop") | {"basis": []}

    assert run(tmp_path / "session", choose) == "invalid_choice"


def test_provider_usage_is_allowlisted_and_bound_to_each_replan(tmp_path):
    event = {
        "type": "turn.completed",
        "usage": {
            "input_tokens": 125,
            "output_tokens": 20,
            "cached_input_tokens": 50,
            "extra": "private",
        },
    }
    usage = agent.usage_receipt(io.BytesIO(b"bad line\n" + json.dumps(event).encode()))
    assert usage == {
        "input_tokens": 125,
        "output_tokens": 20,
        "cached_input_tokens": 50,
    }
    assert agent.usage_receipt(io.BytesIO(b"{}")) is None

    def planner(context, _):
        objective = context["objective"]
        assert objective["verification_calls_reserved"] == 1
        assert objective["measurement_slots_remaining"] == 3 - len(context["history"])
        assert objective["evidence"] == [row["action"] for row in context["history"]]
        answer = agent.PlannerAnswer(
            decision(context, "stop" if context["history"] else "0:reverse_pair")
        )
        answer.usage = usage
        return answer

    path = tmp_path / "state"
    assert run(path, planner) == "stopped"
    receipts = json.loads(path.read_text())["receipts"]
    assert [r["usage"] for r in receipts] == [usage, usage]
    assert receipts[0]["context_hash"] != receipts[1]["context_hash"]


def test_worker_loss_after_measurement_replays_all_evidence(tmp_path, monkeypatch):
    path = tmp_path / "state"
    save = agent.atomic_json

    def crash_after_write(path, state):
        save(path, state)
        if state["status"] == "ready":
            raise KeyboardInterrupt

    monkeypatch.setattr(agent, "atomic_json", crash_after_write)
    with pytest.raises(KeyboardInterrupt):
        run(path, lambda ctx, _: decision(ctx, "0:reverse_pair"))
    monkeypatch.setattr(agent, "atomic_json", save)
    assert run(path, lambda *_: pytest.fail(), permit=lambda: False) == "await_capacity"

    def resume(ctx, _):
        assert ctx["history"][0]["evidence"]["method"] == "reverse_pair"
        return decision(ctx, "stop")

    assert run(path, resume, tool=lambda *_: pytest.fail()) == "stopped"
    state = json.loads(path.read_text())
    assert [r["call"] for r in state["receipts"]] == [1, 2]
    assert state["tools"] == 1


def test_quota_and_stale_reservation_do_not_repeat_inference(tmp_path):
    def quota(*_):
        raise agent.ChildFailure("capacity")

    path = tmp_path / "state"
    assert run(path, quota) == "planner_failed"
    assert run(path, lambda *_: pytest.fail()) == "planner_failed"
    state = json.loads(path.read_text())
    assert state["receipts"][0]["status"] == "failed"
    assert state["receipts"][0]["usage"] is None


def test_reserve_last_call_for_verification(tmp_path, monkeypatch):
    monkeypatch.setattr(agent, "CALLS", 2)

    def planner(ctx, _):
        if ctx["history"]:
            assert set(ctx["actions"]) == set(agent.TERMINAL)
            return decision(ctx, "stop")
        return decision(ctx, "0:reverse_pair")

    assert run(tmp_path / "state", planner) == "stopped"


@pytest.fixture
def clock(monkeypatch):
    now = [1000.0]
    monkeypatch.setenv("SWARM_DISC010_CLOCK", "active-v1")
    monkeypatch.setattr(agent.time, "time", lambda: now[0])
    monkeypatch.setattr(agent.time, "monotonic", lambda: now[0])
    return now


def test_capacity_wait_preserves_chosen_and_final_call(tmp_path, clock):
    path = tmp_path / "session"
    calls = []

    def plan(ctx, timeout):
        calls.append(len(ctx["history"]))
        clock[0] += 20
        return decision(
            ctx, next((k for k in ctx["actions"] if k not in agent.TERMINAL), "stop")
        )

    for i in range(3):
        assert run(path, plan, active=lambda i=i: len(calls) == i) == "chosen"
        clock[0] += 440
    assert run(path, plan) == "stopped"
    state = json.loads(path.read_text())
    assert calls == [0, 1, 2, 3]
    assert state["active_seconds"] == 80
    assert state["wait_seconds"] == 1320
    assert len(state["conclusion"]["basis"]) == 3


@pytest.mark.parametrize("calls,tools", [(3, 3), (3, 2), (2, 1), (1, 1)])
def test_dec26_interruption_patterns(tmp_path, clock, calls, tools):
    path = tmp_path / "session"
    requests, measurements = [], []

    def plan(ctx, timeout):
        assert len(ctx["history"]) == len(requests)
        clock[0] += 12
        key = next((a for a in ctx["actions"] if a not in agent.TERMINAL), "stop")
        requests.append(key)
        return decision(ctx, key)

    def measure(request, timeout):
        measurements.append(request["method"])
        clock[0] += 5
        return observation(request)

    def available():
        return (len(requests), len(measurements)) != (calls, tools)

    assert run(path, plan, active=available, tool=measure) == (
        "paused" if calls == tools else "chosen"
    )
    clock[0] += 720
    assert run(path, plan, tool=measure) == "stopped"
    state = json.loads(path.read_text())
    assert len(requests) == 4 and len(set(measurements)) == 3
    assert state["conclusion"]["basis"] == requests[:-1]
    assert state["wait_seconds"] == 720 and state["active_seconds"] == 63


def test_no_budget_reset_or_deadline_extension(tmp_path, clock):
    path = tmp_path / "session"
    assert run(path, pytest.fail, active=lambda: False) == "paused"
    state = json.loads(path.read_text())
    path.write_text(json.dumps(state | {"deadline": state["deadline"] + 1}))
    with pytest.raises(ValueError, match="clock"):
        run(path, pytest.fail)
    path.write_text(json.dumps(state | {"active_seconds": 600}))
    assert run(path, pytest.fail) == "expired"
    assert json.loads(path.read_text())["expiry_reason"] == "active_limit"


def test_active_budget_reserves_time_before_another_measurement(tmp_path, clock):
    def plan(ctx, timeout):
        clock[0] += 88
        if len(ctx["history"]) == 2:
            assert set(ctx["actions"]) == set(agent.TERMINAL)
            return decision(ctx, "stop")
        return decision(ctx, next(k for k in ctx["actions"] if k not in agent.TERMINAL))

    def tool(request, timeout):
        clock[0] += 88
        return observation(request)

    assert run(tmp_path / "state", plan, tool=tool) == "stopped"


def test_capacity_wait_has_absolute_deadline(tmp_path, clock):
    path = tmp_path / "session"
    assert run(path, pytest.fail, active=lambda: False) == "paused"
    clock[0] += 2401
    assert run(path, pytest.fail) == "expired"
    assert json.loads(path.read_text())["expiry_reason"] == "wall_limit"


def test_legacy_deadline_cannot_be_extended(tmp_path, clock, monkeypatch):
    path = tmp_path / "session"
    monkeypatch.delenv("SWARM_DISC010_CLOCK")
    assert run(path, pytest.fail, active=lambda: False) == "paused"
    monkeypatch.setenv("SWARM_DISC010_CLOCK", "active-v1")
    clock[0] += 601
    assert run(path, pytest.fail) == "expired"


def test_terminal_schema_and_complete_synthesis(tmp_path):
    def planner(ctx, _):
        if len(ctx["history"]) < 3:
            return decision(
                ctx, next(k for k in ctx["actions"] if k not in agent.TERMINAL)
            )
        props = agent.decision_schema(ctx["actions"], history=ctx["history"])[
            "properties"
        ]
        assert props["plan"] == {"type": "null"}
        assert props["basis"]["minItems"] == props["basis"]["maxItems"] == 3
        assert (
            props["basis"]["items"]["enum"]
            == ctx["final_response"]["basis_required_once"]
        )
        assert props["summary"]["maxLength"] == ctx["limits"]["summary_chars"] == 2000
        return decision(ctx, "request_method") | {"summary": "a" * 1500}

    path = tmp_path / "done"
    assert run(path, planner) == "method_requested"
    assert len(json.loads(path.read_text())["summary"]) == 1500


def test_rejection_records_every_violation_without_response(tmp_path):
    path = tmp_path / "rejected"

    def planner(ctx, _):
        if len(ctx["history"]) < 3:
            return decision(
                ctx, next(k for k in ctx["actions"] if k not in agent.TERMINAL)
            )
        return {
            "action": "stop",
            "basis": ["unknown_secret"] * 2,
            "plan": {"private": "secret"},
            "summary": "secret" * 400,
        }

    assert run(path, planner) == "invalid_choice"
    state = json.loads(path.read_text())
    assert "secret" not in path.read_text()
    rejection = state["receipts"][-1]["rejection"]
    assert rejection["terminal_only"] and rejection["summary_chars"] == 2400
    assert set(rejection["codes"]) == {
        "basis.unknown",
        "basis.duplicate",
        "basis.incomplete",
        "plan.must_be_null",
        "summary.over_limit",
    }
    assert len(state["history"]) == 3
    assert run(path, lambda *_: pytest.fail()) == "invalid_choice"
