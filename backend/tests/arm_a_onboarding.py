"""Exercise the pre-mandate capacity and competency receipt route offline."""

from uuid import uuid4

from app.api.routes import arm_a, arm_a_pilot
from app.services.quantitative_receipt import _digest


def record_pass(client, monkeypatch, root, agent, terms, *, fleet=False):
    if not fleet:
        client.app.include_router(arm_a_pilot.router)
        monkeypatch.setenv("ARM_A_PILOT_STORE", str(root / "pilot.db"))
    with monkeypatch.context() as patch:
        key = root / "onboard-test"
        key.write_bytes(b"risk" * 12)
        patch.setenv("ARM_A_RISK_KEY_FILE", str(key))
        body = {
            "agent": agent,
            "model": terms["model_version"],
            "revision": terms["experiment"]["competency_revision"],
            "stamp": arm_a_pilot.millis(),
            "attempt": str(uuid4()),
            "exam": None,
        }

        def send(req, valid=True):
            sig = arm_a.signature(
                "ARM_A_RISK_KEY_FILE", "arm-a-onboarding/v1:" + _digest(req)
            )
            return client.post(
                "/v1/arm-a/pilot/onboarding",
                json=req,
                headers={"X-Arm-Signature": sig if valid else "bad"},
            )

        assert send(body, False).status_code == 403
        patch.setattr(arm_a_pilot, "capacity", lambda db: False)
        assert send(body).status_code == 409
        patch.setattr(arm_a_pilot, "capacity", lambda db: True)
        assert send(body).json()["allowed"] is True
        assert send(body).status_code == 409
        result = body | {"exam": terms["paper_risk"]["exam"]}
        assert send(result | {"model": "foreign"}).status_code == 409
        assert send(result).json()["allowed"] is False
        assert send(result).status_code == 200
