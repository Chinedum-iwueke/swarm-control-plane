"""Fixed synthetic checks only. Never execute a formula or path supplied by a model."""
import hashlib
import re
import struct

KEY = "numerical_preflight_v1"
RULE = "Require isolated native runtime and bounded synthetic identity QR verification before review."
VERSION = "native-numerical-checks-v1"


def obligations(proposal):
    dimensions, pins = set(), set()
    for value in proposal["method"].values():
        if not isinstance(value, str):
            continue
        pins.update(re.findall(r"(?i)\binventory(?: in)?\s+([a-f0-9]{64})\b", value))
        for match in re.finditer(r"(?i)\bX\s*=\s*I_?(\d+)\b", value):
            tail = value[match.end():match.end()+512]
            if re.search(r"(?i)\bQ\s*=\s*I_?" + match[1] + r"\b", tail) and re.search(
                    r"(?i)bit[- ]for[- ]bit|bitwise|byte[- ]identical", tail):
                dimensions.add(int(match[1][:6]))
    if len(dimensions) > 8 or any(not 1 <= n <= 128 for n in dimensions) or len(pins) > 4:
        raise ValueError("Numerical preflight exceeds bounded capacity")
    return {"identity_qr": sorted(dimensions), "inventories": sorted(pins)}


def identity_digest(n):
    if not 1 <= n <= 128:
        raise ValueError("Fixture exceeds bounded capacity")
    return hashlib.sha256(b"".join(struct.pack("<d", float(i == j))
        for i in range(n) for j in range(n))).hexdigest()


def assess(spec, catalog, observation, digest):
    issues = []
    for ref in spec["inventories"]:
        required = catalog.get(ref, {})
        if (digest(required) != ref or required.get("schema_version") != "numerical-runtime-observation-v1"
                or not required.get("loaded_binaries")):
            issues.append("Missing bound runtime inventory " + ref)
            continue
        for key in ("machine", "numpy_version", "python_version", "executable", "loaded_binaries"):
            if key not in required or required[key] != observation.get(key):
                issues.append("Native runtime differs: " + key + " inventory " + ref)
    checks = observation.get("identity_qr", [])
    if [c["dimension"] for c in checks] != spec["identity_qr"]:
        raise ValueError("Missing or unexpected QR fixture")
    for row in checks:
        expected = identity_digest(row["dimension"])
        if (not all(row.get(key) is True for key in ("q_bytes_equal", "r_bytes_equal", "solutions_equal"))
                or row.get("q_sha256") != expected or row.get("r_sha256") != expected):
            issues.append("QR identity bytes disagree at dimension " + str(row["dimension"]))
    return issues


def validate(packet, digest):
    spec = obligations(packet["proposal"])
    if not any(spec.values()):
        return
    if packet["requirements"].get(KEY) != RULE:
        raise ValueError("Bounded numerical preflight authority required")
    records = [v for k,v in packet["evidence"].items()
               if v.get("schema_version") == VERSION and v.get("source_commit") == packet["source_commit"]
               and v.get("proposal_digest") == digest(packet["proposal"]) and digest(v) == k]
    if len(records) != 1:
        raise ValueError("Unique source-bound numerical preflight required")
    record, = records
    if (record["obligations"] != spec or record["issues"] != []
            or record.get("scientific_approval") is not False
            or record["observation"].get("binding", {}).get("source_commit") != packet["source_commit"]
            or record["execution_authority"] is not False
            or record["observation"].get("schema_version") != "numerical-runtime-observation-v1"
            or assess(spec, packet["evidence"], record["observation"], digest)):
        raise ValueError("Numerical preflight unresolved")
