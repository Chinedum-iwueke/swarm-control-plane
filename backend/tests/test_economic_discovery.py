from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

from app.services import daily_research
from app.services.economic_discovery import MICRO, RISK, VALUE, economic_slate


def catalog():
    return {
        "receipt_digest": "a" * 64,
        "availability": [
            dict(
                exchange="bybit",
                market="perp",
                symbol=name,
                dataset=field,
                timeframe="1m",
                actual_rows=525600,
                fetch_status="success",
                first_ts="2024-01-01T00:00:00Z",
                last_ts="2025-01-01T00:00:00Z",
            )
            for name in ["SOLUSDT", "ETHUSDT", "ADAUSDT", "XRPUSDT"]
            for field in ["ohlcv", "mark", "index"]
        ],
    }


def test_slate_reproducible_and_outcome_blind():
    data = catalog()
    slate = economic_slate(data, maximum_assets=3)
    assert [lead["program"] for lead in slate["leads"]] == [MICRO, VALUE, RISK]
    assert len(slate["leads"][-1]["instruments"]) == 3
    assert not any(lead["execution_authority"] for lead in slate["leads"])
    data["availability"].reverse()
    data["outcome"] = 999
    assert economic_slate(data, maximum_assets=3) == slate
    assert RISK in economic_slate(data, maximum_assets=1)["data_gaps"]


def test_missing_data_is_not_silently_imputed():
    data = catalog()
    for i, row in enumerate(data["availability"]):
        if row["dataset"] == "index":
            row["exchange"] = "binance"
        year = 2010 + 2 * (i // 3)
        row.update(
            first_ts=f"{year}-01-01T00:00:00Z", last_ts=f"{year + 1}-01-01T00:00:00Z"
        )
    assert set(economic_slate(data, maximum_assets=4)["data_gaps"]) == {VALUE, RISK}
    assert not economic_slate(
        data,
        maximum_assets=4,
        window={"start": "2025-01-01T00:00:00Z", "end": "2026-01-01T00:00:00Z"},
    )["leads"]
    data.pop("receipt_digest")
    assert not economic_slate(data, maximum_assets=4)["leads"]


def test_rotate_and_preserve_screen_slot(monkeypatch):
    monkeypatch.setattr(daily_research, "lake_inventory_summary", lambda db: catalog())
    monkeypatch.setattr(daily_research, "recent_screens", lambda db, now: [])
    monkeypatch.setattr(
        daily_research,
        "screen_questions",
        lambda *args: iter(
            [({"question": "screen?"}, {"mode": "pre_oos_screen", "trial_digest": "x"})]
        ),
    )
    program = SimpleNamespace(
        project="bulletproof-bt", program_key="M14-DAILY-SUPERVISED-RESEARCH"
    )
    history = []
    for i, kind in enumerate([MICRO, VALUE, RISK, "pre_oos_screen"]):
        q, sel = daily_research._discovery_proposal(
            None,
            program,
            datetime(2026, 12, 20, tzinfo=UTC) + timedelta(days=i),
            [q for _, q, _ in history],
            history,
        )
        assert sel.get("lead", {}).get("program", sel["mode"]) == kind
        history.append((i, q["question"], {"selection": sel}))
