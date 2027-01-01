"""Exercise production issue/grade routes. Only this offline harness reads the VM2 key."""

from copy import deepcopy
from datetime import timedelta

from app.api.routes import arm_a, arm_risk, arm_risk_exam
from app.services.quantitative_receipt import _digest
from sqlalchemy.orm import Session

BASE = "/v1/arm-a/risk/exams"


def qualify(client, monkeypatch, engine, signers):
    import arm_risk_exam as vm1
    import arm_risk_policy as author

    monkeypatch.setenv("ARM_RISK_IDENTITY", "author")
    monkeypatch.setenv("SWARM_CODEX_MODEL", "test")
    monkeypatch.setenv("ARM_A_MODEL_REVISION", "release-1")
    who = author.candidate()
    client.app.include_router(arm_risk_exam.router)

    def post(route, body, code=200):
        r = client.post(BASE + route, json=body)
        assert r.status_code == code, r.text[:140]
        return r.json()

    def issue(previous):
        request = {"candidate": who, "previous": previous}
        doc = post("/issue", request)
        assert set(doc) == {"attempt", "parent", "paper"}
        assert {"salt", "answers", "key"}.isdisjoint(doc["paper"])
        post("/issue", request, 409)
        post("/issue", request | {"previous": doc["attempt"]}, 409)
        return doc

    def simulate(request, role="architect", bad=False):
        with Session(engine) as db:
            oracle = arm_risk.load(db, request["attempt"]).record["answers"]

        def call(context, deadline, shape, prompt, additional):
            assert additional and set(context) == {"cases", "directions"}
            assert all(
                set(c) == {"question", "diagnosis", "remedy"}
                for c in context["cases"].values()
            )
            answers = {
                case + "_" + k: v
                for case, row in oracle.items()
                for k, v in row.items()
                if k != "domain"
            }
            if bad:
                for k in list(answers):
                    if k.endswith("_action"):
                        answers[k] = "abstain"
            assert set(answers) == set(shape["required"])
            return answers

        return vm1.sit(request, who, arm_risk.now, call, signers[role].sign)

    other = post("/selection/issue", dict(candidate=who, previous=None))
    assert other["paper"]["version"] == "arm-risk-021/v1"
    assert not {"salt", "answers"}.intersection(other["paper"])
    invalid = simulate(other, bad=True)
    post("/submit", invalid, 409)
    rejected = post("/selection/submit", invalid)
    assert rejected["status"] == "failed"
    assert post("/selection/submit", invalid) == rejected
    post("/selection/submit", simulate(other), 409)
    first = issue(None)
    packet = simulate(first)
    with monkeypatch.context() as m:
        later = arm_a.now_utc() + timedelta(minutes=20)
        m.setattr(arm_a, "now_utc", lambda: later)
        post("/submit", packet, 409)
    post("/submit", simulate(first, "reviewer"), 409)
    tampered = deepcopy(packet)
    next(iter(tampered["answers"].values()))["value"] += 1
    post("/submit", tampered, 409)
    failed = post("/submit", simulate(first, bad=True))
    assert failed["status"] == "failed" and failed["score"]["critical"]
    post("/submit", packet, 409)
    next_exam = issue(failed["digest"])
    assert not first["paper"]["cases"].keys() & next_exam["paper"]["cases"].keys()
    post("/submit", packet, 409)
    good = simulate(next_exam)
    passed = post("/submit", good)
    assert passed["status"] == "passed" and passed["score"]["points"] == 104
    assert post("/submit", good) == passed
    from app.services import arm_risk_exam as rubric

    with monkeypatch.context() as changed:
        changed.setitem(rubric.RUBRIC, "minimum_percent", 1)
        post("/submit", good, 409)
    assert _digest(next_exam["paper"]) != _digest(first["paper"])
    history = client.get(BASE).json()
    assert len(history) == 2 and history[0]["current"] and not history[1]["current"]
    assert not any(
        "answers" in entry or "paper" in entry or "salt" in entry for entry in history
    )
    return passed
