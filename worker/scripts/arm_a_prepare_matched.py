"""Draft only. Screen one public snapshot through VPS1 and freeze matched paper inputs."""

import argparse
import json
import re
import time
from decimal import Decimal as D
from decimal import InvalidOperation
from pathlib import Path
from uuid import uuid4

from bt.institutional.arm_a import Coverage, millis, positive
from bt.institutional.arm_a_competency import VALID_MS, capture, validate_snapshot
from bt.institutional.arm_a_transport import vps1
from bt.institutional.receipt import digest

ANCHORS = ("BTCUSDT", "ETHUSDT")
VERSION = "arm-a-movers-v1"


def select(rows, tickers):
    seen = set()
    eligible = {}
    for t in tickers:
        s = t["symbol"]
        if s in seen:
            raise ValueError("duplicate ticker")
        seen.add(s)
        r = rows.get("bybit:linear:" + s)
        if not (
            r
            and r["product"] == "linear_usdt_perpetual"
            and r["status"] == "Trading"
            and re.fullmatch("[A-Z0-9]{2,20}USDT", s)
        ):
            continue
        try:
            bid, ask, bq, aq, volume, hi, lo, mark, index, last = [
                positive(t[k])
                for k in (
                    "bid1Price",
                    "ask1Price",
                    "bid1Size",
                    "ask1Size",
                    "turnover24h",
                    "highPrice24h",
                    "lowPrice24h",
                    "markPrice",
                    "indexPrice",
                    "lastPrice",
                )
            ]
            move = D(t["price24hPcnt"]) * 100
            if not move.is_finite() or not lo <= last <= hi or bid >= ask:
                continue
            spread = 20000 * (ask - bid) / (bid + ask)
            depth = min(bid * bq, ask * aq)
            swing = 100 * (hi - lo) / lo
            if (
                volume < 5_000_000
                or spread > 15
                or depth < 5
                or any(abs(x - mark) * 100 > mark for x in [bid, ask, index, last])
            ):
                continue
            if s not in ANCHORS and (abs(move) < 5 or swing < 10):
                continue
            eligible[s] = dict(
                symbol=s,
                move_pct=str(move),
                range_pct=str(swing),
                turnover_usdt=str(volume),
                spread_bps=str(spread),
                touch_usdt=str(depth),
                ask=str(ask),
                revision=r["revision"],
            )
        except (ValueError, InvalidOperation, KeyError, TypeError):
            continue
    picks = [eligible[s] | {"group": "anchor"} for s in ANCHORS if s in eligible]
    if len(picks) != 2:
        raise ValueError("anchor unavailable")
    for sign, group in [(1, "gainer"), (-1, "loser")]:
        pool = [
            v
            for k, v in eligible.items()
            if k not in ANCHORS and sign * D(v["move_pct"]) > 0
        ]
        pool.sort(
            key=lambda v: (
                -sign * D(v["move_pct"]),
                -D(v["turnover_usdt"]),
                v["symbol"],
            )
        )
        if len(pool) < 3:
            raise ValueError("insufficient " + group + " coverage")
        picks.extend(v | {"group": group} for v in pool[:3])
    return picks


def environment(snapshot, picks, *, managed_cap=75):
    members = {}
    for p in picks:
        s = p["symbol"]
        raw = snapshot["body"]["rows"][s]
        (listing,) = raw["instruments-info"][1]["result"]["list"]
        if digest(listing) != p["revision"]:
            raise ValueError("listing changed during screen: " + s)
        lot = listing["lotSizeFilter"]
        minimum = max(
            positive(lot["minOrderQty"]) * D(p["ask"]),
            positive(lot["minNotionalValue"]),
        )
        if managed_cap is not None and minimum > managed_cap:
            raise ValueError("minimum exceeds managed cap: " + s)
        floor = "0"
        tiers = []
        for t in raw["risk-limit"][1]["result"]["list"]:
            tiers.append(
                dict(
                    tier=t["id"],
                    notional_floor=floor,
                    notional_cap=t["riskLimitValue"],
                    maximum_leverage=t["maxLeverage"],
                    maintenance_margin_rate=t["maintenanceMargin"],
                    maintenance_amount=t["mmDeduction"] or "0",
                )
            )
            floor = t["riskLimitValue"]
        now = snapshot["body"]["started"]
        members[s] = dict(
            listing=listing,
            version=VERSION,
            mode="paper",
            account="cross_one_way",
            venue="bybit",
            tiers=tiers,
            fee_rate="0.00055",
            funding_cap=str(
                max(
                    abs(D(listing[k])) for k in ["lowerFundingRate", "upperFundingRate"]
                )
            ),
            funding_interval_hours=str(D(listing["fundingInterval"]) / 60),
            observed_ms=now,
            expires_ms=now + VALID_MS,
        )
    return {"members": members}


def draft(symbols):
    agents = []
    for slot, cohort, critic, parent in [
        (1, "generalist", False, None),
        (2, "generalist", True, 1),
        (3, "architect", False, None),
        (4, "architect", True, 3),
        (5, "self_managed", False, 3),
    ]:
        agents.append(
            dict(
                slot=slot,
                portfolio=str(uuid4()),
                cohort=cohort,
                parent_slot=parent,
                challenged_peer_slot=4 if slot == 5 else None,
                challenge=dict(sample_bps=5000, timeout_ms=25000, extra_cost_cents=100)
                if critic
                else None,
                factor="self_managed"
                if slot == 5
                else "challenge"
                if critic
                else "baseline",
            )
        )
    return dict(
        state="draft",
        order_rights=False,
        agents=agents,
        common=dict(
            objective="Seek positive net virtual returns after trading costs. Preserve flexibility to hold cash and abstain.",
            bybit_linear_perpetual=symbols,
            model_version="gpt-6.3-astra",
            subscription_only=True,
            virtual_usdt_cents=100000,
            leverage=1,
            max_orders=1,
            fee_ppm=550,
            impact_bps=1,
            latency_ms=250,
            max_quote_age_ms=5000,
            reasoning_seconds=90,
            execution_ms=5000,
            max_drift_bps=10,
            horizon_seconds=900,
            flat_scan_seconds=180,
            review_seconds=15,
        ),
        managed_outer=dict(
            max_exposure_usdt_cents=7500,
            loss_cents=900,
            daily_drawdown_usdt_cents=1000,
            total_drawdown_usdt_cents=1000,
            max_hold_seconds=900,
        ),
        self_managed="One endowment, no reset. Own allocation and risk decisions within paper and venue boundaries.",
        commissioning=dict(
            duration_seconds=10800,
            max_calls_per_slot=180,
            max_cost_usd_cents_per_slot=9000,
        ),
        formal_comparison=dict(
            duration_days=30,
            start="unassigned UTC hour",
            budget="unapproved",
            rotate_within_window=False,
        ),
    )


def liquid_union(board, ticks, prior=()):
    # Preserve the unfiltered public rankings. Backfill only the draft union.
    result = []
    for listing in board["eligible"]:
        symbol = listing.split(":")[-1]
        if all(
            symbol in sample
            and D(sample[symbol][side + "1Price"] or "0")
            * D(sample[symbol][side + "1Size"] or "0")
            >= 75
            for sample in (*prior, ticks)
            for side in ("bid", "ask")
        ):
            result.append(listing)
            if len(result) == 100:
                return result
    raise ValueError("insufficient two-sided depth for matched draft")


def expanded(rows, page, stamp, expanded_stress=False, prior=()):
    from bt.institutional.arm_a_discovery import rank

    ticks = {t["symbol"]: t for t in page["list"]}
    if len(ticks) != len(page["list"]):
        raise ValueError("duplicate ticker")
    board = rank(rows, ticks, stamp)
    if len(board["monitored"]) != 100:
        raise ValueError("incomplete discovery")
    picks = []
    union = liquid_union(board, ticks, prior) if expanded_stress else board["monitored"]
    for k in union:
        s = rows[k]["symbol"]
        t = ticks[s]
        bid, ask = positive(t["bid1Price"]), positive(t["ask1Price"])
        picks.append(
            dict(
                symbol=s,
                ask=str(ask),
                revision=rows[k]["revision"],
                groups=[name for name, group in board["groups"].items() if k in group],
                move_pct=str(100 * D(t["price24hPcnt"])),
                spread_bps=str(20000 * (ask - bid) / (ask + bid)),
            )
        )
    return picks, board


def expanded_limits(plan):
    if (
        len(set(plan["common"]["bybit_linear_perpetual"])) != 100
        or plan["order_rights"]
    ):
        raise ValueError("Expected a 100-contract draft")
    plan["managed_outer"].update(
        loss_cents=3200,
        daily_drawdown_usdt_cents=4000,
        total_drawdown_usdt_cents=4000,
        buffer_cents=10000,
    )


def prepare(out, key, dynamic=False, expanded_stress=False, persistent_depth=False):
    out.mkdir(mode=0o700, parents=True, exist_ok=False)
    with vps1() as feed:
        c = Coverage()
        c.inventory(feed, "linear")
        if c.health["linear"] != "ok":
            raise ValueError("incomplete instrument inventory")
        samples = []
        prior = []
        if persistent_depth:
            for _ in range(4):
                sample, observed = c._get(feed, "tickers", {"category": "linear"})
                index = {r["symbol"]: r for r in sample["list"]}
                if sample.get("nextPageCursor") or len(index) != len(sample["list"]):
                    raise ValueError("invalid depth sample")
                samples.append([observed, sample])
                prior.append(index)
                time.sleep(5)
        page, stamp = c._get(feed, "tickers", {"category": "linear"})
        if page.get("nextPageCursor"):
            raise ValueError("incomplete tickers")
        if dynamic:
            picks, board = expanded(c.rows, page, stamp, persistent_depth, prior)
        else:
            picks = select(c.rows, page["list"])
        symbols = [p["symbol"] for p in picks]
        snapshot = capture(feed, symbols, millis, key)
    env = environment(snapshot, picks)
    plan = draft(symbols) | dict(
        screen_ms=stamp,
        selection=picks,
        environment=digest(env),
        version=VERSION,
        inventory_count=len(c.rows),
        tickers_count=len(page["list"]),
    )
    if dynamic:
        plan["discovery"] = board
        plan["version"] = "arm-a-discovery-v1"
    if expanded_stress:
        expanded_limits(plan)
        plan["selection_rule"] = "ranked union, independent instrument gates"
    if persistent_depth:
        plan["depth_samples"] = digest(samples)
        (out / "depth.json").write_text(json.dumps(samples))
        plan["selection_rule"] = (
            "first 100 ranked with at least 75 USDT displayed each side across five screens"
        )
    proof = validate_snapshot(snapshot, env, symbols, digest(plan), millis, key)
    for name, data in dict(
        plan=plan,
        inventory=c.rows,
        tickers=page,
        capture=snapshot,
        environment=env,
        screen_check=proof,
    ).items():
        (out / (name + ".json")).write_text(json.dumps(data, sort_keys=True, indent=2))
    print(stamp, digest(plan), flush=True)
    for p in picks:
        print(p["symbol"], p["move_pct"], round(D(p["spread_bps"]), 2))


def catalog(feed, key):
    """Draft the signed upper bound. Discovery, current leases and order gates narrow it."""
    from bt.institutional.arm_a_surveillance import universe
    from bt.institutional.arm_a_qualification import validate_environment

    c = Coverage()
    c.inventory(feed, "linear")
    if c.health["linear"] != "ok":
        raise ValueError("incomplete instrument inventory")
    names = {c.rows[k]["symbol"]: rev for k, rev in universe(c).items()}
    excluded = {
        s: "unsupported_identifier"
        for s in names
        if not re.fullmatch("[A-Z0-9]{2,20}USDT", s)
    }
    selected = sorted(names.keys() - excluded.keys())
    snapshot = capture(feed, selected, millis, key)
    members = {}
    for s in selected:
        try:
            item = environment(
                snapshot, [dict(symbol=s, revision=names[s], ask="1")], managed_cap=None
            )["members"][s]
            validate_environment(item)
        except (ValueError, KeyError, TypeError, IndexError, ArithmeticError):
            excluded[s] = "unsupported_or_changed_specification"
            continue
        members[s] = item
    if len(members) < 10:
        raise ValueError("insufficient catalog")
    env = {"members": members}
    plan = {
        "mode": "paper_catalog_only",
        "order_rights": False,
        "bybit_linear_perpetual": sorted(members),
        "excluded": excluded,
        "environment": digest(env),
        "ranking": "live",
        "version": VERSION,
    }
    check = validate_snapshot(snapshot, env, sorted(members), digest(plan), millis, key)
    return dict(plan=plan, capture=snapshot, environment=env, screen_check=check)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--key-file", type=Path, required=True)
    parser.add_argument("--dynamic", action="store_true")
    parser.add_argument("--expanded-stress", action="store_true")
    parser.add_argument("--persistent-depth", action="store_true")
    parser.add_argument("--catalog", action="store_true")
    args = parser.parse_args()
    if args.catalog:
        if args.dynamic or args.expanded_stress or args.persistent_depth:
            parser.error("Use catalog independently of historical basket options")
        args.output.mkdir(mode=0o700, parents=True, exist_ok=False)
        with vps1() as feed:
            data = catalog(feed, args.key_file.read_bytes().strip())
        for name, record in data.items():
            (args.output / (name + ".json")).write_text(
                json.dumps(record, sort_keys=True)
            )
        print(
            "Draft only",
            len(data["plan"]["bybit_linear_perpetual"]),
            digest(data["plan"]),
        )
        raise SystemExit(0)
    if args.persistent_depth and not args.dynamic:
        parser.error("persistent depth requires dynamic discovery")
    prepare(
        args.output,
        args.key_file.read_bytes().strip(),
        args.dynamic,
        args.expanded_stress,
        args.persistent_depth,
    )
