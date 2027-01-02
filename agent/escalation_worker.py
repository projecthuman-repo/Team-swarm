"""Escalation lane worker (review R11; v4.2 T7.7) — HOST-RUN, opt-in.

    ROUTE_API_FALLBACK=1 make escalation      # uv sync --group agent --extra escalation

Never part of a sealed agent container and never baked into an image: it
needs Anthropic egress (Hard Rule 1 keeps agents off the internet) and the
Claude Agent SDK's wheel bundles a CLI under commercial terms, which no
image closure may contain (conventions/licensing.md).

One task at a time, from the durable consumer `escalation` on
`swarm.tasks.escalation`:

  1. claim it by compare-and-set (escalated -> claimed, or a stale claim of
     a lane that stopped beating — review R12) and beat until the outcome
     is recorded (agent/delivery.py);
  2. read the failing diff and the gate output the normal path stored;
  3. escalate() -> a patch (the key is an OpenBao lease);
  4. apply it to a fresh clone of the base branch and run the same
     two-stage gate (sandbox.run_escalated_patch);
  5. green: push feature/<task_id> and emit PR_OPENED exactly as the normal
     path does, marked escalated in the event and the trace (the task row
     already carries escalated_at);
     anything else — the patch does not apply, the gate is red or times
     out, the SDK is not installed or fails, a key lease fails — FAILED
     with the reason (status `failed`, the event, `escalations.outcome`)
     and term(); nothing is pushed. A terminated message leaves the work
     queue and does not reach SWARM_DLQ.

There is no second escalation: a task reaches this lane at most once
(agent/escalation.py), and this worker never hands anything back.

The gate executes model-written code. Review R15: by default it runs sealed
in a container from the agent image (agent/sealed_gate.py) — no network,
read-only, no capabilities, the clone its only writable mount — and the lane
refuses to start without a runtime and that image. ESCALATION_GATE=host
keeps the gate on this host (without the swarm's secrets and service
addresses, the token not in its clone, each check in its own process group)
for a host where that is acceptable; the lane then logs that it is not
sealed.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
import sys
import uuid

import asyncpg
import nats
from nats.errors import TimeoutError as NatsTimeoutError

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "gen"))

from swarm.v1 import event_pb2, task_pb2  # noqa: E402

from agent import delivery, escalation, pull_requests, repos, sealed_gate  # noqa: E402
from agent.agent_worker import (  # noqa: E402
    DATABASE_URL,
    NATS_URL,
    require_gate_tools,
    round_metrics_on,
)
from agent.escalation_claude import EscalationUnavailable, escalate  # noqa: E402
from agent.openbao import lease_secret  # noqa: E402
from agent.sandbox import (  # noqa: E402
    TASK_LABELS,
    BlockedError,
    PoisonError,
    _run,
    extract_patch,
    own_process_groups,
    run_escalated_patch,
)
from agent.tracing import emit_trace  # noqa: E402

log = logging.getLogger("escalation")

ROLE = "escalation"
WORKER_ID = f"{ROLE}-{uuid.uuid4().hex[:8]}"
FETCH_TIMEOUT_S = int(os.environ.get("FETCH_TIMEOUT_S", "30"))


async def emit(
    pool,
    task_id: str,
    kind: int,
    status: str,
    detail: str,
    holder: str | None = None,
    outcome: str | None = None,
    pr_number: int | None = None,
    blocked: bool = False,
) -> None:
    """State change + outbox event in one transaction (Hard Rule 2), with
    this lane as the event's agent. Review R20: with `holder` only while that
    lane holds the claim (else ClaimLost, nothing written); `outcome` is the
    escalation's record, written in the same transaction; `blocked` (Q16 C11)
    marks the task's row as the worker does for SWARM_BLOCKED.md."""
    import time

    ev = event_pb2.AgentEvent(
        task_id=task_id, agent=ROLE, kind=kind, detail=detail[:2000], ts_unix=int(time.time()),
        pr_number=pr_number or 0,
    )  # fmt: skip
    async with pool.acquire() as conn:
        async with conn.transaction():
            # R13: a failure's detail is its reason, recorded with the status
            sql = (
                "UPDATE tasks SET status=$2, updated_at=now(), failure_reason=CASE "
                "WHEN $2='failed' THEN $3 ELSE failure_reason END WHERE task_id=$1"
            )
            if holder is None:
                await conn.execute(sql, uuid.UUID(task_id), status, detail[:4000])
            else:
                won = await conn.fetchval(
                    sql + " AND status='claimed' AND claimed_by=$4 RETURNING 1",
                    uuid.UUID(task_id),
                    status,
                    detail[:4000],
                    holder,
                )
                if won is None:
                    raise delivery.ClaimLost(f"task {task_id}: {holder} no longer holds it")
            if blocked:  # Q16 (C11), in the same transaction
                await conn.execute("UPDATE tasks SET blocked=true WHERE task_id=$1",
                                   uuid.UUID(task_id))  # fmt: skip
            if pr_number:  # Q4, in the same transaction
                await conn.execute(
                    "UPDATE tasks SET pr_number=$2 WHERE task_id=$1", uuid.UUID(task_id), pr_number
                )
            if outcome is not None:
                await conn.execute(
                    "UPDATE escalations SET outcome=$2, finished_at=now() WHERE task_id=$1",
                    uuid.UUID(task_id),
                    outcome.replace("\x00", "")[:2000],
                )
            await conn.execute(
                "INSERT INTO outbox(subject, msg_id, payload) VALUES($1, $2, $3)",
                "swarm.events.agent",
                str(uuid.uuid4()),
                ev.SerializeToString(),
            )


async def open_pr(pool, task, result, secret) -> int | None:
    """Q4: the pull request for the pushed branch (agent/pull_requests.py),
    or None with SWARM_OPEN_PR=0. Not opened -> PoisonError `pr-not-opened`."""
    if not pull_requests.enabled():
        return None
    ext_id = await pool.fetchval("SELECT ext_id FROM tasks WHERE task_id=$1",
                                 uuid.UUID(task.task_id))  # fmt: skip
    sections = (getattr(result, "extra", None) or {}).get("pr_sections")  # lane B: B3
    more = {"sections": sections} if sections else {}
    try:
        pr = await asyncio.to_thread(pull_requests.open_pull_request, secret, task, result,
                                     ext_id=ext_id, **more)  # fmt: skip
    except pull_requests.PullRequestNotOpened as err:
        raise PoisonError(f"pr-not-opened: {result.branch}: {err}") from err
    return pr["number"]


async def handle(pool, task, escalate_fn=escalate, lease=lease_secret, holder=None) -> bool:
    """Run one claimed escalation to its end. True = PR path, False = failed.

    Never raises for a task-level failure: every outcome is recorded on the
    task row, in `escalations` and as an outbox event.
    """
    try:
        row = await pool.fetchrow(
            "SELECT failing_diff, gate_output FROM escalations WHERE task_id=$1",
            uuid.UUID(task.task_id),
        )
        if row is None:
            raise PoisonError("no escalation record for this task")
        if why := repos.foreign(task):  # lane C
            raise PoisonError(why)
        labels = await pool.fetchval("SELECT labels FROM tasks WHERE task_id=$1",
                                     uuid.UUID(task.task_id))  # fmt: skip
        TASK_LABELS.set(tuple(labels or ()))  # Q16 (C11): Q6/Q7 read them, as in the worker
        try:
            reply = await escalate_fn(task.title, row["failing_diff"], row["gate_output"])
        except EscalationUnavailable as err:
            raise PoisonError(f"escalation unavailable: {err}") from err
        try:
            secret = await asyncio.to_thread(lease, "forgejo")  # blocking HTTP
        except Exception as err:  # noqa: BLE001 - any lease failure is the failure reason
            raise PoisonError(f"could not lease the Forgejo token: {err}") from err
        try:
            result = await run_escalated_patch(task, secret, extract_patch(reply))
        except Exception:
            # it was paid for (lane G, A-5): whoever looks into the failure can read it
            log.warning("task %s: the refused answer was:\n%s", task.task_id, reply[:20000])
            raise
        pr = await open_pr(pool, task, result, secret)  # Q4
    except Exception as err:  # noqa: BLE001 - whatever went wrong, the task must not
        # stay `claimed` with no record: the lane has no retry, so every failure
        # ends here, as FAILED with its reason.
        detail = str(err) if isinstance(err, PoisonError) else f"{type(err).__name__}: {err}"
        reason = f"reason=escalation-failed {detail}"
        log.error("task %s: %s", task.task_id, reason)
        blocked = isinstance(err, BlockedError) and round_metrics_on()  # Q16 (C11)
        await emit(pool, task.task_id, event_pb2.AgentEvent.FAILED, "failed", reason,
                   holder=holder, outcome=detail, blocked=blocked)  # fmt: skip
        await trace("failed", task.task_id, ROLE, detail=reason)
        return False

    detail = f"branch={result.branch} escalated=1" + (f" pr=#{pr}" if pr else "")
    await emit(pool, task.task_id, event_pb2.AgentEvent.PR_OPENED, "done", detail,
               holder=holder, outcome="pr_opened", pr_number=pr)  # fmt: skip
    if not round_metrics_on():  # Q16 (C47): the statement before the round
        await pool.execute(
            "UPDATE tasks SET gate_stage1_ms=$2, gate_stage2_ms=$3 WHERE task_id=$1",
            uuid.UUID(task.task_id),
            result.gate_stage1_ms,
            result.gate_stage2_ms,
        )
    else:
        await pool.execute(
            "UPDATE tasks SET gate_stage1_ms=$2, gate_stage2_ms=$3, changed_files=$4, "
            "changed_lines=$5, gate_types_ms=$6, protected_restored=$7, "
            "new_tests_fail_on_base=$8 WHERE task_id=$1",
            uuid.UUID(task.task_id),
            result.gate_stage1_ms,
            result.gate_stage2_ms,
            result.changed_files,
            result.changed_lines,
            result.gate_types_ms,
            result.protected_restored,  # Q16 (C11)
            result.new_tests_fail_on_base,
        )
    await trace("done", task.task_id, ROLE, detail=f"escalated {task.title}")
    log.info("task %s done (escalated)", task.task_id)
    return True


# Review R12: on the lane's consumer a message for a task in one of these
# states is a duplicate (`pending`: replayed to its role after a failure).
FINISHED = {"done", "failed", "pending"}


async def trace(*args, **kwargs) -> None:
    """emit_trace off the event loop (blocking HTTP sinks; R12)."""
    await asyncio.to_thread(emit_trace, *args, **kwargs)


async def process(pool, m, escalate_fn=escalate, lease=lease_secret) -> bool | None:
    """One message from the escalation consumer, to its end.

    None: not ours (another lane holds the task, or it is finished) — acked,
    or nak'd when acking could delete a live holder's message (R12).
    True: PR path — acked. False: failed — term(), no redelivery; the record
    is the FAILED event and `escalations.outcome`.
    """
    task = task_pb2.Task.FromString(m.data)
    seq, delivered = delivery.info(m)
    claim = await escalation.claim_task(pool, task.task_id, WORKER_ID, seq)
    if not claim.won:
        outcome = await delivery.on_lost_claim(pool, m, task.task_id, seq, FINISHED)
        log.info("escalated task %s: claim lost (%s)", task.task_id, outcome)
        return None
    # R17: beating starts at the claim — before the traces, which are HTTP
    heartbeat = await delivery.Heartbeat(pool, m, task.task_id, WORKER_ID).start()
    if claim.took_over:
        log.warning("took over escalated task %s from %s", task.task_id, claim.previous_owner)
        await trace("takeover", task.task_id, ROLE, detail=f"took over from {claim.previous_owner}")
    log.info("claimed escalated task %s (%s)", task.task_id, task.title)
    await trace("claimed", task.task_id, ROLE, detail=f"escalated {task.title}")
    # R20: the step runs as its own task, its commands in their own process
    # groups; a beat that finds another lane holds the claim cancels it
    with own_process_groups():
        running = asyncio.create_task(handle(pool, task, escalate_fn, lease, WORKER_ID))
    heartbeat.on_lost = running.cancel
    try:
        ok = await running
    except delivery.ClaimLost:
        return await lane_claim_lost(pool, task, heartbeat)
    except asyncio.CancelledError:
        if heartbeat.lost and not _cancelling():
            return await lane_claim_lost(pool, task, heartbeat)
        await heartbeat.stop()
        await escalation.release(pool, task.task_id, WORKER_ID)
        log.warning("task %s released: the lane was stopped mid-escalation", task.task_id)
        raise
    except Exception as err:  # noqa: BLE001 - handle() records task failures; this is
        # the lane's own trouble (the database while recording): give the task
        # back to the lane and retry the message on the ladder (R12).
        try:
            await heartbeat.stop()
        except asyncio.CancelledError:  # stopped just now: give it back all the same
            await escalation.release(pool, task.task_id, WORKER_ID)
            raise
        if not await escalation.release(pool, task.task_id, WORKER_ID, attempt=True):
            # R22: not ours to give back — another lane took the task over
            holder = await delivery.holder_instead(pool, task.task_id, WORKER_ID)
            if holder is not None:
                return await lane_claim_lost(pool, task, heartbeat, holder)
        log.error("escalated task %s: %s: %s — retrying", task.task_id, type(err).__name__, err)
        await trace("retry", task.task_id, ROLE, detail=f"{type(err).__name__}: {err}")
        await m.nak(delay=delivery.retry_delay(delivered))
        return None
    except BaseException:
        # Stopped mid-task (Ctrl-C, SIGTERM -> CancelledError): handle() records
        # every failure, so this is not one. Give the task back; the un-acked
        # message is redelivered and the next lane claims it.
        await heartbeat.stop()
        await escalation.release(pool, task.task_id, WORKER_ID)
        log.warning("task %s released: the lane was stopped mid-escalation", task.task_id)
        raise
    finally:
        heartbeat.on_lost = None
    await heartbeat.stop()
    if ok:
        await m.ack()
        return True
    await m.term()
    return False


async def lane_claim_lost(pool, task, heartbeat, holder: str | None = None) -> None:
    """Review R20: another lane holds the task — nothing recorded, the message
    left alone, a `claim-lost` trace."""
    await heartbeat.stop()
    holder = holder or heartbeat.lost_to
    if holder is None:
        try:
            holder = await delivery.lost_to(pool, task.task_id, WORKER_ID)
        except Exception:  # noqa: BLE001 - only for the trace
            holder = None
    holder = holder or "another lane"
    log.error("escalated task %s: claim lost to %s; nothing recorded", task.task_id, holder)
    await trace("claim-lost", task.task_id, ROLE, detail=f"claim lost to {holder}")
    return None


def _cancelling() -> bool:
    current = asyncio.current_task()
    return bool(current and current.cancelling())


async def consume(pool, m) -> bool | None:
    """process(), and nothing that escapes it ends the lane (R12)."""
    try:
        return await process(pool, m)
    except Exception as err:  # noqa: BLE001
        log.exception("escalation message dropped by an error: %s", err)
        try:
            await m.nak(delay=delivery.retry_delay(delivery.info(m)[1]))
        except Exception:  # noqa: BLE001
            pass
        return None


async def check_gate() -> None:
    """Refuse to start without the sealed gate (review R15): ESCALATION_GATE=
    container (the default) needs a container runtime and the gate image;
    ESCALATION_GATE=host needs the gate's tools here, and says the gate is
    not sealed."""
    try:
        gate_mode = sealed_gate.mode()
        if gate_mode == "container":
            why = await sealed_gate.ready(_run)
            if why:
                raise sealed_gate.GateUnavailable(why)
            log.info("the gate runs sealed in a container (%s)", sealed_gate.image())
            return
    except sealed_gate.GateUnavailable as err:
        raise SystemExit(
            f"the escalation lane refuses to start: {err}. Nothing was consumed. "
            "ESCALATION_GATE=host runs the gate on this host instead (not sealed)."
        ) from err
    require_gate_tools()
    log.warning(
        "ESCALATION_GATE=host: the gate is NOT sealed — model-written code runs on this "
        "host as this user, with its network (each check in its own process group)"
    )


async def main(once: bool = False) -> int:
    logging.basicConfig(
        level=os.environ.get("LOG_LEVEL", "INFO"),
        format="%(asctime)s %(name)s %(levelname)s %(message)s",
    )
    if not escalation.enabled():
        raise SystemExit(
            "ROUTE_API_FALLBACK is not 1: the escalation lane is opt-in and off by default "
            "(INV-027). Nothing was consumed."
        )
    await check_gate()
    log.info("escalation lane %s starting (host-run)", WORKER_ID)

    pool = await asyncpg.create_pool(DATABASE_URL, min_size=1, max_size=2)
    nc = await nats.connect(NATS_URL)
    js = nc.jetstream()
    subs = await repos.subscriptions(js, ["default"], ["escalation"])  # lane C; else none
    sub = (
        subs[0]
        if subs
        else (await js.pull_subscribe(escalation.SUBJECT, durable=escalation.DURABLE))
    )

    while True:
        try:
            msgs = await sub.fetch(1, timeout=FETCH_TIMEOUT_S)
        except NatsTimeoutError:
            if once:
                log.error("no escalation arrived within %ss", FETCH_TIMEOUT_S)
                return 1
            continue
        for m in msgs:
            outcome = await consume(pool, m)
            if once and outcome is not None:
                return 0 if outcome else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--once", action="store_true", help="handle one escalation and exit")
    sys.exit(asyncio.run(main(once=parser.parse_args().once)))
