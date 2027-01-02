"""What the local check (agent/ci_checker.py) does with named tests and gates (lane B,
row B3).

  a pull request of the bot from `feature/<task_id>`: what its task's prompt names is read
  from the database, never from the pull request. A task without a pack, a branch that is
  no task's, a person's pull request, a database from before there were packs: judged as
  before. A database that does not answer: not checked.

  POST /accept {"tests", "gates", "allow_missing_gates", "since"}: the tip of `integration`
  through the same sandbox — its own profile, the fast stage on what changed since the
  commit `since` —, then the names. Answered line by line like /check, the last line
  `result: {"green", "stage", "acceptance", "commit"}`. No pull request is touched.

The names are looked at in the sandbox, after its other checks, and mean what they mean in
the agents' gate: the settings of that one go with them, and what it has beside the
sandbox's own checks runs there too. `checker` is the module
agent.ci_checker, as it runs: it is `__main__` there, and a second copy of it would have
another lock.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import subprocess
import tempfile
import time

from agent import acceptance
from agent.checks_profile import PATH as PROFILE

log = logging.getLogger("ci-checker")

DATABASE_URL = "postgres://postgres:dev@postgres:5432/swarm"  # as scripts/swarm_status.py
DATABASE_WAIT_S = 120
MAX_BODY = 256 * 1024
MAX_NAMES = 500
MAX_NAME = 500
CALLER_S = 60  # for one read from the caller, or one write to it: the others wait meanwhile
_TASK_BRANCH = re.compile(r"feature/([0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})")
_COMMIT = re.compile(r"[0-9a-f]{40}(?:[0-9a-f]{24})?")
NAMES = ("tests", "gates", "allow_missing_gates")


# --- a pull request ------------------------------------------------------------------------


def held_to(pull: dict, checker, say) -> dict | None:
    """What the task of this pull request is held to, or None."""
    # `ref` is refs/pull/<n>/head once the branch is gone; `label` keeps the branch's name
    found = (_TASK_BRANCH.fullmatch(str(pull["head"].get(k) or "")) for k in ("ref", "label"))
    task_id = next((m for m in found if m), None)
    if not acceptance.enabled() or not task_id or pull["user"]["login"] != checker.BOT:
        return None
    branch, task = task_id[0], _task(task_id[1], checker, say)
    names = acceptance.wanted(task) if task is not None else None
    if names is None:
        return None
    pack, repository = task.pack, task.pack.repository or checker.REPO
    if (task.branch or branch) != branch or repository.lower() != checker.REPO.lower():
        raise checker.NotChecked(f"task {task.task_id} is for {task.branch or branch} in "
                                 f"{repository}, this is {branch} in {checker.REPO}")  # fmt: skip
    say(f"held to {len(names['tests'])} tests and {len(names['gates'])} gates that prompt "
        f"{pack.prompt} of {pack.pack} names")  # fmt: skip
    return names


def _task(task_id: str, checker, say):
    """The task as it was published, or None: the database knows of no such task."""
    import asyncpg

    from agent.gen.swarm.v1 import task_pb2

    async def read() -> bytes | None:
        conn = await asyncpg.connect(os.environ.get("DATABASE_URL") or DATABASE_URL, timeout=10)
        try:
            return await conn.fetchval("SELECT payload FROM tasks WHERE task_id = $1::uuid",
                                       task_id, timeout=10)  # fmt: skip
        finally:
            await conn.close(timeout=5)

    deadline = time.monotonic() + DATABASE_WAIT_S
    while True:
        try:
            payload = asyncio.run(read())
            return task_pb2.Task.FromString(payload) if payload else None
        except (asyncpg.UndefinedTableError, asyncpg.UndefinedColumnError):
            return None  # a database from before tasks kept what was published
        except (OSError, TimeoutError, asyncpg.PostgresError, asyncpg.InterfaceError) as err:
            why = f"{type(err).__name__}: {err}"
        if time.monotonic() > deadline:
            raise checker.NotChecked("the database does not say what this pull request is held "
                                     f"to ({why}): make start")  # fmt: skip
        say("waiting for the database")
        time.sleep(5)


def judged(checker, bundle: dict, names: dict | None, say) -> dict:
    """The sandbox's result; with `names`, green only when it answers every one."""
    if names is None:
        return checker.in_the_sandbox(bundle, say)
    accept = acceptance.with_agents_gate(names)
    result = checker.in_the_sandbox({**bundle, "accept": accept}, say)
    if not result["green"] and not result.get("acceptance"):
        return result  # red before the names were looked at
    try:
        result["acceptance"] = acceptance.checked(result.get("acceptance"), names)
    except ValueError as err:
        return {**result, "green": False, "stage": "acceptance", "acceptance": [],
                "failed": [f"the sandbox does not answer for the named tests and gates ({err}): "
                           "its image is older than the checker's"]}  # fmt: skip
    if not all(r["ok"] for r in result["acceptance"]):
        result["green"] = False
    return result


def listed(result: dict) -> str:
    """The names in a review, or ""."""
    found = acceptance.lines(result.get("acceptance") or [])
    return "\n\n" + "\n".join([f"{acceptance.TITLE}:", "", *(f"- {x}" for x in found)]) \
        if found else ""  # fmt: skip


# --- POST /accept --------------------------------------------------------------------------


def request_of(body: bytes) -> tuple[dict, str | None]:
    """(the names, since) of a body; ValueError says what is wrong with it."""
    try:
        data = json.loads(body)
    except ValueError as err:
        raise ValueError(f"no JSON: {err}") from err
    if not isinstance(data, dict) or set(data) - {*NAMES, "since"}:
        raise ValueError(f"an object with {', '.join(NAMES)} and since is expected")
    names = {}
    for key in NAMES:
        found = data.get(key, [])
        if not isinstance(found, list) or len(found) > MAX_NAMES or not all(
            isinstance(n, str) and 0 < len(n) <= MAX_NAME and n.isprintable() for n in found
        ):  # fmt: skip
            raise ValueError(f"{key}: a list of at most {MAX_NAMES} names of one line, each of "
                             f"at most {MAX_NAME} characters")  # fmt: skip
        names[key] = found
    since = data.get("since")
    if since is not None and not (isinstance(since, str) and _COMMIT.fullmatch(since)):
        raise ValueError("since: the full ID of a commit, or null")
    return names, since


def tip_bundle(checker, work: str, since: str | None) -> tuple[str, dict]:
    """(the tip of `integration`, {"base", "head", "path"}): its tree, on top of the tree at
    `since` with the tip's own checks profile — so the gate runs the profile of today over
    the files changed since. Without `since` nothing is changed."""
    git, path = checker.git, os.path.join(work, "bundle")
    git(work, "init", "-q", "--bare")
    git(work, "fetch", "-q", "--no-tags", f"{checker.FORGEJO}/{checker.REPO}.git",
        f"refs/heads/{checker.BASE}:refs/ci/tip")  # fmt: skip
    tip = git(work, "rev-parse", "refs/ci/tip")
    tree = git(work, "rev-parse", f"{tip}^{{tree}}")
    before = tree
    if since:
        if git(work, "cat-file", "-t", since, ok=(0, 128)) != "commit":  # only its history is here
            raise checker.NotChecked(f"{since} is no commit of {checker.BASE}")
        git(work, "read-tree", since)
        profile = git(work, "ls-tree", tip, "--", PROFILE) or f"0 {'0' * len(tip)}\t{PROFILE}"
        git(work, "update-index", "--index-info", stdin=profile.encode() + b"\n")
        before = git(work, "write-tree")
    base = git(work, "commit-tree", "-m", "before", before)
    head = git(work, "commit-tree", "-m", f"{checker.BASE} at {tip}", "-p", base, tree)
    git(work, "update-ref", "refs/heads/tip", head)
    git(work, "bundle", "create", "-q", path, "refs/heads/tip")
    return tip, {"base": base, "head": head, "path": path}


def accept(checker, names: dict, since: str | None, say) -> dict:
    """The result of POST /accept."""
    started = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="accept-") as work:
        tip, bundle = tip_bundle(checker, work, since)
        say(f"{checker.BASE} at {tip}")
        result = judged(checker, bundle, names, say)
    for line in str(result["output"]).splitlines():
        say(line)
    say(checker.summary(result, time.monotonic() - started))
    return {"green": result["green"], "stage": result.get("stage") or "",
            "acceptance": result.get("acceptance") or [], "commit": tip}  # fmt: skip


class CallerGone(OSError):
    """Whoever asked does not listen any more."""


def answer(handler, checker) -> None:
    """One POST, for agent.ci_checker.Handler. Only the internal network reaches it."""

    def refuse(code: int, why: str) -> None:
        body = f"{why}\n".encode()
        handler.send_response(code)
        handler.send_header("Content-Type", "text/plain; charset=utf-8")
        handler.send_header("Content-Length", str(len(body)))
        handler.end_headers()
        handler.wfile.write(body)

    def send(line: str) -> None:
        try:
            handler.wfile.write(f"{line}\n".encode())
            handler.wfile.flush()
        except OSError as err:
            raise CallerGone(str(err)) from err

    def say(line: str) -> None:
        send(f"| {line}")

    handler.connection.settimeout(CALLER_S)
    if handler.path != "/accept":
        return refuse(404, "there is only /accept")
    if not acceptance.enabled():
        return refuse(503, "SWARM_ACCEPTANCE=0: named tests and gates are not looked at")
    length = handler.headers.get("Content-Length") or ""
    if not re.fullmatch(r"\d{1,9}", length) or not 0 < int(length) <= MAX_BODY:
        return refuse(413, f"a body of 1 to {MAX_BODY} bytes with its length is expected")
    try:
        names, since = request_of(handler.rfile.read(int(length)))
    except ValueError as err:
        return refuse(400, str(err))
    handler.send_response(200)
    handler.send_header("Content-Type", "text/plain; charset=utf-8")
    handler.end_headers()
    try:
        while not checker._one_at_a_time.acquire(timeout=checker.ALIVE_S):
            say("another check runs")
        # in_the_sandbox() stays to the end of what runs, whoever listens: only then may
        # the next check have the lock
        try:
            _accepted(checker, names, since, say, send)
        finally:
            checker._one_at_a_time.release()
    except CallerGone as err:
        log.warning("accept: the caller is gone (%s)", err)


def _accepted(checker, names: dict, since: str | None, say, send) -> None:
    try:
        send(f"result: {json.dumps(accept(checker, names, since, say))}")
    except CallerGone:
        raise
    except (checker.NotChecked, OSError, subprocess.TimeoutExpired) as err:  # requests' too
        log.warning("accept: %s", err)
        say(f"not checked: {err}")
