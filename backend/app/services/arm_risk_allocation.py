"""Independent VM2 checks of research-only VM1 sizing receipts. No policy path."""

from math import isclose, isfinite
from app.services.quantitative_receipt import _digest

METHODS = set(
    "cash equal fixed_fractional inverse_volatility volatility_target minimum_variance risk_parity hierarchical_risk_parity maximum_diversification expected_shortfall fractional_kelly robust mean_variance".split()
)


def validate(doc, now):
    data = doc["inputs"]
    report = doc["report"]
    decision = doc["choice"]

    def check(ok):
        if not ok:
            raise ValueError("invalid study")

    check(
        report["version"] == "arm-risk-allocation/v1"
        and report["authority"] is False
        and report["case"] == _digest(data)
    )
    methods = report["methods"]
    legs = data["legs"]
    rows = data["rows"]
    check(
        2 <= len(legs) <= 24
        and len({l["symbol"] for l in legs}) == len(legs)
        and 2 <= len(rows) <= 4096
    )
    check(
        set(methods) == METHODS
        and decision["selected"] in METHODS
        and decision["alternative"] in METHODS
        and decision["selected"] != decision["alternative"]
    )
    check(methods[decision["selected"]].get("feasible") is True)
    check(
        0 < data["cutoff_ms"] <= now
        and 0
        <= data["cutoff_ms"] - rows[-1]["end_ms"]
        <= (interval := data["interval_ms"])
        and interval > 0
    )
    for i, row in enumerate(rows):
        check(
            len(row["bp"]) == len(legs)
            and 0 < row["end_ms"] <= row["available_ms"] <= data["cutoff_ms"]
            and (i == 0 or row["end_ms"] - rows[i - 1]["end_ms"] == interval)
        )
    check(data["equity_cents"] > 0)
    for name, item in methods.items():
        if "unavailable" in item:
            check(name != "cash" and set(item) == {"unavailable"})
            continue
        lots = item["lots"]
        check(len(lots) == len(legs) and all(type(k) is int for k in lots))
        if name == "cash":
            check(not any(lots) and item["feasible"] is True)
        else:
            check(len(rows) >= max(30, len(legs) * 3))
        weights = [
            k * l["lot_cents"] / data["equity_cents"] for k, l in zip(lots, legs)
        ]

        def total(key):
            return sum(abs(w) * leg[key] for w, leg in zip(weights, legs))

        fees = total("roundtrip_bp")
        stress = fees + total("gap_bp")
        check(isclose(stress, item["stress_bp"], abs_tol=1e-8))
        if item["feasible"]:
            check(
                stress <= data["loss_bp"] + 1e-8
                and stress + total("maintenance_bp") < 10000
                and fees + total("initial_bp") <= 10000 + 1e-8
                and sum(map(abs, weights)) * 10000 <= data["gross_bp"] + 1e-8
            )
            for k, l in zip(lots, legs):
                check(
                    l["side"] in (-1, 1)
                    and l["lot_cents"] > 0
                    and 0 < l["maintenance_bp"] < l["initial_bp"] <= 10000
                    and l["gap_bp"] > 0
                    and l["roundtrip_bp"] >= 0
                )
                check(k == 0 or 0 < l["min_lots"] <= k * l["side"] <= l["max_lots"])
        if name != "cash" or "after" in item:
            risk = item["after"]
            check(
                isfinite(risk["vol_bp"])
                and isclose(sum(risk["component_bp"]), risk["vol_bp"], abs_tol=1e-6)
            )
            check(isclose(item["cost_bp"], fees, abs_tol=1e-8))
            mean = (
                sum(sum(w * v for w, v in zip(weights, row["bp"])) for row in rows)
                / len(rows)
                - fees
            )
            check(isclose(item["mean_net_bp"], mean, abs_tol=1e-7))
            check(isclose(item["mean_double_cost_bp"], mean - fees, abs_tol=1e-7))
