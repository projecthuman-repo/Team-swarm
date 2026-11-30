# ruff: noqa: F811 - fixtures are imported, then requested by name
"""Review R20 — a worker that lost its claim touches nothing.

Real Postgres. A claim is "taken over" by setting the row to another
worker, as delivery.claim does for a stale one. The worker that lost it
must cancel its step (and the step's processes), write no outcome and no
event, and send no ack, nak or term — in all three consumers.
"""

import asyncio
import contextlib
import os
import sys
import time
import types
import uuid

import pytest

from agent import (
    agent_worker,
    delivery,
    escalation,
    escalation_worker,
    planner,
    review_gate,
    sandbox,
    sealed_gate,
)
from agent import orchestrator_langgraph as graph_mod
from agent.budget import BudgetExceeded, SnowballError
from agent.sandbox import EscalationHandoff, PoisonError, RunResult
from tests.test_r12_delivery import Message, insert, pool, row  # noqa: F401
from tests.test_r15_sealed_gate import runtime  # noqa: F401

OTHER = "backend-other"


def new_task(title="add slugify", **kw):
    tid = str(uuid.uuid4())
    return agent_worker.task_pb2.Task(
        task_id=tid, role="backend", title=title, branch=f"feature/{tid}", **kw
    )


async def events(pool, task):
    rows = await pool.fetch("SELECT payload FROM outbox WHERE subject='swarm.events.agent'")
    parsed = [agent_worker.event_pb2.AgentEvent.FromString(r["payload"]) for r in rows]
    return [e for e in parsed if e.task_id == task.task_id]


async def take_over(pool, task, by=OTHER):
    await pool.execute(
        "UPDATE tasks SET claimed_by=$2, heartbeat_at=now(), attempt=attempt+1 WHERE task_id=$1",
        uuid.UUID(task.task_id),
        by,
    )


def alive(pid: int) -> bool:
    for _ in range(40):
        try:
            with open(f"/proc/{pid}/stat") as f:
                if f.read().split(") ", 1)[1].startswith("Z"):
                    return False
        except FileNotFoundError:
            return False
        time.sleep(0.05)
    return True


@pytest.fixture
def worker(monkeypatch):
    state = types.SimpleNamespace(traces=[], step=None)

    @contextlib.asynccontextmanager
    async def lock(key, ttl):
        yield None

    class Breaker:
        def __init__(self, *a):
            pass

        async def check(self, now):
            if isinstance(state.step, SnowballError):
                raise state.step

    class Budget:
        def __init__(self, **kw):
            pass

        async def spent(self):
            return 0

    async def sandbox_run(task, secret, budget, **kw):
        return await state.step(task, kw)

    monkeypatch.setattr(agent_worker, "valkey_lock", lock)
    monkeypatch.setattr(agent_worker, "CircuitBreaker", Breaker)
    monkeypatch.setattr(agent_worker, "ValkeyBudget", Budget)
    monkeypatch.setattr(agent_worker, "lease_secret", lambda name: "leased")
    monkeypatch.setattr(agent_worker, "run_sandboxed_aider", sandbox_run)
    monkeypatch.setattr(
        agent_worker, "emit_trace", lambda kind, *a, **k: state.traces.append((kind, k))
    )
    monkeypatch.setattr(delivery, "TASK_HEARTBEAT_S", 0.05)
    monkeypatch.setattr(graph_mod, "HIL", False)
    return state


def assert_untouched_by_loser(m, traces):
    assert m.calls == []  # no ack, nak or term
    assert ("claim-lost", {"detail": f"claim lost to {OTHER}"}) in traces


# --- a beat finds the claim gone: the step is cancelled, its process killed -----


async def test_taken_over_mid_task_cancels_the_step_and_kills_its_process(pool, worker, tmp_path):
    task = new_task()
    await insert(pool, task)
    pidfile = tmp_path / "pid"
    pushed = []

    async def step(task, kw):
        cmd = ["sh", "-c", f"echo $$ > {pidfile}; exec sleep 60"]
        runner = asyncio.create_task(sandbox._run(cmd, str(tmp_path), dict(os.environ), 120))
        while not pidfile.exists() or not pidfile.read_text().strip():
            await asyncio.sleep(0.02)
        await take_over(pool, task)  # another worker, while this one works
        await runner
        pushed.append("push")  # never reached
        return RunResult(branch=task.branch)

    worker.step = step
    m = Message(task)
    started = time.monotonic()
    assert await agent_worker.process(pool, m) == "claim-lost"
    assert time.monotonic() - started < 10  # cancelled, not the 60 s command
    assert not alive(int(pidfile.read_text())) and pushed == []
    r = await row(pool, task)
    assert (r["status"], r["claimed_by"]) == ("claimed", OTHER)  # the new holder's state
    assert await events(pool, task) == []
    assert_untouched_by_loser(m, worker.traces)
    beats = len(m.beats)
    await asyncio.sleep(0.2)
    assert len(m.beats) == beats  # no +WPI for a message it no longer holds


# --- the guarded statement decides, for every outcome --------------------------


@pytest.mark.parametrize("outcome", ["done", "poison", "snowball", "hand-off", "retry"])
async def test_the_outcome_statement_refuses_a_worker_that_lost_the_claim(
    pool, worker, monkeypatch, outcome
):
    monkeypatch.setattr(delivery, "TASK_HEARTBEAT_S", 60)  # no beat: the statement decides
    if outcome == "hand-off":
        monkeypatch.setenv("ROUTE_API_FALLBACK", "1")
    task = new_task(title="[swarm-hard] add slugify" if outcome == "hand-off" else "add slugify")
    await insert(pool, task)

    async def step(task, kw):
        await take_over(pool, task)
        if outcome == "done":
            return RunResult(branch=task.branch)
        if outcome == "poison":
            raise PoisonError("red after 2 repair cycle(s); not pushing.")
        if outcome == "hand-off":
            raise EscalationHandoff("red after 2 repair cycle(s); not pushing.", "diff", "out")
        raise BudgetExceeded("spent 2 > budget 1 tokens")

    if outcome == "snowball":

        async def step(task, kw):  # noqa: F811 - the breaker trips after the takeover
            raise AssertionError("not reached")

        real_check = None

        class Breaker:
            def __init__(self, *a):
                pass

            async def check(self, now):
                await take_over(pool, task)
                raise SnowballError("9 cumulative attempts > cap 8")

        monkeypatch.setattr(agent_worker, "CircuitBreaker", Breaker)
        assert real_check is None
    worker.step = step
    m = Message(task)
    assert await agent_worker.process(pool, m) == "claim-lost"
    r = await row(pool, task)
    assert (r["status"], r["claimed_by"], r["escalated_at"]) == ("claimed", OTHER, None)
    assert r["failure_reason"] is None and await events(pool, task) == []
    assert await pool.fetchval("SELECT count(*) FROM escalations") == 0
    assert_untouched_by_loser(m, worker.traces)


async def test_the_holders_own_outcomes_are_unchanged(pool, worker):
    for raised, expected, verbs in (
        (None, "done", ["ack"]),
        (PoisonError("red"), "failed", ["term"]),
        (BudgetExceeded("over"), "retry", ["nak"]),
    ):
        task = new_task()
        await insert(pool, task)

        async def step(task, kw, raised=raised):
            if raised:
                raise raised
            return RunResult(branch=task.branch)

        worker.step = step
        m = Message(task)
        assert await agent_worker.process(pool, m) == expected
        assert [v for v, _ in m.calls] == verbs


# --- the escalation lane -------------------------------------------------------


async def staged(pool):
    task = new_task(title="[swarm-hard] add slugify")
    await insert(pool, task, status="claimed", claimed_by="backend-x")
    await pool.execute("UPDATE tasks SET labels='{swarm-hard}' WHERE task_id=$1",
                       uuid.UUID(task.task_id))  # fmt: skip
    assert await escalation.hand_off(pool, task, "red", "diff", "out", "backend")
    return task


async def test_a_lane_that_lost_its_claim_mid_escalation_records_nothing(pool, monkeypatch):
    traces = []
    monkeypatch.setattr(
        escalation_worker, "emit_trace", lambda kind, *a, **k: traces.append((kind, k))
    )
    monkeypatch.setattr(delivery, "TASK_HEARTBEAT_S", 0.05)
    task = await staged(pool)

    async def slow_escalate(spec, diff, out):
        await take_over(pool, task, by="escalation-other")
        await asyncio.sleep(30)  # cancelled by the next beat
        return "never"

    m = Message(task)
    assert await escalation_worker.process(pool, m, slow_escalate, lambda n: "t") is None
    r = await row(pool, task)
    assert (r["status"], r["claimed_by"]) == ("claimed", "escalation-other")
    assert await pool.fetchval("SELECT outcome FROM escalations") is None
    assert [e.kind for e in await events(pool, task)] == [
        agent_worker.event_pb2.AgentEvent.PROGRESS
    ]
    assert m.calls == [] and traces[-1] == (
        "claim-lost",
        {"detail": "claim lost to escalation-other"},
    )


async def test_a_lane_failure_is_not_recorded_over_the_new_holder(pool, monkeypatch):
    monkeypatch.setattr(escalation_worker, "emit_trace", lambda *a, **k: None)
    monkeypatch.setattr(delivery, "TASK_HEARTBEAT_S", 60)
    task = await staged(pool)
    from agent.escalation_claude import EscalationUnavailable

    async def taken_then_unavailable(spec, diff, out):
        await take_over(pool, task, by="escalation-other")
        raise EscalationUnavailable("SDK not installed")

    m = Message(task)
    assert await escalation_worker.process(pool, m, taken_then_unavailable, lambda n: "t") is None
    r = await row(pool, task)
    assert (r["status"], r["failure_reason"]) == ("claimed", None)
    assert await pool.fetchval("SELECT outcome FROM escalations") is None
    assert m.calls == []


# --- make graph ----------------------------------------------------------------


async def test_the_graph_work_node_lost_mid_step(pool, worker, tmp_path):
    task = new_task()
    await insert(pool, task)

    async def step(task, kw):
        await take_over(pool, task)
        await asyncio.sleep(30)

    worker.step = step
    m = Message(task)
    assert await graph_mod.consume(pool, graph_mod.build_graph(pool), m) == "claim-lost"
    assert (await row(pool, task))["claimed_by"] == OTHER and await events(pool, task) == []
    assert_untouched_by_loser(m, worker.traces)


async def test_the_graph_coordinator_lost_while_waiting_for_subtasks(pool, worker, monkeypatch):
    task = new_task(title="[swarm-hard] add a login page")
    await insert(pool, task)
    monkeypatch.setattr(planner, "plan_subtasks", lambda t: [{"role": "backend", "title": "p"}])
    monkeypatch.setattr(graph_mod, "SUBTASK_POLL_S", 0.02)
    polls = []

    async def states(pool_, ids):
        polls.append(1)
        if len(polls) == 2:
            await take_over(pool, task)
        return {i: "pending" for i in ids}  # never finishes on its own

    monkeypatch.setattr(planner, "subtask_states", states)
    m = Message(task)
    outcome = await asyncio.wait_for(graph_mod.consume(pool, graph_mod.build_graph(pool), m), 10)
    assert outcome == "claim-lost"
    r = await row(pool, task)
    assert (r["status"], r["claimed_by"]) == ("claimed", OTHER)
    assert await events(pool, task) == []
    assert_untouched_by_loser(m, worker.traces)


# --- the sealed gate's container goes with a cancelled step -----------------------


async def test_a_cancelled_sealed_gate_removes_its_container(runtime, monkeypatch, tmp_path):
    monkeypatch.setenv("FAKE_RT_HANG", "1")
    gate = asyncio.create_task(sealed_gate.run_gate(sandbox._run, str(tmp_path), "HEAD", "", {}))
    while not [c for c in runtime.calls() if c[:1] == ["run"]]:
        await asyncio.sleep(0.05)
    gate.cancel()
    with pytest.raises(asyncio.CancelledError):
        await gate
    (run,) = [c for c in runtime.calls() if c[:1] == ["run"]]
    assert ["rm", "-f", run[run.index("--name") + 1]] in runtime.calls()


def test_no_review_flag_leaks_between_tests():
    assert not review_gate.RUBRIC_ENABLED and sys.modules["agent.delivery"] is delivery
