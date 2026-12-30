# ruff: noqa: F811 - fixtures are imported, then requested by name
"""Lane B, row B5: the whole lane (agent/hosted/lane.py: main) on a real JetStream server.

  1. the consumer the lane makes is the one scripts/bootstrap_jetstream.sh makes: neither
     finds anything to change after the other;
  2. a task whose message aged out while no lane ran is done all the same, also one that a
     killed lane had claimed;
  3. a task given back in a rate limit waits in the queue, and is done after it;
  4. a lane that is stopped, or whose terminal is closed, gives its task back, and the next
     lane does it (after the ack wait, as with every worker).

As tests/test_r12_nats.py this deletes the SWARM_* streams of the server it is given: only a
throwaway one, named by NATS_TEST_URL. Without it these are skipped.

  docker run -d --rm --name swarm-lane-b-nats -p 127.0.0.1:14222:4222 nats:2.12.15 -js
  NATS_TEST_URL=nats://127.0.0.1:14222 pytest -q tests/test_lane_b_engines_nats.py
"""

import asyncio
import contextlib
import os
import signal
import subprocess

import pytest

from agent import agent_worker
from agent.hosted import lane
from tests.hosted_tools import bao, runs, tools  # noqa: F401
from tests.swarm_fixtures import ROOT, forge, scripted  # noqa: F401
from tests.test_lane_b_engines import engine_lane, insert, new_task  # noqa: F401
from tests.test_q0_scripted_engine import SLUGIFY, worker  # noqa: F401
from tests.test_r12_delivery import pool  # noqa: F401
from tests.test_r12_nats import NATS_TEST_URL, js_server  # noqa: F401

SUBJECT = "swarm.tasks.engine.claude"


@pytest.fixture
async def queue(js_server, engine_lane, monkeypatch):
    """`async with queue.lane():` runs the lane as `make engine-lane` does, with the relay
    beside it."""
    it = engine_lane
    monkeypatch.setattr(agent_worker, "NATS_URL", NATS_TEST_URL)
    monkeypatch.setattr(agent_worker, "DATABASE_URL", os.environ["DATABASE_URL"])
    monkeypatch.setattr(agent_worker, "FETCH_TIMEOUT_S", 1)
    monkeypatch.setattr(lane, "WAITS_S", (1,))
    monkeypatch.setenv("SPECULATIVE_CANDIDATES", "1")
    monkeypatch.setenv("MODEL_TURNS", "1")
    worked = {}  # Valkey's: seconds worked on a task

    async def add(task, seconds):
        worked[task] = worked.get(task, 0) + seconds

    async def of(task):
        return worked.get(task, 0)

    monkeypatch.setattr(agent_worker.model_turns, "add_worked", add)
    monkeypatch.setattr(agent_worker.model_turns, "worked", of)

    async def relay():
        while True:
            for row in await it.pool.fetch("SELECT * FROM outbox WHERE published_at IS NULL "
                                           "AND subject = $1 ORDER BY id", SUBJECT):  # fmt: skip
                await js_server.publish(SUBJECT, row["payload"],
                                        headers={"Nats-Msg-Id": row["msg_id"]})  # fmt: skip
                await it.pool.execute(
                    "UPDATE outbox SET published_at = now() WHERE id = $1", row["id"]
                )
            await asyncio.sleep(0.1)

    @contextlib.asynccontextmanager
    async def running():
        both = [asyncio.create_task(lane.main("claude")), asyncio.create_task(relay())]
        try:
            yield both[0]
        finally:
            for task in both:
                task.cancel()
            await asyncio.gather(*both, return_exceptions=True)
            for sig in (signal.SIGTERM, signal.SIGHUP):
                asyncio.get_running_loop().remove_signal_handler(sig)

    async def until(task, status):
        async with asyncio.timeout(60):
            while (row := await it.row(task))["status"] != status:
                await asyncio.sleep(0.1)
            return row

    async def left():
        return (await js_server.stream_info("SWARM_TASKS")).state.messages

    it.js, it.running, it.until, it.left = js_server, running, until, left
    return it


def bootstrap():
    env = {**os.environ, "NATS_URL": NATS_TEST_URL, "TIERS": ""}
    env.pop("TASK_ACK_WAIT_S", None)
    script = os.path.join(ROOT, "scripts", "bootstrap_jetstream.sh")
    done = subprocess.run(["bash", script], env=env, check=True, capture_output=True, text=True)
    return done.stdout


async def test_the_lane_and_the_bootstrap_make_the_same_consumer(js_server):
    bootstrap()
    await js_server.delete_consumer("SWARM_TASKS", "engine-claude")
    await lane.consumer(js_server, "claude")
    assert "Differences" not in bootstrap()  # what `nats consumer edit` prints for a change
    info = await js_server.consumer_info("SWARM_TASKS", "engine-claude")
    assert info.config.ack_wait == 90 and info.config.filter_subject == SUBJECT
    await lane.consumer(js_server, "claude")
    again = await js_server.consumer_info("SWARM_TASKS", "engine-claude")
    assert again.created == info.created  # one that is there is left as it is


async def test_a_task_whose_message_aged_out_is_done(queue):
    task = new_task()
    await insert(queue.pool, task)  # and no message: TASKS_MAX_AGE is over
    async with queue.running():
        assert (await queue.until(task, "done"))["first_pass_green"] is True
        async with asyncio.timeout(10):
            while await queue.left():
                await asyncio.sleep(0.1)
    assert len(queue.forge.pulls) == 1 and len(queue.tools.calls("claude")) == 1


async def test_a_killed_lanes_task_is_done(queue):
    """Nobody gave it back: its row says `claimed`, and its message aged out."""
    task = new_task()
    await insert(queue.pool, task, status="claimed")
    await queue.pool.execute("UPDATE tasks SET claimed_by='engine-claude-dead', "
                             "heartbeat_at=now() - interval '1 day'")  # fmt: skip
    async with queue.running():
        assert (await queue.until(task, "done"))["claimed_by"].startswith("engine-claude-")
    assert len(queue.forge.pulls) == 1


async def test_a_task_waits_out_a_rate_limit_in_the_queue(queue):
    task = new_task()
    await insert(queue.pool, task)
    queue.tools.play("claude", {"refused": [429, "rate_limit"]}, {"write": SLUGIFY})
    async with queue.running():
        await queue.until(task, "done")
    assert len(queue.tools.calls("claude")) == 2 and len(queue.forge.pulls) == 1
    again = await queue.pool.fetch("SELECT msg_id FROM outbox WHERE subject = $1", SUBJECT)
    assert len({row["msg_id"] for row in again}) == 2  # the server drops a repeated id


@pytest.mark.parametrize("sig", [signal.SIGTERM, signal.SIGHUP])
async def test_a_lane_that_is_told_to_end_gives_its_task_back(queue, sig):
    task = new_task()
    await insert(queue.pool, task)
    queue.tools.play("claude", {"answers": 500, "pause": 0.2}, {"write": SLUGIFY})
    async with queue.running() as going:
        while not queue.tools.calls("claude"):
            await asyncio.sleep(0.1)
        assert signal.getsignal(sig) != signal.SIG_DFL  # it would end these tests
        os.kill(os.getpid(), sig)
        with pytest.raises(asyncio.CancelledError):
            await going
    row = await queue.row(task)
    assert (row["status"], row["claimed_by"]) == ("pending", None)
    assert await queue.pool.fetchval("SELECT count(*) FROM hosted_lanes") == 0
    async with queue.running():
        await queue.until(task, "done")
    assert len(queue.forge.pulls) == 1
