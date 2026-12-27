"""Cross-repository synthetic audit using the migrated journal and signed VM1 cache."""

import json
import os
import sqlite3
from datetime import timedelta
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from app.api.routes import arm_a
from app.api.routes import arm_a_audit as api
from app.models.arm_a import Approval, DecisionEvent
from app.services.arm_a_reflection import census
from sqlalchemy.orm import Session

from tests import test_arm_a_comparison as fixtures
from tests.arm_a_onboarding import record_pass

engine = fixtures.engine
client_fixture = fixtures.client_fixture
coverage_fixture = fixtures.coverage_fixture
registry = fixtures.registry
START = fixtures.START
NOW = fixtures.NOW
LISTING = fixtures.LISTING
BASE = "/v1/arm-a/audits"


@pytest.mark.skipif(
    not os.getenv("ARM_A_REFLECTION_REPLAY"), reason="VM1 fixtures required"
)
def test_audit_gate_replay_correction(registry, client, monkeypatch, tmp_path):
    import arm_a_audit as vm1
    import arm_a_reflect as observer
    from bt.institutional.arm_a_reflection import assess
    from bt.institutional.receipt import digest

    client.app.include_router(api.router)
    bundle = json.loads(Path(os.environ["ARM_A_EXPERIMENT_REPLAY"]).read_text())
    t = bundle["contract"]["terms"]
    t["experiment"]["competency_revision"] = "a" * 64
    commit = t["experiment"]["source_commit"]
    monkeypatch.setenv("ARM_A_BULLETPROOF_COMMIT", commit)
    key = b"auditor" * 6
    reviewer = b"independent" * 4
    feed = b"feed" * 12
    for name, value in (
        ("ARM_A_EXPERIMENT_KEY_FILE", b"experiment" * 5),
        ("ARM_A_AUDIT_REVIEWER_FILE", reviewer),
    ):
        path = tmp_path / name
        path.write_bytes(value)
        monkeypatch.setenv(name, str(path))
    agent = client.post(
        "/v1/arm-a/roster", json=bundle["contract"]["registration"]
    ).json()["agent_id"]
    base = "/v1/arm-a/" + agent
    record_pass(client, monkeypatch, tmp_path, agent, t)
    t["paper_risk"]["candidate"] = client.post(
        base + "/experiment/compile", json=t
    ).json()["candidate"]
    proposal = client.post(base + "/preview", json=t).json()
    assert client.post(base + "/confirm", json=proposal).status_code == 201
    m = proposal["digest"]
    url = BASE + "/" + m
    secret = tmp_path / "audit"
    secret.write_bytes(key)
    config = tmp_path / "fleet"
    config.write_text(json.dumps({m: str(secret)}))
    monkeypatch.setenv("ARM_A_AUDIT_FLEET_FILE", str(config))
    minimum = {"closed": 2, "span_seconds": 5, "coverage_pct": 80}
    plan = {
        "minimum": {"tight": minimum, "wide": minimum},
        "benchmark": LISTING,
        "spread_bps": 10,
        "abstention_bps": 10000,
    }
    assert client.post(url + "/register", json=plan).status_code == 200
    assert (
        client.post(url + "/register", json=plan | {"spread_bps": 11}).status_code
        == 409
    )
    monkeypatch.setattr(arm_a, "now_utc", lambda: START + timedelta(days=2))
    assert client.post(url + "/register", json=plan).status_code == 409
    cache = tmp_path / "cache"
    book = tmp_path / "book"

    def run():
        return vm1.run(client, m, key, feed, commit, cache, book)

    assert run()["status"] == "insufficient_history"
    assert (
        client.get(
            url + "/inputs", headers=vm1.sign(reviewer, m, "inputs", {})
        ).status_code
        == 403
    )
    rows = []
    saved = 0
    with Session(registry) as db:
        approval = db.get(Approval, m)

    def append(kind, at, **kw):
        r = {
            "kind": kind,
            "agent_id": agent,
            "mandate": m,
            "event_id": str(uuid4()),
            "observed_ms": at,
            **kw,
        }
        rows.append(r)
        return r

    def persist():
        nonlocal saved
        with Session(registry) as db:
            for seq, r in enumerate(rows[saved:], start=saved + 1):
                db.add(
                    DecisionEvent(
                        id=UUID(r["event_id"]),
                        agent_id=UUID(agent),
                        sequence=seq,
                        kind=r["kind"],
                        source_id=digest(seq),
                        request_digest=digest(r),
                        record=r,
                    )
                )
            db.commit()
        saved = len(rows)

    points = []
    previous = "0" * 64
    gross = 0
    with sqlite3.connect(cache) as db, sqlite3.connect(book) as ledger:
        observer.initialize(db)
        ledger.executescript(
            "CREATE TABLE paper_events(event TEXT,payload TEXT,portfolio TEXT,seq INTEGER);CREATE TABLE paper_ack(event TEXT,proof TEXT);"
        )
        for i in range(5):
            start = NOW + i * 10000
            ep = str(uuid4())
            view = (
                {"bid": "99", "ask": "101"}
                if i % 2
                else {"bid": "99.99", "ask": "100.01"}
            )
            snap = {
                "listing": LISTING,
                "view": view,
                "revision": "r",
                "exchange_time": start,
            }
            reserve = append(
                "reserve",
                start,
                context={"account": {"positions": {}, "orders": []}, "market": [snap]},
            )
            a = {
                "action": "enter" if i < 4 else "abstain",
                "listing": LISTING,
                "forecast": "mid > 120" if i != 3 else "P(mid up)=0.7 | rises",
                "horizon_ms": 1000,
                "assumptions": "bid > 98",
                "invalidation": "bid < 105",
                "strongest_objection": "Thin depth may reverse price",
                "alternative_explanation": "The spread is temporarily wide",
                "opportunity": "long",
                "expected_cost_usdt_cents": 10,
            }
            decision = append(
                "finish",
                start + 50,
                finished_ms=start + 50,
                episode_id=ep,
                status="journaled",
                answer=a,
                cutoff_ms=start,
                parent_event_id=reserve["event_id"],
                evidence=[digest(i)],
            )
            for dt, mid in ((100, 100), (600, 101 + i), (1000, 102 + i)):
                stamp = start + dt
                p = {
                    "listing": LISTING,
                    "revision": "r",
                    "ms": stamp,
                    "as_of": stamp,
                    "frame": digest(stamp),
                    "view": {"bid": str(mid - 1), "ask": str(mid + 1)},
                }
                points.append(p)
                db.execute(
                    "INSERT INTO points VALUES(?,?,?,?,?)",
                    (
                        LISTING,
                        stamp,
                        p["frame"],
                        json.dumps(p),
                        vm1.mac(feed, digest([observer.VERSION, commit, p])),
                    ),
                )
            if i == 4:
                continue
            for close in (False, True):
                if close:
                    gross += 1 + i
                ev = {
                    "kind": "closed" if close else "filled",
                    "mode": "paper",
                    "order_rights": False,
                    "previous": previous,
                    "observed_ms": start + (600 if close else 100),
                    "decision_id": decision["event_id"],
                    "quantity": "0" if close else "1",
                    "entry": "0" if close else "100",
                    "fill_price": str(101 + i if close else 100),
                    "fee": "0",
                    "fees": "0",
                    "realized": str(gross),
                    "net": str(gross),
                    "funding": "0",
                    "remaining": "0",
                    "protecting": False,
                    "halt": "manual_stop" if close and i == 1 else None,
                    "fill_quantity": "-1" if close else "1",
                }
                previous = ev["event_id"] = digest(ev)
                ledger.execute(
                    "INSERT INTO paper_events VALUES(?,?,?,?)",
                    (previous, json.dumps(ev), t["paper_risk"]["portfolio"], len(rows)),
                )
                ledger.execute(
                    "INSERT INTO paper_ack VALUES(?,?)", (previous, "fixture")
                )
                append("execution", ev["observed_ms"], execution=ev)

    def reflect():
        for item in census(approval, rows[:], NOW + 2 * fixtures.DAY):
            j = item["job"]
            if j["phase"] == "daily" or item["current"]:
                continue
            report = assess(j, points)
            r = append(
                "assessment",
                j["due"] + 1,
                subject=j["subject"],
                input_digest=item["input_digest"],
                report_digest=digest(report),
                body={"report": report},
            )
            if j["phase"] == "horizon" and j["start"] == NOW:
                append(
                    "assess_review",
                    j["due"] + 2,
                    subject=r["event_id"],
                    body={
                        "verdict": "accept",
                        "lesson": "Check the next forecast against depth.",
                    },
                )

    persist()
    assert run()["status"] == "insufficient_history"
    reflect()
    persist()
    import copy

    from app.services.arm_a_audit import history

    frozen = client.get(BASE).json()[0]["plan"]
    duplicate = copy.deepcopy(rows)
    decisions = [r for r in duplicate if r["kind"] == "finish"]
    decisions[1]["episode_id"] = decisions[0]["episode_id"]
    blocked = history(frozen, approval, duplicate, NOW + 2 * fixtures.DAY)
    assert "duplicate_episode" in blocked["gate"]["reasons"] and not blocked["cases"]
    with sqlite3.connect(book) as ledger:
        ledger.execute(
            "INSERT INTO paper_events VALUES('unacknowledged','{}',?,999)",
            (t["paper_risk"]["portfolio"],),
        )
    with pytest.raises(ValueError, match="Unreconciled"):
        run()
    with sqlite3.connect(book) as ledger:
        ledger.execute("DELETE FROM paper_events WHERE event='unacknowledged'")
    receipt = run()
    assert receipt == run()
    summary = client.get(BASE).json()[0]
    report = summary["report"]
    assert report["exposures"][LISTING]["correlation"] == "1"
    assert report["market"]["n"] == 4 and len(report["cases"]) == 5
    assert report["cases"][1]["forced"] and report["cases"][4]["net_usdt"] is None
    assert report["lesson_tests"][0]["after"] == [report["cases"][2]["episode"]]
    assert report["proposals"] and not report["policy_change"]
    forged = copy.deepcopy(report)
    forged["cases"][1] = forged["cases"][0]
    assert (
        client.post(
            url + "/reports", json=forged, headers=vm1.sign(key, m, "reports", forged)
        ).status_code
        == 409
    )
    body = {
        "report": receipt["digest"],
        "reason": "Recheck the attribution independently",
        "verdict": "reject",
        "evidence": "a" * 64,
        "ri_object": None,
    }

    def review(secret):
        return client.post(
            url + "/review", json=body, headers=vm1.sign(secret, m, "review", body)
        )

    assert review(key).status_code == 403
    assert review(reviewer).status_code == 200
    append(
        "assess_fix",
        NOW + fixtures.DAY,
        subject=previous,
        body={"fill": previous, "fill_price": "98", "fee": "0"},
    )
    persist()
    assert run()["status"] == "insufficient_history"
    assert client.get(BASE).json()[0]["report"] is None
    assert review(reviewer).status_code == 409
    reflect()
    persist()
    assert run() != receipt
    latest = client.get(BASE).json()[0]
    assert latest["review"] is None and latest["report"]["cases"][3]["net_usdt"] == "-2"
    assert len(client.get(url + "/history").json()) == 4
    from app.models.evidence import (
        CanonicalEvidenceObject,
        CanonicalIdentityAlias,
        EvidenceLifecycleState,
    )

    with registry.begin() as conn:
        for model in (
            CanonicalEvidenceObject,
            CanonicalIdentityAlias,
            EvidenceLifecycleState,
        ):
            model.__table__.create(conn)
    ri = uuid4()
    body.update(
        report=latest["report_digest"], verdict="refer_for_testing", ri_object=str(ri)
    )
    assert review(reviewer).status_code == 409
    ref = "arm-a:" + latest["report_digest"] + ":" + digest(latest["report"])
    with Session(registry) as db:
        db.add(
            CanonicalEvidenceObject(
                id=ri,
                schema_version="test",
                object_schema_version="test",
                object_type="episode",
                content_version="1",
                content_digest=digest(ref),
                producer={},
                project="arm-a",
                access_class="protected",
                authority_class="observation",
                payload={
                    "kind": "episode",
                    "protected_references": [ref],
                    "lessons": [p["test"] for p in latest["report"]["proposals"]],
                },
                created_by="fixture",
            )
        )
        db.commit()
    assert review(reviewer).status_code == 200
    referred = client.get(BASE).json()[0]
    assert referred["review"] == "refer_for_testing" and not referred["policy_change"]
