import pytest
from benchmarks import rq001
from benchmarks import rq002_session as session


def state():
    return {
        "question": "How does herding affect order flow?",
        "pool": {},
        "history": [],
    }


def run(i):
    doc = {"object": str(i), "text": f"passage {i}", "digest": str(i)}
    return {
        "docs": [doc],
        "adaptive_trace": [{"windows": [[{"object": str(i), "digest": str(i)}]]}],
    }


def decision(action, scores, query=""):
    return {
        "action": action,
        "gap": "test outcome",
        "query": query,
        "support": {f"W{i}": s for i, s in enumerate(scores, 1)},
    }


def test_retain_supported_anchor_even_if_later_ranking_changes():
    s = state()
    session.extend(s, run(1))
    session.apply(s, 0, decision("rival", [2], "institutional trade clustering"))
    session.extend(s, run(1))
    session.extend(s, run(2))
    session.apply(s, 1, decision("falsify", [2, 3], "herding investor identity test"))
    session.extend(s, run(3))
    session.apply(s, 2, decision("sufficient", [2, 3, 3]))
    assert session.select(s) == ["W1", "W2"]
    assert len(s["pool"]) == 3
    s["history"][-1]["support"]["W1"] = 0
    assert session.select(s) == ["W2", "W3"]


def test_window_budget_and_identity():
    s = state()
    for i in range(6):
        session.extend(s, run(i))
    with pytest.raises(ValueError, match="budget"):
        session.extend(s, run(6))
    for field, error in (("text", "changed"), ("digest", "unbound")):
        altered = run(1)
        altered["docs"][0][field] = "replaced"
        with pytest.raises(ValueError, match=error):
            session.extend(s, altered)


def test_stop_and_no_repeat():
    s = state()
    session.extend(s, run(1))
    session.apply(s, 0, decision("falsify", [0], "herding order flow test"))
    for d in (
        decision("falsify", [0], "different economic mechanism"),
        decision("rival", [0], "herding order flow test"),
        decision("sufficient", [1]),
        decision("insufficient", []),
        decision("rival", [0], "https://invalid.example"),
    ):
        with pytest.raises(ValueError):
            session.apply(s, 1, d)
    session.apply(s, 1, decision("insufficient", [1]))
    assert session.select(s) == []
    assert session.actions(s, 2) == ["sufficient", "insufficient"]


def test_audit_keeps_omissions_separate_from_retrieval_misses():
    s = state()
    session.extend(s, run(1))
    session.apply(s, 0, decision("rival", [1], "institutional trade clustering"))
    session.extend(s, run(2))
    session.apply(s, 1, decision("sufficient", [0, 2]))
    rows = {"q": {"selected": session.select(s), "adaptive_trace": s}}
    lost = session.diagnostics(rows, {"q": {"W1": 3, "W2": 0}})["q"]
    assert lost["lost_initial_support"] and lost["unselected_useful"] == ["W1"]
    assert not session.diagnostics(rows, {"q": {"W1": 0, "W2": 1}})["q"]["found_useful"]
    assert session.diagnostics(rows, {"q": {"W1": 1, "W2": 2}})["q"]["rescued"]
    with pytest.raises(ValueError, match="inventory"):
        session.diagnostics(rows, {"q": {"W2": 2}})


def test_fresh_cohort():
    assert not {q for group in session.CASES.values() for q in group}.intersection(
        q
        for cases in (rq001.CASES, session.rq002_context.rq002_questions.CASES)
        for group in cases.values()
        for q in group
    )


def test_drive_resumes_and_rejects_epoch_change(tmp_path, monkeypatch):
    import json

    from benchmarks import rq002_compare

    calls = []
    epoch = 5

    def retrieve(request):
        base = request is None
        calls.append("read")
        rows = {}
        for route, group in session.CASES.items():
            for kind, q in zip(rq001.KINDS, group, strict=True):
                if not base and q not in request:
                    continue
                row = run(1 if base else 2)
                row["adaptive_trace"].insert(
                    0,
                    {
                        "selection": session.rq002_context.pool_query(
                            q if base else request[q]
                        )
                    },
                )
                if kind == "absent":
                    row["docs"] = []
                row.update(query=q, abstained=not row["docs"], ms=1)
                rows[route + ":" + kind] = row
        return {
            "fixture": rq001.digest(session.CASES),
            "version": rq001.VERSION,
            "runs": {},
            "epoch": epoch,
            "corpus": "fixed",
            "arms": {arm: rows for arm in (session.ARMS[:-1] if base else ["context"])},
        }

    def assess(root, states, number, generate):
        assert not generate
        calls.append(number)
        for s in states.values():
            session.apply(
                s,
                number,
                decision("rival", [1], "alternative mechanism test")
                if not number
                else decision("sufficient", [1, 3]),
            )

    monkeypatch.setattr(session, "assess", assess)
    session.save(tmp_path, 0, retrieve(None))
    epoch = 6
    with pytest.raises(ValueError, match="changed corpus"):
        session.drive(tmp_path, retrieve)
    assert calls == ["read", 0, "read"]
    epoch = 5
    pool = session.drive(tmp_path, retrieve)
    assert session.drive(tmp_path, lambda _: pytest.fail("duplicate read")) == pool
    data = json.loads((pool / "snapshot.json").read_text())
    seed = json.loads((pool / "seed.json").read_text())
    packet, _ = rq002_compare.mask(data, seed)
    assert packet == json.loads((pool / "packet.json").read_text())
    # Deliberate self-assessment error: only the initially discarded window was useful.
    labels = {
        "packet": rq001.digest(packet),
        "snapshot": rq001.digest(data),
        "grades": {
            c["id"]: 3 if c["passage"] == "passage 1" else 0 for c in packet["cards"]
        },
    }
    report = rq002_compare.score(data, seed, labels)["session"]
    assert len(report["missed_useful_queries"]) == 18
    assert all(d["lost_initial_support"] for d in report["diagnostics"].values())
