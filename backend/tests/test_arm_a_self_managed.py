"""Three separately approved synthetic accounts on a common derivatives clock."""

import json
from copy import deepcopy
from datetime import timedelta
from uuid import uuid4

from app.api.routes import arm_a, arm_a_console
from app.services.quantitative_receipt import _digest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from tests import test_arm_a_comparison as fixtures
from tests.arm_a_onboarding import record_pass
from tests.test_arm_a_experiment import inputs

engine = fixtures.engine
client_fixture = fixtures.client_fixture
coverage_fixture = fixtures.coverage_fixture
registry = fixtures.registry
BASE = fixtures.BASE


def test_three_paper_mandates_and_control_builder(
    registry, client, monkeypatch, tmp_path
):
    client.app.include_router(arm_a_console.router)
    start = fixtures.START + timedelta(hours=1)
    t = inputs()["terms"]
    t.update(
        start=start.isoformat(),
        end=(start + timedelta(days=30)).isoformat(),
        objective="Study intraday relative strength without a trade quota",
        bybit_linear_perpetual=["BTCUSDT", "ETHUSDT"],
        max_quote_age_ms=5000,
    )
    t["experiment"].update(
        cohort="architect",
        competency_revision="a" * 64,
        flat_scan_seconds=180,
        timing={
            "execution_ms": 5000,
            "reasoning_seconds": 60,
            "horizon_seconds": 900,
            "max_drift_bps": 10,
        },
        policy={
            "architect": "author",
            "reviewer": "independent",
            "assumptions": "Conservative stress and fees for the full basket",
            "evidence": "e" * 64,
            "fractional_vs_volatility": "a" * 64,
            "independent_calculation": "b" * 64,
            "allocation_bps": 5000,
            "stressed_loss_bps": 100,
            "architect_signature": "0" * 128,
            "reviewer_signature": "0" * 128,
        },
    )
    monkeypatch.setenv("ARM_A_BULLETPROOF_COMMIT", "a" * 40)
    secret = tmp_path / "admission"
    secret.write_text("admission" * 6)
    monkeypatch.setenv("ARM_A_EXPERIMENT_KEY_FILE", str(secret))
    signers = {}
    for role in ("architect", "reviewer"):
        signer = signers[role] = Ed25519PrivateKey.generate()
        file = tmp_path / role
        file.write_text(
            signer.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw).hex()
        )
        monkeypatch.setenv(f"ARM_A_{role.upper()}_PUBLIC_FILE", str(file))
    fleet = tmp_path / "fleet"
    monkeypatch.setenv("ARM_A_FLEET_FILE", str(fleet))
    pins = {}
    plans = []
    agents = {}
    for slot in (1, 2, 5):
        agents[slot] = client.post(
            "/v1/arm-a/roster",
            json={
                "slot": slot,
                "identity": f"agent-{slot}",
                "virtual_usdt_cents": 5000,
            },
        ).json()["agent_id"]
    from tests.arm_risk_registry import prepare

    prepare(client, monkeypatch, tmp_path, t, signers, agents, start, registry)
    for slot, agent in agents.items():
        base = "/v1/arm-a/" + agent
        terms = deepcopy(t)
        if slot == 5:
            draft = {
                "agent_id": agent,
                "template": plans[0]["mandate"],
                "objective": t["objective"],
                "portfolio": str(uuid4()),
                "exam": "f" * 64,
            }
            url = "/v1/arm-a/pilot/objective-preview"
            assert (
                client.post(
                    url, json=draft | {"exam": t["paper_risk"]["exam"]}
                ).status_code
                == 409
            )
            response = client.post(url, json=draft)
            assert response.status_code == 200, response.text
            terms = response.json()["terms"]
            assert (
                not terms["experiment"]["policy"]
                and not terms["experiment"]["challenge"]
            )
            assert terms["max_hold_seconds"] == 30 * 86400
            assert terms["paper_risk"]["loss_cents"] == 5000
        else:
            if slot == 2:
                terms["paper_risk"].update(portfolio=str(uuid4()), exam="c" * 64)
                terms["experiment"]["challenge"] = {
                    "sample_bps": 5000,
                    "timeout_ms": 15000,
                    "extra_cost_cents": 50,
                }
            response = client.post(base + "/experiment/compile", json=terms)
            assert response.status_code == 200, response.text
            compiled = response.json()
            terms["paper_risk"]["candidate"] = compiled["candidate"]
            for role, signer in signers.items():
                terms["experiment"]["policy"][role + "_signature"] = signer.sign(
                    compiled["signing_scopes"][role].encode()
                ).hex()
        proposal = client.post(base + "/preview", json=terms).json()
        mandate = proposal["digest"]
        if slot == 5:
            assert mandate == response.json()["digest"]
        file = tmp_path / f"worker{slot}"
        file.write_text(str(slot) * 40)
        pins[mandate] = str(file)
        fleet.write_text(json.dumps(pins))
        if slot == 5:
            assert client.post(base + "/confirm", json=proposal).status_code == 409
        record_pass(client, monkeypatch, tmp_path, agent, terms)
        if slot == 1:
            wrong = deepcopy(terms)
            wrong["experiment"]["policy"]["allocation_bps"] += 1
            preview = client.post(base + "/preview", json=wrong).json()
            refusal = client.post(base + "/confirm", json=preview)
            assert refusal.status_code == 409 and "policy" in refusal.json()["detail"]
        response = client.post(base + "/confirm", json=proposal)
        assert response.status_code == 201, response.text
        body = {
            "mandate": mandate,
            "fee_ppm": 550,
            "notional_cents": 1000,
            "minimum_coverage_pct": 80,
            "sources": {},
            "policy": "d" * 64
            if slot == 5
            else terms["experiment"]["policy"]["registry"],
            "parent": _digest(plans[0]) if plans else None,
            "factor": {1: "baseline", 2: "challenge", 5: "self_managed"}[slot],
        }
        if slot == 5:
            body["challenged_peer"] = _digest(plans[1])
            for diff in (
                {"challenged_peer": body["parent"]},
                {"fee_ppm": 551},
                {"notional_cents": 999},
            ):
                assert (
                    client.post(
                        BASE + "/protocol-preview", json=body | diff
                    ).status_code
                    == 409
                )
        response = client.post(BASE + "/protocol-preview", json=body)
        assert response.status_code == 200, response.text
        plan = response.json()["plan"]
        plans.append(plan)
        assert (
            client.post(BASE + "/" + _digest(plan) + "/register", json=body).status_code
            == 200
        )
    assert client.post(url, json=draft).status_code == 409
    from tests.arm_risk_registry import race

    race(registry, plans, client, monkeypatch, start)
    monkeypatch.setattr(arm_a, "now_utc", lambda: start + timedelta(days=31))
    assert len(client.get(BASE).json()) == 3
    renewal = deepcopy(terms)
    from datetime import datetime

    for k in ("start", "end"):
        renewal[k] = (
            datetime.fromisoformat(terms[k].replace("Z", "+00:00")) + timedelta(days=32)
        ).isoformat()
    result = client.post(base + "/preview", json=renewal)
    assert result.status_code == 200, result.text
    next_draft = result.json()
    assert next_draft["proposal"]["continuation"]["parent"] == mandate
    assert next_draft["proposal"]["continuation"]["sequence"] == 0
    record_pass(client, monkeypatch, tmp_path, agent, renewal)
    for _ in range(2):
        result = client.post(base + "/confirm", json=next_draft)
        assert result.status_code == 201, result.text
    reset = deepcopy(renewal)
    reset["paper_risk"]["portfolio"] = str(uuid4())
    new = client.post(base + "/preview", json=reset).json()
    assert client.post(base + "/confirm", json=new).status_code == 409


def test_vm1_onboarding_transport_before_mandate(
    registry, client, monkeypatch, tmp_path
):
    from contextlib import nullcontext
    from types import SimpleNamespace
    from uuid import uuid4

    import arm_a_onboard
    from app.api.routes import arm_a_pilot

    client.app.include_router(arm_a_pilot.router)
    agent = client.post(
        "/v1/arm-a/roster",
        json={"slot": 5, "identity": "paper-control", "virtual_usdt_cents": 5000},
    ).json()["agent_id"]
    key = tmp_path / "signing"
    key.write_bytes(b"risk" * 12)
    monkeypatch.setenv("ARM_A_RISK_KEY_FILE", str(key))
    monkeypatch.setenv("ARM_A_PILOT_STORE", str(tmp_path / "pilot.db"))
    monkeypatch.setenv("SWARM_API_URL", "https://testserver/v1")
    monkeypatch.setenv("SSL_CERT_FILE", "offline")
    monkeypatch.setattr(arm_a_pilot, "capacity", lambda db: True)
    monkeypatch.setattr(
        arm_a_onboard, "ssl", SimpleNamespace(create_default_context=lambda **kw: None)
    )
    monkeypatch.setattr(
        arm_a_onboard, "httpx", SimpleNamespace(Client=lambda **kw: nullcontext(client))
    )
    args = (agent, "offline", "b" * 64, str(uuid4()), key.read_bytes())
    arm_a_onboard.register(*args)
    arm_a_onboard.register(*args, exam="a" * 64)
    with arm_a_pilot.store() as db:
        assert db.execute(
            "SELECT agent,model,revision,exam FROM competency_attempts"
        ).fetchall() == [(agent, "offline", "b" * 64, "a" * 64)]
        assert db.execute("SELECT count(*) FROM commands").fetchone() == (0,)


def test_preapproved_tightening_no_automatic_recovery():
    from app.api.routes.arm_risk_pool import reassess, DAY

    p = {
        "tightened_bps": 4000,
        "tighten_cents": 50,
        "suspend_cents": 90,
        "cooldown_seconds": 300,
    }
    a = {"end_ms": 5 * DAY}
    x = {"gross_cents": 1300, "loss_cents": 75, "drawdown_cents": 50}
    state = {"members": {"agent": x}, "factor": 10000, "at": 0, "day": -1, "until": 0}
    assert reassess(state, p, a, DAY) == 4000
    assert state["delta"] == -6000 and state["until"] == DAY + 300000
    x["drawdown_cents"] = 0
    assert reassess(state, p, a, 2 * DAY) == 4000
    x["drawdown_cents"] = 100
    assert reassess(state, p, a, 2 * DAY + 100) == 0
    x["drawdown_cents"] = 0
    assert reassess(state, p, a, 3 * DAY) == 0


def test_fault_seal_and_journal_reconciliation(monkeypatch):
    from types import SimpleNamespace
    import pytest
    from fastapi import HTTPException
    from app.api.routes import arm_risk_certification as cert
    from app.services.arm_a_risk import signature

    secret = "cert-test" * 5
    monkeypatch.setenv("ARM_A_BULLETPROOF_COMMIT", "f" * 40)
    monkeypatch.setattr("app.services.arm_a_risk.read_secret", lambda path: secret)
    circuit = ["manual_stop", "quota", "stale", "disconnect", "journal"]
    report = {
        "at": 1900000000000,
        "commit": "f" * 40,
        "mandate": "b" * 64,
        "stopped": True,
        "order_rights": False,
        "sequence": 0,
        "head": "0" * 64,
        "net": "0",
        "drills": {
            k: {
                "head": _digest(k),
                "journal": _digest([k]),
                "path": ["working", "partial", "halt", "closed"],
            }
            for k in circuit
        },
    }
    plan = {
        "mandate": report["mandate"],
        "end": report["at"] - 1,
        "commit": report["commit"],
    }
    packet = cert.Packet(
        body=report, signature=signature("test", "shutdown:" + _digest(report))
    )
    cert.validate(packet, plan, report["at"])
    with pytest.raises(HTTPException):
        cert.validate(
            packet.model_copy(update={"signature": "0" * 64}), plan, report["at"]
        )
    id = uuid4()
    journal = [
        SimpleNamespace(kind="reserve", id=id),
        SimpleNamespace(
            kind="finish", record={"parent_event_id": str(id), "status": "journaled"}
        ),
    ]
    assert not cert.inspect(journal, [], packet)["blockers"]
    assert (
        "unreconciled risk journal"
        in cert.inspect(journal, ["lost"], packet)["blockers"]
    )
    assert "unreconciled decisions" in cert.inspect(journal[:1], [], packet)["blockers"]
