"""Run with the Bulletproof data environment."""

import pytest
from arm_risk_history import archive, reduce_bars

pd = pytest.importorskip("pandas")


def sample():
    return pd.DataFrame(
        {
            "ts": pd.date_range("2020-01-01", periods=1441, freq="min", tz="UTC"),
            "open": 100,
            "low": 99,
            "high": 101,
            "close": 100,
            "symbol": "BTCUSDT",
        }
    )


def test_complete_utc_day_and_source_hash(tmp_path):
    table = sample()
    table.loc[1439, "close"] = 101
    table.loc[1440, "high"] = 300
    rows = reduce_bars(table)
    assert rows == [[1577836800, 10000, 10100, 9900, 10100]]
    assert reduce_bars(table.drop(1)) == []
    path = tmp_path / "archive.parquet"
    table.to_parquet(path)
    info = archive(path)
    assert info["bars"] == rows and len(info["parquet_sha256"]) == 64


@pytest.mark.parametrize(
    "issue", ["clock", "order", "duplicate", "symbol", "price", "precision", "nan"]
)
def test_invalid_input_fails_closed(issue):
    table = sample()
    if issue == "clock":
        table["ts"] = table.ts.dt.tz_localize(None)
    if issue == "order":
        table = table.iloc[::-1]
    if issue == "duplicate":
        table.loc[1, "ts"] = table.ts[0]
    if issue == "symbol":
        table.loc[1, "symbol"] = "OTHER"
    if issue == "price":
        table.loc[1, "high"] = 98
    if issue == "precision":
        table["open"] = 100.001
    if issue == "nan":
        table.loc[1, "low"] = float("nan")
    with pytest.raises(ValueError):
        reduce_bars(table)
