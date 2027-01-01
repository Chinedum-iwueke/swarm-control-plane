"""Single VM1 public collector for dynamic discovery or pinned paper universes."""

import fcntl
import os
import threading
import time
from pathlib import Path

from arm_a_coverage import refresh, run, vps1
from bt.institutional.arm_a_surveillance import observe
from bt.institutional.arm_a_history import History
from arm_a_supervisor import now, pinned_commit, write
from bt.institutional import arm_a_competency as competency


def collect_specs(path, symbols, key):
    while True:
        try:
            with vps1() as tunnel:
                data = competency.capture(tunnel, symbols, now, key)
            write(path, data)
        except Exception as exc:  # noqa: BLE001 - invalidate the snapshot on any collection error
            write(path, {"blocked": True, "stamp": now()})
            print("Specification collection blocked", type(exc).__name__, flush=True)
            time.sleep(30)
        else:
            time.sleep(competency.REFRESH_MS / 1000)


def main():
    path = Path(os.environ["ARM_A_SHARED_FRAME"])
    dynamic = os.environ.get("ARM_A_DISCOVERY_ONLY") == "1"
    symbols = sorted(
        set(filter(None, os.getenv("ARM_A_SHARED_SYMBOLS", "").split(",")))
    )
    wide = os.environ.get("ARM_A_SURVEILLANCE") == "1"
    if (
        (not wide and dynamic == bool(symbols))
        or (wide and dynamic and symbols)
        or len(symbols) > (2048 if wide else 100)
    ):
        raise ValueError("Select a discovery or approved surveillance configuration")
    key = Path(os.environ["ARM_A_SIGNING_KEY_FILE"]).read_bytes().strip()
    commit = pinned_commit()
    with path.with_suffix(".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if wide and os.getenv("ARM_A_DISPLAY_URL"):
            from arm_a_display import relay

            if not os.environ["ARM_A_DISPLAY_URL"].startswith("https://"):
                raise ValueError("Private TLS display endpoint required")
            threading.Thread(target=relay, args=(path, key), daemon=True).start()
        if symbols:
            threading.Thread(
                target=collect_specs,
                args=(path.with_suffix(".specs"), symbols, key),
                daemon=True,
            ).start()
        with vps1() as tunnel:
            if wide:
                history = History(path.with_suffix(".history.sqlite"))
                try:
                    return observe(
                        tunnel,
                        refresh,
                        key,
                        commit,
                        lambda frame: write(path, frame),
                        history=history,
                        event_db=path.with_suffix(".events.sqlite")
                        if os.getenv("ARM_A_EVENT_SOURCES")
                        else None,
                        sources=tuple(
                            filter(
                                None, os.getenv("ARM_A_EVENT_SOURCES", "").split(",")
                            )
                        ),
                    )
                finally:
                    history.close()
            run(
                tunnel,
                key,
                commit,
                symbols,
                lambda frame: write(path, frame),
                dynamic=dynamic,
            )


if __name__ == "__main__":
    main()
