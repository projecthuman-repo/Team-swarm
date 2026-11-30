"""Optional orchestration upgrade: LangGraph (MIT) — runbook §18.

Adopt when you need durable graph state, checkpointing, and human-in-the-
loop pauses instead of the bespoke loop in agent_worker.py. The bus,
outbox, and relay are unchanged: this is a drop-in alternative *consumer*
that runs each task through a checkpointed claim -> work -> emit graph.

    pip install -r requirements-orchestration.txt
    HIL=1 python -m agent.orchestrator_langgraph   # pause before push

With HIL=1 the graph interrupts before the `work` node; resume by rerunning
with the same task (the checkpointer replays completed nodes).

Review R12: the claim takes over a stale claim like the worker's, the
message is kept alive by the same heartbeat from the claim until the outcome
(agent/delivery.py) — also while HIL=1 waits for the operator, whose prompt
runs off the event loop — and no exception ends the loop: the task goes back
to `pending` and the message is nak'd on the retry ladder.
"""

from __future__ import annotations

import asyncio
import logging
import os
import sys
from typing import TypedDict

import asyncpg
import nats
from nats.errors import TimeoutError as NatsTimeoutError

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "gen"))

from swarm.v1 import event_pb2, task_pb2  # noqa: E402

from agent import delivery  # noqa: E402
from agent.agent_worker import (  # noqa: E402
    FINISHED,
    ROLE,
    WORKER_ID,
    claim_task,
    emit,
    retry,
    trace,
)
from agent.budget import ValkeyBudget, valkey_lock  # noqa: E402
from agent.openbao import lease_secret  # noqa: E402
from agent.sandbox import run_sandboxed_aider  # noqa: E402

log = logging.getLogger("langgraph-orchestrator")

NATS_URL = os.environ.get("NATS_URL", "nats://localhost:4222")
DATABASE_URL = os.environ.get("DATABASE_URL", "postgres://postgres:dev@localhost:5432/swarm")
HIL = os.environ.get("HIL", "") == "1"  # human-in-the-loop pause before work

# R12: the message and heartbeat of each task in flight, by task id. Kept out
# of the graph state, which the checkpointer serialises.
_inflight: dict[str, dict] = {}


class TaskState(TypedDict, total=False):
    task_bytes: bytes
    seq: int | None  # the message's stream sequence, stored by the claim (R12)
    claimed: bool
    decomposed: bool
    done: bool
    error: str


def make_checkpointer():
    """v4.1 T3.3 — durable graph checkpoints. GRAPH_CHECKPOINT=postgres
    survives restarts (kill/restart mid-graph resumes from checkpoint);
    the default MemorySaver keeps the zero-dependency dev path."""
    if os.environ.get("GRAPH_CHECKPOINT", "") == "postgres":
        try:
            from langgraph.checkpoint.postgres import PostgresSaver

            saver_cm = PostgresSaver.from_conn_string(DATABASE_URL)
            saver = saver_cm.__enter__()  # keep open for process lifetime
            saver.setup()
            log.info("durable Postgres checkpointing enabled")
            return saver
        except ImportError:
            log.warning(
                "GRAPH_CHECKPOINT=postgres needs langgraph-checkpoint-postgres "
                "(requirements-orchestration.txt); using MemorySaver"
            )
    from langgraph.checkpoint.memory import MemorySaver

    return MemorySaver()


def build_graph(pool: asyncpg.Pool):
    try:
        from langgraph.graph import END, START, StateGraph
    except ImportError as err:
        raise SystemExit(
            "LangGraph is an optional upgrade: pip install -r requirements-orchestration.txt"
        ) from err

    from agent.planner import (
        emit_subtasks,
        plan_subtasks,
        should_decompose,
        subtask_states,
    )

    async def claim(state: TaskState) -> TaskState:
        task = task_pb2.Task.FromString(state["task_bytes"])
        won = await claim_task(pool, task.task_id, state.get("seq"))
        ctx = _inflight.get(task.task_id)
        if won.won and ctx is not None and ctx.get("heartbeat") is None:
            if won.took_over:
                log.warning("took over task %s from %s", task.task_id, won.previous_owner)
                await trace(
                    "takeover", task.task_id, ROLE, detail=f"took over from {won.previous_owner}"
                )
            ctx["heartbeat"] = await delivery.Heartbeat(
                pool, ctx["m"], task.task_id, WORKER_ID
            ).start()
        return {"claimed": won.won}

    async def plan(state: TaskState) -> TaskState:
        """v4.1 T3.1 — verification-aware DAG. Decomposable (swarm-hard)
        tasks become subtasks each paired with a verify_cmd, scheduled
        through the existing outbox -> JetStream path. On verify-fail the
        coordinator replans (re-emits) the failed subtask once."""
        task = task_pb2.Task.FromString(state["task_bytes"])
        if not should_decompose(task.title):
            return {"decomposed": False}
        subtasks = plan_subtasks(task.title)
        ids = await emit_subtasks(pool, task.task_id, subtasks)
        # coordinator: poll subtask states; replan failed ones once
        replanned: set[str] = set()
        while True:
            states = await subtask_states(pool, ids)
            failed = [t for t, s in states.items() if s == "failed"]
            for tid in failed:
                if tid not in replanned:
                    replanned.add(tid)
                    idx = ids.index(tid)
                    log.warning("subtask %s verify-failed; replanning", tid)
                    new_ids = await emit_subtasks(pool, task.task_id, [subtasks[idx]])
                    ids[idx] = new_ids[0]
            if all(states.get(t) == "done" for t in ids):
                return {"decomposed": True, "done": True}
            if any(states.get(t) == "failed" and t in replanned for t in ids):
                return {"decomposed": True, "error": "subtask failed after replan"}
            await asyncio.sleep(15)

    async def work(state: TaskState) -> TaskState:
        task = task_pb2.Task.FromString(state["task_bytes"])
        budget = ValkeyBudget(ROLE, task.task_id, task.budget_tokens)
        # R12: the lock lives as long as the claim, extended by the heartbeat
        async with valkey_lock(f"task:{task.task_id}", ttl=delivery.TASK_CLAIM_STALE_S) as lock:
            heartbeat = _inflight.get(task.task_id, {}).get("heartbeat")
            if heartbeat is not None:
                heartbeat.hold(lock)
            secret = await asyncio.to_thread(lease_secret, "forgejo")
            await run_sandboxed_aider(task, secret, budget=budget)
        return {"done": True}

    async def report(state: TaskState) -> TaskState:
        task = task_pb2.Task.FromString(state["task_bytes"])
        if state.get("done"):
            await emit(pool, task.task_id, event_pb2.AgentEvent.PR_OPENED, status="done")
        return state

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
        checkpointer=make_checkpointer(),
        interrupt_before=["work"] if HIL else [],
    )


async def consume(pool: asyncpg.Pool, graph, m) -> str:
    """One message through the graph, to its ack / nak (R12)."""
    task = task_pb2.Task.FromString(m.data)
    seq, delivered = delivery.info(m)
    ctx = _inflight[task.task_id] = {"m": m, "heartbeat": None}
    config = {"configurable": {"thread_id": task.task_id}}
    try:
        result = await graph.ainvoke({"task_bytes": m.data, "seq": seq}, config)
        if not result.get("claimed"):
            outcome = await delivery.on_lost_claim(pool, m, task.task_id, seq, FINISHED)
            log.info("task %s: claim lost (%s)", task.task_id, outcome)
            return outcome
        if HIL and not result.get("done"):
            log.info("task %s paused before work (HIL); resume to continue", task.task_id)
            # off the event loop: the heartbeat keeps the message while the operator reads
            await asyncio.to_thread(input, "press enter to approve and continue...")
            result = await graph.ainvoke(None, config)  # resume
        if ctx["heartbeat"] is not None:
            await ctx["heartbeat"].stop()
        await m.ack()
        log.info("task %s -> %s", task.task_id, result)
        return "done"
    except Exception as err:  # noqa: BLE001 - R12: graph errors are transient failures
        if ctx["heartbeat"] is not None:
            await ctx["heartbeat"].stop()
        log.error("task %s failed: %s", task.task_id, err)
        return await retry(pool, m, task, err, delivered)
    finally:
        if ctx["heartbeat"] is not None:
            await ctx["heartbeat"].stop()
        _inflight.pop(task.task_id, None)


async def main() -> None:
    logging.basicConfig(level="INFO")
    pool = await asyncpg.create_pool(DATABASE_URL, min_size=1, max_size=4)
    graph = build_graph(pool)

    nc = await nats.connect(NATS_URL)
    js = nc.jetstream()
    sub = await js.pull_subscribe(f"swarm.tasks.{ROLE}", durable=ROLE)
    log.info("langgraph orchestrator up (role=%s, HIL=%s)", ROLE, HIL)

    while True:
        try:
            msgs = await sub.fetch(1, timeout=30)
        except NatsTimeoutError:
            continue
        for m in msgs:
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
