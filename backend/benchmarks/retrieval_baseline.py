"""Offline IRB-R pilot. Run with backend on PYTHONPATH and a reporting DB."""

import hashlib
import json
import math
import sys
from pathlib import Path
from statistics import mean, median
from uuid import UUID

from app.db.session import SessionLocal
from app.schemas.retrieval import HybridRetrievalRequest
from app.services.evidence import EvidenceAccessContext, get_evidence_object
from app.services.retrieval import _hybrid_search, projection_status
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


def run(packet):
    validate(packet)
    rows = []
    for case in packet["cases"]:
        for kind in ("direct", "paraphrase"):
            req = HybridRetrievalRequest(query=case[kind], project=PROJECT, limit=20)
            with SessionLocal() as db:
                db.execute(
                    text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
                )
                db.execute(text("SET LOCAL statement_timeout = '8s'"))
                check(db, packet)
                for key, digest in case["anchors"].items():
                    obj = get_evidence_object(db, UUID(key), ACCESS, audit=False)
                    if obj.content_digest != digest:
                        raise ValueError("reference changed")
                # Same ranker, authorization and hydration; no activity events or writes.
                result = _hybrid_search(db, req, ACCESS)
                hits = [str(hit["object_id"]) for hit in result["hits"]]
                metrics = score(case["anchors"], hits)
                if "grades" in case:
                    metrics.update(graded_scores(case["grades"], hits))
                rows.append(
                    {
                        "case": case["id"],
                        "kind": kind,
                        "ms": result["timings_ms"]["total"],
                        **metrics,
                    }
                )
    summaries = {}
    for kind in ("direct", "paraphrase", "all"):
        subset = [row for row in rows if kind == "all" or row["kind"] == kind]
        times = sorted(row["ms"] for row in subset)
        summaries[kind] = dict(
            count=len(subset),
            median_ms=median(times),
            p95_ms=times[math.ceil(0.95 * len(times)) - 1],
            **{
                k: mean(row[k] for row in subset)
                for k in ("recall10", "recall20", "rr20", "complete20")
            },
        )
    return {
        "benchmark": packet["version"],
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


if __name__ == "__main__":
    print(json.dumps(run(json.loads(Path(sys.argv[1]).read_text())), indent=2))
