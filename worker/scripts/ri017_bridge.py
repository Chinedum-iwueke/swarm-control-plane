"""Trusted internal RI-017C boundary, separate from the public reader."""

import argparse
import json
from pathlib import Path
from uuid import UUID

import httpx
from ri017_external_acquisition import read_secret
from ri017_session import current_rights, digest, quarantine_packet, submit_quarantine


def verify_index(client, packet, query):
    job = (
        client.get("/v1/research/ingestion/jobs/by-digest/" + packet["content_digest"])
        .raise_for_status()
        .json()
    )
    if any(
        job[k] != packet[k]
        for k in ("content_digest", "project", "access_class", "media_type")
    ) or any(
        job["source"][k] != packet["source"][k]
        for k in ("origin", "edition_label", "rights", "title")
    ):
        raise ValueError("wrong source")
    if job["status"] != "published":
        return {"retrievable": False, "status": job["status"]}
    base = "/v1/research/retrieval"

    def fresh():
        state = client.get(base + "/projections/status").raise_for_status().json()
        if (
            state["stale"] is not False
            or state["current_corpus_digest"] != state["corpus_digest"]
        ):
            raise ValueError("stale index")
        return state["corpus_digest"]

    corpus = fresh()
    result = (
        client.post(
            base + "/query",
            json={
                "query": query,
                "project": packet["project"],
                "scientific_types": ["paragraph", "section"],
                "limit": 18,
            },
        )
        .raise_for_status()
        .json()
    )
    if (
        result["stale"] is not False
        or result["corpus_digest"] != corpus
        or result["query"] != query
    ):
        raise ValueError("retrieval snapshot changed")
    verified = []
    for hit in result["hits"] if result["abstained"] is False else []:
        oid = hit["object_id"]
        if oid not in job["published_object_ids"]:
            continue
        citation = hit["citation"]
        if (
            hit["project"] != packet["project"]
            or hit["access_class"] != packet["access_class"]
            or hit["scientific_type"] not in ("paragraph", "section")
            or citation["object_id"] != oid
        ):
            raise ValueError("invalid citation")
        replay = (
            client.get(f"{base}/objects/{UUID(oid)}/replay").raise_for_status().json()
        )
        if (
            replay["object_id"] != oid
            or replay["text"] != hit["text"]
            or not hit["text"].strip()
            or digest(hit["text"].encode()) != replay["replay_digest"]
            or any(
                replay[k] != citation["coordinates"][k]
                for k in ("page", "line_start", "line_end")
            )
        ):
            raise ValueError("replay mismatch")
        verified.append(
            {
                "object_id": oid,
                "content_digest": citation["content_digest"],
                "replay_digest": replay["replay_digest"],
                "coordinates": citation["coordinates"],
            }
        )
    if fresh() != corpus:
        raise ValueError("index changed during replay")
    return {
        "job": job["id"],
        "retrievable": bool(verified),
        "corpus_digest": corpus,
        "citations": verified,
        "abstained": result["abstained"],
        "execution_authority": False,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for flag in ("root", "policy", "rights", "api-url-file", "token-file"):
        parser.add_argument("--" + flag, type=Path, required=True)
    for flag in ("approved-digest", "reviewed-receipt", "version"):
        parser.add_argument("--" + flag, required=True)
    parser.add_argument("action", choices=("quarantine", "verify"))
    args = parser.parse_args()
    policy = json.loads(args.policy.read_text())
    current = current_rights(args.rights, args.approved_digest)
    binding = (
        args.root,
        policy,
        args.approved_digest,
        current,
        args.reviewed_receipt,
        args.version,
    )
    packet = quarantine_packet(*binding)
    url = read_secret(args.api_url_file).rstrip("/").removesuffix("/v1")
    with httpx.Client(
        base_url=url,
        trust_env=False,
        follow_redirects=False,
        timeout=30,
        headers={"Authorization": "Bearer " + read_secret(args.token_file)},
    ) as client:
        if args.action == "quarantine":
            result = submit_quarantine(client, *binding)
        else:
            result = verify_index(client, packet, policy["topic"])
            quarantine_packet(*binding)
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
