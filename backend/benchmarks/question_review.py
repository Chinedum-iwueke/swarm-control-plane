"""Prepare a source-masked development review from authorized daily cycle exports."""

import argparse
import json
import secrets
import sys
from collections import Counter
from pathlib import Path

from app.contracts.scientific_definitions import digest
from app.services.daily_research import question_digest

CRITERIA = (
    "falsifiability",
    "observable_inputs",
    "mechanism",
    "rival",
    "discriminator",
)
MODES = {
    "economic_discovery",
    "pre_oos_screen",
    "approved_research_intelligence",
    "static_fallback",
}


def prepare(cycles, seed):
    """Keep repeats in the denominator but show each normalized question once."""
    if not seed or not isinstance(cycles, list) or not cycles:
        raise ValueError("supply a private ordering seed and nonempty daily cycle list")
    groups, seen = {}, set()
    for cycle in sorted(cycles, key=lambda c: c["id"]):
        identity = cycle["id"]
        question = cycle["question"].strip()
        key = question_digest(question)
        selection = cycle["digest"]["selection"]
        mode = selection["mode"]
        if not identity or identity in seen or mode not in MODES:
            raise ValueError("missing/duplicate cycle or unknown producer")
        if key != cycle["question_digest"] or key == question_digest(""):
            raise ValueError("question missing or changed")
        seen.add(identity)
        group = groups.setdefault(key, {"question": question, "records": []})
        record = {
            "cycle_id": identity,
            "mode": mode,
            "selection_digest": digest(selection),
        }
        if mode == "economic_discovery":
            lead = dict(selection["lead"])
            receipt = lead.pop("lead_digest")
            if digest(lead) != receipt or lead["question"].strip() != question:
                raise ValueError("economic lead binding mismatch")
            record["program"] = lead["program"]
            record["missing_fields"] = [
                field
                for field in ("mechanism", "rival", "discriminator", "limitation")
                if not str(lead.get(field) or "").strip()
            ]
        group["records"].append(record)

    cards, index = [], {}
    for number, key in enumerate(sorted(groups, key=lambda k: digest([seed, k])), 1):
        label = f"Q{number:03d}"
        cards.append({"id": label, "question": groups[key]["question"]})
        index[label] = {"question_digest": key, "records": groups[key]["records"]}
    packet = {
        "version": "daily-questions-dev-v1",
        "cards": cards,
        "criteria": list(CRITERIA),
        "index_commitment": digest(index),
    }
    return packet, index


def summarize(packet, index, judgments):
    if (
        judgments["packet_digest"] != digest(packet)
        or digest(index) != packet["index_commitment"]
    ):
        raise ValueError("review is for another packet")
    rows = judgments["reviews"]
    if len(rows) != len(index) or {row["id"] for row in rows} != set(index):
        raise ValueError("one review per card required, including abstentions")
    counts = {criterion: Counter() for criterion in CRITERIA}
    for row in rows:
        if not row["reason"].strip() or set(row["ratings"]) != set(CRITERIA):
            raise ValueError("complete rubric and rationale required")
        for criterion, rating in row["ratings"].items():
            if rating not in ("yes", "no", "unclear"):
                raise ValueError("use yes, no or unclear")
            counts[criterion][rating] += 1
    modes = Counter(r["mode"] for group in index.values() for r in group["records"])
    return {
        "cycles_by_mode": modes,
        "distinct_questions": len(index),
        "repeat_cycles": sum(modes.values()) - len(index),
        "ratings": counts,
    }


def export_review(directory, cycles):
    """Create private reveal material separately from the source-masked packet."""
    data = {"seed": secrets.token_hex(32), "cycles": cycles}
    packet, _ = prepare(cycles, data["seed"])
    directory.mkdir(mode=0o700, parents=True, exist_ok=False)
    for name, body in (
        ("private.json", data),
        ("masked.json", {"packet": packet, "packet_digest": digest(packet)}),
    ):
        with (directory / name).open("x") as output:
            json.dump(body, output, indent=2)
    return {"cycles": len(cycles), "cards": len(packet["cards"])}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path, help="private JSON: seed and cycles")
    parser.add_argument("--reveal", type=Path, help="completed review JSON")
    parser.add_argument(
        "--export",
        action="store_true",
        help="read a cycle array from stdin; input is a new private directory",
    )
    args = parser.parse_args()
    if args.export:
        if args.reveal:
            parser.error("export and reveal are separate operations")
        print(json.dumps(export_review(args.input, json.load(sys.stdin))))
        return
    data = json.loads(args.input.read_text())
    packet, index = prepare(data["cycles"], data["seed"])
    if args.reveal:
        judgments = json.loads(args.reveal.read_text())
        output = {"summary": summarize(packet, index, judgments), "index": index}
    else:
        output = {"packet": packet, "packet_digest": digest(packet)}
    print(json.dumps(output, indent=2))


if __name__ == "__main__":
    main()
