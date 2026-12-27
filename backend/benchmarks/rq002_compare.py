"""Read-only, cumulative RQ-002 ablations. No review or production writes."""

import json
import secrets
import sys
from pathlib import Path
from time import monotonic
from uuid import UUID

from benchmarks import rq001, rq002, rq002_questions, rq002_session

ARMS = ("baseline", "rewrite", "graph", "document")
CONTEXT_ARMS = ("baseline", "stable", "reasoned", "traversal", "context")


def cases(data):
    if data["fixture"] == rq001.digest(rq002_session.CASES):
        return rq002_session.CASES
    if data["fixture"] == rq001.digest(rq002_questions.CASES):
        return rq002_questions.CASES
    return rq001.CASES


def neighbors(db, req, access, seeds, mode):
    from app.models.ingestion import ScientificIngestionJob as Job
    from app.models.retrieval import EvidenceRetrievalProjection as Row
    from app.services.retrieval import _authorized_statement, get_evidence_object
    from sqlalchemy import select

    allowed = _authorized_statement(req, access)
    paths = {}
    for hit in seeds[:4]:
        key = hit["object_id"]
        if mode == "graph":
            ids = db.scalar(
                allowed.where(Row.object_id == key).with_only_columns(
                    Row.graph_neighbors
                )
            )
            for neighbor in sorted(ids or [], key=str)[:16]:
                paths.setdefault(neighbor, (key, None))
        else:
            source = get_evidence_object(db, key, access, audit=False)
            native = source.producer.get("native_id", "").split(":")
            if len(native) != 4 or native[0] != "ingestion" or native[3] != str(key):
                continue
            ids = db.scalar(
                select(Job.published_object_ids).where(
                    Job.id == UUID(native[1]),
                    Job.project == req.project,
                    Job.access_class == source.access_class,
                )
            )
            if not ids or key not in ids:
                continue
            pos = ids.index(key)
            for neighbor in ids[max(0, pos - 3) : pos + 4]:
                if neighbor != key:
                    paths.setdefault(
                        neighbor, (key, source.payload["artifact_object_id"])
                    )
    if not paths:
        return []
    extra = []
    for row in db.scalars(
        allowed.where(Row.object_id.in_(paths)).order_by(Row.object_id)
    ):
        parent, artifact = paths[row.object_id]
        obj = get_evidence_object(db, row.object_id, access, audit=False)
        if (
            obj.content_digest != row.content_digest
            or obj.project != req.project
            or obj.access_class != row.access_class
            or obj.payload["content_text"] != row.content_text
            or (artifact and obj.payload["artifact_object_id"] != artifact)
        ):
            raise ValueError("navigation binding mismatch")
        extra.append(
            {
                "object_id": row.object_id,
                "text": row.content_text,
                "project": row.project,
                "access_class": row.access_class,
                "scientific_type": row.scientific_type,
                "citation": {
                    "content_digest": row.content_digest,
                    "coordinates": obj.payload["coordinates"],
                },
                "parent": str(parent),
            }
        )
    return extra


def compare(db, req, access, search):
    start = monotonic()
    arms = {}

    def record(name, run):
        arms[name] = dict(run, ms=round(1000 * (monotonic() - start)))

    def tracked(*args):
        response = search(*args)
        if not arms:
            record("baseline", response)
        return response

    run = rq002.adaptive(db, req, access, tracked)
    record("rewrite", run)
    explore = len(run["adaptive_trace"]) > 1
    wanted = set(rq002.terms(req.query))
    for mode in ("graph", "document"):
        hits = run["hits"]
        additions = neighbors(db, req, access, hits, mode) if explore else []
        unique = {h["object_id"]: h for h in hits}
        trace = []
        for h in additions:
            trace.append(
                {
                    "parent": h["parent"],
                    "object": str(h["object_id"]),
                    "digest": h["citation"]["content_digest"],
                    "coordinates": h["citation"]["coordinates"],
                }
            )
            unique.setdefault(h["object_id"], h)
        if additions:
            hits = sorted(
                unique.values(),
                key=lambda h: -len(wanted.intersection(rq002.terms(h["text"]))),
            )[: req.limit]
        run = dict(
            run,
            hits=hits,
            adaptive_trace=[*run["adaptive_trace"], {"mode": mode, "sources": trace}],
        )
        record(mode, run)
    return arms


def split(data):
    names = ARMS if cases(data) is rq001.CASES else CONTEXT_ARMS
    if cases(data) is rq002_session.CASES:
        names = rq002_session.ARMS
    if set(data["arms"]) != set(names) or data["runs"]:
        raise ValueError("incomplete comparison")
    common = {k: v for k, v in data.items() if k != "arms"}
    return {name: dict(common, runs=data["arms"][name]) for name in names}


def mask(data, seed):
    pool = {}
    for name, snapshot in split(data).items():
        packet, index = rq001.mask(snapshot, seed, cases(data))
        for card in packet["cards"]:
            pair = card["question"], card["passage"]
            pool.setdefault(pair, []).append((name, card["id"]))
        if name == "session":
            for key, run in snapshot["runs"].items():
                route, kind = key.split(":")
                if kind == "absent":
                    continue
                question = (
                    cases(data)[route][0] if kind == "paraphrase" else run["query"]
                )
                state = run["adaptive_trace"]
                chosen = rq002_session.select(state)
                if chosen != run["selected"] or run["docs"] != [
                    state["pool"][i]["doc"] for i in chosen
                ]:
                    raise ValueError("selection does not match retained evidence")
                for i, item in state["pool"].items():
                    pair = question, item["doc"]["text"]
                    pool.setdefault(pair, []).append(("audit", (key, i)))
    cards, index = [], {}
    for i, pair in enumerate(sorted(pool, key=lambda p: rq001.digest([seed, p])), 1):
        key = f"P{i:03}"
        cards.append({"id": key, "question": pair[0], "passage": pair[1]})
        index[key] = pool[pair]
    return {"version": "rq002-pool-v1", "cards": cards}, index


def score(data, seed, labels):
    packet, index = mask(data, seed)
    if (
        labels["packet"] != rq001.digest(packet)
        or labels["snapshot"] != rq001.digest(data)
        or set(labels["grades"]) != set(index)
        or any(
            type(g) is not int or g not in range(4) for g in labels["grades"].values()
        )
    ):
        raise ValueError("unbound pooled grades")
    reports = {}
    for name, snapshot in split(data).items():
        grades = {
            k: labels["grades"][label]
            for label, refs in index.items()
            for arm, k in refs
            if arm == name
        }
        reports[name] = rq001.score(
            snapshot,
            seed,
            {
                "grades": grades,
                "snapshot": rq001.digest(snapshot),
                "packet": rq001.digest(rq001.mask(snapshot, seed, cases(data))[0]),
            },
            cases(data),
        )
    for name, report in reports.items():
        baseline = reports["baseline"]["grades_by_rank"]
        paired = {"gained": [], "lost": []}
        for key, grades in report["grades_by_rank"].items():
            if key.endswith(":absent"):
                continue
            was_useful = any(g >= 2 for g in baseline[key])
            is_useful = any(g >= 2 for g in grades)
            if was_useful != is_useful:
                paired["gained" if is_useful else "lost"].append(key)
        report["vs_baseline"] = paired
    if "session" in reports:
        audit = {}
        for label, refs in index.items():
            for arm, k in refs:
                if arm == "audit":
                    key, i = k
                    audit.setdefault(key, {})[i] = labels["grades"][label]
        reports["session"]["window_grades"] = audit
        reports["session"]["diagnostics"] = rq002_session.diagnostics(
            data["arms"]["session"], audit
        )
        reports["session"]["missed_useful_queries"] = [
            k
            for k, row in audit.items()
            if max(row.values()) >= 2
            and max(reports["session"]["grades_by_rank"][k], default=0) < 2
        ]
    return reports


def prepare(root, data):
    seed = secrets.token_hex(16)
    packet, _ = mask(data, seed)
    root.mkdir(mode=0o700)
    for k, value in {"snapshot": data, "seed": seed, "packet": packet}.items():
        (root / f"{k}.json").write_text(json.dumps(value))
    print(
        json.dumps(
            {
                "snapshot": rq001.digest(data),
                "packet": rq001.digest(packet),
                "cards": len(packet["cards"]),
                "epoch": data["epoch"],
                "corpus": data["corpus"],
            }
        )
    )


if __name__ == "__main__":
    if sys.argv[1] == "collect":
        print(json.dumps(rq001.collect(compare=compare), default=str))
    elif sys.argv[1] == "context":
        from benchmarks import rq002_context

        plans = rq002_questions.generate(Path(sys.argv[2]), replay_only=True)
        result = rq001.collect(
            compare=rq002_context.experiment(plans), cases=rq002_questions.CASES
        )
        print(json.dumps(result, default=str))
    elif sys.argv[1] == "prepare":
        prepare(Path(sys.argv[2]), json.load(sys.stdin))
    elif sys.argv[1] == "score":
        root = Path(sys.argv[2])
        print(
            json.dumps(
                score(
                    json.loads((root / "snapshot.json").read_text()),
                    json.loads((root / "seed.json").read_text()),
                    json.load(sys.stdin),
                )
            )
        )
    elif sys.argv[1] in ("review", "replay"):
        from benchmarks import rq001_review

        root = Path(sys.argv[2])
        if (
            rq001.digest(json.loads((root / "packet.json").read_text())) != sys.argv[4]
            or rq001.digest(json.loads((root / "snapshot.json").read_text()))
            != sys.argv[5]
        ):
            raise ValueError("wrong review packet or snapshot")
        rq001_review.judge.MODEL = sys.argv[3]
        print(
            json.dumps(
                rq001_review.adjudicate(
                    root,
                    sys.modules[__name__],
                    count=int(sys.argv[6]) if len(sys.argv) > 6 else 1,
                    replay_only=sys.argv[1] == "replay",
                )
            )
        )
