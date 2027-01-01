"""VM1 live public feed, independent timer, and bounded paper decision runner.

Each role is a separate supervised process. No private exchange adapter.
"""

import arm_a_storage as storage
import sqlite3
import fcntl
import gzip
import json
import os
import shutil
import ssl
import subprocess
import sys
import threading
import time
from decimal import Decimal as D
from pathlib import Path
from uuid import uuid4

import httpx
from bt.institutional import arm_a_competency as competency
from bt.institutional.arm_a_execution import PaperBook, check_drift, transaction
from bt.institutional.arm_a_qualification import member
from bt.institutional.arm_a_risk import decision_intent, paper_risk_receipt
from bt.institutional.receipt import digest
from disc010_publish import atomic_json

BASE = "/v1/arm-a/pilot/"
FRAME = Path("frame.json")
STOP = Path("STOP")
ARCHIVE = Path("evidence")


def now():
    return time.time_ns() // 1000000


def read(p):
    return json.loads(Path(p).read_bytes())


def write(path, obj):
    path = Path(path)
    tmp = path.with_suffix(f".{os.getpid()}.{threading.get_ident()}.tmp")
    tmp.write_text(json.dumps(obj, separators=(",", ":")))
    tmp.replace(path)


def recent(path, max_age=1600):
    try:
        data = read(path)
        if 0 <= now() - data["stamp"] <= max_age:
            return data
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return {}


def keys():
    return {
        k.lower(): Path(
            os.environ["ARM_A_" + ("SIGNING" if k == "FEED" else k) + "_KEY_FILE"]
        )
        .read_bytes()
        .strip()
        for k in ("RISK", "FEED", "EXPERIMENT", "EXECUTION", "AUTHORITY")
    }


def isolated_paths(config):
    """Every fleet service has a private state root. Only market input is shared."""
    if not os.getenv("ARM_A_SHARED_FRAME"):
        return
    root = Path.cwd().resolve()
    if root.name != config["contract"]["agent_id"]:
        raise ValueError("Wrong agent directory")
    for key in ("ARM_A_RESERVATION_DB", "ARM_A_DECISION_SPOOL", "SWARM_CODEX_HOME"):
        path = Path(os.environ[key]).resolve()
        if root not in path.parents:
            raise ValueError("Foreign agent state")
    if root in Path(os.environ["ARM_A_SHARED_FRAME"]).resolve().parents:
        raise ValueError("Shared input must be outside agent state")


def open_book():
    config = read("experiment.json")
    isolated_paths(config)
    if (
        config["policy"]["source_commit"] != pinned_commit()
        or digest(config["contract"]) != os.environ["ARM_A_PILOT_DIGEST"]
    ):
        raise ValueError("Unpinned release")
    return PaperBook(Path(os.environ["ARM_A_RESERVATION_DB"]), keys=keys(), **config)


def pinned_commit():
    commit = os.environ["ARM_A_BULLETPROOF_COMMIT"]
    root = Path(os.environ["BT_ROOT"])
    if subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=root, text=True
    ).strip() != commit or subprocess.check_output(
        [
            "git",
            "status",
            "--porcelain",
            "--",
            "src/bt",
            "scripts/arm_a_coverage.py",
        ],
        cwd=root,
    ):
        raise ValueError("Unpinned release")
    return commit


def head(book):
    with transaction(book.path) as db:
        return book._head(db)


def exposed(state):
    return bool(
        state.get("book", {}).get("legs")
        or D(state.get("quantity", "0"))
        or D(state.get("remaining", "0"))
    )


def feed_required(status, state):
    """Quote monitoring is independent of the model budget and survives open risk."""
    return exposed(state) or bool(
        status["active"]
        and status["action"] == "start"
        and status["storage"]
        and not state.get("halt")
        and not STOP.exists()
    )


def observer_ready(book, listing=None):
    """New flat fleet decisions need both authenticated data and a working VM2 queue."""
    if not os.getenv("ARM_A_SHARED_FRAME"):
        return True
    age = book.terms["max_quote_age_ms"]
    feed = recent("observer-feed.json", age)
    sync = recent("observer-sync.json", 45000)
    if feed.get("mandate") != book.mandate or sync.get("mandate") != book.mandate:
        return False
    quotes = feed.get("quotes")
    if not isinstance(quotes, dict):
        return False
    stamp = now()
    symbols = book.terms["bybit_linear_perpetual"]
    covered = {
        "bybit:linear:" + s
        for s in symbols
        if type(quotes.get("bybit:linear:" + s)) is int
        and 0 <= stamp - quotes["bybit:linear:" + s] <= age
    }
    return len(covered) >= min(10, len(symbols)) and (not listing or listing in covered)


def wake_available(status, limit):
    return 0 <= status.get("calls", limit) < limit


def remember(frame):
    ref = frame["receipt"]["receipt_digest"]
    if frame["receipt"]["milestone"] == "ARM-A-002":
        if storage.enabled():
            return storage.archive().put(frame, pin=True)
        path = ARCHIVE / (ref + ".json.gz")
        # Only public signed frames are deduplicated. Private receipts, risk,
        # account state and decision spools remain in the individual book.
        shared = os.getenv("ARM_A_PUBLIC_ARCHIVE")
        if shared:
            from bt.institutional.receipt import is_sha256

            if not is_sha256(ref):
                raise ValueError("invalid public reference")
            folder = Path(shared) / ref[:2]
            folder.mkdir(parents=True, exist_ok=True, mode=0o700)
            path = folder / path.name
        if not path.exists():
            tmp = path.with_suffix(f".{os.getpid()}.{threading.get_ident()}.tmp")
            tmp.write_bytes(
                gzip.compress(
                    json.dumps(frame, separators=(",", ":")).encode(), compresslevel=1
                )
            )
            tmp.replace(path)
    else:
        path = ARCHIVE / (ref + ".json")
        if not path.exists():
            write(path, frame)
    return ref


def archived_frame(ref):
    from bt.institutional.receipt import is_sha256

    if not is_sha256(ref):
        if (
            not storage.enabled()
            and isinstance(ref, str)
            and ref.isalnum()
            and len(ref) <= 64
        ):
            return read(ARCHIVE / (ref + ".json"))
        raise ValueError("invalid public reference")
    if storage.enabled():
        try:
            return storage.archive().read(ref)
        except FileNotFoundError:
            pass  # Legacy gzip or emergency capture.
    path = ARCHIVE / (ref + ".json.gz")
    shared = os.getenv("ARM_A_PUBLIC_ARCHIVE")
    if not path.exists() and shared:
        path = Path(shared) / ref[:2] / path.name
    packet = (
        json.loads(gzip.decompress(path.read_bytes()))
        if path.exists()
        else read(ARCHIVE / (ref + ".json"))
    )
    if storage.enabled():
        from bt.institutional.arm_a_risk import verify_frame

        vault = storage.archive()
        verify_frame(packet, vault.key, vault.commit)
        if packet["receipt"]["receipt_digest"] != ref:
            raise ValueError("misbound legacy frame")
    return packet


def feed_stamp(book, state, frame, listing):
    """Keep fresh protective depth available even if the selected leg is stale."""
    at = now()
    names = dict.fromkeys(
        [listing]
        + [v["listing"] for v in state.get("book", {}).get("legs", {}).values()]
    )
    for name in names:
        try:
            return book._quote(frame, at, name)[0]
        except (ValueError, KeyError, TypeError, ArithmeticError):
            continue
    raise ValueError("stale")


def feed(book):
    from arm_a_coverage import run, vps1

    def emit(frame):
        if not recent("health.json", 3000).get("feed") and not exposed(head(book)):
            raise InterruptedError
        try:
            state = head(book)
            listing = state["listing"] if exposed(state) else None
            if not listing and len(book.symbols) > 8:
                listing = max(
                    (
                        r
                        for r in frame["receipt"]["result"]["rows"]
                        if r["listing_id"] in book.terms_listings
                        and r["stream"] == "subscribed"
                        and r["state"] == "fresh"
                    ),
                    key=lambda r: r["quote"]["exchange_time"],
                )["listing_id"]
            stamp = feed_stamp(book, state, frame, listing)
        except (ValueError, KeyError, TypeError, ArithmeticError):
            return
        write(FRAME, frame)
        write("quote.json", {"stamp": stamp})

    shared = os.getenv("ARM_A_SHARED_FRAME")
    previous = None
    while True:
        if shared:
            try:
                stamp = Path(shared).stat().st_mtime_ns
                if stamp != previous:
                    emit(read(shared))
                    previous = stamp
            except (OSError, ValueError):
                pass
            time.sleep(0.1)
            continue
        if recent("health.json", 3000).get("feed") or exposed(head(book)):
            try:
                with vps1() as tunnel:
                    run(
                        tunnel,
                        book.keys["feed"],
                        book.policy["source_commit"],
                        book.terms["bybit_linear_perpetual"],
                        emit,
                    )
            except InterruptedError:
                pass
            except Exception as exc:  # noqa: BLE001 - isolate role failures and report only the category
                print("feed reconnect", type(exc).__name__, flush=True)
                time.sleep(3)
        time.sleep(0.4)


def qualification(book):
    revision = book.exp.get("competency_revision")
    if not revision:
        return read("exam.json")
    return {
        "competency": read(Path("competency") / (revision + ".json"))["competency"],
        "validation": read("spec-validation.json"),
    }


def watchdog_qualification(book):
    if book.exp.get("competency_revision"):
        try:
            return qualification(book)
        except (ValueError, OSError, KeyError, TypeError):
            return None


def qualification_health(book):
    revision = book.exp.get("competency_revision")
    if not revision:
        return {}
    status = {"competency_ok": False, "specs_until": 0}
    try:
        cert = read(Path("competency") / (revision + ".json"))["competency"]
        competency.verify_certificate(
            cert, book.agent, book.terms, now(), book.keys["risk"]
        )
        status["competency_ok"] = True
        status["specs_until"] = book.validation_expiry(qualification(book), now())
    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
        ArithmeticError,
        AttributeError,
        OverflowError,
    ):
        pass
    return status


def validate_specs(book, feed):
    lease = competency.refresh(
        feed, book.env, book.symbols, book.mandate, now, book.keys["feed"]
    )
    save_validation(lease)


def save_validation(lease):
    write(ARCHIVE / (digest(lease) + ".spec"), lease)
    write("spec-validation.json", lease)


def monitor_specs(book):
    from datetime import datetime

    from bt.institutional.arm_a_transport import vps1

    shared = os.getenv("ARM_A_SHARED_FRAME")
    path = Path(shared).with_suffix(".specs") if shared else None
    previous = None
    start = int(datetime.fromisoformat(book.terms["start"]).timestamp() * 1000)
    while True:
        if now() < start - competency.REFRESH_MS or now() >= book.end:
            time.sleep(5)
            continue
        try:
            if path:
                stamp = path.stat().st_mtime_ns
                if stamp != previous:
                    lease = competency.validate_snapshot(
                        read(path),
                        book.env,
                        book.symbols,
                        book.mandate,
                        now,
                        book.keys["feed"],
                        partial=len(book.symbols) > 8,
                    )
                    save_validation(lease)
                    previous = stamp
            else:
                with vps1() as tunnel:
                    validate_specs(book, tunnel)
        except Exception as exc:  # noqa: BLE001 - revoke on any transport or rule failure
            write("spec-validation.json", {"blocked": True, "stamp": now()})
            print("Public specification check blocked", describe(exc), flush=True)
            previous = None
            time.sleep(5 if path else 30)
        else:
            time.sleep(1 if path else competency.REFRESH_MS / 1000)


def watch(book):
    frame = None
    last = None
    while True:
        h = recent("health.json")
        state = head(book)
        if exposed(state):
            try:
                key = FRAME.stat().st_mtime_ns
                if key != last:
                    frame = read(FRAME)
                    try:
                        remember(frame)
                    except (OSError, ValueError, sqlite3.Error, ImportError):
                        # The independent watchdog must still see the market.
                        h["quota_ok"] = False
                        try:
                            from bt.institutional.receipt import is_sha256

                            ref = frame["receipt"]["receipt_digest"]
                            if is_sha256(ref):
                                write(ARCHIVE / (ref + ".json"), frame)
                        except OSError:
                            pass
                    else:
                        last = key
            except (OSError, ValueError):
                frame = None
            pause_cancel = (
                h.get("action") == "pause"
                and D(state["remaining"])
                and not state["protecting"]
            )
            book.tick(
                now(),
                **(
                    {"pool_factor": h.get("pool_factor", 0)}
                    if getattr(book, "pool", None)
                    else {}
                ),
                frame=frame,
                connected=bool(recent("quote.json", 5000)),
                quota_ok=h.get("quota_ok"),
                qualification=watchdog_qualification(book),
                journal_ok=h.get("journal_ok"),
                manual_stop=bool(
                    STOP.exists() or pause_cancel or h.get("action") == "drain"
                ),
            )
        write("watch.json", {"stamp": now()})
        time.sleep(0.1)


def rejection(exc):
    if isinstance(exc, httpx.HTTPStatusError):
        try:
            detail = exc.response.json()["detail"]
            return {
                "Market moved outside decision tolerance": "drift",
                "Fresh post-decision observation required": "stale",
                "Observation superseded": "superseded",
                "Pilot is not ready": "not_ready",
                "Control changed during decision": "control_changed",
                "Decision already bound": "bound",
                "Current committed order decision required": "decision_invalid",
                "VPS1 coverage degraded. Require a fresh complete observation.": "coverage",
                "Observation rejected": "coverage",
            }.get(detail, "http_error")
        except (KeyError, TypeError, ValueError):
            return "http_error"
    if isinstance(exc, httpx.TimeoutException):
        return "transport_timeout"
    if isinstance(exc, httpx.TransportError):
        return "transport_error"
    if isinstance(exc, TimeoutError):
        return "quote_timeout"
    if isinstance(exc, OSError):
        return "storage_error"
    if isinstance(exc, (ValueError, KeyError, ArithmeticError, TypeError)):
        code = str(exc)
        if code in {
            "control_changed",
            "account_changed",
            "stale",
            "drift",
            "dislocated_market",
            "invalid_depth",
            "invalid_tick",
            "thin_depth",
            "unqualified_symbol",
            "qualification_expired",
            "qualification_mismatch",
            "unrepresentable_target",
            "no_permitted_lot",
            "deadline",
            "rules_changed",
            "risk_changed",
        }:
            return code
        return {
            "invalid depth": "invalid_depth",
            "Account changed during decision": "account_changed",
            "Reflection unavailable before entry": "observer_unavailable",
            "Grant mismatch": "grant_mismatch",
            "insufficient fresh coverage": "coverage",
            "position_mismatch": "account_changed",
            "unreconciled book": "account_changed",
            "pending risk": "risk_changed",
        }.get(code, "invalid_input")
    return "internal_error"


def actionable(record):
    return record.get("status") == "journaled" and (record.get("answer") or {}).get(
        "action"
    ) in ("enter", "resize", "exit")


def describe(exc):
    if isinstance(exc, httpx.HTTPStatusError):
        return f"HTTP {exc.response.status_code}"
    return type(exc).__name__


def account_fields(book, proof, state):
    terms = book.terms
    pnl = proof["equity_cents"] - int(book.endowment * 100)
    loss = max(0, int(D(state["peak"]) * 100) - pnl)
    daily = loss
    if proof.get("margin_book"):
        daily = max(
            0, int(D(proof["margin_book"]["anchor"]) * 100) - proof["equity_cents"]
        )
    return {
        "remaining_exposure_cents": max(
            0,
            terms["max_exposure_usdt_cents"]
            - (
                int(D(proof["margin_book"]["gross"]) * 100)
                if proof.get("margin_book")
                else sum(map(abs, proof["positions"].values()))
            ),
        ),
        "remaining_daily_loss_cents": max(
            0, terms["daily_drawdown_usdt_cents"] - daily
        ),
        "remaining_total_loss_cents": max(0, terms["total_drawdown_usdt_cents"] - loss),
    }


def risk_context(book, state, frame, proof, grant):
    risk = book.terms["paper_risk"]
    loss = max(D(0), book.endowment + D(state["peak"]) - D(proof["equity_cents"]) / 100)
    account = {
        "portfolio": risk["portfolio"],
        "mode": "cross_one_way",
        "as_of": proof["as_of_ms"],
        "version": state["sequence"] + 1,
        "journal_confirmed": True,
        "reconciled": True,
        "connector_ok": True,
        "exit_rejected": False,
        "kill": False,
        "incidents": 0,
        "orders": 0,
        "equity": str(D(proof["equity_cents"]) / 100),
        "daily_loss": str(loss),
        "rolling_drawdown": str(loss),
        "quantity": state["quantity"],
        "other_gross": "0",
        "pending_gross": "0",
        "pending_exit_quantity": "0",
        "symbol": grant["listing"].split(":")[-1]
        if "listing" in grant
        else book.terms["bybit_linear_perpetual"][0],
    }
    if grant.get("side"):
        account["mode"] = "cross_" + book.terms["experiment"]["positions"]["mode"]
        account["daily_loss"] = str(
            max(D(0), D(proof["margin_book"]["anchor"]) - D(account["equity"]))
        )
        listing = "bybit:linear:" + account["symbol"]
        account["quantity"] = (
            proof["margin_book"]["legs"]
            .get(listing + "/" + grant["side"], {})
            .get("quantity", "0")
        )
        mark = next(
            r["quote"]["view"]["markPrice"]
            for r in frame["receipt"]["result"]["rows"]
            if r["listing_id"] == listing
        )
        account["other_gross"] = str(
            D(proof["margin_book"]["gross"]) - abs(D(mark) * D(account["quantity"]))
        )
    return {
        "environment": book.env,
        "exam": qualification(book),
        "account": account,
        "frame": frame,
        "commit": book.policy["source_commit"],
        "expected_version": account["version"],
        "received_ms": now(),
        **{k: grant[k] for k in ("parent", "episode", "deadline_ms")},
    }


def conditions(original, frame, listing):
    """VM1 observation diagnostics. Never gate an execution on telemetry."""
    try:
        from statistics import stdev

        def row(f):
            return next(
                r for r in f["receipt"]["result"]["rows"] if r["listing_id"] == listing
            )

        old = row(original)
        x = old["quote"]["view"]
        y = row(frame)["quote"]["view"]
        drift = max(abs(D(y[k]) / D(x[k]) - 1) for k in ("bid", "ask", "markPrice"))
        depth = min(D(x[s]) * D(x[s + "_size"]) for s in ("bid", "ask"))
        end = original["receipt"]["result"]["as_of"] // 60000
        bars = [b for b in old.get("bars", []) if end - 5 <= b[0] < end]
        sigma = None
        if [v[0] for v in bars] == list(range(end - 5, end)):
            sigma = round(
                stdev([D(v[4]) / D(u[4]) - 1 for u, v in zip(bars, bars[1:])])
                * 10000000
            )
        metrics = dict(
            depth_cents=int(depth * 100),
            sigma_millibp=sigma,
            drift_millibp=round(drift * 10000000),
        )
        if all(x is None or 0 <= x <= 10**12 for x in metrics.values()):
            return dict(
                metrics,
                observation=original["receipt"]["receipt_digest"],
                refreshed=frame["receipt"]["receipt_digest"],
            )
    except (
        ArithmeticError,
        TypeError,
        KeyError,
        ValueError,
        IndexError,
        StopIteration,
    ):
        return None


def collect_depth(book, requests, market, deadline):
    """Bounded public-only fetch outside the decision and protection threads."""
    from bt.institutional.arm_a_transport import vps1

    need = {i["listing"] for i in requests if i["method"] == "depth"}
    rows = {
        r["listing_id"]: r
        for r in market["rows"]
        if r["listing_id"] in need
        and r["product"] == "linear_usdt_perpetual"
        and r["status"] == "Trading"
    }
    if not rows or len(rows) > 4:
        return
    try:
        with vps1() as feed:
            for name, row in rows.items():
                if STOP.exists() or now() > deadline or head(book)["halt"]:
                    return
                result = feed.get(
                    "/v5/market/orderbook",
                    dict(symbol=row["symbol"], category="linear", limit=50),
                )
                data = dict(received=now(), revision=row["revision"], raw=result)
                write(ARCHIVE / (digest(data) + ".depth"), data)
                write(ARCHIVE / (digest([book.mandate, name]) + ".latest"), data)
    except (ValueError, ArithmeticError, KeyError, OSError, subprocess.SubprocessError):
        return


def observed_depth(book, requests):
    evidence = {}
    for item in requests:
        if item["method"] == "depth":
            name = item["listing"]
            try:
                data = read(ARCHIVE / (digest([book.mandate, name]) + ".latest"))
                if data == read(ARCHIVE / (digest(data) + ".depth")):
                    evidence[name] = data
            except (ValueError, OSError):
                pass
    return evidence


class Runner:
    def __init__(self, book, client):
        self.book = book
        self.c = client
        self.status = {}
        self.journal_at = 0
        self.pending = 0
        self.fault = ""
        self.sync_fault = ""
        self.decision = "idle"
        self.decision_lock = threading.Lock()
        self.spool = Path(os.environ["ARM_A_DECISION_SPOOL"])
        self.acked = set()
        self.session = read("confirmation.json")["roster"]["session_id"]

    def post(self, path, payload):
        return self.c.post(BASE + path, json=payload).raise_for_status().json()

    def publish(self, packet):
        doc = packet["receipt"]
        ref = doc["receipt_digest"]
        if ref in self.acked:
            return
        name = "arm-a-coverage" if doc["milestone"] == "ARM-A-002" else "arm-a-risk"
        result = self.post("evidence", packet | {"registered_by": name})
        if result["digest"] != ref:
            raise ValueError("Unrelated evidence")
        self.acked.add(ref)

    def trace(self, record, stage, reason, times, status=None, market=None):
        from arm_a_decide import envelope

        key = Path(os.environ["ARM_A_DECISION_KEY_FILE"]).read_bytes().strip()
        body = {
            "mandate": self.book.mandate,
            "decision": record["event_id"],
            "observed_ms": now(),
            "stage": stage,
            "reason": reason,
            "times": times,
            **({"conditions": market} if market else {}),
            "http_status": status,
        }
        path = self.spool / self.book.agent / (record["parent_event_id"] + ".attempt")
        atomic_json(path, envelope(self.book.agent, "attempt", body, key))

    def sync_attempts(self):
        from arm_a_decide import send

        directory = self.spool / self.book.agent
        for path in directory.glob("*.attempt"):
            packet = read(path)
            result = send(self.c, self.book.agent, "attempt", packet)
            if result["parent_event_id"] != packet["json"]["decision"]:
                raise ValueError("Unrelated attempt acknowledgement")
            path.replace(path.with_suffix(".sent"))

    def recover_attempts(self):
        # Never re-execute a decision on restart or after a lost finish response.
        for path in (self.spool / self.book.agent).glob("*.ack"):
            if (
                path.with_suffix(".attempt").exists()
                or path.with_suffix(".sent").exists()
            ):
                continue
            record = read(path)
            if actionable(record) and record["mandate"] == self.book.mandate:
                self.trace(record, "control", "interrupted", {})

    def journal(self):
        from arm_a_decide import flush
        from arm_a_publish import publish_execution

        while True:
            try:
                for path in (self.spool / self.book.agent).glob("*.json"):
                    if not path.with_suffix(
                        ".ack"
                    ).exists() and self.decision_lock.acquire(blocking=False):
                        try:
                            if not path.with_suffix(".ack").exists():
                                record = flush(self.c, self.book.agent, path)
                                write(path.with_suffix(".ack"), record)
                                if actionable(record):
                                    self.trace(record, "control", "interrupted", {})
                        finally:
                            self.decision_lock.release()
                packets = list(self.book.pending())
                directory = self.spool / self.book.agent
                self.pending = len(packets) + sum(
                    1 for _ in directory.glob("*.attempt")
                )
                if not self.decision_lock.locked():
                    self.pending += sum(
                        not p.with_suffix(".ack").exists()
                        for p in directory.glob("*.json")
                    )
                for packet in packets:
                    e = packet["event"]
                    self.publish(read(ARCHIVE / (e["risk"] + ".json")))
                    if e["frame"]:
                        self.publish(archived_frame(e["frame"]))
                    ack = publish_execution(self.c, packet)
                    self.book.acknowledge(
                        ack["event_id"],
                        ack["proof"],
                        **({"pool_ack": ack.get("pool_ack")} if self.book.pool else {}),
                    )
                    self.pending -= 1
                    self.journal_at = now()
                self.sync_attempts()
                self.pending = 0
                self.sync_fault = ""
                self.journal_at = now()
            except Exception as exc:  # noqa: BLE001 - isolate role failures and report only the category
                self.sync_fault = "journal " + describe(exc)
                print(self.sync_fault, flush=True)
                time.sleep(1)
            time.sleep(0.2)

    def permitted(self):
        s = self.status
        return (
            s.get("action") == "start"
            and s.get("active")
            and s.get("capacity")
            and s.get("storage")
            and 0 <= now() - s.get("at", 0) < 1600
            and recent("watch.json")
            and 0 <= now() - self.journal_at < 1600
            and not self.sync_fault
            and not STOP.exists()
        )

    def refresh(self, record, previous, timing, revision, times=None):
        finished = record["finished_ms"]
        until = min(finished + timing["execution_ms"], record["answer"]["expires_ms"])
        while (
            now() < until and self.permitted() and self.status["revision"] == revision
        ):
            frame = read(FRAME)
            try:
                stamp, _ = self.book._quote(frame, now(), record["answer"]["listing"])
            except ValueError as exc:
                if str(exc) != "stale":
                    raise
                time.sleep(0.05)
                continue
            if stamp <= finished:
                time.sleep(0.05)
                continue
            state = self.book.reconcile()
            if any(
                state.get(k) != previous.get(k)
                for k in ("quantity", "remaining", "entry", "net", "episode")
            ):
                raise ValueError("Account changed during decision")
            if (not exposed(state) or "book" in state) and not observer_ready(
                self.book, record["answer"]["listing"]
            ):
                raise ValueError("Reflection unavailable before entry")
            proof = self.book.preflight(frame, qualification(self.book), now())
            remember(frame)
            if times is None:
                self.publish(frame)
            else:
                times.update(quote=stamp, validated=now())
            return state, frame, proof
        if times is not None and (
            not self.permitted() or self.status["revision"] != revision
        ):
            raise ValueError("control_changed")
        raise TimeoutError("Post-decision quote unavailable")

    def decide(self):
        from arm_a_decide import run

        b = self.book
        state = b.reconcile()
        if state["halt"]:
            return
        timing = b.terms["experiment"].get("timing")
        revision = self.status["revision"]
        self.decision = "preflight"
        frame = read(FRAME)
        proof = b.preflight(frame, qualification(b), now())
        basket = b.terms["experiment"].get("flat_scan_seconds")
        if proof["qualified_until"] - now() < (2950 if basket else 3600):
            return
        ref = remember(frame)
        body = {
            "observation": frame | {"registered_by": "arm-a-coverage"},
            "watch": {
                "mandate": b.mandate,
                "positions": list(proof["positions"]),
                **(
                    {"eligible_listings": proof["eligible_listings"]}
                    if "eligible_listings" in proof
                    else {}
                ),
                "horizon_ms": (
                    timing["horizon_seconds"] if timing else b.terms["review_seconds"]
                )
                * 1000,
                "view": "all",
            },
        }
        payload = gzip.compress(
            json.dumps(body, separators=(",", ":")).encode(), compresslevel=1
        )
        if not self.permitted() or proof["qualified_until"] - now() < (
            2600 if basket else 3000
        ):
            return
        event = (
            self.c.post(
                BASE + "wake",
                content=payload,
                headers={"Content-Type": "application/octet-stream"},
            )
            .raise_for_status()
            .json()
        )
        if event["digest"] != ref or event["receipt"] != ref:
            raise ValueError("Unrelated frame")
        self.acked.add(ref)
        if event["status"] != "review":
            self.decision = "waiting"
            return
        episode = state["episode"] if D(state["quantity"]) else str(uuid4())
        account = (
            proof
            | account_fields(b, proof, state)
            | {
                "mandate": b.mandate,
                "wake": event["wake"],
                "session_id": self.session,
                "episode_id": episode,
                "environment": b.terms["paper_risk"]["environment"],
                "portfolio": b.portfolio,
                "reconciled": True,
            }
        )
        if b.exp.get("observation"):
            from bt.institutional.arm_a_investigation import investigate

            account["findings"] = investigate(
                frame["receipt"]["result"],
                ref,
                event["investigations"],
                set(b.terms_listings),
                deadline=time.monotonic()
                + max(0, min(0.6, (proof["qualified_until"] - now() - 1200) / 1000)),
                cancelled=lambda: (
                    not self.permitted() or self.status.get("revision") != revision
                ),
                depths=observed_depth(b, event["investigations"]),
            )
        self.decision = "calling"
        with self.decision_lock:
            record = run(
                self.c,
                self.spool,
                b.agent,
                account,
                Path(os.environ["ARM_A_DECISION_KEY_FILE"]).read_bytes().strip(),
            )
            write(self.spool / b.agent / (record["parent_event_id"] + ".ack"), record)
        self.decision = record["status"]
        print(
            "capture to cutoff ms",
            record["cutoff_ms"] - frame["receipt"]["result"]["as_of"],
            flush=True,
        )
        self.fault = ""
        print("decision", self.decision, record["event_id"], flush=True)
        if actionable(record):
            self.execute(record, state, frame, proof, timing, revision)

    def guard(self, revision, deadline):
        if not self.permitted() or self.status["revision"] != revision:
            raise ValueError("control_changed")
        if now() >= deadline:
            raise ValueError("deadline")

    def validate_market(self, record, original, current, state, timing):
        b = self.book
        listing = record["answer"]["listing"]
        stamp, view = b._quote(current, now(), listing)
        if stamp <= record["finished_ms"]:
            raise ValueError("stale")
        if head(b)["event_id"] != state["event_id"]:
            raise ValueError("account_changed")
        data = original["receipt"]["result"]
        _, anchor = b._validated_quote(data, data["as_of"], listing)
        quantity = state["quantity"]
        if "book" in state:
            quantity = (
                state["book"]["legs"]
                .get(listing + "/" + record["answer"]["opportunity"], {})
                .get("quantity", "0")
            )
        if abs(record["answer"]["target_signed_cents"]) > abs(
            D(quantity) * D(anchor["markPrice"]) * 100
        ):
            check_drift(anchor, view, timing["max_drift_bps"])
            env = member(b.env, listing.split(":")[-1])
            competency.market_check(view, env, b.terms["paper_risk"]["divergence_bps"])
        if b.exp.get("competency_revision"):
            exam = qualification(b)
            b.validation_expiry(exam, now())
            if listing.split(":")[-1] not in exam["validation"]["body"]["evidence"]:
                raise ValueError("unqualified_symbol")
        return stamp

    def execute(self, record, state, original, proof, timing, revision):
        b = self.book
        stage, reason, status, times = "control", "interrupted", None, {}
        frame = original
        deadline = record["answer"]["expires_ms"]
        url = BASE + "grant/" + record["event_id"]
        try:
            self.guard(revision, deadline)
            if original["receipt"]["receipt_digest"] != record["evidence"][0]:
                raise ValueError("Grant mismatch")
            if timing:
                deadline = min(deadline, record["finished_ms"] + timing["execution_ms"])
                self.decision = "revalidating"
                times["refresh"] = now()
                for retry in range(2):
                    stage = "refresh"
                    state, frame, proof = self.refresh(
                        record, state, timing, revision, times
                    )
                    self.validate_market(record, original, frame, state, timing)
                    stage = "grant"
                    payload = gzip.compress(
                        json.dumps(
                            frame | {"registered_by": "arm-a-coverage"},
                            separators=(",", ":"),
                        ).encode(),
                        compresslevel=1,
                    )
                    self.guard(revision, deadline)
                    times["requested"] = now()
                    response = self.c.post(
                        url,
                        content=payload,
                        headers={"Content-Type": "application/octet-stream"},
                        timeout=max(0.001, (deadline - now()) / 1000),
                    )
                    try:
                        grant = response.raise_for_status().json()
                        break
                    except httpx.HTTPStatusError as exc:
                        if retry or rejection(exc) != "superseded":
                            raise
                        times.pop("requested")
            else:
                stage = "grant"
                times["requested"] = now()
                grant = self.c.get(url).raise_for_status().json()
            times["granted"] = now()
            if (
                grant["frame"] != frame["receipt"]["receipt_digest"]
                or grant["proposal"] != read("experiment.json")["contract"]
                or grant["parent"] != record["event_id"]
                or grant["intent_id"] != record["intent_id"]
                or (
                    len(b.symbols) > 1
                    and grant.get("listing") != record["answer"]["listing"]
                )
            ):
                raise ValueError("Grant mismatch")
            self.acked.add(grant["frame"])
            stage = "recheck"
            deadline = min(deadline, grant["deadline_ms"], proof["qualified_until"])
            self.guard(revision, deadline)
            if timing:
                latest = self.validate_market(
                    record, original, read(FRAME), state, timing
                )
                if latest < times["quote"]:
                    raise ValueError("stale")
            ctx = risk_context(b, state, frame, proof, grant)
            intent = decision_intent(grant, ctx)
            times["checked"] = now()
            stage = "risk"
            write(
                ARCHIVE / (intent.intent_id + ".input"),
                {"approval": grant, "context": ctx},
            )
            self.guard(revision, deadline)
            risk = paper_risk_receipt(
                b.path,
                intent=intent,
                context=ctx,
                approval=grant,
                keys=b.keys,
                clock=now,
            )
            times["risk"] = now()
            remember(risk)
            stage = "submit"
            try:
                self.guard(revision, deadline)
            except ValueError:
                # Never leave an accepted reservation unjournaled after a pause.
                # Wait out the signed TTL so submit can only emit expired or veto.
                expiry = risk["receipt"]["result"]["expires_ms"]
                while now() < expiry:
                    time.sleep(0.02)
                b.submit(intent, risk, now(), observation=original)
                times["submitted"] = now()
                raise
            event = b.submit(intent, risk, now(), observation=original)
            times["submitted"] = now()
            reason = event["kind"]
            self.decision = "journaled"
        except Exception as exc:
            reason = rejection(exc)
            if isinstance(exc, httpx.HTTPStatusError):
                status = exc.response.status_code
            if reason in {
                "internal_error",
                "storage_error",
                "invalid_input",
                "transport_error",
                "grant_mismatch",
            }:
                raise
            self.decision = "waiting"
        finally:
            diagnostic = (
                conditions(original, frame, record["answer"]["listing"])
                if "quote" in times and frame is not original
                else None
            )
            self.trace(record, stage, reason, times, status, diagnostic)

    def alert_due(self):
        """Local filter only. VM2 independently evaluates the signed frame before waking."""
        from arm_a_triggers import triggers

        policy = self.book.terms["experiment"].get("observation")
        if not policy or not self.status.get("last_scan"):
            return False
        stamp = FRAME.stat().st_mtime_ns
        if stamp == getattr(self, "checked_frame", None):
            return False
        self.checked_frame = stamp
        frame = read(FRAME)["receipt"]["result"]
        rows = {r["listing_id"]: r for r in frame["rows"]}
        eligible = set(self.book.terms_listings)
        return bool(
            triggers(
                policy,
                self.status.get("board", {}),
                rows,
                eligible,
                now(),
                self.book.terms["max_quote_age_ms"],
            )
        )

    def loop(self):
        next_at = retry_at = 0
        while True:
            time.sleep(0.2)
            if (
                self.permitted()
                and wake_available(self.status, self.book.terms["max_calls"])
                and now() >= retry_at
                and not self.pending
            ):
                basket = self.book.terms["experiment"].get("flat_scan_seconds")
                if not recent("quote.json", 1600 if basket else 850):
                    continue
                state = head(self.book)
                if D(state["remaining"]) or state["halt"]:
                    continue
                allowance = self.status.get("budget")
                if (
                    allowance
                    and not allowance[
                        "review_allowed" if exposed(state) else "flat_allowed"
                    ]
                ):
                    self.decision = (
                        "exhausted" if not allowance["remaining"] else "waiting"
                    )
                    continue
                requests = self.status.get("board", {}).get("requested", [])
                if (
                    requests
                    and any(r.get("method") == "depth" for r in requests)
                    and now() >= self.depth_next
                    and now() + 12000 >= next_at
                    and (self.depth_thread is None or not self.depth_thread.is_alive())
                ):
                    self.depth_next = now() + 5000
                    self.depth_thread = threading.Thread(
                        target=collect_depth,
                        args=(
                            self.book,
                            requests,
                            read(FRAME)["receipt"]["result"],
                            now() + 12000,
                        ),
                        daemon=True,
                    )
                    self.depth_thread.start()
                early = now() < next_at
                if early:
                    if exposed(state):
                        continue
                    try:
                        if not self.alert_due():
                            continue
                    except (KeyError, ValueError, TypeError, OSError, ArithmeticError):
                        continue
                    retry_at = now() + min(
                        15000, self.book.terms["review_seconds"] * 1000
                    )
                if not exposed(state) and not observer_ready(self.book):
                    continue
                started = now()
                try:
                    self.decide()
                    scheduled = next_at
                    next_at = started + (
                        500
                        if self.decision == "preflight"
                        else (
                            basket
                            if basket
                            and self.decision == "journaled"
                            and not exposed(head(self.book))
                            else self.book.terms["review_seconds"]
                        )
                        * 1000
                    )
                    if early and not exposed(head(self.book)):
                        next_at = min(scheduled, next_at)
                    retry_at = min(retry_at, next_at)
                except Exception as exc:  # noqa: BLE001 - isolate role failures and report only the category
                    self.fault = self.decision + " " + describe(exc)
                    print(self.fault, flush=True)
                    self.decision = "blocked"
                    next_at = started + self.book.terms["review_seconds"] * 1000

    def serve(self):
        self.recover_attempts()
        # Keep the watchdog independent. Refuse new decisions until the journal
        # thread has drained every local packet and a fresh heartbeat arrives.
        self.pending = 1
        self.depth_thread = None
        self.depth_next = 0
        last_size_check = 0
        used = 0
        archive_limit = int(os.getenv("ARM_A_ARCHIVE_LIMIT_MIB", "512")) * 1024**2
        threads = [
            threading.Thread(target=f, daemon=True) for f in (self.journal, self.loop)
        ]
        if self.book.exp.get("competency_revision"):
            from arm_a_onboard import revision

            if revision() != self.book.exp["competency_revision"]:
                raise ValueError("Model changed. Requalify before activation.")
            threads.append(
                threading.Thread(target=monitor_specs, args=(self.book,), daemon=True)
            )
        for t in threads:
            t.start()
        while all(t.is_alive() for t in threads):
            try:
                s = self.status
                state = head(self.book)
                quote = recent("quote.json", 5000).get("stamp", 0)
                journal = now() - self.journal_at < 1600 and not self.sync_fault
                if now() - last_size_check > 30000:
                    used = sum(
                        f.stat().st_size
                        for f in ARCHIVE.iterdir()
                        if f.suffix != ".tmp"
                    )
                    last_size_check = now()
                public_storage = storage.status()
                space = (
                    (public_storage is None or public_storage["ok"])
                    and shutil.disk_usage(".").free >= 20 * 1024**3
                    and used < archive_limit
                )
                halted = state["halt"] or ("manual_stop" if STOP.exists() else "")
                if (
                    not wake_available(s, self.book.terms["max_calls"])
                    and s
                    and self.decision == "idle"
                ):
                    self.decision = "exhausted"
                status = self.post(
                    "heartbeat",
                    {
                        "mandate": self.book.mandate,
                        **(
                            {"public_storage": public_storage}
                            if public_storage is not None
                            else {}
                        ),
                        "stamp": now(),
                        "revision": s.get("revision", 0),
                        **qualification_health(self.book),
                        "watchdog": bool(recent("watch.json")),
                        "quote_ms": quote,
                        "journal": journal and not self.pending,
                        "pending": self.pending,
                        "capacity": bool(s.get("capacity")),
                        "decision": self.decision,
                        "fault": self.sync_fault
                        or self.fault
                        or (
                            "reflection unavailable"
                            if not observer_ready(self.book)
                            else ""
                        )
                        or (
                            "" if space and s.get("storage", True) else "storage limit"
                        ),
                        "halt": halted,
                        "quantity": state["quantity"],
                        "net": state["net"],
                    },
                )
                status.update(at=now(), storage=space and status["storage"])
                if status["action"] == "stop":
                    STOP.touch(exist_ok=True)
                feed = feed_required(status, state)
                write(
                    "health.json",
                    {
                        "stamp": now(),
                        "feed": feed,
                        "connected": bool(quote),
                        "pool_factor": status.get("pool_factor", 0),
                        "quota_ok": status["capacity"] and status["storage"],
                        "journal_ok": journal,
                        "action": status["action"],
                    },
                )
                self.status = status
            except Exception as exc:  # noqa: BLE001 - isolate role failures and report only the category
                self.status = {}
                print("heartbeat", describe(exc), flush=True)
            time.sleep(0.45)
        raise RuntimeError("Supervisor thread stopped")


def main():
    os.umask(0o077)
    ARCHIVE.mkdir(exist_ok=True)
    role = sys.argv[1]
    with open(role + ".lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        book = open_book()
        if role == "watch":
            watch(book)
        elif role == "feed":
            feed(book)
        elif role == "runner":
            url = os.environ["SWARM_API_URL"]
            if (
                not url.startswith("https://")
                or os.environ["SWARM_OPENAI_BILLING_LANE"] != "subscription"
                or book.terms["model_version"] != os.environ["SWARM_CODEX_MODEL"]
            ):
                raise ValueError("Pilot configuration")
            auth = read(Path(os.environ["SWARM_CODEX_HOME"]) / "auth.json")
            if auth.get("auth_mode") != "chatgpt" or auth.get("OPENAI_API_KEY"):
                raise ValueError("Subscription required")
            token = Path("supervisor.key").read_text().strip()
            os.environ["SWARM_AGENT_TOKEN"] = token
            with httpx.Client(
                base_url=url,
                timeout=8,
                trust_env=False,
                verify=ssl.create_default_context(cafile=os.environ["SSL_CERT_FILE"]),
                headers={"Authorization": "Bearer " + token},
            ) as c:
                Runner(book, c).serve()
        else:
            raise ValueError("Unknown role")


if __name__ == "__main__":
    main()
