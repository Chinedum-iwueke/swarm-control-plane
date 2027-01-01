"""Line-based local Chromium fixture. Only for test-disposable.sh databases."""

import json
import os
import sys
from uuid import uuid4

from app.db.session import SessionLocal, engine
from app.models import Agent, Task
from app.services.decision_journal import receipt
from app.services.evidence import EvidenceAccessContext
from app.services.mission_control_telemetry import read_events
from app.services.tasks import append_task_event


def main():
    if (
        os.getenv("MC_RENEW_TEST") != "disposable"
        or engine.url.host != "127.0.0.1"
        or engine.url.database != "mc_renew_test"
    ):
        raise RuntimeError("Requires isolated test database")
    project = "timeline-" + uuid4().hex[:8]
    access = EvidenceAccessContext(
        actor="fixture", projects=frozenset({project}), max_access_class="internal"
    )
    with SessionLocal() as db:
        agent = Agent(
            slug=project,
            display_name="Fixture",
            role="review",
            machine="test",
            hermes_profile="test",
        )
        db.add(agent)
        db.commit()
        print(json.dumps({"ready": True}), flush=True)
        for line in sys.stdin:
            request = json.loads(line)
            if request.get("publish"):
                task = Task(
                    task_number=uuid4().hex[:12],
                    project=project,
                    task_type="alpha_discovery",
                    title="Test",
                    objective="Test",
                    status="succeeded",
                    priority=1,
                    risk_level=1,
                    created_by="test",
                    plan_digest="a" * 64,
                    attempt_count=1,
                )
                db.add(task)
                db.flush()
                result = {
                    "task_attempt": 1,
                    "success": True,
                    "summary": {
                        "alpha_discovery_output": {
                            "abstention": {"reason_code": "await_data"}
                        }
                    },
                }
                event = append_task_event(
                    db,
                    task,
                    "task_completed",
                    "done",
                    agent_id=agent.id,
                    payload={"result": result, **receipt(task, agent.id, result)},
                )
                response = {"id": str(event.id)}
            else:
                response = read_events(db, access, cursor=request.get("cursor"))
            db.commit()
            print(json.dumps(response), flush=True)


if __name__ == "__main__":
    main()
