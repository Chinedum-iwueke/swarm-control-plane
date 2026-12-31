import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import ri017_session as session

sys.path.pop(0)


def grant():
    return {
        "start": 100,
        "deadline": 1000,
        "topic": "liquidity shock",
        "queries": [
            {"role": "mechanism", "query": "liquidity shock"},
            {"role": "replication", "query": "contrary impact"},
        ],
        "papers": {
            f"2301.0000{i}v1": {
                "title": f"Work {i}",
                "authors": ["A"],
                "format": "html",
                "first_available": "1970-01-01T00:00:01Z",
                "robots_permitted": True,
                "rights": "fixture only",
                "allow_quarantine": True,
            }
            for i in range(1, 8)
        },
    }


def feed(i, title=None):
    return (
        f"<feed><entry><id>https://arxiv.org/abs/2301.0000{i}v1</id>"
        f"<title>{title or f'Work {i}'}</title><author><name>A</name></author>"
        "<published>1970-01-01T00:00:01Z</published>"
        "<updated>1970-01-01T00:00:03Z</updated></entry></feed>"
    ).encode()


@pytest.mark.parametrize("missing", [True, False])
def test_adaptive_search_uses_approved_fallback_and_replays_lineage(tmp_path, missing):
    tmp_path.chmod(0o700)
    policy = dict(grant(), selection_policy="gap-v1")
    policy["queries"].insert(1, {"role": "mechanism", "query": "inventory risk"})
    key = session.fingerprint(policy)
    calls = []
    revoked = set()
    def current(version, expected):
        return version not in revoked

    def search(query, _):
        calls.append(query)
        return feed({"liquidity shock": 1, "contrary impact": 2, "inventory risk": 3}[query])

    def html(version, _):
        if version == "2301.00001v1" and missing:
            raise OSError("offline")
        return (f'<article><h2>Results</h2><p>Findings {version}</p>'
                + ('<a href="/abs/2301.00004v1">see</a>' if version == "2301.00002v1" else "")
                + '</article>').encode()

    args = tmp_path, policy, key, current
    out = session.run(*args, search=search, html=html, clock=lambda: 110, sleep=lambda _: None)
    assert calls == ["liquidity shock", "contrary impact"] + (["inventory risk"] if missing else [])
    assert out["remaining_queries"] == (0 if missing else 1)
    assert session.run(*args, clock=lambda: 110, search=lambda *_: pytest.fail("repeated")) == out
    child = "2301.00004v1"
    def packet():
        return session.quarantine_packet(*args, out["receipt"], child, clock=lambda: 110)
    assert child in packet()["filename"]
    revoked.add("2301.00002v1")
    with pytest.raises(PermissionError, match="verified source path"):
        packet()
    revoked.clear()
    folder = tmp_path / key
    state = json.loads((folder / "session.json").read_text())
    raw = folder / state["searches"][session.fingerprint(policy["queries"][2])]["metadata_digest"]
    raw.chmod(0o600)
    raw.write_bytes(feed(2, "changed"))
    with pytest.raises(ValueError, match="snapshot mismatch"):
        packet()


def test_mismatched_metadata_cannot_reenter_by_reference(tmp_path):
    tmp_path.chmod(0o700)
    policy = dict(grant(), selection_policy="gap-v1")
    calls = []
    def html(version, _):
        calls.append(version)
        return b'<article><h2>Results</h2><p>Primary</p><a href="/abs/2301.00002v1">ref</a></article>'
    out = session.run(tmp_path, policy, session.fingerprint(policy), lambda *_: True,
                      search=lambda q, _: feed(1) if q == "liquidity shock" else feed(2, "Wrong"),
                      html=html, clock=lambda: 110, sleep=lambda _: None)
    assert calls == ["2301.00001v1"] and out["blocked"] == 1


def test_frontier_and_quarantine(tmp_path):
    tmp_path.chmod(0o700)
    policy = grant()
    key = session.fingerprint(policy)
    calls = []

    def rights(version, _):
        return version != "2301.00004v1"

    def search(query, _):
        calls.append(query)
        ids = [1, 2, 4, 5] if query == "liquidity shock" else [3]
        return (
            "<feed>"
            + "".join(
                f"<entry><id>https://arxiv.org/abs/2301.0000{i}v1</id></entry>"
                for i in ids
            )
            + "</feed>"
        ).encode()

    def html(version, _):
        calls.append(version)
        i = int(version[-3])
        if i == 5:
            raise OSError("supplement offline")
        text = (
            "conflicting replication"
            if i == 3
            else "positive association"
            if i <= 2
            else "related method"
        )
        return f'<article><h2>Results</h2><p>{text}</p><a href="/abs/2301.00006v1">see</a></article>'.encode()

    args = (tmp_path, policy, key, rights)
    opts = {
        "search": search,
        "html": html,
        "clock": lambda: 110,
        "sleep": lambda _: None,
    }
    result = session.run(*args, **opts)
    assert result["blocked"] == 1 and "2301.00004v1" not in calls
    assert result["documents"] == {
        f"2301.0000{i}v1": s
        for i, s in [
            (1, "pending_admission"),
            (2, "duplicate"),
            (3, "pending_admission"),
            (5, "unavailable"),
            (6, "pending_admission"),
        ]
    }
    assert session.run(*args, **opts) == result and len(calls) == 7
    version = "2301.00001v1"
    packet = session.quarantine_packet(
        *args, result["receipt"], version, clock=lambda: 110
    )
    assert (
        packet["access_class"] == "internal"
        and result["receipt"] in packet["source"]["edition_label"]
    )
    with pytest.raises(PermissionError):
        session.quarantine_packet(
            *args[:3], lambda *_: False, result["receipt"], version, clock=lambda: 110
        )
    state = json.loads((tmp_path / key / "session.json").read_text())
    raw = tmp_path / key / state["reads"][version]["sha256"]
    raw.chmod(0o600)
    raw.write_bytes(b"changed")
    with pytest.raises(ValueError, match="snapshot mismatch"):
        session.quarantine_packet(*args, result["receipt"], version, clock=lambda: 110)


def test_maximum_acquisition_and_unread_frontier(tmp_path):
    tmp_path.chmod(0o700)
    policy = grant()
    template = next(iter(policy["papers"].values()))
    policy["papers"] = {f"2301.{i:05d}v1": template for i in range(18)}
    policy["queries"] = [
        {"role": "replication" if i == 0 else "mechanism", "query": f"impact {i}"}
        for i in range(6)
    ]

    def search(query, _):
        i = int(query[-1]) * 3
        return (
            "<feed>"
            + "".join(
                f"<entry><id>2301.{n:05d}v1</id></entry>" for n in range(i, i + 3)
            )
            + "</feed>"
        ).encode()

    args = tmp_path, policy, session.fingerprint(policy), lambda *_: True
    out = session.run(
        *args,
        search=search,
        clock=lambda: 110,
        sleep=lambda _: None,
        html=lambda v, _: f"<article><h2>Method</h2><p>{v}</p></article>".encode(),
    )
    assert out["charged_bytes"] == 31_200_000
    assert out["searches"] == 6 and len(out["documents"]) == 12 and out["blocked"] == 6
    assert session.run(*args, clock=lambda: 110) == out


def test_reserved_search_not_reissued(tmp_path):
    tmp_path.chmod(0o700)
    policy = grant()
    calls = []

    def interrupted(query, _):
        calls.append(query)
        if len(calls) == 1:
            raise InterruptedErrorForTest
        return b"<feed/>"

    class InterruptedErrorForTest(RuntimeError):
        pass

    args = (tmp_path, policy, session.fingerprint(policy), lambda *_: True)
    opts = {"search": interrupted, "clock": lambda: 105, "sleep": lambda _: None}
    with pytest.raises(InterruptedErrorForTest):
        session.run(*args, **opts)
    resumed = session.run(*args, **opts)
    assert resumed["searches"] == 2 and resumed["interrupted"]
    assert calls == ["liquidity shock", "contrary impact"]
    with pytest.raises(PermissionError):
        session.run(*args, clock=lambda: 1001)


def test_two_hops_and_fresh_rights(tmp_path):
    tmp_path.chmod(0o700)
    policy = grant()
    key = session.fingerprint(policy)
    path = tmp_path / "review.json"
    review = {
        "enabled": True,
        "policy": key,
        "checked_at": 100,
        "expires_at": 900,
        "papers": {
            v: {
                "status": "current",
                "revoked": False,
                "retracted": False,
                "grant_digest": session.fingerprint(g),
            }
            for v, g in policy["papers"].items()
        },
    }
    session.atomic_json(path, review)
    current = session.current_rights(path, key, clock=lambda: 110)

    def search(*_):
        return b"<feed><entry><id>2301.00001v1</id></entry><entry><id>2301.00007v1</id><updated>2020-01-01T00:00:00Z</updated></entry></feed>"

    def html(v, _):
        i = int(v[-3])
        return f'<article><h2>Findings</h2><p>{v}</p><a href="/abs/2301.0000{i + 1}v1">next</a></article>'.encode()

    args = tmp_path, policy, key, current
    result = session.run(
        *args, search=search, html=html, clock=lambda: 110, sleep=lambda _: None
    )
    assert list(result["documents"]) == [f"2301.0000{i}v1" for i in (1, 2, 3)]
    version = "2301.00001v1"
    review["papers"][version]["retracted"] = True
    session.atomic_json(path, review)
    with pytest.raises(PermissionError):
        session.quarantine_packet(*args, result["receipt"], version, clock=lambda: 110)
    assert not session.current_rights(path, key, clock=lambda: 900)(None, key)
