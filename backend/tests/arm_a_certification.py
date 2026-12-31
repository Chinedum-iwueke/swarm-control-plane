"""Offline ARM-A-005H. Only synthetic public frames, test keys and a disposable book."""

import json
from copy import deepcopy
from datetime import timedelta
from uuid import UUID

import httpx
from app.api.routes import arm_a, arm_a_execution, arm_a_pilot
from app.services.arm_a_activity import activity
from sqlalchemy.orm import Session


class Certification:
    def __init__(self, client, patch, root, bundle, proposal, base, start, now, key):
        import arm_a_supervisor as ops
        from bt.institutional.arm_a_competency import validate_snapshot
        from bt.institutional.arm_a_execution import PaperBook, candidate

        self.ops, self.client, self.bundle, self.now = ops, client, bundle, now
        self.ms = now
        patch.chdir(root)
        patch.delenv("ARM_A_SHARED_FRAME", raising=False)
        patch.setenv("ARM_A_DECISION_SPOOL", str(root / "spool"))
        self.digest = proposal["digest"]
        patch.setenv("ARM_A_SUPERVISOR_FILE", str(root / "ARM_A_DECISION_KEY_FILE"))
        patch.setattr(ops, "now", lambda: self.ms)
        patch.setattr(arm_a_pilot, "millis", lambda: self.ms)
        self.patch, self.start = patch, start
        client.app.include_router(arm_a_execution.router)
        client.headers["Authorization"] = "Bearer " + key.decode()
        contract = proposal["proposal"]
        terms = contract["terms"]
        env = bundle["environment"]
        keys = {k: k.encode() * 12 for k in ("authority", "risk", "feed")}
        keys.update(experiment=b"experiment" * 5, execution=b"execution" * 6)
        policy = candidate(
            terms,
            terms["experiment"]["source_commit"],
            latency_ms=50,
            impact_bps=1,
            protection="reduce_at_touch",
        )
        self.book = PaperBook(
            root / "cert.db",
            contract,
            policy,
            None,
            env,
            keys,
            admission=client.get(base + "/experiment").json()["admission"],
        )
        ops.ARCHIVE.mkdir()
        ops.Path("competency").mkdir()
        ops.write(
            ops.Path("competency") / ("a" * 64 + ".json"),
            {"competency": bundle["competency"]},
        )
        lease = validate_snapshot(
            bundle["snapshot"],
            env,
            ["BTCUSDT"],
            self.book.mandate,
            ops.now,
            keys["feed"],
        )
        ops.write("spec-validation.json", lease)
        ops.write("confirmation.json", {"roster": {"session_id": "fixture"}})
        ops.write("experiment.json", {"contract": contract})
        self.runner = ops.Runner(self.book, client)
        self.runner.status = {
            "action": "start",
            "revision": 1,
            "capacity": True,
            "storage": True,
            "active": True,
        }

    def preflight(self):
        return self.book.preflight(
            self.bundle["frame"], self.ops.qualification(self.book), self.ms
        )

    def frame(self, offset, bid="100", size="2"):
        from bt.institutional.arm_a_risk import mac
        from bt.institutional.receipt import digest

        self.ms = self.now + offset
        self.runner.status.update(at=self.ms)
        self.runner.journal_at = self.ms
        self.ops.write("watch.json", {"stamp": self.ms})
        frame = deepcopy(self.bundle["frame"])
        doc = frame["receipt"]
        del doc["receipt_digest"]
        data = doc["result"]
        data["as_of"] = self.ms
        for row in data["rows"]:
            if row["quote"]:
                q = row["quote"]
                q.update(
                    exchange_time=self.ms,
                    receive_time=self.ms,
                    source_time=self.ms,
                    sequence=self.ms,
                )
                q["view"].update(
                    bid=bid,
                    bid_size=size,
                    spread=str(self.ops.D(101) - self.ops.D(bid)),
                )
        doc["dataset_digest"] = digest(data["rows"])
        doc["result_digest"] = digest(data)
        doc["receipt_digest"] = digest(doc)
        frame["signature"] = mac(self.book.keys["feed"], doc["receipt_digest"])
        self.ops.write(self.ops.FRAME, frame)
        return frame

    def exercise(self, record, engine, case):
        from arm_a_publish import publish_execution

        ops, book, runner = self.ops, self.book, self.runner
        self.patch.setenv("ARM_A_PILOT_DIGEST", self.digest)
        self.patch.setattr(
            arm_a,
            "now_utc",
            lambda: self.start + timedelta(milliseconds=self.ms - self.now),
        )
        with arm_a_pilot.store() as con:
            con.execute(
                "INSERT INTO commands(mandate,action,stamp) VALUES(?,?,?)",
                (book.mandate, "start", self.now),
            )
            health = {
                "journal": True,
                "watchdog": True,
                "revision": 1,
                "competency_ok": True,
                "specs_until": self.now + 60000,
                "quote_ms": self.now + 35100,
            }
            con.execute(
                "INSERT INTO heartbeats VALUES(?,?,?)",
                (book.mandate, self.now + 35100, json.dumps(health)),
            )
        state = book.reconcile()
        proof = self.preflight()
        expected = {
            "certification_drift": "drift",
            "certification_pause": "control_changed",
            "certification_denied": "not_ready",
            "certification_timeout": "transport_timeout",
            "certification_stale": "quote_timeout",
            "certification_account": "account_changed",
        }.get(case)
        self.frame(35100, "100.2" if case == "certification_drift" else "100")
        if case == "certification_denied":
            with arm_a_pilot.store() as con:
                con.execute(
                    "INSERT INTO commands(mandate,action,stamp) VALUES(?,?,?)",
                    (book.mandate, "pause", self.ms),
                )
        if case == "certification_stale":
            ops.write(ops.FRAME, self.bundle["frame"])
            self.patch.setattr(
                ops.time, "sleep", lambda seconds: setattr(self, "ms", self.ms + 100)
            )
        post = self.client.post

        def intercept(url, *args, **kwargs):
            if "/grant/" not in url:
                return post(url, *args, **kwargs)
            if case == "certification_timeout":
                raise httpx.ReadTimeout("fixture")
            result = post(url, *args, **kwargs)
            if case == "certification_pause":
                runner.status.update(revision=2, action="pause")
            if case == "certification_account":
                self.patch.setattr(ops, "head", lambda b: {"event_id": "another"})
            return result

        self.patch.setattr(self.client, "post", intercept)
        runner.execute(
            record, state, self.bundle["frame"], proof, book.exp["timing"], 1
        )
        path = runner.spool / book.agent / (record["parent_event_id"] + ".attempt")
        packet = ops.read(path)
        assert packet["json"]["reason"] == (expected or "working"), packet["json"]
        runner.sync_attempts()
        path.with_suffix(".sent").replace(path)
        runner.sync_attempts()
        if expected:
            assert not ops.exposed(book.reconcile(shutdown=True)) and not list(
                book.pending()
            )
            with Session(engine) as db:
                result = activity(db, UUID(book.agent), book.mandate)
            assert result["rejections"] == {expected: 1}
            assert result["counts"]["grant_denials"] == int(
                case == "certification_denied"
            )
            assert result["counts"]["fills"] == result["counts"]["missing_traces"] == 0
            return
        assert (
            self.client.get(ops.BASE + "grant/" + record["event_id"]).json()[
                "intent_id"
            ]
            == record["intent_id"]
        )

        def sync():
            for pkt in list(book.pending()):
                e = pkt["event"]
                runner.publish(ops.archived_frame(e["risk"]))
                if e["frame"]:
                    runner.publish(ops.archived_frame(e["frame"]))
                ack = publish_execution(self.client, pkt)
                assert ack == publish_execution(self.client, pkt)
                book.acknowledge(ack["event_id"], ack["proof"])

        sync()
        if case == "certification_watchdog":
            frame = self.frame(35200, "100.2")
            ops.remember(frame)
            event = book.tick(
                self.ms,
                frame,
                connected=True,
                quota_ok=True,
                journal_ok=True,
                qualification=ops.qualification(book),
            )
            assert event["kind"] == "veto" and event["gate"] == "drift"
            sync()
            assert not ops.exposed(book.reconcile(shutdown=True)) and not list(
                book.pending()
            )
            with Session(engine) as db:
                result = activity(db, UUID(book.agent), book.mandate)
            assert (
                result["rejections"] == {"drift": 1} and result["counts"]["fills"] == 0
            )
            return
        for offset, kind in [
            (35200, "partial"),
            (35300, "filled"),
            (35400, "halt"),
            (35500, "closed"),
        ]:
            frame = self.frame(offset, "100.1", "0.4" if kind == "partial" else "2")
            ops.remember(frame)
            event = book.tick(
                self.ms,
                frame,
                connected=True,
                quota_ok=True,
                journal_ok=True,
                qualification=ops.qualification(book),
                manual_stop=kind == "halt",
            )
            assert event["kind"] == kind, event
            sync()
        final = book.reconcile(shutdown=True)
        assert not list(book.pending()) and not ops.exposed(final)
        assert ops.D(final["fees"]) > 0 and ops.D(final["net"]) < 0
        with Session(engine) as db:
            result = activity(db, UUID(book.agent), book.mandate)
        c = result["counts"]
        for name in ("launches", "entries", "grants", "attempts", "closes", "valid"):
            assert c[name] == 1, result
        assert (
            c["fills"] == 3
            and not c["missing_traces"]
            and not c["unconfirmed_submissions"]
        )
        assert result["latency_ms"]["decision_to_first_fill"]["p95"] == 200
