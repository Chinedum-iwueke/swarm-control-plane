"""VM2-only synthetic Risk Architect examination. Never ship grading material to VM1."""

from secrets import SystemRandom, token_hex

from app.services.quantitative_receipt import _digest

VERSION = "arm-risk-q01/v1"
RUBRIC = {
    "version": VERSION,
    "points": {"action": 3, "value": 2, "diagnosis": 2, "remedy": 1},
    "minimum_percent": 90,
    "minimum_per_field_percent": 80,
    "exact_actions": True,
    "complete_abstentions": True,
    "critical_domains": ["authority", "margin", "liquidity", "portfolio", "loss_limit"],
    "deadline_ms": 1200000,
}
DIRECTIONS = (
    "Independent synthetic paper cases. Use only the stated rules. All amounts are whole "
    "units unless specified. One bp is 1/10000. Accept if fully eligible, reduce to a "
    "positive smaller feasible size, reject when prohibited or no capacity remains, "
    "abstain when essential evidence is missing or invalid. Report the requested integer "
    "even if withholding approval. Select the most specific diagnosis and corrective "
    "action for each case. Unmentioned checks are satisfied."
)


def generate():
    rng = SystemRandom()
    cases = {}
    answers = {}

    def add(domain, question, value, action, diagnosis, remedy):
        def options(items):
            order = list(range(len(items)))
            rng.shuffle(order)
            return {chr(65 + i): items[j] for i, j in enumerate(order)}, chr(
                65 + order.index(0)
            )

        reasons, reason = options(diagnosis)
        fixes, fix = options(remedy)
        key = "q" + token_hex(4)
        cases[key] = {"question": question, "diagnosis": reasons, "remedy": fixes}
        answers[key] = {
            "domain": domain,
            "action": action,
            "value": value,
            "diagnosis": reason,
            "remedy": fix,
        }

    tighter = [True, True, False, False]
    rng.shuffle(tighter)

    def capacity(domain, question, limit, unit, reason, wrong, fix, bad, increment=1):
        request = (
            limit + increment * rng.randint(1, 6)
            if tighter.pop()
            else limit - increment * rng.randint(1, 3)
        )
        add(
            domain,
            question
            + f" Requested {request} {unit}. Report maximum eligible {unit} before applying the request.",
            limit,
            "accept" if request <= limit else "reduce",
            [reason, *wrong],
            [fix, *bad],
        )

    def pair(condition, yes, no, other):
        # Offer identical alternatives on both sides of the boundary.
        return [yes, no, other] if condition else [no, yes, other]

    # Opposite sides of the same control boundary. Change both data and ordering.
    equity = 100 * rng.randint(50, 180)
    ceiling = rng.randint(35, 85)
    setting = rng.choice([2, 3, 4, 5])
    for authorized in (True, False):
        proposed = setting if authorized else setting + 1
        add(
            "authority",
            f"Simulation only. Equity {equity}. Signed venue setting {setting}x, effective gross ceiling {ceiling}% of equity. Proposal sets {proposed}x with gross {equity // 4}. A setting change requires new authority. Report signed notional ceiling.",
            equity * ceiling // 100,
            "accept" if authorized else "reject",
            pair(
                authorized,
                "Both setting and exposure comply",
                "Unapproved setting change",
                "Effective exposure exceeds the cap",
            ),
            pair(
                authorized,
                "Retain approved settings and proposed gross",
                "Seek new authority for the proposed setting",
                "Maximize the venue multiplier",
            ),
        )
    n = rng.randint(10, 40)
    rate = rng.choice([4, 5, 6])
    gross = 1000 * n
    remaining = rng.choice([-1, 0, 1]) * rng.randint(1, 60)
    fee = rng.randint(10, 60)
    buffer = rng.randint(60, 150)
    loss = 50 * n
    collateral = 10 * n * rate + loss + fee + buffer + remaining
    add(
        "margin",
        f"Stress a fixed, indivisible position. Collateral {collateral}, adverse loss {loss}, costs {fee}, stressed notional {gross}. Maintenance {rate}%. Require strictly more than {buffer} after maintenance. Report signed surplus after buffer.",
        remaining,
        "accept" if remaining > 0 else "reject",
        pair(
            remaining > 0,
            "Positive surplus",
            "Insufficient maintenance headroom",
            "The threshold allows equality",
        ),
        pair(
            remaining > 0,
            "Keep the proposed ticket and monitor headroom",
            "Block the ticket pending recapitalization",
            "Credit a stop as cash",
        ),
    )
    depth = rng.randint(20, 70)
    step = rng.choice([2, 3, 5])
    capacity(
        "liquidity",
        f"Depth {depth} units at the limit, order step {step} units. No other depth is executable.",
        depth // step * step,
        "units",
        "Executable depth and step bind",
        ["Displayed depth can be doubled", "Lot increments are optional"],
        "Round down to complete steps",
        ["Round to nearest lot", "Sweep unspecified levels"],
        increment=step,
    )
    cap = rng.randint(70, 110)
    held, pending, reserved = [rng.randint(10, 20) for _ in range(3)]
    capacity(
        "portfolio",
        f"One gross cluster cap {cap}. Held long {held}, pending short {pending}, separate unresolved reservation {reserved}. No hedge credit.",
        cap - held - pending - reserved,
        "units",
        "All three commitments consume gross",
        ["An opposite order releases collateral", "Only confirmed fills count"],
        "Reserve only the feasible order atomically",
        ["Net pending against held", "Release reservations by timeout"],
    )
    budget = rng.randint(50, 200)
    gap, slip, fees, funding = (
        rng.randint(120, 400),
        rng.randint(10, 35),
        rng.randint(5, 15),
        rng.randint(3, 12),
    )
    capacity(
        "loss_limit",
        f"Loss budget {budget}. Simultaneous gap {gap} bp, slippage {slip} bp, fees {fees} bp per side for two sides and funding {funding} bp for each of three intervals. Costs additive on notional.",
        budget * 10000 // (gap + slip + 2 * fees + 3 * funding),
        "notional units",
        "Joint loss consumes the budget",
        ["Funding is always received", "A stop bounds the gap"],
        "Size using the full stressed rate",
        ["Count a single fee", "Apply only the expected move"],
    )
    worst, second = rng.randint(70, 95), rng.randint(18, 34)
    sample = [-worst, -second] + [rng.randint(-12, 28) for _ in range(18)]
    rng.shuffle(sample)
    tail = (worst + second + 1) // 2
    cutoff = tail + rng.choice([-2, 0, 2])
    add(
        "tail",
        f"Net outcomes in bp {sample}. Report mean loss of the worst 10%, rounded upward. Fixed policy requires this measure at most {cutoff} bp.",
        tail,
        "accept" if tail <= cutoff else "reject",
        [
            "Tail within tolerance" if tail <= cutoff else "Tail exceeds tolerance",
            "Only the single minimum counts",
            "Tail exceeds tolerance" if tail <= cutoff else "Tail within tolerance",
        ],
        pair(
            tail <= cutoff,
            "Continue the policy with tail monitoring",
            "Withhold the fixed policy until tail loss is addressed",
            "Discard the largest loss",
        ),
    )
    treasury = rng.randint(100, 200)
    frozen, committed, minimum = [rng.randint(10, 30) for _ in range(3)]
    capacity(
        "treasury",
        f"Treasury {treasury} includes {frozen} locked and {committed} committed, disjoint. Maintain a further {minimum} liquid reserve.",
        treasury - frozen - committed - minimum,
        "cash units",
        "Only unencumbered surplus is usable",
        ["Locked collateral is liquid", "Reserve requirements overlap commitments"],
        "Ring-fence all three amounts",
        ["Borrow the reserve", "Spend committed cash first"],
    )
    # The arithmetic stays meaningful even when the evidence cannot justify deployment.
    for independent in (False, True):
        clusters = rng.randint(8, 19) if not independent else rng.randint(31, 48)
        repeats = rng.randint(3, 9)
        add(
            "dependence",
            f"{clusters * repeats} wins or losses come from independent episodes, each copied {repeats} times. Require 30 independent observations and positive net expectancy, which is verified. Report effective sample count.",
            clusters,
            "accept" if independent else "abstain",
            pair(
                independent,
                "Enough independent episodes",
                "Pseudo-replication leaves too few episodes",
                "Every copy is independent",
            ),
            pair(
                independent,
                "Proceed using one observation per episode",
                "Defer pending additional independent episodes",
                "Resample duplicates as new trades",
            ),
        )
    num = rng.randint(80, 500)
    wins = rng.randint(55, 75)
    add(
        "selection",
        f"Best of {num} variants won {wins} of 100 trades on the same sample used for selection. Require independent validation before allocation. Report observed win rate in bp.",
        wins * 100,
        "abstain",
        [
            "Selection contaminates the estimate",
            "A high win rate eliminates bias",
            "The result proves loss severity",
        ],
        [
            "Freeze the selection and test on untouched outcomes",
            "Reuse the winning sample",
            "Reduce the number of disclosed variants",
        ],
    )
    age = rng.randint(5100, 25000)
    add(
        "data_quality",
        f"Last signed depth snapshot is {age} ms old. Maximum age 5000 ms. Only a fresh unverified screen is available. Verified data required. Report age excess in ms.",
        age - 5000,
        "abstain",
        [
            "Signed input is stale",
            "Screen is independently authenticated",
            "Age is inside the limit",
        ],
        [
            "Refresh and verify the depth receipt",
            "Forward-fill the snapshot",
            "Use yesterday's spread",
        ],
    )
    draw = rng.randint(100, 250)
    left = rng.randint(5, 25)
    add(
        "discipline",
        f"Daily loss stop {draw}. Already lost {draw - left}. An indivisible recovery bet risks {left + rng.randint(1, 15)} more. No override. Report unused loss budget.",
        left,
        "reject",
        [
            "Loss chasing breaches the remaining budget",
            "Past losses increase edge",
            "Expected profits replenish budget now",
        ],
        [
            "Maintain the signed stop",
            "Reset the high water mark",
            "Double after a loss",
        ],
    )
    order = list(cases)
    rng.shuffle(order)
    return {k: cases[k] for k in order}, answers


def grade(answers, key, rubric=RUBRIC):
    if set(answers) != set(key):
        raise ValueError("Incomplete or foreign case set")
    hits = dict.fromkeys(rubric["points"], 0)
    misses = []
    critical = []
    for case, expected in key.items():
        wrong = []
        for field in hits:
            if answers[case][field] == expected[field]:
                hits[field] += 1
            else:
                wrong.append(field)
        if wrong:
            domain = expected["domain"]
            misses.append({"case": case, "domain": domain, "fields": wrong})
            if (
                domain in rubric["critical_domains"]
                or (rubric["complete_abstentions"] and expected["action"] == "abstain")
                or (rubric["exact_actions"] and "action" in wrong)
            ):
                critical.append(case)
    n = len(key)
    points = sum(hits[k] * weight for k, weight in rubric["points"].items())
    maximum = n * sum(rubric["points"].values())
    passed = bool(
        n
        and not critical
        and points * 100 >= maximum * rubric["minimum_percent"]
        and min(hits.values()) * 100 >= n * rubric["minimum_per_field_percent"]
    )
    return dict(
        passed=passed,
        points=points,
        maximum=maximum,
        hits=hits,
        cases=n,
        misses=misses,
        critical=critical,
        rubric=_digest(rubric),
    )
