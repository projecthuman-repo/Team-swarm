# ruff: noqa: F811 - fixtures are imported, then requested by name
"""Code-quality round Q16, group G2 (D-078) — commit, push and pull requests.

C04: aider's own `.gitignore` edit and its files are no change. C05: a POST
/pulls whose response was lost (or that meets another run's pull request)
reuses the open one. C06: the push is checked on the branch (HEAD), not the
working tree. C46: SWARM_PUSH_FORCE=0 pushes without --force. C47:
SWARM_ROUND_METRICS=0 writes only the v4.1 metrics, only after a success.
Scripted engine (Q0), real Postgres, a bare remote, the fake Forgejo API.
"""

import os
import subprocess
import sys
import types
import uuid

import pytest
import requests

from agent import agent_worker, escalation_worker, pull_requests, sandbox, sla_metrics
from tests.swarm_fixtures import FAKE_ENGINE, GIT_ENV, forge, git, scripted  # noqa: F401
from tests.test_q0_scripted_engine import SLUGIFY, worker  # noqa: F401
from tests.test_q16_equivalence import RESTORING
from tests.test_r11_flow import GOOD_PATCH, forgejo  # noqa: F401
from tests.test_r11_flow import branches as lane_branches
from tests.test_r11_flow import new_task as lane_task
from tests.test_r12_delivery import Message, insert, pool, row  # noqa: F401
from tests.test_r20_claim_lost import new_task

# What aider 0.86.2 does on every start with its default --gitignore
# (aider/main.py check_gitignore): `.aider*` appended to .gitignore unless git
# already ignores `.aider`; then its chat history and tag cache in the repo.
AIDER_LIKE = f"""
import os, subprocess, sys
if subprocess.run(["git", "check-ignore", "-q", ".aider"]).returncode != 0:
    with open(".gitignore", "a") as f:
        f.write(".aider*\\n")
with open(".aider.chat.history.md", "a") as f:
    f.write("# aider chat started\\n")
os.makedirs(".aider.tags.cache.v4", exist_ok=True)
with open(".aider.tags.cache.v4/cache.db", "w") as f:
    f.write("tags")
os.execv(sys.executable, [sys.executable, {FAKE_ENGINE!r}, *sys.argv[1:]])
"""


@pytest.fixture(autouse=True)
def switches(monkeypatch):
    for name in ("SWARM_COMMIT_WORK", "ALLOW_EMPTY_CHANGE", "SWARM_PUSH_FORCE",
                 "SWARM_ROUND_METRICS", "SWARM_AUTO_MERGE", "FORGEJO_BASE_BRANCH"):  # fmt: skip
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(pull_requests, "BACKOFF_S", 0)


@pytest.fixture
def aider_like(scripted, monkeypatch):
    wrapper = scripted.tmp / "aider_like.py"
    wrapper.write_text(AIDER_LIKE)
    monkeypatch.setattr(sandbox, "ENGINE_CMD", f"{sys.executable} {wrapper} {{message}}")
    return scripted


async def run(pool, task=None):
    task = task or new_task(title="add slugify")
    await insert(pool, task)
    return await run_existing(pool, task)


async def run_existing(pool, task):
    m = Message(task)
    outcome = await agent_worker.process(pool, m)
    return task, m, outcome, await row(pool, task)


def seed_branch(bare, branch, tmp, message="earlier delivery"):
    """The remote already has `branch` with one more commit on the base."""
    clone = tmp / f"seed-{uuid.uuid4().hex[:6]}"
    git(tmp, "clone", "-q", str(bare), str(clone))
    git(clone, "checkout", "-q", "-b", branch)
    (clone / "earlier.py").write_text("X = 1\n")
    git(clone, "add", "-A")
    git(clone, "commit", "-qm", message)
    git(clone, "push", "-q", "origin", branch)


# --- C04: aider's own bookkeeping is no change -----------------------------------------


def test_aider_leaves_gitignore_alone_with_the_sandbox_excludes(tmp_path):
    """The premise, with the installed aider's own check: `.aider*` in
    .git/info/exclude (as the sandbox writes it) and aider edits nothing."""
    aider_main = pytest.importorskip("aider.main")
    io = types.SimpleNamespace(
        tool_output=lambda *a, **k: None,
        tool_error=lambda *a, **k: None,
        read_text=lambda p: open(p).read(),
        write_text=lambda p, c: open(p, "w").write(c),
    )
    for excludes, edited in ((("__pycache__/",), True), (sandbox._SCRATCH_EXCLUDES, False)):
        repo = tmp_path / f"r{int(edited)}"
        repo.mkdir()
        git(repo, "init", "-q")
        (repo / ".gitignore").write_text("__pycache__/\n")
        (repo / ".git" / "info").mkdir(exist_ok=True)
        (repo / ".git" / "info" / "exclude").write_text("\n".join(excludes) + "\n")
        aider_main.check_gitignore(str(repo), io, ask=False)
        assert (".aider*" in (repo / ".gitignore").read_text()) is edited


async def test_an_aider_run_that_changes_nothing_is_red_and_never_pushed(pool, aider_like, worker):
    aider_like.play([{"print": "I looked around."}])
    task, m, outcome, r = await run(pool)
    assert outcome == "failed" and [v for v, _ in m.calls] == ["term"]
    assert r["failure_reason"].startswith("no change produced")
    assert f"feature/{task.task_id}" not in aider_like.branches()


async def test_an_aider_run_pushes_its_change_without_its_files(pool, aider_like, worker):
    aider_like.play([{"write": SLUGIFY}])
    task, _, outcome, r = await run(pool)
    assert outcome == "done"
    branch = f"feature/{task.task_id}"
    files = git(aider_like.path, "ls-tree", "-r", "--name-only", branch).split()
    assert ".gitignore" not in files and not any(f.startswith(".aider") for f in files)
    assert (r["changed_files"], r["changed_lines"]) == (2, 7)  # slug.py and its test only


# --- C05: a lost or refused POST /pulls reuses the open pull request ------------------


def _pr_inputs():
    task = new_task(title="add slugify")
    return task, sandbox.RunResult(branch=f"feature/{task.task_id}", first_pass_green=True)


def _lossy(monkeypatch, *, create=True, times=1):
    """POST /pulls: the server acts (create=True), the client sees a ReadTimeout."""
    real, calls, lost = requests.request, [], {"n": 0}

    def request(method, url, **kw):
        calls.append(f"{method} {url.split('/sandbox-repo', 1)[1]}")
        if method == "POST" and url.endswith("/pulls") and lost["n"] < times:
            lost["n"] += 1
            if create:
                real(method, url, **kw)
            raise requests.ReadTimeout("read timed out")
        return real(method, url, **kw)

    monkeypatch.setattr(requests, "request", request)
    return calls


def test_a_lost_post_response_reuses_the_pull_request_it_created(forge, monkeypatch):
    forge.protections["integration"] = {"enable_status_check": True,
                                        "status_check_contexts": ["gates"]}  # fmt: skip
    calls = _lossy(monkeypatch)
    task, result = _pr_inputs()
    pr = pull_requests.open_pull_request("tok", task, result)
    (only,) = forge.pulls
    assert (pr["number"], pr["reused"], pr["armed"]) == (only["number"], True, True)
    assert calls.count("POST /pulls") == 2  # the retry met Forgejo's 409
    assert forge.merges == [{"number": only["number"], "Do": "merge",
                             "merge_when_checks_succeed": True}]  # fmt: skip


def test_a_409_from_another_run_reuses_its_pull_request(forge, monkeypatch):
    task, result = _pr_inputs()
    real = requests.request

    def request(method, url, **kw):
        resp = real(method, url, **kw)
        if method == "GET" and url.endswith(result.branch) and not forge.pulls:
            # another run of the task opens it between this GET and the POST
            forge.pulls.append({"number": 9, "state": "open", "head": {"ref": result.branch},
                                "base": {"ref": "integration"}, "html_url": "u9"})  # fmt: skip
        return resp

    monkeypatch.setattr(requests, "request", request)
    pr = pull_requests.open_pull_request("tok", task, result)
    assert (pr["number"], pr["reused"], len(forge.pulls)) == (9, True, 1)


def test_no_pull_request_after_a_lost_post_is_still_not_opened(forge, monkeypatch):
    _lossy(monkeypatch, create=False, times=pull_requests.RETRIES)
    task, result = _pr_inputs()
    with pytest.raises(pull_requests.PullRequestNotOpened, match="read timed out"):
        pull_requests.open_pull_request("tok", task, result)
    assert forge.pulls == []


async def test_through_the_worker_a_lost_post_is_done_with_its_pr(
    pool, scripted, forge, worker, monkeypatch
):
    monkeypatch.setenv("SWARM_OPEN_PR", "1")
    _lossy(monkeypatch)
    scripted.play([{"write": SLUGIFY, "commit": "add slugify"}])
    task, m, outcome, r = await run(pool)
    assert outcome == "done" and [v for v, _ in m.calls] == ["ack"]
    (pr,) = forge.pulls
    assert r["pr_number"] == pr["number"]


# --- C06: the push is checked on the branch, not the working tree ----------------------


async def test_commit_work_off_alone_never_pushes_a_branch_equal_to_its_base(
    pool, scripted, worker, monkeypatch
):
    monkeypatch.setenv("SWARM_COMMIT_WORK", "0")  # ALLOW_EMPTY_CHANGE at its default 0
    scripted.play([{"write": SLUGIFY}])  # edits, never commits: HEAD stays the base
    task, m, outcome, r = await run(pool)
    assert outcome == "failed" and [v for v, _ in m.calls] == ["term"]
    assert r["failure_reason"].startswith("no change produced: the branch equals its base")
    assert f"feature/{task.task_id}" not in scripted.branches()


async def test_commit_work_off_with_an_engine_that_commits_is_pushed(
    pool, scripted, worker, monkeypatch
):
    monkeypatch.setenv("SWARM_COMMIT_WORK", "0")
    scripted.play([{"write": SLUGIFY, "commit": "add slugify"}])
    task, _, outcome, _ = await run(pool)
    assert outcome == "done"
    assert scripted.log(f"feature/{task.task_id}") == ["add slugify", "base"]


# --- C46: SWARM_PUSH_FORCE ---------------------------------------------------------------


async def test_by_default_the_push_replaces_the_tasks_branch(pool, scripted, worker):
    task = new_task(title="add slugify")
    seed_branch(scripted.path, f"feature/{task.task_id}", scripted.tmp)
    scripted.play([{"write": SLUGIFY, "commit": "add slugify"}])
    _, _, outcome, _ = await run(pool, task)
    assert outcome == "done"
    assert scripted.log(f"feature/{task.task_id}") == ["add slugify", "base"]


async def test_push_force_0_leaves_an_existing_branch_alone(pool, scripted, worker, monkeypatch):
    monkeypatch.setenv("SWARM_PUSH_FORCE", "0")
    task = new_task(title="add slugify")
    branch = f"feature/{task.task_id}"
    seed_branch(scripted.path, branch, scripted.tmp, message="human review commit")
    scripted.play([{"write": SLUGIFY, "commit": "add slugify"}])
    _, _, outcome, r = await run(pool, task)
    assert outcome == "failed" and "git exited 1" in r["failure_reason"]  # as fb32d6a
    assert scripted.log(branch) == ["human review commit", "base"]
    scripted.play([{"write": SLUGIFY, "commit": "add slugify"}])
    task, _, outcome, _ = await run(pool)  # a new branch is pushed as ever
    assert outcome == "done" and scripted.log(f"feature/{task.task_id}")[0] == "add slugify"


def _lane_seed(forgejo, branch, tmp):
    clone = tmp / "lane-seed"
    subprocess.run(["git", "clone", "-q", str(forgejo.path), str(clone)], env=GIT_ENV, check=True)
    for cmd in (["checkout", "-q", "-b", branch], ["commit", "-q", "--allow-empty", "-m", "mine"],
                ["push", "-q", "origin", branch]):  # fmt: skip
        subprocess.run(["git", *cmd], cwd=clone, env=GIT_ENV, check=True)


def _lane_log(forgejo, branch):
    return git(forgejo.path, "log", "--format=%s", branch).splitlines()


async def test_the_lane_pushes_without_force_when_switched_off(forgejo, monkeypatch, tmp_path):
    monkeypatch.setenv("ESCALATION_GATE", "host")
    monkeypatch.setenv("SWARM_PUSH_FORCE", "0")
    task = lane_task()
    _lane_seed(forgejo, task.branch, tmp_path)
    with pytest.raises(sandbox.PoisonError):
        await sandbox.run_escalated_patch(task, "leased-tok", sandbox.extract_patch(GOOD_PATCH))
    assert _lane_log(forgejo, task.branch) == ["mine", "init"]
    monkeypatch.delenv("SWARM_PUSH_FORCE")  # the default: replaced
    await sandbox.run_escalated_patch(task, "leased-tok", sandbox.extract_patch(GOOD_PATCH))
    assert _lane_log(forgejo, task.branch)[0].startswith("escalated: ")
    assert task.branch in lane_branches(forgejo)


# --- C47: SWARM_ROUND_METRICS -------------------------------------------------------------

METRICS = ("first_pass_green", "repair_cycles", "tokens_spent", "gate_stage1_ms",
           "gate_stage2_ms", "changed_files", "changed_lines", "gate_types_ms")  # fmt: skip
RED = {"tests/test_red.py": "def test_red():\n    assert False\n"}


@pytest.fixture
def restoring(monkeypatch):
    """Every switch of the round at its restoring value, the new ones included."""
    for name, value in {**RESTORING, "SWARM_PUSH_FORCE": "0", "SWARM_ROUND_METRICS": "0"}.items():
        monkeypatch.setenv(name, value)


async def test_restoring_a_failed_run_writes_no_metrics(pool, scripted, worker, restoring):
    scripted.play([{"write": RED, "commit": "red"}, {"print": "no idea"}])
    task = new_task(title="add slugify")
    await insert(pool, task)
    before = {k: (await row(pool, task))[k] for k in METRICS}
    sla = dict(await sla_metrics.first_pass(pool, 1))
    _, _, outcome, r = await run_existing(pool, task)
    assert outcome == "failed" and r["failure_reason"].startswith("red after")
    assert {k: r[k] for k in METRICS} == before  # as fb32d6a: nothing written
    assert dict(await sla_metrics.first_pass(pool, 1)) == sla  # not counted as measured


async def test_restoring_a_green_run_writes_only_the_v41_metrics(pool, scripted, worker, restoring):
    scripted.play([{"write": SLUGIFY, "commit": "add slugify"}])
    _, _, outcome, r = await run(pool)
    assert outcome == "done" and (r["first_pass_green"], r["repair_cycles"]) == (True, 0)
    assert r["tokens_spent"] and r["gate_stage1_ms"] is not None
    assert (r["changed_files"], r["changed_lines"], r["gate_types_ms"]) == (None, None, None)


async def test_by_default_a_failed_run_has_its_metrics(pool, scripted, worker):
    scripted.play([{"write": RED, "commit": "red"}, {"print": "no idea"}])
    _, _, outcome, r = await run(pool)
    assert outcome == "failed"
    assert (r["first_pass_green"], r["changed_files"]) == (False, 1)


async def test_restoring_the_lane_writes_only_its_stage_timings(pool, monkeypatch, tmp_path):
    from tests.test_q4_pull_requests import seed_remote
    from tests.test_r20_claim_lost import staged

    monkeypatch.setenv("SWARM_ROUND_METRICS", "0")
    monkeypatch.setattr(escalation_worker, "emit_trace", lambda *a, **k: None)
    seed_remote(tmp_path, monkeypatch)
    task = await staged(pool)

    async def escalate(spec, diff, out):
        return GOOD_PATCH

    assert await escalation_worker.process(pool, Message(task), escalate, lambda n: "lane-tok")
    r = await row(pool, task)
    assert r["status"] == "done" and r["gate_stage2_ms"] is not None
    assert (r["changed_files"], r["changed_lines"]) == (None, None)


def test_the_switches_are_documented():
    root = os.path.join(os.path.dirname(__file__), "..")
    with open(os.path.join(root, ".env.example")) as f:
        text = f.read()
    assert "#SWARM_PUSH_FORCE=1" in text and "#SWARM_ROUND_METRICS=1" in text
