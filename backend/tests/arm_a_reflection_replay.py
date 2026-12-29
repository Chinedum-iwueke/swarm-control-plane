"""Optional cross-check with the actual VM1 observer and migrated VM2 journal."""

import json
import sqlite3
from datetime import timedelta

import pytest
from app.api.routes import arm_a, arm_a_reflection


def replay(client, monkeypatch, base, bundle, tmp_path, start, false_premise):
    import arm_a_reflect as observer
    from bt.institutional.arm_a_risk import mac
    from bt.institutional.receipt import digest

    client.app.include_router(arm_a_reflection.router)
    event = bundle["packets"][-1]["event"]
    agent = event["agent_id"]
    mandate = event["mandate"]
    key = b"observer" * 6
    reviewer = b"independent" * 5
    feed = b"feed" * 12
    for name, secret in (
        ("ARM_A_REFLECTION_KEY_FILE", key),
        ("ARM_A_REVIEW_KEY_FILE", reviewer),
    ):
        file = tmp_path / name
        file.write_bytes(secret)
        monkeypatch.setenv(name, str(file))
    monkeypatch.setenv("ARM_A_REFLECTION_MANDATE", mandate)
    book = tmp_path / "book.db"
    cache = sqlite3.connect(":memory:")
    observer.initialize(cache)
    with sqlite3.connect(book) as db:
        db.executescript(
            "CREATE TABLE paper_events(event TEXT,payload TEXT);CREATE TABLE paper_ack(event TEXT,proof TEXT);"
        )
        for packet in bundle["packets"]:
            e = packet["event"]
            db.execute(
                "INSERT INTO paper_events VALUES(?,?)", (e["event_id"], json.dumps(e))
            )
            db.execute(
                "INSERT INTO paper_ack VALUES(?,?)",
                (e["event_id"], mac(b"execution" * 6, "vm2:" + e["event_id"])),
            )
    for frame in bundle["frames"]:
        path = tmp_path / "frame.json"
        path.write_text(json.dumps(frame))
        observer.capture(cache, path, feed, event["source_commit"])

    def cycle():
        observer.cycle(
            client, cache, agent, mandate, key, feed, event["source_commit"], book
        )

    def status():
        response = client.get(base + "/reflections", params={"mandate": mandate})
        assert response.status_code == 200, response.text
        return response.json()

    def journal():
        return client.get(base + "/journal").json()

    def submit(action, body, secret=reviewer):
        token = digest(
            [
                observer.VERSION,
                agent,
                mandate,
                "assess_" + ("fix" if action == "correct" else "review"),
                body,
            ]
        )
        return client.post(
            base + "/reflections/" + action,
            params={"mandate": mandate},
            json=body,
            headers={"X-Arm-Signature": mac(secret, token)},
        )

    assert status()["status"][0]["state"] == "missing"
    assert status()["status"][1]["state"] == "pending"
    with sqlite3.connect(book) as db:
        db.execute("DELETE FROM paper_ack WHERE event=?", (event["event_id"],))
    cycle()
    cycle()
    assert status()["status"][0]["state"] == "failed"
    assert len([r for r in journal() if r["kind"] == "assess_failed"]) == 1
    with sqlite3.connect(book) as db:
        db.execute(
            "INSERT INTO paper_ack VALUES(?,?)",
            (event["event_id"], mac(b"execution" * 6, "vm2:" + event["event_id"])),
        )
    send = client.post

    def lost(*args, **kwargs):
        response = send(*args, **kwargs)
        assert response.status_code == 200, response.text
        raise ConnectionError

    with monkeypatch.context() as patch:
        patch.setattr(client, "post", lost)
        with pytest.raises(ConnectionError):
            cycle()
    cycle()
    assert len([r for r in journal() if r["kind"] == "assessment"]) == 1
    assert journal()[-1]["body"]["report"]["forecast_status"] == "unknown"
    monkeypatch.setattr(arm_a, "now_utc", lambda: start + timedelta(seconds=1))
    if false_premise:
        cache.execute("DELETE FROM points")
        cycle()
        pending = journal()[-1]
        assert "missing terminal quote" in pending["body"]["report"]["unresolved"]
        assert not status()["lessons"]
        for frame in bundle["frames"]:
            path.write_text(json.dumps(frame))
            observer.capture(cache, path, feed, event["source_commit"])
    cycle()
    if false_premise:
        assert journal()[-1]["parent_event_id"] == pending["event_id"]
    r = journal()[-1]
    assert r["phase"] == "horizon"
    assert r["body"]["report"]["assessment"] == (
        "contradicted" if false_premise else "supported despite loss"
    )
    assert len(r["fills"]) == 3
    assert not status()["lessons"]

    def approve(row):
        body = {
            "assessment": row["event_id"],
            "report_digest": row["report_digest"],
            "previous": None,
            "verdict": "accept",
            "reason": "Independently checked the replay",
            "lesson": "Test cost sensitivity before relying on quote support.",
            "ri_object": None,
            "execution_replay": None,
        }
        assert submit("review", body, key).status_code == 403
        response = submit("review", body)
        assert response.status_code == 200, response.text
        assert status()["lessons"][0]["assessment"] == row["event_id"]

    approve(r)
    correction = {
        "fill": event["event_id"],
        "previous": None,
        "fill_price": "102",
        "fee": "0.102",
        "evidence": "b" * 64,
        "reason": "Corrected simulated exit price and fee",
    }
    response = submit("correct", correction)
    assert response.status_code == 200, response.text
    assert submit("correct", correction).json() == response.json()
    assert not status()["lessons"]
    cycle()
    latest = journal()[-1]
    assert latest["parent_event_id"] == r["event_id"]
    assert latest["body"]["report"]["assessment"] == (
        "contradicted despite gain" if false_premise else "supported"
    )
    assert "corrected_execution" in latest["body"]["report"]["anomalies"]
    approve(latest)
    assert len([row for row in journal() if row["kind"] == "execution"]) == 5
    assert journal()[1]["answer"]["forecast"] == r["body"]["report"]["forecast"]
    panel = client.get(
        "/v1/arm-a/projection", headers={"X-Arm-Projection": "p" * 32}
    ).json()["assessments"]
    assert panel["states"]["accept"] == 1 and "lesson" not in str(panel)
    review = journal()[-1]
    dispute = review["body"] | {
        "previous": review["event_id"],
        "verdict": "dispute",
        "lesson": None,
        "reason": "Withdraw pending more observations",
    }
    assert submit("review", dispute).status_code == 200
    assert not status()["lessons"]
    monkeypatch.setattr(arm_a, "now_utc", lambda: start + timedelta(days=2))
    assert status()["status"][-1]["state"] == "late"
    cycle()
    assert journal()[-1]["phase"] == "daily"
    assert (
        journal()[-1]["body"]["report"]["net_usdt"]
        == latest["body"]["report"]["net_usdt"]
    )
    from app.api.routes import arm_a_console, arm_a_pilot

    client.app.include_router(arm_a_console.router)
    client.app.dependency_overrides[arm_a_pilot.operator] = lambda: None
    timeline = client.get(
        f"/v1/arm-a/pilot/episode/{agent}/{mandate}/{event['episode']}"
    ).json()["timeline"]
    assert {e["stage"] for e in timeline} == {
        "Trigger",
        "Decision",
        "Risk",
        "Execution",
        "Assessment",
    }
    assert sum(e.get("execution", {}).get("kind") == "closed" for e in timeline) == 1
    assert any(e.get("report", {}).get("price_path") for e in timeline)
    assert not any("context" in e or "signature" in e for e in timeline)
    cache.close()
