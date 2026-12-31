from pathlib import Path
from unittest.mock import Mock
from types import SimpleNamespace

import pytest
from app.contracts import discovery_delivery as delivery
from app.services import alpha_discovery


def test_contract_parity_and_capacity_before_task_creation(monkeypatch):
    path = (
        Path(__file__).resolve().parents[2]
        / "worker/src/swarm_worker/discovery_delivery.py"
    )
    assert path.read_bytes() == Path(delivery.__file__).read_bytes()
    persist = Mock()
    monkeypatch.setattr(alpha_discovery, "persist_new_task", persist)
    with pytest.raises(ValueError, match="required inline evidence"):
        alpha_discovery._task(
            None,
            None,
            None,
            "intelligence",
            {
                "investigation_round": {"step": "gap"},
                "research_intelligence": {"citations": [{"text": "a" * 900001}]},
            },
        )
    persist.assert_not_called()


def test_producer_binds_delivery_without_rewriting_context(monkeypatch):
    from uuid import uuid4

    mandate = SimpleNamespace(
        id=uuid4(), mandate_digest="a" * 64, budget={"maximum_candidates_per_cycle": 2}
    )
    cycle = SimpleNamespace(id=uuid4(), ordinal=1)
    context = {
        "lake_catalog": {"availability": [{"symbol": "X", "rows": "1" * 1200}] * 1000}
    }
    monkeypatch.setattr(alpha_discovery, "persist_new_task", Mock())
    task = alpha_discovery._task(None, mandate, cycle, "intelligence", context)
    assert task.input_contract["context"] == context
    assert (
        task.approval_policy["discovery_delivery"] == delivery.plan_delivery(context)[1]
    )
