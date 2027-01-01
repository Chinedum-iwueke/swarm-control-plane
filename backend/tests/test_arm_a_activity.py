from app.services.arm_a_activity import summarize


def test_activity_historical_partial_and_denied():
    rows = []
    for i in range(4):
        rows.extend(
            [
                {"kind": "reserve", "observation_ms": 900, "observed_ms": 1000},
                {
                    "kind": "finish",
                    "status": "journaled",
                    "reason": "journaled",
                    "starts": None
                    if not i
                    else {"decision": 1001, "critic": 1010, "revision": 1020},
                    "cutoff_ms": 1000,
                    "observed_ms": 1030 + i,
                    "finished_ms": 1040,
                    "action": "enter",
                    "event_id": i,
                    "review_status": "completed" if i else None,
                },
            ]
        )
        if i:
            rows.append(
                {
                    "kind": "attempt",
                    "observed_ms": 1100,
                    "decision_id": i,
                    "stage": "grant",
                    "reason": "not_ready",
                    "http_status": 409,
                    "times": {"requested": 1060},
                }
            )
    stats = summarize(rows, [(True, "review"), (False, "reviewed")])
    c = stats["counts"]
    assert (
        c["reservations"] == 4 and c["unknown_usage"] == 1 and c["missing_traces"] == 1
    )
    assert c["launches"] == 9 and c["critics"] == c["revisions"] == 3
    assert stats["consecutive_failures"] == c["grant_denials"] == 3
    assert c["fills"] == 0 and c["scans"] == 1
    assert stats["latency_ms"]["reasoning"] == {"n": 4, "p50": 31, "p95": 33}


def test_execution_bands_include_missing():
    from app.services.arm_a_activity import execution_buckets

    trace = dict(
        reason="working",
        observed_ms=50,
        conditions=dict(depth_cents=200000, sigma_millibp=15000, drift_millibp=321),
    )
    groups = execution_buckets(
        {"a": 10, "b": 11, "c": 12},
        {"a": trace, "b": dict(trace, reason="drift")},
        {"a"},
    )
    assert len(groups) == 2 and sum(g["proposals"] for g in groups) == 3
    g = next(g for g in groups if g["filled"])
    assert g["drift_millibp"]["p95"] == 321 and g["result_ms"]["p95"] == 40
    assert g["outcomes"] == dict(working=1, drift=1)
