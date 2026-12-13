import json
from pathlib import Path

import pytest

from swarm_worker.engineering_episode import EngineeringEpisode, EpisodeStore
from swarm_worker.executors.engineering_episode import author_outcome
from swarm_worker.numerical_runtime_probe import identity_qr
from swarm_worker.engineering_episode import EngineeringEpisodePolicy


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["method", "runtime", "data", "authority", "unchanged", "missing", "unbound"])
async def test_successful_process_cannot_hide_blocker_or_repeat(tmp_path, kind):
    store = EpisodeStore(tmp_path / "episode", dict(task_id="T", contract_digest="C"), 300, "workspace")
    packet = {"proposal": {"method": {"estimator": "Exact synthetic replay required"}}}
    stages = []
    async def perform(stage, *_):
        stages.append(stage)
        if stage != "author":
            return {"status": "pass"}
        path = tmp_path / "summary"
        finding = dict(kind="method" if kind == "unbound" else kind, field="estimator",
            quote="different" if kind == "unbound" else "Exact synthetic",
            observed="Reproduction did not match", verification="Recompute fixture")
        if kind != "missing":
            path.write_text(json.dumps(dict(outcome="blocked", findings=[finding])
                if kind != "unchanged" else dict(outcome="implemented", findings=[])))
        return {"status": "pass", **author_outcome(path, packet)}
    episode = EngineeringEpisode(store, EngineeringEpisodePolicy(focused_tests=["tests/test_signal.py"]),
                                 lambda: "same", perform)
    state = await episode.run()
    assert state == await episode.run()
    assert stages == ["prepare", "author"]
    assert state["repairs"] == 0 and state["model_calls"] == 1
    if kind in {"unbound","missing"}:
        assert state["reason"] == "author_blocked"
    elif kind == "unchanged":
        assert state["reason"] == "no_progress"
    else:
        assert state["reason"] == "upstream_" + kind
        assert state["open_findings"]["receipt"] == state["events"][-1]["receipt_id"]


def test_constructive_fixture_matches_local_numpy():
    np = pytest.importorskip("numpy")
    for n in (2, 7, 29):
        eye = np.eye(n)
        q, _ = np.linalg.qr(eye)
        result = identity_qr(n)
        assert result['q_comparison']['different_values'] == int(np.count_nonzero(q != eye))
        assert result['q_comparison']['zero_normalized_bytes_equal'] == (
            np.where(q == 0, 0., q).tobytes() == eye.tobytes())
        assert result["q_bytes_equal"] == (q.tobytes() == eye.tobytes())
        assert result["negative_zeros"] == int(np.sum((q == 0) & np.signbit(q)))
    with pytest.raises(ValueError):
        identity_qr(129)


def test_matching_contract_modules():
    root = Path(__file__).resolve().parents[2]
    for name in ("engineering_findings.py", "numerical_gate.py"):
        assert (root/"worker/src/swarm_worker"/name).read_bytes() == (root/"backend/app/contracts"/name).read_bytes()
