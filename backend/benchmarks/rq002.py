"""Offline only: one conditional query rewrite, never a new access scope."""

import json
import re

STOP = {
    "the",
    "how",
    "what",
    "does",
    "can",
    "did",
    "why",
    "with",
    "might",
    "during",
    "explain",
    "cause",
    "affect",
    "after",
    "before",
    "when",
    "across",
    "into",
    "short",
    "have",
    "from",
    "was",
    "which",
    "their",
    "about",
    "between",
}


def terms(text):
    return list(
        dict.fromkeys(
            t
            for t in re.findall(r"[a-z0-9]+(?:[-_][a-z0-9]+)*", text.lower())
            if t not in STOP and len(t) > 2
        )
    )


def rewrite(query, hits):
    # Never turn an exact entity/date lookup into a broad topical match.
    if re.search(r"\d|\b[A-Z]{2,}\b|[\"']", query):
        return None
    words = terms(query)
    if len(words) < 4:
        return None
    coverage = [set(terms(h["text"])) for h in hits[:2]]
    if any(set(words) <= row for row in coverage):
        return None
    frequency = {w: sum(w in row for row in coverage) for w in words}
    anchors = sorted(words, key=lambda w: (frequency[w], -len(w)))[:3]
    return " ".join(w for w in words if w in anchors)


def adaptive(db, req, access, search):
    first = search(db, req, access)
    if first["stale"]:
        raise ValueError("stale retrieval")
    alt = rewrite(req.query, first["hits"])
    queries = [req.query]
    runs = [first]
    if alt:
        queries.append(alt)
        second = search(db, req.model_copy(update={"query": alt}), access)
        if second["stale"] or second["corpus_digest"] != first["corpus_digest"]:
            raise ValueError("changed corpus")
        runs.append(second)
    combined = {}
    trace = []
    for query, run in zip(queries, runs, strict=True):
        ids = []
        for rank, h in enumerate(run["hits"], 1):
            if (
                h["project"] != req.project
                or h["scientific_type"] not in req.scientific_types
                or h["access_class"] not in ("internal", "public")
                or h["citation"]["object_id"] != h["object_id"]
            ):
                raise ValueError("wrong scope")
            digest = h["citation"]["content_digest"]
            ids.append(
                {
                    "object": str(h["object_id"]),
                    "digest": digest,
                    "graph_rank": h["channel_ranks"].get("graph"),
                    "coordinates": h["citation"]["coordinates"],
                }
            )
            combined.setdefault(digest, (rank, h))
        trace.append({"query": query, "sources": ids})
    if alt:
        # Coverage is only a ranking heuristic. Relevance needs blind grading.
        wanted = set(terms(req.query))
        ordered = sorted(
            combined.values(),
            key=lambda row: (-len(wanted.intersection(terms(row[1]["text"]))), row[0]),
        )
        hits = [h for _, h in ordered[: req.limit]]
    else:
        hits = first["hits"]
    return {
        "stale": False,
        "corpus_digest": first["corpus_digest"],
        "hits": hits,
        "abstained": not hits,
        "adaptive_trace": trace,
    }


if __name__ == "__main__":
    from benchmarks.rq001 import collect

    print(json.dumps(collect(adapter=adaptive), default=str))
