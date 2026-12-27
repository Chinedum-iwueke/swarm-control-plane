"""Read-only RI baseline. Run collect on the reporting host; keep packets private."""

import argparse
import hashlib
import json
import secrets
import sys
import time
from pathlib import Path

VERSION = "rq001-dev-v1"
DEPTH = 2
KINDS = ("direct", "paraphrase", "rival", "absent")
# The last case per route asks for an unobservable future realized outcome.
CASES = {
    "literature_linked": (
        "How does investor underreaction to earnings surprises explain post earnings announcement drift?",
        "Why might prices keep moving after unexpectedly good corporate profits become public?",
        "Can transaction costs or illiquidity explain apparent post earnings announcement drift?",
        "What was the realized post earnings announcement drift of Bybit tokens in January 2099?",
    ),
    "external": (
        "How do monetary policy announcement surprises affect intraday asset prices?",
        "Why do traders reprice risky holdings when central banks unexpectedly tighten?",
        "How can central bank information effects confound identification of monetary policy shocks?",
        "What was the realized BTC price response to the January 2099 central bank announcement?",
    ),
    "statistical": (
        "What mechanisms generate lead-lag cross-correlations in short horizon asset returns?",
        "Why might one security move first and another follow minutes later?",
        "How does nonsynchronous trading cause spurious return predictability across securities?",
        "What was the measured RVNUSDT to XLMUSDT five minute return correlation in January 2099?",
    ),
    "market_microstructure": (
        "How does dealer inventory management cause short term price reversals?",
        "Why might a liquidity provider unwind exposure and undo a recent price move?",
        "How can bid ask bounce mimic a reversal in transaction prices?",
        "What was Bybit's realized order book imbalance for XVGUSDT in January 2099?",
    ),
    "structural_relative_value": (
        "How do arbitrage constraints affect convergence of futures basis to spot?",
        "Why might the price of a delivery contract stay above the cash market despite a trading opportunity?",
        "Can stale index quotations produce apparent futures mispricing?",
        "What was the realized TOWNSUSDT mark to index premium on Bybit in January 2099?",
    ),
    "regime_portfolio": (
        "How does increasing asset correlation affect portfolio diversification during market stress?",
        "Why can holding many different investments stop protecting against losses in a crash?",
        "How does conditioning on high volatility bias measured correlations during crises?",
        "What was the realized equal weight drawdown of VVVUSDT and WCTUSDT in January 2099?",
    ),
}


def digest(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, allow_nan=False).encode()
    ).hexdigest()


def collect(*, adapter=None, compare=None, cases=CASES):
    from app.db.session import SessionLocal
    from app.schemas.retrieval import HybridRetrievalRequest
    from app.services.evidence import EvidenceAccessContext
    from app.services.retrieval import _hybrid_search, projection_status
    from sqlalchemy import text

    project = "systematic-research"
    access = EvidenceAccessContext("irb-offline", frozenset({project}), "internal")
    with SessionLocal() as db:
        db.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
        db.execute(text("SET LOCAL statement_timeout='8s'"))
        state, corpus, stale = projection_status(db)
        if stale or not corpus:
            raise ValueError("stale projection")
        data = {
            "version": VERSION,
            "fixture": digest(cases),
            "corpus": corpus,
            "epoch": state.source_epoch,
            "runs": {},
        }
        for route, questions in cases.items():
            for kind, q in zip(KINDS, questions, strict=True):
                req = HybridRetrievalRequest(
                    query=q, project=project, limit=18, scientific_types=["paragraph"]
                )
                start = time.monotonic()
                if compare is not None:
                    variants = compare(db, req, access, _hybrid_search)
                    for name, result in variants.items():
                        data.setdefault("arms", {}).setdefault(name, {})[
                            route + ":" + kind
                        ] = capture(result, project, corpus, q, result["ms"])
                    continue
                if adapter is None:
                    result = _hybrid_search(db, req, access)
                else:
                    result = adapter(db, req, access, _hybrid_search)
                data["runs"][route + ":" + kind] = capture(
                    result, project, corpus, q, round(1000 * (time.monotonic() - start))
                )
        return data


def capture(result, project, corpus, q, ms):
    if result["stale"] or result["corpus_digest"] != corpus:
        raise ValueError("projection changed")
    docs = []
    for hit in result["hits"][:DEPTH]:
        if (
            hit["access_class"] not in {"internal", "public"}
            or hit["project"] != project
            or hit["scientific_type"] != "paragraph"
        ):
            raise ValueError("ineligible hit")
        docs.append(
            {
                "object": str(hit["object_id"]),
                "digest": hit["citation"]["content_digest"],
                "text": hit["text"],
            }
        )
    return {
        "query": q,
        "docs": docs,
        "abstained": result["abstained"],
        "ms": ms,
        **(
            {"adaptive_trace": result["adaptive_trace"]}
            if "adaptive_trace" in result
            else {}
        ),
    }


def mask(data, seed, cases=CASES):
    expected = {
        r + ":" + k: q
        for r, qs in cases.items()
        for k, q in zip(KINDS, qs, strict=True)
    }
    if (
        data["version"] != VERSION
        or data["fixture"] != digest(cases)
        or {k: v["query"] for k, v in data["runs"].items()} != expected
    ):
        raise ValueError("fixture mismatch")
    pool = {}
    for key, run in data["runs"].items():
        docs = run["docs"]
        if (
            len(docs) > DEPTH
            or len({d["object"] for d in docs}) != len(docs)
            or run["abstained"] is not (not docs)
        ):
            raise ValueError("bad retrieval depth or duplicate")
        route, kind = key.split(":")
        prompt = cases[route][0] if kind == "paraphrase" else run["query"]
        for rank, doc in enumerate(docs):
            pool.setdefault((prompt, doc["text"]), []).append([key, rank])
    cards, index = [], {}
    for i, pair in enumerate(sorted(pool, key=lambda p: digest([seed, p]))):
        label = f"P{i + 1:03}"
        cards.append({"id": label, "question": pair[0], "passage": pair[1]})
        index[label] = pool[pair]
    return {"version": VERSION, "cards": cards}, index


def score(data, seed, labels, cases=CASES):
    packet, index = mask(data, seed, cases)
    grades = labels["grades"]
    if (
        labels["packet"] != digest(packet)
        or labels["snapshot"] != digest(data)
        or set(grades) != set(index)
        or any(type(v) is not int or not 0 <= v <= 3 for v in grades.values())
    ):
        raise ValueError("unbound or incomplete grades")
    rows = {k: [None] * len(v["docs"]) for k, v in data["runs"].items()}
    for label, refs in index.items():
        for key, rank in refs:
            rows[key][rank] = grades[label]
    results = {}
    for kind in KINDS:
        keys = [r + ":" + kind for r in cases]
        results[kind] = {
            "queries": len(keys),
            "empty": sum(not rows[k] for k in keys),
            "abstained": sum(data["runs"][k]["abstained"] for k in keys),
            "useful_queries": sum(any(g >= 2 for g in rows[k]) for k in keys),
            "useful_passages": sum(g >= 2 for k in keys for g in rows[k]),
            "returned": sum(len(rows[k]) for k in keys),
        }
    return {
        "snapshot": digest(data),
        "corpus": data["corpus"],
        "epoch": data["epoch"],
        "fixture": data["fixture"],
        "by_kind": results,
        "grades_by_rank": rows,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("step", choices=["collect", "mask", "score"])
    parser.add_argument("directory", nargs="?", type=Path)
    args = parser.parse_args()
    if args.step == "collect":
        print(json.dumps(collect()))
    elif args.step == "mask":
        data = json.load(sys.stdin)
        seed = secrets.token_hex(16)
        packet, _ = mask(data, seed)
        args.directory.mkdir(mode=0o700)
        for name, obj in (("snapshot", data), ("seed", seed), ("packet", packet)):
            (args.directory / (name + ".json")).write_text(json.dumps(obj))
        print(json.dumps({"packet": digest(packet), "snapshot": digest(data)}))
    else:
        print(
            json.dumps(
                score(
                    json.loads((args.directory / "snapshot.json").read_text()),
                    json.loads((args.directory / "seed.json").read_text()),
                    json.load(sys.stdin),
                ),
                indent=2,
            )
        )
