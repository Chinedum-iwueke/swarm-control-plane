"""Founder authorization and independently signed policy boundaries."""

from uuid import uuid4

import pytest
from app.schemas.arm_a import Mandate, Objective
from app.services.arm_a_experiment import authorize, compile_experiment
from app.services.quantitative_receipt import _digest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from tests.test_arm_a import TERMS


def inputs():
    risk = {
        "version": "arm-a-003/v1",
        "portfolio": str(uuid4()),
        "candidate": "0" * 64,
        "environment": "1" * 64,
        "exam": "2" * 64,
        "rule_version": "test",
        "leverage": 1,
        "gross_cents": 5000,
        "net_cents": 5000,
        "cluster_cents": 5000,
        "loss_cents": 100,
        "buffer_cents": 100,
        "gap_bps": 100,
        "slippage_bps": 10,
        "divergence_bps": 50,
        "max_orders": 1,
    }
    exp = {
        "version": "arm-a-experiment/v1",
        "cohort": "generalist",
        "source_commit": "a" * 40,
        "latency_ms": 100,
        "impact_bps": 1,
        "protection": "reduce_at_touch",
    }
    terms = TERMS | {
        "bybit_spot": [],
        "bybit_linear_perpetual": ["BTCUSDT"],
        "tools": ["snapshot", "own_account", "own_journal"],
        "paper_risk": risk,
        "experiment": exp,
    }
    return {
        "agent_id": str(uuid4()),
        "registration": {"identity": "pilot", "virtual_usdt_cents": 5000, "slot": 1},
        "previous": None,
        "interpretation": "Test paper only",
        "terms": terms,
    }


def test_architect_and_reviewer_must_sign_same_terms(tmp_path, monkeypatch):
    body = inputs()
    terms = body["terms"]
    policy = {
        "architect": "author",
        "reviewer": "independent",
        "assumptions": "Bound losses under adverse funding and gap assumptions",
        "evidence": "1" * 64,
        "fractional_vs_volatility": "2" * 64,
        "independent_calculation": "3" * 64,
        "allocation_bps": 5000,
        "stressed_loss_bps": 100,
        "architect_signature": "0" * 128,
        "reviewer_signature": "0" * 128,
    }
    terms["experiment"].update(cohort="architect", policy=policy)
    candidate, data = compile_experiment(Objective.model_validate(terms))
    terms["paper_risk"]["candidate"] = _digest(candidate)
    monkeypatch.setenv("ARM_A_BULLETPROOF_COMMIT", "a" * 40)
    key = tmp_path / "key"
    key.write_text("test" * 12)
    monkeypatch.setenv("ARM_A_EXPERIMENT_KEY_FILE", str(key))
    for role in ("architect", "reviewer"):
        private = Ed25519PrivateKey.generate()
        path = tmp_path / role
        path.write_text(
            private.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw).hex()
        )
        monkeypatch.setenv(f"ARM_A_{role.upper()}_PUBLIC_FILE", str(path))
        scope = _digest(
            ["arm-a-experiment/v1", role, body["agent_id"], body["registration"], data]
        )
        with pytest.raises(ValueError):
            authorize(Mandate.model_validate(body))
        policy[role + "_signature"] = private.sign(scope.encode()).hex()
    assert len(authorize(Mandate.model_validate(body))) == 64
    terms["paper_risk"]["buffer_cents"] += 1
    with pytest.raises(ValueError, match="Unsigned policy"):
        authorize(Mandate.model_validate(body))
    policy["reviewer"] = "AUTHOR"
    with pytest.raises(ValueError):
        Mandate.model_validate(body)


def test_control_has_only_fixed_budget_and_no_reviewers():
    body = inputs()
    terms = body["terms"]
    terms.update(
        objective="Study whether funding and depth justify taking any exposure",
        max_hold_seconds=30 * 86400,
        daily_drawdown_usdt_cents=5000,
        total_drawdown_usdt_cents=5000,
    )
    terms["paper_risk"]["loss_cents"] = 5000
    terms["experiment"]["cohort"] = "self_managed"
    with pytest.raises(ValueError, match="Slot five"):
        Mandate.model_validate(body)
    body["registration"]["slot"] = 5
    assert Mandate.model_validate(body).terms.experiment.cohort == "self_managed"
    terms["experiment"]["challenge"] = {
        "sample_bps": 1,
        "timeout_ms": 100,
        "extra_cost_cents": 1,
    }
    with pytest.raises(ValueError):
        Mandate.model_validate(body)
    del terms["experiment"]["challenge"]
    terms["paper_risk"]["gross_cents"] = 4900
    with pytest.raises(ValueError):
        Mandate.model_validate(body)


@pytest.mark.parametrize(
    "change",
    [
        {"capital": 1},
        {"promotion": True},
        {"order_rights": True},
        {"version": "RISK-004"},
        {"protection": "freeze_monitor"},
        {"cohort": "architect"},
    ],
)
def test_no_implicit_rights(change):
    body = inputs()
    body["terms"]["experiment"].update(change)
    with pytest.raises(ValueError):
        Mandate.model_validate(body)
