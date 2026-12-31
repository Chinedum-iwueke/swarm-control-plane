"""VM2 timer entry point. Export due cycles and accept signed responses only."""

import json
import os
import sys
from pathlib import Path

from app.api.routes import arm_risk as registry


def tick(db, authority, folder):
    auth = registry.load(db, authority, "authority")
    current = registry.load(db, registry.head(db, auth.stream).digest)
    if current.kind in ("approved", "declined"):
        return "closed"
    root, trail = registry.ancestry(db, current)
    registry.check(
        root.digest == authority and auth.record.get("controls") and trail,
        "No active investigation",
    )
    if registry.now() >= auth.record["start_ms"]:
        return "closed"
    if current.kind == "proposal" and current.record["report"]["status"] == "proposed":
        if registry.now() >= current.record["report"]["rules_until"]:
            return "expired evidence"
        kind = "review"
        job = dict(
            authority=authority,
            parent=current.digest,
            proposal=dict(
                parent=current.parent, body=current.record, signature=current.signature
            ),
        )
    else:
        if current.kind == "review" and current.record["verdict"] == "accept":
            return "awaiting founder"
        if (
            sum(e.kind == "proposal" for e in trail)
            > auth.record["controls"]["retries"]
        ):
            return "cash"
        due = registry.next_cycle(authority, db)
        if not due["ready"]:
            return "cooldown"
        kind = "proposal"
        job = due["cycle"]
    folder = Path(folder) / authority
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    name = folder / (kind + "-" + current.digest)
    reply = name.with_suffix(".signed")
    if reply.is_file():
        message = registry.Receipt.model_validate_json(reply.read_bytes())
        registry.check(message.parent == current.digest, "Stale reply")
        return registry.submit(message, db)["digest"]
    ready = name.with_suffix(".job")
    if not ready.exists():
        pending = name.with_suffix(".pending")
        with pending.open("x") as out:
            json.dump(job, out)
        pending.rename(ready)
    return kind


if __name__ == "__main__":
    from app.db.session import SessionLocal

    os.umask(0o077)
    with SessionLocal() as db:
        print(tick(db, sys.argv[1], sys.argv[2]))
