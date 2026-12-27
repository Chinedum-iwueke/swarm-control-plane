"""Run inside the reporting environment; no model calls or DB writes."""
import json


def collect(rows):
    from sqlalchemy import text
    from app.db.session import SessionLocal
    from app.services.discovery_investigation import DISCOVERY_ACCESS
    from app.schemas.retrieval import HybridRetrievalRequest
    from app.services.retrieval import _hybrid_search, projection_status

    with SessionLocal() as db:
        db.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
        db.execute(text("SET LOCAL statement_timeout='8s'"))
        state, corpus, stale = projection_status(db)
        if stale or not corpus:
            raise ValueError("stale projection")
        for key, row in rows.items():
            pools = []
            for field in ("question", "rival", "discriminator"):
                result = _hybrid_search(
                    db, HybridRetrievalRequest(query=row[field], limit=6), DISCOVERY_ACCESS
                )
                if result["stale"] or result["corpus_digest"] != corpus:
                    raise ValueError("projection changed")
                pools.append([] if result["abstained"] else [
                    {k: hit[k] for k in ("object_id", "text", "citation", "scientific_type")}
                    for hit in result["hits"]
                ])
            print(json.dumps(dict(key=key, topic=row, corpus=corpus, epoch=state.source_epoch,
                                  pools=pools), default=str), flush=True)
