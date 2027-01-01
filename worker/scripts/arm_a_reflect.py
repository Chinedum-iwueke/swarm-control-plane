"""Read-only VM1 paper observer. Its only outbound writes are assessments."""

import arm_a_storage as storage
import gzip
import hmac
import json
import os
import shutil
import sqlite3
import ssl
import threading
import time
from contextlib import closing
from pathlib import Path

import httpx
from bt.institutional.arm_a_reflection import assess
from bt.institutional.arm_a_risk import mac, verify_frame
from bt.institutional.receipt import digest

VERSION = "arm-a-006/v1"


def initialize(db):
    db.executescript("""
    CREATE TABLE IF NOT EXISTS points(
        listing TEXT, stamp INTEGER, ref TEXT, sample TEXT, proof TEXT,
        PRIMARY KEY(listing, stamp, ref)
    );
    CREATE TABLE IF NOT EXISTS segments(
        decision TEXT, first INTEGER, last INTEGER, body BLOB, proof TEXT,
        PRIMARY KEY(decision,first));
    CREATE TABLE IF NOT EXISTS spool(token TEXT PRIMARY KEY, payload TEXT);
    """)


def capture(db, path, key, commit):
    raw = path.read_bytes()
    if path.suffix == ".gz":
        raw = gzip.decompress(raw)
    packet = json.loads(raw)
    frame = verify_frame(packet, key, commit)
    # Archive only authenticated subscribed quotes, never a full discovery
    # universe per tick. Bind each extract to the original receipt and build.
    if storage.enabled():
        # Collector already saved one verified projection for the whole fleet.
        if not storage.archive().contains_sample(
            packet["receipt"]["receipt_digest"], frame["as_of"]
        ):
            raise ValueError("unarchived reflection sample")
        from bt.institutional.arm_a_archive import quotes

        return {listing: ms for listing, _, ms, _ in quotes(frame)}
    observed = {}
    with db:
        for row in frame["rows"]:
            if row["state"] != "fresh" or row["stream"] != "subscribed":
                continue
            q = row["quote"]
            point = {
                "frame": packet["receipt"]["receipt_digest"],
                "ms": q["exchange_time"],
                "as_of": frame["as_of"],
                "listing": row["listing_id"],
                "revision": row["revision"],
                "view": q["view"],
            }
            observed[point["listing"]] = point["ms"]
            proof = mac(key, digest([VERSION, commit, point]))
            db.execute(
                "INSERT OR IGNORE INTO points VALUES(?,?,?,?,?)",
                (
                    point["listing"],
                    point["as_of"],
                    point["frame"],
                    json.dumps(point),
                    proof,
                ),
            )

    return observed


def heartbeat(root, kind, mandate, **fields):
    path = root / f"observer-{kind}.json"
    tmp = path.with_suffix(".tmp")
    tmp.write_text(
        json.dumps(dict(stamp=time.time_ns() // 1000000, mandate=mandate, **fields))
    )
    tmp.replace(path)


def preserve(db, archive, job, key, commit, until):
    """Only the decision's listing enters the private cache. Resume at a committed segment."""
    from bt.institutional.arm_a_archive import pack

    name = job["answer"]["listing"]
    decision = job["decision_id"]
    last = db.execute(
        "SELECT max(last) FROM segments WHERE decision=?", (decision,)
    ).fetchone()[0]
    start = job["start"] if last is None else last + 1
    while start <= until:
        stop = min(until, start + 299999)
        points = list(archive.points(name, start, stop))
        proof = mac(
            key,
            digest(
                ["reflection-segment-v1", commit, decision, name, start, stop, points]
            ),
        )
        with db:
            db.execute(
                "INSERT INTO segments VALUES(?,?,?,?,?)",
                (
                    decision,
                    start,
                    stop,
                    pack(json.dumps(points, separators=(",", ":")).encode()),
                    proof,
                ),
            )
        start = stop + 1


def observations(db, job, key, commit):
    if job["phase"] == "daily":
        return
    seen = set()
    for raw, proof in db.execute(
        "SELECT sample,proof FROM points WHERE listing=? AND stamp BETWEEN ? AND ?",
        (job["answer"]["listing"], job["start"], job["due"]),
    ):
        point = json.loads(raw)
        if not hmac.compare_digest(proof, mac(key, digest([VERSION, commit, point]))):
            raise ValueError("invalid cached market evidence")
        seen.add(point["frame"])
        yield point
    if not job.get("decision_id"):
        return
    decision = job["decision_id"]
    name = job["answer"]["listing"]
    cursor = job["start"]
    for start, stop, body, proof in db.execute(
        "SELECT first,last,body,proof FROM segments WHERE decision=? AND first<=? ORDER BY first",
        (decision, job["due"]),
    ):
        from bt.institutional.arm_a_archive import unpack

        points = json.loads(unpack(body))
        if cursor != start or not hmac.compare_digest(
            proof,
            mac(
                key,
                digest(
                    [
                        "reflection-segment-v1",
                        commit,
                        decision,
                        name,
                        start,
                        stop,
                        points,
                    ]
                ),
            ),
        ):
            raise ValueError("broken assessment path")
        cursor = stop + 1
        for point in points:
            if point["frame"] not in seen and point["as_of"] <= job["due"]:
                yield point


def reconcile(book, events):
    if not events:
        return
    with closing(sqlite3.connect(book.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        for event in events:
            row = db.execute(
                "SELECT payload,proof FROM paper_events JOIN paper_ack USING(event) WHERE event=?",
                (event["event_id"],),
            ).fetchone()
            if not row or not row[1] or json.loads(row[0]) != event:
                raise ValueError("VM1/VM2 paper reconciliation pending")


def cycle(client, db, agent, mandate, key, feed, commit, book):
    endpoint = f"/v1/arm-a/{agent}/session/reflections?mandate={mandate}"

    def headers(kind, body):
        return {
            "X-Arm-Signature": mac(key, digest([VERSION, agent, mandate, kind, body]))
        }

    healthy = True

    def drain():
        nonlocal healthy
        for token, raw in db.execute("SELECT token,payload FROM spool").fetchall():
            body = json.loads(raw)
            response = client.post(
                endpoint,
                json=body,
                headers=headers(
                    "assess_failed" if "failure" in body else "assessment", body
                ),
            )
            # A concurrent correction supersedes stale work. Re-read the canonical queue.
            if response.status_code != 409:
                response.raise_for_status()
                if response.json()["body"] != body:
                    raise ValueError("wrong receipt")
            else:
                healthy = False
                print("assessment conflict; refreshing", token, flush=True)
            with db:
                db.execute("DELETE FROM spool WHERE token=?", (token,))

    drain()
    archive = storage.archive() if storage.enabled() else None
    if archive:
        checkpoint = archive.status()["last"]
        if checkpoint is None:
            raise ValueError("empty reflection archive")
        reader = mac(key, digest(["reader-v1", agent, mandate]))
        archive.acknowledge(reader, 0)
    work = (
        client.get(
            endpoint + ("&paths=true" if archive else ""),
            headers=headers("work", {"paths": True} if archive else {}),
        )
        .raise_for_status()
        .json()
    )
    if archive:
        if (
            not isinstance(work, dict)
            or work.get("agent") != agent
            or work.get("mandate") != mandate
            or not isinstance(work.get("work"), list)
            or type(work.get("retire")) is not bool
        ):
            raise ValueError("unbound observation queue")
        retire = work["retire"]
        work = work["work"]
        if retire and work:
            raise ValueError("pending reflection evidence")
    for item in work:
        j = item["job"]
        if (
            j["schema"] != VERSION
            or j["mandate"] != mandate
            or j["agent_id"] != agent
            or digest(j) != item["input_digest"]
        ):
            raise ValueError("unbound reflection job")
        if archive and j["phase"] != "daily":
            preserve(
                db,
                archive,
                j,
                feed,
                commit,
                checkpoint if item["tracking"] else min(checkpoint, j["due"]),
            )
            if item["capture_only"]:
                continue
        if (
            not archive
            and item.get("terminal_only")
            and not db.execute(
                "SELECT 1 FROM points WHERE listing=? AND stamp BETWEEN ? AND ? LIMIT 1",
                (j["answer"]["listing"], j["due"] - j["age"], j["due"]),
            ).fetchone()
        ):
            continue
        try:
            reconcile(book, j["events"])
            report = assess(j, observations(db, j, feed, commit))
        except (ValueError, ArithmeticError, sqlite3.Error) as exc:
            healthy = False
            print("assessment pending", j["subject"], type(exc).__name__, flush=True)
            if item.get("terminal_only"):
                continue
            payload = {
                "failure": "arithmetic"
                if isinstance(exc, ArithmeticError)
                else "local_storage"
                if isinstance(exc, sqlite3.Error)
                else "reconciliation_or_evidence"
            }
        else:
            if item.get("terminal_only") and not report.get("terminal_frame"):
                continue
            payload = {"report": report}
        body = dict(
            subject=j["subject"],
            previous=item["previous"],
            input_digest=item["input_digest"],
            **payload,
        )
        with db:
            db.execute(
                "INSERT OR IGNORE INTO spool VALUES(?,?)",
                (digest(body), json.dumps(body)),
            )
    drain()
    if archive and healthy:
        if retire:
            with closing(archive.connect()) as shared, shared:
                shared.execute("DELETE FROM readers WHERE id=?", (reader,))
        else:
            archive.acknowledge(reader, checkpoint)
    return healthy


def main():
    os.umask(0o077)
    env = os.environ
    root = Path(env["ARM_A_PAPER_ROOT"])
    path = Path(env["ARM_A_REFLECTION_DB"])
    feed = Path(env["ARM_A_SIGNING_KEY_FILE"]).read_bytes().strip()
    key = Path(env["ARM_A_REFLECTION_KEY_FILE"]).read_bytes().strip()
    commit = env["ARM_A_BULLETPROOF_COMMIT"]
    url = env["ARM_A_REFLECTION_URL"]
    if not url.startswith("https://"):
        raise ValueError("HTTPS required")

    frame = Path(env.get("ARM_A_SHARED_FRAME", root / "frame.json"))
    mandate = env["ARM_A_REFLECTION_MANDATE"]

    def watch():
        with closing(sqlite3.connect(path)) as cache:
            last = None
            while True:
                try:
                    stamp = frame.stat().st_mtime_ns
                    if stamp != last:
                        if shutil.disk_usage(path.parent).free < 20 * 1024**3:
                            raise OSError("preserve the paper protection reserve")
                        quotes = capture(cache, frame, feed, commit)
                        heartbeat(root, "feed", mandate, quotes=quotes)
                        last = stamp
                except (OSError, ValueError, sqlite3.Error) as exc:
                    print("observation unavailable", type(exc).__name__, flush=True)
                    time.sleep(2)
                time.sleep(0.5)

    with (
        closing(sqlite3.connect(path)) as db,
        httpx.Client(
            base_url=url,
            verify=ssl.create_default_context(cafile=env["SSL_CERT_FILE"]),
            timeout=30,
            trust_env=False,
        ) as client,
    ):
        initialize(db)
        thread = threading.Thread(target=watch, daemon=True)
        thread.start()
        for file in (root / "evidence").glob("*.json*"):
            if file.suffix in (".json", ".gz"):
                try:
                    capture(db, file, feed, commit)
                except (ValueError, OSError, KeyError) as exc:
                    print("archive evidence rejected", type(exc).__name__, flush=True)
        while thread.is_alive():
            try:
                synced = cycle(
                    client,
                    db,
                    env["ARM_A_AGENT_ID"],
                    env["ARM_A_REFLECTION_MANDATE"],
                    key,
                    feed,
                    commit,
                    Path(env["ARM_A_RESERVATION_DB"]),
                )
                if synced:
                    heartbeat(root, "sync", mandate)
                else:
                    (root / "observer-sync.json").unlink(missing_ok=True)
            except (httpx.HTTPError, sqlite3.Error, ValueError, OSError) as exc:
                print("assessment sync pending", type(exc).__name__, flush=True)
            time.sleep(15)
        raise RuntimeError("observation thread stopped")


if __name__ == "__main__":
    main()
