"""Runs inside the API image only via the operator-gated VM2 command."""

import json
import sys
from datetime import UTC, datetime, timedelta
from uuid import UUID

from app.core.config import get_settings
from app.db.session import SessionLocal
from app.models import (
    Agent,
    AgentCapabilityGrant,
    AgentCharter,
    AgentCredential,
    RolePackage,
    WorkloadIdentity,
    WorkloadIdentityEvent,
)
from app.models.fleet import MachineObservation
from app.schemas.package import RolePackageCreate
from app.schemas.workload_identity import WorkloadIdentityCreate
from app.services.packages import verify_package
from app.services.workload_identity import (
    append_event,
    bind_credentials,
    create_identity,
    digest,
    validate_identity,
)
from fastapi import HTTPException
from sqlalchemy import func, select, text

HELD: set[str] = set()
ACTOR = "mission-control-renewal"
WAIT = timedelta(seconds=180)


class Denied(ValueError):
    pass


def require(condition, message):
    if not condition:
        raise Denied(message)


def clock(db):
    now = db.scalar(select(func.clock_timestamp()))
    require(abs((datetime.now(UTC) - now).total_seconds()) < 10, "clock_skew")
    return now


def subject(db, slug):
    require(slug not in HELD, "operator_hold")
    a = db.scalar(select(Agent).filter_by(slug=slug).with_for_update())
    require(a and a.is_enabled, "disabled_or_unknown")
    credentials = db.scalars(
        select(AgentCredential)
        .filter_by(agent_id=a.id, revoked_at=None)
        .with_for_update()
    ).all()
    require(
        len(credentials) == 1 and credentials[0].rotation_state == "active",
        "ambiguous_credential",
    )
    c = credentials[0]
    w = db.get(WorkloadIdentity, c.workload_identity_id, with_for_update=True)
    require(w and w.agent_id == a.id, "missing_binding")
    if slug in {"vm1-fleet-observer", "vm2-fleet-observer"}:
        require(w.scopes == ["fleet:write"], "fleet_scope_drift")
    return a, c, w


def signal(db, a, w):
    if "fleet:write" in w.scopes:
        return db.scalar(
            select(func.max(MachineObservation.observed_at)).filter_by(
                agent_id=a.id, machine=a.machine
            )
        )
    return a.last_heartbeat_at


def verify(db, a, c, w, now, *, replacement=False):
    path = (
        "/v1/agent/fleet/observations"
        if "fleet:write" in w.scopes
        else "/v1/agent/heartbeat"
    )
    require(validate_identity(db, a, c, "POST", path, now) == w, "enforcement_required")
    require(
        w.revoked_at is None and w.audience == "invariance-control-plane",
        "invalid_audience",
    )
    require(c.expires_at is None or c.expires_at > now, "expired_credential")
    package = db.get(RolePackage, w.package_id)
    charter = db.get(AgentCharter, w.charter_id)
    verify_package(
        RolePackageCreate.model_validate(package, from_attributes=True),
        get_settings().package_signing_secret,
    )
    manifest = w.manifest
    require(
        digest(manifest) == w.manifest_digest
        and manifest["agent_id"] == str(a.id)
        and manifest["machine"] == a.machine
        and manifest["audience"] == w.audience
        and manifest["accountable_owner"] == w.accountable_owner
        and sorted(manifest["scopes"]) == sorted(w.scopes)
        and datetime.fromisoformat(manifest["expires_at"]) == w.expires_at
        and manifest["charter_digest"]
        == charter.manifest_digest
        == digest(charter.manifest)
        and manifest["package_digest"] == package.manifest_digest
        and a.machine in package.manifest["allowed_machines"]
        and a.machine in charter.manifest["allowed_machines"],
        "authority_drift",
    )
    if "fleet:write" not in w.scopes:
        require(
            a.heartbeat_metadata.get("role_package_digest") == package.manifest_digest,
            "attestation_mismatch",
        )
    grants = db.scalars(
        select(AgentCapabilityGrant)
        .filter_by(
            agent_id=a.id,
            package_id=package.id,
            charter_id=charter.id,
            machine=a.machine,
            status="active",
            revoked_at=None,
        )
        .with_for_update()
    ).all()
    for capability in package.manifest["required_capabilities"]:
        require(
            any(
                g.capability == capability
                and g.expires_at > now
                and (not replacement or g.expires_at >= w.expires_at)
                for g in grants
            ),
            "grant_lifetime",
        )
    return grants


def plan(db, slug, now):
    a, c, w = subject(db, slug)
    grants = verify(db, a, c, w, now)
    deadline = now.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(
        days=90
    )
    observed = signal(db, a, w)
    require(
        observed and now - timedelta(seconds=180) <= observed <= now, "producer_silent"
    )
    require(w.expires_at > now + WAIT, "insufficient_rollback_window")
    blockers = []
    if w.expires_at > now + timedelta(days=30):
        blockers.append("outside_renewal_window")
    if c.expires_at and c.expires_at < deadline:
        blockers.append("rotate_credential_first")
    coverage = {
        g.capability: max(x.expires_at for x in grants if x.capability == g.capability)
        for g in grants
    }
    if any(end < deadline for end in coverage.values()):
        blockers.append("grant_lifetime")
    return {
        "blockers": blockers,
        "grant_deadlines": {k: t.isoformat() for k, t in coverage.items()},
        "agent": slug,
        "agent_id": str(a.id),
        "machine": a.machine,
        "owner": w.accountable_owner,
        "credential": str(c.id),
        "identity": str(w.id),
        "manifest": w.manifest_digest,
        "charter": str(w.charter_id),
        "package": str(w.package_id),
        "audience": w.audience,
        "scopes": sorted(w.scopes),
        "expires_at": w.expires_at.isoformat(),
        "replacement_end": deadline.isoformat(),
        "credential_end": c.expires_at.isoformat() if c.expires_at else None,
        "grant_set": sorted(g.record_digest for g in grants),
    }


def stage(db, slug, approval, now):
    p = plan(db, slug, now)
    require(
        approval["plan"] == p
        and approval["approved_by"] == p["owner"]
        and approval["decision"] == "approve"
        and isinstance(approval["reference"], str)
        and 0 < len(approval["reference"].strip()) <= 120,
        "owner_approval_required",
    )
    approved = datetime.fromisoformat(approval["approved_at"])
    require(now - timedelta(hours=1) <= approved <= now, "approval_stale")
    require(not p["blockers"], "renewal_blocked")
    a, c, old = subject(db, slug)
    end = datetime.fromisoformat(p["replacement_end"])
    require(
        old.expires_at <= now + timedelta(days=30) and end > old.expires_at,
        "outside_renewal_window",
    )
    require(c.expires_at is None or c.expires_at >= end, "rotate_credential_first")
    new = create_identity(
        db,
        WorkloadIdentityCreate(
            agent_id=a.id,
            charter_id=old.charter_id,
            package_id=old.package_id,
            version="mc008-" + digest(approval)[:24],
            audience=old.audience,
            scopes=old.scopes,
            accountable_owner=old.accountable_owner,
            expires_at=end,
            created_by=ACTOR,
        ),
    )
    db.flush()
    require(bind_credentials(db, new, ACTOR) == 1, "binding_changed")
    db.flush()
    verify(db, a, c, new, now=max(now, new.valid_from), replacement=True)
    append_event(
        db,
        new,
        "renewal_staged",
        ACTOR,
        {
            "prior": str(old.id),
            "credential": str(c.id),
            "approval": digest(approval),
            "owner": p["owner"],
            "bound_at": clock(db).isoformat(),
        },
    )
    return "staged"


def retire(db, w, kind, now, other):
    w.status = "revoked"
    w.revoked_at = now
    w.revoked_by = ACTOR
    w.revocation_reason = kind
    append_event(db, w, kind, ACTOR, {"other": str(other.id)})
    db.flush()


def settle(db, slug, now):
    a, c, new = subject(db, slug)
    e = db.scalar(
        select(WorkloadIdentityEvent)
        .filter_by(identity_id=new.id)
        .order_by(WorkloadIdentityEvent.sequence.desc())
        .limit(1)
    )
    if not e or e.event_type != "renewal_staged" or e.actor != ACTOR:
        return "no_pending_renewal"
    old = db.get(WorkloadIdentity, UUID(e.payload["prior"]), with_for_update=True)
    bound = datetime.fromisoformat(e.payload["bound_at"])
    require(
        str(c.id) == e.payload["credential"]
        and old.agent_id == a.id
        and old.status == "active"
        and new.status == "active"
        and old.revoked_at is None
        and new.revoked_at is None
        and old.package_id == new.package_id
        and old.charter_id == new.charter_id
        and old.scopes == new.scopes,
        "concurrent_authority_change",
    )
    observed = signal(db, a, new)
    if (
        observed
        and c.last_used_at
        and bound < observed <= now
        and bound < c.last_used_at <= now
        and now - bound <= WAIT
    ):
        verify(db, a, c, new, now, replacement=True)
        retire(db, old, "renewal_predecessor_retired", now, new)
        append_event(
            db,
            new,
            "renewal_confirmed",
            ACTOR,
            {"producer_at": observed.isoformat(), "prior": str(old.id)},
        )
        return "confirmed"
    if now - bound < WAIT:
        return "waiting"
    c.workload_identity_id = old.id
    db.flush()
    verify(db, a, c, old, now)
    retire(db, new, "renewal_rolled_back", now, old)
    append_event(db, old, "renewal_restored", ACTOR, {"replacement": str(new.id)})
    return "rolled_back"


def main():
    command, slug = sys.argv[1:3]
    with SessionLocal.begin() as db:
        db.execute(text("SET LOCAL lock_timeout='2s'"))
        db.execute(text("SET LOCAL statement_timeout='5s'"))
        now = clock(db)
        if command == "plan":
            result = plan(db, slug, now)
        elif command == "apply":
            result = stage(db, slug, json.loads(sys.argv[3]), now)
        elif command == "settle":
            result = settle(db, slug, now)
        else:
            raise Denied("invalid_operation")
    print(json.dumps(result))


if __name__ == "__main__":
    try:
        main()
    except Denied as exc:
        sys.exit(str(exc))
    except (HTTPException, ValueError, KeyError, TypeError):
        sys.exit("Authority verification failed")
