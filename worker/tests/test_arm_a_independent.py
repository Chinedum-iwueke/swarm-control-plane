import httpx
from decimal import Decimal as D

from arm_a_mover_history import BTC, build
from arm_a_start_ready import launch


def test_no_backfill_or_future_selection():
    book = {k: (D(99), D(100), "r") for k in ("A", "B", "C", BTC)}
    samples = [(1000, "x", book, ["A", "B"]), (901000, "y", book, ["A", "C"])]
    report = build(samples)
    assert report["pairs"][0][-1] == ["A", "B"]
    assert report["history"][0][1] < -100
    samples[-1] = (901000, "y", {k: v for k, v in book.items() if k != "B"}, ["A", "C"])
    assert not build(samples)["history"]


def test_independent_start_and_no_restart_of_paused_operator_book():
    sent = []

    def respond(request):
        if request.method == "POST":
            import json

            ref = json.loads(request.content)["mandate"]
            sent.append(ref)
            if ref == "1" * 64:
                return httpx.Response(403)
            return httpx.Response(200, json={"mandate": ref, "action": "start"})
        health = dict(
            watchdog=True,
            capacity=True,
            competency_ok=True,
            specs_until=10,
            journal=True,
            revision=0,
            quantity="0",
        )
        rows = [
            dict(
                mandate=str(i) * 64,
                configured=True,
                active=True,
                online=True,
                action="pause",
                calls=0,
                revision=int(i == 2),
                health=health,
            )
            for i in range(1, 6)
        ]
        return httpx.Response(200, json=dict(agents=rows, mode="paper_only", now_ms=1))

    with httpx.Client(
        transport=httpx.MockTransport(respond), base_url="http://localhost"
    ) as c:
        result = launch(c, ["1" * 64, "2" * 64, "5" * 64], timeout=1)
    assert sent == ["1" * 64, "5" * 64]
    assert result["5" * 64] == "recorded" and result["2" * 64] == "operator_controlled"
