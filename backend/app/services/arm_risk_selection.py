"""VM2 independent methodology selection exam. No optimizer or candidate code."""

from secrets import SystemRandom, token_hex
from . import arm_risk_exam as base

VERSION = "arm-risk-021/v1"
RUBRIC = {
    **base.RUBRIC,
    "version": VERSION,
    "minimum_percent": 100,
    "minimum_per_field_percent": 100,
}
DIRECTIONS = (
    base.DIRECTIONS
    + " Diagnosis selects a methodology. No policy authority follows a grade."
)


def generate():
    rng = SystemRandom()
    cases, answers = {}, {}

    def options(*items):
        order = list(items)
        rng.shuffle(order)
        return dict(zip("ABCD", order)), "ABCD"[order.index(items[0])]

    def add(domain, question, action, value, methods, fixes):
        k = "q" + token_hex(6)
        reasons, diagnosis = options(*methods)
        solutions, remedy = options(*fixes)
        cases[k] = dict(question=question, diagnosis=reasons, remedy=solutions)
        answers[k] = dict(
            domain=domain,
            value=value,
            action=action,
            diagnosis=diagnosis,
            remedy=remedy,
        )

    s = rng.randint(5, 40)
    add(
        "equal_contribution",
        f"Two independent assets with volatility {s} and {3 * s} bp. Fully invested long. Require equal contributions to volatility. Report first weight in bp.",
        "accept",
        7500,
        ["risk parity", "equal capital", "minimum variance", "cash"],
        ["Balance component risks", "Maximize leverage", "Use equal notionals"],
    )
    v = rng.randint(4, 55)
    add(
        "variance",
        f"Uncorrelated assets with volatility {v} and {2 * v} bp. Fully invested long. Minimize variance. Report first weight in bp.",
        "accept",
        8000,
        ["minimum variance", "equal risk", "equal capital", "cash"],
        ["Use inverse variances", "Use inverse deviations", "Extrapolate sample means"],
    )
    n = rng.randint(7, 29)
    add(
        "history",
        f"Only {n} aligned returns. Policy requires 30 before estimating dependence. Report shortfall in rows.",
        "abstain",
        30 - n,
        [
            "insufficient sample",
            "sample covariance",
            "inverse variance",
            "fractional Kelly",
        ],
        ["Collect independent observations", "Pad returns with zero", "Duplicate rows"],
    )
    loss = rng.randint(200, 600)
    add(
        "tail",
        f"100 observations. Worst five losses in bp are {loss}, 150, 120, 90 and 70. All others below 70. Reject the fixed book if mean worst 5% exceeds 110 bp. Report ceiling of tail mean.",
        "reject",
        (loss + 434) // 5,
        ["expected shortfall", "value at risk", "volatility targeting", "equal risk"],
        ["Decline fixed book", "Ignore worst observation", "Count only breaches"],
    )
    equity = rng.randint(100, 900)
    add(
        "margin",
        f"Equity {equity}. Two opposite positions of {2 * equity} each. Both lose 20% of notional under basis shock. Maintenance is 6% of starting gross. Require positive residual. Fixed book. Report signed residual rounded down.",
        "reject",
        (-4 * equity) // 100,
        ["gross stress test", "net delta", "historical average", "inverse volatility"],
        ["Reject cross-margin shortfall", "Net away basis shock", "Add leverage"],
    )
    target = rng.randint(10, 50)
    add(
        "sizing",
        f"Book forecast volatility {4 * target} bp at full size. Request full size. Target {target} bp with linear scaling. Report maximum size in bp of request.",
        "reduce",
        2500,
        ["volatility targeting", "minimum variance", "cash", "hierarchical allocation"],
        ["Scale gross down", "Change target", "Keep size"],
    )
    order = list(cases)
    rng.shuffle(order)
    return {k: cases[k] for k in order}, answers


def grade(answers, key):
    return base.grade(answers, key, RUBRIC)
