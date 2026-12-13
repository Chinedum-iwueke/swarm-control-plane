from __future__ import annotations

import argparse
import json
import time

from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import or_, select

from app.db.session import SessionLocal
from app.models.alpha_campaign import AlphaCampaign
from app.models.alpha_discovery import AlphaDiscoveryCycle, AlphaResearchMandate
from app.services.alpha_campaign import PRE_AUTHORING_DEFERRALS, reconcile_campaign
from app.services.campaign_observation import record_reconciliation_outcome

_AUTO_RECOVERABLE_ATTENTION_CATEGORIES = {
    "governed_pipeline_task_failed",
    "qualification_dataset_binding_mismatch",
    "qualification_overlap_admission_missing_or_invalid",
    "strategy_engineering_failed",
    "strategy_not_qualified",
}


def _error_detail(exc: Exception):
    return (
        exc.errors(include_input=False)
        if isinstance(exc, ValidationError)
        else str(exc)[:2000]
    )


def run_once() -> dict:
    with SessionLocal() as db:
        active_mandate_campaign = (
            select(AlphaDiscoveryCycle.id)
            .join(
                AlphaResearchMandate,
                AlphaResearchMandate.id == AlphaDiscoveryCycle.mandate_id,
            )
            .where(
                AlphaDiscoveryCycle.campaign_id == AlphaCampaign.id,
                AlphaResearchMandate.status == "active",
            )
            .exists()
        )
        campaigns = db.scalars(
            select(AlphaCampaign)
            .where(
                or_(
                    AlphaCampaign.status == "running",
                    (
                        (AlphaCampaign.status == "needs_attention")
                        & (
                            or_(
                                AlphaCampaign.terminal_reason["category"].astext.in_(
                                    _AUTO_RECOVERABLE_ATTENTION_CATEGORIES
                                ),
                                (AlphaCampaign.phase == "scientific_requirements_review")
                                & AlphaCampaign.next_action.in_(
                                    {*PRE_AUTHORING_DEFERRALS, "renew_weekly_research_mandate", "restore_requirements_producer_identity"}
                                ),
                            )
                        )
                        & active_mandate_campaign
                    ),
                )
            )
            .order_by(AlphaCampaign.created_at)
            .with_for_update(skip_locked=True)
        ).all()
        failures = []
        for campaign in campaigns:
            try:
                with db.begin_nested():
                    reconcile_campaign(db, campaign)
                    record_reconciliation_outcome(db, campaign)
            except (
                HTTPException,
                KeyError,
                TypeError,
                ValidationError,
                ValueError,
            ) as exc:
                # Persist outside the rolled-back savepoint; keep automatic retry eligible.
                record_reconciliation_outcome(db, campaign, exc)
                failure = {
                    "campaign_id": str(campaign.id),
                    "error": type(exc).__name__,
                    "detail": _error_detail(exc),
                }
                failures.append(failure)
                print(
                    json.dumps(
                        {"event": "alpha_campaign_reconciliation_failed", **failure},
                        sort_keys=True,
                    ),
                    flush=True,
                )
        db.commit()
        failed_ids = {item['campaign_id'] for item in failures}
        successful = [item for item in campaigns if str(item.id) not in failed_ids]
        result = {
            "event": ("alpha_campaign_reconciliation_degraded" if failures
                      else "alpha_campaign_reconciliation_complete"),
            "attempted_campaigns": len(campaigns),
            "active_campaigns": sum(
                item.status == "running" for item in successful
            ),
            "reconciled_campaigns": len(successful),
            "failed_campaigns": failures,
            "campaigns": [
                {
                    "id": str(item.id),
                    "status": item.status,
                    "phase": item.phase,
                    "next_action": item.next_action,
                    "hypotheses": item.hypothesis_count,
                    "trials": item.trial_count,
                }
                for item in successful
            ],
        }
        print(json.dumps(result, sort_keys=True), flush=True)
        return result


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--continuous", action="store_true")
    parser.add_argument("--poll-seconds", type=float, default=15.0)
    args = parser.parse_args()
    while True:
        try:
            run_once()
        except Exception as exc:
            print(
                json.dumps(
                    {
                        "event": "alpha_campaign_reconciliation_failed",
                        "error": type(exc).__name__,
                        "detail": _error_detail(exc),
                    },
                    sort_keys=True,
                ),
                flush=True,
            )
            if not args.continuous:
                raise
        if not args.continuous:
            return 0
        time.sleep(max(1.0, args.poll_seconds))


if __name__ == "__main__":
    raise SystemExit(main())
