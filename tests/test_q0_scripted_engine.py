# ruff: noqa: F811 - fixtures are imported, then requested by name
"""Code-quality round Q0 — the scripted engine drives the real sandbox flow.

No model: tests/fake_engine.py plays a script as AGENT_ENGINE_CMD. The flow
under test is the unchanged one: claim (real Postgres), clone the bare
remote, engine, two-stage gate, push, `done`.
"""

import contextlib
import json
import os
import subprocess
import sys

import pytest

from agent import agent_worker, delivery, sandbox
from tests.swarm_fixtures import FAKE_ENGINE, GIT_ENV, scripted  # noqa: F401
from tests.test_r12_delivery import Message, insert, pool, row  # noqa: F401
from tests.test_r20_claim_lost import new_task

SLUGIFY = {
    "slug.py": "def slugify(text):\n    return '-'.join(text.lower().split())\n",
    "tests/test_slug.py": (
        "from slug import slugify\n\n\ndef test_slugify():\n"
        "    assert slugify('Hello World') == 'hello-world'\n"
    ),
}


class Budget:
    def __init__(self, **kw):
        self.used = 0

    async def spend(self, n):
        self.used += n

    async def spent(self):
        return self.used


@pytest.fixture
def worker(monkeypatch):
    @contextlib.asynccontextmanager
    async def lock(key, ttl):
        yield None

    class Breaker:
        def __init__(self, *a):
            pass

        async def check(self, now):
            return None

    monkeypatch.setattr(agent_worker, "valkey_lock", lock)
    monkeypatch.setattr(agent_worker, "CircuitBreaker", Breaker)
    monkeypatch.setattr(agent_worker, "ValkeyBudget", Budget)
    monkeypatch.setattr(agent_worker, "lease_secret", lambda name: "leased-token")
    monkeypatch.setattr(agent_worker, "emit_trace", lambda *a, **k: None)
    monkeypatch.setattr(delivery, "TASK_HEARTBEAT_S", 60)


def test_the_scripted_engine_plays_its_script_in_order(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=repo, env=GIT_ENV, check=True)
    script = tmp_path / "s.json"
    script.write_text(json.dumps([
        {"write": {"a.txt": "one\n"}, "commit": "first", "print": "hello"},
        {"rename": {"a.txt": "b/a.txt"}, "tokens": "codex", "exit": 3},
        {"delete": ["b/a.txt"], "tokens": None},
    ]))  # fmt: skip
    env = {**GIT_ENV, "FAKE_ENGINE_SCRIPT": str(script)}

    def run(msg):
        return subprocess.run([sys.executable, FAKE_ENGINE, msg], cwd=repo, env=env,
                              capture_output=True, text=True)  # fmt: skip

    first = run("do it")
    assert first.returncode == 0 and "hello" in first.stdout
    assert "Tokens: 1.2k sent, 300 received." in first.stdout
    assert sandbox._parse_tokens(first.stdout) == 1500
    log = subprocess.run(["git", "log", "--format=%s"], cwd=repo, capture_output=True,
                         text=True).stdout  # fmt: skip
    assert log.split() == ["first"]
    second = run("again")
    assert second.returncode == 3 and (repo / "b" / "a.txt").exists()
    assert sandbox._parse_codex_tokens(second.stdout) == 1500
    third = run("last")
    assert not (repo / "b" / "a.txt").exists() and "Tokens" not in third.stdout
    prompts = [json.loads(x)["argv"] for x in open(str(script) + ".log")]
    assert prompts == [["do it"], ["again"], ["last"]]


async def test_a_task_from_claim_to_push_with_the_scripted_engine(pool, scripted, worker):
    scripted.play([{"write": SLUGIFY, "commit": "add slugify"}])  # as aider auto-commits
    task = new_task(title="add slugify")
    await insert(pool, task)
    m = Message(task)
    assert await agent_worker.process(pool, m) == "done"
    assert [v for v, _ in m.calls] == ["ack"]
    branch = f"feature/{task.task_id}"
    assert branch in scripted.branches()
    assert "def slugify" in scripted.show(branch, "slug.py")
    assert scripted.log(branch) == ["add slugify", "base"]
    r = await row(pool, task)
    assert (r["status"], r["first_pass_green"], r["repair_cycles"]) == ("done", True, 0)
    assert r["tokens_spent"] == 1500
    (prompt,) = scripted.prompts()
    assert prompt.startswith("add slugify")
    assert not os.listdir(scripted.work)  # the workdir is gone


async def test_a_red_change_is_repaired_with_the_gate_output(pool, scripted, worker):
    broken = {**SLUGIFY, "slug.py": "def slugify(text):\n    return text\n"}
    scripted.play([{"write": broken, "commit": "add slugify"},
                   {"write": SLUGIFY, "commit": "fix slugify"}])  # fmt: skip
    task = new_task(title="add slugify")
    await insert(pool, task)
    assert await agent_worker.process(pool, Message(task)) == "done"
    first, repair = scripted.prompts()
    assert "REPAIR CYCLE 1/2" in repair and "test_slugify" in repair
    r = await row(pool, task)
    assert (r["first_pass_green"], r["repair_cycles"]) == (False, 1)
