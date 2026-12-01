"""Review R14 — `make graph` runs the same task flow as `make agent`.

The real LangGraph graph (the `orchestration` extra is in the test
environment) over a real Postgres, with the sandbox scripted and Valkey /
OpenBao stubbed exactly as the worker's tests stub them.
"""

import asyncio
import builtins
import contextlib
import os
import time
import types
import uuid

import pytest

pytest.importorskip("langgraph")

from agent import agent_worker, delivery, planner, review_gate  # noqa: E402
from agent import orchestrator_langgraph as graph_mod  # noqa: E402
from agent.budget import BudgetExceeded  # noqa: E402
from agent.sandbox import EscalationHandoff, PoisonError, RunResult  # noqa: E402

task_pb2 = agent_worker.task_pb2
DATABASE_URL = os.environ.get("DATABASE_URL", "postgres://postgres:dev@localhost:5432/swarm")


class Message:
    def __init__(self, task, seq=11, delivered=1):
        self.data = task.SerializeToString()
        self.metadata = types.SimpleNamespace(
            sequence=types.SimpleNamespace(stream=seq), num_delivered=delivered
        )
        self.calls, self.beats = [], []

    async def ack(self):
        self.calls.append(("ack", None))

    async def nak(self, delay=None):
        self.calls.append(("nak", delay))

    async def term(self):
        self.calls.append(("term", None))

    async def in_progress(self):
        self.beats.append(time.monotonic())


@pytest.fixture
async def pool(pg):
    asyncpg = pytest.importorskip("asyncpg")
    schema = await pg.fetchval("SELECT current_schema()")
    p = await asyncpg.create_pool(
        DATABASE_URL, min_size=1, max_size=4, server_settings={"search_path": f"{schema}, public"}
    )
    yield p
    await p.close()


def new_task(title="add slugify", **kw):
    tid = str(uuid.uuid4())
    return task_pb2.Task(task_id=tid, role="backend", title=title, branch=f"feature/{tid}", **kw)


async def insert(pool, task, status="pending", labels=()):
    await pool.execute(
        "INSERT INTO tasks(task_id, role, status, title, branch, budget_tokens, labels) "
        "VALUES($1, 'backend', $2, $3, $4, 1000, $5)",
        uuid.UUID(task.task_id),
        status,
        task.title,
        task.branch,
        list(labels),
    )


async def row(pool, task):
    return await pool.fetchrow("SELECT * FROM tasks WHERE task_id=$1", uuid.UUID(task.task_id))


@pytest.fixture
def flow(monkeypatch):
    """Both consumers' infrastructure stubbed; the sandbox step is scripted
    and every call to it recorded."""
    state = types.SimpleNamespace(calls=[], result=None, raises=None, traces=[])

    @contextlib.asynccontextmanager
    async def lock(key, ttl):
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
        state.calls.append(kw)
        if state.raises is not None:
            raise state.raises
        return state.result or RunResult(branch=task.branch)

    monkeypatch.setattr(agent_worker, "valkey_lock", lock)
    monkeypatch.setattr(agent_worker, "CircuitBreaker", Breaker)
    monkeypatch.setattr(agent_worker, "ValkeyBudget", Budget)
    monkeypatch.setattr(agent_worker, "lease_secret", lambda name: "leased")
    monkeypatch.setattr(agent_worker, "run_sandboxed_aider", sandbox_run)
    monkeypatch.setattr(agent_worker, "emit_trace", lambda kind, *a, **k: state.traces.append(kind))
    monkeypatch.setattr(delivery, "TASK_HEARTBEAT_S", 0.05)
    monkeypatch.setattr(graph_mod, "HIL", False)
    monkeypatch.setenv("ROUTE_API_FALLBACK", "0")
    monkeypatch.setattr(review_gate, "RUBRIC_ENABLED", False)
    monkeypatch.setattr(review_gate, "CODEX_REVIEW", False)
    return state


async def run_graph(pool, m):
    return await graph_mod.consume(pool, graph_mod.build_graph(pool), m)


async def test_success_sets_the_quality_timing_and_token_columns(pool, flow):
    task = new_task()
    await insert(pool, task)
    flow.result = RunResult(branch=task.branch, first_pass_green=False, repair_cycles=1,
                            gate_stage1_ms=120, gate_stage2_ms=3400, tokens_spent=321)  # fmt: skip
    m = Message(task)
    assert await run_graph(pool, m) == "done"
    assert m.calls == [("ack", None)] and m.beats  # beaten from the claim
    r = await row(pool, task)
    assert (r["status"], r["first_pass_green"], r["repair_cycles"]) == ("done", False, 1)
    assert (r["gate_stage1_ms"], r["gate_stage2_ms"], r["tokens_spent"]) == (120, 3400, 321)
    assert r["claim_seq"] == 11 and flow.traces == ["claimed", "done"]


async def test_poison_fails_the_task_with_its_reason_and_terminates(pool, flow):
    task = new_task()
    await insert(pool, task)
    flow.raises = PoisonError("red after 2 repair cycle(s); not pushing.")
    m = Message(task)
    assert await run_graph(pool, m) == "failed"
    assert m.calls == [("term", None)]
    r = await row(pool, task)
    assert r["status"] == "failed" and r["failure_reason"].startswith("red after 2")


@pytest.mark.parametrize("delivered, delay", [(1, 1.0), (3, 60.0)])
async def test_a_transient_failure_goes_back_to_pending_on_the_ladder(
    pool, flow, monkeypatch, delivered, delay
):
    monkeypatch.setattr(delivery, "TASK_RETRY_LADDER_S", [1.0, 5.0, 60.0, 300.0, 600.0])
    task = new_task()
    await insert(pool, task)
    flow.raises = BudgetExceeded("spent 2 > budget 1 tokens")
    m = Message(task, delivered=delivered)
    assert await run_graph(pool, m) == "retry"
    assert m.calls == [("nak", delay)]
    r = await row(pool, task)
    assert (r["status"], r["attempt"], r["claimed_by"]) == ("pending", 1, None)


async def test_the_opt_in_flags_reach_the_sandbox_as_from_the_worker(pool, flow, monkeypatch):
    monkeypatch.setenv("ROUTE_API_FALLBACK", "1")
    monkeypatch.setattr(review_gate, "RUBRIC_ENABLED", True)
    # In the graph a swarm-hard task decomposes (T3.1); held off here so the
    # task reaches `work`, whose flow must be the worker's. The task flow
    # itself (agent_worker.task_flow) still sees the swarm-hard label.
    monkeypatch.setattr(planner, "should_decompose", lambda title, labels=(): False)
    flow.raises = EscalationHandoff("red after 2 repair cycle(s); not pushing.", "diff", "out")
    via_worker, via_graph = new_task(), new_task()
    for t in (via_worker, via_graph):
        await insert(pool, t, labels=["swarm-hard"])
    await agent_worker.process(pool, Message(via_worker))
    await run_graph(pool, Message(via_graph))
    worker_call, graph_call = flow.calls
    assert worker_call["escalate"] is graph_call["escalate"] is True
    for call in (worker_call, graph_call):
        gate = call["review"]
        assert isinstance(gate, review_gate.ReviewGate)
        assert (gate.hard, gate.can_escalate) == (True, True)
    # and the hand-off happened in both
    assert (await row(pool, via_graph))["status"] == (await row(pool, via_worker))["status"]
    assert (await row(pool, via_graph))["status"] == "escalated"


async def test_flags_off_the_sandbox_call_is_the_plain_one(pool, flow):
    task = new_task()
    await insert(pool, task, labels=["swarm-hard"])
    # labelled swarm-hard but not decomposable: plan_subtasks would split it,
    # so decomposition is forced off here to reach `work`
    real = planner.should_decompose
    try:
        planner.should_decompose = lambda title, labels=(): False
        await run_graph(pool, Message(task))
    finally:
        planner.should_decompose = real
    assert flow.calls == [{}]


async def test_decomposition_sees_the_labels(pool, flow, monkeypatch):
    task = new_task(title="add a login page")  # no marker in the title
    await insert(pool, task, labels=["swarm-hard"])
    seen = {}

    def plan_subtasks(title):
        seen["planned"] = title
        return [{"role": "backend", "title": "part 1", "verify_cmd": "pytest -q"}]

    async def states(pool_, ids):
        return {i: "done" for i in ids}

    monkeypatch.setattr(planner, "plan_subtasks", plan_subtasks)
    monkeypatch.setattr(planner, "subtask_states", states)
    m = Message(task)
    assert await run_graph(pool, m) == "done"
    assert seen["planned"] == "add a login page" and flow.calls == []  # never ran the engine
    assert m.calls == [("ack", None)] and (await row(pool, task))["status"] == "done"
    subtask = await pool.fetchrow("SELECT payload FROM tasks WHERE task_id <> $1",
                                  uuid.UUID(task.task_id))  # fmt: skip
    assert task_pb2.Task.FromString(subtask["payload"]).parent_task_id == task.task_id


async def test_a_failed_decomposition_fails_the_parent_with_a_reason(pool, flow, monkeypatch):
    task = new_task(title="[swarm-hard] add a login page")
    await insert(pool, task)
    monkeypatch.setattr(planner, "plan_subtasks", lambda t: [{"role": "backend", "title": "p"}])

    async def states(pool_, ids):
        return {i: "failed" for i in ids}

    monkeypatch.setattr(planner, "subtask_states", states)
    monkeypatch.setattr(graph_mod, "SUBTASK_POLL_S", 0.01)
    m = Message(task)
    assert await run_graph(pool, m) == "failed"
    assert m.calls == [("term", None)]
    r = await row(pool, task)
    assert r["status"] == "failed" and r["failure_reason"] == (
        "decomposed: subtask failed after replan"
    )


async def test_an_error_in_the_graph_is_a_transient_failure(pool, flow, monkeypatch):
    task = new_task()
    await insert(pool, task)

    def broken(title, labels=()):
        raise RuntimeError("planner bug")

    monkeypatch.setattr(planner, "should_decompose", broken)
    m = Message(task, delivered=2)
    assert await run_graph(pool, m) == "retry"
    assert m.calls == [("nak", delivery.retry_delay(2))]
    assert (await row(pool, task))["status"] == "pending"


async def test_a_lost_claim_follows_the_workers_rules(pool, flow):
    task = new_task()
    await insert(pool, task, status="done")
    m = Message(task)
    assert await run_graph(pool, m) == "ack:finished"
    assert m.calls == [("ack", None)]


async def test_the_hil_pause_does_not_block_the_loop(pool, flow, monkeypatch):
    monkeypatch.setattr(graph_mod, "HIL", True)
    task = new_task()
    await insert(pool, task)
    prompts = []

    def operator(prompt):  # an operator who reads for 0.4 s, then presses enter
        prompts.append(prompt)
        time.sleep(0.4)
        return ""

    monkeypatch.setattr(builtins, "input", operator)
    m = Message(task)
    ticks = []

    async def ticker():  # the event loop keeps running during the pause
        while True:
            ticks.append(time.monotonic())
            await asyncio.sleep(0.05)

    other = asyncio.create_task(ticker())
    try:
        assert await run_graph(pool, m) == "done"
    finally:
        other.cancel()
    assert len(prompts) == 1 and task.task_id in prompts[0]
    assert len(m.beats) >= 4  # the heartbeat went on while the operator read
    assert len(ticks) >= 6
    assert flow.calls == [{}] and (await row(pool, task))["status"] == "done"  # resumed


def test_make_graph_runs_this_consumer():
    import subprocess

    root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    out = subprocess.run(["make", "--no-print-directory", "-n", "graph"], cwd=root,
                         capture_output=True, text=True, check=True).stdout  # fmt: skip
    assert "python -m agent.orchestrator_langgraph" in out


async def test_a_replanned_subtask_that_fails_again_fails_the_parent(pool, flow, monkeypatch):
    # the slot is replanned once; the replacement failing ends it (it was
    # replanned again and again, polling for ever)
    task = new_task(title="[swarm-hard] add a login page")
    await insert(pool, task)
    two = [{"role": "backend", "title": "p"}, {"role": "backend", "title": "q"}]
    monkeypatch.setattr(planner, "plan_subtasks", lambda t: two)
    polls = []

    async def states(pool_, ids):
        polls.append(list(ids))
        # first subtask always fails; the second stays pending
        return {ids[0]: "failed", ids[1]: "pending"}

    monkeypatch.setattr(planner, "subtask_states", states)
    monkeypatch.setattr(graph_mod, "SUBTASK_POLL_S", 0.01)
    assert await asyncio.wait_for(run_graph(pool, Message(task)), 10) == "failed"
    assert len(polls) == 2 and polls[0][0] != polls[1][0] and polls[0][1] == polls[1][1]
    assert await pool.fetchval("SELECT count(*) FROM tasks WHERE task_id <> $1",
                               uuid.UUID(task.task_id)) == 3  # 2 planned + 1 replan  # fmt: skip


async def test_planning_does_not_hold_the_loop(pool, flow, monkeypatch):
    task = new_task(title="[swarm-hard] add a login page")
    await insert(pool, task)

    def slow_plan(title):  # the model call is blocking HTTP
        time.sleep(0.4)
        return [{"role": "backend", "title": "p"}]

    async def states(pool_, ids):
        return {i: "done" for i in ids}

    monkeypatch.setattr(planner, "plan_subtasks", slow_plan)
    monkeypatch.setattr(planner, "subtask_states", states)
    m = Message(task)
    assert await run_graph(pool, m) == "done"
    assert len(m.beats) >= 4  # beaten while the planner waited


async def test_with_hil_a_redelivered_task_is_approved_and_runs_again(pool, flow, monkeypatch):
    # review of R12–R16: the checkpoint kept the first run's outcome, so the
    # redelivery skipped the approval, was terminated unrun and left `claimed`
    monkeypatch.setattr(graph_mod, "HIL", True)
    approvals = []

    async def approve(task_id):
        approvals.append(task_id)

    monkeypatch.setattr(graph_mod, "approve", approve)
    task = new_task()
    await insert(pool, task)
    graph = graph_mod.build_graph(pool)  # one graph, one checkpointer, as main() does
    flow.raises = BudgetExceeded("spent 2 > budget 1 tokens")
    first = Message(task, delivered=1)
    assert await graph_mod.consume(pool, graph, first) == "retry"
    assert first.calls == [("nak", delivery.retry_delay(1))] and len(approvals) == 1
    flow.raises = None
    again = Message(task, delivered=2)
    assert await graph_mod.consume(pool, graph, again) == "done"
    assert len(approvals) == 2 and again.calls == [("ack", None)]
    assert len(flow.calls) == 2 and (await row(pool, task))["status"] == "done"


async def test_a_graph_that_ends_without_an_outcome_is_retried_not_settled(pool, flow, monkeypatch):
    task = new_task()
    await insert(pool, task)

    class Silent:  # a graph that claims and then reports nothing
        async def ainvoke(self, state, config):
            if state is None:
                return {"claimed": True}
            await agent_worker.claim_task(pool, task.task_id, state["seq"])
            return {"claimed": True}

        async def aget_state(self, config):
            return types.SimpleNamespace(next=())

    m = Message(task, delivered=1)
    assert await graph_mod.consume(pool, Silent(), m) == "retry"
    assert m.calls == [("nak", delivery.retry_delay(1))]
    assert (await row(pool, task))["status"] == "pending"


async def test_postgres_checkpoints_use_the_async_saver(pool, flow, monkeypatch):
    # review of R12–R16, second reader: the graph runs with ainvoke/aget_state,
    # which langgraph-checkpoint-postgres's sync PostgresSaver does not implement
    import sys

    from langgraph.checkpoint.memory import InMemorySaver

    opened = {}

    class AsyncSaver(InMemorySaver):  # the async API, as AsyncPostgresSaver has it
        @classmethod
        @contextlib.asynccontextmanager
        async def from_conn_string(cls, conn_string):
            opened["dsn"] = conn_string
            yield cls()
            opened["closed"] = True

        async def setup(self):
            opened["setup"] = True

    fake = types.ModuleType("langgraph.checkpoint.postgres.aio")
    fake.AsyncPostgresSaver = AsyncSaver
    monkeypatch.setitem(sys.modules, "langgraph.checkpoint.postgres", types.ModuleType("p"))
    monkeypatch.setitem(sys.modules, "langgraph.checkpoint.postgres.aio", fake)
    monkeypatch.setenv("GRAPH_CHECKPOINT", "postgres")
    task = new_task()
    await insert(pool, task)
    async with contextlib.AsyncExitStack() as stack:
        saver = await graph_mod.open_checkpointer(stack)
        assert isinstance(saver, AsyncSaver) and opened == {"dsn": graph_mod.DATABASE_URL,
                                                            "setup": True}  # fmt: skip
        assert (
            await graph_mod.consume(pool, graph_mod.build_graph(pool, saver), Message(task))
            == "done"
        )
    assert opened["closed"] and (await row(pool, task))["status"] == "done"
    with open(graph_mod.__file__) as f:
        assert "PostgresSaver.from_conn_string" not in f.read().replace("AsyncPostgresSaver", "")


async def test_without_the_postgres_package_checkpoints_stay_in_memory(monkeypatch, caplog):
    import sys

    from langgraph.checkpoint.memory import InMemorySaver

    monkeypatch.setitem(sys.modules, "langgraph.checkpoint.postgres.aio", None)  # ImportError
    monkeypatch.setenv("GRAPH_CHECKPOINT", "postgres")
    async with contextlib.AsyncExitStack() as stack:
        assert isinstance(await graph_mod.open_checkpointer(stack), InMemorySaver)
    assert "needs langgraph-checkpoint-postgres" in caplog.text
