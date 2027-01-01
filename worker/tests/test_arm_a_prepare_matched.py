from types import SimpleNamespace

import arm_a_prepare_matched as screen
import arm_a_reflect as observer
import arm_a_supervisor as supervisor
import pytest


def data():
    rows, quotes = {}, []
    for sym, change in zip(
        ["BTC", "ETH", "GG", "HH", "JJ", "KK", "LL", "MM", "NN", "OO"],
        [0, 0, 0.2, 0.3, 0.25, 0.9, -0.3, -0.4, -0.2, -0.8],
    ):
        symbol = sym + "USDT"
        rows["bybit:linear:" + symbol] = dict(
            product="linear_usdt_perpetual", status="Trading", revision="r"
        )
        quotes.append(
            dict(
                symbol=symbol,
                price24hPcnt=str(change),
                bid1Price="99.99",
                ask1Price="100.01",
                bid1Size="2",
                ask1Size="3",
                turnover24h="9000000",
                highPrice24h="140",
                lowPrice24h="70",
                markPrice="100",
                lastPrice="100",
                indexPrice="100",
            )
        )
    quotes[5]["turnover24h"] = "4000"
    quotes[-1]["bid1Price"] = "97"
    return rows, quotes


def test_balanced_screen_and_matched_roles():
    rows, tickers = data()
    picks = screen.select(rows, tickers)
    assert picks == screen.select(rows, list(reversed(tickers)))
    assert [p["symbol"][:-4] for p in picks] == [
        "BTC",
        "ETH",
        "HH",
        "JJ",
        "GG",
        "MM",
        "LL",
        "NN",
    ]
    plan = screen.draft([p["symbol"] for p in picks])
    agents = plan["agents"]
    assert plan["order_rights"] is False and len({a["portfolio"] for a in agents}) == 5
    assert [a["slot"] for a in agents if a["challenge"]] == [2, 4]
    assert (
        agents[4]["cohort"] == "self_managed" and agents[4]["challenged_peer_slot"] == 4
    )
    with pytest.raises(ValueError, match="duplicate"):
        screen.select(rows, tickers + tickers)
    tickers[2]["ask1Size"] = "0"
    with pytest.raises(ValueError, match="insufficient"):
        screen.select(rows, tickers)


def test_fleet_needs_timely_private_observation_and_sync(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("ARM_A_SHARED_FRAME", "shared")
    monkeypatch.setattr(observer.time, "time_ns", lambda: 100000000000)
    monkeypatch.setattr(supervisor, "now", lambda: 100000)
    book = SimpleNamespace(
        mandate="trial",
        terms={
            "max_quote_age_ms": 5000,
            "bybit_linear_perpetual": ["BTCUSDT", "ETHUSDT"],
        },
    )
    assert not supervisor.observer_ready(book)
    observer.heartbeat(tmp_path, "sync", "trial")
    points = {"bybit:linear:BTCUSDT": 99000}
    for ts in [None, 94999, 100001, 99000]:
        if ts:
            points["bybit:linear:ETHUSDT"] = ts
        observer.heartbeat(tmp_path, "feed", "trial", quotes=points)
        assert supervisor.observer_ready(book) == (ts == 99000)
    observer.heartbeat(tmp_path, "sync", "foreign")
    assert not supervisor.observer_ready(book)
    assert supervisor.feed_required({}, {"quantity": "1"})


def test_queue_conflict_cannot_signal_observer_readiness(tmp_path):
    with observer.sqlite3.connect(":memory:") as db:
        observer.initialize(db)
        db.execute("INSERT INTO spool VALUES ('token','{}')")
        client = SimpleNamespace(
            post=lambda *args, **kw: SimpleNamespace(status_code=409),
            get=lambda *args, **kw: SimpleNamespace(
                raise_for_status=lambda: SimpleNamespace(json=lambda: [])
            ),
        )
        args = (
            client,
            db,
            "agent",
            "mandate",
            b"test" * 10,
            b"feed" * 10,
            "commit",
            tmp_path,
        )
        assert observer.cycle(*args) is False
        assert observer.cycle(*args) is True


def test_model_only_receives_selected_detail():
    from arm_a_decide import bound_attention

    context = dict(
        comparison_market=list(range(100)),
        discovery={"eligible": ["BTCUSDT"]},
        market=[{"listing": "a"}],
        account=dict(rules={"a": 1, "b": 2}),
    )
    payload = bound_attention(dict(context), context)
    assert "comparison_market" not in payload and payload["account"]["rules"] == {
        "a": 1
    }
    assert len(context["account"]["rules"]) == 2


def test_expanded_limits_require_explicit_100_contract_draft():
    with pytest.raises(ValueError):
        screen.expanded_limits(screen.draft(["BTCUSDT"]))
    plan = screen.draft([f"T{i}USDT" for i in range(100)])
    assert plan["managed_outer"]["loss_cents"] == 900
    screen.expanded_limits(plan)
    assert not plan["order_rights"]
    assert plan["managed_outer"] == dict(
        loss_cents=3200,
        daily_drawdown_usdt_cents=4000,
        total_drawdown_usdt_cents=4000,
        max_exposure_usdt_cents=7500,
        max_hold_seconds=900,
        buffer_cents=10000,
    )


def test_liquid_union_backfills_without_hiding_top_mover():
    keys = [f"bybit:linear:T{i}USDT" for i in range(101)]
    board = {"eligible": keys, "monitored": keys[:100]}
    ticks = {
        f"T{i}USDT": {
            "bid1Price": "1",
            "ask1Price": "1.01",
            "bid1Size": "75",
            "ask1Size": "75",
        }
        for i in range(101)
    }
    ticks["T0USDT"]["ask1Size"] = "1"
    assert screen.liquid_union(board, ticks) == keys[1:]
    assert board["monitored"] == keys[:100]
    ticks["T1USDT"]["bid1Size"] = "74"
    with pytest.raises(ValueError, match="depth"):
        screen.liquid_union(board, ticks)


def test_depth_backfill_uses_all_samples():
    keys = [f"bybit:linear:T{i}USDT" for i in range(101)]
    current = {
        f"T{i}USDT": {
            "bid1Price": "1",
            "ask1Price": "1.01",
            "bid1Size": "75",
            "ask1Size": "75",
        }
        for i in range(101)
    }
    past = current.copy()
    past.pop("T0USDT")
    assert screen.liquid_union({"eligible": keys}, current, [past]) == keys[1:]


def test_six_slots_no_activation():
    from arm_a_campaign import template

    design = template(
        {"bybit_linear_perpetual": [str(i) + "USDT" for i in range(10)]},
        1900000000000,
        600,
        30000,
    )
    assert [r["slot"] for r in design["slots"] if r["challenge_bps"]] == [2, 4]
    assert not design["activation"] and not design["order_rights"]
    assert (
        len(design["slots"]) == 6
        and design["slots"][-1]["initial_virtual_usdt"] == 5000
    )
