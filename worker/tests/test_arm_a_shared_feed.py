from arm_a_shared_feed import HistoryWorker
from bt.institutional.arm_a import Coverage


def test_history_worker_cutoff_and_gap(tmp_path):
    clock = 1900000000000
    row = {
        "stream": "subscribed",
        "product": "linear_usdt_perpetual",
        "category": "linear",
        "event": None,
        "revision": "a" * 64,
        "status": "Trading",
        "book": {"volume24h": "1000", "openInterest": "100"},
        "quote": {
            "view": {
                "bid": "99",
                "ask": "101",
                "bid_size": "1",
                "ask_size": "1",
                "markPrice": "100",
                "indexPrice": "100",
                "fundingRate": "0",
            }
        },
    }
    snapshot = Coverage(lambda: clock)
    snapshot.rows = {"s": row}
    snapshot.watch = {"s"}
    snapshot.health["linear"] = "ok"
    snapshot.last_scan["linear"] = clock

    def collect():
        frame = worker(snapshot, "a" * 40, b"k" * 32)["receipt"]["result"]
        assert frame["as_of"] == clock
        assert "research" not in row
        return frame["rows"][0]

    path = tmp_path / "history.sqlite"
    worker = HistoryWorker(path)
    try:
        for _ in range(3):
            row["quote"]["exchange_time"] = clock
            result = collect()
            assert result["research"]["at"] == clock
            clock += 5000
        assert result["research"]["windows"]["10"]["state"] == "ok"
        row["stream"] = "gap"
        result = collect()
        assert "research" not in result
    finally:
        worker.close()
    worker = HistoryWorker(path)
    try:
        row["stream"] = "subscribed"
        row["quote"]["exchange_time"] = clock
        result = collect()
        assert result["research"]["windows"]["10"]["state"] == "gap"
    finally:
        worker.close()
