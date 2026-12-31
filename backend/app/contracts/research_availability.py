"""Outcome-blind, receipt-bound planning visibility; never execution admission."""
from copy import deepcopy
import os
import re
from .scientific_definitions import digest

# Only typed field families are classified. Unknown columns require admission.
FIELD_FAMILIES = {
    "open": "ohlcv", "high": "ohlcv", "low": "ohlcv", "close": "ohlcv",
    "volume": "ohlcv", "quote_volume": "ohlcv", "funding_rate": "funding",
    "open_interest": "open_interest", "mark_price": "mark", "index_price": "index",
    "index_close": "index",
}


def availability_snapshot(datasets, latest, bound, *, source_commit=None):
    panels = []
    for item in datasets:
        for instrument in item.get("instruments", []):
            panels.append(dict(venue=item["venue"], instrument=instrument,
                timeframe=item.get("timeframe"), columns=sorted(item.get("output_columns", [])),
                dataset_type=None, rows=item.get("rows"), first_ts=item.get("first_ts"),
                last_ts=item.get("last_ts"), visibility="content_admitted",
                evidence_digest=item["dataset_digest"]))
    for item in latest.get("availability", []):
        panels.append(dict(venue=item.get("exchange", item.get("venue")),
            instrument=item.get("symbol", item.get("instrument")),
            timeframe=item.get("timeframe"), columns=sorted(item.get("columns", [])),
            dataset_type=item.get("dataset"), rows=item.get("actual_rows"),
            first_ts=item.get("first_ts"), last_ts=item.get("last_ts"),
            fetch_status=item.get("fetch_status"), visibility="manifest_only",
            evidence_digest=latest.get("receipt_digest")))
    result = dict(schema_version="research-data-availability-v1", panels=panels,
        latest_receipt_digest=latest.get("receipt_digest"),
        latest_registered_at=latest.get("registered_at"),
        bound_receipt_digest=bound.get("receipt_digest"),
        catalog_changed=latest.get("receipt_digest") != bound.get("receipt_digest"),
        observed_dataset_types=sorted({p["dataset_type"] for p in panels if p["dataset_type"]}),
        discovery_scope="latest_registered_inventory_and_mandate_admitted_data",
        execution_authority=False, coverage_is_continuity_proof=False,
        unknown_policy="Unknown is not available or impossible; obtain admission evidence.",
        refresh_policy="Rebuild for each new discovery cycle; never mutate frozen cycle context.")
    if source_commit is not None:
        fields = ["ts", "symbol", "open", "high", "low", "close", "volume", "quote_volume"]
        # Only full source revisions commissioned with the native index verifier.
        approved = os.getenv("ALPHA_INDEX_COVERAGE_COMMITS", "").split(",")
        if re.fullmatch("[a-f0-9]{40}", source_commit) and source_commit in approved:
            fields.append("index_close")
        result["coverage_capabilities"] = dict(source_commit=source_commit, fields=fields)
    return {**result, "snapshot_digest": digest(result)}


def assess_request(snapshot, data):
    if snapshot.get("snapshot_digest") != digest({k:v for k,v in snapshot.items() if k != "snapshot_digest"}):
        raise ValueError("Availability snapshot digest mismatch")
    missing, unverified, capacity = [], [], []
    instruments = data.get("instruments") or [data.get("instrument")]
    for symbol in instruments:
        rows = [p for p in snapshot["panels"]
                if p["venue"] == data.get("venue") and p["instrument"] == symbol
                and p["timeframe"] == data.get("timeframe", data.get("source_timeframe"))]
        # A partially completed fetch can still contain a usable historical slice.
        # Positive manifest counts justify investigation, never content admission.
        usable = [p for p in rows if type(p.get("rows")) is int and p["rows"] > 0]
        capabilities = snapshot.get("coverage_capabilities")
        for field in data.get("required_fields", []):
            if capabilities:
                if "__" in field:
                    owner, field = field.split("__", 1)
                    if owner in instruments and owner != symbol:
                        continue
                    if owner != symbol:
                        missing.append(dict(instrument=owner, field=field, reason="unknown_field_owner"))
                        continue
                if field not in capabilities["fields"]:
                    missing.append(dict(instrument=symbol, field=field, reason="no_native_coverage_verifier"))
                    continue
            if any(field in p["columns"] for p in usable):
                continue
            family = FIELD_FAMILIES.get(field)
            if (family and (capabilities or field != "index_close")
                    and not any(family in str(p.get("dataset_type") or "").lower() for p in usable)):
                missing.append(dict(instrument=symbol, field=field, reason="not_demonstrated_in_current_inventory"))
            else:
                unverified.append(dict(instrument=symbol, field=field, reason="content_admission_required"))
        needed = data.get("minimum_history_observations", 0)
        if usable and all(p["rows"] < needed for p in usable):
            capacity.append(dict(instrument=symbol, required=needed,
                                 maximum_visible_rows=max(p["rows"] for p in usable)))
    return dict(schema_version="discovery-data-preflight-v1",
        snapshot_digest=snapshot["snapshot_digest"], request=deepcopy(data),
        unavailable_inputs=missing, unverified_inputs=unverified,
        insufficient_history=capacity,
        status="await_data" if missing or capacity else "requires_content_admission" if unverified else "eligible_for_admission",
        execution_authority=False, scientific_approval=False)
