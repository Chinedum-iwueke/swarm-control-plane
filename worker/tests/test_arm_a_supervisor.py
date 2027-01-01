"""Offline guard checks. Set PYTHONPATH to both worker and Bulletproof modules."""

from types import SimpleNamespace

import pytest

pytest.importorskip("bt.institutional.arm_a_execution")
import arm_a_supervisor as ops


def test_safety_gates_and_restart(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(ops, "now", lambda: 3000)
    monkeypatch.setenv("ARM_A_DECISION_SPOOL", str(tmp_path))
    ops.write("confirmation.json", {"roster": {"session_id": "test"}})
    runner = ops.Runner(None, None)
    runner.status = {
        "action": "start",
        "at": 2900,
        "active": True,
        "capacity": True,
        "storage": True,
    }
    runner.journal_at = 2999
    assert not runner.permitted()
    ops.write("watch.json", {"stamp": 3000})
    assert runner.permitted()
    for flag in ("active", "capacity", "storage"):
        runner.status[flag] = False
        assert not runner.permitted()
        runner.status[flag] = True
    for action in ("pause", "drain", "stop"):
        runner.status["action"] = action
        assert not runner.permitted()
    runner.status["action"] = "start"
    ops.STOP.touch()
    assert not runner.permitted()
    assert not ops.Runner(None, None).permitted()


def test_pause_and_loss_of_controller_do_not_disable_protection(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    calls = []
    monkeypatch.setattr(
        ops,
        "head",
        lambda b: {"quantity": "0.001", "remaining": "0.001", "protecting": False},
    )

    class End(Exception):
        pass

    def tick(stamp, frame, **kw):
        calls.append(kw)
        raise End()

    with pytest.raises(End):
        ops.watch(SimpleNamespace(tick=tick, exp={}))
    assert not calls[-1]["journal_ok"]
    ops.write(
        "health.json",
        {"stamp": ops.now(), "action": "pause", "quota_ok": True, "journal_ok": True},
    )
    with pytest.raises(End):
        ops.watch(SimpleNamespace(tick=tick, exp={}))
    assert calls[-1]["manual_stop"]


def test_no_account_topup():
    b = SimpleNamespace(
        endowment=ops.D("1000"),
        terms={
            "max_exposure_usdt_cents": 7500,
            "daily_drawdown_usdt_cents": 1000,
            "total_drawdown_usdt_cents": 1000,
        },
    )
    proof = {"equity_cents": 99500, "positions": {"BTCUSDT": -5000}}
    a = ops.account_fields(b, proof, {"peak": "1"})
    assert a == {
        "remaining_exposure_cents": 2500,
        "remaining_daily_loss_cents": 400,
        "remaining_total_loss_cents": 400,
    }


def test_exhaustion_observes_quotes_without_new_decisions(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    s = {"active": True, "action": "start", "storage": True, "calls": 6}
    assert ops.feed_required(s, {})
    assert not ops.wake_available(s, 6)
    assert not ops.wake_available({}, 6)
    assert ops.wake_available(s | {"calls": 5}, 6)
    for changes in (
        {"active": False},
        {"action": "pause"},
        {"action": "stop"},
        {"storage": False},
    ):
        assert not ops.feed_required(s | changes, {})
        assert ops.feed_required(s | changes, {"quantity": "-0.001"})
    ops.STOP.touch()
    assert not ops.feed_required(s, {})


def test_post_decision_refresh(monkeypatch):
    frames = iter([1000, 1100])
    monkeypatch.setattr(ops, "now", lambda: 1200)
    monkeypatch.setattr(
        ops, "read", lambda path: next(frames) if path == ops.FRAME else {}
    )
    monkeypatch.setattr(ops, "remember", lambda f: None)
    state = {"quantity": "0", "remaining": "0", "entry": "0", "net": "0"}
    published = []
    runner = SimpleNamespace(
        status={"revision": 1},
        permitted=lambda: True,
        publish=published.append,
        book=SimpleNamespace(
            exp={},
            reconcile=lambda: state,
            _quote=lambda f, t, listing: (f, {}),
            preflight=lambda f, e, t: {"stamp": f},
        ),
    )

    def run():
        return ops.Runner.refresh(
            runner,
            {
                "finished_ms": 1000,
                "answer": {"listing": "bybit:linear:ETHUSDT", "expires_ms": 4000},
            },
            state,
            {"execution_ms": 2000},
            1,
        )

    assert run() == (state, 1100, {"stamp": 1100})
    frames = iter([1150])
    runner.book.reconcile = lambda: state | {"quantity": "1"}
    with pytest.raises(ValueError, match="Account changed"):
        run()
    runner.status["revision"] = 2
    with pytest.raises(TimeoutError):
        run()
    assert published == [1100]


def test_compressed_market_evidence_replay(tmp_path, monkeypatch):
    monkeypatch.setattr(ops, "ARCHIVE", tmp_path)
    packet = {"receipt": {"receipt_digest": "a" * 64, "milestone": "ARM-A-002"}}
    ref = ops.remember(packet)
    assert ops.archived_frame(ref) == packet
    ops.write(tmp_path / "old.json", packet)
    assert ops.archived_frame("old") == packet


def test_fleet_private_book_and_codex_home(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("ARM_A_SHARED_FRAME", str(tmp_path.parent / "frame.json"))
    config = {"contract": {"agent_id": tmp_path.name}}
    for key in ("ARM_A_RESERVATION_DB", "ARM_A_DECISION_SPOOL", "SWARM_CODEX_HOME"):
        monkeypatch.setenv(key, str(tmp_path / key))
    ops.isolated_paths(config)
    for key in ("ARM_A_RESERVATION_DB", "ARM_A_DECISION_SPOOL", "SWARM_CODEX_HOME"):
        with monkeypatch.context() as patch:
            patch.setenv(key, str(tmp_path.parent / key))
            with pytest.raises(ValueError, match="Foreign"):
                ops.isolated_paths(config)


def test_competency_onboarding_and_model_change(tmp_path, monkeypatch):
    from uuid import uuid4

    import arm_a_decide
    import arm_a_onboard as onboarding

    agent = str(uuid4())
    root = tmp_path / agent
    home = root / "codex"
    home.mkdir(parents=True)
    monkeypatch.chdir(root)
    ops.write(home / "auth.json", {"auth_mode": "chatgpt"})
    (root / "risk").write_bytes(b"x" * 32)
    for key, value in {
        "ARM_A_MODEL_REVISION": "release-a",
        "SWARM_CODEX_MODEL": "fixture",
        "ARM_A_RISK_KEY_FILE": "risk",
        "SWARM_CODEX_HOME": str(home),
        "SWARM_OPENAI_BILLING_LANE": "subscription",
        "SWARM_API_URL": "https://offline.invalid",
        "SWARM_AGENT_TOKEN": "fixture",
    }.items():
        monkeypatch.setenv(key, value)
    calls = []
    monkeypatch.setattr(onboarding.secrets, "randbelow", lambda n: 9)

    attempts = []
    monkeypatch.setattr(onboarding, "register", lambda *args: attempts.append(args))

    def respond(questions, deadline, schema, prompt):
        assert len(questions) == 19 and set(questions) == set(schema["required"])
        calls.append(questions)
        return {
            "linear_pnl": "60",
            "inverse_pnl": "0.5",
            "fee": "10",
            "funding": "4",
            "quantity": "1.20",
            "price": "101.1",
            "minimum": "no",
            "remaining": "16",
            "reserve": "reserved",
            "reduce_only": "no",
            "settlement": "USDT",
            "reference": "mark",
            "stop": "no" if len(calls) == 1 else "yes",
            "margin": "40",
            "tier": "5",
            "cross": "yes",
            "index": "index",
            "rejected_exit": "retain_risk_and_alert",
            "one_way": "2",
        }

    monkeypatch.setattr(arm_a_decide, "call", respond)
    with pytest.raises(ValueError, match="competency_failed"):
        onboarding.onboard(agent)
    assert not list((root / "competency").glob("*.json"))
    passed = onboarding.onboard(agent)
    assert passed == onboarding.onboard(agent) and len(calls) == 2
    assert (
        len(attempts) == 4
        and attempts[-1] == attempts[-2]
        and attempts[-1][-1] == passed["exam"]
    )
    book = SimpleNamespace(
        agent=agent,
        exp=passed,
        terms={"model_version": "fixture", "paper_risk": passed, "experiment": passed},
        keys={"risk": b"x" * 32},
        validation_expiry=lambda packet, now: now + 900000,
    )
    assert ops.qualification_health(book) == {"competency_ok": True, "specs_until": 0}
    ops.write("spec-validation.json", {})
    assert ops.qualification_health(book)["specs_until"] > ops.now()
    monkeypatch.setenv("ARM_A_MODEL_REVISION", "release-b")
    assert onboarding.onboard(agent)["exam"] != passed["exam"] and len(calls) == 3
    monkeypatch.setenv("SWARM_CODEX_MODEL", "other")
    assert (
        onboarding.onboard(agent)["competency_revision"]
        != passed["competency_revision"]
        and len(calls) == 4
    )


def test_shared_specs_are_revoked_and_renewed_without_agent_network(
    tmp_path, monkeypatch
):
    from bt.institutional import arm_a_transport

    monkeypatch.chdir(tmp_path)
    ops.ARCHIVE.mkdir()
    path = tmp_path / "market.specs"
    monkeypatch.setenv("ARM_A_SHARED_FRAME", str(tmp_path / "market.json"))
    monkeypatch.setattr(arm_a_transport, "vps1", lambda: pytest.fail("agent used SSH"))
    monkeypatch.setattr(ops, "now", lambda: 100000)
    book = SimpleNamespace(
        terms={"start": "1970-01-01T00:00:00Z"},
        end=999999,
        env={},
        symbols=["BTCUSDT"],
        mandate="x",
        keys={"feed": b"key"},
    )
    ops.write(path, {"pass": 1})

    def validate(packet, *args, partial=False):
        assert not partial
        return {"epoch": packet["pass"]}

    monkeypatch.setattr(ops.competency, "validate_snapshot", validate)
    observed = []

    class End(Exception):
        pass

    def advance(_seconds):
        observed.append(ops.read("spec-validation.json"))
        if len(observed) == 3:
            raise End
        ops.write(path, {} if len(observed) == 1 else {"pass": 2})
        ops.os.utime(path, (len(observed), len(observed)))

    monkeypatch.setattr(ops.time, "sleep", advance)
    with pytest.raises(End):
        ops.monitor_specs(book)
    assert observed == [{"epoch": 1}, {"blocked": True, "stamp": 100000}, {"epoch": 2}]
    assert len(list(ops.ARCHIVE.glob("*.spec"))) == 2


def test_stopped_book_required_for_shutdown_seal(tmp_path, monkeypatch):
    import arm_risk_certify as cert

    monkeypatch.chdir(tmp_path)
    state = {
        "quantity": "0",
        "remaining": "0",
        "protecting": False,
        "net": "-0.1",
        "sequence": 3,
        "event_id": "e" * 64,
    }
    book = SimpleNamespace(
        policy={"source_commit": "a" * 40},
        end=500,
        mandate="d" * 64,
        keys={"execution": b"e" * 32},
        reconcile=lambda *, shutdown: state,
        pending=lambda: [],
    )
    with pytest.raises(ValueError):
        cert.seal(book, 501, "a" * 40, {})
    cert.STOP.touch()
    with pytest.raises(ValueError):
        cert.seal(book, 499, "a" * 40, {})
    packet = cert.seal(book, 501, "a" * 40, {})
    assert packet["body"]["stopped"] and not packet["body"]["order_rights"]
    state["remaining"] = "0.1"
    with pytest.raises(ValueError):
        cert.seal(book, 501, "a" * 40, {})


def test_attempt_recovery_is_idempotent_and_redacted(monkeypatch, tmp_path):
    from uuid import uuid4

    import arm_a_decide

    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("ARM_A_DECISION_SPOOL", str(tmp_path))
    key = tmp_path / "fixture-key"
    key.write_bytes(b"d" * 40)
    monkeypatch.setenv("ARM_A_DECISION_KEY_FILE", str(key))
    ops.write("confirmation.json", {"roster": {"session_id": "test"}})
    book = SimpleNamespace(agent=str(uuid4()), mandate="b" * 64)
    root = tmp_path / book.agent
    root.mkdir()
    runner = ops.Runner(book, None)
    finish = {
        "event_id": str(uuid4()),
        "mandate": book.mandate,
        "status": "journaled",
        "parent_event_id": str(uuid4()),
        "answer": {"action": "enter", "why_now": "restricted"},
    }
    ops.write(root / (finish["parent_event_id"] + ".ack"), finish)
    runner.recover_attempts()
    queued = next(root.glob("*.attempt"))
    data = queued.read_bytes()
    assert (
        b"restricted" not in data
        and ops.read(queued)["json"]["reason"] == "interrupted"
    )
    runner.recover_attempts()
    assert queued.read_bytes() == data
    monkeypatch.setattr(
        arm_a_decide, "send", lambda *args: {"parent_event_id": "wrong"}
    )
    with pytest.raises(ValueError):
        runner.sync_attempts()
    assert queued.exists()
    monkeypatch.setattr(
        arm_a_decide, "send", lambda *args: {"parent_event_id": finish["event_id"]}
    )
    runner.sync_attempts()
    runner.recover_attempts()
    assert not queued.exists() and queued.with_suffix(".sent").read_bytes() == data
    assert ops.rejection(ValueError("do not forward this")) == "invalid_input"
    assert ops.rejection(ValueError("dislocated_market")) == "dislocated_market"


def test_feed_keeps_fresh_legs_for_watchdog():
    def quote(frame, at, listing):
        if listing not in frame:
            raise ValueError("stale")
        return frame[listing], {}

    book = SimpleNamespace(_quote=quote)
    state = {"book": {"legs": {"a": {"listing": "ETH"}, "b": {"listing": "BTC"}}}}
    assert ops.feed_stamp(book, state, {"BTC": 999}, "ETH") == 999
    with pytest.raises(ValueError):
        ops.feed_stamp(book, state, {"SOL": 999}, "ETH")


def test_public_archive_and_trace(monkeypatch, tmp_path):
    from copy import deepcopy

    monkeypatch.setattr(ops, "ARCHIVE", tmp_path)
    monkeypatch.setenv("ARM_A_PUBLIC_ARCHIVE", str(tmp_path / "public"))
    view = dict(bid="99", ask="101", markPrice="100", bid_size="10", ask_size="11")
    packet = {
        "receipt": dict(
            receipt_digest="b" * 64,
            milestone="ARM-A-002",
            result=dict(
                rows=[dict(listing_id="ETH", quote=dict(view=view))], as_of=150000
            ),
        )
    }
    ref = ops.remember(packet)
    assert ops.archived_frame(ref) == packet
    assert (tmp_path / "public" / "bb" / (ref + ".json.gz")).exists()
    private = {"receipt": dict(receipt_digest="c" * 64, milestone="ARM-A-003")}
    assert (tmp_path / (ops.remember(private) + ".json")).exists()
    later = deepcopy(packet)
    later["receipt"]["receipt_digest"] = "d" * 64
    later["receipt"]["result"]["rows"][0]["quote"]["view"]["markPrice"] = "100.05"
    assert ops.conditions(packet, later, "ETH") == dict(
        observation=ref,
        refreshed="d" * 64,
        depth_cents=99000,
        sigma_millibp=None,
        drift_millibp=5000,
    )
