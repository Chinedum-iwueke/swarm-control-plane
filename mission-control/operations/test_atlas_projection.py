"""Full-size synthetic projection with ephemeral tables on disposable PostgreSQL."""

import os
import time

import pytest


@pytest.mark.skipif(
    os.getenv("MC_RENEW_TEST") != "disposable", reason="disposable Postgres only"
)
def test_atlas_scope_and_epoch():
    from app.db.session import SessionLocal, engine
    from app.models.graph import EvidenceGraphProjectionState
    from app.models.retrieval import EvidenceCorpusFreshness
    from app.services.evidence import EvidenceAccessContext
    from app.services.graph import PROJECTION_NAME
    from app.services.knowledge_atlas import atlas
    from app.services.retrieval import PROJECTION_NAME as EPOCH_NAME
    from fastapi import HTTPException
    from sqlalchemy import text

    assert engine.url.host == "127.0.0.1" and engine.url.database == "mc_renew_test"
    with SessionLocal() as db:
        for table in [
            "evidence_corpus_freshness",
            "evidence_graph_projection_states",
            "evidence_graph_projection_nodes",
            "evidence_graph_projection_edges",
        ]:
            db.execute(
                text(
                    f"CREATE TEMP TABLE {table} (LIKE public.{table} INCLUDING DEFAULTS INCLUDING INDEXES) ON COMMIT DROP"
                )
            )
        db.add(
            EvidenceCorpusFreshness(
                corpus_name=EPOCH_NAME, epoch=2, corpus_digest="b" * 64
            )
        )
        db.add(
            EvidenceGraphProjectionState(
                projection_name=PROJECTION_NAME,
                projection_version="test",
                corpus_digest="b" * 64,
                source_epoch=2,
                node_count=25000,
                edge_count=24999,
                manifest={},
                manifest_digest="c" * 64,
            )
        )
        db.flush()
        db.execute(
            text("""
          INSERT INTO evidence_graph_projection_nodes
            (object_id,object_type,project,access_class,content_digest,label,projection_version)
          SELECT md5(i::text)::uuid,CASE WHEN i=1 THEN 'decision' ELSE 'claim' END,
            CASE WHEN i=25000 THEN 'outside' ELSE 'test' END,
            'internal',repeat('a',64),'record '||i,'test' FROM generate_series(1,25000) i
        """)
        )
        db.execute(
            text("""
          INSERT INTO evidence_graph_projection_edges
            (edge_id,subject_id,predicate,object_id,provenance_object_id,access_class,record_digest,projection_version)
          SELECT md5(i::text)::uuid,md5('1')::uuid,'decides_on',md5(i::text)::uuid,
            md5(i::text)::uuid,'internal',repeat('c',64),'test' FROM generate_series(2,25000) i
        """)
        )
        access = EvidenceAccessContext(
            actor="test", projects=frozenset({"test"}), max_access_class="internal"
        )
        started = time.monotonic()
        result = atlas(db, access)
        print(
            f"Atlas overview for 25k fixture in {time.monotonic() - started:.3f} seconds"
        )
        assert len(result["nodes"]) == 2000
        assert atlas(db, access)["nodes"] == result["nodes"]
        outside = EvidenceAccessContext(
            actor="test", projects=frozenset({"other"}), max_access_class="internal"
        )
        assert not atlas(db, outside)["nodes"]
        assert result["communities"] == [
            {"type": "claim", "count": 24998},
            {"type": "decision", "count": 1},
        ]
        assert result["bridges"] == [
            {
                "source": "decision",
                "target": "claim",
                "predicate": "decides_on",
                "count": 24998,
            }
        ]
        assert len(atlas(db, access, q="record 25000")["nodes"]) == 0
        # Exercise the actual graph path and audit projection without touching durable data.
        from app.schemas.graph import GraphQueryRequest
        from app.services.graph import query_graph
        from app.services.knowledge_activity import record_path, read_activity
        from app.services.mission_control_telemetry import knowledge_event
        from datetime import datetime, UTC

        db.execute(
            text("""
          INSERT INTO canonical_evidence_objects
            (id,schema_version,object_schema_version,object_type,content_version,content_digest,
             producer,project,access_class,authority_class,payload,created_by)
          SELECT object_id,'canonical-identity-v1.0.0','canonical-evidence-v1.0.0',object_type,'test',content_digest,'{}',project,
             access_class,'institutional','{}','test' FROM evidence_graph_projection_nodes
          WHERE object_id in (md5('1')::uuid,md5('2')::uuid)
        """)
        )
        db.execute(
            text("""
          INSERT INTO canonical_evidence_edges
            (id,subject_id,predicate,object_id,provenance_object_id,access_class,record_digest)
          SELECT edge_id,subject_id,predicate,object_id,provenance_object_id,access_class,record_digest
          FROM evidence_graph_projection_edges WHERE edge_id=md5('2')::uuid
        """)
        )
        # Canonical insert triggers advance the corpus epoch. Bind our matching fixture.
        from app.services.retrieval import corpus_epoch

        db.get(
            EvidenceGraphProjectionState, PROJECTION_NAME
        ).source_epoch = corpus_epoch(db)
        db.flush()
        root, target = db.execute(text("SELECT md5('2')::uuid,md5('1')::uuid")).one()
        query = GraphQueryRequest(
            root_ids=[root],
            target_id=target,
            mode="paths",
            direction="incoming",
            max_depth=1,
        )
        graph = query_graph(db, query, access)
        assert graph["paths"] == [[root, target]]
        record_path(db, graph, query.direction, access.actor)
        (row,) = read_activity(db, access)["items"]
        hop = knowledge_event(row, datetime.now(UTC))
        assert hop["kind"] == "knowledge.relationship.traversed"
        assert hop["details"]["direction"] == "incoming"
        assert hop["object_id"] == str(target) and hop["details"]["target_id"] == str(
            root
        )
        assert query_graph(db, query, access)["paths"] == [[root, target]]
        db.execute(text("UPDATE evidence_corpus_freshness SET epoch=epoch+1"))
        with pytest.raises(HTTPException) as err:
            atlas(db, access)
        assert err.value.status_code == 409
