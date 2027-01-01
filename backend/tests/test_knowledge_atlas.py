from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.services import knowledge_atlas as service
from app.services.evidence import EvidenceAccessContext

ACCESS = EvidenceAccessContext(
    actor="atlas", projects=frozenset({"work"}), max_access_class="internal"
)


@pytest.fixture
def db(monkeypatch):
    engine = create_engine("sqlite://")
    service.Node.__table__.create(engine)
    service.Edge.__table__.create(engine)
    monkeypatch.setattr(service, "_revision", lambda db: "a" * 64)
    with Session(engine) as session:
        yield session


def node(kind="claim", project="work", access="internal", label="sample"):
    return service.Node(
        object_id=uuid4(),
        object_type=kind,
        project=project,
        access_class=access,
        content_digest="b" * 64,
        label=label,
        projection_version="test",
    )


def test_aggregate_is_authorized_at_both_ends_and_provenance(db):
    source = node("result")
    target = node()
    other = node(project="elsewhere")
    restricted = node(access="protected")
    db.add_all([source, target, other, restricted])

    def link(a=source, b=target, p=source, **kwargs):
        return service.Edge(
            edge_id=uuid4(),
            subject_id=a.object_id,
            object_id=b.object_id,
            provenance_object_id=p.object_id,
            access_class="internal",
            predicate="supports",
            record_digest="d" * 64,
            projection_version="test",
            **kwargs,
        )

    db.add_all(
        [
            link(),
            link(p=restricted),
            link(p=other),
            link(a=restricted),
            link(b=other),
            link(valid_until=datetime.now(UTC) - timedelta(days=1)),
        ]
    )
    data = service.atlas(db, ACCESS)
    assert {n["id"] for n in data["nodes"]} == {source.object_id, target.object_id}
    assert data["bridges"] == [
        {"source": "result", "target": "claim", "predicate": "supports", "count": 1}
    ]
    assert len(data["communities"]) == 2
    with pytest.raises(HTTPException) as error:
        service.atlas(db, ACCESS, project="elsewhere")
    assert error.value.status_code == 403


def test_diversity_paging_and_revision_change(db, monkeypatch):
    db.add_all([node() for _ in range(2010)])
    db.add(node("decision", label="Exact 1% observation"))
    data = service.atlas(db, ACCESS)
    assert len(data["nodes"]) == 2000
    assert "decision" in {n["object_type"] for n in data["nodes"]}
    assert len(service.atlas(db, ACCESS, q="%")["nodes"]) == 1
    first = service.atlas(db, ACCESS, kind="claim")
    second = service.atlas(
        db,
        ACCESS,
        kind="claim",
        after=first["nodes"][-1]["id"],
        revision=first["revision"],
    )
    assert len(second["nodes"]) == 500
    assert not {n["id"] for n in first["nodes"]}.intersection(
        n["id"] for n in second["nodes"]
    )
    for args in [{"after": uuid4()}, {"revision": "c" * 64}]:
        with pytest.raises(HTTPException) as error:
            service.atlas(db, ACCESS, kind="claim", **args)
        assert error.value.status_code == 409
    reads = iter(["a" * 64, "b" * 64])
    monkeypatch.setattr(service, "_revision", lambda db: next(reads))
    with pytest.raises(HTTPException):
        service.atlas(db, ACCESS)
