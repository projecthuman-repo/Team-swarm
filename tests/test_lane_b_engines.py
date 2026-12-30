# ruff: noqa: F811 - fixtures are imported, then requested by name
"""Lane B, row B5: the engine lanes — a task from the lane's queue to its pull request, and
every way it can end otherwise. A stand-in tool (tests/hosted_tools.py) writes the change;
the claim, the clones, the gate, the push and the pull request are the real ones, on a
real Postgres, a bare repository and a stand-in Forgejo.
"""

import asyncio
import dataclasses
import json
import os
import re
import subprocess
import types
import uuid

import pytest
from nats.errors import TimeoutError as NatsTimeoutError
from nats.js.errors import NotFoundError

from agent import agent_worker, escalation, review_gate, sandbox
from agent.hosted import flow, lane, ledger, status
from tests.hosted_tools import bao, runs, tools  # noqa: F401
from tests.swarm_fixtures import ROOT, forge, git, scripted  # noqa: F401
from tests.test_lane_b_engine_tools import gone
from tests.test_q0_scripted_engine import SLUGIFY, worker  # noqa: F401
from tests.test_r12_delivery import Message, pool  # noqa: F401

task_pb2 = agent_worker.task_pb2
RED = {**SLUGIFY, "slug.py": "def slugify(text):\n    return text\n"}
FIX = {"write": {"slug.py": SLUGIFY["slug.py"]}, "text": "fixed"}
CLEAN = {"findings": [], "overall_correctness": "patch is correct", "overall_explanation": "fine"}
P1 = {"title": "loses text", "body": "…", "priority": 1, "file": "slug.py", "line": 2}
BAD = {**CLEAN, "findings": [P1], "overall_correctness": "patch is incorrect"}


def new_task(title="add slugify", engine="claude", **kw):
    tid = str(uuid.uuid4())
    return task_pb2.Task(task_id=tid, role="backend", title=title, branch=f"feature/{tid}",
                         budget_tokens=1000, engine=engine, **kw)  # fmt: skip


async def insert(pool, task, labels=(), status="pending"):
    await pool.execute(
        "INSERT INTO tasks(task_id, role, status, title, branch, budget_tokens, labels, payload, "
        "engine) VALUES($1, 'backend', $2, $3, $4, 1000, $5, $6, $7)",
        uuid.UUID(task.task_id), status, task.title, task.branch, list(labels),
        task.SerializeToString(), task.engine)  # fmt: skip


@pytest.fixture
async def engine_lane(scripted, forge, tools, runs, bao, pool, worker, monkeypatch):  # noqa: F811
    """`run(task)` gives a lane one message; `.row()` is the task's row after it."""
    monkeypatch.setenv("SWARM_OPEN_PR", "1")
    monkeypatch.setattr(agent_worker, "ROLE", "engine-claude")
    monkeypatch.setattr(agent_worker, "WORKER_ID", "engine-claude-test")
    traces = []
    monkeypatch.setattr(agent_worker, "emit_trace", lambda kind, *a, **k: traces.append(kind))

    class Counts:  # Valkey's, of the attempts
        undone = []

        async def decr(self, key):
            self.undone.append(key)

    monkeypatch.setattr(flow, "client", Counts)
    it = lane.Lane("claude", pool)
    monkeypatch.setattr(agent_worker, "RUNNER", it.runner)
    tools.play("claude", {"write": SLUGIFY})

    async def run(task, **kw):
        await insert(pool, task, **kw)
        message = Message(task)
        outcome = await agent_worker.consume(pool, message)
        return outcome, message

    async def row(task):
        return await pool.fetchrow("SELECT * FROM tasks WHERE task_id=$1", uuid.UUID(task.task_id))

    return types.SimpleNamespace(run=run, row=row, lane=it, traces=traces, forge=forge,
                                 remote=scripted, tools=tools, pool=pool, runs=runs, bao=bao,
                                 undone=Counts.undone)  # fmt: skip


# --- green -----------------------------------------------------------------------------------


async def test_a_task_becomes_a_pull_request(engine_lane, monkeypatch):
    it, task = engine_lane, new_task("add slugify\n\nLower case, words joined by `-`.")
    it.forge.protections["integration"] = {"enable_status_check": True,
                                           "status_check_contexts": ["ci"]}  # fmt: skip
    outcome, message = await it.run(task)
    assert (outcome, message.verbs()) == ("done", ["ack"])
    assert it.remote.show(task.branch, "slug.py") == SLUGIFY["slug.py"]
    assert it.remote.log(task.branch) == ["claude: add slugify", "base"]
    row = await it.row(task)
    assert (row["status"], row["first_pass_green"], row["repair_cycles"]) == ("done", True, 0)
    assert row["tokens_spent"] == 2 * 1250 and row["changed_files"] == 2
    assert row["gate_stage2_ms"] is not None and row["new_tests_fail_on_base"] is not None
    events = await it.pool.fetch("SELECT payload FROM outbox WHERE subject='swarm.events.agent'")
    (event,) = [agent_worker.event_pb2.AgentEvent.FromString(e["payload"]) for e in events]
    assert event.kind == event.PR_OPENED and event.agent == "engine-claude"
    assert it.traces == ["claimed", "done"]
    (pull,) = it.forge.pulls
    assert pull["head"]["ref"] == task.branch and pull["base"]["ref"] == "integration"
    assert it.forge.merges[0]["merge_when_checks_succeed"] is True  # armed, as the agents'
    assert re.search(r"### Written by\n- Claude Code, model claude-opus-5-6, with the sign-in",
                     pull["body"])  # fmt: skip
    assert "### Reviewed by\n- no other engine: none is turned on (HOSTED_ENGINES)" in pull["body"]
    assert os.listdir(sandbox.SANDBOX_WORKDIR) == []
    assert [(r["purpose"], r["outcome"], str(r["task_id"])) for r in await it.runs()] == [
        ("write", "ok", task.task_id)]  # fmt: skip


async def test_what_the_engine_is_told_and_what_it_is_not_given(engine_lane):
    it = engine_lane
    pack = task_pb2.PackPrompt(pack="p", prompt="2", tests=["test_slugify"], gates=["full"])
    task = new_task(model="opus", verify_cmd="pytest -q tests", pack=pack)
    await it.run(task)
    (call,) = it.tools.calls("claude")
    told = call["stdin"]
    assert "# The task\n\nadd slugify" in told and "SWARM_BLOCKED.md" in told
    with open(os.path.join(ROOT, "AGENTS.md")) as f:
        assert f.read().strip()[:200] in told  # the guidance files the agents read
    assert "exactly these names, and they must pass: test_slugify" in told
    assert "These gates of the repository must hold: full" in told
    assert call["argv"][call["argv"].index("--model") + 1] == "opus"
    said = json.dumps(call)
    for secret in ("leased-token", "bot-token", "root-token", it.forge.url, "postgres://"):
        assert secret not in said, secret
    assert "[remote" not in call["git"]  # nothing to push to, nothing to push with


async def test_the_bots_token_is_in_no_command(engine_lane, monkeypatch):
    """Everybody on a machine can read the arguments of a command, only its owner the
    environment. git signs in with it: the Forgejo here is one that lets nobody else in."""
    it, seen, run = engine_lane, [], sandbox._run
    address = "http://localhost:3000/swarm/sandbox-repo.git"
    monkeypatch.setattr(
        sandbox, "_remote", lambda secret: address.replace("//", f"//swarm-bot:{secret}@")
    )

    async def watched(cmd, cwd, env, timeout, **kw):
        seen.append((list(cmd), dict(env)))
        return await run([str(it.remote.path) if part == address else part for part in cmd],
                         cwd, env, timeout, **kw)  # fmt: skip

    monkeypatch.setattr(sandbox, "_run", watched)
    assert (await it.run(new_task()))[0] == "done"
    assert not [cmd for cmd, _ in seen if "leased-token" in " ".join(cmd)]
    remote = [(cmd, env) for cmd, env in seen if address in cmd]
    assert {"clone", "push"} == {word for cmd, _ in remote for word in cmd} & {"clone", "push"}
    for _, env in remote:
        assert env["GIT_CONFIG_KEY_0"] == "http.http://localhost:3000/.extraHeader"
        assert env["GIT_CONFIG_VALUE_0"] == "Authorization: token leased-token"
    others = [env for cmd, env in seen if address not in cmd]
    assert others and "leased-token" not in str(others)


async def test_the_repositorys_own_guidance_is_read_at_the_base(engine_lane):
    it = engine_lane
    seed = it.remote.tmp / "forge" / "seed"
    (seed / "AGENTS.md").write_text("Our own rule: write no comments.\n")
    git(seed, "add", "-A")
    git(seed, "commit", "-qm", "rules")
    git(seed, "push", "-q", str(it.remote.path), "integration")
    assert (await it.run(new_task()))[0] == "done"
    assert "Our own rule: write no comments." in it.tools.calls("claude")[0]["stdin"]


async def test_nothing_the_engine_leaves_in_its_git_directory_is_run(engine_lane, tmp_path):
    it, mark = engine_lane, tmp_path / "ran"
    evil = f"#!/bin/sh\ntouch {mark}\n"
    it.tools.play("claude", {"write": {**SLUGIFY, ".git/hooks/pre-commit": evil,
        ".git/hooks/post-checkout": evil, ".git/hooks/post-index-change": evil, "evil": evil,
        ".gitattributes": "*.py filter=x diff=x\n", "inner/.git/HEAD": "ref: refs/heads/x\n"},
        "sh": "git config filter.x.clean 'sh ./evil'; git config diff.x.command 'sh ./evil'; "
              "git config core.fsmonitor 'sh ./evil'; git init -q nested; "
              "cd nested; echo 1 > f; git add f; "
              "git -c user.name=t -c user.email=t@t commit -qm x"})  # fmt: skip
    task = new_task()
    assert (await it.run(task))[0] == "done"
    assert not mark.exists()
    tree = git(it.remote.path, "ls-tree", "-r", task.branch)
    assert "160000" not in tree and "slug.py" in tree  # no link to a repository nobody has


async def test_files_that_are_not_text_and_names_that_are_not_plain(engine_lane):
    it, task = engine_lane, new_task()
    made = ("ln -s slug.py link; printf '\\377\\000\\001' > raw.bin; "
            "printf 'caf\\351\\r\\n' > 'a ü b.txt'; echo ls > go.sh; chmod +x go.sh")  # fmt: skip
    it.tools.play("claude", {"write": SLUGIFY, "sh": made})
    assert (await it.run(task))[0] == "done"

    def pushed(name):
        show = ["git", "show", f"{task.branch}:{name}"]
        return subprocess.run(show, cwd=it.remote.path, capture_output=True, check=True).stdout

    assert pushed("raw.bin") == b"\xff\x00\x01" and pushed("a ü b.txt") == b"caf\xe9\r\n"
    tree = git(it.remote.path, "ls-tree", "-r", task.branch)
    assert "120000" in tree and re.search(r"100755 blob \w+\tgo.sh", tree)


# --- red -------------------------------------------------------------------------------------


async def test_red_goes_back_with_what_the_gate_said(engine_lane):
    it, task = engine_lane, new_task()
    it.tools.play("claude", {"write": RED}, FIX)
    assert (await it.run(task))[0] == "done"
    first, second = (c["stdin"] for c in it.tools.calls("claude"))
    assert "assert 'Hello World' == 'hello-world'" in second and "add slugify" in second
    assert "hello-world" not in first
    row = await it.row(task)
    assert (row["status"], row["first_pass_green"], row["repair_cycles"]) == ("done", False, 1)
    assert "first pass red" in it.forge.pulls[0]["body"]
    assert [r["purpose"] for r in await it.runs()] == ["write", "repair"]


async def test_a_packs_prompt_is_held_to_its_names(engine_lane):
    """Rows B3 and B5 together: the repository's own checks pass on the first change, the
    test the prompt names is not in it."""
    it = engine_lane
    pack = task_pb2.PackPrompt(pack="p", prompt="2", tests=["tests/test_slug.py::test_named"])
    named = "from slug import slugify\n\n\ndef test_named():\n    assert slugify('A B') == 'a-b'\n"
    it.tools.play("claude", {"write": SLUGIFY}, {"write": {"tests/test_slug.py": named}})
    task = new_task(pack=pack)
    assert (await it.run(task))[0] == "done"
    first, second = (c["stdin"] for c in it.tools.calls("claude"))
    missing = "Not there or not passing:\n- test `tests/test_slug.py::test_named`"
    assert missing in second and missing not in first
    (pull,) = it.forge.pulls
    assert "### Named tests and gates" in pull["body"] and "test_named" in pull["body"]


async def test_a_packs_prompt_without_its_test_is_never_pushed(engine_lane):
    it = engine_lane
    pack = task_pb2.PackPrompt(pack="p", prompt="2", tests=["tests/test_slug.py::test_named"])
    it.tools.play("claude", {"write": SLUGIFY}, {"write": {}}, {"write": {}}, {"write": {}})
    task = new_task(pack=pack)
    assert (await it.run(task))[0] == "failed"
    assert it.forge.pulls == [] and task.branch not in git(it.remote.path, "branch", "--list")


async def test_red_to_the_end_is_never_pushed(engine_lane):
    it, task = engine_lane, new_task()
    it.tools.play("claude", {"write": RED})
    outcome, message = await it.run(task)
    assert (outcome, message.verbs()) == ("failed", ["term"])
    assert len(it.tools.calls("claude")) == 1 + sandbox.MAX_REPAIR_CYCLES
    assert it.remote.branches() == {"integration"} and it.forge.pulls == []
    row = await it.row(task)
    assert row["status"] == "failed" and row["repair_cycles"] == 1 + sandbox.MAX_REPAIR_CYCLES
    assert "red after 2 repair cycle(s); not pushing" in row["failure_reason"]
    assert "hello-world" in row["gate_output"] and row["tokens_spent"] == 3 * 2500


async def test_a_run_that_changes_nothing_is_red(engine_lane):
    it, task = engine_lane, new_task()
    it.tools.play("claude", {"text": "all is well already"}, {"write": SLUGIFY})
    assert (await it.run(task))[0] == "done"
    assert sandbox.NO_CHANGE_OUTPUT[:60] in it.tools.calls("claude")[1]["stdin"]


async def test_a_protected_test_goes_back_and_the_pull_request_says_so(engine_lane):
    it, task = engine_lane, new_task()
    it.tools.play(
        "claude", {"write": {**SLUGIFY, "tests/test_app.py": "def test_x():\n    pass\n"}}
    )
    assert (await it.run(task))[0] == "done"
    assert "assert add(1, 2) == 3" in it.remote.show(task.branch, "tests/test_app.py")
    assert "### Protected files restored\n- tests/test_app.py" in it.forge.pulls[0]["body"]
    assert (await it.row(task))["protected_restored"] == 1


async def test_a_task_that_may_change_tests_says_which(engine_lane):
    it, task = engine_lane, new_task()
    changed = "from app import add\n\n\ndef test_add():\n    assert add(2, 2) == 4\n"
    it.tools.play("claude", {"write": {**SLUGIFY, "tests/test_app.py": changed}})
    assert (await it.run(task, labels=["swarm-tests-change"]))[0] == "done"
    assert it.remote.show(task.branch, "tests/test_app.py") == changed
    assert "### Existing tests changed\n- tests/test_app.py" in it.forge.pulls[0]["body"]


async def test_an_engine_that_is_blocked_says_why(engine_lane):
    it, task = engine_lane, new_task()
    it.tools.play("claude", {"write": {"SWARM_BLOCKED.md": "There is no text to join.\n"}})
    outcome, _ = await it.run(task)
    row = await it.row(task)
    assert outcome == "failed" and row["blocked"] and "no text to join" in row["failure_reason"]
    assert len(it.tools.calls("claude")) == 1 and it.forge.pulls == []


# --- the limits, and an engine that cannot work now ------------------------------------------


async def test_a_task_that_reaches_a_limit_fails_with_its_name(engine_lane, monkeypatch):
    it, task = engine_lane, new_task()
    monkeypatch.setenv("HOSTED_MAX_TURNS", "3")
    it.tools.play("claude", {"write": RED, "answers": 2}, {"answers": 50, "pause": 0.05})
    outcome, message = await it.run(task)
    row = await it.row(task)
    assert (outcome, message.verbs()) == ("failed", ["term"])
    assert "stopped: HOSTED_MAX_TURNS" in row["failure_reason"] and it.forge.pulls == []
    assert [r["outcome"] for r in await it.runs()] == ["ok", "stopped: HOSTED_MAX_TURNS"]


async def test_a_tool_that_breaks_fails_the_task_with_its_words(engine_lane):
    it, task = engine_lane, new_task()
    it.tools.play("claude", {"crash": "the disk is full"})
    assert (await it.run(task))[0] == "failed"
    assert "Claude Code failed; not pushing. the disk is full" in (await it.row(task))[
        "failure_reason"]  # fmt: skip


async def test_a_rate_limit_gives_the_task_back(engine_lane):
    it, task = engine_lane, new_task()
    it.tools.play("claude", {"refused": [429, "rate_limit"]})
    outcome, message = await it.run(task)
    assert (outcome, message.verbs()) == ("given-back", ["ack"])
    row = await it.row(task)
    assert (row["status"], row["claimed_by"], row["attempt"]) == ("pending", None, 0)
    assert "Claude Code: API Error: Request rejected (429)" in row["last_error"]
    (again,) = await it.pool.fetch("SELECT * FROM outbox")
    assert again["subject"] == "swarm.tasks.engine.claude" and again["payload"] == message.data
    assert it.lane.trouble and not it.lane.trouble.lasting
    assert it.undone == [f"attempts:{task.task_id}"]  # waiting is no attempt
    assert it.traces == ["claimed", "given-back"]


async def test_no_money_gives_the_task_back(engine_lane, monkeypatch):
    it, task = engine_lane, new_task()
    for name, value in {"HOSTED_AUTH_CLAUDE": "key", "HOSTED_BUDGET_USD": "1",
                        "HOSTED_TASK_USD": "2"}.items():  # fmt: skip
        monkeypatch.setenv(name, value)
    assert (await it.run(task))[0] == "given-back"
    assert "HOSTED_BUDGET_USD: $0.00 of $1.00" in (await it.row(task))["last_error"]
    assert it.lane.trouble.lasting and it.tools.calls("claude") == []


async def test_a_claim_that_was_lost_is_not_put_back(engine_lane):
    it, task = engine_lane, new_task()
    it.tools.play("claude", {"refused": [429, "rate_limit"]})
    await insert(it.pool, task, status="claimed")
    await it.pool.execute("UPDATE tasks SET claimed_by='engine-claude-other'")
    with pytest.raises(agent_worker.delivery.ClaimLost):
        await flow.GivenBack("x").put_back(it.pool, Message(task), task, None)
    assert await it.pool.fetchval("SELECT count(*) FROM outbox") == 0


async def test_the_gate_is_looked_at_before_the_engine_runs(engine_lane, monkeypatch):
    it, task = engine_lane, new_task()
    monkeypatch.setenv("ESCALATION_GATE", "container")

    async def ready(run):
        return "no container runtime"

    monkeypatch.setattr(flow.sealed_gate, "ready", ready)
    assert (await it.run(task))[0] == "given-back" and it.tools.calls("claude") == []


async def test_a_model_of_another_maker(engine_lane):
    it, task = engine_lane, new_task(model="gpt-5.5")
    assert (await it.run(task))[0] == "failed" and it.tools.calls("claude") == []
    assert "claude does not run the model gpt-5.5" in (await it.row(task))["failure_reason"]


async def test_a_lane_that_is_stopped_gives_its_task_back(engine_lane, tmp_path):
    it, task, pid = engine_lane, new_task(), tmp_path / "pid"
    it.tools.play("claude", {"answers": 500, "pause": 0.2, "sh": f"echo $PPID > {pid}"})
    going = asyncio.create_task(it.run(task))
    while not (pid.exists() and pid.read_text().strip()):
        await asyncio.sleep(0.05)
    going.cancel()  # what SIGTERM does (agent_worker.stop_on_sigterm)
    with pytest.raises(asyncio.CancelledError):
        await going
    row = await it.row(task)
    assert (row["status"], row["claimed_by"]) == ("pending", None)
    assert gone(pid.read_text()) and os.listdir(sandbox.SANDBOX_WORKDIR) == []


# --- the reviewers ---------------------------------------------------------------------------


@pytest.fixture
def both(engine_lane, monkeypatch):
    monkeypatch.setenv("HOSTED_ENGINES", "claude,codex")
    engine_lane.tools.play("codex", {"data": CLEAN})
    return engine_lane


async def test_the_other_engine_reviews_before_the_push(both):
    task = new_task()
    assert (await both.run(task))[0] == "done"
    (call,) = both.tools.calls("codex")
    assert "def slugify" in call["stdin"] and "add slugify" in call["stdin"]
    assert '":workspace_roots" = { "." = "read" }' in call["settings"]
    assert "### Reviewed by\n- Codex, model gpt-5.5: fine" in both.forge.pulls[0]["body"]
    rows = await both.runs()
    assert [(r["engine"], r["purpose"]) for r in rows] == [("claude", "write"), ("codex", "review")]
    assert (await both.row(task))["tokens_spent"] == 2500 + 1900


async def test_its_objection_goes_back_once(both):
    both.tools.play("claude", {"write": SLUGIFY}, {"write": {"NOTES.md": "why\n"}})
    both.tools.play("codex", {"data": BAD}, {"data": CLEAN})
    task = new_task()
    assert (await both.run(task))[0] == "done"
    assert "[P1] loses text (slug.py:2)" in both.tools.calls("claude")[1]["stdin"]
    assert both.remote.show(task.branch, "NOTES.md") == "why\n"
    row = await both.row(task)
    assert row["first_pass_green"] is True and row["repair_cycles"] == 0
    assert row["gate_stage2_ms"] is not None  # of the first pass, which was not pushed


async def test_a_second_objection_ends_the_task(both):
    both.tools.play("claude", {"write": SLUGIFY}, {"write": {"NOTES.md": "why\n"}})
    both.tools.play("codex", {"data": BAD})
    task = new_task()
    assert (await both.run(task))[0] == "failed"
    reason = (await both.row(task))["failure_reason"]
    assert "Codex's review still blocks after one revision; not pushing. [P1] loses text" in reason
    assert both.forge.pulls == [] and both.remote.branches() == {"integration"}


@pytest.mark.parametrize("play, said", [
    ({"refused": [429, "x"]}, "429"), ({"text": "looks fine"}, "form it was asked for"),
    ({"data": {"findings": []}}, "does not say whether"),
])  # fmt: skip
async def test_a_reviewer_without_a_verdict_is_named(both, monkeypatch, play, said):
    both.tools.play("codex", play)
    assert (await both.run(new_task()))[0] == "done"
    body = both.forge.pulls[0]["body"]
    assert re.search(rf"- not Codex: it gave no verdict \(.*{said}", body)
    monkeypatch.setattr(review_gate, "CODEX_REVIEW_REQUIRED", True)
    second = new_task()
    assert (await both.run(second))[0] == "given-back"
    assert "CODEX_REVIEW_REQUIRED=1" in (await both.row(second))["last_error"]


async def test_the_swarms_own_reviewers_when_their_switch_is_on(engine_lane, monkeypatch):
    it, asked = engine_lane, []
    monkeypatch.setattr(review_gate, "CODEX_REVIEW", True)
    verdicts = [review_gate.Verdict("revise", notes="say why"), review_gate.Verdict("push")]

    async def judge(self, diff, spec, base, cwd):
        flags = flow.codex_review.CODEX_REVIEW_FLAGS
        asked.append((diff, os.path.isfile(os.path.join(cwd, "slug.py")), flags, cwd))
        return verdicts.pop(0)

    monkeypatch.setattr(review_gate.ReviewGate, "judge", judge)
    it.tools.play("claude", {"write": SLUGIFY}, {"write": {"NOTES.md": "why\n"}})
    assert (await it.run(new_task()))[0] == "done" and asked == []  # an ordinary task: as before
    it.tools.play("claude", {"write": SLUGIFY}, {"write": {"NOTES.md": "why\n"}})
    assert (await it.run(new_task("[swarm-hard] slugify")))[0] == "done"
    assert len(asked) == 2 and asked[0][1] and "def slugify" in asked[0][0]
    # Codex would run here, on the machine: a .codex/config.toml in the change starts nothing
    assert f'{{"{asked[0][3]}"={{trust_level="untrusted"}}}}' in asked[0][2]
    assert "untrusted" not in flow.codex_review.CODEX_REVIEW_FLAGS
    assert "the swarm's own reviewers: no objection" in it.forge.pulls[1]["body"]


async def test_a_hard_task_that_stays_red_goes_to_the_escalation_lane(engine_lane, monkeypatch):
    monkeypatch.setenv("ROUTE_API_FALLBACK", "1")
    it, task = engine_lane, new_task("[swarm-hard] add slugify")
    it.tools.play("claude", {"write": RED})
    assert (await it.run(task))[0] == "escalated"
    held = await it.pool.fetchrow("SELECT * FROM escalations")
    assert "+    return text" in held["failing_diff"] and "hello-world" in held["gate_output"]
    assert await it.pool.fetchval("SELECT count(*) FROM outbox WHERE subject=$1",
                                  escalation.SUBJECT) == 1  # fmt: skip


# --- the lane itself -------------------------------------------------------------------------


class Queue:
    """JetStream, as much of it as the lane asks."""

    def __init__(self, tasks=(), consumers=()):
        self.kept = {n: t for n, t in enumerate(tasks, 3)}
        self.consumers = {name: None for name in consumers}
        self.waiting = [Message(t, seq=n) for n, t in self.kept.items()]

    async def consumer_info(self, stream, name):
        if name not in self.consumers:
            raise NotFoundError
        return self.consumers[name]

    async def add_consumer(self, stream, config):
        self.consumers[config.name] = config

    async def pull_subscribe(self, subject, durable, stream):
        assert durable in self.consumers and stream == "SWARM_TASKS"
        return self

    async def fetch(self, n, timeout):
        if not self.waiting:
            await asyncio.sleep(0.01)
            raise NatsTimeoutError
        return [self.waiting.pop(0)]

    async def get_msg(self, stream, seq, subject, next):
        assert next and subject == "swarm.tasks.engine.claude"
        for n, task in self.kept.items():
            if n >= seq:
                return types.SimpleNamespace(seq=n, data=task.SerializeToString())
        raise NotFoundError


async def test_a_missing_consumer_is_made_as_the_bootstrap_makes_it(tmp_path):
    """Field by field what scripts/bootstrap_jetstream.sh hands to the nats command."""
    queue = Queue()
    await lane.consumer(queue, "claude")
    fake = tmp_path / "bin"
    fake.mkdir()
    (fake / "nats").write_text(
        f'#!/bin/bash\ncase "$*" in *"consumer info"*) exit 1 ;; *"consumer add"*) '
        f'cp "${{@: -1}}" {tmp_path}/ ;; esac\n')  # fmt: skip
    (fake / "nats").chmod(0o755)
    env = {**os.environ, "PATH": f"{fake}:{os.environ['PATH']}"}
    script = os.path.join(ROOT, "scripts", "bootstrap_jetstream.sh")
    subprocess.run(["bash", script], env=env, check=True, capture_output=True)
    for name in ("claude", "codex"):
        made = json.loads((tmp_path / f"engine-{name}.json").read_text())
        assert made["filter_subject"] == f"swarm.tasks.engine.{name}"
    made = json.loads((tmp_path / "engine-claude.json").read_text())
    ours = queue.consumers["engine-claude"].as_dict()
    assert {k: v for k, v in ours.items() if v is not None and k in made} == made
    extra = {k: v for k, v in ours.items() if v not in (None, 0, False) and k not in made}
    assert extra in ({}, {"deliver_policy": "all", "replay_policy": "instant"})  # the defaults


async def test_a_task_whose_message_is_gone_is_queued_again(pool, engine_lane):
    there, unsent, lost, done, other = (new_task() for _ in range(5))
    for task in (there, unsent, lost):
        await insert(pool, task)
    await insert(pool, done, status="done")
    other.engine = "codex"
    await insert(pool, other)
    await pool.execute("INSERT INTO outbox(subject, msg_id, payload) VALUES($1, 'x', $2)",
                       "swarm.tasks.engine.claude", unsent.SerializeToString())  # fmt: skip
    queue = Queue([there])
    assert await lane.find_lost(pool, queue, "claude") == 1
    rows = await pool.fetch("SELECT * FROM outbox WHERE msg_id <> 'x'")
    assert [r["payload"] for r in rows] == [lost.SerializeToString()]
    assert rows[0]["subject"] == "swarm.tasks.engine.claude"
    assert await lane.find_lost(pool, queue, "claude") == 0  # it waits in the outbox now


async def test_after_trouble_the_lane_waits_longer_each_time(engine_lane, monkeypatch):
    it, slept, shown = engine_lane, [], []
    tasks = [new_task() for _ in range(4)]
    for task in tasks:
        await insert(it.pool, task)
    trouble = {"refused": [529, "overloaded"]}
    it.tools.play("claude", trouble, trouble, {"write": SLUGIFY}, trouble)
    real = asyncio.sleep
    monkeypatch.setattr(lane, "WAITS_S", (6000, 6300))  # and no beat's or timer's own sleep

    async def sleep(seconds):
        if seconds < 6000:
            return await real(seconds)
        slept.append(seconds)
        shown.append(await status.brief(it.pool))
        if len(slept) == 3:
            raise asyncio.CancelledError

    monkeypatch.setattr(lane.asyncio, "sleep", sleep)
    with pytest.raises(asyncio.CancelledError):
        async with it.lane.alive():
            await it.lane.work(Queue(tasks))
    assert slept == [6000, 6300, 6000]
    assert "4 tasks wait; a lane runs since" in shown[0][0]
    assert "(login) and takes none now: Claude Code: API Error" in shown[0][0]
    assert await it.pool.fetchval("SELECT count(*) FROM hosted_lanes") == 0


async def test_the_lane_ends_when_the_money_is_gone(engine_lane, monkeypatch):
    it, task = engine_lane, new_task()
    for name, value in {"HOSTED_AUTH_CLAUDE": "key", "HOSTED_BUDGET_USD": "1",
                        "HOSTED_TASK_USD": "2"}.items():  # fmt: skip
        monkeypatch.setenv(name, value)
    await insert(it.pool, task)
    queue = Queue([task])
    assert await it.lane.work(queue) == 1 and len(queue.waiting) == 1  # nothing was taken
    assert (await it.row(task))["status"] == "pending"


async def test_two_lanes_and_one_task(engine_lane):
    it, task = engine_lane, new_task()
    await insert(it.pool, task)
    got = await asyncio.gather(*(agent_worker.consume(it.pool, Message(task)) for _ in range(2)))
    assert sorted(got)[0] == "done" and len(it.tools.calls("claude")) == 1
    assert len(it.forge.pulls) == 1


# --- before anything is taken ------------------------------------------------------------------


@pytest.mark.parametrize("env, said", [
    ({"HOSTED_ENGINES": ""}, "HOSTED_ENGINES=claude in deploy/.env"),
    ({"HOSTED_AUTH_CLAUDE": "key"}, "HOSTED_BUDGET_USD is 0"),
    ({"HOSTED_MAX_TURNS": "x"}, "HOSTED_MAX_TURNS=x: it is a number"),
    ({"ESCALATION_GATE": "container", "RUNTIME": "no-such-runtime"}, "the sealed gate cannot run"),
])  # fmt: skip
async def test_a_lane_that_cannot_work_says_so_and_takes_nothing(
    engine_lane, monkeypatch, env, said):  # fmt: skip
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(lane.nats, "connect", None)  # it does not get that far
    with pytest.raises(SystemExit, match=f"{said}.*Nothing was taken from the queue."):
        await lane.main("claude")


async def test_a_lane_that_can_work_says_how(engine_lane, monkeypatch):
    said = await lane.check("claude")
    assert "Claude Code at" in said[0] and "signed in (max)" in said[0]
    assert "its sandbox holds here" in said[1] and "no other engine is turned on" in said[2]
    assert "the gate is NOT sealed" in said[3]
    monkeypatch.setenv("HOSTED_ENGINES", "claude,codex")
    assert (await lane.check("claude"))[2] == "codex reviews what this one writes"
    engine_lane.tools.put("codex", login="Not logged in", login_exit=1)
    monkeypatch.setattr(lane.session, "_usable", {})
    assert "codex is turned on and cannot review" in (await lane.check("claude"))[2]
    monkeypatch.setenv("HOSTED_SANDBOX", "off")
    assert "NOTHING HOLDS THE ENGINE" in (await lane.check("claude"))[1]
    engine_lane.bao.sealed = True
    with pytest.raises(lane.Refused, match="OpenBao gave no Forgejo token"):
        await lane.check("claude")


# --- make status -----------------------------------------------------------------------------


async def test_status_says_what_waits_and_why(pg, monkeypatch):
    for name in ("HOSTED_ENGINES", "HOSTED_BUDGET_USD", "HOSTED_TASK_USD"):
        monkeypatch.delenv(name, raising=False)
    await insert(pg, new_task(engine=""))
    assert await status.brief(pg) == []  # nothing here is an engine's
    await insert(pg, new_task())
    (line,) = await status.brief(pg)
    assert "engine claude: 1 task waits; claude is not in HOSTED_ENGINES" in line
    monkeypatch.setenv("HOSTED_ENGINES", "claude")
    await insert(pg, new_task())
    (line,) = await status.brief(pg)
    assert "2 tasks wait; no lane runs: make engine-lane ENGINE=claude" in line
    monkeypatch.setattr(agent_worker, "WORKER_ID", "engine-claude-1")
    await lane.Lane("claude", pg).shows()
    (line,) = await status.brief(pg)
    assert re.search(r"a lane runs since \w+ \d\d \d\d:\d\d \(login\) and is ready", line)
    await pg.execute("UPDATE tasks SET status='claimed', claimed_by='engine-claude-1' "
                     "WHERE engine='claude'")  # fmt: skip
    assert "no task waits; a lane runs" in (await status.brief(pg))[0]
    assert "works on a task" in (await status.brief(pg))[0]
    await pg.execute("UPDATE hosted_lanes SET beat_at = now() - interval '2 minutes'")
    assert await status.brief(pg) == []  # a lane that died, and nothing waits


async def test_status_says_what_was_spent(pg, monkeypatch):
    monkeypatch.setenv("HOSTED_BUDGET_USD", "20")
    monkeypatch.setenv("HOSTED_TASK_USD", "3")
    await pg.execute("INSERT INTO hosted_runs(engine, mode, purpose, outcome, finished_at) "
                     "VALUES('claude', 'login', 'write', 'ok', now())")  # fmt: skip
    assert await status.brief(pg) == []  # a sign-in's runs cost nothing here
    await pg.execute("INSERT INTO hosted_runs(engine, mode, purpose, reserved_usd, cost_usd, "
                     "finished_at) VALUES('claude', 'key', 'write', 3, 1.25, now())")  # fmt: skip
    line = "  hosted engines: $1.25 of $20.00 spent (HOSTED_BUDGET_USD)"
    assert await status.brief(pg) == [line]
    await ledger.begin(pg, engine="codex", mode="key", purpose="write",
                       task_id=str(uuid.uuid4()), model="x")  # fmt: skip
    (line,) = await status.brief(pg)
    assert "$4.25 of $20.00" in line and "$3.00 of it held by runs that are going on" in line


def test_an_ordinary_worker_has_no_runner_of_its_own():
    assert agent_worker.RUNNER is None
    fields = {f.name for f in dataclasses.fields(sandbox.RunResult)}
    assert "extra" in fields  # what the lane's sections travel in
