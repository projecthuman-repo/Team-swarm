"""Review R18 — durable graph checkpoints install from the lock.

With the real langgraph-checkpoint-postgres (in the `orchestration` extra)
on a real Postgres: `open_checkpointer` sets up its tables in the test
schema, a task run writes its checkpoints there, and a second process
opened on the same database reads the checkpoint the first wrote and
handles the task's redelivery exactly as one process handles it today.
"""

import contextlib
import json
import os
import subprocess
import sys
import urllib.parse
import uuid

import pytest

try:
    import langgraph.checkpoint.postgres.aio  # noqa: F401
except ImportError as err:  # pragma: no cover - only without the orchestration extra
    # R22: under REQUIRE_POSTGRES=1 (make verify-integration) deferred is not skipped
    if os.environ.get("REQUIRE_POSTGRES") == "1":
        raise RuntimeError(
            "REQUIRE_POSTGRES=1 but langgraph-checkpoint-postgres is not installed: "
            "uv sync --frozen --group agent --group dev --extra orchestration"
        ) from err
    pytest.skip("the orchestration extra is not installed", allow_module_level=True)

from agent import delivery  # noqa: E402
from agent import orchestrator_langgraph as graph_mod  # noqa: E402
from agent.budget import BudgetExceeded  # noqa: E402
from tests.test_r14_graph import (  # noqa: E402,F401 - fixtures
    Message,
    flow,
    insert,
    new_task,
    pool,
    row,
)

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
DATABASE_URL = os.environ.get("DATABASE_URL", "postgres://postgres:dev@localhost:5432/swarm")


def saver_dsn(schema: str) -> str:
    """The libpq URI with the test schema first on the search path."""
    options = urllib.parse.quote(f"-c search_path={schema},public")
    sep = "&" if "?" in DATABASE_URL else "?"
    return f"{DATABASE_URL}{sep}options={options}"


async def test_checkpoints_survive_a_restart(pg, pool, flow, monkeypatch):  # noqa: F811
    schema = await pg.fetchval("SELECT current_schema()")
    monkeypatch.setenv("GRAPH_CHECKPOINT", "postgres")
    monkeypatch.setattr(graph_mod, "DATABASE_URL", saver_dsn(schema))
    task = new_task()
    await insert(pool, task)

    # process one: the task fails transiently — retried, checkpoints written
    flow.raises = BudgetExceeded("spent 2 > budget 1 tokens")
    async with contextlib.AsyncExitStack() as stack:
        saver = await graph_mod.open_checkpointer(stack)
        assert type(saver).__name__ == "AsyncPostgresSaver"
        graph = graph_mod.build_graph(pool, saver)
        first = Message(task, delivered=1)
        assert await graph_mod.consume(pool, graph, first) == "retry"
    listed = await pg.fetch(
        "SELECT table_name FROM information_schema.tables WHERE table_schema = $1", schema
    )
    tables = {r["table_name"] for r in listed}
    assert {
        "checkpoints",
        "checkpoint_writes",
        "checkpoint_blobs",
        "checkpoint_migrations",
    } <= tables
    written = await pg.fetchval(
        "SELECT count(*) FROM checkpoints WHERE thread_id = $1", task.task_id
    )
    assert written > 0
    assert (await row(pool, task))["status"] == "pending"

    # process two, opened on the same database: reads that checkpoint, then
    # handles the redelivery as one process would (fresh run, done)
    env = dict(os.environ, GRAPH_CHECKPOINT="postgres", R18_SCHEMA=schema,
               R18_SAVER_DSN=saver_dsn(schema), R18_TASK=task.SerializeToString().hex(),
               DATABASE_URL=DATABASE_URL)  # fmt: skip
    out = subprocess.run(
        [sys.executable, os.path.join(ROOT, "tests", "r18_graph_process.py")],
        env=env, capture_output=True, text=True, timeout=120,
    )  # fmt: skip
    assert out.returncode == 0, out.stderr[-2000:]
    second = json.loads(out.stdout.strip().splitlines()[-1])
    assert second["saver"] == "AsyncPostgresSaver"
    assert (second["found_outcome"], second["found_delivered"]) == ("retry", 1)
    assert second["outcome"] == "done" and second["calls"] == ["ack"]
    r = await row(pool, task)
    assert r["status"] == "done" and r["attempt"] == 1


async def test_the_checkpoint_tables_are_set_up_once_and_kept(pg, monkeypatch):
    schema = await pg.fetchval("SELECT current_schema()")
    monkeypatch.setenv("GRAPH_CHECKPOINT", "postgres")
    monkeypatch.setattr(graph_mod, "DATABASE_URL", saver_dsn(schema))
    for _ in range(2):  # a restart runs setup() again: idempotent
        async with contextlib.AsyncExitStack() as stack:
            await graph_mod.open_checkpointer(stack)
    assert await pg.fetchval("SELECT count(*) FROM checkpoint_migrations") > 0


def test_delivery_ladder_unchanged_by_the_extra():
    # the extra adds packages only: nothing of the queue path depends on it
    assert delivery.retry_delay(1) == delivery.TASK_RETRY_LADDER_S[0]
    assert uuid.UUID(new_task().task_id)


def test_require_postgres_fails_without_the_checkpoint_package():
    """R22: the module skip above cannot hide the acceptance test under
    REQUIRE_POSTGRES=1 — a missing package is an error, not a skip."""
    code = (
        "import sys, pytest; sys.modules['langgraph.checkpoint.postgres.aio'] = None; "
        "sys.exit(pytest.main(['-q', '-p', 'no:cacheprovider', 'tests/test_r18_checkpoints.py',"
        " '-k', 'survive']))"
    )
    for required, expected in (("1", 2), ("0", 5)):  # 2: collection error, 5: nothing ran
        env = dict(os.environ, REQUIRE_POSTGRES=required)
        out = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env,
                             capture_output=True, text=True, timeout=120)  # fmt: skip
        assert out.returncode == expected, (required, out.stdout[-1500:])
