import subprocess
from uuid import uuid4

import pytest

from swarm_worker.models import Task
from swarm_worker.planner.engine import CodexProposalPlanner
from swarm_worker.planner.repository_context import build, search


@pytest.fixture
def index(tmp_path):
    root = tmp_path / "example"
    source = root / "src"
    source.mkdir(parents=True)
    module = source / "planner.py"
    module.write_text("def inspect_queue(): pass\npassword = 'neverforward'\n")
    (source / "secrets.py").write_text("inspect_queue neverforward")
    (source / "dataset.csv").write_text("inspect_queue neverforward")
    (source / "link.py").symlink_to("secrets.py")
    for command in (
        ["init"],
        ["add", "."],
        [
            "-c",
            "user.name=Test",
            "-c",
            "user.email=test@example.invalid",
            "commit",
            "-m",
            "test",
        ],
    ):
        subprocess.run(["git", *command], cwd=root, check=True)
    module.write_text("inspect_queue uncommitted")
    index = tmp_path / "index.db"
    assert not search(index, ["queue"])["available"]
    assert not index.exists()
    build(index, [source])
    return index


@pytest.mark.asyncio
async def test_source_context_is_revision_bound_and_read_only(
    tmp_path, monkeypatch, index
):
    turns = [{"role": "founder", "content": "inspect_queue"}]
    result = search(index, turns)
    assert len(result["hits"]) == 1
    assert result["hits"][0]["source"].startswith("example/src/planner.py:1@")
    assert "uncommitted" not in str(result)
    assert "neverforward" not in str(result)
    planner = CodexProposalPlanner(
        codex_binary=tmp_path,
        codex_home=tmp_path,
        model="offline",
        timeout_seconds=1,
        working_directory=tmp_path,
        source_index=index,
    )
    thread = uuid4()
    task = Task.model_construct(
        task_type="founder_request",
        project="example",
        conversation_id=thread,
        conversation_revision=2,
        input_contract={
            "schema_version": 2,
            "request_kind": "task",
            "objective": "inspect_queue",
            "conversation_id": str(thread),
            "conversation_revision": 2,
            "conversation_context": turns,
            "suggested_identifiers": {},
            "specification_guide": {},
            "grounding_context": {},
        },
    )
    prompts = []

    async def invoke(schema, prompt, prefix):
        prompts.append(prompt)
        return {
            "schema_version": 1,
            "response_kind": "respond",
            "summary": "Example " * 200,
            "interpretation": "Explanation only.",
            "grounding_citations": ["example/src/planner.py"],
        }

    monkeypatch.setattr(planner, "_invoke", invoke)
    response = await planner.plan(task)
    assert len(response.summary) > 1000
    assert response.proposed_task is None
    assert "def inspect_queue" in prompts[0]
    assert task.input_contract["grounding_context"] == {}
    task.conversation_revision = 3
    await planner.plan(task)
    assert "def inspect_queue" not in prompts[1]


def test_question_has_priority_over_instructions(tmp_path):
    import sqlite3
    from contextlib import closing

    path = tmp_path / "sources.db"
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("CREATE TABLE revisions(repo PRIMARY KEY, revision)")
        db.execute("INSERT INTO revisions VALUES ('bt','test')")
        db.execute(
            "CREATE VIRTUAL TABLE sources USING fts5(repo, path, line UNINDEXED, body)"
        )
        for i in range(15):
            db.execute(
                "INSERT INTO sources VALUES ('bt','other.py',?,?)",
                (
                    i,
                    "read only commissioning check indexed citation data readiness limits",
                ),
            )
        db.execute("INSERT INTO sources VALUES ('bt','sizing.py',1,'forex sizing')")
    result = search(
        path,
        [
            "Read only commissioning check. Does it support forex sizing? "
            "Cite indexed citation data readiness limits."
        ],
    )
    assert "sizing.py" in result["hits"][0]["source"]
    assert len(result["hits"]) <= 8
