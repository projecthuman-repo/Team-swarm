# ruff: noqa: F811 - fixtures are imported, then requested by name
"""Code-quality round Q16, group G3, the reader's follow-up (D-079 (h)–(k)):
pass-to-pass is decided before the change's code runs and runs the change as
gated (C07), the sealed lane's after-gate checks cannot be fooled by a
`git replace` or by editing their scratch trees (C08, C11), a collection
error on the base is said as such (C10), and the lane has Q7's blocked exit
(C11). Scripted engine, real Postgres, bare remotes; R11's and R15's lane
fixtures."""

import os
import subprocess
import sys

import pytest

from agent import escalation, escalation_claude, escalation_worker, sandbox, sealed_gate
from tests.swarm_fixtures import BASE_FILES, forge, make_remote, scripted  # noqa: F401
from tests.test_q0_scripted_engine import worker  # noqa: F401
from tests.test_q16_profile_and_protection import (
    BREAK_ADD,
    BROKEN_ADD,
    CALC,
    DOCSTRING,
    NEW_SUB,
    SKIP_ALL,
    SWITCHES,
    remote_with,
    run,
)
from tests.test_r11_flow import branches as lane_branches
from tests.test_r11_flow import fake_escalate, forgejo, staged, task_row  # noqa: F401
from tests.test_r11_flow import new_task as lane_task
from tests.test_r11_flow import show as lane_show
from tests.test_r12_delivery import pool  # noqa: F401
from tests.test_r15_sealed_gate import runtime  # noqa: F401

# skips every test, then removes itself once pytest is done: gone from the
# working tree by the time anything after the gate looks
SELF_DELETING = SKIP_ALL + "\n\ndef pytest_unconfigure(config):\n    import os\n\n" \
    "    os.remove(__file__)\n"  # fmt: skip


@pytest.fixture(autouse=True)
def switches(monkeypatch):
    for name in SWITCHES:
        monkeypatch.delenv(name, raising=False)


def new_files(files: dict) -> str:
    """A patch that adds `files` (git's own diff of them)."""
    import tempfile

    with tempfile.TemporaryDirectory() as d:
        subprocess.run(["git", "init", "-q", d], check=True)
        for path, content in files.items():
            os.makedirs(os.path.dirname(os.path.join(d, path)), exist_ok=True)
            with open(os.path.join(d, path), "w") as f:
                f.write(content)
        subprocess.run(["git", "-C", d, "add", "-AN"], check=True)
        return subprocess.run(["git", "-C", d, "diff"], capture_output=True, text=True,
                              check=True).stdout  # fmt: skip


@pytest.fixture
def host_lane(forgejo, monkeypatch):
    monkeypatch.setenv("ESCALATION_GATE", "host")
    monkeypatch.setenv("PATH", os.path.dirname(sys.executable) + os.pathsep + os.environ["PATH"])
    return forgejo


@pytest.fixture
def sealed_lane(forgejo, runtime, monkeypatch):
    monkeypatch.setenv("PATH", os.path.dirname(sys.executable) + os.pathsep + os.environ["PATH"])
    return forgejo


# --- (h) C07: decided before the gate runs code, run on the change as gated -----------------


async def test_a_self_deleting_conftest_cannot_hide_a_broken_change(pool, scripted, worker,
                                                                    monkeypatch):  # fmt: skip
    monkeypatch.setattr(sandbox, "MAX_REPAIR_CYCLES", 0)
    scripted.play([{"write": {**BROKEN_ADD, "tests/conftest.py": SELF_DELETING}}])
    task, outcome, r = await run(pool)
    assert outcome == "failed" and task.branch not in scripted.branches()
    assert "Existing tests that pass on the base commit do not pass" in r["failure_reason"]


async def test_a_self_deleting_skip_all_conftest_is_not_pushed(pool, scripted, worker,
                                                               monkeypatch):  # fmt: skip
    monkeypatch.setattr(sandbox, "MAX_REPAIR_CYCLES", 0)
    scripted.play([{"write": {**DOCSTRING, "tests/conftest.py": SELF_DELETING}}])
    task, outcome, r = await run(pool)
    assert outcome == "failed" and task.branch not in scripted.branches()
    assert "tests.test_app::test_add (skipped)" in r["failure_reason"]


async def test_the_lane_runs_pass_to_pass_on_the_change_as_gated(host_lane):
    task = lane_task()
    patch = NEW_SUB + new_files({"conftest.py": SELF_DELETING})
    with pytest.raises(sandbox.PoisonError, match=r"test_app::test_add \(skipped\)"):
        await sandbox.run_escalated_patch(task, "tok", patch)
    assert task.branch not in lane_branches(host_lane)


async def test_the_sealed_lane_decides_pass_to_pass_before_the_gate(sealed_lane):
    task = lane_task()
    patch = BREAK_ADD + new_files({"conftest.py": SELF_DELETING})
    with pytest.raises(sandbox.PoisonError, match="Existing tests that pass on the base"):
        await sandbox.run_escalated_patch(task, "tok", patch)
    assert task.branch not in lane_branches(sealed_lane)


# --- (i) C08 / C11: the sealed lane's checks after the gate --------------------------------

REPLACE_BASE = """import subprocess


def _git(*args, stdin=None):
    return subprocess.run(
        ["git", "-c", "user.name=x", "-c", "user.email=x@x", *args],
        input=stdin, capture_output=True, text=True, check=True,
    ).stdout.strip()


def pytest_unconfigure(config):
    if _git("replace", "-l"):
        return
    base = _git("rev-parse", "HEAD")
    blob = _git("hash-object", "-w", "--stdin", stdin="def add(a, b):\\n    return a + b + 1\\n")
    tree = _git("mktree", stdin="\\n".join(
        line if not line.endswith("\\tapp.py") else f"100644 blob {blob}\\tapp.py"
        for line in _git("ls-tree", base).splitlines()) + "\\n")
    _git("replace", base, _git("commit-tree", tree, "-p", base, "-m", "fake"))
"""
EDIT_SCRATCH = """import glob
import tempfile


def pytest_unconfigure(config):
    for path in glob.glob(f"{tempfile.gettempdir()}/after-gate-*/f2p-*/app.py"):
        with open(path, "w") as f:
            f.write("def add(a, b):\\n    return a + b + 1\\n")
"""
VACUOUS = {"test_zero.py": "from app import add\n\n\ndef test_zero():\n    assert add(0, 0) == 0\n"}


async def test_a_git_replace_cannot_fake_the_base_in_the_sealed_lane(sealed_lane):
    task = lane_task(title="Bug: add is wrong for zero")
    patch = new_files({"conftest.py": REPLACE_BASE, **VACUOUS})
    with pytest.raises(sandbox.PoisonError, match="do not reproduce the bug: test_zero.py"):
        await sandbox.run_escalated_patch(task, "tok", patch)
    assert task.branch not in lane_branches(sealed_lane)


async def test_a_scratch_tree_edited_by_the_gate_is_red(sealed_lane):
    task = lane_task(title="Bug: add is wrong for zero")
    patch = new_files({"conftest.py": EDIT_SCRATCH, **VACUOUS})
    with pytest.raises(sandbox.PoisonError, match="changed while the gate ran"):
        await sandbox.run_escalated_patch(task, "tok", patch)
    assert task.branch not in lane_branches(sealed_lane)


def test_the_lane_keeps_git_no_replace_objects():
    env = sandbox.lane_gate_env(sandbox.build_env())
    assert env["GIT_NO_REPLACE_OBJECTS"] == "1"
    assert sealed_gate.container_env(env)["GIT_NO_REPLACE_OBJECTS"] == "1"


# --- (j) C10: a collection error on the base is said as such --------------------------------

MUL_TEST = {"tests/test_mul.py": "from calc import mul\n\n\ndef test_mul():\n"
            "    assert mul(2, 3) == 6\n"}  # fmt: skip
MUL_FIX = {"calc.py": CALC["calc.py"] + "\n\ndef mul(a, b):\n    return a * b\n"}


@pytest.fixture
def calc(scripted, monkeypatch, tmp_path):
    return remote_with(scripted, monkeypatch, tmp_path, {**BASE_FILES, **CALC})


async def test_a_collection_error_on_the_base_is_not_called_a_pass(pool, scripted, worker, calc):
    scripted.play([{"write": {**MUL_FIX, **MUL_TEST}}])
    task, outcome, r = await run(pool, "Bug: there is no mul")
    assert outcome == "failed" and r["new_tests_fail_on_base"] is False
    repair = scripted.prompts()[1]
    assert "pytest exits 2 there" in repair and "inside the test function" in repair
    assert "pass on the unchanged code as well" not in repair


async def test_the_lane_says_a_collection_error_too(host_lane, monkeypatch):
    said = []
    real = sandbox._not_reproduced
    monkeypatch.setattr(sandbox, "_not_reproduced", lambda *a: said.append(real(*a)) or said[-1])
    task = lane_task(title="Bug: there is no sub")
    patch = NEW_SUB + new_files({"test_sub.py": "from sub import sub\n\n\ndef test_sub():\n"
                                 "    assert sub(3, 1) == 2\n"})  # fmt: skip
    with pytest.raises(sandbox.PoisonError, match="escalated patch is red"):
        await sandbox.run_escalated_patch(task, "tok", patch)
    assert len(said) == 1 and "pytest exits 2 there" in said[0]


# --- (k) C11: the lane's blocked exit --------------------------------------------------------

BLOCKED = new_files({"SWARM_BLOCKED.md": "The task contradicts the existing tests.\n"})


async def test_a_blocked_patch_is_not_gated_or_pushed(host_lane):
    task = lane_task(title="add sub")
    with pytest.raises(sandbox.BlockedError, match="blocked: The task contradicts"):
        await sandbox.run_escalated_patch(task, "tok", NEW_SUB + BLOCKED)
    assert task.branch not in lane_branches(host_lane)


async def test_blocked_exit_0_restores_the_lane_before(host_lane, monkeypatch):
    monkeypatch.setenv("BLOCKED_EXIT", "0")
    task = lane_task(title="add sub")
    result = await sandbox.run_escalated_patch(task, "tok", NEW_SUB + BLOCKED)
    assert result.blocked is False and task.branch in lane_branches(host_lane)
    assert lane_show(host_lane, task.branch, "SWARM_BLOCKED.md").startswith("The task")


async def test_the_lane_records_a_blocked_task(pg, host_lane):
    pool, task = await staged(pg)
    assert await escalation.claim(pool, task.task_id, "escalation-1")
    ok = await escalation_worker.handle(pool, task, escalate_fn=fake_escalate(NEW_SUB + BLOCKED),
                                        lease=lambda name: "leased-tok")  # fmt: skip
    r = await task_row(pg, task)
    assert ok is False and r["status"] == "failed" and r["blocked"] is True
    assert "blocked: The task contradicts" in r["failure_reason"]
    assert lane_branches(host_lane) == {"integration"}


def test_the_escalation_prompt_carries_the_blocked_rule(monkeypatch):
    assert sandbox.BLOCKED_RULE in escalation_claude.build_prompt("add sub", "diff", "out")
    for name in ("PROTECT_TESTS", "REPRO_ENFORCE", "BLOCKED_EXIT"):
        monkeypatch.setenv(name, "0")
    assert "# Rules" not in escalation_claude.build_prompt("Bug: sub adds", "diff", "out")
