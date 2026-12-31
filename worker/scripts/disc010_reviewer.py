"""Independent rule replay, not a new price-data run or causal review."""

import hashlib
import json
import math
import os
import re
import time
import urllib.request
from datetime import datetime
from pathlib import Path

ROLE = "disc010-observation-reviewer"
SLUG = "vm1-" + ROLE
ROOT = "/v1/agent/research/statistical-observations"


def sha(data):
    return hashlib.sha256(data).hexdigest()


def digest(obj):
    return sha(json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False).encode())


def verify(files, trial, expires):
    """Compute a verdict without calling the original investigator's classifier."""
    state, report, spec, receipt, catalog = [
        json.loads(files[k]) for k in ("checkpoint", "assessment", "spec", "receipt", "catalog")]
    binding = state["binding"]
    parent = receipt.pop("receipt_digest")
    if not (state["status"] == "stopped" and report["status"] == "assessed"
            and state["execution_authority"] is state["promotion_authority"] is False
            and receipt["milestone"] == "DISC-010"
            and receipt["input_digest"] == digest(dict(specification=spec,
                pre_oos_admitted_rows=receipt["result"]["pre_oos_admitted_rows"],
                complete_rows=receipt["result"]["complete_rows"]))
            and parent == digest(receipt) == binding["parent"] == report["ticket"]["parent"]
            and receipt["result"]["final_oos_opened"] is False
            and receipt["dataset_digest"] == report["dataset_digest"]
            and sha(files["assessment"]) == binding["assessment_hash"]
            and sha(files["catalog"]) == binding["catalog"]
            and catalog["parent"] == parent and catalog["assessment_hash"] == binding["assessment_hash"]
            and spec["family_id"] == receipt["result"]["family_id"]
            and spec["research_timeframe"] == report["frame"] == receipt["result"]["research_timeframe"]
            and state["conclusion"]["action"] == "stop"
            and sorted(state["conclusion"]["basis"]) == sorted(e["action"] for e in state["history"])):
        raise ValueError("unbound investigation")
    source, = [t for t in receipt["result"]["trials"] if t["trial_digest"] == trial]
    measured, = [t for t in report["trials"] if t["trial_digest"] == trial]
    rule = measured["contract"]
    if not (source["question_candidate"] is True and source["trial_contract"] == rule
            and digest(rule) == trial and rule["predictor"] == "log_return"
            and rule["minimum_effect"] > 0 and rule["minimum_support"] > 0):
        raise ValueError("unbound trial")
    entries = [e for e in state["history"] if e["frozen"]["trial"] == trial
               and e["frozen"]["method"] not in {"mechanism", "reported_event", "availability", "implementation"}]
    if len(entries) != 1 or entries[0]["frozen"]["method"] != "reverse_pair":
        raise ValueError("requires another independent diagnostic reviewer")
    entry = entries[0]
    proof = entry["evidence"]
    reverse = proof["measurement"]["reverse"]
    value = reverse["mean_signed_return"]
    if not (proof["trial"] == trial and proof["method"] == "reverse_pair"
            and proof["scope"] == "descriptive_exploration_only"
            and entry["frozen"]["contract"] == rule
            and type(reverse["support"]) is int and reverse["support"] >= rule["minimum_support"]
            and type(value) in (float, int) and math.isfinite(value)):
        raise ValueError("unsupported measurement")
    result = "rival" if value >= rule["minimum_effect"] else "primary"
    if result != entry["verdict"]:
        raise ValueError("disagrees with measured verdict")
    start, end = [datetime.fromisoformat(spec[k]) for k in ("exploration_start", "sealed_oos_start")]
    if not start.tzinfo or not end.tzinfo or start >= end:
        raise ValueError("invalid observation range")
    sample = dict(population=digest(sorted([rule["predictor_instrument"], rule["target_instrument"]])),
                  snapshot=report["dataset_digest"], start=int(start.timestamp()), end=int(end.timestamp()))
    limitation = ("Reverse-direction diagnostic only. Shared drivers and overlapping labels remain possible. "
                  "No raw-market replay, independent replication or causal inference.")
    review = dict(version="disc010-review-v1", checkpoint=sha(files["checkpoint"]),
                  trial=trial, sample=digest(sample), reviewer=SLUG, decision="accept_observation",
                  prerequisites=["close"], limitation=limitation, expires_at=expires)
    observation = dict(action=entry["action"], method="reverse_pair", verdict=result,
                       evidence=digest(proof), primary="reverse below floor",
                       rival="reverse at or above floor",
                       outcome="supports_rival" if result == "rival" else "supports_primary")
    contrary = sorted({r["sha256"] for r in catalog["records"]
                       if r.get("permission") == "disc010_read" and r.get("trial") == trial
                       and r.get("source") in {"approved_claim", "public_primary", "archive_coverage", "runtime_receipt"}
                       and r.get("stance") == "contrary"})
    return review, sample, observation, contrary


def assess(packet, files):
    m = packet["memory"]
    review, sample, observation, contrary = verify(files, m["trial"], m["expires_at"])
    if not (packet["reviewer"] == SLUG and packet["investigator"] != SLUG
            and packet["sample"] == sample and json.loads(packet["review_json"]) == review
            and m["observations"] == [observation] and m["counterevidence"] == contrary
            and m["binding"] == json.loads(files["checkpoint"])["binding"]
            and packet["memory_digest"] == digest(m) and packet["required_columns"] == ["close"]
            and packet["venue"] == "bybit" and time.time() < packet["cleared_until"]):
        raise ValueError("replay mismatch")
    return {"verdict": "accept", "reason": "Verified frozen reverse-pair direction, minimum "
            "support, threshold, contrary references and trial binding. Recorded diagnostic only."}


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def main():
    credentials = Path(os.environ["CREDENTIALS_DIRECTORY"])
    base = (credentials / "api").read_text().strip().rstrip("/").removesuffix("/v1")
    token = (credentials / "token").read_text().strip()
    manifest = json.loads(Path("/opt/disc010-reviewer/manifest.json").read_bytes())
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())

    def api(path, data=None):
        req = urllib.request.Request(base + path, json.dumps(data).encode() if data else None,
            headers={"Authorization": "Bearer " + token, "Content-Type": "application/json"})
        with opener.open(req, timeout=8) as response:
            return json.load(response)

    def heartbeat(status, **metadata):
        api("/v1/agent/heartbeat", dict(status=status, runtime="disc010-independent-replay",
            runtime_version=manifest["version"], metadata=dict(role_package=ROLE,
                role_package_version=manifest["version"], role_package_digest=digest(manifest),
                diagnostic_methods=["reverse_pair"], **metadata)))

    if api("/v1/agent/me")["slug"] != SLUG:
        raise ValueError("wrong reviewer identity")
    if api("/v1/agent/control")["paused"]:
        heartbeat("degraded", paused=True)
        return
    pending = api(ROOT)["pending"]
    heartbeat("busy" if pending else "idle", pending=len(pending))
    for pin in pending[:4]:
        if not re.fullmatch("[0-9a-f]{64}", pin):
            raise ValueError("invalid packet pin")
        packet = api(ROOT + "/" + pin)
        if digest(packet) != pin:
            raise ValueError("packet digest mismatch")
        try:
            directory = Path("/etc/disc010-reviewer/evidence") / pin
            files = {k: (directory / k).read_bytes() for k in
                     ("checkpoint", "assessment", "spec", "receipt", "catalog")}
            decision = assess(packet, files)
        except (OSError, KeyError, ValueError, TypeError):
            decision = {"verdict": "reject", "reason": "Independent replay unavailable, unsupported or inconsistent. Retain the original evidence for review."}
        if api("/v1/agent/control")["paused"]:
            return
        api(ROOT + "/" + pin + "/review", decision)
        print(pin, decision["verdict"])
    if pending:
        heartbeat("idle", processed=min(4, len(pending)))


if __name__ == "__main__":
    main()
