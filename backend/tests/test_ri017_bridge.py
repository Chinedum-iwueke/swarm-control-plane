import json
import sys
from pathlib import Path

import httpx
import pytest
from app.schemas.ingestion import ScientificIngestionCreate

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "worker/scripts"))
import ri017_session as session
from ri017_bridge import verify_index

sys.path.pop(0)


def test_authorized_ingestion_boundary(tmp_path):
    tmp_path.chmod(0o700)
    version = "2301.00001v1"
    policy = {
        "start": 100,
        "deadline": 200,
        "topic": "impact",
        "queries": [
            {"role": "mechanism", "query": "impact"},
            {"role": "counterevidence", "query": "reversal"},
        ],
        "papers": {
            version: {
                "title": "Paper",
                "authors": ["A"],
                "rights": "test only",
                "format": "html",
                "robots_permitted": True,
                "first_available": "1970-01-01T00:00:01Z",
                "allow_quarantine": True,
            }
        },
    }
    args = tmp_path, policy, session.fingerprint(policy), lambda *_: True
    result = session.run(
        *args,
        clock=lambda: 110,
        sleep=lambda _: None,
        search=lambda *_: b"<feed><entry><id>2301.00001v1</id></entry></feed>",
        html=lambda *_: b"<article><h2>Results</h2><p>No evidence.</p></article>",
    )
    job = {}
    calls = []

    def handle(request):
        calls.append(request.method)
        if request.method == "POST":
            assert request.url.path == "/v1/research/ingestion/jobs"
            body = json.loads(request.content)
            packet = ScientificIngestionCreate.model_validate(body)
            assert session.digest(packet.content_bytes()) == packet.content_digest
            job.update(body, id="test", status="quarantined")
        else:
            assert "/jobs/by-digest/" in request.url.path
        return httpx.Response(200 if job else 404, json=job)

    with httpx.Client(
        base_url="https://test.invalid", transport=httpx.MockTransport(handle)
    ) as client:

        def submit():
            return session.submit_quarantine(
                client, *args, result["receipt"], version, clock=lambda: 110
            )

        assert submit()["status"] == "quarantined"
        assert submit()["job"] == "test"
        assert calls == ["GET", "POST", "GET"]
        job["source"]["origin"] = "mismatched"
        with pytest.raises(ValueError, match="does not match"):
            submit()


def test_only_replayed_evidence_from_this_job_and_snapshot():
    oid = "12345678-1234-1234-1234-123456789012"
    packet = {
        "project": "systematic-research",
        "access_class": "internal",
        "media_type": "text/markdown",
        "content_digest": "a" * 64,
        "source": {
            "origin": "arxiv",
            "title": "fixture",
            "edition_label": "1",
            "rights": "fixture",
        },
    }
    job = dict(packet, id="job", status="published", published_object_ids=[oid])
    coordinates = {"page": 1, "line_start": 1, "line_end": 2}
    citation = {
        "object_id": oid,
        "coordinates": coordinates,
        "content_digest": "b" * 64,
    }
    hit = {
        "object_id": oid,
        "citation": citation,
        "text": "test",
        "project": packet["project"],
        "access_class": "internal",
        "scientific_type": "paragraph",
    }
    replay = dict(
        coordinates, object_id=oid, text="test", replay_digest=session.digest(b"test")
    )
    status = {
        "stale": False,
        "current_corpus_digest": "c" * 64,
        "corpus_digest": "c" * 64,
    }

    abstained = False
    def handle(request):
        if "/by-digest/" in request.url.path:
            data = job
        elif request.url.path.endswith("/status"):
            data = status
        elif request.url.path.endswith("/query"):
            data = dict(status, hits=[hit], query="impact", abstained=abstained)
        else:
            assert request.url.path.endswith(f"/objects/{oid}/replay")
            data = replay
        return httpx.Response(200, json=data)

    with httpx.Client(
        base_url="https://test.invalid", transport=httpx.MockTransport(handle)
    ) as client:
        assert verify_index(client, packet, "impact")["retrievable"]
        abstained = True
        assert not verify_index(client, packet, "impact")["retrievable"]
        abstained = False
        replay["line_end"] = 3
        with pytest.raises(ValueError, match="replay mismatch"):
            verify_index(client, packet, "impact")
        job["published_object_ids"] = []
        assert not verify_index(client, packet, "impact")["retrievable"]
        status["stale"] = True
        with pytest.raises(ValueError, match="stale index"):
            verify_index(client, packet, "impact")
