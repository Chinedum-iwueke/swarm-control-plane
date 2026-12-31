"""Bounded VM1 public paper reads. Output is quarantined, never RI admission."""

from __future__ import annotations

import fcntl
import hashlib
import ipaddress
import json
import os
import re
import socket
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlencode

import httpx
from ri017_external_acquisition import atomic_json

MAX_BYTES = 2_500_000
VERSION = re.compile(r"[0-9]{4}\.[0-9]{4,5}v[1-9][0-9]*")


def digest(value):
    return hashlib.sha256(value).hexdigest()


class Article(HTMLParser):
    """Extract body paragraphs, not abstracts, related links or bibliography."""

    def __init__(self):
        super().__init__()
        self.rows = []
        self.article = False
        self.section = ""
        self.tag = None
        self.parts = []
        self.skip = None
        self.references = set()
        self.incomplete = set()

    def handle_starttag(self, tag, attrs):
        if self.skip:
            return
        if tag == "article":
            self.article = True
        if not self.article:
            return
        if tag == "a":
            href = dict(attrs).get("href") or ""
            match = re.fullmatch(
                r"(?:https?://arxiv\.org)?/(?:abs|html)/([0-9]{4}\.[0-9]{4,5}(?:v[1-9][0-9]*)?)",
                href,
            )
            if match:
                self.references.add(match[1])
        if tag in ("math", "img", "table", "svg"):
            self.incomplete.add(tag)
        if tag in ("script", "style", "aside", "nav", "footer"):
            self.skip = tag
        elif tag in ("h2", "h3", "h4", "p"):
            self.tag, self.parts = tag, []

    def handle_data(self, data):
        if self.tag and not self.skip:
            self.parts.append(data)

    def handle_endtag(self, tag):
        if self.skip:
            if tag == self.skip:
                self.skip = None
            return
        if tag == "article":
            self.article = False
            self.tag = None
        if tag != self.tag:
            return
        text = " ".join("".join(self.parts).split())
        self.tag = None
        if tag != "p":
            self.section = text
        elif (
            text
            and self.section
            and not re.search(
                r"\b(abstract|references|bibliography)\b", self.section, re.IGNORECASE
            )
        ):
            self.rows.append(
                {
                    "section": self.section,
                    "paragraph": len(self.rows) + 1,
                    "text": text,
                    "sha256": digest(text.encode()),
                }
            )


def _get(host, path, media, seconds, limit):
    """Fixed host, public pinned address, TLS hostname check, no proxies or redirects."""
    if host not in ("arxiv.org", "export.arxiv.org") or seconds <= 0:
        raise ValueError("source unavailable")
    stop = time.monotonic() + seconds
    addresses = [
        ipaddress.ip_address(row[4][0])
        for row in socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    ]
    if not addresses or not all(a.is_global and not a.is_multicast for a in addresses):
        raise ValueError("nonpublic source")
    address = addresses[0]
    authority = str(address) if address.version == 4 else f"[{address}]"
    data = bytearray()
    with (
        httpx.Client(
            trust_env=False, timeout=min(10, seconds), follow_redirects=False
        ) as client,
        client.stream(
            "GET",
            f"https://{authority}{path}",
            headers={"host": host, "accept-encoding": "identity"},
            extensions={"sni_hostname": host},
        ) as response,
    ):
        response.raise_for_status()
        if (
            response.headers.get("content-type", "").split(";")[0] not in media
            or response.headers.get("content-encoding", "identity") != "identity"
        ):
            raise ValueError("unsupported representation")
        for chunk in response.iter_raw():
            if time.monotonic() >= stop or len(data) + len(chunk) > limit:
                raise ValueError("source budget exceeded")
            data.extend(chunk)
    return bytes(data)


def fetch_version(version, seconds):
    if not VERSION.fullmatch(version):
        raise ValueError("versioned arXiv ID required")
    return _get("arxiv.org", f"/html/{version}", {"text/html"}, seconds, MAX_BYTES)


def fetch_pdf(version, seconds):
    if not VERSION.fullmatch(version):
        raise ValueError("versioned arXiv ID required")
    return _get("arxiv.org", f"/pdf/{version}", {"application/pdf"}, seconds, MAX_BYTES)


def search_papers(query, seconds):
    if not re.fullmatch(r"[\w -]{3,160}", query):
        raise ValueError("invalid public query")
    params = urlencode({"search_query": f'all:"{query}"', "max_results": 12})
    return _get(
        "export.arxiv.org",
        "/api/query?" + params,
        {"application/atom+xml", "application/xml"},
        seconds,
        200_000,
    )


def parse_hits(raw):
    if len(raw) > 200_000 or b"<!DOCTYPE" in raw.upper() or b"<!ENTITY" in raw.upper():
        raise ValueError("unsafe metadata")
    root = ET.fromstring(raw.decode("utf-8"))
    hits = []
    for entry in root.findall("{*}entry")[:12]:
        identifier = entry.findtext("{*}id", "").strip()
        version = identifier.rsplit("/", 1)[-1]
        if not VERSION.fullmatch(version):
            continue
        hits.append(
            {
                "version": version,
                "title": entry.findtext("{*}title", "").strip(),
                "published": entry.findtext("{*}published", ""),
                "updated": entry.findtext("{*}updated", ""),
                "authors": [
                    a.findtext("{*}name", "") for a in entry.findall("{*}author")
                ],
            }
        )
    return hits


def snapshot(root, content):
    key = digest(content)
    path = root / key
    if path.is_symlink():
        raise ValueError("unsafe snapshot")
    if not path.exists():
        with path.open("xb") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        path.chmod(0o400)
    if digest(path.read_bytes()) != key:
        raise ValueError("snapshot changed")
    return key


def collect(root: Path, version, *, policy_digest, allowed, deadline, fetch=None):
    """One locked session per approved private directory; reserve before I/O.

    allowed(version, policy_digest) must verify current source rights, version,
    retractions and authority at every access. No network unless explicitly wired.
    """
    if (
        not VERSION.fullmatch(version)
        or not re.fullmatch("[0-9a-f]{64}", policy_digest)
        or root.stat().st_mode & 0o077
    ):
        raise ValueError("invalid or nonprivate session")
    with (root / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        path = root / "frontier.json"
        state = (
            json.loads(path.read_text())
            if path.exists()
            else {"policy": policy_digest, "deadline": deadline, "reads": {}}
        )

        def check():
            if (
                state["policy"] != policy_digest
                or state["deadline"] != deadline
                or not time.time() < deadline
                or not allowed(version, policy_digest)
            ):
                raise PermissionError("expired or unauthorized paper read")

        check()
        reads = state["reads"]
        if version in reads:
            saved = reads[version]
            if saved.get("sha256"):
                key = saved["sha256"]
                if (
                    not re.fullmatch("[a-f0-9]{64}", key)
                    or digest((root / key).read_bytes()) != key
                ):
                    raise ValueError("snapshot changed")
            return saved
        if len(reads) >= 12 or fetch is None:
            raise PermissionError("no acquisition capacity or authorized connector")
        reads[version] = {"status": "reserved", "version": version}
        atomic_json(path, state)
        row = reads[version]
        try:
            content = fetch(version, min(30, deadline - time.time()))
            check()
            if len(content) > MAX_BYTES:
                raise ValueError("oversize response")
            article = Article()
            article.feed(content.decode("utf-8"))
            article.close()
            body = digest(json.dumps(article.rows, sort_keys=True).encode())
            duplicate = next(
                (v for v, r in reads.items() if r.get("body") == body), None
            )
            row.update(
                source=f"https://arxiv.org/html/{version}",
                sha256=snapshot(root, content),
                references=sorted(article.references),
                incomplete=sorted(article.incomplete),
                retrieved_at=datetime.now(timezone.utc).isoformat(),
                body=body,
                status="unreadable"
                if not article.rows
                else "duplicate"
                if duplicate
                else "pending_admission",
                duplicate_of=duplicate,
                paragraphs=[] if duplicate else article.rows,
            )
        except (ValueError, OSError, httpx.HTTPError) as exc:
            row.update(status="unavailable", reason=type(exc).__name__)
        atomic_json(path, state)
        check()
        return row
