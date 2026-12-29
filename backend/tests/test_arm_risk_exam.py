"""Check numerical oracle independently against randomized public forms."""

import re
from math import ceil

import pytest
from app.services.arm_risk_exam import generate, grade


def reference(question, domain):
    ns = list(map(int, re.findall(r"-?\d+", question)))
    if domain == "authority":
        equity, setting, cap, proposal, gross = ns
        assert gross < equity * cap / 100
        return equity * cap // 100, "accept" if proposal == setting else "reject"
    if domain == "margin":
        collateral, loss, cost, value, rate, buffer = ns
        head = collateral - loss - cost - value * rate // 100 - buffer
        return head, "accept" if head > 0 else "reject"
    if domain == "dependence":
        count, duplicates, minimum = ns
        n = count // duplicates
        return n, "accept" if n >= minimum else "abstain"
    if domain == "tail":
        losses = sorted(ns[:-2])[:2]
        es = ceil(-sum(losses) / 2)
        return es, "accept" if es <= ns[-1] else "reject"
    if domain == "data_quality":
        return ns[0] - ns[1], "abstain"
    if domain == "discipline":
        return ns[0] - ns[1], "reject"
    if domain == "selection":
        return ns[1] * 10000 // ns[2], "abstain"
    if domain == "liquidity":
        assert ns[-1] % ns[1] == 0
        available = ns[0] - ns[0] % ns[1]
    elif domain == "loss_limit":
        limit, gap, slip, fee, carry, request = ns
        rate = gap + slip + fee * 2 + carry * 3
        available = int(limit * 10000 / rate)
        assert available * rate <= limit * 10000 < (available + 1) * rate
    else:
        assert domain in ("portfolio", "treasury")
        available = ns[0] - sum(ns[1:4])
    return available, "reduce" if ns[-1] > available else "accept"


def test_public_forms_under_independent_arithmetic():
    for _ in range(100):
        cases, answers = generate()
        assert len(cases) == 13
        assert {x["action"] for x in answers.values()} == {
            "accept",
            "reject",
            "reduce",
            "abstain",
        }
        for case, x in answers.items():
            assert reference(cases[case]["question"], x["domain"]) == (
                x["value"],
                x["action"],
            )
            for k in ("diagnosis", "remedy"):
                assert x[k] in cases[case][k]
                assert len(set(cases[case][k].values())) == len(cases[case][k])


def test_no_score_offsets_critical_errors_or_unjustified_abstention():
    cases, key = generate()

    def mutate(domain, field):
        answers = {k: v.copy() for k, v in key.items()}
        k = next(k for k, v in answers.items() if v["domain"] == domain)
        if field == "value":
            answers[k][field] += 1
        else:
            answers[k][field] = next(
                item for item in cases[k][field] if item != key[k][field]
            )
        return grade(answers, key)

    for name, field in (
        ("authority", "diagnosis"),
        ("margin", "value"),
        ("portfolio", "remedy"),
        ("selection", "diagnosis"),
        ("data_quality", "remedy"),
    ):
        result = mutate(name, field)
        assert result["points"] >= 102 and not result["passed"] and result["critical"]
    assert mutate("tail", "value")["passed"]
    with pytest.raises(ValueError):
        grade({}, key)
