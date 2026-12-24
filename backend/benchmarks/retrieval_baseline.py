"""Offline IRB-R pilot. Run with backend on PYTHONPATH and a reporting DB."""

import argparse
import hashlib
import json
import math
import sys
from collections import Counter
from pathlib import Path
from statistics import mean, median
from time import perf_counter
from uuid import UUID

from app.db.session import SessionLocal
from app.schemas.retrieval import HybridRetrievalRequest
from app.services.evidence import EvidenceAccessContext, get_evidence_object
from app.services.retrieval import (
    _authorized_projections,
    _hybrid_search,
    projection_status,
)
from sqlalchemy import text

PROJECT = "systematic-research"
ACCESS = EvidenceAccessContext("irb-offline", frozenset({PROJECT}), "internal")


def score(expected, hits):
    # Unjudged passages are not known negatives. Report only known-item metrics.
    ranks = [i for i, item in enumerate(hits[:20], 1) if item in expected]
    if not expected or len(set(hits)) != len(hits):
        raise ValueError("nonempty judgments and unique retrieval results required")
    return {
        "recall10": sum(i <= 10 for i in ranks) / len(expected),
        "recall20": len(ranks) / len(expected),
        "rr20": 1 / ranks[0] if ranks else 0,
        "complete20": int(len(ranks) == len(expected)),
    }


def graded_scores(grades, hits, k=10):
    """Use only with pooled judgments; never count unseen documents as irrelevant."""
    if (
        k < 1
        or len(hits) != len(set(hits))
        or any(g not in range(4) for g in grades.values())
    ):
        raise ValueError("expected unique hits and relevance grades 0..3")
    if any(item not in grades for item in hits[:k]):
        raise ValueError("unjudged passage in scored cutoff")
    ranked = [grades[item] for item in hits[:k]]

    def gain(values):
        return sum((2**g - 1) / math.log2(i + 2) for i, g in enumerate(values))

    ideal = gain(sorted(grades.values(), reverse=True)[:k])
    return {
        "precision": sum(g > 0 for g in ranked) / k,
        "ndcg": gain(ranked) / ideal if ideal else None,
    }


def validate(packet):
    if packet["version"] != "IRB-R-1" or packet["split"] != "development":
        raise ValueError("only development cases may run here")
    ids, queries = set(), set()
    for case in packet["cases"]:
        if case["id"] in ids or not case["anchors"]:
            raise ValueError("duplicate case or missing anchor")
        ids.add(case["id"])
        for kind in ("direct", "paraphrase"):
            query = case[kind].strip().casefold()
            if not query or query in queries:
                raise ValueError("empty or repeated query")
            queries.add(query)
    if not ids:
        raise ValueError("empty benchmark")


def check(db, packet):
    state, digest, stale = projection_status(db)
    if stale or digest != packet["corpus"] or state.source_epoch != packet["epoch"]:
        raise ValueError("stale or different corpus; re-adjudicate before comparison")


def run(
    packet,
    *,
    compare=False,
    diagnostic=False,
    semantic_model=None,
    contextual_index=None,
    index_sha256=None,
    cross_encoder=None,
):
    validate(packet)
    if (contextual_index is None) != (index_sha256 is None) or (
        contextual_index and not semantic_model
    ):
        raise ValueError("Contextual comparison requires model, index and digest")
    reranker = None
    if cross_encoder:
        if not contextual_index:
            raise ValueError("Cross-encoder comparison requires a contextual index")
        from benchmarks.contextual_index import CrossEncoder

        reranker = CrossEncoder(cross_encoder)
    index = None
    alternative = "ranked_pool"
    if semantic_model:
        if compare:
            raise ValueError("Choose either broad ranking or semantic comparison")
        from benchmarks.semantic_index import SemanticIndex

        with SessionLocal() as db:
            db.execute(
                text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            )
            # Index construction scans the authorized scope once, outside the timed trials.
            db.execute(text("SET LOCAL statement_timeout = '60s'"))
            check(db, packet)
            scope = HybridRetrievalRequest(
                query="index scope", project=PROJECT, limit=20
            )
            if contextual_index:
                index = SemanticIndex.contextual(
                    semantic_model, contextual_index, index_sha256, db, scope, ACCESS
                )
            else:
                index = SemanticIndex(semantic_model, db, scope, ACCESS)
        alternative = "semantic_pool"
        compare = True
    rows = []
    for case in packet["cases"]:
        for kind in ("direct", "paraphrase"):
            req = HybridRetrievalRequest(query=case[kind], project=PROJECT, limit=20)
            with SessionLocal() as db:
                db.execute(
                    text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
                )
                db.execute(
                    text(
                        "SET LOCAL statement_timeout = '60s'"
                        if diagnostic
                        else "SET LOCAL statement_timeout = '8s'"
                    )
                )
                check(db, packet)
                for key, digest in case["anchors"].items():
                    obj = get_evidence_object(db, UUID(key), ACCESS, audit=False)
                    if obj.content_digest != digest:
                        raise ValueError("reference changed")
                # Same ranker, authorization and hydration; no activity events or writes.
                variants = [False, True] if compare else [False]
                if len(rows) % 2:
                    variants.reverse()
                if reranker:
                    variants.append("reranked")
                    # LIMIT without ORDER BY can vary even within one DB snapshot.
                    # Charge the single shared authorized read to each arm.
                    started = perf_counter()
                    pool = _authorized_projections(db, req, ACCESS)
                    pool_ms = round(1000 * (perf_counter() - started), 3)
                trials = {}
                for ranked in variants:
                    trace = {UUID(key): "" for key in case["anchors"]}
                    options = (
                        {"semantic_index": index}
                        if ranked and index is not None
                        else {"ranked_pool": ranked}
                    )
                    if reranker:
                        options["paired_projections"] = pool
                    if ranked == "reranked":
                        options["reranker"] = reranker
                    result = _hybrid_search(
                        db, req, ACCESS, anchor_trace=trace, **options
                    )
                    if reranker:
                        timing = result["timings_ms"]
                        timing["total"] = round(timing["total"] + pool_ms, 3)
                    trials[ranked] = (result, trace)
                result, trace = trials[False]
                hits = [str(hit["object_id"]) for hit in result["hits"]]
                if any(
                    not stage or (stage == "returned") != (str(key) in hits)
                    for key, stage in trace.items()
                ):
                    raise ValueError("anchor trace and hydrated results disagree")
                metrics = score(case["anchors"], hits)
                if "grades" in case:
                    metrics.update(graded_scores(case["grades"], hits))
                rows.append(
                    {
                        "case": case["id"],
                        "kind": kind,
                        "ms": result["timings_ms"]["total"],
                        **({"shared_pool_ms": pool_ms} if reranker else {}),
                        "anchor_stages": dict(Counter(trace.values())),
                        "candidate_counts": result["candidate_counts"],
                        **metrics,
                    }
                )
                for variant in variants:
                    if not variant:
                        continue
                    name = "reranked" if variant == "reranked" else alternative
                    alternate, stages = trials[variant]
                    if (
                        variant == "reranked"
                        and alternate["shortlist_digest"]
                        != trials[True][0]["shortlist_digest"]
                    ):
                        raise ValueError("Reranker received a different candidate list")
                    alt_hits = [str(hit["object_id"]) for hit in alternate["hits"]]
                    if any(
                        not stage or (stage == "returned") != (str(key) in alt_hits)
                        for key, stage in stages.items()
                    ):
                        raise ValueError(
                            "alternate trace and hydrated results disagree"
                        )
                    rows[-1][name] = {
                        "ms": alternate["timings_ms"]["total"],
                        "candidate_counts": alternate["candidate_counts"],
                        "anchor_stages": dict(Counter(stages.values())),
                        "transitions": dict(
                            Counter(f"{v}->{stages[k]}" for k, v in trace.items())
                        ),
                        **score(case["anchors"], alt_hits),
                        **(
                            graded_scores(case["grades"], alt_hits)
                            if "grades" in case
                            else {}
                        ),
                    }
                    if index is not None:
                        ranks = alternate["semantic_trace"]
                        rows[-1][name]["shortlist_digest"] = alternate[
                            "shortlist_digest"
                        ]
                        rows[-1][name]["semantic_anchor_ranks"] = sorted(ranks.values())
                if index is not None:
                    print(case["id"], kind, "complete", file=sys.stderr)
    summaries = {}
    for kind in ("direct", "paraphrase", "all"):
        subset = [row for row in rows if kind == "all" or row["kind"] == kind]
        times = sorted(row["ms"] for row in subset)
        summaries[kind] = dict(
            count=len(subset),
            anchor_stages=dict(
                sum((Counter(row["anchor_stages"]) for row in subset), Counter())
            ),
            median_ms=median(times),
            p95_ms=times[math.ceil(0.95 * len(times)) - 1],
            **{
                k: mean(row[k] for row in subset)
                for k in ("recall10", "recall20", "rr20", "complete20")
            },
        )
        if compare:
            summaries[kind][alternative] = paired_summary(subset, alternative)
        if reranker:
            summaries[kind]["reranked"] = paired_summary(subset, "reranked")
    return {
        "benchmark": packet["version"],
        **({"cross_encoder": reranker.metadata} if reranker else {}),
        **(
            {
                "semantic_index": index.metadata,
                "comparison": "incumbent + independent semantic RRF",
            }
            if index is not None
            else {}
        ),
        "diagnostic_only": diagnostic,
        "statement_timeout_seconds": 60 if diagnostic else 8,
        "corpus": packet["corpus"],
        "epoch": packet["epoch"],
        "fixture": hashlib.sha256(
            json.dumps(packet, sort_keys=True).encode()
        ).hexdigest(),
        "projection": result["projection_version"],
        "calibration": result["calibration"],
        "channels": req.channels,
        "fusion": req.fusion,
        "project": PROJECT,
        "summary": summaries,
        "cases": rows,
    }


def paired_summary(rows, variant="ranked_pool"):
    transitions = Counter()
    for row in rows:
        transitions.update(row[variant]["transitions"])
    times = sorted(row[variant]["ms"] for row in rows)
    return {
        "transitions": dict(transitions),
        "median_ms": median(times),
        "p95_ms": times[math.ceil(len(times) * 0.95) - 1],
        "median_ms_delta": median(row[variant]["ms"] - row["ms"] for row in rows),
        "deltas": {
            key: mean(row[variant][key] - row[key] for row in rows)
            for key in ("recall10", "recall20", "rr20", "complete20")
        },
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    parser.add_argument("--compare", action="store_true")
    parser.add_argument("--semantic-model", type=Path)
    parser.add_argument("--contextual-index", type=Path)
    parser.add_argument("--index-sha256")
    parser.add_argument("--cross-encoder", type=Path)
    parser.add_argument(
        "--diagnostic",
        action="store_true",
        help="60s per statement for offline diagnosis only; not a latency pass",
    )
    args = parser.parse_args()
    print(
        json.dumps(
            run(
                json.loads(args.input.read_text()),
                compare=args.compare,
                semantic_model=args.semantic_model,
                contextual_index=args.contextual_index,
                index_sha256=args.index_sha256,
                cross_encoder=args.cross_encoder,
                diagnostic=args.diagnostic,
            ),
            indent=2,
        )
    )
