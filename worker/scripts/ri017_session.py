"""RI-017C: bounded public acquisition. No provider, trading or publication credentials."""

import argparse
import base64
import fcntl
import json
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from xml.etree.ElementTree import ParseError

import httpx
from ri017_external_acquisition import atomic_json
from ri017_fulltext import (
    MAX_BYTES,
    VERSION,
    Article,
    digest,
    fetch_pdf,
    fetch_version,
    parse_hits,
    search_papers,
    snapshot,
)


def fingerprint(obj):
    return digest(
        json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    )


def instant(value):
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        raise ValueError("timezone required")
    return dt.timestamp()


def verify_grant(policy, approved, now):
    if (
        fingerprint(policy) != approved
        or policy.get("selection_policy", "fixed") not in ("fixed", "gap-v1")
        or (policy.get("selection_policy") == "gap-v1"
            and not any(q["role"] == "mechanism" for q in policy["queries"]))
        or not 2 <= len(policy["topic"].strip()) <= 1000
        or not re.fullmatch("[0-9a-f]{64}", approved)
        or not policy["start"] <= now < policy["deadline"] <= policy["start"] + 1800
        or not 2 <= len(policy["queries"]) <= 6
        or not any(
            q["role"] in ("replication", "counterevidence") for q in policy["queries"]
        )
        or len({" ".join(q["query"].casefold().split()) for q in policy["queries"]})
        != len(policy["queries"])
        or not all(
            q["role"] in ("mechanism", "replication", "counterevidence", "measurement")
            and re.fullmatch(r"[\w -]{3,160}", q["query"])
            and any(c.isalpha() for c in q["query"])
            for q in policy["queries"]
        )
    ):
        raise PermissionError("invalid or expired acquisition grant")


def permission(policy, version, current):
    grant = policy["papers"].get(version)
    if not grant or not VERSION.fullmatch(version):
        return False
    return bool(
        1 <= len(grant["rights"].strip()) <= 500
        and grant["authors"]
        and 1 <= len(grant["title"].strip()) <= 500
        and grant["format"] in ("html", "pdf")
        and grant["robots_permitted"] is True
        and instant(grant["first_available"]) <= policy["start"]
        and current(version, fingerprint(grant)) is True
    )


def next_search(policy, state):
    """Select only pre-cleared queries. A usable read is not scientific support."""
    searches = state["searches"]
    attempted = {s["role"] for s in searches.values() if "role" in s}
    covered = set()
    for version, row in state["reads"].items():
        if (row["status"] != "pending_admission" or row["format"] != "html"
                or row["incomplete"]):
            continue
        for origin in state["frontier"][version]["origins"]:
            if origin in searches:
                covered.add(searches[origin]["role"])
    pending = [q for q in policy["queries"] if fingerprint(q) not in searches]
    if not pending:
        return None
    for role in ("mechanism", "counterevidence", "replication", "measurement"):
        if role not in attempted:
            for query in pending:
                if query["role"] == role:
                    return query, "unsearched_role"
    for query in pending:
        if query["role"] not in covered:
            return query, "no_complete_read"
    return None


def eligible_hits(raw, policy):
    hits = parse_hits(raw)
    for hit in hits:
        if any(hit[k] and instant(hit[k]) > policy["start"] for k in ("published", "updated")):
            hit["excluded"] = "after_snapshot"
        elif policy.get("selection_policy") == "gap-v1":
            grant = policy["papers"].get(hit["version"])
            if not hit["published"] or not hit["updated"]:
                hit["excluded"] = "missing_version_dates"
            elif not grant:
                hit["excluded"] = "unapproved_version"
            elif (" ".join(hit["title"].split()) != " ".join(grant["title"].split())
                  or hit["authors"] != grant["authors"]):
                hit["excluded"] = "metadata_mismatch"
    return hits


def resolve_reference(ref, policy):
    if VERSION.fullmatch(ref):
        return ref
    matches = [v for v in policy["papers"] if v.split("v")[0] == ref]
    return matches[0] if len(matches) == 1 else None


def excluded_versions(state):
    return {hit["version"] for row in state["searches"].values()
            for hit in row.get("hits", []) if "excluded" in hit}


def run(
    root: Path,
    policy,
    approved,
    current,
    *,
    search=search_papers,
    html=fetch_version,
    pdf=fetch_pdf,
    clock=time.time,
    sleep=time.sleep,
):
    """One sanctioned directory per grant; a crash after reservation never repeats I/O."""
    verify_grant(policy, approved, clock())
    if root.is_symlink() or root.stat().st_mode & 0o077:
        raise PermissionError("private session directory required")
    folder = root / approved
    folder.mkdir(mode=0o700, exist_ok=True)
    if folder.is_symlink() or folder.stat().st_mode & 0o077:
        raise PermissionError("unsafe grant directory")
    path = folder / "session.json"
    with (folder / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        state = (
            json.loads(path.read_text())
            if path.exists()
            else {
                "policy": approved,
                "searches": {},
                "reads": {},
                "frontier": {},
                "charged": 0,
                "next": 0,
            }
        )
        if state["policy"] != approved:
            raise ValueError("session identity mismatch")

        def save():
            atomic_json(path, state)

        def reserve(group, key, limit):
            if state["charged"] + limit > 30 * 1024 * 1024:
                return False
            sleep(max(0, state["next"] - clock()))
            verify_grant(policy, approved, clock())
            if not current(None, approved):
                raise PermissionError("session revoked")
            state[group][key] = {"status": "reserved"}
            state["charged"] += limit
            state["next"] = clock() + 4
            save()
            return True

        def remaining():
            verify_grant(policy, approved, clock())
            return min(30, policy["deadline"] - clock())

        def add(version, depth, origin):
            if depth > 2 or not VERSION.fullmatch(version):
                return
            item = state["frontier"].setdefault(
                version, {"depth": depth, "origins": []}
            )
            item["depth"] = min(item["depth"], depth)
            if origin not in item["origins"]:
                item["origins"].append(origin)

        def search_once(q, reason):
            key = fingerprint(q)
            if key in state["searches"] or not reserve("searches", key, 200_000):
                return False
            try:
                raw = search(q["query"], remaining())
                remaining()
                if not current(None, approved):
                    raise PermissionError("session revoked")
                hits = eligible_hits(raw, policy)
                metadata_digest = snapshot(folder, raw)
                for hit in hits:
                    if "excluded" not in hit:
                        add(hit["version"], 0, key)
                state["searches"][key] = {
                    "status": "complete",
                    "role": q["role"],
                    "metadata_digest": metadata_digest,
                    "hits": hits,
                }
            except PermissionError:
                raise
            except (ValueError, ParseError, httpx.HTTPError, OSError) as error:
                state["searches"][key] = {
                    "status": "unavailable",
                    "reason": type(error).__name__,
                }
            state["searches"][key].update(role=q["role"], selection=reason)
            save()
            return True

        reads = state["reads"]
        adaptive = policy.get("selection_policy") == "gap-v1"
        if not adaptive:
            for q in policy["queries"]:
                search_once(q, "fixed")
        while len(reads) < 12:
            remaining()
            if adaptive:
                if any(row["status"] == "reserved"
                       for group in ("searches", "reads") for row in state[group].values()):
                    break
                selection = next_search(policy, state)
                # Cover the mechanism and challenge before spending spare
                # searches on roles without an independently readable paper.
                if selection and selection[1] == "unsearched_role":
                    if not search_once(*selection):
                        break
                    continue
            choices = []
            excluded = excluded_versions(state)
            for version, item in state["frontier"].items():
                if version in reads:
                    continue
                if version in excluded:
                    item["blocked"] = "excluded_metadata"
                    continue
                if not permission(policy, version, current):
                    item["blocked"] = "permission_or_version_unavailable"
                    continue
                item.pop("blocked", None)
                challenge = any(
                    state["searches"].get(o, {}).get("role")
                    in ("replication", "counterevidence")
                    for o in item["origins"]
                )
                choices.append((item["depth"], not challenge, version))
            if not choices:
                if adaptive and selection and search_once(*selection):
                    continue
                break
            depth, _, version = min(choices)
            if not reserve("reads", version, MAX_BYTES):
                break
            if not permission(policy, version, current):
                raise PermissionError("rights changed")
            fmt = policy["papers"][version]["format"]
            try:
                raw = (pdf if fmt == "pdf" else html)(version, remaining())
                remaining()
                if not permission(policy, version, current) or not current(
                    None, approved
                ):
                    raise PermissionError("access changed during acquisition")
                if len(raw) > MAX_BYTES or (
                    fmt == "pdf" and not raw.startswith(b"%PDF-")
                ):
                    raise ValueError("invalid document")
                row = {
                    "sha256": snapshot(folder, raw),
                    "format": fmt,
                    "retrieved_at": datetime.fromtimestamp(
                        clock(), timezone.utc
                    ).isoformat(),
                    "status": "pending_admission",
                }
                if fmt == "html":
                    parser = Article()
                    parser.feed(raw.decode("utf-8"))
                    parser.close()
                    row.update(
                        paragraphs=parser.rows,
                        incomplete=sorted(parser.incomplete),
                        references=sorted(parser.references),
                        body=fingerprint(parser.rows),
                    )
                    if not parser.rows:
                        row["status"] = "unreadable"
                    for ref in sorted(parser.references):
                        resolved = resolve_reference(ref, policy)
                        if resolved:
                            add(resolved, depth + 1, version)
                else:
                    row["body"] = row["sha256"]
                for previous, prior in reads.items():
                    if (
                        prior.get("status") == "pending_admission"
                        and prior.get("body") == row["body"]
                    ):
                        row.update(status="duplicate", duplicate_of=previous)
                        break
                reads[version] = row
            except PermissionError:
                raise
            except (ValueError, httpx.HTTPError, OSError) as error:
                reads[version] = {
                    "status": "unavailable",
                    "reason": type(error).__name__,
                }
            save()
        for version, item in state["frontier"].items():
            if version not in reads and "blocked" not in item:
                item["blocked"] = "request_budget_exhausted"
        save()
        remaining()
        if not current(None, approved):
            raise PermissionError("session revoked")
        return {
            "receipt": fingerprint(state),
            "searches": len(state["searches"]),
            "search_status": {k: v["status"] for k, v in state["searches"].items()},
            "remaining_queries": len(policy["queries"]) - len(state["searches"]),
            "selection_policy": policy.get("selection_policy", "fixed"),
            "interrupted": any(
                r["status"] == "reserved"
                for group in ("searches", "reads")
                for r in state[group].values()
            ),
            "documents": {k: v["status"] for k, v in reads.items()},
            "blocked": sum("blocked" in f for f in state["frontier"].values()),
            "charged_bytes": state["charged"],
            "execution_authority": False,
        }


def checked_snapshot(folder, key, limit):
    if not re.fullmatch("[0-9a-f]{64}", key):
        raise ValueError("invalid snapshot key")
    path = folder / key
    if path.is_symlink() or not path.is_file() or path.stat().st_size > limit:
        raise ValueError("invalid snapshot file")
    raw = path.read_bytes()
    if digest(raw) != key:
        raise ValueError("snapshot mismatch")
    return raw


def replay_lineage(folder, policy, state, current, version):
    """Rebuild reachability from raw responses, not the reader's frontier."""
    queries = {fingerprint(q): q for q in policy["queries"]}
    roots = set()
    roles = set()
    if len(state["reads"]) > 12:
        raise ValueError("read budget exceeded")
    for key, row in state["searches"].items():
        if key not in queries:
            raise ValueError("unapproved search")
        if row["status"] != "complete":
            continue
        roles.add(queries[key]["role"])
        hits = eligible_hits(checked_snapshot(folder, row["metadata_digest"], 200_000), policy)
        if hits != row["hits"] or row["role"] != queries[key]["role"]:
            raise ValueError("metadata replay mismatch")
        roots.update(hit["version"] for hit in hits if "excluded" not in hit)
    if not (roles & {"replication", "counterevidence"}) or "mechanism" not in roles:
        raise ValueError("incomplete primary or counter-search")
    excluded = excluded_versions(state)
    pending = roots - excluded
    seen = set()
    for depth in range(3):
        following = set()
        for parent in sorted(pending - seen):
            seen.add(parent)
            if not permission(policy, parent, current):
                continue
            if version == parent:
                return depth
            row = state["reads"].get(parent, {})
            if (depth == 2 or row.get("status") not in {"pending_admission", "duplicate"}
                    or row.get("format") != "html" or policy["papers"][parent]["format"] != "html"):
                continue
            parser = Article()
            parser.feed(checked_snapshot(folder, row["sha256"], MAX_BYTES).decode("utf-8"))
            parser.close()
            if not parser.rows or parser.rows != row["paragraphs"]:
                raise ValueError("citation parent replay mismatch")
            for ref in parser.references:
                resolved = resolve_reference(ref, policy)
                if resolved and resolved not in excluded:
                    following.add(resolved)
        pending = following
    raise PermissionError("no verified source path")


def quarantine_packet(
    root, policy, approved, current, receipt, version, *, clock=time.time
):
    """Trusted bridge to ScientificIngestionCreate. Never publish or reindex here."""
    folder = root / approved
    verify_grant(policy, approved, clock())
    state = json.loads((folder / "session.json").read_text())
    if (
        state["policy"] != approved
        or fingerprint(state) != receipt
        or not current(None, approved)
        or not permission(policy, version, current)
    ):
        raise PermissionError("stale session or rights")
    if any(
        r["status"] == "reserved"
        for group in ("searches", "reads")
        for r in state[group].values()
    ):
        raise PermissionError("unresolved reservation requires review")
    row = state["reads"][version]
    grant = policy["papers"][version]
    if row["status"] != "pending_admission" or not grant["allow_quarantine"] is True:
        raise PermissionError("not eligible for quarantine")
    if policy.get("selection_policy") == "gap-v1":
        replay_lineage(folder, policy, state, current, version)
    raw = checked_snapshot(folder, row["sha256"], MAX_BYTES)
    fmt = row["format"]
    if fmt != grant["format"] or (fmt == "pdf" and not raw.startswith(b"%PDF-")):
        raise ValueError("source format mismatch")
    if fmt == "html":
        if row["incomplete"]:
            raise ValueError("requires reviewed PDF or structured extraction")
        parser = Article()
        parser.feed(raw.decode("utf-8"))
        parser.close()
        if parser.incomplete or parser.rows != row["paragraphs"]:
            raise ValueError("paragraph mismatch")
        raw = "\n\n".join(
            f"## {p['section']} | paragraph {p['paragraph']}\n\n{p['text']}"
            for p in parser.rows
        ).encode()
    verify_grant(policy, approved, clock())
    if not current(None, approved) or not permission(policy, version, current):
        raise PermissionError("rights changed during replay")
    return {
        "schema_version": "scientific-ingestion-v1.0.0",
        "project": "systematic-research",
        "filename": version + (".pdf" if fmt == "pdf" else ".md"),
        "media_type": "application/pdf" if fmt == "pdf" else "text/markdown",
        "content_base64": base64.b64encode(raw).decode(),
        "content_digest": digest(raw),
        "access_class": "internal",
        "requested_by": "ri017-acquisition",
        "source": {
            "title": grant["title"],
            "origin": f"https://arxiv.org/{fmt}/{version}",
            "rights": grant["rights"],
            "acquired_at": row["retrieved_at"],
            "edition_label": f"{version} raw:{row['sha256']} session:{receipt}",
        },
    }


def current_rights(path, approved, clock=time.time):
    """Read the separately maintained, short-lived review file on every access."""

    def check(version, expected):
        if path.is_symlink() or path.stat().st_mode & 0o022:
            return False
        review = json.loads(path.read_text())
        now = clock()
        if (
            review["policy"] != approved
            or review["enabled"] is not True
            or not review["checked_at"]
            <= now
            < review["expires_at"]
            <= review["checked_at"] + 1800
        ):
            return False
        if version is None:
            return expected == approved
        paper = review["papers"].get(version, {})
        return (
            paper.get("grant_digest") == expected
            and paper.get("status") == "current"
            and paper.get("retracted") is False
            and paper.get("revoked") is False
        )

    return check


def submit_quarantine(
    client, root, policy, approved, current, receipt, version, *, clock=time.time
):
    """Use only the existing ingestion API; never call process or rebuild."""

    def checked_packet():
        return quarantine_packet(
            root, policy, approved, current, receipt, version, clock=clock
        )

    packet = checked_packet()
    base = "/v1/research/ingestion/jobs"
    response = client.get(base + "/by-digest/" + packet["content_digest"])
    if response.status_code == 404:
        response = client.post(base, json=checked_packet())
    response.raise_for_status()
    job = response.json()
    if any(
        job[k] != packet[k]
        for k in ("content_digest", "project", "access_class", "media_type")
    ) or any(
        job["source"][k] != packet["source"][k]
        for k in ("origin", "edition_label", "rights", "title")
    ):
        raise ValueError("existing ingestion does not match the authorized source")
    return {
        "job": job["id"],
        "status": job["status"],
        "content_digest": job["content_digest"],
        "execution_authority": False,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for flag in ("root", "policy", "rights"):
        parser.add_argument("--" + flag, type=Path, required=True)
    parser.add_argument("--approved-digest", required=True)
    parser.add_argument("--reviewed-receipt")
    parser.add_argument("--version")
    args = parser.parse_args()
    approved = args.approved_digest
    policy = json.loads(args.policy.read_text())
    current = current_rights(args.rights, approved)
    if not current(None, approved):
        raise PermissionError("no current grant")
    if args.reviewed_receipt or args.version:
        if not args.reviewed_receipt or not args.version:
            parser.error("a reviewed receipt and version are both required")
        packet = quarantine_packet(
            args.root, policy, approved, current, args.reviewed_receipt, args.version
        )
        output = args.root / approved / ("quarantine-" + args.version + ".json")
        atomic_json(output, packet)
        result = {
            "prepared": args.version,
            "content_digest": packet["content_digest"],
            "published": False,
        }
    else:
        result = run(args.root, policy, approved, current)
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
