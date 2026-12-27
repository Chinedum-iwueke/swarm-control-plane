"""Second development cohort. Freeze before reading any retrieved passages."""

CASES = {
    "literature_linked": (
        "How can limited investor attention delay price adjustment to Friday earnings announcements?",
        "Why might news about company profits just before the weekend take longer to enter stock prices?",
        "Can strategic timing of bad news by managers explain the Friday earnings announcement effect?",
        "What was the realized Friday earnings announcement effect in March 2099?",
    ),
    "external": (
        "How does index inclusion create temporary price pressure from passive fund rebalancing?",
        "Why might a stock rise briefly when it joins a benchmark tracked by funds?",
        "Can permanent improvements in liquidity explain price increases after index additions?",
        "What was the measured return on index additions during April 2099?",
    ),
    "statistical": (
        "How can overlapping return observations distort statistical inference in long horizon predictive regressions?",
        "Why are tests of forecasts unreliable when consecutive outcomes share months of price moves?",
        "How can persistence of a predictor bias return regression coefficients even without overlapping observations?",
        "What was the observed regression bias for monthly stock returns in May 2099?",
    ),
    "market_microstructure": (
        "Why does adverse selection widen bid ask spreads around information arrivals?",
        "Why would a market maker quote worse prices when counterparties might know more?",
        "How can minimum tick size create wide quoted spreads even without informed trading?",
        "What was the realized average quoted spread on Bybit in June 2099?",
    ),
    "structural_relative_value": (
        "How do short sale constraints sustain price differences between dual listed shares?",
        "Why might shares with identical cash flows keep different prices if borrowing stock is difficult?",
        "Can differences in dividend taxation explain price gaps between twin shares?",
        "What was the observed dual listed share premium in July 2099?",
    ),
    "regime_portfolio": (
        "How can volatility targeting amplify selling after market shocks?",
        "Why might portfolios with fixed risk budgets sell assets together after a sudden jump in risk?",
        "Can margin calls cause forced deleveraging without explicit volatility targeting?",
        "What was the realized turnover of volatility targeting funds in August 2099?",
    ),
}


def prompts():
    return {
        f"Q{i:02}": q
        for i, q in enumerate((q for group in CASES.values() for q in group[:3]), 1)
    }


def validate(plans):
    import re

    if set(plans) != set(prompts()):
        raise ValueError("missing or extra rewrite")
    for key, question in prompts().items():
        plan = plans[key]
        query = plan["query"]
        if (
            not re.fullmatch(r"[a-zA-Z][a-zA-Z -]{5,159}", query)
            or not 3 <= len(query.split()) <= 12
            or not set(question.lower().split()).intersection(query.lower().split())
            - {
                "how",
                "why",
                "can",
                "the",
                "and",
                "are",
                "with",
                "might",
                "does",
                "when",
                "after",
            }
            or not plan["intent"].strip()
        ):
            raise ValueError(f"invalid plan {key}")
    return {q: plans[k] for k, q in prompts().items()}


def generate(root, *, replay_only=False):
    import json

    from benchmarks import discovery_compare as judge

    if not replay_only:
        root.mkdir(mode=0o700, exist_ok=True)
    judge.MODEL = "gpt-6.3-astra"
    item = judge.schema(query={"type": "string"}, intent={"type": "string"})
    plans = {}
    for offset in range(3):
        batch = dict(list(prompts().items())[offset::3])
        plans.update(
            judge.infer(
                root / f"rewrites-{offset}.json",
                "No tools. Independently rewrite each search question for a scientific literature index. "
                "Preserve its causal direction, qualifications and competing explanation. Do not answer. "
                "Use technical synonyms, 3 to 12 search words, ASCII letters and spaces only. "
                "Retain at least one verbatim substantive term from each question. In intent give a short "
                "description of the requested evidence, not reasoning.\n"
                + json.dumps(batch),
                judge.schema(**dict.fromkeys(batch, item)),
                replay_only=replay_only,
            )
        )
    validate(plans)
    return plans


if __name__ == "__main__":
    import argparse
    from pathlib import Path

    parser = argparse.ArgumentParser()
    parser.add_argument("directory", type=Path)
    parser.add_argument(
        "--generate", action="store_true", help="Allow external rewrite calls"
    )
    args = parser.parse_args()
    print(len(generate(args.directory, replay_only=not args.generate)))
