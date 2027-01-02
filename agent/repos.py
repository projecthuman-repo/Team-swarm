"""Several repositories at once (lane C, C1): whose a task is, and where it waits.

The first repository has the place it always had: the queues `swarm.tasks.<role>` and
the four agents. Each further one has a key, a worker on its own target image and
queues of its own, `swarm.tasks.repo.<key>.<role>[.<tier>]`, in the same stream
(scripts/repos_lib.sh makes them). A task's message names both (proto/swarm/v1/task.proto):
`repo`, "owner/name", and `queue`, the key — empty for the first repository.

Set by the generated deploy/.local/compose.repos.yaml, never by hand:
  SWARM_REPO_KEY   the key of the repository this worker serves; unset: the first one's
  SWARM_REPOS      every repository served, "owner/name=key …", for what writes tasks
                   for more than one (the ingest container)
"""

from __future__ import annotations

import os
import re
import uuid

PREFIX = "swarm.tasks"
ROLES = ("backend", "frontend", "review", "triage")
KEY = re.compile(r"[a-z0-9][a-z0-9-]{0,49}")


class UnknownRepository(LookupError):
    """No worker here serves that repository; a task for it would wait for ever."""


def key() -> str:
    """The key of the repository this process works for; "" is the first one's."""
    own = os.environ.get("SWARM_REPO_KEY", "")
    if own and not KEY.fullmatch(own):
        raise SystemExit(f"SWARM_REPO_KEY={own!r} is no key: scripts/repos_lib.sh makes them")
    return own


def mine() -> str:
    """The repository this process works on, or "" where nobody said."""
    name = os.environ.get("FORGEJO_REPO", "")
    return f"{os.environ.get('FORGEJO_OWNER') or 'swarm'}/{name}" if name else ""


def served() -> dict[str, str]:
    """Every repository the swarm serves -> its key; without SWARM_REPOS, this one."""
    listed = {}
    for word in os.environ.get("SWARM_REPOS", "").split():
        repo, _, its = word.partition("=")
        listed[repo] = its
    if not listed and mine():
        listed[mine()] = key()
    return listed


def key_of(repo: str) -> str:
    """The key of `repo`. A list decides alone: one that is not on it is refused. With none
    to look in, any repository but this process's is the first one's, as before there were
    several."""
    if not os.environ.get("SWARM_REPOS", "").split():
        return key() if same(repo, mine()) else ""
    for name, its in served().items():
        if same(name, repo):
            return its
    raise UnknownRepository(f"no worker serves {repo}: make add-repo brings it in")


def checker_url() -> str:
    """The local check of the repository this process works on (scripts/repos_lib.sh)."""
    own = next((its for repo, its in served().items() if same(repo, mine())), "")
    return f"http://{f'repo-{own}-' if own else ''}gate-checker:8300"


def same(one: str, other: str) -> bool:  # Forgejo's names do not differ by case
    return one.lower() == other.lower()


def subject(role: str, tier: str = "", queue: str = "") -> str:
    where = f"{PREFIX}.repo.{queue}.{role}" if queue else f"{PREFIX}.{role}"
    return f"{where}.{tier}" if tier else where


def durable(role: str, tier: str = "", queue: str = "") -> str:
    name = f"repo-{queue}-{role}" if queue else role
    return f"{name}-{tier}" if tier else name


def subject_of(task) -> str:
    """Where a task's message goes, and goes again."""
    return subject(task.role or os.environ.get("AGENT_ROLE", "backend"), task.tier, task.queue)


def back_to_role(subject_: str, role: str) -> str:
    """A message of an escalation queue goes back to the task's role; any other stays."""
    return f"{subject_.removesuffix('.escalation')}.{role}" if (
        subject_.endswith(".escalation")) else subject_  # fmt: skip


def stamp(task, repo: str = ""):
    """Write on the task whose it is: `repo`, or this process's own."""
    repo = repo or mine()
    if repo:
        task.repo, task.queue = repo, key_of(repo)
    return task


def again(task, noted: str | None = None):
    """A task given once more, perhaps after its repository changed places. `noted` is what
    its row says: a message of 4.4 does not name a repository, its row does."""
    task.repo = task.repo or noted or ""
    if task.repo and os.environ.get("SWARM_REPOS"):
        task.queue = key_of(task.repo)
    return task


async def note(conn, task) -> None:
    """The repository on the task's row, beside the message (`make status`, morning triage)."""
    if task.repo:
        await conn.execute("UPDATE tasks SET repo=$2 WHERE task_id=$1",
                           uuid.UUID(task.task_id), task.repo)  # fmt: skip


def foreign(task) -> str:
    """Why this worker may not run the task, or "": it is another repository's, whose
    toolchain and dependencies are in another image."""
    # as agent/sandbox.py, which clones it
    own = mine() or f"{os.environ.get('FORGEJO_OWNER', 'swarm')}/sandbox-repo"
    if not task.repo or same(task.repo, own):
        return ""
    return (f"the task is {task.repo}'s and this worker serves {own}: nothing was run. "
            f"make repos shows what is served; make add-repo, then make dlq-replay "
            f"TASK={task.task_id}")  # fmt: skip


def role_of(subject_: str, otherwise: str) -> str:
    """The role a message was sent to: a further repository's one worker has four."""
    parts = (subject_ or "").split(".")
    return parts[4] if parts[2:3] == ["repo"] and len(parts) > 4 else otherwise


async def subscriptions(js, tiers: list[str], roles=ROLES) -> list:
    """The queues of a further repository: a durable consumer per tier, with the settings of
    scripts/bootstrap_jetstream.sh. One for all the roles, because one worker does them all
    and the task that was given first is its first. None for the first repository."""
    own = key()
    if not own:
        return []
    from nats.js.api import AckPolicy, ConsumerConfig

    from agent import delivery

    subs = []
    for tier in ("" if t == "default" else t for t in tiers):
        name = durable("tasks" if roles is ROLES else roles[0], tier, own)
        on = [subject(role, tier, own) for role in roles]
        await js.add_consumer("SWARM_TASKS", ConsumerConfig(
            name=name, durable_name=name, filter_subjects=on, ack_policy=AckPolicy.EXPLICIT,
            ack_wait=delivery.TASK_ACK_WAIT_S, max_deliver=delivery.MAX_DELIVER,
            max_ack_pending=8))  # fmt: skip
        subs.append(await js.pull_subscribe(on[0], durable=name))
    return subs


async def forget(own: str) -> int:
    """Take a removed repository's consumers away; its messages, if any, stay."""
    import nats
    from nats.js.errors import NotFoundError

    if not KEY.fullmatch(own):
        raise SystemExit(f"{own!r} is no key")
    nc = await nats.connect(os.environ.get("NATS_URL", "nats://localhost:4222"))
    js, gone = nc.jetstream(), 0
    try:
        found, listed = [], await js.consumers_info("SWARM_TASKS")
        while listed:  # a page holds 256
            found += listed
            listed = await js.consumers_info("SWARM_TASKS", offset=len(found))
        for info in found:
            on = info.config.filter_subjects or [info.config.filter_subject or ""]
            if on[0].startswith(f"{PREFIX}.repo.{own}."):
                try:
                    gone += await js.delete_consumer("SWARM_TASKS", info.name)
                except NotFoundError:
                    pass
    finally:
        await nc.close()
    return gone


if __name__ == "__main__":
    import asyncio
    import sys

    if len(sys.argv) != 3 or sys.argv[1] != "forget":
        sys.exit("usage: python -m agent.repos forget <key>")
    print(asyncio.run(forget(sys.argv[2])), "consumer(s) taken away")
