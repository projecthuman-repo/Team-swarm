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
import subprocess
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


# --- R22: what the second reader of R20 confirmed ---------------------------------


async def test_a_loss_found_before_the_step_starts_cancels_it(pool, worker, monkeypatch, tmp_path):
    """The claim is lost while the claim's traces run (a stall): the beat
    that finds it comes before the step's cancel is wired. The step still
    never runs to its push."""
    task = new_task()
    await insert(pool, task)
    real_trace = agent_worker.trace
    pushed = []

    async def slow_trace(kind, *a, **k):
        await real_trace(kind, *a, **k)
        if kind == "claimed":
            await take_over(pool, task)
            await asyncio.sleep(0.4)  # beats pass meanwhile and find the loss

    async def step(task, kw):
        await sandbox._run(["sleep", "2"], str(tmp_path), dict(os.environ), 60)
        pushed.append("push")
        return RunResult(branch=task.branch)

    monkeypatch.setattr(agent_worker, "trace", slow_trace)
    worker.step = step
    m = Message(task)
    started = time.monotonic()
    assert await asyncio.wait_for(agent_worker.process(pool, m), 20) == "claim-lost"
    assert pushed == [] and time.monotonic() - started < 1.8
    assert m.calls == [] and (await row(pool, task))["claimed_by"] == OTHER


async def test_the_lane_cancels_a_step_whose_claim_was_lost_before_it_started(pool, monkeypatch):
    monkeypatch.setattr(delivery, "TASK_HEARTBEAT_S", 0.05)
    task = await staged(pool)
    ran = []

    async def slow_trace(kind, *a, **k):
        if kind == "claimed":
            await take_over(pool, task, by="escalation-other")
            await asyncio.sleep(0.4)

    async def slow_escalate(spec, diff, out):
        await asyncio.sleep(1.5)
        ran.append("escalated")
        return "no patch"

    monkeypatch.setattr(escalation_worker, "trace", slow_trace)
    m = Message(task)
    assert (
        await asyncio.wait_for(escalation_worker.process(pool, m, slow_escalate, lambda n: "t"), 20)
        is None
    )
    assert ran == [] and m.calls == []
    assert await pool.fetchval("SELECT outcome FROM escalations") is None


async def test_the_graph_cancels_work_resumed_after_an_approval_that_outlived_the_claim(
    pool, worker, monkeypatch
):
    monkeypatch.setattr(graph_mod, "HIL", True)
    task = new_task()
    await insert(pool, task)
    ran = []

    async def approve(task_id):
        await take_over(pool, task)
        await asyncio.sleep(0.4)  # the operator is slow; beats find the loss

    async def step(task, kw):
        ran.append("work")
        return RunResult(branch=task.branch)

    monkeypatch.setattr(graph_mod, "approve", approve)
    worker.step = step
    m = Message(task)
    assert (
        await asyncio.wait_for(graph_mod.consume(pool, graph_mod.build_graph(pool), m), 20)
        == "claim-lost"
    )
    assert ran == [] and m.calls == [] and await events(pool, task) == []


async def test_the_lanes_retry_path_leaves_a_lost_claim_alone(pool, monkeypatch):
    traces = []
    monkeypatch.setattr(
        escalation_worker, "emit_trace", lambda kind, *a, **k: traces.append((kind, k))
    )
    monkeypatch.setattr(delivery, "TASK_HEARTBEAT_S", 60)
    task = await staged(pool)

    async def escalate_fn(spec, diff, out):
        await take_over(pool, task, by="escalation-other")
        raise RuntimeError("anything")

    async def emit(*a, **k):  # the database drops while recording the failure
        raise ConnectionResetError("connection was closed in the middle of operation")

    monkeypatch.setattr(escalation_worker, "emit", emit)
    before = (await row(pool, task))["attempt"]
    m = Message(task)
    assert (
        await asyncio.wait_for(escalation_worker.process(pool, m, escalate_fn, lambda n: "t"), 20)
        is None
    )
    r = await row(pool, task)
    assert (r["status"], r["claimed_by"], r["attempt"]) == (
        "claimed",
        "escalation-other",
        before + 1,
    )
    assert m.calls == [] and traces[-1][0] == "claim-lost"


async def test_the_lanes_own_retry_still_counts_and_naks(pool, monkeypatch):
    monkeypatch.setattr(escalation_worker, "emit_trace", lambda *a, **k: None)
    monkeypatch.setattr(delivery, "TASK_HEARTBEAT_S", 60)
    task = await staged(pool)

    async def emit(*a, **k):
        raise ConnectionResetError("closed")

    async def failing(spec, diff, out):
        raise RuntimeError("anything")

    monkeypatch.setattr(escalation_worker, "emit", emit)
    before = (await row(pool, task))["attempt"]
    m = Message(task)
    assert (
        await asyncio.wait_for(escalation_worker.process(pool, m, failing, lambda n: "t"), 20)
        is None
    )
    r = await row(pool, task)
    assert (r["status"], r["claimed_by"], r["attempt"]) == ("escalated", None, before + 1)
    assert [v for v, _ in m.calls] == ["nak"]


async def test_retry_leaves_alone_a_task_the_new_holder_already_let_go(pool, worker, monkeypatch):
    monkeypatch.setattr(delivery, "TASK_HEARTBEAT_S", 60)
    task = new_task()
    await insert(pool, task)

    async def step(task, kw):
        await take_over(pool, task)
        await pool.execute(  # the new holder's own transient failure: its retry reset
            "UPDATE tasks SET status='pending', claimed_by=NULL WHERE task_id=$1",
            uuid.UUID(task.task_id),
        )
        raise BudgetExceeded("over")

    worker.step = step
    m = Message(task)
    assert await asyncio.wait_for(agent_worker.process(pool, m), 20) == "claim-lost"
    assert m.calls == []
    assert ("claim-lost", {"detail": "claim lost to (nobody: pending)"}) in worker.traces


async def test_the_rubric_counter_is_the_holders_own(pool, monkeypatch):
    task = new_task()
    await insert(pool, task, status="claimed", claimed_by="backend-me")
    miss = {"verdict": "PASS", "findings": [], "blocking": [],
            "rubric": {"verdict": "MISS", "score": 0.2, "notes": "thin"}}  # fmt: skip
    monkeypatch.setattr(review_gate, "review", lambda *a: miss)
    gate = review_gate.ReviewGate(pool, task.task_id, False, False, "backend-me")
    assert (await gate.judge("diff", "spec", "base", ".")).action == "revise"
    await take_over(pool, task)
    with pytest.raises(delivery.ClaimLost):
        await gate.judge("diff", "spec", "base", ".")
    assert (await row(pool, task))["rubric_misses"] == 1  # the new holder's first MISS is its own


async def test_subtasks_are_emitted_only_under_the_parents_claim(pool):
    parent = new_task()
    await insert(pool, parent, status="claimed", claimed_by="backend-me")
    sub = [{"role": "backend", "title": "a part"}]
    assert len(await planner.emit_subtasks(pool, parent.task_id, sub, "backend-me")) == 1
    await take_over(pool, parent)
    outbox = await pool.fetchval("SELECT count(*) FROM outbox")
    with pytest.raises(delivery.ClaimLost):
        await planner.emit_subtasks(pool, parent.task_id, sub, "backend-me")
    assert await pool.fetchval("SELECT count(*) FROM outbox") == outbox


async def test_a_cancelled_review_kills_the_commands_it_started(pool, monkeypatch, tmp_path):
    from agent import codex_review

    pidfile = tmp_path / "pid"

    def review(*a):  # as codex_review does: a command, in the review's thread
        codex_review.run_command(
            ["sh", "-c", f"echo $$ > {pidfile}; sleep 60 & wait"], capture_output=True,
            timeout=120,
        )  # fmt: skip
        return {"verdict": "PASS", "findings": [], "blocking": [], "rubric": None}

    monkeypatch.setattr(review_gate, "review", review)
    gate = review_gate.ReviewGate(pool, str(uuid.uuid4()), True, False)
    judging = asyncio.create_task(gate.judge("diff", "spec", "base", str(tmp_path)))
    for _ in range(500):  # 10 s at most
        if pidfile.exists() and pidfile.read_text().strip() or judging.done():
            break
        await asyncio.sleep(0.02)
    assert not judging.done(), judging.result() if not judging.exception() else judging.exception()
    pid = int(pidfile.read_text())
    group = subprocess.run(["pgrep", "-g", str(pid)], capture_output=True, text=True).stdout
    assert len(group.split()) >= 2  # sh and its sleep
    judging.cancel()
    with pytest.raises(asyncio.CancelledError):
        await judging
    await asyncio.sleep(0.3)
    left = subprocess.run(["pgrep", "-g", str(pid)], capture_output=True, text=True).stdout
    assert [p for p in left.split() if alive(int(p))] == []
