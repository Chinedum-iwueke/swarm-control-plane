"""Shared discovery delivery preflight. No scientific or execution authority."""

import re
import unicodedata

from .scientific_definitions import canonical, digest, definition_artifact

MAX_PROMPT = 900_000
# Reserve space for instructions, segment descriptors and downstream orientation.
INLINE = MAX_PROMPT - 65_536
PAGE = 512 * 1024
MAX_PAGES = 32


def investigation_query(state, brief):
    """Compile compact search facets only for newly versioned investigations."""
    if state.get("query_policy") != "concepts-v1":
        return brief.get("investigation_query")
    concepts = brief.get("search_concepts")
    if not isinstance(concepts, list) or not 2 <= len(concepts) <= 4:
        raise ValueError("expected two to four search concepts")
    parts = []
    for phrase in concepts:
        if (not isinstance(phrase, str) or not 2 <= len(phrase) <= 40
                or any(unicodedata.category(c).startswith("C") for c in phrase)):
            raise ValueError("invalid search concept")
        part = " ".join(unicodedata.normalize("NFKC", phrase).split())
        if (not 2 <= len(part) <= 40 or not re.fullmatch(r"[\w][\w .’'+/&-]*[\w+]", part)
                or not any(c.isalpha() for c in part) or len(part.split()) > 5
                or re.search(r"[A-Za-z][\u3400-\u9fff]|[\u3400-\u9fff][A-Za-z]", part)):
            raise ValueError("malformed search concept")
        parts.append(part)

    def signature(value):
        return frozenset(re.findall(r"\w+", value.casefold()))

    query = " ".join(parts)
    if len(set(map(signature, parts))) != len(parts) or any(
        signature(q["query"]) == signature(query) for q in state["queries"]
    ):
        raise ValueError("repeated investigation query")
    return query


def reading_repairs(state, ri, brief):
    """Check access receipts only. Never change the evidence or scientific quotes."""
    samples = brief.get("reading_samples")
    if brief.get("evidence_access") != "read" or not isinstance(samples, dict):
        raise ValueError("access_not_confirmed")
    windows = state["windows"]
    if not windows or set(samples) != set(windows):
        raise ValueError("missing_reading_samples")
    texts = {c["object_id"]: c.get("text", "") for c in ri["citations"]}
    if len(texts) != len(ri["citations"]) or sorted(windows.values()) != sorted(
        [[k] for k in texts]
    ):
        raise ValueError("window_binding_mismatch")
    repairs = {}
    for label, (oid,) in windows.items():
        raw = texts[oid]
        sample = samples[label]
        if not isinstance(sample, str) or len(sample) > 120:
            raise ValueError("invalid_reading_sample")
        sample = " ".join(sample.split())
        literal = " ".join(raw.split())
        if not sample or len(sample.split()) < min(3, len(literal.split())):
            raise ValueError("unverified_reading_sample")
        if sample in literal:
            continue
        # Join only a physical line break between letters. No fuzzy match,
        # case folding, punctuation removal or cross-window substitution.
        joined = re.sub(r"(?<=[A-Za-z])-[ \t]*\r?\n[ \t]*(?=[a-z])", "", raw)
        view = " ".join(joined.split())
        offset = view.find(sample)
        if offset < 0 or view.find(sample, offset + 1) >= 0:
            raise ValueError("unverified_reading_sample")
        repairs[label] = {"rule": "ascii-line-wrap-v1", "offset": offset,
                          "source_digest": digest(raw), "view_digest": digest(view)}
    return repairs


def requires_inline(context):
    return bool(
        context.get("investigation_round")
        or context.get("external_session")
        or context.get("research_intelligence", {}).get("investigation")
    )


def plan_delivery(context):
    """Return the inline view and a reproducible receipt, never mutate the task."""
    raw = canonical(context)
    if len(raw) <= INLINE:
        return context, None
    if len(raw) > PAGE * MAX_PAGES:
        raise ValueError("discovery_capacity: complete snapshot exceeds archive budget")
    lake = context.get("lake_catalog") or {}
    inventory = context.get("data_availability") or {}
    panels = inventory.get("panels", [])
    focus = set(context.get("founder_context_focus", {}).get("named_instruments", []))
    for dataset in context.get("datasets", []):
        focus.update(dataset.get("instruments", []))
    for candidate in context.get("raw_candidates", []):
        focus.update(candidate.get("data", {}).get("instruments", []))
    focus.update(
        p["instrument"] for p in panels if p.get("visibility") == "content_admitted"
    )
    eligible = {
        r.get("instrument") or r.get("symbol")
        for r in lake.get("one_year_coverage_candidates", [])
        if isinstance(r, dict)
    }
    eligible.discard(None)
    if lake.get("discovery_authority") is not True:
        eligible.clear()

    # Shed only ancillary catalog detail, never citations, primary panels, eligibility
    # records or scientific constraints. Keep all venues for every focused symbol.
    for scope in (focus | eligible, focus):
        packet = dict(context)
        counts = {}
        for section, fields in (
            ("lake_catalog", ("availability", "membership_records")),
            ("data_availability", ("panels",)),
        ):
            if section not in context:
                continue
            view = packet[section] = dict(context[section])
            for field in fields:
                rows = view.get(field)
                if not isinstance(rows, list):
                    continue

                def relevant(row):
                    if not isinstance(row, dict):
                        return True
                    symbol = row.get("instrument") or row.get("symbol")
                    return not symbol or symbol in scope

                view[field] = [row for row in rows if relevant(row)]
                counts[field] = {"total": len(rows), "inline": len(view[field])}
                selected = view[field]
                if len(selected) > 32 and all(
                    isinstance(r, dict) and r.keys() == selected[0].keys()
                    for r in selected
                ):
                    columns = sorted(selected[0])
                    view[field] = {
                        "encoding": "column-labelled-rows-v1",
                        "columns": columns,
                        "rows": [[r[k] for k in columns] for r in selected],
                    }
        if len(canonical(packet)) + len(canonical(sorted(focus))) <= INLINE:
            return packet, {
                "version": "discovery-inventory-v1",
                "context_digest": digest(context),
                "inline_digest": digest(packet),
                "context_bytes": len(raw),
                "inline_bytes": len(canonical(packet)),
                "pages": (len(raw) + PAGE - 1) // PAGE,
                "inventory_counts": counts,
                "focus": sorted(focus),
                "includes_eligible_detail": eligible <= scope,
                "execution_authority": False,
            }
    if not requires_inline(context):
        # Ordinary non-investigation tasks already support full read-only file delivery.
        definition_artifact(context)
        return context, {
            "version": "definition-file-delivery-v1",
            "context_digest": digest(context),
        }
    raise ValueError(
        "discovery_capacity: required inline evidence exceeds budget; do not truncate"
    )
