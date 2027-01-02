"""The runs of the hosted engines in the database: what each used, and the money.

`hosted_runs` has a row for every run. In `key` mode the row is written before the run
starts and holds the most it may cost (`reserved_usd`), in one transaction under a lock:
two lanes that start at the same moment see each other's reservation. When the run has
ended its cost takes the reservation's place. A run whose cost nobody knows — killed,
crashed, or its lane gone — keeps the whole reservation as its cost.

The turns, minutes and tokens one task may use are counted from here too: a task that is
given back and claimed again, by this lane or the next, goes on with what is left. A person
who queues it again (engine_route.counts_anew) gives it all of them again; its money is not
given again.
"""

from __future__ import annotations

import uuid
from decimal import Decimal

from agent.hosted import settings
from agent.hosted.errors import NoMoney, Refused

_LOCK = "SELECT pg_advisory_xact_lock(hashtext('hosted_runs.budget'))"
# `spent` is one number for finished, lost and running runs: the cost where it is known,
# else what was reserved. A run without an end after a day was lost with its lane: it is
# spent, and not `held` any more.
_SUMS = """
SELECT COALESCE(sum(COALESCE(cost_usd, reserved_usd)), 0) AS spent,
       COALESCE(sum(reserved_usd) FILTER (WHERE finished_at IS NULL
                AND started_at > now() - interval '1 day'), 0) AS held,
       COALESCE(sum(COALESCE(cost_usd, reserved_usd)) FILTER (WHERE task_id = $1), 0) AS by_task
FROM hosted_runs WHERE mode = 'key'
"""


async def totals(conn, task_id: uuid.UUID | None = None):
    """spent: by all runs, with what is held; held: the part of it that belongs to runs
    that are going on; by_task: the task's part."""
    return await conn.fetchrow(_SUMS, task_id)


async def used(conn, task_id: str) -> settings.Allowance:
    """What the task's runs have used since a person last queued it. A run without an end
    counts with what its lane noted last."""
    row = await conn.fetchrow(
        "SELECT COALESCE(sum(turns), 0) AS turns, "
        "COALESCE(sum(COALESCE(tokens_in, 0) + COALESCE(tokens_out, 0)), 0) AS tokens, "
        "COALESCE(sum(extract(epoch FROM "
        "COALESCE(finished_at, seen_at, started_at) - started_at)), 0) AS seconds "
        "FROM hosted_runs WHERE task_id = $1 AND counts", uuid.UUID(task_id))  # fmt: skip
    return settings.Allowance(int(row["turns"]), float(row["seconds"]), int(row["tokens"]))


async def written_for(conn, task_id: str, engine: str) -> tuple[Decimal, bool]:
    """(what the engine's runs that wrote for the task have cost, whether every one of them
    said so)."""
    row = await conn.fetchrow(
        "SELECT COALESCE(sum(cost_usd), 0) AS cost, count(*) = count(cost_usd) AS whole "
        "FROM hosted_runs WHERE task_id = $1 AND engine = $2 AND purpose IN ('write', 'repair')",
        uuid.UUID(task_id), engine)  # fmt: skip
    return row["cost"], row["whole"]


async def _room(conn, task_id: uuid.UUID | None) -> tuple[Decimal, str]:
    """(the most the next run may cost, the setting that says so). The lock is held."""
    budget, each = settings.budget_usd(), settings.task_usd()
    spent, held, by_task = await totals(conn, task_id)
    if each - by_task <= 0:
        raise Refused(
            f"HOSTED_TASK_USD: this task's runs have cost ${by_task:.2f} of the ${each:.2f} one "
            "task may cost (a run whose cost is not known counts with all it could have cost). "
            "Raise it in deploy/.env to go on"
        )
    # A task starts only when all it may cost is free; its later runs take what there is.
    need = Decimal("0.01") if by_task else each
    left = budget - spent
    if left < need:
        lasting = left + held < need
        raise NoMoney(
            f"HOSTED_BUDGET_USD: ${spent:.2f} of ${budget:.2f} is spent"
            + (f" or held by runs that are going on (${held:.2f})" if held else "")
            + f", and a task may cost ${each:.2f} (HOSTED_TASK_USD)"
            + (": raise it in deploy/.env to go on" if lasting else ""),
            lasting,
        )
    return min((each - by_task, "HOSTED_TASK_USD"), (left, "HOSTED_BUDGET_USD"))


async def check(conn) -> None:
    """NoMoney when a task that begins now could not be paid. Holds nothing."""
    await _room(conn, None)


async def begin(conn, *, engine: str, mode: str, purpose: str, task_id: str | None,
                model: str) -> tuple[int, Decimal | None, str]:  # fmt: skip
    """The run's row -> (its id, the most it may cost, the setting that says so); None and
    nothing in `login` mode."""
    task = uuid.UUID(task_id) if task_id else None
    async with conn.transaction():
        most, why = None, ""
        if mode == settings.KEY:
            await conn.execute(_LOCK)
            most, why = await _room(conn, task)
        run_id = await conn.fetchval(
            "INSERT INTO hosted_runs(engine, mode, purpose, task_id, model, reserved_usd) "
            "VALUES($1, $2, $3, $4, $5, $6) RETURNING run_id",
            engine, mode, purpose, task, model, most or Decimal(0))  # fmt: skip
    return run_id, most, why


async def note(conn, run_id: int, *, tokens_in: int, tokens_out: int, turns: int) -> None:
    """What a run that goes on has used so far: all that is left of it when its lane is
    killed."""
    await conn.execute(
        "UPDATE hosted_runs SET seen_at=now(), tokens_in=$2, tokens_out=$3, turns=$4 "
        "WHERE run_id=$1", run_id, tokens_in, tokens_out, turns)  # fmt: skip


async def end(conn, run_id: int, *, outcome: str, model: str = "", cost: Decimal | None = None,
              tokens_in: int = 0, tokens_out: int = 0, turns: int = 0) -> None:  # fmt: skip
    """The run is over. `cost` None: not known, so the reservation stays its cost."""
    await conn.execute(
        "UPDATE hosted_runs SET finished_at=now(), outcome=$2, cost_usd=$3, tokens_in=$4, "
        "tokens_out=$5, turns=$6, model=COALESCE(NULLIF($7, ''), model) WHERE run_id=$1",
        run_id, outcome, cost, tokens_in, tokens_out, turns, model)  # fmt: skip
