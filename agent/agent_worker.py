"""Agent worker — one process per role (backend|frontend|review|triage).

Event-driven consumer of the SWARM_TASKS work-queue stream:

  1. Fetch a task from the role's durable pull consumer (no busy-polling).
  2. Claim it atomically in Postgres (compare-and-set). If another instance
     already claimed it, ack and move on — exactly one owner per task.
  3. Take a Valkey lock + budget, lease the Forgejo token from OpenBao,
     and run aider (architect/editor on Ornith-1.0) inside the sandbox.
  4. Emit the state change AND the AgentEvent outbox row in ONE Postgres
     transaction. The relay is the only publisher into JetStream.

While it works, the worker beats (review R12, agent/delivery.py): the row's
heartbeat_at and the message's in-progress acknowledgement every
TASK_HEARTBEAT_S, so the message is not redelivered while the task runs.

Failure semantics (Hard Rules / runbook §8):
  - transient failure (budget, timeout, or any exception not named below)
    -> row back to `pending`, nak with the ladder delay for this delivery
    (TASK_RETRY_LADDER_S) -> JetStream redelivers, up to max_deliver=5; the
    MAX_DELIVERIES advisory then puts it in SWARM_DLQ.
  - poison task / snowball -> row `failed` with the reason -> term(). A
    terminated message is removed from the work queue and does NOT reach
    SWARM_DLQ (it raises a MSG_TERMINATED advisory instead).
  - worker crash mid-task -> no more heartbeats -> the message is
    redelivered after the ack wait and the next instance takes the stale
    claim over.
"""

from __future__ import annotations

import asyncio
import logging
import os
import signal
import sys
import time
import uuid

import asyncpg
import nats
from nats.errors import TimeoutError as NatsTimeoutError

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "gen"))

from swarm.v1 import event_pb2, task_pb2  # noqa: E402

from agent import (  # noqa: E402
    candidates,
    delivery,
    escalation,
    model_there,
    model_turns,
    outcome_lessons,
    pull_requests,
    repos,
    review_gate,
)
from agent.budget import (  # noqa: E402
    BudgetExceeded,
    CircuitBreaker,
    SnowballError,
    ValkeyBudget,
    valkey_lock,
)
from agent.health import serve_health  # noqa: E402
from agent.openbao import lease_secret  # noqa: E402
from agent.planner import should_decompose  # noqa: E402
from agent.put_back import PutBack  # noqa: E402
from agent.sandbox import (  # noqa: E402
    ENGINE,
    TASK_LABELS,
    EscalationHandoff,
    PoisonError,
    missing_gate_tools,
    own_process_groups,
    reap_orphans,
    round_metrics_on,
    run_sandboxed_aider,
)
from agent.tracing import emit_trace  # noqa: E402
from ingest import engine_route  # noqa: E402 - lane B

log = logging.getLogger("agent")


def require_gate_tools() -> None:
    """Refuse to start without the quality gate's tools (review R3).

    A missing tool makes every gate red (sandbox.check_workspace), so a
    worker without them can only burn tasks. QUALITY_ALLOW_MISSING_TOOLS=1
    lets it start anyway — a development escape; the gate stays red.
    """
    missing = missing_gate_tools()
    if not missing:
        return
    if os.environ.get("QUALITY_ALLOW_MISSING_TOOLS") == "1":
        log.error(
            "quality gate tools not installed: %s — starting anyway "
            "(QUALITY_ALLOW_MISSING_TOOLS=1); every gated task will be red",
            missing,
        )
        return
    raise SystemExit(
        f"quality gate tools not installed: {', '.join(missing)}. Install them (the agent "
        "image carries the `gate` group) or set QUALITY_ALLOW_MISSING_TOOLS=1 for development."
    )


def warn_codex_egress() -> bool:
    """Review R16: on the Codex lane with controlled egress (CODEX_EGRESS=1,
    deploy/compose.codex-egress.yaml) say what that means. True = warned."""
    if ENGINE != "codex" or os.environ.get("CODEX_EGRESS") != "1":
        return False
    log.warning(
        "CODEX_EGRESS=1: this Codex engine has a route to the internet, and Codex's own "
        "sandbox is off in the container — commands the model runs can reach the internet. "
        "Use this lane only because `make codex-audit` failed."
    )
    return True


ROLE = os.environ.get("AGENT_ROLE", "backend")  # backend|frontend|review|triage
NATS_URL = os.environ.get("NATS_URL", "nats://localhost:4222")
DATABASE_URL = os.environ.get("DATABASE_URL", "postgres://postgres:dev@localhost:5432/swarm")
FETCH_TIMEOUT_S = int(os.environ.get("FETCH_TIMEOUT_S", "30"))
# v4.1 T4.2 — tier-aware scheduling. "default" keeps the v4.0 subject
# swarm.tasks.<role>; extra tiers subscribe to swarm.tasks.<role>.<tier>.
# WORKER_TIERS=auto derives serveable tiers from the capacity probe.
WORKER_TIERS = os.environ.get("WORKER_TIERS", "default")
WORKER_ID = f"{ROLE}-{uuid.uuid4().hex[:8]}"
RUNNER = None  # lane B: an engine lane's own way to a pushed branch (agent/hosted/flow.py)


# Review R12: a role consumer's message for a task in one of these states is
# a duplicate — the task is finished here (or on the escalation lane).
FINISHED = {"done", "failed", "escalated"}


async def claim_task(pool: asyncpg.Pool, task_id: str, seq: int | None = None) -> delivery.Claim:
    """Atomic compare-and-set claim (Hard Rule 3). One RETURNING row wins:
    a `pending` row, or a `claimed` one whose holder stopped beating (R12)."""
    return await delivery.claim(pool, task_id, WORKER_ID, seq)


async def pg_claim(pool: asyncpg.Pool, task_id: str, seq: int | None = None) -> bool:
    return (await claim_task(pool, task_id, seq)).won


async def trace(*args, **kwargs) -> None:
    """emit_trace off the event loop: its sinks are blocking HTTP calls, up to
    5 s each, and the heartbeat must keep running (R12)."""
    await asyncio.to_thread(emit_trace, *args, **kwargs)


async def emit(
    pool: asyncpg.Pool,
    task_id: str,
    kind: int,
    status: str,
    detail: str = "",
    holder: str | None = None,
    pr_number: int | None = None,
) -> None:
    """Write the task state change and the event outbox row in ONE tx.

    Never publishes to JetStream directly — the relay does (Hard Rule 2).
    Review R20: with `holder` the row changes only while that worker holds
    the claim; otherwise ClaimLost is raised and the transaction — the event
    with it — is rolled back.
    """
    ev = event_pb2.AgentEvent(
        task_id=task_id,
        agent=ROLE,
        kind=kind,
        detail=detail,
        ts_unix=int(time.time()),
        pr_number=pr_number or 0,  # Q4
    )
    async with pool.acquire() as conn:
        async with conn.transaction():
            # R13: a failure's detail is its reason, recorded with the status
            sql = (
                "UPDATE tasks SET status=$2, updated_at=now(), failure_reason=CASE "
                "WHEN $2='failed' THEN $3 ELSE failure_reason END WHERE task_id=$1"
            )
            if holder is None:
                await conn.execute(sql, uuid.UUID(task_id), status, detail[:4000])
            else:  # R20: one statement decides
                won = await conn.fetchval(
                    sql + " AND status='claimed' AND claimed_by=$4 RETURNING 1",
                    uuid.UUID(task_id),
                    status,
                    detail[:4000],
                    holder,
                )
                if won is None:
                    raise delivery.ClaimLost(f"task {task_id}: {holder} no longer holds it")
            if pr_number:  # Q4, in the same transaction
                await conn.execute(
                    "UPDATE tasks SET pr_number=$2 WHERE task_id=$1", uuid.UUID(task_id), pr_number
                )
            await conn.execute(
                "INSERT INTO outbox(subject, msg_id, payload) VALUES($1, $2, $3)",
                "swarm.events.agent",
                str(uuid.uuid4()),
                ev.SerializeToString(),
            )


async def task_flow(pool: asyncpg.Pool, task: task_pb2.Task, holder: str | None = None):
    """(escalate, review) for one task — review R11, the opt-in v4.2 flow.

    With ROUTE_API_FALLBACK, RUBRIC_ENABLED and CODEX_REVIEW all unset this
    returns (False, None) without touching the database, and the task runs
    exactly as it did before. Otherwise: `escalate` is True for a swarm-hard
    task when ROUTE_API_FALLBACK=1; `review` is the pre-push review step
    when a flag asks for it on this task.
    """
    if not (escalation.enabled() or review_gate.RUBRIC_ENABLED or review_gate.CODEX_REVIEW):
        return False, None
    labels = await pool.fetchval(
        "SELECT labels FROM tasks WHERE task_id=$1", uuid.UUID(task.task_id)
    )
    hard = should_decompose(task.title, list(labels or []))
    can_escalate = escalation.enabled() and hard
    review = None
    if review_gate.wanted(hard):
        review = review_gate.ReviewGate(pool, task.task_id, hard, can_escalate, holder)
    return can_escalate, review


async def try_hand_off(pool: asyncpg.Pool, task: task_pb2.Task, err: Exception) -> bool:
    """True when a failure went to the escalation lane instead of failing (R11).

    Only an EscalationHandoff can — the sandbox raises one solely for a
    swarm-hard task with ROUTE_API_FALLBACK=1 — and only once per task: a
    refused hand-off returns False and the caller fails the task (FAILED,
    term(), then morning triage — R13).
    The hand-off itself is one transaction (agent/escalation.py).
    """
    if not isinstance(err, EscalationHandoff):
        return False
    handed = await escalation.hand_off(
        pool, task, str(err), err.failing_diff, err.gate_output, ROLE, holder=WORKER_ID
    )
    if not handed:
        log.error("task %s: escalation refused (already escalated once)", task.task_id)
        return False
    log.warning("task %s handed to the escalation lane: %s", task.task_id, err)
    await trace("escalated", task.task_id, ROLE, detail=str(err))
    return True


async def handle_task(
    pool: asyncpg.Pool,
    task: task_pb2.Task,
    budget: ValkeyBudget,
    heartbeat=None,
    holder: str | None = None,
) -> None:
    if why := repos.foreign(task):  # lane C: never on another repository's image
        raise PoisonError(why)
    # R11: decided on the task as ingested — before the context pack below
    # appends retrieved text to the title, which may itself contain the marker.
    escalate, review = await task_flow(pool, task, holder)
    hard = candidates.is_hard(task)  # Q14: before the context pack, as R11's decision
    if os.environ.get("CONTEXT_PACK", "") == "1":  # v4.1 T2.4 bounded RAG
        from agent.context_pack import build_context

        task.title += await build_context(pool, task.title, ROLE)
    # R12: the lock lives as long as the claim — TASK_CLAIM_STALE_S, extended
    # by the heartbeat — so a dead worker's lock never blocks a takeover.
    async with valkey_lock(f"task:{task.task_id}", ttl=delivery.TASK_CLAIM_STALE_S) as lock:
        if heartbeat is not None:
            heartbeat.hold(lock)
        # leased, short TTL, never persisted; a blocking HTTP call, off the loop
        secret = await asyncio.to_thread(lease_secret, "forgejo")
        # R11: with every opt-in flag off this is the call it always was.
        flow = {"review": review, "escalate": escalate} if (escalate or review) else {}
        try:
            # Q14: SPECULATIVE_CANDIDATES>1 on a swarm-hard task; else this same call
            result = await candidates.run(task, secret, budget=budget, hard=hard,
                                          runner=RUNNER or run_sandboxed_aider,
                                          **flow)  # fmt: skip
        except PoisonError as err:
            # Q3: a failed run's metrics too (under the claim); SWARM_ROUND_METRICS=0: not
            if err.result is not None and round_metrics_on():
                await record_metrics(pool, task.task_id, err.result, holder)
            raise
        pr = await open_pr(pool, task, result, secret, holder)  # Q4
        branch_detail = f"branch={task.branch or f'feature/{task.task_id}'}"
        if pr:
            branch_detail += f" pr=#{pr}"
        if holder is not None:
            # R20: the outcome first, under the claim guard; the metrics only
            # once it is this worker's to record
            await emit(
                pool,
                task.task_id,
                event_pb2.AgentEvent.PR_OPENED,
                status="done",
                detail=branch_detail,
                holder=holder,
                pr_number=pr,
            )
        await record_metrics(pool, task.task_id, result)  # v4.1 T2.1 quality metrics
        try:  # Q15: LESSONS_FROM_OUTCOMES=1 — a red-then-green task leaves one lesson
            await outcome_lessons.from_run(pool, task, result, ROLE)
        except Exception as err:  # noqa: BLE001 - a lesson never changes the task's outcome
            log.error("task %s: outcome lesson not written: %s", task.task_id, err)
        if holder is None:
            await emit(
                pool,
                task.task_id,
                event_pb2.AgentEvent.PR_OPENED,
                status="done",
                detail=branch_detail,
                pr_number=pr,
            )


_METRICS_SQL = (
    "UPDATE tasks SET first_pass_green=$2, repair_cycles=$3, "
    "gate_stage1_ms=$4, gate_stage2_ms=$5, tokens_spent=$6 WHERE task_id=$1"
)
_METRICS_HELD_SQL = (
    "UPDATE tasks SET first_pass_green=$2, repair_cycles=$3, "
    "gate_stage1_ms=$4, gate_stage2_ms=$5, tokens_spent=$6 WHERE task_id=$1 "
    "AND status='claimed' AND claimed_by=$7"
)
_CHANGE_SQL = (
    "UPDATE tasks SET changed_files=$2, changed_lines=$3, gate_types_ms=$4, "
    "protected_restored=$5, new_tests_fail_on_base=$6, blocked=$7 WHERE task_id=$1"
)
_CHANGE_HELD_SQL = (
    "UPDATE tasks SET changed_files=$2, changed_lines=$3, gate_types_ms=$4, "
    "protected_restored=$5, new_tests_fail_on_base=$6, blocked=$7 WHERE task_id=$1 "
    "AND status='claimed' AND claimed_by=$8"
)


async def record_metrics(pool, task_id: str, result, holder: str | None = None) -> None:
    """The run's quality columns. With `holder` (a failed run, before its
    outcome is written) only while that worker holds the claim (R20). The
    v4.1 statement is unchanged; Q3's columns follow in their own."""
    held = [holder] if holder is not None else []
    async with pool.acquire() as conn:
        await conn.execute(
            _METRICS_HELD_SQL if held else _METRICS_SQL,
            uuid.UUID(task_id),
            result.first_pass_green,
            result.repair_cycles,
            result.gate_stage1_ms,
            result.gate_stage2_ms,
            result.tokens_spent,
            *held,
        )
        if not round_metrics_on():  # Q16 (C47)
            return
        if result.check_output:  # P1
            await note(conn, task_id, "gate_output", result.check_output)
        # the code-quality round's columns (migration 014), in their own statement
        round_fields = (result.changed_files, result.gate_types_ms, result.new_tests_fail_on_base)
        if any(v is not None for v in round_fields) or result.blocked or result.protected_restored:
            await conn.execute(
                _CHANGE_HELD_SQL if held else _CHANGE_SQL,
                uuid.UUID(task_id),
                result.changed_files,
                result.changed_lines,
                result.gate_types_ms,
                result.protected_restored,
                result.new_tests_fail_on_base,
                result.blocked,
                *held,
            )


async def open_pr(pool, task, result, secret: str, holder: str | None = None) -> int | None:
    """Q4: the pull request for the pushed branch (agent/pull_requests.py), or
    None with SWARM_OPEN_PR=0. Not opened after the retries -> PoisonError
    `pr-not-opened` with the branch name (failed; morning triage). The run's
    metrics are recorded first, as for any failed run."""
    if not pull_requests.enabled():
        return None
    ext_id = await pool.fetchval("SELECT ext_id FROM tasks WHERE task_id=$1",
                                 uuid.UUID(task.task_id))  # fmt: skip
    sections = result.extra.get("pr_sections") if result.extra else None
    try:
        pr = await asyncio.to_thread(pull_requests.open_pull_request, secret, task, result,
                                     ext_id=ext_id, sections=sections)  # fmt: skip
    except pull_requests.PullRequestNotOpened as err:
        poison = PoisonError(f"pr-not-opened: {result.branch}: {err}")
        poison.result = result
        if round_metrics_on():
            await record_metrics(pool, task.task_id, result, holder)
        raise poison from err
    log.info("task %s: pull request #%s (%s)", task.task_id, pr["number"],
             "armed" if pr["armed"] else "not armed")  # fmt: skip
    return pr["number"]


async def task_created_at(pool: asyncpg.Pool, task_id: str) -> float:
    row = await pool.fetchrow(
        "SELECT extract(epoch FROM created_at) AS ts FROM tasks WHERE task_id=$1",
        uuid.UUID(task_id),
    )
    return float(row["ts"]) if row else time.time()


async def _stop(heartbeat) -> None:
    if heartbeat is not None:
        await heartbeat.stop()


async def claim_lost(pool, task: task_pb2.Task, heartbeat, holder: str | None = None) -> str:
    """Review R20: another worker holds the task now. This one writes nothing
    to the row, no event, and leaves the message alone (no ack, nak or term:
    it is the message the new holder works under); a `claim-lost` trace."""
    await _stop(heartbeat)
    holder = holder or (heartbeat.lost_to if heartbeat is not None else None)
    if holder is None:
        try:
            holder = await delivery.lost_to(pool, task.task_id, WORKER_ID)
        except Exception:  # noqa: BLE001 - only for the trace
            holder = None
    holder = holder or "another worker"
    log.error("task %s: claim lost to %s; nothing recorded", task.task_id, holder)
    await trace("claim-lost", task.task_id, ROLE, detail=f"claim lost to {holder}")
    return "claim-lost"


def _told(err: BaseException) -> str:
    """A transient failure in one line of words."""
    if isinstance(err, (BudgetExceeded, TimeoutError)):
        return str(err)
    return f"{type(err).__name__}: {err}"


_NOTES = {
    "last_error": "UPDATE tasks SET last_error=$2 WHERE task_id=$1 AND claimed_by=$3",
    "gate_output": "UPDATE tasks SET gate_output=$2 WHERE task_id=$1 AND claimed_by=$3",
}


async def note(pool, task_id: str, column: str, text: str) -> None:
    """P1: what `make status` shows of a task (migration 015), written only by the
    worker the row names (R20). Never changes an outcome."""
    try:
        await pool.execute(_NOTES[column], uuid.UUID(task_id), text, WORKER_ID)
    except Exception as err:  # noqa: BLE001 - a database without the migration
        log.warning("task %s: %s not noted: %s", task_id, column, err)


async def retry(pool: asyncpg.Pool, m, task: task_pb2.Task, err: BaseException, delivered: int,
                heartbeat: delivery.Heartbeat | None = None):  # fmt: skip
    """A transient failure: the row back to `pending` (only while this worker
    holds it), attempt + 1, a nak on the ladder and a `retry` trace (R12).
    The heartbeat (if any) stops once the row is recorded, before the nak.
    Review R20: when the reset finds the claim held by another worker,
    nothing else happens (claim_lost)."""
    detail = _told(err)
    log.warning("task %s transient failure: %s", task.task_id, detail)
    await note(pool, task.task_id, "last_error", detail[-1500:])
    try:
        reset = await pool.execute(
            "UPDATE tasks SET status='pending', attempt=attempt+1, claimed_by=NULL, "
            "heartbeat_at=NULL, updated_at=now() "
            "WHERE task_id=$1 AND status='claimed' AND claimed_by=$2",
            uuid.UUID(task.task_id),
            WORKER_ID,
        )
        if reset == "UPDATE 0":  # R22: not ours to reset — unless our own outcome is there
            holder = await delivery.holder_instead(pool, task.task_id, WORKER_ID)
            if holder is not None:
                return await claim_lost(pool, task, heartbeat, holder)
    except Exception as db_err:  # noqa: BLE001 - the nak still goes; a stale claim is taken over
        log.error("task %s: could not reset the row: %s", task.task_id, db_err)
    await _stop(heartbeat)
    await m.nak(delay=delivery.retry_delay(delivered))
    await trace("retry", task.task_id, ROLE, detail=detail)
    return "retry"


async def settle(pool: asyncpg.Pool, m, task: task_pb2.Task, budget, err, delivered: int,
                 heartbeat: delivery.Heartbeat | None = None) -> str:  # fmt: skip
    """The outcome of a claimed task -> row state, event, ack/nak/term, trace.

    Review R17: the heartbeat runs until the outcome is recorded on the row and
    stops before the message is acked, nak'd or terminated. Review R20: every
    outcome is written by one statement guarded by this worker's claim; a
    ClaimLost from it (or from handle_task's `done`) means claim_lost."""
    try:
        return await _settle(pool, m, task, budget, err, delivered, heartbeat)
    except delivery.ClaimLost:
        return await claim_lost(pool, task, heartbeat)


async def _settle(pool, m, task, budget, err, delivered, heartbeat) -> str:
    if isinstance(err, delivery.ClaimLost):
        raise err
    if err is None:  # handle_task recorded `done`
        await _stop(heartbeat)
        await m.ack()
        await trace(
            "done", task.task_id, ROLE, detail=task.title, tokens_spent=await budget.spent()
        )
        log.info("task %s done", task.task_id)
        return "done"
    if isinstance(err, SnowballError):
        # T5.3: expensive-failure circuit breaker; the reason is recorded so
        # morning triage sees the snowball explicitly.
        log.error("task %s snowballed: %s", task.task_id, err)
        await emit(
            pool,
            task.task_id,
            event_pb2.AgentEvent.FAILED,
            status="failed",
            detail=f"reason=snowball {err}",
            holder=WORKER_ID,
        )
        await _stop(heartbeat)
        await m.term()  # removed from the work queue; MSG_TERMINATED advisory
        await trace("failed", task.task_id, ROLE, detail=f"reason=snowball {err}")
        return "failed"
    if put_back := getattr(err, "put_back", None):  # lane B: a hosted engine cannot work now
        return await put_back(pool, m, task, heartbeat)
    if (
        model_turns.turns()
        and delivered >= delivery.MAX_DELIVER
        and not isinstance(err, PoisonError)
    ):
        # P1: nothing delivers it again; the row would stay `pending` until `make dlq`
        err = PoisonError(f"gave up after {delivered} deliveries, the last: {_told(err)}")
    if isinstance(err, PoisonError):
        if await try_hand_off(pool, task, err):
            await _stop(heartbeat)
            await m.ack()  # R11: on the escalation lane now
            return "escalated"
        log.error("task %s poisoned: %s", task.task_id, err)
        await emit(
            pool,
            task.task_id,
            event_pb2.AgentEvent.FAILED,
            status="failed",
            detail=str(err),
            holder=WORKER_ID,
        )
        await _stop(heartbeat)
        await m.term()  # removed from the work queue; MSG_TERMINATED advisory
        await trace("failed", task.task_id, ROLE, detail=str(err))
        return "failed"
    # BudgetExceeded, TimeoutError, and anything else (R12: no exception ends a worker)
    return await retry(pool, m, task, err, delivered, heartbeat)


async def process(pool: asyncpg.Pool, m) -> str:
    """One message from a task consumer, to its end: claim, work while
    beating, and the ack / nak / term that matches the outcome. Returns the
    outcome; never raises for an Exception (R12)."""
    task = task_pb2.Task.FromString(m.data)
    seq, delivered = delivery.info(m)
    try:
        claim = await claim_task(pool, task.task_id, seq)
    except asyncio.CancelledError:  # perhaps claimed already: give it back
        await give_back(pool, m, task, delivered)
        raise
    except Exception as err:  # noqa: BLE001 - the database is away: retry the message
        log.error("task %s: claim failed: %s", task.task_id, err)
        await m.nak(delay=delivery.retry_delay(delivered))
        return "retry"
    if not claim.won:
        outcome = await delivery.on_lost_claim(pool, m, task.task_id, seq, FINISHED)
        log.info("task %s: claim lost (%s)", task.task_id, outcome)
        return outcome

    # R17: beating starts at the claim — before the traces, which are HTTP
    heartbeat = await delivery.Heartbeat(pool, m, task.task_id, WORKER_ID).start()
    try:
        if claim.took_over:
            log.warning("took over task %s from %s", task.task_id, claim.previous_owner)
            await trace(
                "takeover", task.task_id, ROLE, detail=f"took over from {claim.previous_owner}"
            )
        log.info("claimed task %s (%s)", task.task_id, task.title)
        await trace("claimed", task.task_id, ROLE, detail=task.title)
    except asyncio.CancelledError:  # stopped between the claim and the work
        await heartbeat.stop()
        await give_back(pool, m, task, delivered)
        raise
    return await run_claimed(pool, m, task, delivered, heartbeat)


async def run_claimed(pool: asyncpg.Pool, m, task: task_pb2.Task, delivered: int,
                      heartbeat: delivery.Heartbeat | None = None) -> str:  # fmt: skip
    """Everything after a won claim, for `make agent` and `make graph` alike
    (review R14): the circuit breaker, handle_task (the opt-in task flow, the
    context pack, the lock, the lease, the sandbox, the quality, gate-timing
    and token columns), and the outcome's row state, event, trace and
    ack / nak / term (settle). Beats until the outcome is recorded;
    `heartbeat` is one the caller started at its claim.

    Review R20: the step runs as its own task, every command it starts in its
    own process group. A beat that finds the claim held by another worker
    cancels the step — its commands and their groups are killed, nothing
    further is pushed — and the outcome is claim_lost."""
    budget = ValkeyBudget(agent=ROLE, task_id=task.task_id, limit=task.budget_tokens)
    err = None
    if heartbeat is None:
        heartbeat = await delivery.Heartbeat(pool, m, task.task_id, WORKER_ID).start()

    async def step() -> None:
        labels = await pool.fetchval("SELECT labels FROM tasks WHERE task_id=$1",
                                     uuid.UUID(task.task_id))  # fmt: skip
        TASK_LABELS.set(tuple(labels or ()))  # Q6: for the sandbox (swarm-tests-change)
        since = await task_created_at(pool, task.task_id)
        if not model_turns.turns():
            breaker = CircuitBreaker(task.task_id, since)
            await breaker.check(time.time())  # T5.3: trip before spending
            await handle_task(pool, task, budget, heartbeat, holder=WORKER_ID)
            return
        # P1: the wall clock counts the work on the task, not its wait for the model
        breaker = CircuitBreaker(task.task_id, time.time() - await model_turns.worked(task.task_id))
        await breaker.check(time.time())
        started = time.monotonic()
        lost = False
        try:
            await handle_task(pool, task, budget, heartbeat, holder=WORKER_ID)
        except PutBack:  # A2: as if it had not been tried
            lost = True
            raise
        finally:
            await model_turns.add_worked(task.task_id,
                                         0.0 if lost else time.monotonic() - started)  # fmt: skip

    with own_process_groups():  # the step task inherits the setting
        running = asyncio.create_task(step())
    heartbeat.on_lost = running.cancel
    try:
        await running
    except asyncio.CancelledError:
        if heartbeat.lost and not _cancelling():
            return await claim_lost(pool, task, heartbeat)
        await heartbeat.stop()
        await give_back(pool, m, task, delivered)
        raise
    except Exception as caught:  # noqa: BLE001 - settle() maps every outcome
        err = caught
    except BaseException:
        # Stopped mid-task (Ctrl-C, SIGTERM): give the task back; the un-acked
        # message is redelivered after the ack wait and claimed again.
        running.cancel()
        await heartbeat.stop()
        await give_back(pool, m, task, delivered)
        raise
    finally:
        heartbeat.on_lost = None
    if heartbeat.lost and err is not None and not isinstance(err, delivery.ClaimLost):
        return await claim_lost(pool, task, heartbeat)  # the step failed because it was cut short
    try:
        return await settle(pool, m, task, budget, err, delivered, heartbeat)
    except asyncio.CancelledError:  # a no-op once the outcome is recorded
        await give_back(pool, m, task, delivered)
        raise
    finally:
        await heartbeat.stop()


def _cancelling() -> bool:
    """True when this task itself is being cancelled (a shutdown), not only
    the step it awaited."""
    current = asyncio.current_task()
    return bool(current and current.cancelling())


async def give_back(pool: asyncpg.Pool, m, task: task_pb2.Task, delivered: int) -> None:
    """release(), and P1 with MODEL_TURNS: a message on its last delivery comes to no
    worker again, so a task stopped while it held one gets a new message — an
    outbox row, as `make dlq-replay` writes — instead of staying `pending` for ever."""
    await release(pool, task.task_id)
    if not model_turns.turns() or delivered < delivery.MAX_DELIVER:
        return
    subject = repos.subject(task.role or ROLE, task.tier, task.queue)  # lane C: its own queue
    subject = engine_route.routed(subject, task)  # lane B: an engine lane's task stays there
    try:
        async with pool.acquire() as conn, conn.transaction():
            waits = await conn.fetchval(
                "SELECT 1 FROM tasks WHERE task_id=$1 AND status='pending' FOR UPDATE",
                uuid.UUID(task.task_id),
            )
            if waits:
                await conn.execute(
                    "INSERT INTO outbox(subject, msg_id, payload) VALUES($1, $2, $3)",
                    subject, f"again-{task.task_id}-{uuid.uuid4().hex[:8]}",
                    task.SerializeToString())  # fmt: skip
        if waits:
            await m.ack()  # the old one: no MAX_DELIVERIES advisory for a task that goes on
    except Exception as err:  # noqa: BLE001 - shutting down
        log.error("task %s: could not be queued again: %s", task.task_id, err)


async def release(pool: asyncpg.Pool, task_id: str) -> None:
    try:
        await pool.execute(
            "UPDATE tasks SET status='pending', claimed_by=NULL, heartbeat_at=NULL, "
            "updated_at=now() WHERE task_id=$1 AND status='claimed' AND claimed_by=$2",
            uuid.UUID(task_id),
            WORKER_ID,
        )
    except Exception as err:  # noqa: BLE001 - shutting down; a stale claim is taken over
        log.error("task %s: could not give the task back: %s", task_id, err)


async def consume(pool: asyncpg.Pool, m) -> str:
    """process(), and whatever escapes it (a failed ack, a database error while
    recording an outcome) is logged and the message nak'd — the loop goes on."""
    try:
        return await process(pool, m)
    except Exception as err:  # noqa: BLE001 - R12: no exception ends a worker
        log.exception("message dropped by an error: %s", err)
        try:
            await m.nak(delay=delivery.retry_delay(delivery.info(m)[1]))
        except Exception:  # noqa: BLE001
            pass
        return "error"


def refuse_unsealed_engine() -> None:
    """Q12: an engine that runs commands the model writes (mini-swe-agent,
    OpenHands) starts only in its sealed container, or with ENGINE_ON_HOST=1."""
    from agent import engines
    from agent.sandbox import ENGINE

    try:
        engines.check_host(ENGINE)
    except engines.EngineRefused as err:
        raise SystemExit(f"refusing to start: {err}") from err


def stop_on_sigterm(*more: signal.Signals) -> None:  # lane B: an engine lane has a terminal
    """SIGTERM (`docker stop`, `make down`, a rollout) cancels the worker as
    Ctrl-C does, so that a task it holds is given back; Python's default ends
    the process at once and leaves the claim to go stale."""
    task = asyncio.current_task()

    def stop() -> None:  # once: a second signal must not cut the giving back short
        if task is not None and not task.cancelling():
            task.cancel()

    for sig in (signal.SIGTERM, *more):
        asyncio.get_running_loop().add_signal_handler(sig, stop)


async def main() -> None:
    stop_on_sigterm()
    global ROLE
    logging.basicConfig(
        level=os.environ.get("LOG_LEVEL", "INFO"),
        format="%(asctime)s %(name)s %(levelname)s %(message)s",
    )
    log.info("worker %s starting (role=%s)", WORKER_ID, ROLE)
    reap_orphans()  # L1.6: workdirs left behind by a crashed or killed worker
    require_gate_tools()
    refuse_unsealed_engine()  # Q12
    warn_codex_egress()

    pool = await asyncpg.create_pool(DATABASE_URL, min_size=1, max_size=4)
    nc = await nats.connect(NATS_URL)
    js = nc.jetstream()

    # v4.1 T4.1 — register this node's capacity for tier-aware routing.
    from agent.capacity import register_node, serveable_tiers

    caps = await register_node(pool, WORKER_ID)
    tiers = (
        serveable_tiers(caps)
        if WORKER_TIERS == "auto"
        else [t.strip() for t in WORKER_TIERS.split(",") if t.strip()]
    )

    # One durable consumer per tier; "default" keeps the v4.0 subject.
    subs = await repos.subscriptions(js, tiers)  # lane C: a further repository's; else none
    for tier in tiers if not subs else []:
        if tier == "default":
            subs.append(await js.pull_subscribe(f"swarm.tasks.{ROLE}", durable=ROLE))
        else:
            subs.append(
                await js.pull_subscribe(f"swarm.tasks.{ROLE}.{tier}", durable=f"{ROLE}-{tier}")
            )
    log.info("subscribed tiers: %s", tiers)

    health = asyncio.create_task(serve_health(WORKER_ID, ROLE, pool))

    while True:  # event-driven pull, not fixed-interval poll
        await model_there.wait()  # A2: MODEL_WAIT=1, else at once
        msgs = []
        for sub in subs:
            try:
                msgs = await sub.fetch(1, timeout=FETCH_TIMEOUT_S // len(subs) or 1)
                if msgs:
                    break
            except NatsTimeoutError:
                continue  # nothing pending on this tier; try the next

        for m in msgs:
            ROLE = repos.role_of(getattr(m, "subject", ""), ROLE)  # lane C: one worker, four roles
            await consume(pool, m)

    health.cancel()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except asyncio.CancelledError:
        log.info("worker %s stopped", WORKER_ID)
