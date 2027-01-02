"""Optional orchestration upgrade: LangGraph (MIT) — runbook §18.

Adopt when you need durable graph state, checkpointing, and human-in-the-
loop pauses instead of the bespoke loop in agent_worker.py. The bus,
outbox, and relay are unchanged: this is a drop-in alternative *consumer*
that runs each task through a checkpointed claim -> plan -> work -> report
graph.

    uv sync --frozen --group agent --extra orchestration
    # (or: pip install -r requirements-orchestration.txt)
    HIL=1 python -m agent.orchestrator_langgraph   # pause before work

With HIL=1 the graph interrupts before the `work` node and waits for the
operator (the prompt runs off the event loop, so the heartbeat goes on);
the checkpointer resumes it from there.

Review R12/R14 — the same task flow as `make agent`:
  - `claim` is the worker's compare-and-set claim (with takeover of a stale
    claim and the stream sequence); a lost claim gets the worker's ack/nak
    rules; the heartbeat runs from the claim until the outcome;
  - `plan` decides decomposition on the task's title AND its stored labels
    (swarm-hard), as the worker's task flow does;
  - `work` is agent_worker.run_claimed — the circuit breaker, the opt-in
    escalation / rubric / Codex review flow, the context pack, the lock, the
    lease, the sandbox, the quality, gate-timing and token columns, and the
    outcome's row state, event, trace and ack / nak / term;
  - a decomposed task completes through its subtasks: `report` records it
    `done`, or `failed` with the reason (terminated);
  - no exception ends the loop: one escaping the graph is a transient
    failure (row `pending`, nak on the retry ladder).
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import sys
import uuid
from typing import TypedDict

import asyncpg
import nats
from nats.errors import TimeoutError as NatsTimeoutError

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "gen"))

from swarm.v1 import event_pb2, task_pb2  # noqa: E402

from agent import acceptance, agent_worker, delivery, model_there, repos, sandbox  # noqa: E402

log = logging.getLogger("langgraph-orchestrator")

NATS_URL = os.environ.get("NATS_URL", "nats://localhost:4222")
DATABASE_URL = os.environ.get("DATABASE_URL", "postgres://postgres:dev@localhost:5432/swarm")
HIL = os.environ.get("HIL", "") == "1"  # human-in-the-loop pause before work
SUBTASK_POLL_S = 15

# R12: the message, heartbeat and settled flag of each task in flight, by task
# id — kept out of the graph state, which the checkpointer serialises.
_inflight: dict[str, dict] = {}


class TaskState(TypedDict, total=False):
    task_bytes: bytes
    seq: int | None  # the message's stream sequence, stored by the claim (R12)
    delivered: int  # its delivery count, for the retry ladder (R12)
    claimed: bool
    decomposed: bool
    done: bool
    error: str
    outcome: str  # what run_claimed / report settled: done | failed | retry | escalated


def make_checkpointer():
    """The in-memory checkpointer (the zero-dependency default). Durable
    checkpoints (v4.1 T3.3, GRAPH_CHECKPOINT=postgres) are opened by
    open_checkpointer(), which needs the event loop."""
    from langgraph.checkpoint.memory import MemorySaver

    return MemorySaver()


async def open_checkpointer(stack: contextlib.AsyncExitStack):
    """GRAPH_CHECKPOINT=postgres: langgraph-checkpoint-postgres's
    AsyncPostgresSaver (the graph runs with ainvoke/aget_state, which the
    sync PostgresSaver does not implement — review R17), opened for the life
    of `stack` and set up; otherwise the in-memory default. Without the
    package it says so and falls back to memory, as before."""
    if os.environ.get("GRAPH_CHECKPOINT", "") != "postgres":
        return make_checkpointer()
    try:
        from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
    except ImportError:
        log.warning(
            "GRAPH_CHECKPOINT=postgres needs langgraph-checkpoint-postgres (the "
            "orchestration extra: uv sync --frozen --group agent --extra orchestration); "
            "using MemorySaver — checkpoints do not survive a restart"
        )
        return make_checkpointer()
    saver = await stack.enter_async_context(AsyncPostgresSaver.from_conn_string(DATABASE_URL))
    await saver.setup()
    log.info("durable Postgres checkpointing enabled")
    return saver


def build_graph(pool: asyncpg.Pool, checkpointer=None):
    try:
        from langgraph.graph import END, START, StateGraph
    except ImportError as err:
        raise SystemExit(
            "LangGraph is an optional upgrade: uv sync --group agent --extra orchestration"
        ) from err

    from agent import planner

    async def claim(state: TaskState) -> TaskState:
        task = task_pb2.Task.FromString(state["task_bytes"])
        won = await agent_worker.claim_task(pool, task.task_id, state.get("seq"))
        ctx = _inflight.get(task.task_id)
        if won.won and ctx is not None and ctx.get("heartbeat") is None:
            # R17: beating starts at the claim — before the traces, which are HTTP
            ctx["heartbeat"] = await delivery.Heartbeat(
                pool, ctx["m"], task.task_id, agent_worker.WORKER_ID
            ).start()
            # R20: a lost claim cancels the graph run (the work node narrows
            # this to its own step while it runs)
            ctx["heartbeat"].on_lost = ctx.get("cancel")
            if won.took_over:
                log.warning("took over task %s from %s", task.task_id, won.previous_owner)
                await agent_worker.trace(
                    "takeover", task.task_id, agent_worker.ROLE,
                    detail=f"took over from {won.previous_owner}",
                )  # fmt: skip
            await agent_worker.trace("claimed", task.task_id, agent_worker.ROLE, detail=task.title)
        return {"claimed": won.won}

    async def plan(state: TaskState) -> TaskState:
        """v4.1 T3.1 — verification-aware DAG. Decomposable (swarm-hard)
        tasks become subtasks each paired with a verify_cmd, scheduled
        through the existing outbox -> JetStream path. On verify-fail the
        coordinator replans (re-emits) the failed subtask once."""
        task = task_pb2.Task.FromString(state["task_bytes"])
        labels = await pool.fetchval(
            "SELECT labels FROM tasks WHERE task_id=$1", uuid.UUID(task.task_id)
        )
        if not planner.should_decompose(task.title, list(labels or [])):  # R14: the labels too
            return {"decomposed": False}
        if repos.foreign(task):  # lane C: `work` refuses it; no subtask of it here
            return {"decomposed": False}
        if acceptance.wanted(task):  # lane B: B3, its names are for one pull request
            return {"decomposed": False}
        # a blocking HTTP call to the model (up to 300 s): off the event loop,
        # where the heartbeat runs (R12)
        subtasks = await asyncio.to_thread(planner.plan_subtasks, task.title)
        ids = await planner.emit_subtasks(pool, task.task_id, subtasks, agent_worker.WORKER_ID)
        # coordinator: poll subtask states; replan a failed subtask once.
        # R14: "once" is per slot — a replanned slot that fails again fails the
        # parent (tracking ids replanned the new subtask again, for ever).
        replanned: set[int] = set()
        while True:
            states = await planner.subtask_states(pool, ids)
            if all(states.get(t) == "done" for t in ids):
                return {"decomposed": True, "done": True}
            for idx, tid in enumerate(list(ids)):
                if states.get(tid) != "failed":
                    continue
                if idx in replanned:
                    return {"decomposed": True, "error": "subtask failed after replan"}
                replanned.add(idx)
                log.warning("subtask %s verify-failed; replanning", tid)
                new_ids = await planner.emit_subtasks(
                    pool, task.task_id, [subtasks[idx]], agent_worker.WORKER_ID
                )
                ids[idx] = new_ids[0]
            await asyncio.sleep(SUBTASK_POLL_S)

    async def work(state: TaskState) -> TaskState:
        task = task_pb2.Task.FromString(state["task_bytes"])
        ctx = _inflight[task.task_id]
        outcome = await agent_worker.run_claimed(
            pool, ctx["m"], task, state.get("delivered", 1), ctx["heartbeat"]
        )
        ctx["settled"] = True  # the message has had its ack / nak / term
        return {"outcome": outcome, "done": outcome == "done"}

    async def report(state: TaskState) -> TaskState:
        """A decomposed task's outcome (single tasks were settled in `work`)."""
        if not state.get("decomposed"):
            return {}
        task = task_pb2.Task.FromString(state["task_bytes"])
        holder = agent_worker.WORKER_ID  # R20: only while this worker holds the claim
        if state.get("done"):
            await agent_worker.emit(
                pool, task.task_id, event_pb2.AgentEvent.PR_OPENED, status="done",
                detail="decomposed: every subtask done", holder=holder,
            )  # fmt: skip
            return {"outcome": "done"}
        reason = f"decomposed: {state.get('error') or 'subtasks did not complete'}"
        await agent_worker.emit(
            pool, task.task_id, event_pb2.AgentEvent.FAILED, status="failed", detail=reason,
            holder=holder,
        )  # fmt: skip
        await agent_worker.trace("failed", task.task_id, agent_worker.ROLE, detail=reason)
        return {"outcome": "failed"}

    g = StateGraph(TaskState)
    g.add_node("claim", claim)
    g.add_node("plan", plan)
    g.add_node("work", work)
    g.add_node("report", report)
    g.add_edge(START, "claim")
    g.add_conditional_edges("claim", lambda s: "plan" if s.get("claimed") else END, ["plan", END])
    # decomposed tasks complete via their subtasks; single tasks do the work
    g.add_conditional_edges(
        "plan",
        lambda s: "report" if s.get("decomposed") else "work",
        ["work", "report"],
    )
    g.add_edge("work", "report")
    g.add_edge("report", END)
    return g.compile(
        checkpointer=checkpointer if checkpointer is not None else make_checkpointer(),
        interrupt_before=["work"] if HIL else [],
    )


async def approve(task_id: str) -> None:
    """The HIL=1 pause: the operator's prompt, off the event loop (R14)."""
    log.info("task %s paused before work (HIL); press enter to continue", task_id)
    await asyncio.to_thread(input, f"task {task_id}: press enter to approve and continue...")


async def _run_graph(graph, state, config, ctx):
    """One graph invocation as its own task, so that a lost claim (R20) can
    cancel it — every command it starts in its own process group."""
    with sandbox.own_process_groups():
        run = asyncio.create_task(graph.ainvoke(state, config))
    ctx["cancel"] = run.cancel
    if ctx.get("heartbeat") is not None:
        ctx["heartbeat"].on_lost = run.cancel
    try:
        return await run
    finally:
        ctx["cancel"] = None


async def consume(pool: asyncpg.Pool, graph, m) -> str:
    """One message through the graph, to its ack / nak / term (R12, R14)."""
    task = task_pb2.Task.FromString(m.data)
    seq, delivered = delivery.info(m)
    ctx = _inflight[task.task_id] = {"m": m, "heartbeat": None, "settled": False}
    config = {"configurable": {"thread_id": task.task_id}}
    try:
        # R17: the checkpointer keeps a thread's (= task's) values between runs,
        # so every per-run key starts afresh — an earlier delivery's `outcome`
        # must not pass for this one's.
        state = {"task_bytes": m.data, "seq": seq, "delivered": delivered, "claimed": False,
                 "decomposed": False, "done": False, "error": "", "outcome": ""}  # fmt: skip
        result = await _run_graph(graph, state, config, ctx)
        if not result.get("claimed"):
            outcome = await delivery.on_lost_claim(
                pool, m, task.task_id, seq, agent_worker.FINISHED
            )
            log.info("task %s: claim lost (%s)", task.task_id, outcome)
            return outcome
        # interrupted before `work`: asked of the graph, not inferred from keys
        if HIL and (await graph.aget_state(config)).next == ("work",):
            await approve(task.task_id)
            result = await _run_graph(graph, None, config, ctx)  # resume from the checkpoint
        if ctx["settled"]:
            return result["outcome"]
        if not (result.get("decomposed") and result.get("outcome") in ("done", "failed")):
            # never settle a message on an outcome nobody recorded: retry it
            raise RuntimeError(f"the graph ended without an outcome ({result.get('outcome')!r})")
        # a decomposed task: report recorded it; the message is ours to settle
        if ctx["heartbeat"] is not None:
            await ctx["heartbeat"].stop()
        if result["outcome"] == "done":
            await m.ack()
        else:
            await m.term()  # removed from the work queue; morning triage (R13)
        log.info("task %s -> %s", task.task_id, result["outcome"])
        return result["outcome"]
    except delivery.ClaimLost:
        return await agent_worker.claim_lost(pool, task, ctx["heartbeat"])
    except asyncio.CancelledError:
        heartbeat = ctx["heartbeat"]
        current = asyncio.current_task()
        if heartbeat is not None and heartbeat.lost and not (current and current.cancelling()):
            return await agent_worker.claim_lost(pool, task, heartbeat)
        raise
    except Exception as err:  # noqa: BLE001 - R12: graph errors are transient failures
        if ctx["heartbeat"] is not None:
            await ctx["heartbeat"].stop()
        if ctx["settled"]:
            log.error("task %s: error after its outcome was recorded: %s", task.task_id, err)
            return "error"
        log.error("task %s failed in the graph: %s", task.task_id, err)
        return await agent_worker.retry(pool, m, task, err, delivered)
    finally:
        if ctx["heartbeat"] is not None:
            await ctx["heartbeat"].stop()
        _inflight.pop(task.task_id, None)


async def main() -> None:
    logging.basicConfig(level="INFO")
    pool = await asyncpg.create_pool(DATABASE_URL, min_size=1, max_size=4)
    stack = contextlib.AsyncExitStack()
    graph = build_graph(pool, await open_checkpointer(stack))

    nc = await nats.connect(NATS_URL)
    js = nc.jetstream()
    subs = await repos.subscriptions(js, ["default"])  # lane C: a further one's; else none
    sub = (
        subs[0]
        if subs
        else (
            await js.pull_subscribe(f"swarm.tasks.{agent_worker.ROLE}", durable=agent_worker.ROLE)
        )
    )
    log.info("langgraph orchestrator up (role=%s, HIL=%s)", agent_worker.ROLE, HIL)

    while True:
        await model_there.wait()  # A2
        try:
            msgs = await sub.fetch(1, timeout=30)
        except NatsTimeoutError:
            continue
        for m in msgs:
            agent_worker.ROLE = repos.role_of(m.subject, agent_worker.ROLE)  # lane C
            try:
                await consume(pool, graph, m)
            except Exception as err:  # noqa: BLE001 - R12: no exception ends the loop
                log.exception("message dropped by an error: %s", err)
                try:
                    await m.nak(delay=delivery.retry_delay(delivery.info(m)[1]))
                except Exception:  # noqa: BLE001
                    pass


if __name__ == "__main__":
    asyncio.run(main())
