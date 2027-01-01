"""Read-only decisions from lease-authenticated completion events.

Freeze the revision index alongside the result, never a second copy of its prose.
The digest detects mismatched records, it does not certify scientific merit.
"""

import re
from uuid import UUID

from app.contracts.discovery_reasoning import PATHS
from app.services.evaluator_routing import digest

TYPES = ("alpha_discovery", "alpha_strategy_review")
VERSION = "decision-journal-v1"


def obj(value):
    return value if isinstance(value, dict) else {}


def rows(value):
    return value if isinstance(value, list) else []


def prose(value, size=1200):
    if not isinstance(value, str) or not value.strip():
        return None
    value = value.strip()
    return value if len(value) <= size else value[:size] + "…"


def revision(value):
    return (
        value
        if isinstance(value, str) and re.fullmatch("[0-9a-f]{64}", value)
        else None
    )


def identity(value):
    try:
        return str(UUID(str(value)))
    except ValueError:
        return None


def receipt(task, agent_id, result):
    if task.task_type not in TYPES:
        return {}
    contract = obj(task.input_contract)
    context = obj(contract.get("context"))
    research = obj(context.get("research_intelligence"))
    citations = rows(research.get("citations"))
    memory = obj(context.get("recent_research_memory"))
    lessons = rows(memory.get("verified_publications"))
    pairs = set()
    for item in citations[:512]:
        key = identity(obj(item).get("object_id"))
        sha = revision(obj(item).get("content_digest"))
        if key and sha:
            pairs.add((key, sha))
    binding = {
        "version": VERSION,
        "agent_id": str(agent_id),
        "task_id": str(task.id),
        "attempt": task.attempt_count,
        "task_type": task.task_type,
        "stage": prose(contract.get("stage"), 60),
        "subject_digest": revision(contract.get("subject_digest")),
        "citations": sorted([list(pair) for pair in pairs]),
        "observation_pins": [
            pin
            for item in rows(context.get("reviewed_observations"))[:128]
            if (pin := revision(obj(item).get("pin")))
        ],
        "lesson_digests": [
            sha
            for entry in lessons[:128]
            if (sha := revision(obj(entry).get("lesson_digest")))
        ],
        "partial_index": (
            len(citations) > 512
            or len(lessons) > 128
            or len(rows(context.get("reviewed_observations"))) > 128
        ),
    }
    return {"decision_binding": {**binding, "digest": digest([binding, result])}}


def reference(pair, binding):
    key = identity(obj(pair).get("object_id"))
    sha = revision(pair if isinstance(pair, str) else obj(pair).get("content_digest"))
    matches = [oid for oid, value in binding.get("citations", []) if value == sha]
    if not sha or (not key and not isinstance(pair, str)):
        status = "invalid"
    elif key:
        status = "bound" if key in matches else "unverified"
    elif len(matches) == 1 and not binding.get("partial_index"):
        key, status = matches[0], "bound"
    else:
        status = "ambiguous" if len(matches) > 1 else "unverified"
    return {"object_id": key, "content_digest": sha, "status": status}


def choice(
    path,
    title,
    reason,
    *,
    alternatives=None,
    limits=None,
    action=None,
    evidence=None,
    checks=None,
):
    def phrases(items):
        return [text for item in rows(items)[:30] if (text := prose(item, 400))]

    return {
        "source": path,
        "decision": prose(title, 360),
        "rationale": prose(reason, 4000),
        "alternatives": phrases(alternatives),
        "limitations": prose(limits),
        "next_action": prose(action, 2000),
        "checks": phrases(checks),
        "evidence": evidence or [],
        "partial": any(len(rows(items)) > 30 for items in (alternatives, checks)),
    }


def candidate_binding(item, binding):
    ids = rows(item.get("evidence_object_ids"))
    revisions = rows(item.get("evidence_digests"))
    pairs = set()
    if len(ids) == len(revisions):
        pairs = {(identity(key), revision(sha)) for key, sha in zip(ids, revisions)}
    return {
        **binding,
        "citations": [
            pair for pair in binding.get("citations", []) if tuple(pair) in pairs
        ],
    }


def selected_field(item, path):
    # Allow only known public design fields. Never traverse arbitrary worker paths.
    if path not in PATHS:
        return path
    value = (
        obj(item.get("data")).get(path[5:])
        if path.startswith("data.")
        else item.get(path)
    )
    if isinstance(value, (str, int, float)):
        return f"{path} = {value}"
    return path


def discovery(output, binding):
    brief = obj(output.get("research_brief"))
    disposition = obj(brief.get("disposition"))
    recommendation = disposition.get("recommendation")
    if recommendation in ("specify", "explore", "defer", "await_data", "reject"):
        pairs = rows(brief.get("evidence_pairs"))
        yield choice(
            "research_brief.disposition",
            recommendation,
            disposition.get("rationale"),
            limits=disposition.get("identification_limit"),
            action=recommendation,
            checks=[disposition.get("observable"), disposition.get("control")],
            evidence=[reference(p, binding) for p in pairs[:33]],
        )
    for i, use in enumerate(rows(brief.get("prior_result_assessments"))):
        decision = obj(use).get("decision")
        if decision not in ("adapt", "replicate", "distinguish", "not_applicable"):
            continue
        sha = revision(use.get("lesson_digest"))
        yield choice(
            f"research_brief.prior_result_assessments[{i}]",
            "Prior result · " + decision,
            use.get("reason"),
            evidence=[
                {
                    "status": "supplied_lesson"
                    if sha and sha in binding.get("lesson_digests", [])
                    else "unverified",
                    "content_digest": sha,
                    "object_id": None,
                }
            ],
        )
    gap = obj(brief.get("gap_plan"))
    if prose(gap.get("strategy")) and prose(gap.get("target")):
        yield choice(
            "research_brief.gap_plan",
            f"{gap['strategy']} · {gap['target']}",
            gap.get("missing"),
            checks=[gap.get("expected_observation")],
        )
    abstain = obj(output.get("abstention"))
    if prose(abstain.get("reason_code")):
        yield choice(
            "abstention",
            "Abstain · " + abstain["reason_code"],
            abstain.get("reason"),
            action=abstain.get("recovery_condition"),
            checks=abstain.get("evidence"),
        )
    for group in ("candidates", "representation_plans"):
        for index, raw in enumerate(rows(output.get(group))):
            item = obj(raw)
            root = f"{group}[{index}]"
            label = prose(item.get("candidate_key"), 180) or root
            reasoning = obj(item.get("discovery_reasoning"))
            scope = binding
            if group == "representation_plans":
                if prose(item.get("transformation_rationale")):
                    yield choice(
                        root,
                        label,
                        item["transformation_rationale"],
                        alternatives=item.get("rejected_alternatives"),
                    )
                decisions = item.get("design_decisions")
                root += ".design_decisions"
            else:
                scope = candidate_binding(item, binding)
                title = prose(item.get("title"), 300)
                if title:
                    ids = rows(item.get("evidence_object_ids"))
                    values = rows(item.get("evidence_digests"))
                    references = []
                    if len(ids) == len(values):
                        references = [
                            reference(
                                {"object_id": key, "content_digest": sha}, binding
                            )
                            for key, sha in zip(ids[:33], values[:33])
                        ]
                    elif ids or values:
                        references = [reference({}, binding)]
                    yield choice(
                        root,
                        "Propose · " + title,
                        item.get("mechanism"),
                        alternatives=item.get("rival_explanations"),
                        checks=[
                            reasoning.get("discriminator"),
                            reasoning.get("rejection_rule"),
                            *rows(item.get("falsification_criteria"))[:31],
                        ],
                        evidence=references,
                    )
                for index_use, use in enumerate(rows(reasoning.get("observation_use"))):
                    decision = obj(use).get("decision")
                    if decision not in (
                        "adapt",
                        "replication_proposal",
                        "distinguish",
                        "not_applicable",
                    ):
                        continue
                    pin = revision(use.get("pin"))
                    yield choice(
                        f"{root}.discovery_reasoning.observation_use[{index_use}]",
                        f"{label} · {decision}",
                        use.get("rationale"),
                        action=use.get("test_implication"),
                        evidence=[
                            {
                                "status": "observation_pin"
                                if pin and pin in binding.get("observation_pins", [])
                                else "unverified",
                                "content_digest": pin,
                                "object_id": None,
                            }
                        ],
                    )
                decisions = reasoning.get("decisions")
                root += ".discovery_reasoning.decisions"
            for i, record in enumerate(rows(decisions)):
                decision = obj(record)
                kind = decision.get("classification")
                if kind not in (
                    "proposed_design_choice",
                    "empirical_assumption",
                    "retained_requirement",
                ):
                    continue
                paths = [
                    selected_field(item, prose(p, 180))
                    for p in rows(decision.get("paths"))[:31]
                ]
                yield choice(
                    f"{root}[{i}]",
                    f"{label} · {kind} · {paths[0]}"
                    if paths and paths[0]
                    else f"{label} · {kind}",
                    decision.get("justification"),
                    alternatives=decision.get("alternatives"),
                    limits=decision.get("limitations"),
                    checks=paths,
                    evidence=[
                        reference(p, scope)
                        for p in rows(decision.get("evidence_digests"))[:33]
                    ],
                )


def journal(event, task_type):
    payload = obj(event.payload)
    result = obj(payload.get("result"))
    summary = obj(result.get("summary"))
    binding = obj(payload.get("decision_binding")).copy()
    response = {
        "event_id": str(event.id),
        "task_id": str(event.task_id),
        "agent_id": str(event.agent_id) if event.agent_id else None,
        "attempt": event.attempt_number,
        "recorded_at": event.created_at,
        "task_type": task_type,
        "entries": [],
        "authority": False,
        "status": "unverified",
        "receipt": None,
    }
    attempt = result.get("task_attempt")
    if (
        event.event_type != "task_completed"
        or task_type not in TYPES
        or type(attempt) is not int
        or attempt < 1
        or attempt != event.attempt_number
        or result.get("success") is not True
    ):
        return response
    if "decision_binding" in payload:
        checksum = binding.pop("digest", None)
        if (
            binding.get("version") != VERSION
            or binding.get("task_type") != task_type
            or binding.get("task_id") != str(event.task_id)
            or binding.get("attempt") != attempt
            or (event.agent_id and binding.get("agent_id") != str(event.agent_id))
            or checksum != digest([binding, result])
        ):
            return response
        response.update(
            receipt=checksum,
            agent_id=binding["agent_id"],
            stage=binding["stage"],
            partial_index=binding["partial_index"],
        )
    if task_type == "alpha_strategy_review":
        review = obj(summary.get("alpha_strategy_review"))
        subject = revision(review.get("subject_digest"))
        if (
            not subject
            or review.get("verdict") not in ("approve", "reject")
            or digest(review) != summary.get("review_digest")
            or (binding and binding.get("subject_digest") != subject)
        ):
            return response
        entries = [
            choice(
                "alpha_strategy_review",
                "Review · " + review["verdict"],
                review.get("rationale"),
                checks=review.get("checks"),
                limits=" · ".join(
                    filter(None, (prose(x) for x in rows(review.get("blockers"))[:30]))
                ),
                evidence=[
                    {
                        "status": "review_subject" if binding else "unverified",
                        "content_digest": subject,
                        "object_id": None,
                    }
                ],
            )
        ]
    else:
        entries = discovery(obj(summary.get("alpha_discovery_output")), binding)
    response["status"] = "recorded" if binding else "historical"
    for i, entry in enumerate(entries):
        if i >= 128:
            response["truncated"] = True
            break
        entry["id"] = f"{event.id}/{entry['source']}"
        if len(entry["evidence"]) > 32:
            entry["partial"] = True
            entry["evidence"] = entry["evidence"][:32]
        response["entries"].append(entry)
    return response
