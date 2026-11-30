"""Review R12 on a real JetStream server: two workers on one durable.

  1. a task that runs for three ack waits is delivered once and ends `done`;
  2. the worker holding a task is killed: the other takes it over within two
     ack waits and finishes it;
  3. a task that fails transiently once is retried and ends `done`;
  4. a task that fails transiently five times reaches SWARM_DLQ;
  5. (review R20) a holder stopped past the stale limit, resumed after the
     other worker finished the task, leaves no outcome.

The streams and consumers come from the real scripts/bootstrap_jetstream.sh
(with a 2 s ack wait). The test DELETES the SWARM_* streams of the server it
is given, so it runs only against a throwaway server named by
NATS_TEST_URL (`scripts/r12_queue_scenarios.sh` starts one); without it, or
without the `nats` CLI, it is skipped — or fails with REQUIRE_NATS=1.
The test publishes the task message itself, standing in for the relay.
"""

import asyncio
import json
import os
import shutil
import subprocess
import sys
import time
import uuid

import pytest

from agent import agent_worker

task_pb2 = agent_worker.task_pb2
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
NATS_TEST_URL = os.environ.get("NATS_TEST_URL", "")
DATABASE_URL = os.environ.get("DATABASE_URL", "postgres://postgres:dev@localhost:5432/swarm")
ACK_WAIT = 2
SETTINGS = {
    "TASK_ACK_WAIT_S": str(ACK_WAIT),
    "TASK_CLAIM_STALE_S": str(ACK_WAIT),
    "TASK_HEARTBEAT_S": "0.4",
    "TASK_RETRY_LADDER_S": "0.2,0.2,0.2,0.2,0.2",
}


def _unavailable(reason):
    if os.environ.get("REQUIRE_NATS") == "1":
        pytest.fail(f"REQUIRE_NATS=1 but {reason}")
    pytest.skip(f"{reason}; runs in make verify-integration (scripts/r12_queue_scenarios.sh)")


@pytest.fixture
async def js_server():
    nats = pytest.importorskip("nats")
    if not NATS_TEST_URL:
        _unavailable("NATS_TEST_URL names no throwaway JetStream server")
    if not any(shutil.which(tool) for tool in ("nats", "podman", "docker")):
        # the bootstrap runs `nats`, or the pinned nats-box image through a runtime
        _unavailable("neither the nats CLI nor a container runtime is installed")
    try:
        nc = await nats.connect(NATS_TEST_URL, connect_timeout=2, max_reconnect_attempts=0)
    except Exception as err:  # noqa: BLE001
        _unavailable(f"no server at {NATS_TEST_URL}: {err}")
    js = nc.jetstream()
    for stream in ("SWARM_TASKS", "SWARM_DLQ", "SWARM_EVENTS"):
        try:
            await js.delete_stream(stream)
        except Exception:  # noqa: BLE001 - not there yet
            pass
    subprocess.run(
        ["bash", os.path.join(ROOT, "scripts", "bootstrap_jetstream.sh")],
        env=dict(os.environ, NATS_URL=NATS_TEST_URL, TASK_ACK_WAIT_S=str(ACK_WAIT), TIERS=""),
        check=True,
        capture_output=True,
    )
    yield js
    await nc.close()


class Workers:
    def __init__(self, schema, tmp_path):
        self.schema = schema
        self.tmp = tmp_path
        self.procs = {}

    def start(self, name, mode):
        log = open(self.tmp / f"{name}.log", "w")
        env = dict(os.environ, **SETTINGS, R12_WORKER_ID=name, R12_MODE=mode)
        env.update(R12_SCHEMA=self.schema, NATS_URL=NATS_TEST_URL, DATABASE_URL=DATABASE_URL)
        proc = subprocess.Popen(
            [sys.executable, "-u", os.path.join(ROOT, "tests", "r12_worker.py")],
            env=env,
            stdout=log,
            stderr=subprocess.STDOUT,
        )
        self.procs[name] = proc
        deadline = time.monotonic() + 20
        while "ready" not in self.log(name):
            assert proc.poll() is None, self.log(name)
            assert time.monotonic() < deadline, f"{name} did not start: {self.log(name)}"
            time.sleep(0.1)

    def log(self, name):
        return (self.tmp / f"{name}.log").read_text()

    def deliveries(self):
        return sum(self.log(n).count("delivered ") for n in self.procs)

    def stop(self):
        for proc in self.procs.values():
            if proc.poll() is None:
                proc.kill()
            proc.wait()


@pytest.fixture
async def workers(pg, js_server, tmp_path):
    schema = await pg.fetchval("SELECT current_schema()")
    w = Workers(schema, tmp_path)
    yield w
    w.stop()


async def inject(pg, js):
    tid = str(uuid.uuid4())
    task = task_pb2.Task(task_id=tid, role="backend", title="r12", branch=f"feature/{tid}")
    await pg.execute(
        "INSERT INTO tasks(task_id, role, status, title, branch, budget_tokens) "
        "VALUES($1, 'backend', 'pending', 'r12', $2, 1000)",
        uuid.UUID(tid),
        task.branch,
    )
    ack = await js.publish(
        "swarm.tasks.backend", task.SerializeToString(), headers={"Nats-Msg-Id": tid}
    )
    return task, ack.seq


async def wait_for(check, timeout):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = await check()
        if value:
            return value
        await asyncio.sleep(0.1)
    return await check()


async def status(pg, task):
    return await pg.fetchrow(
        "SELECT status, claimed_by, attempt FROM tasks WHERE task_id=$1", uuid.UUID(task.task_id)
    )


async def test_a_long_task_is_delivered_once(pg, js_server, workers):
    workers.start("w1", f"slow:{3 * ACK_WAIT}")
    workers.start("w2", f"slow:{3 * ACK_WAIT}")
    task, _ = await inject(pg, js_server)
    row = await wait_for(lambda: _done(pg, task), 3 * ACK_WAIT + 10)
    assert row and row["status"] == "done"
    assert workers.deliveries() == 1
    info = await js_server.consumer_info("SWARM_TASKS", "backend")
    assert info.num_redelivered == 0 and info.num_ack_pending == 0


async def test_a_killed_workers_task_is_taken_over(pg, js_server, workers):
    workers.start("holder", "slow:120")
    task, _ = await inject(pg, js_server)
    assert await wait_for(lambda: _claimed_by(pg, task, "holder"), 10)
    workers.start("rescuer", "slow:0.3")
    workers.procs["holder"].kill()
    killed = time.monotonic()
    row = await wait_for(lambda: _done(pg, task), 2 * ACK_WAIT + 3)
    took = time.monotonic() - killed
    assert row and row["status"] == "done" and row["claimed_by"] == "rescuer", workers.log(
        "rescuer"
    )
    assert took <= 2 * ACK_WAIT + 1, f"took {took:.1f}s"
    assert row["attempt"] == 1  # the takeover added an attempt


async def test_a_stalled_holder_that_lost_its_claim_leaves_no_outcome(pg, js_server, workers):
    # review R20: the holder is stopped (SIGSTOP) past the stale limit, the
    # other worker takes the task over and finishes it, the first is resumed
    import signal

    workers.start("holder", "slow:20")
    task, _ = await inject(pg, js_server)
    assert await wait_for(lambda: _claimed_by(pg, task, "holder"), 10)
    workers.start("rescuer", "slow:0.3")
    holder = workers.procs["holder"]
    os.kill(holder.pid, signal.SIGSTOP)
    try:
        row = await wait_for(lambda: _done(pg, task), 2 * ACK_WAIT + 4)
        assert row and row["claimed_by"] == "rescuer", workers.log("rescuer")
    finally:
        os.kill(holder.pid, signal.SIGCONT)
    assert await wait_for(lambda: _logged(workers, "holder", "outcome claim-lost"), 10), (
        workers.log("holder")
    )
    row = await status(pg, task)
    assert (row["status"], row["claimed_by"]) == ("done", "rescuer")  # done once, by the rescuer
    events = await pg.fetch("SELECT payload FROM outbox WHERE subject='swarm.events.agent'")
    outcomes = [agent_worker.event_pb2.AgentEvent.FromString(e["payload"]) for e in events]
    assert len([e for e in outcomes if e.task_id == task.task_id]) == 1  # the rescuer's only
    info = await js_server.consumer_info("SWARM_TASKS", "backend")
    assert info.num_ack_pending == 0 and info.num_pending == 0
    assert (await js_server.stream_info("SWARM_TASKS")).state.messages == 0  # acked once


async def _logged(workers, name, text):
    return text in workers.log(name)


async def test_a_transient_failure_is_retried(pg, js_server, workers, tmp_path):
    markers = tmp_path / "markers"
    markers.mkdir()
    workers.start("w1", f"fail-once:{markers}")
    workers.start("w2", f"fail-once:{markers}")
    task, _ = await inject(pg, js_server)
    row = await wait_for(lambda: _done(pg, task), 10)
    assert row and row["status"] == "done" and row["attempt"] == 1
    assert workers.deliveries() == 2


async def test_five_transient_failures_reach_the_dlq(pg, js_server, workers):
    workers.start("w1", "fail-always")
    workers.start("w2", "fail-always")
    task, seq = await inject(pg, js_server)

    async def advisory():
        info = await js_server.stream_info("SWARM_DLQ")
        if info.state.messages < 1:
            return None
        return await js_server.get_msg("SWARM_DLQ", info.state.first_seq)

    msg = await wait_for(advisory, 15)
    assert msg is not None, "no MAX_DELIVERIES advisory in SWARM_DLQ"
    body = json.loads(msg.data)
    assert (body["stream_seq"], body["deliveries"]) == (seq, 5)
    assert workers.deliveries() == 5
    assert (await status(pg, task))["status"] == "pending"  # dlq_triage marks it failed


async def _done(pg, task):
    row = await status(pg, task)
    return row if row and row["status"] == "done" else None


async def _claimed_by(pg, task, name):
    row = await status(pg, task)
    return row and row["status"] == "claimed" and row["claimed_by"] == name
