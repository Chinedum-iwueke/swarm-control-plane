"""VM2 content store for registered public frames. Persist before the SQL reference.
An orphan on rollback is safe. Never evict a registered receipt to recover space.
"""

import hashlib
import hmac
import json
import os
import shutil
import sqlite3
import time
import zlib
from contextlib import closing
from pathlib import Path

from app.core.config import read_secret

KIND = "arm-data-005/column-deflate-v1"
MAX = 16 * 1024**2
GIB = 1024**3


def path():
    location = os.getenv("ARM_A_EVIDENCE_FILE")
    if not location:
        return None
    file = Path(location)
    if not file.is_absolute() or not file.parent.is_dir():
        raise ValueError("persistent evidence volume required")
    return file


def connect(file, write=False):
    db = sqlite3.connect(
        file.as_uri() + ("?mode=rwc" if write else "?mode=ro"), uri=True, timeout=2
    )
    if write:
        db.execute("PRAGMA synchronous=FULL")
        db.execute(
            "CREATE TABLE IF NOT EXISTS signed_frames(ref TEXT PRIMARY KEY, created INTEGER NOT NULL, size INTEGER NOT NULL, body BLOB NOT NULL)"
        )
        db.execute("CREATE INDEX IF NOT EXISTS by_age ON signed_frames(created,size)")
    return db


def status():
    try:
        file = path()
        if not file:
            return {"enabled": False, "ok": shutil.disk_usage("/").free >= 20 * GIB}
        limit = int(os.getenv("ARM_A_EVIDENCE_LIMIT_MIB", "15360")) * 1024**2
        free = shutil.disk_usage(file.parent).free
        used = recent = 0
        now = time.time_ns() // 1000000
        span = 0
        if file.exists():
            with closing(connect(file)) as db:
                used = (
                    db.execute("PRAGMA page_count").fetchone()[0]
                    * db.execute("PRAGMA page_size").fetchone()[0]
                )
                first, recent = db.execute(
                    "SELECT min(created),coalesce(sum(size),0) FROM signed_frames WHERE created>=?",
                    (now - 3600000,),
                ).fetchone()
                if first is not None:
                    span = now - first
        # Never project a single startup write as a month of consumption.
        forecast = (
            used + int(1.2 * recent * 30 * 86400000 / max(1, span))
            if span >= 300000
            else None
        )
        return {
            "enabled": True,
            "used": used,
            "limit": limit,
            "free": free,
            "floor": 20 * GIB,
            "forecast": forecast,
            "ok": used < limit and free > 20 * GIB,
        }
    except (sqlite3.Error, OSError, ValueError):
        return {"enabled": True, "ok": False}


def encode(data):
    return json.dumps(
        data, sort_keys=True, separators=(",", ":"), ensure_ascii=True
    ).encode("ascii")


def group(values, depth=0):
    """Transpose objects by exact key set. Absent, null and empty remain distinct."""
    if len(values) < 4 or depth >= 8:
        return values
    groups = {}
    atoms = []
    for index, value in enumerate(values):
        if isinstance(value, dict):
            groups.setdefault(tuple(sorted(value)), []).append(index)
        else:
            atoms.append([index, value])
    if not groups:
        return values
    return {
        "n": len(values),
        "atoms": atoms,
        "groups": [
            [
                indices,
                {k: group([values[i][k] for i in indices], depth + 1) for k in keys},
            ]
            for keys, indices in groups.items()
        ],
    }


def ungroup(values, depth=0):
    if isinstance(values, list):
        return values
    n = values["n"]
    if type(n) != int or not 0 < n <= 100000 or depth >= 8:
        raise ValueError("invalid column")
    rows = [None] * n
    for index, value in values["atoms"]:
        rows[index] = value
    for indices, columns in values["groups"]:
        for i in indices:
            rows[i] = {}
        for k, col in columns.items():
            for i, value in zip(indices, ungroup(col, depth + 1), strict=True):
                rows[i][k] = value
    return rows


def store(doc):
    file = path()
    if not file:
        return doc
    result = doc["result"]
    raw = encode(doc | {"result": result | {"rows": group(result["rows"])}})
    if len(raw) > MAX:
        raise ValueError("frame too large")
    ref = doc["receipt_digest"]
    blob = zlib.compress(raw, 5)
    with closing(connect(file, True)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute(
            "INSERT OR IGNORE INTO signed_frames VALUES(?,?,?,?)",
            (ref, time.time_ns() // 1000000, len(blob), blob),
        )
        if (
            db.execute("SELECT body FROM signed_frames WHERE ref=?", (ref,)).fetchone()[
                0
            ]
            != blob
        ):
            raise ValueError("immutable object conflict")
    return {
        "archive": KIND,
        "ref": ref,
        "bytes": len(raw),
        "sha256": hashlib.sha256(blob).hexdigest(),
    }


def resolve(record, signature):
    pointer = record.receipt
    if "archive" not in pointer:
        return pointer
    ref = record.receipt_digest
    try:
        if (
            pointer["archive"] != KIND
            or pointer["ref"] != ref
            or record.milestone != "ARM-A-002"
            or not 0 < pointer["bytes"] <= MAX
        ):
            raise ValueError()
        file = path()
        if not file:
            raise ValueError()
        with closing(connect(file)) as db:
            result = db.execute(
                "SELECT body FROM signed_frames WHERE ref=? AND length(body)<?",
                (ref, MAX + 65536),
            ).fetchone()
        if not result:
            raise ValueError()
        blob = result[0]
        if hashlib.sha256(blob).hexdigest() != pointer["sha256"]:
            raise ValueError()
        decoder = zlib.decompressobj()
        raw = decoder.decompress(blob, pointer["bytes"] + 1)
        if not decoder.eof or decoder.unused_data or len(raw) != pointer["bytes"]:
            raise ValueError()
        doc = json.loads(raw)
        doc["result"]["rows"] = ungroup(doc["result"]["rows"])
        key = read_secret(os.getenv("ARM_A_SIGNING_KEY_FILE"))
        if (
            not key
            or len(key.encode()) < 32
            or not signature
            or not hmac.compare_digest(
                signature, hmac.digest(key.encode(), ref.encode(), "sha256").hex()
            )
            or doc.pop("receipt_digest") != ref
            or hashlib.sha256(encode(doc)).hexdigest() != ref
            or hashlib.sha256(encode(doc["result"])).hexdigest() != record.result_digest
            or any(
                doc[k] != getattr(record, k)
                for k in (
                    "milestone",
                    "producer",
                    "producer_version",
                    "source_commit",
                    "dataset_digest",
                    "result_digest",
                )
            )
        ):
            raise ValueError()
        return dict(doc, receipt_digest=ref)
    except (
        sqlite3.Error,
        OSError,
        ValueError,
        KeyError,
        IndexError,
        TypeError,
        zlib.error,
    ) as exc:
        raise ValueError("market archive unavailable or unverified") from exc
