"""Identity handover against an isolated, migrated test database only."""

import hashlib
import hmac
import os
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

pytestmark = pytest.mark.skipif(
    os.environ.get("MC_RENEW_TEST") != "disposable",
    reason="Requires disposable PostgreSQL",
)


@pytest.fixture()
def fixture():
    import renewal as r
    from app.db.session import engine
    from app.models import PackageDeployment, WorkloadIdentityControl
    from app.schemas.package import RolePackageManifest
    from app.services.packages import canonical_manifest

    assert engine.url.host == "127.0.0.1" and engine.url.database == "mc_renew_test"
    with r.SessionLocal() as db:
        db.add(
            WorkloadIdentityControl(
                id=1,
                enforcement_active=True,
                policy_version="test",
                policy_digest="e" * 64,
            )
        )
        now = datetime.now(UTC)
        machine = "test-host"
        owner = "operator"
        manifest = RolePackageManifest(
            schema_version=1,
            name="test-planner",
            version="1.0.0",
            role="test",
            task_types=["founder_request"],
            required_capabilities=["plan"],
            allowed_machines=[machine],
            risk_ceiling=0,
            compatibility={
                "worker_version_min": "1.0.0",
                "worker_version_max_exclusive": "2.0.0",
            },
            permission_profile={"name": "test", "network_access": "control-plane"},
            repository_profile={},
        ).model_dump(mode="json")
        package = r.RolePackage(
            name="test-planner",
            version="1.0.0",
            manifest=manifest,
            manifest_digest=r.digest(manifest),
            signature=hmac.new(
                r.get_settings().package_signing_secret.encode(),
                canonical_manifest(manifest),
                hashlib.sha256,
            ).hexdigest(),
            source_repository="test",
            source_commit="a" * 40,
            created_by="operator",
        )
        a = r.Agent(
            slug="test-" + uuid4().hex,
            display_name="test",
            role="test",
            machine=machine,
            hermes_profile="test",
            is_enabled=True,
            last_heartbeat_at=now,
            capabilities=["plan"],
            heartbeat_metadata={"role_package_digest": package.manifest_digest},
        )
        db.add_all([a, package])
        db.flush()
        charter = {"allowed_machines": [machine], "accountable_owner": owner}
        ch = r.AgentCharter(
            agent_id=a.id,
            version="1",
            manifest=charter,
            manifest_digest=r.digest(charter),
            status="active",
            created_by=owner,
        )
        db.add_all(
            [
                ch,
                PackageDeployment(
                    agent_id=a.id,
                    package_id=package.id,
                    is_active=True,
                    deployed_by=owner,
                ),
            ]
        )
        db.flush()
        db.add(
            r.AgentCapabilityGrant(
                agent_id=a.id,
                charter_id=ch.id,
                package_id=package.id,
                capability="plan",
                machine=machine,
                task_types=["founder_request"],
                repositories=[],
                risk_ceiling=0,
                accountable_owner=owner,
                status="active",
                granted_by=owner,
                reason="test",
                expires_at=now + timedelta(days=120),
                record_digest="b" * 64,
            )
        )
        db.flush()
        old = r.create_identity(
            db,
            r.WorkloadIdentityCreate(
                agent_id=a.id,
                charter_id=ch.id,
                package_id=package.id,
                version="original",
                audience="invariance-control-plane",
                scopes=["heartbeat:write"],
                accountable_owner=owner,
                expires_at=now + timedelta(days=10),
                created_by=owner,
            ),
        )
        c = r.AgentCredential(
            agent_id=a.id,
            workload_identity_id=old.id,
            token_prefix="synthetic",
            token_digest="0" * 64,
        )
        db.add(c)
        db.flush()
        now = r.clock(db)
        ticket = {
            "approved_at": now.isoformat(),
            "decision": "approve",
            "reference": "test-only",
            "approved_by": owner,
            "plan": r.plan(db, a.slug, now),
        }
        yield r, db, a, c, old, ticket, now
        db.rollback()


def test_continuity_and_one_time_approval(fixture):
    r, db, a, c, old, ticket, now = fixture
    assert r.stage(db, a.slug, ticket, now) == "staged"
    db.flush()
    new = db.get(r.WorkloadIdentity, c.workload_identity_id)
    assert new.scopes == old.scopes and new.id != old.id and old.status == "active"
    assert r.settle(db, a.slug, r.clock(db)) == "waiting"
    c.last_used_at = r.clock(db)
    a.last_heartbeat_at = r.clock(db)
    db.flush()
    assert r.settle(db, a.slug, r.clock(db)) == "confirmed"
    db.flush()
    assert old.status == "revoked" and new.status == "active"
    with pytest.raises(r.Denied):
        r.stage(db, a.slug, ticket, r.clock(db))


def test_silence_rolls_back(fixture):
    r, db, a, c, old, ticket, now = fixture
    r.stage(db, a.slug, ticket, now)
    db.flush()
    new = db.get(r.WorkloadIdentity, c.workload_identity_id)
    assert r.settle(db, a.slug, now + timedelta(minutes=4)) == "rolled_back"
    assert (
        new.status == "revoked"
        and c.workload_identity_id == old.id
        and old.status == "active"
    )


def test_denied_drift_overlap_and_hold(fixture, monkeypatch):
    r, db, a, c, old, ticket, now = fixture
    for patch in (
        {"approved_by": "other"},
        {"decision": "deny"},
        {"approved_at": (now + timedelta(days=1)).isoformat()},
        {"plan": dict(ticket["plan"], scopes=["task:lease"])},
    ):
        with pytest.raises(r.Denied):
            r.stage(db, a.slug, dict(ticket, **patch), now)
    with monkeypatch.context() as patch:
        patch.setattr(r, "HELD", {a.slug})
        with pytest.raises(r.Denied, match="operator_hold"):
            r.stage(db, a.slug, ticket, now)
    c.rotation_state = "overlap"
    with pytest.raises(r.Denied):
        r.stage(db, a.slug, ticket, now)
    c.rotation_state = "active"
    a.heartbeat_metadata = {}
    with pytest.raises(r.Denied):
        r.stage(db, a.slug, ticket, now)
    assert c.workload_identity_id == old.id


def test_credential_and_grant_deadlines_are_distinct(fixture):
    r, db, a, c, old, ticket, now = fixture
    c.expires_at = now + timedelta(days=4)
    grant = db.scalar(r.select(r.AgentCapabilityGrant).filter_by(agent_id=a.id))
    grant.expires_at = old.expires_at - timedelta(milliseconds=182)
    db.flush()
    ticket["plan"] = r.plan(db, a.slug, now)
    assert ticket["plan"]["blockers"] == ["rotate_credential_first", "grant_lifetime"]
    with pytest.raises(r.Denied):
        r.stage(db, a.slug, ticket, now)
    assert c.workload_identity_id == old.id


@pytest.mark.parametrize("slug", ["vm1-fleet-observer", "vm2-fleet-observer"])
def test_released_observers_reject_non_telemetry_scope(fixture, slug):
    r, db, a, c, old, _ticket, _now = fixture
    a.slug = slug
    db.flush()
    with pytest.raises(r.Denied, match="fleet_scope_drift"):
        r.subject(db, slug)
    assert c.workload_identity_id == old.id
