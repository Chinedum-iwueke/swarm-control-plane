from types import SimpleNamespace
from uuid import UUID

import pytest
from app.contracts.discovery_investigation import PROGRAMS, Investigation, qualify
from benchmarks import rq002_matched as lab


def fixture(program):
    return {
        "program": program,
        "question": lab.TOPICS[program][0],
        "corpus": "a" * 64,
        "trace_digest": "c" * 64,
        "epoch": 3,
        "windows": {
            f"W{i}": [{"object": str(UUID(int=i)), "digest": "d" * 64}] for i in (1, 2)
        },
        "assessment": {
            "windows": {
                "W1": {"grade": "direct", "basis": "specific evidence"},
                "W2": {"grade": "none", "basis": "navigation page"},
            },
            "mechanism": ["W1"],
            "rival": [],
            "discriminator": [],
            "limitation": "Population mismatch is unresolved.",
        },
    }


@pytest.mark.parametrize("program", PROGRAMS)
def test_program_bindings(program):
    data = fixture(program)
    packet = Investigation.model_validate(data)
    result = qualify(program, packet.windows, packet.assessment)
    assert result["status"] == "partial" and not result["execution_authority"]
    assert result["missing"] == ["rival", "discriminator"]
    data["assessment"]["mechanism"] = ["W2"]
    assert (
        qualify(program, packet.windows, data["assessment"])["status"] == "insufficient"
    )
    data["assessment"]["mechanism"] = ["W3"]
    with pytest.raises(ValueError, match="unbound"):
        Investigation.model_validate(data)


def test_replay_scope_and_navigation(monkeypatch):
    monkeypatch.setenv("POSTGRES_PASSWORD_FILE", "/etc/hostname")
    monkeypatch.setenv("POSTGRES_HOST", "localhost")
    monkeypatch.setenv("POSTGRES_PORT", "1")
    from app.services import discovery_investigation as service

    data = fixture("literature")
    mandate = SimpleNamespace(
        objective=data["question"], specification={"investigation": data}
    )
    monkeypatch.setattr(
        service,
        "projection_status",
        lambda db: (SimpleNamespace(source_epoch=3), "a" * 64, False),
    )

    def fetch(db, key, access, audit):
        assert not audit and access.max_access_class == "internal"
        return SimpleNamespace(
            content_digest="d" * 64,
            object_type="scientific_object",
            payload={
                "scientific_type": "paragraph",
                "coordinates": {"page": 1},
                "content_text": "index" if key.int == 2 else "mechanism",
                "artifact_object_id": "book",
            },
        )

    monkeypatch.setattr(service, "get_evidence_object", fetch)

    def replay():
        return service.replay_investigation(None, mandate, lambda s: s == "index")

    assert len(replay()["citations"]) == 1
    data["assessment"]["windows"]["W2"]["grade"] = "partial"
    data["assessment"]["rival"] = ["W2"]
    assert replay()["abstained"]
    data["windows"]["W1"][0]["digest"] = "e" * 64
    assert not replay()["citations"]
    data["epoch"] = 4
    assert "fresh" in replay()["error"]


def test_fixed_plan_is_blind_and_locked(monkeypatch, tmp_path):
    monkeypatch.setattr(
        lab,
        "material",
        lambda *_: {a: {k: {} for k in lab.QUESTIONS} for a in lab.ARMS},
    )

    def simulate(root, stage, jobs, generate):
        result = {a: {} for a in lab.ARMS}
        for arm, _, _, items, _ in jobs:
            for k, item in items.items():
                if stage == "planning-1":
                    assert ("evidence" in item) == (arm == "adaptive")
                result[arm][k] = {
                    "rival": "alternative signal explanation",
                    "falsification": "frozen falsification query"
                    if stage == "planning-1"
                    else "new observational test",
                }
        return result

    monkeypatch.setattr(lab, "batches", simulate)
    lab.plan(tmp_path, 1, False)
    lab.plan(tmp_path, 2, False)
    searches = lab.read(tmp_path / "request-2.json")
    assert len(searches) == 48
    assert searches["fixed:T00"] == "frozen falsification query"
    assert searches["adaptive:T00"] == "new observational test"
