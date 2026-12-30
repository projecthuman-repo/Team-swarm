#!/usr/bin/env python3
"""What the swarm knows of its tasks and pull requests (product round P1): the
second half of `make status`, and the list of `make results`. Runs in the agent
image, on the swarm's network, with the bot's token from OpenBao; reads only.

    swarm_status.py              tasks, open pull requests, what waits for a human
    swarm_status.py task <id>    one task with its gate summary (an id's beginning will do)
    swarm_status.py results      what was merged into integration
"""

from __future__ import annotations

import asyncio
import os
import re
import sys
import time

import asyncpg
import requests

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

URL = os.environ.get("FORGEJO_URL", "http://forgejo:3000").rstrip("/")
OWNER = os.environ.get("FORGEJO_OWNER", "swarm")
REPO = f"{OWNER}/{os.environ.get('FORGEJO_REPO', 'sandbox-repo')}"
DATABASE_URL = os.environ.get("DATABASE_URL", "postgres://postgres:dev@postgres:5432/swarm")
# Several repositories at once (lane C): "owner/name=key …", the first one first. A task
# without a note of its repository is the first one's
SERVED = [word.partition("=")[0] for word in os.environ.get("SWARM_REPOS", "").split()]
PAGE = 50
TASKS, PULLS, WAITS = 8, 6, 6  # on one screen
WIDTH = 110


class Forgejo:
    def __init__(self) -> None:
        from agent.openbao import lease_secret

        self.session = requests.Session()
        try:
            token = lease_secret("forgejo")
        except requests.RequestException as err:  # its development server forgets on a restart
            sys.exit(f"status: no token of the bot in OpenBao ({err}): make start puts it back")
        self.session.headers["Authorization"] = f"token {token}"

    def get(self, path: str, **params):
        resp = self.session.get(f"{URL}/api/v1/repos/{REPO}{path}", params=params, timeout=30)
        if resp.status_code == 404:
            return None
        resp.raise_for_status()
        return resp.json()

    def pages(self, path: str, **params) -> list[dict]:
        found, page = [], 1
        while more := self.get(path, limit=PAGE, page=page, **params):
            found += more
            if len(more) < PAGE:
                break
            page += 1
        return found


def cut(text: str, width: int = WIDTH) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= width else text[: width - 1] + "…"


def ago(seconds: float) -> str:
    seconds = max(0, int(seconds))
    for unit, size in (("d", 86400), ("h", 3600), ("min", 60)):
        if seconds >= size:
            return f"{seconds // size} {unit}"
    return f"{seconds} s"


def reason(text: str | None) -> str:
    """The failure in a line: what kind it was, and the last thing the check said."""
    text = (text or "").strip()
    if not text:
        return ""
    head = text.splitlines()[0]
    if "Last check output:" in text:
        output = text.split("Last check output:", 1)[1]
        said = [x.strip() for x in output.splitlines() if x.strip()]
        telling = [x for x in said if re.match(r"(E |FAILED|ERROR|error|.*\d+ failed)", x)]
        head = head.split(";")[0] + ": " + ((telling or said or [""])[-1])
    return head


def state(row, queue: list[str]) -> str:
    """The task's state in the words of the user guide."""
    task = str(row["task_id"])
    if row["status"] == "pending":
        return "to be retried" if row["attempt"] else "queued"
    if row["status"] == "claimed":
        waits = [i for i, ticket in enumerate(queue) if ticket.startswith(task)]
        turns = int(os.environ.get("MODEL_TURNS") or 1)
        return f"waits for the model ({waits[0]} before it)" if waits and waits[0] >= turns \
            else "at work"  # fmt: skip
    if row["status"] == "escalated":
        return "escalated"
    if row["status"] == "failed":
        return "declined" if row["blocked"] else "red"
    return "done"


async def turns() -> list[str]:
    """The tickets of the tasks at or before the model, in order."""
    try:
        from agent import budget
        from agent.model_turns import QUEUE

        return [t.decode() for t in await budget.client().lrange(QUEUE, 0, -1)]
    except Exception:  # noqa: BLE001 - without Valkey the state is only less exact
        return []


def pull_state(forgejo: Forgejo, pull: dict) -> str:
    """The check of an open pull request: green, red with its stage, or awaited."""
    branch = forgejo.get("/branches/integration") or {}
    required = branch.get("status_check_contexts") or []
    if not required:
        return "no check is required: a human merges"
    found = forgejo.get(f"/commits/{pull['head']['sha']}/statuses", limit=PAGE) or []
    found.sort(key=lambda s: -s["id"])  # their times are whole seconds: no order
    # an Actions job's context names its event, a pattern may stand for it
    fits = [_glob(c) for c in required]
    latest = next((s for s in found if any(f.fullmatch(s["context"]) for f in fits)), None)
    if latest is None:
        return f"waits for the check '{required[0]}'"
    words = {"success": "green", "failure": "red", "error": "red", "pending": "being checked"}
    said = words.get(latest["status"], latest["status"])
    judged = [r for r in forgejo.get(f"/pulls/{pull['number']}/reviews") or []
              if (r.get("user") or {}).get("login") == "swarm-checker"]  # fmt: skip
    if said == "red" and judged and judged[-1]["state"] == "REQUEST_CHANGES":
        return judged[-1]["body"].splitlines()[0].removeprefix("gates ")
    if said == "green" and judged and judged[-1]["state"] == "APPROVED":
        return "green; a human merges it: it changes what defines the checks, or is not armed"
    return said


def _glob(pattern: str) -> re.Pattern:
    return re.compile(re.escape(pattern).replace(r"\*", ".*"))


_COLUMNS = (
    "task_id, role, status, attempt, title, repo, branch, pr_number, blocked, repair_cycles, "
    "failure_reason, last_error, triage_issue, labels, ext_id, tokens_spent, changed_files, "
    "changed_lines, first_pass_green, gate_stage1_ms, gate_types_ms, gate_stage2_ms, gate_output, "
    "protected_restored, new_tests_fail_on_base, "
    "extract(epoch FROM created_at)::float8 AS created, "
    "extract(epoch FROM updated_at)::float8 AS updated"
)


_MINE = "lower(coalesce(repo, $1)) = lower($2)"


async def elsewhere(conn) -> None:
    """One line on the tasks of the other repositories, where one is under way or waits."""
    said = []
    others = {name.lower() for name in SERVED} - {REPO.lower()}
    for row in await conn.fetch(
        "SELECT coalesce(repo, $1) AS repo, "
        "count(*) FILTER (WHERE status IN ('pending','claimed')) AS works, "
        "count(*) FILTER (WHERE status IN ('failed','escalated')) AS waits "
        "FROM tasks GROUP BY 1 ORDER BY 1", SERVED[0]):  # fmt: skip
        # one that was taken out has nobody to work on it, and `make repos` does not list it
        if row["repo"].lower() not in others or not (row["works"] or row["waits"]):
            continue
        said.append(f"{row['repo'].split('/')[-1]} {row['works']} under way, "
                    f"{row['waits']} wait for a human")  # fmt: skip
    if said:
        print(f"other repositories: {'; '.join(said)}")


async def overview(conn, forgejo: Forgejo) -> None:
    # lane C: with several, the tasks of this one; with one, all there are, as before
    only, whose = (f" WHERE {_MINE}", (SERVED[0], REPO)) if len(SERVED) > 1 else ("", ())
    rows = await conn.fetch(
        f"SELECT {_COLUMNS} FROM tasks{only} ORDER BY "  # nosec B608 - constants only
        "(status IN ('pending','claimed','escalated')) DESC, created_at DESC "
        f"LIMIT ${len(whose) + 1}",
        *whose,
        TASKS,
    )
    total = await conn.fetchval(f"SELECT count(*) FROM tasks{only}", *whose)  # nosec B608
    queue, now = await turns(), time.time()
    opened = {p["number"]: p for p in forgejo.pages("/pulls", state="open")}
    print("tasks" if rows else 'tasks    none yet: make task TITLE="…"')
    for row in rows:
        said = state(row, queue)
        number = row["pr_number"]
        if said == "done" and number and (row["repo"] or REPO).lower() == REPO.lower():
            pull = opened.get(number) or forgejo.get(f"/pulls/{number}") or {}
            said = "merged" if pull.get("merged") else "in review" if number in opened else "closed"
        tries = row["attempt"] + 1 if row["status"] != "pending" else row["attempt"]
        since = row["created"] if said not in ("merged", "red", "declined") else row["updated"]
        line = (f"  {str(row['task_id'])[:8]}  {row['role']:<8} {said:<13} try {tries}  "
                f"{ago(now - since):>7}  {f'#{number}' if number else '':<5}")  # fmt: skip
        print(f"{line} {cut(row['title'], 50)}")
        why = reason(row["failure_reason"]) if row["status"] == "failed" else row["last_error"]
        if why and row["status"] in ("failed", "pending", "claimed"):
            print(f"            {cut(why, WIDTH - 12)}")
    if total > len(rows):
        print(f"  … and {total - len(rows)} older (make status TASK=<id>)")
    print("pull requests open" if opened else "pull requests open: none")
    checks = {number: pull_state(forgejo, pull) for number, pull in opened.items()}
    for number in sorted(opened, reverse=True)[:PULLS]:
        print(f"  #{number:<4} {cut(opened[number]['title'], 50):<50}  {cut(checks[number], 60)}")
    if len(opened) > PULLS:
        print(f"  … and {len(opened) - PULLS} more in Forgejo")
    waits = []
    for row in await conn.fetch(
        "SELECT task_id, status, blocked, triage_issue, attempt FROM tasks "  # nosec B608
        f"WHERE status IN ('failed', 'escalated'){only.replace('WHERE', 'AND')} "
        "AND coalesce(repo, '') NOT LIKE '% (deleted)' "  # scripts/repos.sh: nothing is left to do
        "ORDER BY updated_at DESC",
        *whose,
    ):
        short = str(row["task_id"])[:8]
        issue = f", issue #{row['triage_issue']}" if row["triage_issue"] else ""
        waits.append(f"task {short} is {state(row, queue)}: make status TASK={short}{issue}")
    red = [n for n, said in sorted(checks.items()) if said.startswith(("red", "green", "no check"))]
    if red:
        numbers = ", ".join(f"#{n}" for n in red[:10]) + (" …" if len(red) > 10 else "")
        waits.insert(0, f"{len(red)} pull request(s) Forgejo does not merge by itself: {numbers}")
    ahead = forgejo.get("/compare/main...integration") or {}
    # before the first merge there is only the swarm's own setup on it, nothing to look at
    if ahead.get("total_commits") and merged_pulls(forgejo):
        waits.insert(0, f"integration is {ahead['total_commits']} commit(s) ahead of main: "
                     "make results brings it home")  # fmt: skip
    print("waits for a human" if waits else "waits for a human: nothing")
    for line in waits[:WAITS]:
        print(f"  {cut(line)}")
    if len(waits) > WAITS:
        print(f"  … and {len(waits) - WAITS} more")
    if whose:
        await elsewhere(conn)


async def one(conn, forgejo: Forgejo, wanted: str) -> None:
    if not re.fullmatch(r"[0-9a-f-]{4,36}", wanted):
        sys.exit(f"status: TASK={wanted} is no task id")
    rows = await conn.fetch(
        f"SELECT {_COLUMNS} FROM tasks WHERE task_id::text LIKE $1 LIMIT 2",  # nosec B608
        wanted + "%")  # fmt: skip
    if len(rows) != 1:
        sys.exit(f"status: {'no task' if not rows else 'more than one task'} begins with {wanted}")
    row, now = rows[0], time.time()
    global REPO
    if len(SERVED) > 1:  # lane C: an id is enough; without a note it is the first one's
        whose = (row["repo"] or SERVED[0]).lower()
        REPO = next((name for name in SERVED if name.lower() == whose), REPO)
    print(f"task      {row['task_id']}  ({row['role']}, {row['repo'] or 'no repository noted'})")
    print(f"title     {cut(row['title'])}")
    pull = None
    if row["pr_number"] and (row["repo"] or REPO).lower() == REPO.lower():
        pull = forgejo.get(f"/pulls/{row['pr_number']}")
    said = state(row, await turns())
    if said == "done" and pull:
        said = "merged" if pull["merged"] else "in review" if pull["state"] == "open" else "closed"
    print(f"state     {said}, {ago(now - row['updated'])} ago; "
          f"given {ago(now - row['created'])} ago")  # fmt: skip
    if row["attempt"]:
        print(f"          {row['attempt']} attempt(s) given back")
    if row["last_error"]:
        print(f"          the last one: {cut(row['last_error'])}")
    if row["pr_number"]:
        said = "" if pull is None or pull["state"] != "open" else pull_state(forgejo, pull)
        print(f"pull      #{row['pr_number']} {said}")
        if pull:
            print(f"          {pull['html_url']}")
    if row["changed_files"] is not None:
        print(f"change    {row['changed_files']} file(s), {row['changed_lines']} line(s)")
    ran = [f"{name} {ms / 1000:.0f} s" for name, ms in
           (("fast", row["gate_stage1_ms"]), ("types", row["gate_types_ms"]),
            ("full", row["gate_stage2_ms"])) if ms is not None]  # fmt: skip
    if row["first_pass_green"] is not None:
        first = "green" if row["first_pass_green"] else "red"
        took = f" ({', '.join(ran)})" if ran else ""
        print(f"gate      first try {first}{took}, {row['repair_cycles']} repair(s)")
    if row["protected_restored"]:
        print(f"          {row['protected_restored']} protected file(s) put back as they were")
    if row["failure_reason"]:
        print(f"reason    {cut(reason(row['failure_reason']))}")
    if row["triage_issue"]:
        print(f"issue     #{row['triage_issue']} (needs-human)")
    output = row["gate_output"] or (row["failure_reason"] or "").partition("Last check output:")[2]
    if output.strip():
        print("the gate's last words")
        for line in output.strip().splitlines()[-25:]:
            print(f"  | {line[:WIDTH]}")


def merged_pulls(forgejo: Forgejo) -> list[dict]:
    return [p for p in forgejo.pages("/pulls", state="closed")
            if p["merged"] and p["base"]["ref"] == "integration"]  # fmt: skip


def checking(forgejo: Forgejo) -> str:
    """The open pull requests a job of this machine's check runs or waits for: `#3, #4`.
    One without a status has no job (`[skip ci]`, another base when it was opened)."""
    from scripts.render_gates import CONTEXT

    branch = forgejo.get("/branches/integration") or {}
    if CONTEXT not in (branch.get("status_check_contexts") or []):
        return ""  # none, or a runner elsewhere: it goes on without us
    waits = [p["number"] for p in forgejo.pages("/pulls", state="open")
             if p["base"]["ref"] == "integration"
             and pull_state(forgejo, p) == "being checked"]  # fmt: skip
    return ", ".join(f"#{n}" for n in sorted(waits))


async def results(conn, forgejo: Forgejo) -> None:
    merged = merged_pulls(forgejo)
    if not merged:
        print("nothing was merged into integration yet")
        return
    print(f"merged into integration of {REPO}")
    for pull in sorted(merged, key=lambda p: p["merged_at"]):
        task = await conn.fetchval("SELECT task_id FROM tasks WHERE branch=$1", pull["head"]["ref"])
        print(f"  #{pull['number']:<4} {pull['merged_at'][:16].replace('T', ' ')}  "
              f"{str(task)[:8] if task else '-':<8}  {cut(pull['title'], 70)}")  # fmt: skip


async def main(argv: list[str]) -> int:
    conn = await asyncpg.connect(DATABASE_URL)
    try:
        match argv:
            case []:
                await overview(conn, Forgejo())
            case ["task", wanted]:
                await one(conn, Forgejo(), wanted)
            case ["checking"]:
                print(checking(Forgejo()), end="")
            case ["results"]:
                await results(conn, Forgejo())
            case _:
                sys.exit(__doc__)
    finally:
        await conn.close()
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main(sys.argv[1:])))
