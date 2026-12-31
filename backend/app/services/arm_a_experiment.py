"""Separate founder-approved paper capability. No research or broker authority."""

import hmac
import os

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from app.core.config import read_secret
from app.services.arm_a_risk import signature
from app.services.quantitative_receipt import _digest


def compile_experiment(terms):
    data = terms.model_dump(mode="json")
    exp = data["experiment"]
    if exp["policy"]:
        for role in ("architect", "reviewer"):
            exp["policy"].pop(role + "_signature")
    policy = {
        "schema": "arm-a-005/v1",
        "model": terms.model,
        "version": terms.model_version,
        "prompt": "arm-a-experiment/v1",
        "objective": terms.objective,
        "source_commit": exp["source_commit"],
        "latency_ms": exp["latency_ms"],
        "impact_bps": exp["impact_bps"],
        "protection": exp["protection"],
        "environment": data["paper_risk"]["environment"],
        "authority": "paper_only",
        "experiment": _digest(exp),
    }
    data["paper_risk"]["candidate"] = _digest(policy)
    return policy, data


def authorize(mandate):
    terms = mandate.terms
    exp = terms.experiment
    if not exp or exp.source_commit != os.getenv("ARM_A_BULLETPROOF_COMMIT"):
        raise ValueError("Experimental source mismatch")
    if exp.positions and exp.source_commit != os.getenv("ARM_A_PORTFOLIO_COMMIT"):
        raise ValueError("Portfolio simulator release unavailable")
    if exp.cohort == "hyro_one_step" and exp.source_commit != os.getenv(
        "ARM_A_ONE_STEP_COMMIT"
    ):
        raise ValueError("One-Step simulator release unavailable")
    policy, data = compile_experiment(terms)
    if terms.paper_risk.candidate != _digest(policy):
        raise ValueError("Experimental candidate mismatch")
    if exp.policy:
        keys = set()
        for role in ("architect", "reviewer"):
            public = bytes.fromhex(
                read_secret(os.getenv(f"ARM_A_{role.upper()}_PUBLIC_FILE")) or ""
            )
            keys.add(public)
            scope = _digest(
                [
                    exp.version,
                    role,
                    str(mandate.agent_id),
                    mandate.registration.model_dump(),
                    data,
                ]
            )
            try:
                Ed25519PublicKey.from_public_bytes(public).verify(
                    bytes.fromhex(getattr(exp.policy, role + "_signature")),
                    scope.encode(),
                )
            except InvalidSignature as exc:
                raise ValueError("Unsigned policy") from exc
        if len(keys) != 2:
            raise ValueError("Independent policy keys required")
    key = read_secret(os.getenv("ARM_A_EXPERIMENT_KEY_FILE"))
    if not key or any(
        hmac.compare_digest(
            key.encode(),
            (read_secret(os.getenv(f"ARM_A_{role}_KEY_FILE")) or "").encode(),
        )
        for role in ("AUTHORITY", "RISK", "SIGNING", "EXECUTION", "DECISION")
    ):
        raise ValueError("Dedicated admission key required")
    return signature("ARM_A_EXPERIMENT_KEY_FILE", exp.version + ":" + mandate.digest())
