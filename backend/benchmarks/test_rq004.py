from benchmarks import rq004 as replay


def test_positive_bar_volume_does_not_identify_aggressor_side():
    def observe(trades):
        prices = [p for p, _, _ in trades]
        volume = sum(v for _, v, _ in trades)
        bar = prices[0], max(prices), min(prices), prices[-1], volume
        return bar, sum(v * side for _, v, side in trades)

    buying = [(100, 1, 1), (101, 8, 1), (102, 1, 1)]
    selling = [(100, 1, 1), (101, 8, -1), (102, 1, 1)]
    left, buy = observe(buying)
    right, sell = observe(selling)
    assert left == right and left[3] > left[0]
    assert buy == 10 and sell == -6


def test_stale_last_trade_creates_apparent_delayed_response():
    # The event precedes the close but follows the peer's last trade.
    # Synchronous repricing and actual delayed repricing look identical.
    trade_indices = [0, 1, 3]
    synchronous = [100, 99, 103, 103]
    delayed = [100, 99, 99, 103]
    observed = [[p[i] for i in trade_indices] for p in (synchronous, delayed)]
    assert observed[0] == observed[1] == [100, 99, 103]
    assert synchronous[3] - synchronous[2] == 0
    assert delayed[3] - delayed[2] == 4


def test_retained_seed_and_empty_search():
    windows = {"W1": "Old evidence"}
    pool = ["Old evidence", "New evidence", "Some evidence", "Third evidence"]
    assert replay.extend(pool, windows, "nothing") == 0
    assert replay.extend(pool, windows, "evidence") == 2
    assert windows == {"W1": "Old evidence", "W2": "New evidence", "W3": "Some evidence"}
    assert replay.extend(pool, windows, "third") == 1


def test_six_program_replay_and_mask(tmp_path, monkeypatch):
    study = replay.study
    observed = []

    def call(root, name, prompt, items, shapes, generate):
        observed.append(name)
        if name.startswith("plan"):
            return {k: {"target": "rival", "strategy": "boundary", "query": "rival"}
                    for k in items}
        if name.startswith("read"):
            return {k: {"windows": {w: {"grade":"none", "basis":"Not supported"} for w in item["windows"]},
                         "passage_analysis": {w: {"kind":"unrelated", "supports":[],
                                                  "transfer_limit":"No support here"}
                                              for w in item["windows"]},
                         "mechanism": [], "rival": [], "discriminator": [],
                         "claims": {role: {"proposition":"No evidence for "+role,
                                           "scope":"Outside sample", "transfer":"Not applicable",
                                           "gap":"Unknown", "contrary":[]} for role in study.ROLES},
                         "limitation":"No support in these texts."}
                    for k,item in items.items()}
        assert not items
        return {}

    monkeypatch.setattr(study, "call", call)
    seeds = {k: {"W1": "Original text"} for k in replay.cohort()}
    pools = {k: ["A rival appeared"] for k in seeds}
    cards = replay.investigate(tmp_path, pools, seeds, False)
    assert replay.investigate(tmp_path, pools, seeds, False) == cards
    output = study.author(tmp_path, cards, False, claim_study=(replay.CLAIM_PROMPT, replay.with_claims))
    groups, lookup = study.mask(tmp_path, output)
    assert len(groups) == 20 and len(lookup) == 120
    for group in groups.values():
        assert len({lookup[k][1] for k in group}) == 6
        for label, item in group.items():
            assert set(item) == {"question", "windows", "assessment", "proposal"}
            arm, key = lookup[label]
            assert output[arm][key]["research_track"] == "exploratory_lead"
            assert item["proposal"]["decision"] == "abstain"
