"""VM1 public storage profile. No private keys or ledger data in shared storage."""

import os
import sqlite3
import time
from functools import lru_cache
from pathlib import Path


def enabled():
    return bool(os.getenv("ARM_A_DATA_ROOT"))


@lru_cache(maxsize=4)
def _archive(path, commit, key_file, limit):
    from bt.institutional.arm_a_archive import Archive

    return Archive(path, Path(key_file).read_bytes().strip(), commit, limit)


def archive():
    root = Path(os.environ["ARM_A_DATA_ROOT"])
    commit = os.environ["ARM_A_BULLETPROOF_COMMIT"]
    if (
        not root.is_absolute()
        or len(commit) != 40
        or any(c not in "0123456789abcdef" for c in commit)
    ):
        raise ValueError("invalid storage profile")
    return _archive(
        root / (commit + ".sqlite"),
        commit,
        os.environ["ARM_A_SIGNING_KEY_FILE"],
        int(os.getenv("ARM_A_DATA_LIMIT_MIB", "92160")) * 1024**2,
    )


def status():
    if not enabled():
        return None
    try:
        state = archive().status()
        stamp = time.time_ns() // 1000000
        state["ok"] = bool(
            state["ok"] and state["last"] and 0 <= stamp - state["last"] <= 15000
        )
        return state
    except (ValueError, OSError, sqlite3.Error, KeyError, ImportError):
        return {"ok": False}


_last_gc = 0


def observe(packet):
    global _last_gc
    target = archive()
    now = time.time_ns() // 1000000
    if now - _last_gc >= 30000:
        target.collect(now)
        _last_gc = now
    if not target.status()["ok"]:
        raise OSError("archive capacity")
    target.put(packet, sample=True)


def simulate(
    sizes,
    *,
    wake_seconds=180,
    shared=True,
    exposed_bp=0,
    horizon_seconds=900,
    slots=6,
    seconds=1,
    vm1_limit=90,
    vm2_limit=15,
):
    """30 daily watermarks. One-second publication is a planning stress, not inferred feed speed.
    All exposed seconds pin a frame and publish it to VM2. No benefit assumed
    from overlapping exposure with decisions. All sizes are empirical bytes.
    """
    from math import ceil

    if not (
        type(shared) is bool
        and all(
            type(x) is int and x > 0
            for x in (
                wake_seconds,
                seconds,
                horizon_seconds,
                slots,
                vm1_limit,
                vm2_limit,
            )
        )
        and type(exposed_bp) is int
        and 0 <= exposed_bp <= 10000
        and slots <= 6
        and 86400 % seconds == 0
        and all(
            type(sizes.get(k)) is int and sizes[k] > 0
            for k in ("raw", "paths", "minute", "vm2", "private")
        )
    ):
        raise ValueError("invalid scenario")
    unit = 1024**3
    frames = 86400 // seconds
    wakes = ceil(86400 / wake_seconds)
    # Union across all six books. Count refreshed execution quotes in exposure.
    permanent = min(
        frames, wakes * (1 if shared else slots) + ceil(frames * exposed_bp / 10000)
    )
    watermarks = []
    for day in range(1, 31):
        vm1 = (
            (frames + permanent * (day - 1)) * sizes["raw"]
            + frames * sizes["paths"]
            + 1440 * day * sizes["minute"]
            + day * slots * wakes * ceil(horizon_seconds / seconds) * sizes["private"]
        )
        vm2 = day * permanent * sizes["vm2"]
        watermarks.append({"day": day, "vm1": ceil(vm1 * 1.2), "vm2": ceil(vm2 * 1.2)})
    return {
        "slots": slots,
        "wake_seconds": wake_seconds,
        "horizon_seconds": horizon_seconds,
        "shared": shared,
        "exposed_bp": exposed_bp,
        "frame_seconds": seconds,
        "distinct_pins_daily": permanent,
        "days": watermarks,
        "first_limit_day": next(
            (
                d["day"]
                for d in watermarks
                if d["vm1"] >= vm1_limit * unit or d["vm2"] >= vm2_limit * unit
            ),
            None,
        ),
    }
