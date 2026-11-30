"""Review R12 — a task being worked on keeps its message; a task whose worker
died is taken over.

The workers run against a real Postgres (the `pg` fixture's schema, through
a real asyncpg pool so the heartbeat and the work can use the database at
the same time) with a JetStream message double that records every
acknowledgement. The real-server scenarios are in tests/test_r12_nats.py.
"""

import asyncio
import contextlib
import importlib.util
import os
import subprocess
import sys
import time
import types
import uuid

import pytest

from agent import agent_worker, budget, delivery, escalation, escalation_worker
from agent.budget import BudgetExceeded
from agent.sandbox import PoisonError, RunResult

task_pb2 = agent_worker.task_pb2
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
DATABASE_URL = os.environ.get("DATABASE_URL", "postgres://postgres:dev@localhost:5432/swarm")


class Message:
    """A JetStream message as nats-py hands it to a consumer: the ack verbs,
    and `metadata` with the stream sequence and the delivery count.
    `calls` holds the ack / nak / term (with the nak's delay); `beats` the
    times of the in-progress acknowledgements."""

    def __init__(self, task, seq=7, delivered=1):
        self.data = task.SerializeToString()
        self.metadata = types.SimpleNamespace(
            sequence=types.SimpleNamespace(stream=seq), num_delivered=delivered
        )
        self.calls = []
        self.beats = []
        self.acked_at = None

    async def ack(self):
        self.acked_at = time.monotonic()
        self.calls.append(("ack", None))

    async def nak(self, delay=None):
        self.calls.append(("nak", delay))

    async def term(self):
        self.calls.append(("term", None))

    async def in_progress(self):
        self.beats.append(time.monotonic())

    def verbs(self):
        return [verb for verb, _ in self.calls]


@pytest.fixture
async def pool(pg):
    asyncpg = pytest.importorskip("asyncpg")
    schema = await pg.fetchval("SELECT current_schema()")
    p = await asyncpg.create_pool(
        DATABASE_URL, min_size=1, max_size=4, server_settings={"search_path": f"{schema}, public"}
    )
    yield p
    await p.close()


def new_task(**kw):
    tid = str(uuid.uuid4())
    return task_pb2.Task(
        task_id=tid, role="backend", title="add slugify", branch=f"feature/{tid}", **kw
    )


async def insert(pool, task, status="pending", claimed_by=None, heartbeat_age=None, claim_seq=None,
                 updated_age=0):  # fmt: skip
    await pool.execute(
        "INSERT INTO tasks(task_id, role, status, claimed_by, title, branch, budget_tokens, "
        "heartbeat_at, claim_seq, updated_at) VALUES($1, 'backend', $2, $3, $4, $5, 1000, "
        "CASE WHEN $6::float8 IS NULL THEN NULL ELSE now() - make_interval(secs => $6) END, "
        "$7, now() - make_interval(secs => $8))",
        uuid.UUID(task.task_id),
        status,
        claimed_by,
        task.title,
        task.branch,
        heartbeat_age,
        claim_seq,
        float(updated_age),
    )


async def row(pool, task):
    return await pool.fetchrow("SELECT * FROM tasks WHERE task_id=$1", uuid.UUID(task.task_id))


@pytest.fixture
def worker(monkeypatch):
    """agent_worker with its infrastructure stubbed; the sandbox step is scripted."""
    state = types.SimpleNamespace(traces=[], step=None, lease=lambda name: "leased", locks=[])

    @contextlib.asynccontextmanager
    async def lock(key, ttl):
        state.locks.append((key, ttl))
        yield None

    class Breaker:
        def __init__(self, *a):
            pass

        async def check(self, now):
            return None

    class Budget:
        def __init__(self, **kw):
            pass

        async def spent(self):
            return 0

    async def sandbox_run(task, secret, budget, **kw):
        if state.step is not None:
            return await state.step(task)
        return RunResult(branch=task.branch)

    monkeypatch.setattr(agent_worker, "valkey_lock", lock)
    monkeypatch.setattr(agent_worker, "CircuitBreaker", Breaker)
    monkeypatch.setattr(agent_worker, "ValkeyBudget", Budget)
    monkeypatch.setattr(agent_worker, "lease_secret", lambda name: state.lease(name))
    monkeypatch.setattr(agent_worker, "run_sandboxed_aider", sandbox_run)
    monkeypatch.setattr(
        agent_worker, "emit_trace", lambda kind, *a, **k: state.traces.append((kind, k))
    )
    monkeypatch.setattr(delivery, "TASK_HEARTBEAT_S", 0.05)
    return state


# --- the heartbeat -----------------------------------------------------------


async def test_a_slow_step_is_beaten_for_and_nothing_after_the_outcome(pool, worker):
    task = new_task()
    await insert(pool, task)
    seen = {}

    async def slow(task):
        claimed = await row(pool, task)
        await asyncio.sleep(0.4)
        seen["claimed_at"], seen["during"] = claimed["heartbeat_at"], (await row(pool, task))
        return RunResult(branch=task.branch)

    worker.step = slow
    m = Message(task)
    assert await agent_worker.process(pool, m) == "done"
    assert m.verbs() == ["ack"]
    beats = list(m.beats)
    assert len(beats) >= 4 and all(at < m.acked_at for at in beats)  # one at the claim, then 0.05 s
    assert seen["during"]["heartbeat_at"] > seen["claimed_at"]  # the row was beaten too
    await asyncio.sleep(0.25)
    assert len(m.beats) == len(beats)  # none after the outcome
    assert (await row(pool, task))["status"] == "done"


async def test_blocking_calls_do_not_hold_the_loop(pool, worker):
    # the OpenBao lease and the trace sinks are blocking HTTP; they run off the
    # event loop, so the heartbeat goes on while they wait
    task = new_task()
    await insert(pool, task)

    def slow_lease(name):
        time.sleep(0.3)
        return "leased"

    worker.lease = slow_lease
    m = Message(task)
    assert await agent_worker.process(pool, m) == "done"
    assert len(m.beats) >= 4


async def test_the_lock_lives_as_long_as_the_claim(pool, worker, monkeypatch):
    monkeypatch.setattr(delivery, "TASK_CLAIM_STALE_S", 90.0)
    task = new_task(deadline_unix=int(time.time()) + 86400)
    await insert(pool, task)
    await agent_worker.process(pool, Message(task))
    assert worker.locks == [(f"task:{task.task_id}", 90.0)]  # not the task's deadline


async def test_a_heartbeat_does_not_touch_a_claim_it_lost(pool):
    task = new_task()
    await insert(pool, task, status="claimed", claimed_by="someone-else", heartbeat_age=50)
    before = (await row(pool, task))["heartbeat_at"]
    m = Message(task)
    beat = delivery.Heartbeat(pool, m, task.task_id, "me")
    await beat.beat()
    # R20: a lost claim also leaves the message alone — no +WPI (was: one sent)
    assert (await row(pool, task))["heartbeat_at"] == before and len(m.beats) == 0
    assert beat.lost_to == "someone-else"


# --- the claim ---------------------------------------------------------------


@pytest.mark.parametrize(
    "heartbeat_age, updated_age, taken",
    [
        (200, 0, True),  # stale heartbeat
        (5, 0, False),  # fresh heartbeat
        (None, 200, True),  # no heartbeat (claimed before R12), updated_at old
        (None, 5, False),  # no heartbeat, updated_at recent
    ],
)
async def test_a_stale_claim_is_taken_over_and_a_fresh_one_is_not(
    pool, worker, heartbeat_age, updated_age, taken
):
    task = new_task()
    await insert(pool, task, status="claimed", claimed_by="backend-dead",
                 heartbeat_age=heartbeat_age, updated_age=updated_age, claim_seq=3)  # fmt: skip
    m = Message(task, seq=9, delivered=2)
    outcome = await agent_worker.process(pool, m)
    r = await row(pool, task)
    if taken:
        assert outcome == "done" and r["status"] == "done" and r["attempt"] == 1
        assert r["claimed_by"] == agent_worker.WORKER_ID and r["claim_seq"] == 9
        assert ("takeover", {"detail": "took over from backend-dead"}) in worker.traces
    else:
        assert outcome == "ack:duplicate-message" and m.verbs() == ["ack"]  # seq 9 != 3
        assert r["claimed_by"] == "backend-dead" and r["attempt"] == 0


async def test_two_claims_at_once_have_one_winner(pool):
    task = new_task()
    await insert(pool, task, status="claimed", claimed_by="backend-dead", heartbeat_age=200)
    results = await asyncio.gather(
        *(delivery.claim(pool, task.task_id, f"w{i}", 5) for i in range(4))
    )
    assert sum(c.won for c in results) == 1
    assert (await row(pool, task))["attempt"] == 1


async def test_the_claim_stores_the_stream_sequence(pool):
    task = new_task()
    await insert(pool, task)
    assert (await delivery.claim(pool, task.task_id, "w", 41)).won
    r = await row(pool, task)
    assert (r["status"], r["claimed_by"], r["claim_seq"], r["attempt"]) == ("claimed", "w", 41, 0)
    assert r["heartbeat_at"] is not None


# --- a lost claim never deletes a live task's message -----------------------


@pytest.mark.parametrize(
    "status, heartbeat_age, claim_seq, expected",
    [
        ("done", None, 7, ("ack", None)),
        ("failed", None, 7, ("ack", None)),
        ("escalated", None, 7, ("ack", None)),
        ("claimed", 5, 3, ("ack", None)),  # a duplicate message: the holder's own is intact
        ("claimed", 5, 7, ("nak", 90.0)),  # the holder's own message: it is alive
        ("claimed", 5, None, ("nak", 90.0)),  # claimed before R12: never deleted
    ],
)
async def test_each_lost_claim_gets_its_ack_or_nak(
    pool, worker, monkeypatch, status, heartbeat_age, claim_seq, expected
):
    monkeypatch.setattr(delivery, "TASK_ACK_WAIT_S", 90.0)
    task = new_task()
    await insert(pool, task, status=status, claimed_by="backend-holder",
                 heartbeat_age=heartbeat_age, claim_seq=claim_seq)  # fmt: skip
    m = Message(task, seq=7)
    await agent_worker.process(pool, m)
    assert m.calls == [expected]
    assert (await row(pool, task))["status"] == status  # untouched


async def test_the_lane_acks_a_task_replayed_to_its_role(pool):
    task = new_task()
    await insert(pool, task, status="pending")  # replayed to its role after a failure
    m = Message(task)
    assert await escalation_worker.process(pool, m) is None
    assert m.calls == [("ack", None)] and (await row(pool, task))["status"] == "pending"


# --- the retry ladder --------------------------------------------------------


@pytest.mark.parametrize(
    "delivered, delay", [(1, 1), (2, 5), (3, 60), (4, 300), (5, 600), (9, 600)]
)
async def test_a_transient_failure_naks_on_the_ladder(pool, worker, monkeypatch, delivered, delay):
    monkeypatch.setattr(delivery, "TASK_RETRY_LADDER_S", [1.0, 5.0, 60.0, 300.0, 600.0])
    task = new_task()
    await insert(pool, task)

    async def over_budget(task):
        raise BudgetExceeded("spent 2 > budget 1 tokens")

    worker.step = over_budget
    m = Message(task, delivered=delivered)
    assert await agent_worker.process(pool, m) == "retry"
    assert m.calls == [("nak", delay)]
    r = await row(pool, task)
    assert (r["status"], r["attempt"], r["claimed_by"]) == ("pending", 1, None)


def test_the_ladder_default_is_the_t51_ladder():
    env = {k: v for k, v in os.environ.items() if not k.startswith("TASK_")}
    out = subprocess.run(
        [sys.executable, "-c", "from agent import delivery as d; print(d.TASK_RETRY_LADDER_S, "
         "d.TASK_HEARTBEAT_S, d.TASK_ACK_WAIT_S, d.TASK_CLAIM_STALE_S)"],
        cwd=ROOT, env=env, capture_output=True, text=True, check=True,
    ).stdout  # fmt: skip
    assert out.split() == ["[1.0,", "5.0,", "60.0,", "300.0,", "600.0]", "20.0", "90.0", "90.0"]


# --- no exception ends a worker ----------------------------------------------


async def test_an_unexpected_exception_is_a_transient_failure(pool, worker):
    task = new_task()
    await insert(pool, task)

    async def broken(task):
        raise ValueError("an engine bug")

    worker.step = broken
    m = Message(task, delivered=2)
    assert await agent_worker.consume(pool, m) == "retry"
    assert m.calls == [("nak", delivery.retry_delay(2))]
    r = await row(pool, task)
    assert (r["status"], r["attempt"]) == ("pending", 1)
    assert ("retry", {"detail": "ValueError: an engine bug"}) in worker.traces
    # ...and the loop goes on: the next message is handled
    worker.step = None
    again = Message(task, seq=8, delivered=3)
    assert await agent_worker.consume(pool, again) == "done"


async def test_a_failed_lease_is_a_transient_failure(pool, worker):
    task = new_task()
    await insert(pool, task)

    def no_openbao(name):
        raise ConnectionError("openbao unreachable")

    worker.lease = no_openbao
    m = Message(task)
    assert await agent_worker.consume(pool, m) == "retry"
    assert (await row(pool, task))["status"] == "pending"


async def test_a_database_error_at_the_claim_naks_and_does_not_raise(worker):
    class Down:
        async def fetchrow(self, *a):
            raise OSError("connection refused")

    m = Message(new_task(), delivered=3)
    assert await agent_worker.consume(Down(), m) == "retry"
    assert m.calls == [("nak", delivery.retry_delay(3))]


async def test_a_poisoned_task_is_still_terminated(pool, worker):
    task = new_task()
    await insert(pool, task)

    async def red(task):
        raise PoisonError("red after 2 repair cycle(s); not pushing.")

    worker.step = red
    m = Message(task)
    assert await agent_worker.process(pool, m) == "failed"
    assert m.verbs() == ["term"] and (await row(pool, task))["status"] == "failed"


async def test_the_lane_retries_its_own_trouble_and_gives_the_task_back(pool, monkeypatch):
    monkeypatch.setattr(escalation_worker, "emit_trace", lambda *a, **k: None)
    task = new_task()
    await insert(pool, task, status="escalated")
    await pool.execute("UPDATE tasks SET escalated_at=now()")

    async def handle(*a):
        raise OSError("database went away while recording")

    monkeypatch.setattr(escalation_worker, "handle", handle)
    m = Message(task, delivered=2)
    assert await escalation_worker.consume(pool, m) is None
    assert m.calls == [("nak", delivery.retry_delay(2))]
    r = await row(pool, task)
    assert (r["status"], r["claimed_by"], r["attempt"]) == ("escalated", None, 1)


async def test_the_lane_takes_over_a_stale_lane_claim(pool):
    task = new_task()
    await insert(pool, task, status="claimed", claimed_by="escalation-dead", heartbeat_age=200)
    assert not (
        await escalation.claim_task(pool, task.task_id, "escalation-1")
    ).won  # not escalated
    await pool.execute("UPDATE tasks SET escalated_at=now()")
    took = await escalation.claim_task(pool, task.task_id, "escalation-1", 12)
    assert took.won and took.previous_owner == "escalation-dead"


# --- the lock expires with the claim -----------------------------------------


class FakeValkey:
    """SET NX PX, GET, and the two owner scripts of agent.budget, on a clock."""

    def __init__(self):
        self.now = 0.0
        self.data = {}

    def _live(self, key):
        value = self.data.get(key)
        if value and value[1] > self.now:
            return value[0]
        self.data.pop(key, None)
        return None

    async def set(self, key, value, nx=False, px=None):
        if nx and self._live(key) is not None:
            return None
        self.data[key] = (value, self.now + px / 1000)
        return True

    async def eval(self, script, numkeys, key, token, *args):
        if self._live(key) != token:
            return 0
        if "pexpire" in script:
            self.data[key] = (token, self.now + int(args[0]) / 1000)
        else:
            del self.data[key]
        return 1


async def test_a_dead_owners_lock_no_longer_blocks_the_takeover(monkeypatch):
    fake = FakeValkey()
    monkeypatch.setattr(budget, "client", lambda: fake)
    held = budget.valkey_lock("task:t1", ttl=90)
    await held.__aenter__()  # the owner takes it ... and dies: no release, no heartbeat
    with pytest.raises(TimeoutError, match="already held"):
        async with budget.valkey_lock("task:t1", ttl=90):
            pass
    fake.now = 91.0  # the claim is stale by now, and so is the lock
    async with budget.valkey_lock("task:t1", ttl=90) as lock:
        assert lock.key == "lock:task:t1"


async def test_the_heartbeat_extends_the_lock_only_for_its_owner(monkeypatch):
    fake = FakeValkey()
    monkeypatch.setattr(budget, "client", lambda: fake)
    async with budget.valkey_lock("task:t2", ttl=90) as lock:
        fake.now = 80.0
        assert await lock.extend()  # 80 s in: extended to 170 s
        fake.now = 160.0
        assert fake._live("lock:task:t2") == lock.token
        stranger = budget.ValkeyLock("lock:task:t2", "not-the-token", 90)
        assert not await stranger.extend()


# --- the consumers' settings -------------------------------------------------


def test_bootstrap_sets_an_ack_wait_and_no_backoff():
    with open(os.path.join(ROOT, "scripts", "bootstrap_jetstream.sh")) as f:
        script = f.read()
    cfg = script[script.index("write_consumer_cfg() {") : script.index("add_consumer() {")]
    assert '"ack_wait": $ACK_WAIT_NS' in cfg and '"max_deliver": 5' in cfg
    assert "backoff" not in cfg.lower()
    assert 'ACK_WAIT_NS="$(( ${TASK_ACK_WAIT_S:-90} * 1000000000 ))"' in script
    # an existing consumer is brought to the same settings in place
    assert 'consumer edit SWARM_TASKS "$1" --config "$CFG_DIR/$1.json" --force' in script
    assert "natsio/nats-box:latest" not in script and "natsio/nats-box:0.20.2" in script


def test_migration_012_is_mirrored_in_the_schema():
    with open(os.path.join(ROOT, "db", "migrations", "012_task_heartbeat.sql")) as f:
        migration = f.read()
    with open(os.path.join(ROOT, "db", "schema.sql")) as f:
        schema = f.read()
    for column, kind in (("heartbeat_at", "timestamptz"), ("claim_seq", "bigint")):
        assert f"ADD COLUMN IF NOT EXISTS {column} {kind}" in migration
        assert f"  {column} " in schema


async def test_migration_012_is_idempotent_on_real_postgres(pg):
    await pg.execute("ALTER TABLE tasks DROP COLUMN heartbeat_at, DROP COLUMN claim_seq")
    with open(os.path.join(ROOT, "db", "migrations", "012_task_heartbeat.sql")) as f:
        sql = f.read()
    await pg.execute(sql)
    await pg.execute(sql)
    cols = await pg.fetch(
        "SELECT column_name FROM information_schema.columns "
        "WHERE table_schema = current_schema() AND table_name = 'tasks' "
        "AND column_name IN ('heartbeat_at', 'claim_seq')"
    )
    assert sorted(c["column_name"] for c in cols) == ["claim_seq", "heartbeat_at"]


async def test_a_max_deliveries_advisory_leaves_a_done_task_done(pool):
    spec = importlib.util.spec_from_file_location(
        "dlq_triage_r12", os.path.join(ROOT, "scripts", "dlq_triage.py")
    )
    dlq = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(dlq)
    done, stuck = new_task(), new_task()
    await insert(pool, done, status="done")
    await insert(pool, stuck, status="pending")
    assert await dlq.record_max_deliveries(pool, done.task_id) is False
    assert await dlq.record_max_deliveries(pool, stuck.task_id) is True
    assert (await row(pool, done))["status"] == "done"
    assert (await row(pool, stuck))["status"] == "failed"


# --- review of R12–R16: beats from the claim to the recorded outcome ----------


async def test_beats_start_at_the_claim_before_the_traces(pool, worker, monkeypatch):
    task = new_task()
    await insert(pool, task)
    seen = {}

    def slow_trace(kind, *a, **k):  # each sink is blocking HTTP, 5 s timeouts
        if kind == "claimed":
            time.sleep(0.3)

    monkeypatch.setattr(agent_worker, "emit_trace", slow_trace)

    async def step(task):
        seen["beats_before_work"] = len(m.beats)
        return RunResult(branch=task.branch)

    worker.step = step
    m = Message(task)
    assert await agent_worker.process(pool, m) == "done"
    assert seen["beats_before_work"] >= 4  # beaten while the claim trace waited


async def test_beats_go_on_until_the_failure_is_recorded(pool, worker, monkeypatch):
    task = new_task()
    await insert(pool, task)

    async def red(task):
        raise PoisonError("red after 2 repair cycle(s); not pushing.")

    real_emit = agent_worker.emit
    during = {}

    async def slow_emit(*a, **k):
        before = len(m.beats)
        await asyncio.sleep(0.3)
        during["beats"] = len(m.beats) - before
        await real_emit(*a, **k)

    monkeypatch.setattr(agent_worker, "emit", slow_emit)
    worker.step = red
    m = Message(task)
    assert await agent_worker.process(pool, m) == "failed" and m.verbs() == ["term"]
    assert during["beats"] >= 3  # still beating while the outcome was written
    settled = len(m.beats)
    await asyncio.sleep(0.2)
    assert len(m.beats) == settled  # and none after it
