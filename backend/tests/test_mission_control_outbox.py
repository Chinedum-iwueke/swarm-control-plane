"""Use a disposable migrated PostgreSQL on MC_LIVE_TEST_PORT, never production."""

import importlib.util
import os
from pathlib import Path
from uuid import UUID, uuid4

import psycopg
import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from app.db.session import Base
from app.services.mission_control_outbox import lock_pending

path = (
    Path(__file__).parents[1]
    / "alembic/versions/b6a482ef0901_mission_control_outbox.py"
)
spec = importlib.util.spec_from_file_location("mc_migration", path)
migration = importlib.util.module_from_spec(spec)
spec.loader.exec_module(migration)
replay_spec = importlib.util.spec_from_file_location(
    "replay_migration", path.with_name("c03b4471a2d3_live_replay.py")
)
replay_migration = importlib.util.module_from_spec(replay_spec)
replay_spec.loader.exec_module(replay_migration)


def test_registered_source_columns_and_batch_limit():
    for name, entity in migration.SOURCES.items():
        table = Base.metadata.tables[name]
        for field in ("id", entity, migration.CLOCKS.get(name, "created_at")):
            assert not table.c[field].nullable
    for limit in (0, 501):
        with pytest.raises(ValueError):
            lock_pending(None, limit=limit)


@pytest.fixture
def pg():
    if not os.getenv("MC_LIVE_TEST_PORT"):
        pytest.skip(
            "Requires disposable local PostgreSQL migrated to at least a3d5e8b16f04"
        )
    port = int(os.environ["MC_LIVE_TEST_PORT"])
    schema = "mc_test_" + uuid4().hex
    url = f"postgresql+psycopg://postgres@127.0.0.1:{port}/postgres"
    engine = create_engine(url, connect_args={"options": f"-csearch_path={schema}"})
    try:
        with engine.begin() as conn:
            conn.exec_driver_sql(f"CREATE SCHEMA {schema}")
            for name in migration.SOURCES:
                # Preserve the real column types without touching production sequences.
                conn.exec_driver_sql(
                    f"CREATE TABLE {name} AS SELECT * FROM public.{name} WITH NO DATA"
                )
            with Operations.context(MigrationContext.configure(conn)):
                migration.upgrade()
                replay_migration.upgrade()
        yield engine
    finally:
        with engine.begin() as conn:
            conn.exec_driver_sql(f"DROP SCHEMA IF EXISTS {schema} CASCADE")
        engine.dispose()


def emit(conn, event_id):
    conn.execute(
        text(
            "INSERT INTO task_events(id,task_id,created_at,message) VALUES (:id,:task,now(),'private sentinel')"
        ),
        {"id": event_id, "task": uuid4()},
    )


def test_atomic_signal_rollback_and_duplicate_identity(pg):
    with psycopg.connect(
        pg.url.render_as_string().replace("+psycopg", ""), autocommit=True
    ) as listener:
        listener.execute("LISTEN mission_control_outbox_v1")
        with pg.connect() as conn:
            emit(conn, 1)
            assert conn.scalar(text("SELECT count(*) FROM mission_control_outbox")) == 1
            with pg.connect() as other:
                assert not other.scalar(
                    text("SELECT count(*) FROM mission_control_outbox")
                )
            conn.rollback()
            assert not conn.scalar(text("SELECT count(*) FROM mission_control_outbox"))
            assert not list(listener.notifies(timeout=0.1))
            emit(conn, 2)
            emit(conn, 2)
            emit(conn, 3)
            assert not list(listener.notifies(timeout=0.1))
            conn.commit()
            signals = list(listener.notifies(timeout=0.3))
            assert [signal.payload for signal in signals] == [""]
            rows = conn.execute(text("SELECT * FROM mission_control_outbox")).all()
            assert len(rows) == 2 and "private sentinel" not in str(rows)


def test_all_trigger_bindings_and_reversal(pg):
    with pg.begin() as conn:
        for name, entity in migration.SOURCES.items():
            columns = Base.metadata.tables[name].c
            clock = migration.CLOCKS.get(name, "created_at")
            fields = {
                k: uuid4() if columns[k].type.python_type is UUID else 12
                for k in ("id", entity)
            }
            keys = ",".join(fields)
            params = ",".join(":" + key for key in fields)
            conn.execute(
                text(f"INSERT INTO {name} ({keys},{clock}) VALUES ({params},now())"),
                fields,
            )
            row = conn.execute(
                text("SELECT * FROM mission_control_outbox WHERE source=:source"),
                {"source": name},
            ).one()
            assert row.entity_id == str(fields[entity])
            assert row.source_event_id == str(fields["id"])
            assert row.schema_version == 1 and row.dispatched_at is None
        with Operations.context(MigrationContext.configure(conn)):
            replay_migration.downgrade()
            migration.downgrade()
        assert conn.scalar(text("SELECT to_regclass('mission_control_outbox')")) is None
        emit(conn, 100)


def test_out_of_order_commits_skip_locks_and_consumer_restart(pg):
    with pg.connect() as slow:
        emit(slow, 10)
        with pg.begin() as fast:
            emit(fast, 11)
        with Session(pg) as consumer:
            first = lock_pending(consumer, limit=1)
            assert first[0].source_event_id == "11"
            slow.commit()
            with Session(pg) as second:
                assert [row.source_event_id for row in lock_pending(second)] == ["10"]
            # Exit without acknowledgement and lose all client state.
    pg.dispose()
    with Session(pg) as restarted:
        assert [row.source_event_id for row in lock_pending(restarted)] == ["10", "11"]


def test_replay_late_commits_retries_retention_and_offline(pg):
    from app.services.live_replay import dispatch, replay

    def read(cursor=None, limit=10):
        with Session(pg) as db:
            return replay(db, cursor, limit)

    assert read() == {"status": "offline"}
    with Session(pg) as db, db.begin():
        assert dispatch(db) == 0
    start = read()["cursor"]
    with pg.connect() as slow:
        emit(slow, 1)
        with pg.begin() as fast:
            emit(fast, 2)
        with Session(pg) as crashed:
            assert dispatch(crashed) == 1
            with Session(pg) as rival:
                assert dispatch(rival) == 0
            crashed.rollback()
        assert read(start)["events"] == []
        with Session(pg) as db, db.begin():
            assert dispatch(db) == 1
        slow.commit()
    with Session(pg) as db, db.begin():
        assert dispatch(db) == 1
    first = read(start, 1)
    assert first["more"] and first == read(start, 1)
    assert first["events"][0]["source_event_id"] == "2"
    assert read(first["cursor"])["events"][0]["source_event_id"] == "1"
    with pg.begin() as conn:
        emit(conn, 3)
    with Session(pg) as db, db.begin():
        assert dispatch(db, retention=2) == 1
    assert read(start)["status"] == "reset"
    assert read("alien:1")["status"] == "reset"
    assert read(first["cursor"])["status"] == "ok"
    with pg.begin() as conn:
        conn.execute(
            text("UPDATE mc_replay_head SET heartbeat=now()-interval '1 minute'")
        )
    assert read(first["cursor"])["status"] == "offline"
