"""Five simultaneous signed sessions, one public snapshot, zero model calls."""

import gzip
import json
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from threading import Barrier
from uuid import uuid4

from app.api.routes import arm_a, arm_a_console
from app.api.routes import arm_a_pilot as pilot

from tests.arm_a_onboarding import record_pass


def replay(client, engine, root, monkeypatch, bundle, worker, key, now, answer):
    client.app.include_router(pilot.router)
    client.app.include_router(arm_a_console.router)
    monkeypatch.setenv("ARM_A_PILOT_STORE", str(root / "control.db"))
    monkeypatch.setattr(pilot, "millis", lambda: now)
    monkeypatch.setattr(pilot, "capacity", lambda db: True)
    prefix = "/v1/arm-a/"
    api = prefix + "pilot/"
    token = root / "control"
    token.write_text("founder" * 7)
    monkeypatch.setenv("ARM_A_CONTROL_FILE", str(token))
    headers = {"X-Pilot-Control": token.read_text()}
    assert client.get(api + "fleet").status_code == 403
    entries = []
    mapping = {}
    for slot in range(1, 6):
        row = client.post(
            prefix + "roster",
            json={
                "identity": f"test-{slot}",
                "slot": slot,
                "virtual_usdt_cents": 30000,
            },
        ).json()
        agent = row["agent_id"]
        t = deepcopy(bundle["contract"]["terms"])
        t["experiment"]["competency_revision"] = "a" * 64
        t["paper_risk"]["portfolio"] = str(uuid4())
        if slot == 5:
            t["experiment"]["cohort"] = "self_managed"
            t.update(
                max_hold_seconds=86400,
                max_exposure_usdt_cents=30000,
                daily_drawdown_usdt_cents=30000,
                total_drawdown_usdt_cents=30000,
            )
            t["paper_risk"].update(
                gross_cents=30000,
                net_cents=30000,
                cluster_cents=30000,
                loss_cents=30000,
            )
        record_pass(client, monkeypatch, root, agent, t, fleet=True)
        preview = client.post(
            api + "objective-preview",
            headers=headers,
            json={"agent_id": agent, "terms": t},
        )
        assert preview.status_code == 200, preview.text
        assert not preview.json()["approved"]
        t["paper_risk"]["candidate"] = client.post(
            prefix + agent + "/experiment/compile", json=t
        ).json()["candidate"]
        proposal = client.post(prefix + agent + "/preview", json=t).json()
        digest = proposal["digest"]
        assert preview.json()["digest"] == digest
        secret = root / f"worker-{slot}"
        secret.write_text(str(slot) * 40)
        mapping[digest] = str(secret)
        entries.append(
            (row, proposal, {"Authorization": "Bearer " + secret.read_text()})
        )
    path = root / "fleet.json"
    path.write_text(json.dumps(mapping))
    monkeypatch.setenv("ARM_A_FLEET_FILE", str(path))
    for row, proposal, _ in entries:
        response = client.post(prefix + row["agent_id"] + "/confirm", json=proposal)
        assert response.status_code == 201, response.text
    barrier = Barrier(5, timeout=15)

    def run(index):
        row, proposal, auth = entries[index]
        agent = row["agent_id"]
        digest = proposal["digest"]
        risk = proposal["proposal"]["terms"]["paper_risk"]
        other = entries[(index + 1) % 5][2]
        health = {
            "mandate": digest,
            "stamp": now - 1,
            "quote_ms": now - 1,
            "revision": 0,
            "watchdog": True,
            "competency_ok": True,
            "specs_until": now + 900000,
            "journal": True,
            "capacity": True,
            "pending": 0,
            "decision": "idle",
            "fault": "",
            "halt": "",
            "quantity": "0",
            "net": "0",
        }
        assert (
            client.post(api + "heartbeat", headers=other, json=health).status_code
            == 409
        )
        assert (
            client.post(api + "heartbeat", headers=auth, json=health).status_code == 200
        )
        cmd = {"mandate": digest, "action": "start", "revision": 0}
        response = client.post(api + "command", headers=headers, json=cmd)
        assert response.status_code == 200, response.text
        health.update(revision=response.json()["revision"], stamp=now)
        assert (
            client.post(api + "heartbeat", headers=auth, json=health).status_code == 200
        )
        barrier.wait()
        raw = {
            "watch": {
                "mandate": digest,
                "positions": [],
                "horizon_ms": 900,
                "view": "all",
            },
            "observation": bundle["frame"] | {"registered_by": "arm-a-coverage"},
        }
        response = client.post(
            api + "wake",
            content=gzip.compress(json.dumps(raw).encode()),
            headers=auth | {"Content-Type": "application/octet-stream"},
        )
        assert response.status_code == 200, response.text[:200]
        event = response.json()
        proof = dict(bundle["preflight"])
        proof.pop("qualification")
        proof["spec_validation"] = "b" * 64
        scope = worker.digest([digest, event["receipt"], proof])
        account = proof | {
            "qualification": arm_a.signature(
                "ARM_A_RISK_KEY_FILE", "paper-exam/v1:" + scope
            ),
            "mandate": digest,
            "wake": event["wake"],
            "session_id": row["session_id"],
            "episode_id": str(uuid4()),
            "environment": risk["environment"],
            "portfolio": risk["portfolio"],
            "reconciled": True,
            "remaining_exposure_cents": 15000,
            "remaining_daily_loss_cents": 2000,
            "remaining_total_loss_cents": 3000,
        }

        def post(kind, payload, credential):
            packet = worker.envelope(agent, kind, payload, key)
            packet["headers"].update(credential)
            return client.post(prefix + agent + "/session/" + kind, **packet)

        barrier.wait()
        assert post("reserve", account, other).status_code == 403
        response = post("reserve", account, auth)
        assert response.status_code == 200, response.text
        r = response.json()
        assert r["context"]["account"] == account and r["context"]["prior"] == []
        direction = 1 if index % 2 else -1
        side = "long" if direction > 0 else "short"
        choice = answer | {
            "action": "enter",
            "target_signed_cents": direction * 10100,
            "opportunity": side,
            "expires_ms": now + 800,
            "why_now": f"A {side} could exploit the temporary book imbalance",
            "opportunity_case": f"A {side} could capture an imbalance at ask_size 4",
            "downside_usdt_cents": 100,
            "risk_plan": "Reduce risk if the visible depth disappears",
            "allocation_case": "Preserve the remaining virtual budget",
        }
        finish = {
            "reservation": r["event_id"],
            "context_digest": r["context_digest"],
            "observed_ms": now,
            "outcome": "answer",
            "answer": choice,
        }
        assert post("finish", finish, other).status_code == 403
        response = post("finish", finish, auth)
        assert response.status_code == 200, response.text
        record = response.json()
        assert record["answer"] == choice and record["intent_id"]
        return agent, digest, account["episode_id"], record["intent_id"]

    with ThreadPoolExecutor(max_workers=5) as pool:
        results = list(pool.map(run, range(5)))
    assert len({r[3] for r in results}) == 5
    fleet = client.get(api + "fleet", headers=headers).json()
    assert fleet["aggregate"]["states"] == {"active": 5}
    for i, (agent, digest, episode, intent) in enumerate(results):
        url = api + f"episode/{agent}/{digest}/"
        view = client.get(url + episode, headers=headers).json()
        assert [r["stage"] for r in view["timeline"]] == ["Trigger", "Decision"]
        assert view["timeline"][-1]["intent_id"] == intent
        assert "context" not in str(view)
        assert client.get(url + results[i - 1][2], headers=headers).status_code == 404
    revisions = {a["mandate"]: a["revision"] for a in fleet["agents"]}
    group = {"action": "pause", "revisions": revisions | {results[-1][1]: 0}}
    assert client.post(api + "group", json=group, headers=headers).status_code == 409
    assert client.get(api + "fleet", headers=headers).json()["aggregate"]["states"] == {
        "active": 5
    }
    assert (
        client.post(
            api + "group", json=group | {"revisions": revisions}, headers=headers
        ).json()["updated"]
        == 5
    )
    card = client.get(api + "fleet", headers=headers).json()["agents"][0]
    assert (
        client.post(
            api + "command",
            headers=headers,
            json={
                "action": "drain",
                "revision": card["revision"],
                "mandate": card["mandate"],
            },
        ).status_code
        == 200
    )
    assert client.post(api + "stop-all", headers=headers).json()["stopped"] == 5
    assert client.post(api + "stop-all", headers=headers).json()["stopped"] == 5
    for row in client.get(api + "fleet", headers=headers).json()["agents"]:
        assert row["action"] == "stop"
        assert (
            client.post(
                api + "command",
                headers=headers,
                json={
                    "action": "start",
                    "revision": row["revision"],
                    "mandate": row["mandate"],
                },
            ).status_code
            == 409
        )
