"""Offline six-slot design. No credentials, provisioning, calls or start actions."""

import argparse, json
from bt.institutional.receipt import digest


def template(catalog, start_ms, max_calls, cost_cents):
    symbols = catalog["bybit_linear_perpetual"]
    if (
        not 10 <= len(symbols) <= 2048
        or len(symbols) != len(set(symbols))
        or start_ms <= 0
        or start_ms % 1000
        or not 3 <= max_calls <= 1000000
        or cost_cents < max_calls
    ):
        raise ValueError("invalid common design")
    config = dict(
        start=start_ms,
        end=start_ms + 30 * 86400000,
        clock="UTC",
        catalog=digest(catalog),
        max_calls=max_calls,
        max_cost_usd_cents=cost_cents,
        source="shared_vps1",
        paced=True,
    )
    rows = []
    for slot, role in enumerate(
        (
            "generalist",
            "generalist",
            "architect",
            "architect",
            "self_managed",
            "hyro_one_step",
        ),
        1,
    ):
        rows.append(
            dict(
                slot=slot,
                cohort=role,
                challenge_bps=5000 if slot in (2, 4) else 0,
                independent_review="single objection" if slot in (2, 4) else None,
                policy="approved policy or signed cash"
                if slot in (3, 4)
                else "own"
                if slot in (5, 6)
                else "founder",
                initial_virtual_usdt=5000 if slot == 6 else 1000,
                account="carry prior ledger if present",
                mandatory_self_criticism=True,
                decision_and_post_trade_journal=True,
                can_abstain=True,
                leverage=1,
            )
        )
    return dict(
        campaign=digest([config, rows]),
        design=config,
        slots=rows,
        order_rights=False,
        status="draft",
        activation=False,
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("catalog")
    for arg in ("start_ms", "max_calls", "cost_cents"):
        p.add_argument(arg, type=int)
    args = p.parse_args()
    with open(args.catalog) as f:
        print(
            json.dumps(
                template(json.load(f), args.start_ms, args.max_calls, args.cost_cents),
                indent=2,
            )
        )
