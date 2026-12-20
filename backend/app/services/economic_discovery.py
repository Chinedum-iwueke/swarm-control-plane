"""Outcome-blind economic research leads. Inventory is not data admission."""

import re
from collections import defaultdict
from datetime import UTC, datetime, timedelta

from app.contracts.scientific_definitions import digest

MICRO = "market_microstructure"
VALUE = "structural_relative_value"
RISK = "regime_portfolio"
PROGRAMS = (MICRO, VALUE, RISK)
YEAR = timedelta(days=365)


def _instant(value):
    stamp = datetime.fromisoformat(value)
    if stamp.tzinfo is None:
        raise ValueError("timezone required")
    return stamp.astimezone(UTC)


def _panels(catalog, window):
    groups = defaultdict(dict)
    for row in catalog.get("availability", []):
        kind = row.get("dataset")
        if (
            row.get("fetch_status") != "success"
            or row.get("timeframe") != "1m"
            or kind not in {"ohlcv", "mark", "index"}
            or row.get("market") != "perp"
            or row.get("exchange") not in {"binance", "bybit"}
            or not re.fullmatch("[A-Z0-9_-]{2,50}", str(row.get("symbol") or ""))
            or type(row.get("actual_rows")) is not int
            or row["actual_rows"] < 525600
        ):
            continue
        try:
            left = _instant(row["first_ts"])
            right = _instant(row["last_ts"]) + timedelta(minutes=1)
            if window:
                left = max(left, _instant(window["start"]))
                right = min(right, _instant(window["end"]))
        except (KeyError, ValueError, TypeError):
            continue
        if right - left >= YEAR:
            groups[row["exchange"], row["symbol"]][kind] = (left, right)
    return groups


def economic_slate(catalog, *, maximum_assets, window=None, recent=(), ordinal=0):
    """One reproducible lead per supported mechanism, or an explicit visibility gap."""
    reference = catalog.get("receipt_digest")
    groups = (
        _panels(catalog, window)
        if re.fullmatch("[a-f0-9]{64}", reference or "")
        else {}
    )
    order = sorted(
        groups, key=lambda k: (k[1] in recent, digest([reference, ordinal, *k]))
    )
    leads = []
    gaps = {
        MICRO: "Need one year of one-minute OHLCV; direct order flow requires trades or book data.",
        VALUE: "Need overlapping one-year mark, index and trade panels for the same perpetual.",
        RISK: "Need authority for multiple assets and overlapping one-year OHLCV on one venue.",
    }

    def offer(program, keys, fields, question, mechanism, rival, test, limitation):
        spans = [groups[key][field] for key in keys for field in fields]
        start, end = max(s[0] for s in spans), min(s[1] for s in spans)
        if end - start < YEAR:
            return
        item = dict(
            program=program,
            venue=keys[0][0],
            instruments=[k[1] for k in keys],
            datasets=fields,
            timeframe="1m",
            visible_start=start.isoformat(),
            visible_end_exclusive=end.isoformat(),
            catalog_digest=reference,
            catalog_registered_at=catalog.get("registered_at"),
            question=question,
            mechanism=mechanism,
            rival=rival,
            discriminator=test,
            limitation=limitation,
            requires_content_admission=True,
            execution_authority=False,
        )
        leads.append({**item, "lead_digest": digest(item)})
        del gaps[program]

    for key in order:
        venue, symbol = key
        if "ohlcv" not in groups[key] or maximum_assets < 1:
            continue
        if MICRO in gaps:
            offer(
                MICRO,
                [key],
                ["ohlcv"],
                f"On {venue} {symbol}, does unusually high completed 5-minute volume with little price movement predict a reversal of the preceding move over the next 30 minutes?",
                "Temporary liquidity absorption could exhaust directional pressure.",
                "Stale prices or low volatility mimic absorption.",
                "Match prior return, volatility and clock time; contrast normal volume and exclude inactive bars.",
                "Bar proxy only. No inference about signed orders, book depth or forced trades.",
            )
        if VALUE in gaps and {"mark", "index"} <= groups[key].keys():
            offer(
                VALUE,
                [key],
                ["ohlcv", "mark", "index"],
                f"On {venue} {symbol}, does an extreme completed 15-minute mark-to-index premium predict convergence in traded price relative to the index over the next hour?",
                "Constrained arbitrage may delay correction of hedging pressure.",
                "Mark smoothing may create mechanical mean reversion without tradable convergence.",
                "Compare subsequent trade/index and mark/index changes with lagged synchronized inputs.",
                "Require positive index values and availability timestamps. Mark and index are not fills.",
            )
        if RISK in gaps and maximum_assets >= 2:
            peers = [key]
            left, right = groups[key]["ohlcv"]
            for other in order:
                if other == key or other[0] != venue or "ohlcv" not in groups[other]:
                    continue
                a, b = groups[other]["ohlcv"]
                if min(b, right) - max(a, left) >= YEAR:
                    peers.append(other)
                    left, right = max(a, left), min(b, right)
                if len(peers) >= min(maximum_assets, 4):
                    break
            if len(peers) > 1:
                basket = ", ".join(k[1] for k in peers)
                offer(
                    RISK,
                    peers,
                    ["ohlcv"],
                    f"On {venue}, does elevated trailing 24-hour return correlation across {basket} predict greater next-hour equal-weight downside risk than a volatility-only forecast?",
                    "Correlated shocks may remove diversification when risk rises.",
                    "One volatile constituent or a common volatility shock may explain the increase.",
                    "Compare walk-forward losses with a constant-correlation baseline and individual risk forecasts.",
                    "Freeze membership and lag regime thresholds; check synchronized coverage and selection bias.",
                )
        if not gaps:
            break
    return dict(
        version="economic-discovery-v1",
        leads=leads,
        data_gaps=gaps,
        coverage_verified=False,
        execution_authority=False,
    )


def daily_economic_proposal(slate, history, prior, digest_question):
    # Cycle through supported mechanisms before repeating one with different assets.
    last_used = {}
    for _, _, record in history:
        selected = (record or {}).get("selection", {})
        if selected.get("mode") == "economic_discovery":
            key = selected["lead"]["program"]
            last_used[key] = max(last_used.get(key, ""), selected["selected_on"])
    for lead in sorted(
        slate["leads"], key=lambda item: last_used.get(item["program"], "")
    ):
        if digest_question(lead["question"]) in prior:
            continue
        return (
            dict(
                question=lead["question"],
                question_key="econ-" + lead["lead_digest"][:16],
                rationale=lead["mechanism"],
                source="economic_discovery",
                tags=[lead["program"], *lead["instruments"]],
            ),
            dict(
                schema_version="daily-research-selection-v1.0.0",
                mode="economic_discovery",
                lead=lead,
                data_gaps=slate["data_gaps"],
                execution_authority=False,
                requires_independent_validation=True,
            ),
        )
    return None
