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
        ops.watch(SimpleNamespace(tick=tick))
    assert not calls[-1]["journal_ok"]
    ops.write(
        "health.json",
        {"stamp": ops.now(), "action": "pause", "quota_ok": True, "journal_ok": True},
    )
    with pytest.raises(End):
        ops.watch(SimpleNamespace(tick=tick))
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
