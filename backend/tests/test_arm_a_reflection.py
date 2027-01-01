from types import SimpleNamespace
from uuid import uuid4

from app.api.routes.arm_a_reflection import links
from app.services.arm_a_reflection import census, recurring


def test_no_trade_day_and_missed_opportunity_census():
    approval = SimpleNamespace(
        agent_id=uuid4(),
        digest="a" * 64,
        contract={
            "terms": {
                "start": "2030-01-01T04:00:00Z",
                "end": "2030-01-01T06:00:00Z",
                "reporting_timezone": "America/New_York",
                "max_quote_age_ms": 1000,
            }
        },
    )
    jobs = list(census(approval, [], 2_000_000_000_000))
    assert [x["job"]["parent"] for x in jobs] == ["2029-12-31", "2030-01-01"]
    assert all(x["job"]["counts"] == {} and x["state"] == "late" for x in jobs)
    start = jobs[0]["job"]["start"]
    rows = [
        {
            "kind": "reserve",
            "event_id": "a",
            "context": {"market": [{"listing": "BTC"}]},
        }
    ]
    for action in ("abstain", "hold", "enter"):
        rows.append(
            {
                "kind": "finish",
                "status": "journaled",
                "event_id": action,
                "episode_id": "b",
                "cutoff_ms": start,
                "finished_ms": start + 1,
                "parent_event_id": "a",
                "answer": {"action": action, "listing": "BTC", "horizon_ms": 5000},
                "evidence": [],
            }
        )
    rows.append(
        {
            "kind": "execution",
            "execution": {
                "decision_id": "enter",
                "kind": "veto",
                "observed_ms": start + 500,
                "event_id": "e",
                "fill_quantity": "0",
            },
        }
    )
    rows[1]["observed_ms"] = rows[1].pop("finished_ms")
    jobs = list(census(approval, rows, start + 6000))
    assert [i["job"]["disposition"] for i in jobs[:3]] == [[], [], ["veto"]]
    assert all(i["job"]["events"] == [] for i in jobs[:3])
    assert jobs[-1]["job"]["counts"] == {"abstain": 1, "hold": 1, "enter": 1}


def test_rq_leads_are_distinct_observations():
    def example(episode):
        report = {
            "anomalies": ["forecast_miss"],
            "net_usdt": "-1",
            "claims": [{"status": "contradicted"}],
            "alternative": "inventory rotation",
            "follow_up": "measure bid persistence",
        }
        return {
            "state": "quarantined",
            "current": {
                "episode_id": episode,
                "event_id": "event",
                "decision_id": "decision",
                "mandate": "mandate",
                "body": {"report": report},
            },
        }

    a, b = example("a"), example("b")
    assert not recurring([a, a])
    assert not recurring([a, b | {"state": "dispute"}])
    lead = recurring([a, b])[0]
    assert lead["authority"] == "observation" and len(lead["cases"]) == 2
    assert lead["cases"][0]["failed_claims"]


def test_protected_links_fail_closed_after_revocation():
    ri, replay = uuid4(), uuid4()
    r = {"event_id": "event", "report_digest": "digest", "fills": ["f"]}
    review = {"ri_object": str(ri), "execution_replay": str(replay)}
    obj = SimpleNamespace(
        id=ri,
        payload={"kind": "episode", "protected_references": ["arm-a:event:digest"]},
    )
    history = SimpleNamespace(
        id=replay,
        environment="shadow",
        projection={"events": [{"payload": {"mode": "paper", "arm_a_event_id": "f"}}]},
    )
    db = SimpleNamespace(scalar=lambda query: obj, get=lambda model, ident: history)
    assert links(db, r, review) == {"RI-010": str(ri), "EXEC-011": str(replay)}
    history.environment = "live"
    assert links(db, r, review) is None
    history.environment = "shadow"
    db.scalar = lambda query: None
    assert links(db, r, review) is None


def test_retention_queue_independent_and_scoped(monkeypatch):
    from app.api.routes import arm_a_reflection as api
    from datetime import UTC, datetime

    agent = uuid4()
    db = SimpleNamespace(
        get=lambda *a: SimpleNamespace(
            contract={"terms": {"end": "2020-01-01T00:00:00Z"}}
        )
    )
    queue = []
    monkeypatch.setattr(api, "scope", lambda *a: queue)
    monkeypatch.setattr(api, "authorize", lambda *a: None)
    monkeypatch.setattr(api.arm_a, "now_utc", lambda: datetime(2027, 1, 1, tzinfo=UTC))
    assert api.work(agent, "m", "signature", db) == []
    assert api.work(agent, "m", "signature", db, True)["retire"]
    row = {
        "state": "pending",
        "job": {"phase": "horizon"},
        "current": None,
        "previous": None,
        "input_digest": "r",
    }
    queue.append(row)
    assert api.work(agent, "m", "signature", db) == []
    response = api.work(agent, "m", "signature", db, True)
    assert response["agent"] == str(agent) and not response["retire"]
    assert response["work"][0]["capture_only"]
    row.update(state="late")
    assert not api.work(agent, "m", "signature", db, True)["work"][0]["capture_only"]
    row.update(
        tracking=True,
        state="quarantined",
        current={"body": {"report": {"unresolved": []}}},
    )
    assert api.work(agent, "m", "signature", db, True)["work"][0]["tracking"]
    assert api.work(agent, "m", "signature", db, True)["work"][0]["capture_only"]
