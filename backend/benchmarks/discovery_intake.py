"""Pre-nomination metadata review and DISC-010 shadow enrichment. Never dispatch."""

import json
import re
import sys
from collections import Counter
from itertools import zip_longest

from app.db.session import SessionLocal
from app.models.surveillance import SurveillancePublication, SurveillanceRoutingEvent
from app.services import daily_research as daily
from app.services.daily_signals import recent_screens, screen_questions
from sqlalchemy import select, text

# Title cues are for triage, not inferred findings. Require market context for generic terms.
MARKET = re.compile(
    r"\b(stock|assets?|financial|markets?|equity|portfolio|trading|returns?|prices?|futures|crypto\w*|bitcoin|liquidity|order book|volatility|arbitrage|forex|options?)\b",
    re.IGNORECASE,
)
CUES = {
    "microstructure": (
        r"order flow|order book|price impact|liquidity|microstructure|bid.ask",
        "Identify the event timestamp and distinguish temporary pressure from stale quotes. Verify trades/book availability.",
    ),
    "relative_value": (
        r"cointegrat|pairs trading|mispricing|arbitrage|lead.lag|basis spread",
        "Check synchronized prices, hedge estimation and a common-exposure control.",
    ),
    "volatility_risk": (
        r"volatility|drawdown|tail risk|downside|correlation",
        "Identify the future risk measure and compare with a lagged realized-risk baseline.",
    ),
    "prediction": (
        r"predict|forecast|momentum|reversal|return anomaly|factor invest",
        "Extract the predictor, release lag and forward horizon; compare with lagged target and market controls.",
    ),
}


def shortlist(publications, per_topic=4):
    groups = {k: [] for k in CUES}
    seen = set()
    versions = {}
    ordered = []
    counts = Counter()
    for pub in publications:
        counts["unreviewed"] += 1
        match = re.fullmatch(
            r"https://arxiv\.org/abs/([0-9]{4}\.[0-9]{4,5})v([0-9]+)", pub.canonical_url
        )
        if not match:
            ordered.append(pub)
            continue
        key, version = match[1], int(match[2])
        if key in versions:
            counts["duplicate_versions"] += 1
        if key not in versions or versions[key][0] < version:
            versions[key] = (version, pub)
    ordered.extend(item for _, item in versions.values())
    for pub in sorted(
        ordered, key=lambda item: (item.published_at, str(item.id)), reverse=True
    ):
        title = " ".join(pub.title.split())
        norm = re.sub(r"\W+", " ", title.casefold()).strip()
        if not norm or norm in seen:
            counts["duplicate_or_empty_title"] += 1
            continue
        seen.add(norm)
        topic = next(
            (
                k
                for k, (pat, _) in CUES.items()
                if MARKET.search(title) and re.search(pat, title, re.IGNORECASE)
            ),
            None,
        )
        if not topic:
            counts["no_title_match"] += 1
            continue
        counts[topic] += 1
        if len(groups[topic]) < per_topic:
            groups[topic].append(
                {
                    "publication_id": str(pub.id),
                    "publication_digest": pub.content_digest,
                    "fetch_receipt_digest": pub.provenance["fetch_receipt_digest"],
                    "source": pub.provenance["source_key"],
                    "title": title,
                    "url": pub.canonical_url,
                    "published_at": pub.published_at.isoformat(),
                    "topic": topic,
                    "investigation": CUES[topic][1],
                    "status": "needs_source_review",
                }
            )
    return {
        "counts": counts,
        "shortlist": [p for batch in zip_longest(*groups.values()) for p in batch if p],
        "basis": "title only; no inferred paper claims or scientific approval",
    }


def run():
    with SessionLocal() as db:
        db.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
        db.execute(text("SET LOCAL statement_timeout='20s'"))
        now = db.scalar(text("select transaction_timestamp()"))
        p, e = SurveillancePublication, SurveillanceRoutingEvent
        already_reviewed = (
            select(e.id)
            .where(e.publication_id == p.id, e.decided_by == "founder-operator")
            .exists()
        )
        query = (
            daily._current_publications("bulletproof-bt", now)
            .where(~already_reviewed)
            .order_by(p.published_at.desc(), p.id)
        )
        external = shortlist(db.scalars(query.execution_options(yield_per=100)))
        receipts = recent_screens(db, now)
        history = db.execute(
            select(
                daily.ResearchDailyCycle.question_digest,
                daily.ResearchDailyCycle.digest,
            )
        ).all()
        used = {(d or {}).get("selection", {}).get("trial_digest") for _, d in history}
        prior = {q for q, _ in history}
        prior.update(
            daily.question_digest(h.specification["research_question"])
            for h in db.scalars(select(daily.ResearchHypothesis))
        )
        leads = []
        for question, selection in screen_questions(
            receipts, prior, daily.question_digest
        ):
            key = daily.question_digest(question["question"])
            if selection["trial_digest"] in used or key in prior:
                continue
            prior.add(key)
            leads.append({"question": question["question"], "selection": selection})
        return {
            "as_of": now.isoformat(),
            "execution_authority": False,
            "external": external,
            "statistical": {"receipts_sampled": len(receipts), "unused": leads},
        }


if __name__ == "__main__":
    if sys.stdout.isatty():
        raise SystemExit("Send internal records to a private report.")
    print(json.dumps(run()))
