"""Where every pack stands: `make pack-status`, and its lines of `make status`.

    python -m agent.packs status [NAME …] [--wait SECONDS]

Reads the tables only; the pack runner keeps them up to date. `--wait` looks until the
runner has done something with the packs, or the time is over.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import time
from typing import Any

import asyncpg

from agent import repos

from .forge import active

DATABASE_URL = os.environ.get("DATABASE_URL", "postgres://postgres:dev@localhost:5432/swarm")
ACTIVE = ("running", "red", "held", "gate")  # a pack that has begun and is not passed
SIGNS = {"merged": "merged", "released": "out", "waiting": "waits", "red": "RED",
         "skipped": "skipped"}  # fmt: skip
RUNNER_DOWN = "the pack runner is not running, so no prompt is released: make start"


def _runner_down() -> bool:
    """scripts/lane_b_status.sh and pack.sh see the container; here only its state is known."""
    return os.environ.get("PACK_RUNNER") == "0"


def waits_for(packs: list, row) -> Any:
    """The pack of its program that is to be done before `row` starts; None: nothing is. One
    at a time, each on what the one before has merged. `packs`: the program, in its order."""
    before = True
    for other in packs:
        if other["pack_id"] == row["pack_id"]:
            before = False
        elif (before and other["status"] != "passed") or other["status"] in ACTIVE:
            return other
    return None


async def _rows(conn, names: list[str] | None = None) -> list[tuple]:
    """(the pack, what it waits for to start, its prompts)"""
    rows = await conn.fetch(
        "SELECT * FROM packs ORDER BY repo, program, number NULLS LAST, pack_id"
    )
    out = []
    for r in rows:
        if names and r["name"].lower() not in {n.lower() for n in names}:
            continue
        beside = [q for q in rows if (q["repo"], q["program"]) == (r["repo"], r["program"])]
        lines = await conn.fetch(
            "SELECT p.*, t.pr_number AS task_pr FROM pack_prompts p "
            "LEFT JOIN tasks t USING (task_id) WHERE pack_id=$1 ORDER BY position",
            r["pack_id"])  # fmt: skip
        out.append((r, waits_for(beside, r) if r["program"] else None, lines))
    return out


def _elsewhere(row) -> bool:
    """On a repository that is not served now: nothing of it goes on meanwhile."""
    return row["repo"] not in (repos.served() or [active()])


def _head(row, first, lines) -> str:
    """One line: the pack, how far it is, and what it waits for or stopped at."""
    merged = sum(p["status"] == "merged" for p in lines)
    count = sum(p["status"] != "skipped" for p in lines)
    where = f"{merged} of {count} merged"
    why = row["reason"] or ""
    go_on = f"make pack-continue PACK={row['name']}"
    issue = f"; issue #{row['issue']}" if row["issue"] else ""
    said = {
        "waiting": f"waits for the pack {first['name']}" if first else
                   f"nothing is before it any more; {go_on}",
        "running": why or "runs",
        "red": f"RED: {why}{issue}; {go_on}",
        "held": f"held: {why}; {go_on}",
        "gate": f"at its STOP gate, {why}{issue}; {go_on}",
        "passed": "done, its STOP gate is passed",
    }[row["status"]]  # fmt: skip
    if _elsewhere(row) and row["status"] != "passed":
        said = (f"stands still on {row['repo']}, the active repository is {active()} "
                "(make add-repo switches)")  # fmt: skip
    return f"{row['name']}: {where}; {said}"


async def brief(conn) -> list[str]:
    """For `make status`: a line for each pack that is not done."""
    found = [each for each in await _rows(conn) if each[0]["status"] != "passed"]
    if not found:
        return []
    out = ["", "packs"] + [f"  {_head(*each)}" for each in found]
    if _runner_down() and any(r["status"] == "running" and not _elsewhere(r) for r, *_ in found):
        out.append(f"  {RUNNER_DOWN}")
    return out


def _full(row, first, lines) -> list[str]:
    out = [_head(row, first, lines)]
    for p in lines:
        facts = []
        if p["engine"]:
            facts.append(f"engine {p['engine']}" + (f", {p['model']}" if p["model"] else ""))
        if p["issue"]:
            facts.append(f"issue #{p['issue']}")
        if p["task_id"]:
            facts.append(f"task {str(p['task_id'])[:8]}")
        if number := p["pr_number"] or p["task_pr"]:
            facts.append(f"pull request #{number}")
        if p["merged_sha"]:
            facts.append(p["merged_sha"][:10])
        if p["tries"] > 1:
            facts.append(f"try {p['tries']}")
        if p["reason"] and p["status"] in ("released", "red", "skipped"):
            facts.append(p["reason"])
        out.append(f"  {p['number']:<4} {SIGNS[p['status']]:<8} {p['title']}"
                   + (f"  ({'; '.join(facts)})" if facts else ""))  # fmt: skip
    for item in json.loads(row["checklist"]):
        sign = {"met": "[x]", "unmet": "[ ] NOT MET", "unknown": "[ ] NOT LOOKED AT",
                "person": "[ ] for a person"}[item["state"]]  # fmt: skip
        out.append(f"  {sign} {item['text']} — {item['said']}")
    return out


async def show(names: list[str], wait: float = 0) -> int:
    conn = await asyncpg.connect(DATABASE_URL)
    try:
        until = time.monotonic() + wait
        while True:
            found = await _rows(conn, names)
            fresh = any(r["status"] == "running" and r["reason"] in ("starts", "goes on")
                        and not _elsewhere(r)
                        for r, *_ in found)  # fmt: skip
            if not fresh or time.monotonic() >= until:
                break
            await asyncio.sleep(1)
    except asyncpg.UndefinedTableError:
        print("the database has no table of packs yet: make start")
        return 1
    finally:
        await conn.close()
    if not found:
        print(f"no pack {', '.join(names)}" if names else "no packs: make pack FILE=<a pack>")
        return 1 if names else 0
    for i, each in enumerate(found):
        print("\n".join(["", *_full(*each)] if i else _full(*each)))
    if _runner_down() and any(r["status"] == "running" and not _elsewhere(r) for r, *_ in found):
        print(f"\n{RUNNER_DOWN}")
    return 0


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="pack-status")
    parser.add_argument("names", nargs="*")
    parser.add_argument("--wait", type=float, default=0)
    args = parser.parse_args(argv)
    return asyncio.run(show(args.names, args.wait))
