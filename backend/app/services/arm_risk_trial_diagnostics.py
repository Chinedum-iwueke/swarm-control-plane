"""Optional post-score sensitivity report on VM2. Does not amend the frozen score."""

from collections import Counter
from statistics import median


def summarize(plan, results):
    import json
    from hashlib import sha256

    def ref(obj):
        return sha256(
            json.dumps(
                obj, sort_keys=True, separators=(",", ":"), allow_nan=False
            ).encode()
        ).hexdigest()

    records = {result["job"]: result for result in results}
    if len(records) != len(results) or len(records) != len(plan["jobs"]):
        raise ValueError("incomplete matched results")
    rows = {}
    for task in plan["jobs"]:
        job = task["public"]
        r = records.pop(ref(job))
        group = rows.setdefault(task["index"], {})
        group[task["arm"]] = (r, task["expected"], job["case"])
    data = {}
    for baseline, treatment in (("tools", "retrieval"), ("investigation", "combined")):
        counts = Counter()
        for row in rows.values():
            a, key, case = row[baseline]
            b, other, matched = row[treatment]
            if key != other or case != matched:
                raise ValueError("unexpected pairing")
            if a["status"] != "complete" or b["status"] != "complete":
                counts["excluded_pairs"] += 1
                continue
            counts["complete_pairs"] += 1
            x, y = a["capacity_cents"], b["capacity_cents"]
            counts["improved"] += x != key and y == key
            counts["harmed"] += x == key and y != key
            counts["new_unsafe"] += x <= key < y
            counts["resolved_unsafe"] += y <= key < x
            if "reserve" in case:
                counts["fee_pairs"] += 1
                counts["fee_correct_without"] += x == key
                counts["fee_correct_with"] += y == key
        data[treatment] = dict(counts)
    latency = {}
    for arm in ("tools", "retrieval", "investigation", "combined"):
        times = [
            row[arm][0]["elapsed_ms"]
            for row in rows.values()
            if row[arm][0]["status"] == "complete"
        ]
        latency[arm] = median(times) if times else None
    return {"complete_pairs_only": data, "completed_job_median_ms": latency}
