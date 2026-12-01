"""Speculative multi-candidate patches for one swarm-hard task (v4.1 T2.5 / B7;
code-quality round Q14).

    python scripts/speculative_patch.py <task_id>     (make speculative TASK=<id>)

The same function the worker calls (agent/candidates.py `run`): the budget
pre-check, then SPECULATIVE_CANDIDATES candidates (3 here when unset), each
through the whole sandbox flow in its own workspace, selection by
cross-testing, then the smaller change, then the lower token cost; only the
winner is pushed, on the task's own branch.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
import sys
import uuid

import asyncpg

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "agent", "gen"))

from swarm.v1 import task_pb2  # noqa: E402

from agent import candidates, sandbox  # noqa: E402
from agent.budget import ValkeyBudget  # noqa: E402
from agent.openbao import lease_secret  # noqa: E402

log = logging.getLogger("speculative")

DATABASE_URL = os.environ.get("DATABASE_URL", "postgres://postgres:dev@localhost:5432/swarm")
N_CANDIDATES = int(os.environ.get("SPECULATIVE_CANDIDATES") or 3)
APPROACH_HINTS = candidates.APPROACH_HINTS


def select_candidate(results: list[dict]) -> dict | None:
    """The v4.1 selection over summary rows: the cheapest green, None when all red.
    (The flow selects by cross-testing first: agent/candidates.py `select`.)"""
    green = [r for r in results if r.get("green")]
    if not green:
        return None
    return sorted(green, key=lambda r: r.get("tokens", 0))[0]


def budget_allows_fanout(spent: int, limit: int, n: int) -> bool:
    """The hard pre-check before fan-out (B7) — agent/candidates.py `budget_allows`."""
    return candidates.budget_allows(spent, limit, n)


async def run(task_id: str) -> int:
    pool = await asyncpg.create_pool(DATABASE_URL, min_size=1, max_size=2)
    row = await pool.fetchrow(
        "SELECT title, role, budget_tokens, labels FROM tasks WHERE task_id=$1",
        uuid.UUID(task_id),
    )
    if not row:
        raise SystemExit(f"unknown task {task_id}")
    task = task_pb2.Task(
        task_id=task_id,
        role=row["role"] or "backend",
        title=row["title"],
        branch=f"feature/{task_id}",
        budget_tokens=row["budget_tokens"],
    )
    sandbox.TASK_LABELS.set(tuple(row["labels"] or ()))
    budget = ValkeyBudget("speculative", task_id, row["budget_tokens"])
    secret = lease_secret("forgejo")
    try:
        result = await candidates.run(task, secret, budget=budget, hard=True, n=N_CANDIDATES)
    except sandbox.PoisonError as err:
        print(f"no green candidate: {str(err)[:500]}")
        return 1
    for line in result.extra.get("pr_sections", {}).get("Candidates", []):
        print(line)
    print(f"pushed {result.branch}")
    return 0


def main() -> None:
    logging.basicConfig(level="INFO")
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("task_id")
    sys.exit(asyncio.run(run(p.parse_args().task_id)))


if __name__ == "__main__":
    main()
