"""Offline cross-service policy issuance for two matched managed accounts."""

import json
from copy import deepcopy
from datetime import timedelta
from pathlib import Path

from app.api.routes import arm_a, arm_risk
from app.services.quantitative_receipt import _digest

from tests.test_arm_a import START

BASE = "/v1/arm-a/risk/"


def prepare(client, monkeypatch, tmp_path, t, signers, agents, start, engine):
    import arm_risk_policy as worker

    data = json.loads(
        Path(__file__).with_name("fixtures").joinpath("arm_risk.json").read_text()
    )
    client.app.include_router(arm_risk.router)
    secret = tmp_path / "registry"
    secret.write_bytes(b"r" * 48)
    monkeypatch.setenv("ARM_RISK_REGISTRY_KEY_FILE", str(secret))
    monkeypatch.setattr(arm_a, "now_utc", lambda: START + timedelta(milliseconds=100))
    at = arm_risk.now()
    t["paper_risk"].update(
        environment=_digest(data["environment"]),
        divergence_bps=100,
        rule_version="test-linear-1",
    )
    from tests.arm_q01 import qualify

    grade = qualify(client, monkeypatch, engine, signers)
    from tests.test_arm_risk_allocation import fixture
    from arm_risk_allocation import exercise

    choice = dict(
        selected="equal",
        alternative="cash",
        **{
            k: "Independent synthetic research only"
            for k in ("rationale", "cash", "exclusions", "uncertainty", "sensitivity")
        },
    )
    packet = exercise(fixture(), choice, "a" * 40, signers["architect"].sign)
    result = client.post(BASE + "allocation-studies", json=packet)
    assert result.status_code == 200, result.text[:140]
    assert not result.json()["policy_authority"]
    assert client.post(BASE + "allocation-studies", json=packet).json() == result.json()
    packet["payload"]["choice"]["selected"] = "cash"
    assert client.post(BASE + "allocation-studies", json=packet).status_code == 409
    # Synthetic 50 USDT book with a 10 USDT minimum lot. Allow the
    # 130% stress only in this fixture, never in an existing authority.
    t.update(daily_drawdown_usdt_cents=1500, total_drawdown_usdt_cents=1600)
    t["paper_risk"]["loss_cents"] = 1500
    authority = {
        "controls": dict(
            loss_bps=3000,
            extra_gap_bps=5,
            budget_reason="Synthetic fixture including minimum lot squeeze.",
            acknowledgment="virtual only, uncertain edge and unbounded gaps, no promotion",
            retries=1,
            cooldown_seconds=60,
        ),
        "investigation": dict(
            seconds=300, max_calls=5, call_cents=25, budget_cents=100
        ),
        "qualification": grade["digest"],
        "architect_revision": grade["candidate"]["revision"],
        "agents": [agents[1], agents[2]],
        "pool": {
            "sleeves": {
                agents[i]: {"gross_cents": 1500, "loss_cents": 1500} for i in (1, 2)
            },
            "gross_cents": 2500,
            "loss_cents": 2000,
            "tighten_cents": 50,
            "suspend_cents": 100,
            "tightened_bps": 5000,
            "cooldown_seconds": 60,
        },
        "contract": "paper",
        "objective": t["objective"],
        "budget_cents": 5000,
        "gross_cents": 5000,
        "loss_cents": 1500,
        "daily_cents": 1500,
        "total_cents": 2000,
        "buffer_cents": 100,
        "start_ms": int(start.timestamp() * 1000),
        "end_ms": int((start + timedelta(days=30)).timestamp() * 1000),
        "hold_seconds": 3600,
        "products": ["BTCUSDT", "ETHUSDT"],
        "margin": "cross",
        "venue_leverage": 1,
        "ceiling_bps": 10000,
        "gap_bps": 100,
        "slippage_bps": 10,
        "divergence_bps": 100,
        "vol_target_bps": 50,
        "age_ms": 5000,
        "environment": t["paper_risk"]["environment"],
        "history": _digest(data["history"]),
        "source": _digest(data["source"]),
        "commit": "a" * 40,
        "architect": "author",
        "reviewer": "independent",
        "previous": None,
        "rule_version": "test-linear-1",
    }

    def post(path, x, status=200):
        r = client.post(BASE + path, json=x)
        assert r.status_code == status, r.text[:500]
        return r.json()

    for change in (
        {"venue_leverage": 3},
        {"ceiling_bps": 30000},
        {"loss_cents": 1600},
        {"reviewer": "author"},
    ):
        post("authority-preview", authority | change, 422)
    post("authority-preview", authority | {"agents": [agents[5]], "pool": None}, 409)
    post("authority-preview", authority | {"start_ms": at}, 409)
    post("authority-preview", authority | {"qualification": "0" * 64}, 409)
    post("authority-preview", authority | {"architect_revision": "a" * 64}, 409)
    post("authority-preview", authority | {"architect": "other"}, 409)
    post("authority-preview", authority | {"controls": None}, 422)
    from app.api.routes import arm_risk_validation as validation
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    client.app.include_router(validation.router)
    validator = Ed25519PrivateKey.generate()
    file = tmp_path / "validation.json"
    monkeypatch.setenv("ARM_RISK_VALIDATION_FILE", str(file))
    post("authority-preview", authority, 409)
    config = dict(
        candidate=grade["candidate"],
        validator=validator.public_key().public_bytes_raw().hex(),
        identity="independent-model-validator",
        engine="a" * 40,
        runner="b" * 64,
    )

    def configure(**changes):
        file.write_text(json.dumps(config | changes))

    body = dict(grade=grade["digest"], previous=None)
    for role in ("architect", "reviewer"):
        configure(validator=signers[role].public_key().public_bytes_raw().hex())
        post("validation/issue", body, 409)
    configure()
    issue = post("validation/issue", body)
    assert not issue["order_rights"] and issue["kind"] == "q06_issue"
    post("validation/issue", body, 409)
    opinion = dict(
        verdict="eligible",
        competence="Synthetic blind exam passed.",
        limitations="Short histories remain uncertain.",
        drift="No scored intervals available.",
        reassessment="Review any changed calibration.",
    )
    payload = dict(
        version=validation.VERSION, assignment=issue["digest"], opinion=opinion
    )

    def signed(key):
        return dict(
            payload=payload, signature=key.sign(_digest(payload).encode()).hex()
        )

    for role in ("architect", "reviewer"):
        post("validation/submit", signed(signers[role]), 409)
    with monkeypatch.context() as m:
        m.setattr(arm_a, "now_utc", lambda: START + timedelta(minutes=21))
        post("validation/submit", signed(validator), 409)
    result = post("validation/submit", signed(validator))
    assert result["eligible"] and not result["order_rights"]
    assert post("validation/submit", signed(validator)) == result
    renewal = dict(candidate=grade["candidate"], previous=grade["digest"])
    post("validation/requalify", renewal, 409)
    from sqlalchemy.orm import Session as ValidationSession

    with ValidationSession(engine) as session:
        first = validation.checkpoint(session)
        assert validation.checkpoint(session) == first
    authority["validation"] = result["previous"]
    post("authority-preview", authority | {"validation": None}, 409)
    post("authority-preview", authority | {"reviewer": config["identity"]}, 409)
    configure(candidate=grade["candidate"] | {"release": "different"})
    post("authority-preview", authority, 409)
    configure()
    with monkeypatch.context() as m:
        m.setattr(arm_a, "now_utc", lambda: START + timedelta(days=24))
        assert client.get(BASE + "validation").json()["renewal_due"]
        m.setattr(arm_a, "now_utc", lambda: START + timedelta(days=31))
        assert not client.get(BASE + "validation").json()["eligible"]
        with ValidationSession(engine) as session:
            assert validation.checkpoint(session) != first
    repaired = post("reconcile", authority | {"qualification": "0" * 64})
    ref = post("authority-preview", authority)["digest"]
    assert (
        repaired["changed"]
        and repaired["digest"] == ref
        and not repaired["order_rights"]
    )
    post("authority/" + ref, authority | {"buffer_cents": 120}, 409)
    auth = post("authority/" + ref, authority)
    post("authority/" + ref, authority, 409)
    # Separate study authority can never change the paper contract.
    study = authority | {
        "contract": "study",
        "controls": None,
        "pool": None,
        "venue_leverage": 3,
        "ceiling_bps": 20000,
        "margin": "isolated",
    }
    pre = post("authority-preview", study)
    revision = post("authority/" + pre["digest"], study)
    study.update(previous=revision["digest"], ceiling_bps=15000)
    pre = post("authority-preview", study)
    post("authority/" + pre["digest"], study)
    post("authority-preview", study, 409)
    key = b"feed" * 12

    def propose(ctx, shape, prompt, deadline):
        steps = ctx["experiments"]
        req = dict.fromkeys(worker.lab.NUMBERS, 0) | dict(
            tool="history",
            expression="x-y",
            start=0,
            stop=60,
            hypothesis="Relative returns survive stress.",
            rival="Costs remove the return advantage.",
            finding="Test sensitivity to wider gaps.",
            next="continue",
        )
        if not steps:
            return req
        if len(steps) < 3:
            if len(steps) == 2:
                assert not steps[-1]["result"]["fixed_fractional_bps"]["eligible"]
            return req | dict(
                tool="compare",
                start=0,
                stop=0,
                expression="",
                fixed_bps=3000 if len(steps) == 1 else 2100,
                volatility_bps=2000,
                loss_bps=3000,
                extra_gap_bps=5,
            )
        assert ctx["calls_after_this"] == 0
        return {
            "allocation_bps": 2100,
            "stressed_loss_bps": 3000,
            "budget_basis": "1500 cents covers the squeeze at 2100bp with slack.",
            "exit_plan": "Reduce on fresh quotes, protect through outages.",
            "uncertainty": "Proxy outcomes cannot show a tradable edge.",
            "resolution": "At 2100bp the adverse loss stays below 1500 cents."
            if ctx["cycle"]
            else "Initial assessment of both proposed methods.",
            "method": "fixed_fractional_bps",
            "assumptions": "Adverse funding and full exposure at a gap.",
            "alternatives": "Volatility targeting adds no capacity here.",
            "hedging": "No diversification credit for paired moves.",
            "reward_risk": "Observed payoff may not persist after costs.",
            "rationale": "Keep most capital unallocated during a shock.",
        }

    def challenge(context, shape, prompt):
        return {
            **{k: "resolved" for k in shape["required"] if k.startswith("clear_")},
            "verdict": "accept",
            "objection": "none",
            "challenge": "Small sample and correlated losses could bias the tail.",
            "findings": "Reproduced the conservative outage bound and lot constraints.",
        }

    proposal = worker.propose(
        auth,
        data,
        at,
        key,
        "test",
        propose,
        signers["architect"].sign,
        clock=lambda: at,
        workspace=worker.lab.Workspace(tmp_path / "lab", auth["digest"]),
    )
    trace = proposal["body"]["report"]["investigation"]
    assert trace["reserved_cents"] == 100 and len(trace["steps"]) == 4
    for change in [
        dict(reserved_cents=0),
        dict(steps=trace["steps"][1:]),
        dict(order_rights=True),
    ]:
        altered = deepcopy(proposal["body"])
        altered["report"]["investigation"].update(change)
        post(
            "submit",
            worker.packet(
                "proposal", proposal["parent"], altered, signers["architect"].sign
            ),
            409,
        )
    forged = deepcopy(proposal["body"])
    forged["report"]["investigation"]["steps"][0]["result"]["mean"] = "99"
    fake = worker.packet(
        "proposal", proposal["parent"], forged, signers["architect"].sign
    )
    assert (
        worker.review(
            auth,
            data,
            fake,
            key,
            "review",
            None,
            signers["reviewer"].sign,
            signers["architect"].public_key().verify,
        )["body"]["verdict"]
        == "reject"
    )
    wrong = proposal["body"] | {"model": "another"}
    post(
        "submit",
        worker.packet("proposal", proposal["parent"], wrong, signers["architect"].sign),
        409,
    )
    tampered = deepcopy(proposal)
    tampered["body"]["choice"]["allocation_bps"] += 1
    post("submit", tampered, 409)
    unsafe = deepcopy(proposal["body"])
    unsafe["report"]["cases"]["BTCUSDT:buy"]["sizing"]["permitted"] = "0"
    post(
        "submit",
        worker.packet(
            "proposal", proposal["parent"], unsafe, signers["architect"].sign
        ),
        409,
    )
    post("submit", proposal)
    verify = signers["architect"].public_key().verify

    def review(source, role):
        return worker.review(
            auth, source, proposal, key, "review", challenge, signers[role].sign, verify
        )

    post("submit", review(data, "architect"), 409)
    assert review(data | {"history": []}, "reviewer")["body"]["verdict"] == "reject"
    valid = review(data, "reviewer")
    bad = deepcopy(valid["body"])
    bad["independent"]["tail_bps"] += 1
    post(
        "submit",
        worker.packet("review", valid["parent"], bad, signers["reviewer"].sign),
        409,
    )
    # Exercise independent rejection, cooldown, fresh signed inputs and resubmission.
    rejected = valid["body"] | dict(
        verdict="reject",
        objection="tail",
        findings="Explain remaining short squeeze headroom quantitatively.",
    )
    event = post(
        "submit",
        worker.packet("review", valid["parent"], rejected, signers["reviewer"].sign),
    )
    post("decision/" + event["digest"] + "/approved", None, 409)
    route = BASE + "reconsider/" + ref
    pending = client.get(route).json()
    assert not pending["ready"] and not pending["order_rights"]
    cycle = pending["cycle"]
    assert cycle["objections"][0]["category"] == "tail"
    replay = deepcopy(proposal["body"])
    replay["report"]["investigation"]["cycle"] = cycle

    def stale():
        post(
            "submit",
            worker.packet(
                "proposal", event["digest"], replay, signers["architect"].sign
            ),
            409,
        )

    stale()
    monkeypatch.setattr(arm_a, "now_utc", lambda: START + timedelta(milliseconds=60100))
    at = arm_risk.now()
    assert client.get(route).json()["ready"]
    from app.services.arm_risk_reconsider import tick
    from sqlalchemy.orm import Session

    spool = tmp_path / "jobs"
    with Session(engine) as db:
        assert tick(db, ref, spool) == "proposal"
        assert tick(db, ref, spool) == "proposal"
    assert json.loads(next((spool / ref).glob("proposal-*.job")).read_text()) == cycle
    replay["at"] = at
    stale()
    from bt.institutional.arm_a_competency import signature
    from bt.institutional.arm_a_risk import mac

    def refresh(v):
        if isinstance(v, dict):
            return {k: refresh(value) for k, value in v.items()}
        if isinstance(v, list):
            return [refresh(x) for x in v]
        return v + 60000 if type(v) == int and abs(v - at) < 100000 else v

    for field in ("frame", "capture", "account"):
        data[field] = refresh(data[field])
    cap = data["capture"]
    cap["signature"] = signature(key, "arm-a-public-capture/v1", cap["body"])
    doc = data["frame"]["receipt"]
    doc["result_digest"] = _digest(doc["result"])
    del doc["receipt_digest"]
    doc["receipt_digest"] = _digest(doc)
    data["frame"]["signature"] = mac(key, doc["receipt_digest"])
    proposal = worker.propose(
        auth,
        data,
        at,
        key,
        "test",
        propose,
        signers["architect"].sign,
        clock=lambda: at,
        workspace=worker.lab.Workspace(tmp_path / "lab", event["digest"]),
        cycle=cycle,
    )
    job = next((spool / ref).glob("proposal-*.job"))
    job.with_suffix(".signed").write_text(json.dumps(proposal))
    with Session(engine) as db:
        assert len(tick(db, ref, spool)) == 64
        assert tick(db, ref, spool) == "review"
    post("submit", valid, 409)
    job = next((spool / ref).glob("review-*.job"))
    reply = review(data, "reviewer")
    assert reply["body"]["clearances"] == {event["digest"]: True}
    wrong = reply["body"] | {"clearances": {}}
    post(
        "submit",
        worker.packet("review", reply["parent"], wrong, signers["reviewer"].sign),
        409,
    )
    job.with_suffix(".signed").write_text(json.dumps(reply))
    with Session(engine) as db:
        reviewed = {"digest": tick(db, ref, spool)}
        assert tick(db, ref, spool) == "awaiting founder"
    assert client.get(route).status_code == 409

    def queue():
        response = client.get("/v1/arm-a/pilot/risk-policies")
        assert response.status_code == 200, response.text
        return response.json()["policies"]

    assert {p["state"] for p in queue()} == {
        "awaiting founder",
        "awaiting architect",
        "superseded",
    }
    approval = post("decision/" + reviewed["digest"] + "/approved", None)
    row = next(p for p in queue() if p["state"] == "approved")
    assert (
        row["verified"]
        and len(row["events"]) == 6
        and len(row["events"][1]["cases"]) == 4
    )
    with monkeypatch.context() as patch:
        patch.setenv("ARM_A_ARCHITECT_PUBLIC_FILE", str(tmp_path / "missing"))
        assert "unverified" in {p["state"] for p in queue()}
    post("decision/" + reviewed["digest"] + "/approved", None, 409)
    t["experiment"]["policy"].update(approval["record"]["policy"])


def race(engine, plans, client, monkeypatch, start):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from app.api.routes import arm_risk_certification as cert
    from app.api.routes import arm_risk_pool as pool
    from sqlalchemy.orm import Session

    client.app.include_router(cert.router)
    from app.models.arm_a import Approval
    from app.schemas.arm_a import Mandate

    barrier = Barrier(2)
    monkeypatch.setattr(arm_a, "now_utc", lambda: start)

    def worker(plan):
        with Session(engine) as db:
            m = Mandate.model_validate(db.get(Approval, plan["mandate"]).contract)
            agent = str(m.agent_id)
            e = dict(
                agent_id=agent,
                previous="0" * 64,
                event_id=_digest(agent),
                intent_id=agent,
                quantity="0",
                remaining="1",
                net="0",
                peak="0",
                fill_quantity="0",
                kind="working",
                halt=None,
                mandate=m.digest(),
                expires_ms=pool.now() + 3000,
            )
            barrier.wait(10)
            result = pool.execution(
                db,
                m,
                e,
                {"metrics": {"gross": "14"}, "sizing": {"worst_loss_cents": 70}},
            )
            db.commit()
            return result["pool_denied"], m, e

    with ThreadPoolExecutor(2) as executor:
        results = list(executor.map(worker, plans[:2]))
    assert sorted(x[0] for x in results) == [False, True]
    _, winner, e = next(x for x in results if not x[0])
    ref = winner.terms.experiment.policy.registry
    with Session(engine) as db:
        state = pool.projection(db, ref)
        assert state["gross_cents"] == 1500 and state["loss_cents"] == 1500
        assert len(state["members"]) == 2
        for denied, m, event in results:
            new = event | dict(
                previous=event["event_id"],
                event_id=_digest(event),
                remaining="0",
                kind="veto" if denied else "halt",
                halt=None if denied else "disconnect",
            )
            pool.execution(db, m, new, {})
        db.commit()
        state = pool.projection(db, ref)
        assert state["factor"] == state["gross_cents"] == 0
    path = BASE + "pool/" + ref + "/restore/"
    assert client.post(path + state["digest"]).status_code == 409
    monkeypatch.setattr(arm_a, "now_utc", lambda: start + timedelta(seconds=61))
    assert client.post(path + "a" * 64).status_code == 409
    response = client.post(path + state["digest"])
    assert response.status_code == 200, response.text
    assert client.post(path + state["digest"]).status_code == 409
    with Session(engine) as db:
        monkeypatch.setattr(arm_a, "now_utc", lambda: start + timedelta(days=1))
        assert pool.periodic(db, winner) == {"pool_factor": 10000}
        assert pool.projection(db, ref)["trigger"] == "daily"
        monkeypatch.setattr(arm_a, "now_utc", lambda: start + timedelta(days=30))
        assert pool.periodic(db, winner) == {"pool_factor": 0}
    route = BASE + "certify/" + _digest(plans[2])
    response = client.post(route, json=[])
    assert response.status_code == 200, response.text
    audit = response.json()
    assert (
        audit["status"] == "blocked" and "missing stopped VM1 seal" in audit["blockers"]
    )
    assert not audit["order_rights"] and not audit["promote_control"]
    assert client.post(route, json=[]).json() == audit
    assert (
        client.get("/v1/arm-a/pilot/risk-policies").json()["certifications"][0][
            "digest"
        ]
        == audit["digest"]
    )
