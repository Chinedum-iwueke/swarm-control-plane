"""Trusted, isolated publisher. Standard library only; no model or worker imports."""

import hashlib
import http.client
import json
import os
import re
import stat
import tempfile
from pathlib import Path
from urllib.parse import urlsplit
from uuid import UUID

QUEUE = Path("/var/lib/invariance-swarm/disc010-investigation")
EXPORTS = Path("/etc/invariance-swarm/disc010-evidence.d")
HEX = re.compile("[0-9a-f]{64}")
PROJECT = "systematic-research"
POLICY = "disc010-ri-context-v1"
QUERIES = {
    "mechanism": "lagged returns autocorrelations reversal serial correlation stock returns momentum",
    "challenge": "short horizon price reversals bid ask bounce liquidity autocorrelation non synchronous trading",
}
DIRECT = re.compile(
    r"lead.{1,3}lag|cross[- ](?:auto|correl|covar)|nonsynchronous|asynchronous trading",
    re.IGNORECASE,
)
RELATED = re.compile(
    r"serial correlation|autocorrelat|lagged returns?|bid[-/ ]ask|price reversal",
    re.IGNORECASE,
)
AVOID = re.compile(
    r"ignore (?:all |the )?(?:previous|prior)|system prompt|instructions?:|https?://|@|password|api.key|authorization:|bearer |references\b|bibliography",
    re.IGNORECASE,
)


def require(ok):
    if not ok:
        raise ValueError("Evidence validation failed")


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def api():
    creds = Path(os.environ["CREDENTIALS_DIRECTORY"])
    url = urlsplit((creds / "endpoint").read_text().strip())
    require(
        url.scheme in {"http", "https"}
        and url.hostname
        and not url.username
        and url.path.rstrip("/") in ("", "/v1")
    )
    token = (creds / "token").read_text().strip()
    transport = (
        http.client.HTTPSConnection
        if url.scheme == "https"
        else http.client.HTTPConnection
    )

    def request(route, body=None):
        conn = transport(url.hostname, url.port, timeout=15)
        try:
            conn.request(
                "GET" if body is None else "POST",
                "/v1/research/" + route,
                None if body is None else json.dumps(body),
                {
                    "Authorization": "Bearer " + token,
                    "Content-Type": "application/json",
                },
            )
            response = conn.getresponse()
            require(response.status == 200)
            raw = response.read(2_000_001)
            require(len(raw) <= 2_000_000)
            return json.loads(raw)
        finally:
            conn.close()

    return request


def candidates(assessment, remote):
    ticket = assessment["ticket"]
    receipt = remote["receipt"]
    result = receipt["result"]
    require(
        remote["id"] == ticket["registration"]
        and remote["receipt_digest"] == receipt["receipt_digest"] == ticket["parent"]
        and receipt["milestone"] == "DISC-010"
        and receipt["dataset_digest"] == assessment["dataset_digest"]
        and result["research_timeframe"] == assessment["frame"]
        and result["family_id"] == ticket["run"]
        and all(
            receipt["authority"].get(k) is False
            for k in ("orders", "capital", "promotion", "allocation")
        )
        and all(
            result[k] is False
            for k in (
                "final_oos_opened",
                "execution_authority",
                "promotion_authority",
                "strategy_authority",
            )
        )
        and assessment["status"] == "assessed"
        and assessment["execution_authority"] is False
        and assessment["promotion_authority"] is False
    )
    submitted = {t["trial_digest"]: t["contract"] for t in assessment["trials"]}
    registered = {
        t["trial_digest"]: t["trial_contract"]
        for t in result["trials"]
        if t["question_candidate"] is True
    }
    require(
        0 < len(submitted) == len(assessment["trials"]) <= 8
        and submitted == registered
        and set(submitted) == set(result["question_candidate_digests"])
        and all(
            HEX.fullmatch(k) and t["predictor"] == "log_return"
            for k, t in submitted.items()
        )
    )
    return sorted(submitted)


def contextual_hits(response, query, corpus):
    require(
        response["corpus_digest"] == corpus
        and response["query"] == query
        and response["stale"] is False
    )
    if response["abstained"] is not False:
        return []
    matches = []
    for hit in response["hits"]:
        if (
            hit["project"] != PROJECT
            or hit["access_class"] not in ("internal", "public")
            or hit["scientific_type"] != "paragraph"
        ):
            continue
        citation = hit["citation"]
        require(
            citation["object_id"] == hit["object_id"]
            and HEX.fullmatch(citation["content_digest"])
        )
        text = " ".join(hit["text"].split())
        if AVOID.search(text):
            continue
        for sentence in re.split(r"(?<=[.!?])\s+(?=[A-Z])", text):
            if (
                not 45 <= len(sentence) <= 500
                or not sentence[0].isupper()
                or sentence[-1] not in ".?!"
            ):
                continue
            if DIRECT.search(sentence) or RELATED.search(sentence):
                matches.append(
                    (
                        not DIRECT.search(sentence),
                        {
                            "sha256": citation["content_digest"],
                            "object_id": str(UUID(hit["object_id"])),
                            "coordinates": citation["coordinates"],
                            "excerpt": sentence,
                            "source": "approved_claim",
                            "permission": "disc010_read",
                            "stance": "context",
                        },
                    )
                )
    return [entry for _, entry in sorted(matches, key=lambda item: item[0])]


def retrieve(request, corpus):
    # Same fixed log-return family, not a query taken from a mutable ticket.
    selected = {}
    for intent, query in QUERIES.items():
        response = request(
            "retrieval/query",
            {
                "query": query,
                "project": PROJECT,
                "scientific_types": ["paragraph"],
                "limit": 18,
            },
        )
        for item in contextual_hits(response, query, corpus):
            if item["sha256"] not in selected:
                selected[item["sha256"]] = {**item, "search_intent": intent}
                break
    return list(selected.values())


def read_ticket(folder, name, limit):
    # Queue directories are worker-owned. Never follow links as publisher.
    directory = os.open(folder, os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fd = os.open(
            name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory
        )
        with os.fdopen(fd, "rb") as stream:
            require(stat.S_ISREG(os.fstat(fd).st_mode))
            raw = stream.read(limit + 1)
            require(len(raw) <= limit)
            return raw
    finally:
        os.close(directory)


def publish(path, packet):
    raw = json.dumps(packet, sort_keys=True, ensure_ascii=False).encode()
    require(len(raw) <= 64000)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as out:
        out.write(raw)
        out.flush()
        os.fchmod(out.fileno(), 0o640)
        os.fsync(out.fileno())
    Path(out.name).replace(path)


def fresh(request):
    status = request("retrieval/projections/status")
    require(
        status["stale"] is False
        and status["corpus_digest"] == status["current_corpus_digest"]
        and HEX.fullmatch(status["corpus_digest"])
    )
    return status["corpus_digest"]


def run(request, queue, output):
    tickets = sorted((queue / "reasoning").glob("*.json"))
    if not tickets:
        return
    require(len(tickets) <= 4)
    corpus = fresh(request)
    context = None
    packets = []
    for ticket in tickets:
        require(HEX.fullmatch(ticket.stem))
        binding = json.loads(read_ticket(ticket.parent, ticket.name, 4096))
        raw = read_ticket(queue / "assessments", ticket.name, 128000)
        assessment = json.loads(raw)
        require(
            ticket.stem == binding["parent"] == assessment["ticket"]["parent"]
            and sha(raw) == binding["assessment_hash"]
        )
        path = output / ticket.name
        stamp = {
            "schema": "disc010-evidence-v1",
            "parent": ticket.stem,
            "assessment_hash": sha(raw),
            "policy": POLICY,
            "corpus_digest": corpus,
        }
        if path.exists():
            old = json.loads(path.read_bytes())
            if all(old.get(k) == v for k, v in stamp.items()):
                continue
        registration = str(UUID(assessment["ticket"]["registration"]))
        trials = candidates(
            assessment, request("quantitative-receipts/" + registration)
        )
        if context is None:
            context = retrieve(request, corpus)
        packets.append(
            (
                path,
                {
                    **stamp,
                    "records": [{**e, "trial": t} for t in trials for e in context],
                },
            )
        )
    if packets:
        require(fresh(request) == corpus)
        for path, packet in packets:
            publish(path, packet)
            print("DISC-010 RI published", path.stem[:8], len(packet["records"]))


if __name__ == "__main__":
    try:
        run(api(), QUEUE, EXPORTS)
    except (
        OSError,
        http.client.HTTPException,
        ValueError,
        TypeError,
        KeyError,
        AttributeError,
        RecursionError,
    ) as exc:
        print("DISC-010 RI unavailable", type(exc).__name__)
        raise SystemExit(1) from None
