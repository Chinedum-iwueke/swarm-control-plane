"""Translate only supported, explicitly nominated development screens into questions."""

import re
from datetime import timedelta

from sqlalchemy import select

from app.contracts.scientific_definitions import digest as document_digest
from app.models.quantitative_receipt import QuantitativeProducerReceipt as Receipt
from app.services.quantitative_receipt import (
    QuantitativeReceiptConflict,
    _validate_disc010,
)


def recent_screens(db, now):
    # Bound the expensive JSON hydration, including on installations without a time index.
    ids = (
        select(Receipt.id)
        .where(
            Receipt.milestone == "DISC-010",
            Receipt.registered_at.between(now - timedelta(days=7), now),
        )
        .order_by(Receipt.registered_at.desc(), Receipt.id)
        .limit(120)
    )
    return (
        db.execute(
            select(Receipt)
            .where(Receipt.id.in_(ids))
            .order_by(Receipt.registered_at.desc(), Receipt.id)
        )
        .scalars()
        .all()
    )


def screen_design(spec, frame, trial_digest):
    """Prospective explanations only. Never reinterpret the registered observation."""
    source, target = spec["predictor_instrument"], spec["target_instrument"]
    same = spec["relation"] == "same_direction"
    mechanism = (
        f"Information visible first in {source} may reach {target} with a delay."
        if same
        else f"Temporary cross-market pressure accompanying the {source} shock may unwind in {target}."
    )
    return {
        "trial_digest": trial_digest,
        "mechanism": mechanism,
        "rival": "A shared market shock, stale target price or target autocorrelation could mimic the relation.",
        "discriminator": (
            f"Compare signed forward {target} returns after {source} shocks with matched non-shocks "
            f"on synchronized completed {frame} bars. Match lagged target returns, volatility and clock time; "
            "exclude stale bars, control for a common factor excluding both assets and check reversed leadership."
        ),
        "limitation": "Proposed explanation, not measured causality. Verify factor coverage, frozen threshold, "
        "overlap and family-wide selection bias before testing. No sealed data.",
        "execution_authority": False,
    }


def screen_questions(records, prior_digests, digest):
    for record in records:
        try:
            _validate_disc010(record.receipt)
        except (QuantitativeReceiptConflict, TypeError, AttributeError):
            continue
        result = record.receipt["result"]
        frame = result.get("research_timeframe")
        if not isinstance(frame, str) or not re.fullmatch(r"[1-9]\d*[mhd]", frame):
            continue
        for trial in result.get("trials", []):
            key = trial.get("trial_digest")
            if trial["question_candidate"] is not True:
                continue
            spec = trial.get("trial_contract") or {}
            direction = {
                "same_direction": "a move in the same direction",
                "opposite_direction": "a move in the opposite direction",
            }.get(spec.get("relation"))
            a, b = spec.get("predictor_instrument"), spec.get("target_instrument")
            bars, horizon = spec.get("lookback_bars"), spec.get("target_horizon_bars")
            tail = spec.get("tail_quantile")
            if (
                not direction
                or a == b
                or spec.get("predictor") != "log_return"
                or spec.get("parameters")
                or not all(
                    isinstance(x, str) and re.fullmatch("[A-Z0-9_-]{2,40}", x)
                    for x in (a, b)
                )
                or not all(type(x) is int and x > 0 for x in (bars, horizon))
                or type(tail) not in (float, int)
                or not 0 < tail < 1
            ):
                continue
            unit = "bar" if horizon == 1 else "bars"
            question = (
                f"After a {bars}-bar {a} log-return shock ({frame}, quantile {tail}), "
                f"does {b} show {direction} over the next {horizon} {unit} "
                "after controlling for common exposure and stale prices?"
            )
            if digest(question) in prior_digests:
                continue
            design = screen_design(spec, frame, key)
            yield (
                {
                    "question": question,
                    "question_key": f"screen-{key[:16]}",
                    "source": "pre_oos_screen",
                    "tags": [a, b, frame, spec["relation"]],
                    "rationale": "Screen nomination only. "
                    + design["mechanism"]
                    + " "
                    + design["rival"],
                },
                {
                    "schema_version": "daily-research-selection-v1.0.0",
                    "mode": "pre_oos_screen",
                    "design": design,
                    "design_digest": document_digest(design),
                    "receipt_id": str(record.id),
                    "receipt_digest": record.receipt_digest,
                    "trial_digest": key,
                    "source_commit": record.source_commit,
                    "dataset_digest": record.dataset_digest,
                    "final_oos_opened": False,
                    "execution_authority": False,
                    "requires_independent_validation": True,
                },
            )
