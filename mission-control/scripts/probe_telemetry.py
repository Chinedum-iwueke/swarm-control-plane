"""Read-only real-database commissioning probe; run in the authorized API environment.

Loads candidate projection files from a staging directory, never replaces running
service modules. The optional retrieval check persists its normal audit event;
otherwise the probe is read-only. Output contains allowlisted event
metadata only. This is not a production HTTP/SSE delivery certification.
"""

import argparse
import importlib.util
import json
import sys
import time
from pathlib import Path


def main(root, window, verify_retrieval=False):
    from app.db.session import SessionLocal
    from app.main import app  # noqa: F401 - register existing model mappings
    from app.services.evidence import ORCHESTRATOR_ACCESS
    from sqlalchemy import text

    for module in ("knowledge_activity", "mission_control_telemetry"):
        name = f"app.services.{module}"
        spec = importlib.util.spec_from_file_location(
            name, root / f"backend/app/services/{module}.py"
        )
        loaded = importlib.util.module_from_spec(spec)
        sys.modules[name] = loaded
        spec.loader.exec_module(loaded)
    telemetry = sys.modules["app.services.mission_control_telemetry"]
    retrieval = None
    graph = None
    if verify_retrieval:
        import httpx
        from app.core.config import get_settings

        response = httpx.post(
            "http://127.0.0.1:8787/v1/research/retrieval/query",
            headers={"Authorization": f"Bearer {get_settings().orchestrator_secret}"},
            json={"query": "volatility", "limit": 1, "channels": ["lexical"]},
            timeout=20,
        )
        retrieval = {
            "status": response.status_code,
            "object_ids": [h["object_id"] for h in response.json().get("hits", [])]
            if response.is_success
            else [],
        }
        if retrieval["object_ids"]:
            graph_response = httpx.post(
                "http://127.0.0.1:8787/v1/research/graph/query",
                headers={
                    "Authorization": f"Bearer {get_settings().orchestrator_secret}"
                },
                json={
                    "root_ids": retrieval["object_ids"],
                    "mode": "neighborhood",
                    "max_depth": 1,
                    "max_nodes": 10,
                    "page_size": 10,
                },
                timeout=15,
            )
            graph = (
                graph_response.json()
                if graph_response.is_success
                else {"error_status": graph_response.status_code}
            )
    started = time.monotonic()
    with SessionLocal() as db:
        db.execute(text("SET TRANSACTION READ ONLY"))
        db.execute(text("SET LOCAL statement_timeout = 1500"))
        assert db.execute(text("SHOW transaction_read_only")).scalar() == "on"
        snapshot = telemetry.snapshot(db, ORCHESTRATOR_ACCESS)
        page = telemetry.read_events(db, ORCHESTRATOR_ACCESS, window=window)
        db.rollback()
    print(
        json.dumps(
            {
                "verification": "real-record read-only probe; not live deployed transport",
                "authorized_retrieval": retrieval,
                "graph": graph,
                "elapsed_seconds": round(time.monotonic() - started, 3),
                "snapshot": snapshot,
                "page": page,
            }
        )
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path)
    parser.add_argument("--window", choices=["live", "1h", "1d", "7d"], default="live")
    parser.add_argument(
        "--verify-retrieval",
        action="store_true",
        help="Issue one authenticated lexical retrieval through the existing API; its normal audit event is persisted",
    )
    args = parser.parse_args()
    main(args.root, args.window, args.verify_retrieval)
