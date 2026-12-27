import sys

import pytest
from benchmarks import discovery_compare as judge


@pytest.mark.parametrize(
    "stderr, message, expected",
    [
        (
            "failed to load models cache: missing field",
            "model_not_found",
            "runtime_incompatible",
        ),
        ("", "model_not_in_accessible_catalog", "model_unavailable"),
        ("", "401 Unauthorized", "authentication"),
        ("", "token_expired", "authentication"),
        ("", "usage limit", "capacity"),
        ("", "stream disconnected", "transport"),
        ("", "invalid_json_schema", "schema"),
    ],
)
def test_failure_category(stderr, message, expected):
    assert (
        judge.failure_category(stderr, [{"type": "error", "message": message}])
        == expected
    )


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("SWARM_CODEX_BINARY", sys.executable)
    monkeypatch.setenv("CODEX_HOME", str(tmp_path))
    judge.preflight.cache_clear()
    return tmp_path


def test_probe_failure_never_sends_material_or_reserves(client, monkeypatch):
    def fail(binary, model, effort, prompt, shape, timeout):
        assert "private" not in prompt
        raise RuntimeError("authentication")

    monkeypatch.setattr(judge, "_execute", fail)
    with pytest.raises(RuntimeError, match="authentication"):
        judge.infer(client / "answer", "private", {})
    assert not (client / "answer").exists()


def test_probe_binding_and_ambiguous_review(client, monkeypatch):
    sent = []

    def execute(binary, model, effort, prompt, shape, timeout):
        sent.append((binary, model, prompt))
        if prompt == "uncertain":
            raise RuntimeError("transport")
        return {"status": "OK"}, {}, 1

    monkeypatch.setattr(judge, "_execute", execute)
    judge.infer(client / "a", "first", {})
    judge.infer(client / "b", "second", {})
    assert len(sent) == 3 and sent[1][2] == "first"
    monkeypatch.setattr(judge, "MODEL", "other")
    judge.infer(client / "c", "third", {})
    assert len(sent) == 5
    (client / "auth.json").touch()
    with pytest.raises(RuntimeError, match="transport"):
        judge.infer(client / "d", "uncertain", {})
    with pytest.raises(ValueError, match="prior reservation"):
        judge.infer(client / "d", "uncertain", {})
    assert len(sent) == 7


def test_no_path_fallback(client, monkeypatch):
    monkeypatch.setenv("SWARM_CODEX_BINARY", "codex")
    with pytest.raises(RuntimeError, match="runtime_missing"):
        judge.check_runtime()
