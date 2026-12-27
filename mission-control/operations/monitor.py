"""Independent VM1 watchdog, local delivery receipts and durable soak history."""

import argparse
import datetime as dt
import json
import os
import sqlite3
import subprocess
import time
import urllib.request
from pathlib import Path

from collector import ROOT, run, units, write

STATE = Path(
    os.environ.get("MC_WATCH_STATE", Path.home() / ".local/state/mission-control")
)
INVENTORY = json.loads((ROOT / "inventory.json").read_text())
DAY = 86400
HELD = {"vm1-fleet-observer", "vm2-fleet-observer"}


def stamp(t):
    return dt.datetime.fromtimestamp(t, dt.timezone.utc).isoformat(timespec="seconds")


def window(end, now):
    if end is None:
        return None
    return next((day for day in (0, 1, 7, 14, 30) if end - now <= day * DAY), None)


def evaluate(sample, local, now, previous, reachable):
    issues = {}

    def signal(key, description, owner="company-operations"):
        issues[key] = f"{owner} · {description}"

    if not reachable:
        signal("vm2/ready", "VM2 API readiness failed from VM1")
    if not sample:
        signal("vm2/transport", "VM2 collector unreachable")
    elif not -10 <= now - sample["time"] <= 100:
        signal("vm2/clock", "VM2 sample stale or clock skewed")
    for host, services in (("vm1", local), ("vm2", sample.get("units", {}))):
        if not services:
            signal(host + "/units", "Service inventory unavailable on " + host)
            continue
        for unit, slug in INVENTORY[host].items():
            prefix = "" if unit.startswith("hermes-") else "invariance-swarm-"
            status = services.get(prefix + unit + ".service", "missing")
            if status != "active":
                signal(
                    host + "/" + unit,
                    f"{host} {unit} {status} · {slug or 'host service'}",
                )
    for error in sample.get("errors", []):
        signal("vm2/" + error, "Collector failed · " + error)
    for name in ("swarm-postgres", "swarm-redis", "swarm-api", "swarm-mission-control"):
        row = sample.get("containers", {}).get(name, {})
        if row.get("health") != "healthy" or row.get("state") != "running":
            signal(name, name + " unavailable or unhealthy")
    for name, action in sample.get("recovery", {}).items():
        if action in ("held", "limited", "restart"):
            signal(name + "/" + action, name + " recovery " + action)
    if sample.get("units", {}).get("mc-renew.timer") != "active":
        signal("vm2/renewal-timer", "Renewal reconciliation timer unavailable")
    for failure in sample.get("renewals", []):
        signal("renewal/" + failure, "Renewal requires review · " + failure)
    if not sample.get("available") or not -10 <= now - sample.get("projection", 0) < 90:
        signal("projection", "Projection unavailable, expired or replay disconnected")
    db = sample.get("db") or {}
    if not db or not -10 <= now - db["time"] <= 100:
        signal("database", "Database sample stale or unavailable")
    if not db.get("enforcement"):
        signal("enforcement", "Workload enforcement unverified")
    head = db.get("replay") or {}
    if not -10 <= sample.get("time", now) - (head.get("heartbeat") or 0) < 15:
        signal("dispatcher", "Dispatcher heartbeat unavailable or stale")
    if (head.get("pending_age") or 0) > 15 or (head.get("lag") or 0) > 15:
        signal("lag", "Outbox delay exceeds 15 seconds")
    if head:
        epoch, pos = head["epoch"], head["position"]
        old = previous.get("head", {})
        if (
            old
            and (
                epoch != old["epoch"]
                or pos < old["position"]
                or (head["floor"] or 1) > old["position"] + 1
            )
        ) or (
            pos
            and (head["ceiling"] != pos or head["retained"] != pos - head["floor"] + 1)
        ):
            signal("gap", "Replay epoch, retention or sequence gap")
        prefix, _, suffix = (sample.get("cursor") or "").partition(":")
        if (
            prefix != epoch
            or not suffix.isdecimal()
            or int(suffix) > pos
            or (int(suffix) < pos and previous.get("cursor") == sample.get("cursor"))
        ):
            signal("cursor", "Projection cursor stalled or inconsistent")
    if previous.get("time") and not 0 < now - previous["time"] < 100:
        signal("sampling", "VM1 sampling gap or clock reversal")
    # Keep evaluating the last durable deadlines while the remote host is down.
    agents = db.get("agents") or previous.get("agents", [])
    expected = {slug for host in INVENTORY.values() for slug in host.values() if slug}
    missing = expected - {row["slug"] for row in agents}
    for slug in missing:
        signal(slug + "/absent", slug + " missing or disabled")
    for slug in {row["slug"] for row in agents}:
        bound = [a for a in agents if a["slug"] == slug and a["rotation"] == "active"]
        if len(bound) != 1:
            signal(
                slug + "/binding", slug + " · missing or ambiguous active credential"
            )
    for a in agents:
        slug = a["slug"]
        owner = a.get("owner") or "company-operations"
        title = slug + (" [operator hold]" if slug in HELD else "")
        if slug in expected and not -10 <= now - (a["observed"] or 0) <= 180:
            signal(slug + "/silent", f"{title} · {a['signal']} silent", owner)
        for key in (
            "credential",
            "identity",
            "subject_ok",
            "charter_ok",
            "package_ok",
            "identity_end",
        ):
            if not a.get(key):
                signal(slug + "/" + key, f"{title} · missing or invalid {key}", owner)
        grants = a.get("grants") or {}
        for key in set(a.get("required") or []) - set(grants):
            signal(slug + "/grant/" + key, f"{title} · missing grant {key}", owner)
        deadlines = {
            "credential": a["credential_end"],
            "identity": a["identity_end"],
            **{"grant/" + k: v for k, v in grants.items()},
        }
        if a["rotation"] == "overlap":
            deadlines["rotation overlap"] = a["overlap"]
            if not a["overlap"]:
                signal(slug + "/rotation", title + " · missing overlap deadline", owner)
        elif a["rotation"] != "active":
            signal(slug + "/rotation", title + " · inactive credential binding", owner)
        for kind, end in deadlines.items():
            day = window(end, now)
            if day is not None:
                stage = f"within {day}d" if day else "expired"
                signal(
                    f"{slug}/{kind}/{end}/{day}",
                    f"{title} · {kind} {stage} · {stamp(end)}",
                    owner,
                )
    if db.get("venue") and not -10 <= now - db["venue"] < 300:
        signal("venue", "Live venue evidence stale")
    if db.get("demo") and not db.get("venue"):
        signal("demo", "Demo evidence only · no live venue producer")
    return issues


def connect(folder):
    folder.mkdir(parents=True, mode=0o700, exist_ok=True)
    db = sqlite3.connect(folder / "watch.sqlite", timeout=8)
    db.executescript("""
      CREATE TABLE IF NOT EXISTS alerts (
        id INTEGER PRIMARY KEY, key TEXT, body TEXT, opened REAL, delivered REAL,
        ack REAL, escalated REAL, resolved REAL);
      CREATE UNIQUE INDEX IF NOT EXISTS one_open ON alerts(key) WHERE resolved IS NULL;
      CREATE TABLE IF NOT EXISTS samples (
        t REAL, remote REAL, head INTEGER, applied TEXT, pending INTEGER, lag REAL,
        gaps INTEGER, healthy INTEGER, container TEXT, epoch TEXT);
      CREATE TABLE IF NOT EXISTS cache (id INTEGER PRIMARY KEY, value TEXT);
    """)
    return db


def deliver(folder, row, kind, now):
    # The authoritative local mailbox survives missing graphical sessions and VM2 outages.
    inbox = folder / "inbox"
    inbox.mkdir(mode=0o700, exist_ok=True)
    path = inbox / f"{row[0]}-{kind}.json"
    body = {"id": row[0], "kind": kind, "message": row[1], "utc": stamp(now)}
    write(path, body)
    if json.loads(path.read_text()) != body:
        raise OSError("Inbox readback failed")
    print(f"MC {kind} #{row[0]} {row[1]}", flush=True)


def record(db, folder, sample, local, now, reachable, send=deliver):
    db.execute("BEGIN IMMEDIATE")
    entry = db.execute("SELECT value FROM cache WHERE id=1").fetchone()
    previous = json.loads(entry[0]) if entry else {}
    issues = evaluate(sample, local, now, previous, reachable)
    for key, body in issues.items():
        db.execute(
            "INSERT OR IGNORE INTO alerts(key,body,opened) VALUES(?,?,?)",
            (key, body, now),
        )
    for ident, key in db.execute(
        "SELECT id,key FROM alerts WHERE resolved IS NULL"
    ).fetchall():
        if key not in issues and (sample.get("db") or key.startswith("vm1/")):
            db.execute("UPDATE alerts SET resolved=? WHERE id=?", (now, ident))
    data = sample.get("db") or {}
    head = data.get("replay") or {}
    last = {
        "time": now,
        "agents": data.get("agents") or previous.get("agents", []),
        "head": head or previous.get("head", {}),
        "cursor": sample.get("cursor"),
    }
    db.execute("INSERT OR REPLACE INTO cache VALUES(1,?)", (json.dumps(last),))
    service = sample.get("containers", {}).get("swarm-mission-control", {})
    failed = {
        "vm2/transport",
        "vm2/ready",
        "vm2/clock",
        "database",
        "projection",
        "dispatcher",
        "sampling",
        "gap",
        "cursor",
        "lag",
        "swarm-api",
        "swarm-mission-control",
    }
    db.execute(
        "INSERT INTO samples VALUES(?,?,?,?,?,?,?,?,?,?)",
        (
            now,
            sample.get("time"),
            head.get("position"),
            sample.get("cursor"),
            head.get("pending"),
            head.get("lag"),
            int("gap" in issues),
            int(not failed.intersection(issues)),
            service.get("started"),
            head.get("epoch"),
        ),
    )
    db.execute(
        "DELETE FROM samples WHERE t<? AND t > (SELECT min(t)+? FROM samples)",
        (now - 30 * DAY, 72 * 3600),
    )
    db.commit()
    for row in db.execute(
        "SELECT id,body,opened,delivered,ack,escalated FROM alerts WHERE resolved IS NULL"
    ).fetchall():
        if row[4] is not None:
            continue
        column = (
            "delivered"
            if row[3] is None
            else "escalated"
            if row[5] is None and now - row[2] >= 3600
            else None
        )
        if column:
            send(folder, row, column, now)
            db.execute(f"UPDATE alerts SET {column}=? WHERE id=?", (now, row[0]))
            db.commit()
    return issues


def report(db):
    first = db.execute("SELECT min(t) FROM samples").fetchone()[0]
    if first is None:
        return {"status": "waiting"}
    end = first + 72 * 3600
    summary = db.execute(
        """SELECT count(*),max(t),sum(1-healthy),sum(gaps),max(lag),
      max(pending),count(distinct container),count(distinct epoch) FROM samples WHERE t<=?""",
        (end,),
    ).fetchone()
    max_interval = db.execute(
        "SELECT max(interval) FROM (SELECT t-lag(t) OVER (ORDER BY rowid) AS interval FROM samples WHERE t<=?)",
        (end,),
    ).fetchone()[0]
    return {
        "max_sample_interval_seconds": max_interval,
        "start": stamp(first),
        "due": stamp(end),
        "samples": summary[0],
        "last": stamp(summary[1]),
        "unhealthy_samples": summary[2],
        "replay_gaps": summary[3],
        "max_dispatch_seconds": summary[4],
        "max_pending": summary[5],
        "container_starts": summary[6],
        "epochs": summary[7],
        "status": "review required" if time.time() >= end else "collecting",
    }


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["sample", "status", "ack", "test"])
    parser.add_argument("id", nargs="?", type=int)
    args = parser.parse_args()
    db = connect(STATE)
    if args.command == "test":
        deliver(STATE, (0, "VM1 local delivery test"), "test", time.time())
    elif args.command == "ack":
        if not db.execute(
            "UPDATE alerts SET ack=? WHERE id=? AND ack IS NULL AND resolved IS NULL",
            (time.time(), args.id),
        ).rowcount:
            raise SystemExit("No unacknowledged open alert")
        db.commit()
    elif args.command == "status":
        print(json.dumps(report(db)))
        last = db.execute("SELECT max(t) FROM samples").fetchone()[0]
        if not last or not -10 <= time.time() - last <= 100:
            print("WARNING · VM1 monitor sample missing or stale")
        for row in db.execute(
            "SELECT id,body,delivered,ack,escalated FROM alerts WHERE resolved IS NULL"
        ):
            print(
                row[0],
                row[1],
                "ack"
                if row[3]
                else "escalated"
                if row[4]
                else "delivered"
                if row[2]
                else "pending",
            )
    else:
        sample = {}
        try:
            sample = json.loads(
                run(
                    "ssh",
                    "-o",
                    "BatchMode=yes",
                    "-o",
                    "ConnectTimeout=6",
                    "vm2",
                    "cat /var/lib/mc-watch/snapshot.json",
                    timeout=12,
                )
            )
        except (OSError, subprocess.SubprocessError, ValueError) as exc:
            print("VM2 snapshot unavailable", type(exc).__name__)
        try:
            with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(
                "http://100.112.117.59:8787/ready", timeout=5
            ) as response:
                reachable = response.status == 200
        except OSError:
            reachable = False
        try:
            local = units()
        except (OSError, subprocess.SubprocessError):
            local = {}
        record(db, STATE, sample, local, time.time(), reachable)
        result = report(db)
        write(STATE / "soak.json", result)
        if (
            result["status"] == "review required"
            and not (STATE / "soak-final.json").exists()
        ):
            deliver(
                STATE,
                (
                    "soak",
                    "72-hour observation period ended. Review soak-final.json and outstanding incidents.",
                ),
                "review",
                time.time(),
            )
            write(STATE / "soak-final.json", result)


if __name__ == "__main__":
    main()
