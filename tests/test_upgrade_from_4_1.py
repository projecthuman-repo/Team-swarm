"""An installation of 4.1, the version on main before 4.4.0, taken to this one.

`make start` applies db/schema.sql to the database it finds and runs no migration;
tests/fixtures/schema-4.1.sql is 4.1's own file.
"""

import os
import shutil
import subprocess
import uuid

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SHAPE = (
    "SELECT table_name, column_name, data_type, udt_name, is_nullable, column_default,"
    " generation_expression FROM information_schema.columns"
    " WHERE table_schema = current_schema() ORDER BY 1, 2"
)
INDEXES = (
    "SELECT tablename, indexname FROM pg_indexes WHERE schemaname = current_schema() ORDER BY 1, 2"
)


def read(*path):
    with open(os.path.join(ROOT, *path)) as f:
        return f.read()


async def test_make_starts_schema_takes_a_4_1_database_to_a_fresh_ones_shape(pg):
    fresh = [tuple(r) for r in await pg.fetch(SHAPE)], [tuple(r) for r in await pg.fetch(INDEXES)]
    schema = await pg.fetchval("SELECT current_schema()")
    await pg.execute(f"DROP SCHEMA {schema} CASCADE; CREATE SCHEMA {schema}")
    await pg.execute(read("tests", "fixtures", "schema-4.1.sql"))
    before = {r["column_name"] for r in await pg.fetch(SHAPE) if r["table_name"] == "tasks"}
    assert not before & {"labels", "tokens_spent", "gate_stage1_ms", "repo"}  # really 4.1's
    task = uuid.uuid4()
    await pg.execute(
        "INSERT INTO tasks (task_id, role, status, budget_tokens, title)"
        " VALUES ($1, 'backend', 'done', 5, 'old')",
        task,
    )
    await pg.execute("INSERT INTO lessons (lesson_id, text) VALUES ($1, 'kept')", uuid.uuid4())

    for _ in range(2):  # every later `make start` applies it again
        await pg.execute(read("db", "schema.sql"))
        assert [tuple(r) for r in await pg.fetch(SHAPE)] == fresh[0]
        assert [tuple(r) for r in await pg.fetch(INDEXES)] == fresh[1]

    row = await pg.fetchrow("SELECT * FROM tasks WHERE task_id = $1", task)
    assert row["title"] == "old" and row["status"] == "done"
    assert row["labels"] == [] and row["rubric_misses"] == 0
    assert await pg.fetchval("SELECT text FROM lessons") == "kept"


async def test_a_task_whose_message_is_gone_is_ended(pg):
    """4.1 acknowledged the message of a task whose worker had died, and left the row."""
    text = read("scripts", "bootstrap.sh")
    guard = "if grep -qx 'SWARM_TASKS holds 0 message(s)' <<< \"$streams\"; then"
    ends = text[text.index(guard) :].split("<<'E'\n")[1].split("\nE\n")[0]

    async def task(status, minutes, payload=None):
        tid = uuid.uuid4()
        await pg.execute(
            "INSERT INTO tasks (task_id, role, status, budget_tokens, payload, updated_at)"
            " VALUES ($1, 'backend', $2, 5, $3, now() - make_interval(mins => $4))",
            *(tid, status, payload, minutes),
        )
        return tid

    ended = {await task("claimed", 11), await task("pending", 4000)}
    await task("claimed", 9)  # somebody may hold it
    await task("pending", 4000, payload=b"x")  # not from before: it can be replayed
    await task("done", 4000)
    sent = "INSERT INTO outbox (subject, msg_id, payload, published_at) VALUES ('s', $1, '', "

    async def failed():
        await pg.execute(ends)
        rows = await pg.fetch("SELECT task_id FROM tasks WHERE status = 'failed'")
        return {r["task_id"] for r in rows}

    # a message on its way, whatever its id says, may be any task's
    await pg.execute(sent + "NULL)", "again-x")
    assert await failed() == set()
    await pg.execute("UPDATE outbox SET published_at = now() - interval '9 minutes'")
    assert await failed() == set()
    await pg.execute("UPDATE outbox SET published_at = now() - interval '11 minutes'")
    assert await failed() == ended


@pytest.mark.skipif(not shutil.which("psql"), reason="needs psql")
async def test_a_volume_of_another_c_library_is_made_good(pg, tmp_path):
    """PostgreSQL refuses to copy a template1 whose collation version is not the library's."""
    url = os.environ.get("DATABASE_URL", "postgres://postgres:dev@localhost:5432/swarm")
    name = f"moved_{uuid.uuid4().hex[:8]}"
    await pg.execute(f"CREATE DATABASE {name}")
    if await pg.fetchval("SELECT datcollversion FROM pg_database WHERE datname = $1", name) is None:
        await pg.execute(f"DROP DATABASE {name}")
        pytest.skip("this server's locale has no version")
    stale = (
        "SELECT count(*) FROM pg_database WHERE datname = $1"
        " AND datcollversion IS DISTINCT FROM pg_database_collation_actual_version(oid)"
    )
    try:
        await pg.execute("UPDATE pg_database SET datcollversion = '2.36' WHERE datname = $1", name)
        assert await pg.fetchval(stale, name) == 1
        text = read("scripts", "bootstrap.sh")
        loop = text[text.index("for db in $(") : text.index('echo "==> ensuring the databases')]
        shim = tmp_path / "docker"  # `docker exec <container> psql …`, on this server
        shim.write_text('#!/bin/bash\nshift 2\nexec "$@"\n')
        shim.chmod(0o755)
        host = url.split("@")[1].split("/")[0]
        env = os.environ | {
            "PGHOST": host.split(":")[0],
            "PGPORT": host.split(":")[1],
            "PGPASSWORD": url.split(":")[2].split("@")[0],
        }
        said = subprocess.run(
            ["bash", "-ec", f"RUNTIME={shim} pg=x\n{loop}"],
            env=env, capture_output=True, text=True,
        )  # fmt: skip
        assert said.returncode == 0, said.stderr
        assert f"the database {name} is from another C library" in said.stdout
        assert await pg.fetchval(stale, name) == 0
    finally:
        await pg.execute(f"DROP DATABASE {name}")
