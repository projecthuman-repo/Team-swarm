"""Lane B: what its rows share — the message's fields, where a task is published, and
migrations 016 to 019 (each applied twice, and the same as db/schema.sql).
"""

import os
import types
import uuid

import pytest

from agent import agent_worker, delivery, model_turns
from ingest import engine_route
from scripts import dlq_triage
from tests.test_r11_flow import Pool

task_pb2 = agent_worker.task_pb2

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
TABLES = ("packs", "pack_prompts", "hosted_runs", "hosted_lanes", "hosted_routes",
          "hosted_route_calls", "tasks")  # fmt: skip
MIGRATIONS = ("016_packs.sql", "017_task_engine.sql", "018_hosted_runs.sql",
              "019_hosted_routes.sql", "028_lane_repository.sql")  # fmt: skip


def sql(*path):
    with open(os.path.join(ROOT, "db", *path)) as f:
        return f.read()


def test_the_message_carries_engine_model_and_prompt():
    old = task_pb2.Task(task_id="1", role="backend", title="x")
    assert task_pb2.Task.FromString(old.SerializeToString()).engine == ""
    pack = task_pb2.PackPrompt(pack="p", prompt="2", tests=["test_a"], gates=["full"])
    task = task_pb2.Task(task_id="1", engine="claude", model="opus", pack=pack)
    again = task_pb2.Task.FromString(task.SerializeToString())
    assert (again.engine, again.model, list(again.pack.tests)) == ("claude", "opus", ["test_a"])
    assert not old.HasField("pack")
    numbers = {f.name: f.number for f in task_pb2.Task.DESCRIPTOR.fields if f.number > 11}
    ours, lane_c = {"engine": 12, "model": 13, "pack": 14}, {"repo": 16, "queue": 17}
    assert numbers == ours | lane_c


@pytest.mark.parametrize("labels, hard, engine", [
    ([], "", ""), (["engine:claude"], "", "claude"), (["engine:codex", "bug"], "", "codex"),
    (["engine:local"], "claude", ""), (["engine:gemini"], "claude", ""),
    (["swarm-hard"], "", ""), (["swarm-hard"], "claude", "claude"),
    (["swarm-hard", "engine:codex"], "claude", "codex"),
    (["swarm-hard", "engine:local"], "claude", ""), (["bug"], "claude", ""),
    (["swarm-hard"], "nonsense", ""),
])  # fmt: skip
def test_the_engine_an_issue_asks_for(monkeypatch, labels, hard, engine):
    monkeypatch.setenv("SWARM_HARD_ENGINE", hard)
    assert engine_route.of_labels(labels) == engine


def test_a_task_of_an_engine_lane_is_published_to_the_lane():
    routed = engine_route.routed
    assert routed("swarm.tasks.backend", types.SimpleNamespace()) == "swarm.tasks.backend"
    assert routed("swarm.tasks.backend", types.SimpleNamespace(engine="")) == "swarm.tasks.backend"
    lane = types.SimpleNamespace(engine="codex")
    assert routed("swarm.tasks.backend.9b-q4", lane) == "swarm.tasks.engine.codex"
    assert engine_route.durable_of("codex") == "engine-codex"


async def columns(conn):
    rows = await conn.fetch(
        "SELECT table_name, column_name, data_type, is_nullable, column_default "
        "FROM information_schema.columns WHERE table_schema=current_schema() "
        "AND table_name = ANY($1)", list(TABLES))  # fmt: skip
    schema = await conn.fetchval("SELECT current_schema()")
    return {(r["table_name"], r["column_name"]): (
        r["data_type"], r["is_nullable"],
        (r["column_default"] or "").replace(f"{schema}.", "")) for r in rows}  # fmt: skip


async def test_the_migrations_and_the_schema_are_one(pg):
    """On a database of 4.4 the migrations give what schema.sql gives a new one."""
    new = await columns(pg)
    assert ("packs", "base_sha") in new and ("tasks", "engine") in new
    await pg.execute(
        "DROP TABLE pack_prompts, packs, hosted_runs, hosted_lanes, hosted_route_calls, "
        "hosted_routes; "
        "ALTER TABLE tasks DROP COLUMN engine, DROP COLUMN model"
    )
    for _ in range(2):
        for name in MIGRATIONS:
            await pg.execute(sql("migrations", name))
    assert await columns(pg) == new
    await pg.execute(  # and schema.sql again, as every `make start` does
        "DROP TABLE pack_prompts, packs, hosted_runs, hosted_lanes, hosted_route_calls, "
        "hosted_routes; "
        "ALTER TABLE tasks DROP COLUMN engine, DROP COLUMN model"
    )
    await pg.execute(sql("schema.sql"))
    assert await columns(pg) == new


async def test_a_task_of_an_engine_lane_is_given_back_and_replayed_there(pg, monkeypatch):
    monkeypatch.setattr(model_turns, "turns", lambda: 1)
    task = task_pb2.Task(task_id=str(uuid.uuid4()), role="backend", title="x", engine="claude")
    tid = uuid.UUID(task.task_id)
    await pg.execute(
        "INSERT INTO tasks(task_id, role, status, budget_tokens, payload, claimed_by) "
        "VALUES($1, 'backend', 'claimed', 1, $2, $3)",
        tid, task.SerializeToString(), agent_worker.WORKER_ID)  # fmt: skip

    class Message:
        async def ack(self):
            pass

    await agent_worker.give_back(Pool(pg), Message(), task, delivery.MAX_DELIVER)
    await pg.execute("UPDATE tasks SET status='failed' WHERE task_id=$1", tid)
    assert await dlq_triage.replay_task_by_id(Pool(pg), str(tid)) == "swarm.tasks.engine.claude"
    subjects = [r["subject"] for r in await pg.fetch("SELECT subject FROM outbox ORDER BY id")]
    assert subjects == ["swarm.tasks.engine.claude"] * 2
