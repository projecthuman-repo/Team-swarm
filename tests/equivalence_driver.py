#!/usr/bin/env python3
"""Run fixed scripted-engine scenarios through one tree's sandbox flow and
print what is observable, as JSON (code-quality round Q16, §7).

    python tests/equivalence_driver.py <tree root> <fake engine path>

Run from the tree root (its `agent` package is imported). The engine commits
its own work; the caller sets every switch of the round to its restoring
value. Printed per scenario: the outcome, the run's counters, the prompts the
engine received, and the remote afterwards (branches, commit subjects and
authors, the pushed tree's blobs) — never anything time- or path-dependent.

Q16 (C48): the engine is the real aider path — no AGENT_ENGINE_CMD; an
`aider` on PATH runs the scripted engine — so `argv` is the whole command
aider gets (--architect, --read, --model-settings-file, ...). `commands` is
every command the sandbox runs (agent.sandbox._run: argv, directory, time
limit, check, stdin, process group, and the environment's differences from
the driver's own). With EQUIVALENCE_DATABASE_URL set, `worker` is the same
scenario through agent_worker.process on a fresh schema of that database
(the tree's own db/schema.sql): the message's acks, the task row's columns
the run changed, the outbox events, the commands and the remote. Temporary
paths, the tree's path, the worker's id and the task's scratch names are
replaced by placeholders; every commit has one fixed date.
EQUIVALENCE_SCENARIOS (comma-separated) runs only those scenarios.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import subprocess
import sys
import tempfile
import types
import uuid

TREE, FAKE_ENGINE = sys.argv[1], sys.argv[2]
sys.path[:0] = [TREE, os.path.join(TREE, "agent", "gen")]
DATABASE_URL = os.environ.get("EQUIVALENCE_DATABASE_URL", "")
ROOT = tempfile.mkdtemp(prefix="equivalence-")
BIN = os.path.join(ROOT, "bin")
os.makedirs(BIN)
with open(os.path.join(BIN, "aider"), "w") as f:  # the real aider path, scripted
    f.write(f'#!/bin/sh\nexec {sys.executable} {FAKE_ENGINE} "$@"\n')
os.chmod(os.path.join(BIN, "aider"), 0o755)
os.environ["PATH"] = BIN + os.pathsep + os.environ["PATH"]
os.environ.pop("AGENT_ENGINE_CMD", None)
os.environ["AGENT_ENGINE"] = "aider"
for _name in ("GIT_AUTHOR_DATE", "GIT_COMMITTER_DATE"):  # every commit's id is the same each run
    os.environ[_name] = "2026-01-01T00:00:00+00:00"
ENVIRON = dict(os.environ)  # what the sandbox's environment is compared with

from google.protobuf import json_format  # noqa: E402
from swarm.v1 import event_pb2, task_pb2  # noqa: E402

from agent import sandbox  # noqa: E402

BASE = {
    "app.py": "def add(a, b):\n    return a + b\n",
    "tests/test_app.py": "from app import add\n\n\ndef test_add():\n    assert add(1, 2) == 3\n",
    "pyproject.toml": '[tool.pytest.ini_options]\npythonpath = ["."]\n',
}
SLUG = {
    "slug.py": "def slugify(text):\n    return '-'.join(text.lower().split())\n",
    "tests/test_slug.py": (
        "from slug import slugify\n\n\ndef test_slugify():\n    assert slugify('A b') == 'a-b'\n"
    ),
}
RED = {**SLUG, "slug.py": "import os\n\n\n" + SLUG["slug.py"]}  # ruff F401
SCENARIOS = {
    "commits-its-work": [{"write": SLUG, "commit": "add slugify"}],
    "red-then-repaired": [
        {"write": RED, "commit": "add slugify"},
        {"write": SLUG, "commit": "drop the unused import"},
    ],
    "red-to-the-end": [  # every repair still red, each a different change
        {
            "write": {**RED, "slug.py": f"import {mod}\n\n\n" + SLUG["slug.py"]},
            "commit": f"try {mod}",
        }
        for mod in ("os", "sys", "re")
    ],
}
ONLY = [s for s in os.environ.get("EQUIVALENCE_SCENARIOS", "").split(",") if s]
TASK_ID = "00000000-0000-4000-8000-000000000001"
IDENTITY = {
    "GIT_AUTHOR_NAME": "t",
    "GIT_AUTHOR_EMAIL": "t@x",
    "GIT_COMMITTER_NAME": "t",
    "GIT_COMMITTER_EMAIL": "t@x",
}
PLACES: list[tuple[str, str]] = []  # (path or id, placeholder), longest first


def norm(value):
    if isinstance(value, str):
        for old, new in PLACES:
            value = value.replace(old, new)
        return value
    if isinstance(value, list | tuple):
        return [norm(v) for v in value]
    if isinstance(value, dict):
        return {k: norm(v) for k, v in value.items()}
    return value


def place(old: str, new: str) -> None:
    PLACES.append((old, new))
    PLACES.sort(key=lambda p: -len(p[0]))


place(os.path.realpath(ROOT), "<tmp>")
place(ROOT, "<tmp>")
place(os.path.realpath(TREE), "<tree>")
place(TREE, "<tree>")
place(sys.executable, "<python>")


def scratch(make):
    """tempfile.mkdtemp / mkstemp, the name each makes replaced by its prefix
    and suffix around <x> (a task's scratch names are random)."""

    def made(*args, **kwargs):
        out = make(*args, **kwargs)
        path = out[1] if isinstance(out, tuple) else out
        name = kwargs.get("prefix", "") + "<x>" + kwargs.get("suffix", "")
        place(path, norm(os.path.dirname(path)) + "/" + name)
        return out

    return made


tempfile.mkdtemp, tempfile.mkstemp = scratch(tempfile.mkdtemp), scratch(tempfile.mkstemp)

COMMANDS: list[dict] = []
_real_run = sandbox._run


async def recorded_run(cmd, cwd, env, timeout, check=True, stdin_data=None, own_group=False):
    """agent.sandbox._run, recorded: what runs, where, and with what."""
    git = getattr(sandbox, "_GIT", None)
    actual = [*git.get(), *cmd[1:]] if git is not None and cmd[:1] == ["git"] else list(cmd)
    COMMANDS.append(
        {
            "cmd": norm(actual),
            "cwd": norm(cwd),
            "timeout": timeout,
            "check": check,
            "stdin": norm(stdin_data.decode(errors="replace")) if stdin_data is not None else None,
            "own_group": bool(own_group or sandbox._OWN_GROUPS.get()),
            "env": norm(
                {
                    **{k: v for k, v in env.items() if ENVIRON.get(k) != v},
                    **{k: None for k in ENVIRON if k not in env},
                }
            ),
        }
    )
    return await _real_run(cmd, cwd, env, timeout, check, stdin_data, own_group)


sandbox._run = recorded_run


def git(cwd, *args):
    return subprocess.run(
        ["git", *args],
        cwd=cwd,
        check=True,
        capture_output=True,
        text=True,
        env={**os.environ, **IDENTITY},
    ).stdout


class Budget:
    def __init__(self, **kw):
        pass

    async def spend(self, n):
        pass

    async def spent(self):
        return 0


def remote_with_base(root: str) -> str:
    seed, bare = os.path.join(root, "seed"), os.path.join(root, "remote.git")
    os.makedirs(seed)
    git(seed, "init", "-q", "-b", "integration")
    for path, content in BASE.items():
        os.makedirs(os.path.dirname(os.path.join(seed, path)) or seed, exist_ok=True)
        with open(os.path.join(seed, path), "w") as f:
            f.write(content)
    git(seed, "add", "-A")
    git(seed, "commit", "-qm", "base")
    git(root, "clone", "-q", "--bare", seed, bare)
    return bare


def observe(bare: str) -> dict:
    branches = git(bare, "branch", "--list", "--format=%(refname:short)").split()
    out = {
        "branches": sorted(
            b if not b.startswith("feature/") else "feature/<task>" for b in branches
        )
    }
    for b in branches:
        if b.startswith("feature/"):
            out["log"] = git(bare, "log", "--format=%s|%an|%ae", b).splitlines()
            out["tree"] = git(bare, "ls-tree", "-r", b).splitlines()
    return out


def prepare(work: str, entries: list) -> tuple[str, str]:
    """A remote holding the base, the engine's script, the sandbox's directory."""
    os.makedirs(work)
    bare = remote_with_base(work)
    script = os.path.join(work, "script.json")
    with open(script, "w") as f:
        json.dump(entries, f)
    os.environ["FAKE_ENGINE_SCRIPT"] = script
    sandbox._remote = lambda secret: f"file://{bare}"
    sandbox.SANDBOX_WORKDIR = os.path.join(work, "sandbox")
    os.makedirs(sandbox.SANDBOX_WORKDIR)
    COMMANDS.clear()
    return bare, script


def engine_calls(script: str) -> list[list[str]]:
    with open(script + ".log") as f:
        return [norm(json.loads(line)["argv"]) for line in f]


def new_task() -> task_pb2.Task:
    return task_pb2.Task(
        task_id=TASK_ID, role="backend", title="add slugify", branch=f"feature/{TASK_ID}"
    )


async def scenario(name: str, entries: list) -> dict:
    bare, script = prepare(os.path.join(ROOT, name), entries)
    try:
        result = await sandbox.run_sandboxed_aider(new_task(), "tok", budget=Budget())
        outcome = "pushed"
        counters = {
            "first_pass_green": result.first_pass_green,
            "repair_cycles": result.repair_cycles,
            "tokens": result.tokens_spent,
        }
    except Exception as err:  # noqa: BLE001 - the outcome is what is compared
        outcome = f"{type(err).__name__}: {str(err).splitlines()[0]}"
        counters = {}
    argv = engine_calls(script)
    return {
        "outcome": norm(outcome),
        "counters": counters,
        "prompts": [a[-1] for a in argv],
        "argv": argv,
        "commands": list(COMMANDS),
        **observe(bare),
    }


class Message:
    """A JetStream message as nats-py hands it to a consumer (as
    tests/test_r12_delivery.py's): the ack verbs it received, in order."""

    def __init__(self, task):
        self.data = task.SerializeToString()
        self.metadata = types.SimpleNamespace(
            sequence=types.SimpleNamespace(stream=7), num_delivered=1
        )
        self.calls = []

    async def ack(self):
        self.calls.append(["ack", None])

    async def nak(self, delay=None):
        self.calls.append(["nak", delay])

    async def term(self):
        self.calls.append(["term", None])

    async def in_progress(self):
        pass


def worker_module():
    """agent_worker with its infrastructure stubbed, as the tests' `worker`
    fixture: no Valkey, no OpenBao, no traces; the database is real."""
    from agent import agent_worker, delivery

    @contextlib.asynccontextmanager
    async def lock(key, ttl):
        yield None

    class Breaker:
        def __init__(self, *a):
            pass

        async def check(self, now):
            return None

    agent_worker.valkey_lock = lock
    agent_worker.CircuitBreaker = Breaker
    agent_worker.ValkeyBudget = Budget
    agent_worker.lease_secret = lambda name: "leased-token"
    agent_worker.emit_trace = lambda *a, **k: None
    delivery.TASK_HEARTBEAT_S = 60
    place(agent_worker.WORKER_ID, "<worker>")
    return agent_worker


def db_value(column: str, value):
    if column.endswith(("_at", "_ms")):  # times: whether they are set
        return None if value is None else "<set>"
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, bytes):
        return value.hex()
    if isinstance(value, list):
        return sorted(value)
    return norm(value)


async def worker_scenario(name: str, entries: list, pool, agent_worker) -> dict:
    bare, script = prepare(os.path.join(ROOT, f"worker-{name}"), entries)
    task = new_task()
    await pool.execute("DELETE FROM outbox")
    await pool.execute("DELETE FROM tasks")
    await pool.execute(
        "INSERT INTO tasks(task_id, role, title, branch, budget_tokens) "
        "VALUES($1, $2, $3, $4, 1000)",
        uuid.UUID(TASK_ID),
        task.role,
        task.title,
        task.branch,
    )
    select = "SELECT * FROM tasks WHERE task_id=$1"
    before = dict(await pool.fetchrow(select, uuid.UUID(TASK_ID)))
    m = Message(task)
    outcome = await agent_worker.process(pool, m)
    after = dict(await pool.fetchrow(select, uuid.UUID(TASK_ID)))
    events = []
    for r in await pool.fetch("SELECT subject, payload FROM outbox ORDER BY id"):
        kind = event_pb2.AgentEvent if r["subject"].startswith("swarm.events") else None
        if kind is None:
            events.append({"subject": r["subject"], "payload": "<other>"})
            continue
        ev = json_format.MessageToDict(
            kind.FromString(r["payload"]), preserving_proto_field_name=True
        )
        ev["ts_unix"] = "<set>" if ev.get("ts_unix") else None
        events.append({"subject": r["subject"], "event": norm(ev)})
    return {
        "outcome": outcome,
        "acks": m.calls,
        # what the worker wrote: a column of one tree only is compared when written
        "row": {k: db_value(k, v) for k, v in after.items() if v != before[k]},
        "outbox": events,
        "argv": engine_calls(script),
        "commands": list(COMMANDS),
        **observe(bare),
    }


async def worker_level(names: list[str]) -> dict:
    import asyncpg

    schema = f"equivalence_{uuid.uuid4().hex[:12]}"
    admin = await asyncpg.connect(DATABASE_URL, timeout=5)
    await admin.execute("CREATE EXTENSION IF NOT EXISTS vector")
    await admin.execute(f"CREATE SCHEMA {schema}")
    try:
        search = {"search_path": f"{schema}, public"}
        pool = await asyncpg.create_pool(
            DATABASE_URL, min_size=1, max_size=4, server_settings=search
        )
        try:
            with open(os.path.join(TREE, "db", "schema.sql")) as f:
                await pool.execute(f.read())
            agent_worker = worker_module()
            return {n: await worker_scenario(n, SCENARIOS[n], pool, agent_worker) for n in names}
        finally:
            await pool.close()
    finally:
        await admin.execute(f"DROP SCHEMA {schema} CASCADE")
        await admin.close()


async def main() -> None:
    names = [n for n in SCENARIOS if not ONLY or n in ONLY]
    try:
        out = {name: await scenario(name, SCENARIOS[name]) for name in names}
        if DATABASE_URL:
            for name, seen in (await worker_level(names)).items():
                out[name]["worker"] = seen
    finally:
        subprocess.run(["rm", "-rf", ROOT], check=False)
    print(json.dumps(out, indent=1, sort_keys=True))


if __name__ == "__main__":
    asyncio.run(main())
