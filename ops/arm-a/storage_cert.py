"""Offline only. Validate archived VPS1 samples without modifying the capture."""

import argparse
import hashlib
import json
import os
import sqlite3
import statistics
import tempfile
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from app.services import arm_a_registry as registry
from arm_a_storage import simulate
from bt.institutional.arm_a_archive import GIB, Archive, pack, quotes
from bt.institutional.receipt import canonical_bytes, digest


def require(ok):
    if not ok:
        raise ValueError("incomplete or inconsistent evidence")


def certify(directory):
    root = directory.resolve()
    release = (root / "release").read_text().strip()
    require(len(release) == 40 and set(release) <= set("abcdef0123456789"))
    key = root / "sample.key"
    auth = key.read_bytes().strip()
    events = (root / "samples").read_text().splitlines()
    require(len(events) >= 10)
    data = root / (release + ".sqlite")
    require(data.is_file())
    latencies = []
    projections = []
    references = []
    pinned = []
    with tempfile.TemporaryDirectory() as work:
        file = Path(work) / "copy.sqlite"
        with (
            closing(sqlite3.connect(data.as_uri() + "?mode=ro", uri=True)) as origin,
            closing(sqlite3.connect(file)) as db,
        ):
            origin.backup(db)
        vault = Archive(file, auth, release)
        secondary = Path(work) / "vm2.sqlite"
        with patch.dict(
            os.environ,
            ARM_A_SIGNING_KEY_FILE=str(key),
            ARM_A_EVIDENCE_FILE=str(secondary),
        ):
            for line in events:
                ref, checksum, stamp, published, subscribed, fresh = line.split()
                packet = vault.read(ref)
                require(hashlib.sha256(canonical_bytes(packet)).hexdigest() == checksum)
                doc = packet["receipt"]
                frame = doc["result"]
                group = frame["groups"]["linear_usdt_perpetual"]
                require(
                    int(stamp) == frame["as_of"]
                    and int(subscribed) == group["subscribed"]
                    and int(fresh) == group["fresh"]
                )
                pointer = registry.store(doc)
                record = SimpleNamespace(**doc, receipt=pointer)
                require(registry.resolve(record, packet["signature"]) == doc)
                require(registry.store(doc) == pointer)
                require(vault.contains_sample(ref, int(stamp)))
                references.append(ref)
                if (
                    int(subscribed) > 0
                    and int(subscribed) == group["supported"]
                    and int(fresh) > 0
                ):
                    latencies.append(int(published) - int(stamp))
                    pinned.append(ref)
                    name, _, _, _ = next(quotes(frame))
                    if not projections:
                        listing = name
                    point = list(vault.points(listing, int(stamp), int(stamp)))
                    original = [
                        {
                            "frame": ref,
                            "listing": n,
                            "revision": r,
                            "ms": m,
                            "as_of": int(stamp),
                            "view": v,
                        }
                        for n, r, m, v in quotes(frame)
                        if n == listing
                    ]
                    require(point == original)
                    projections.extend(point)
            require(
                len(set(references)) == len(events)
                and len(pinned) >= 10
                and len(projections) >= 5
            )
            with closing(sqlite3.connect(secondary)) as db:
                require(
                    db.execute("select count(*) from signed_frames").fetchone()[0]
                    == len(events)
                )
                vm2 = db.execute(
                    "select max(length(body)) from signed_frames"
                ).fetchone()[0]
            with closing(vault.connect()) as db:
                raw = db.execute("select max(length(body)) from raw").fetchone()[0]
                paths = db.execute(
                    "select max(n) from (select sum(length(body)) n from blocks group by at)"
                ).fetchone()[0]
                cols = db.execute("select max(length(body)) from minutes").fetchone()[0]
                minutes = db.execute("select count(*) from minutes").fetchone()[0]
            count = 0
            for table in vault.history(0, 2**62):
                rows = table.to_pylist()
                obs = vault.read(rows[0]["frame"])["receipt"]["result"]
                by_name = {
                    r["listing_id"]: r
                    for r in obs["rows"]
                    if r["product"] == "linear_usdt_perpetual"
                }
                require(len(rows) == len(by_name))
                for r in rows:
                    actual = by_name[r["listing"]]
                    q = actual.get("quote") or {}
                    point = (actual.get("research") or {}).get("point", {})
                    require(
                        r["at"] == obs["as_of"]
                        and r["revision"] == actual["revision"]
                        and r["state"] == actual["state"]
                        and r["exchange_ms"] == q.get("exchange_time")
                    )
                    for k in (
                        "bid",
                        "ask",
                        "bid_size",
                        "ask_size",
                        "markPrice",
                        "indexPrice",
                        "fundingRate",
                        "volume24h",
                        "open_interest",
                        "depth_usdt",
                    ):
                        require(r[k] == q.get("view", {}).get(k, point.get(k)))
                count += 1
            require(count == minutes and count > 0)
            batches = [projections[i : i + 10] for i in range(0, len(projections), 10)]
            private = (
                sum(len(pack(canonical_bytes(b))) + 200 for b in batches)
                // len(projections)
                + 1
            )
            sizes = {
                "raw": raw,
                "paths": paths + 4096,
                "minute": cols,
                "private": private,
                "vm2": vm2 + 4096,
            }
            options = {
                "matched": {},
                "one_percent": {"exposed_bp": 100},
                "ten_percent": {"exposed_bp": 1000},
                "continuous": {"exposed_bp": 10000},
                "staggered": {"shared": False},
            }
            scenarios = {}
            for label, config in options.items():
                result = simulate(sizes, **config)
                days = result.pop("days")
                scenarios[label] = {
                    **result,
                    "vm1_gib": round(days[-1]["vm1"] / GIB, 2),
                    "vm2_gib": round(days[-1]["vm2"] / GIB, 2),
                    "watermarks_digest": digest(days),
                }
            report = {
                "version": "arm-data-007/v1",
                "engine": release,
                "frames": len(events),
                "full_coverage": len(pinned),
                "projection_checks": len(projections),
                "minute_files": count,
                "first_ms": int(events[0].split()[2]),
                "last_ms": int(events[-1].split()[2]),
                "median_age_ms": statistics.median(latencies),
                "max_age_ms": max(latencies),
                "receipts_digest": digest(references),
                "bytes_per_unit": sizes,
                "scenarios": scenarios,
                "lossless_replay": True,
                "capacity_is_projection": True,
                "activation": False,
                "order_rights": False,
            }
            return dict(report, report_digest=digest(report))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("sample", type=Path)
    print(json.dumps(certify(parser.parse_args().sample), indent=2))
