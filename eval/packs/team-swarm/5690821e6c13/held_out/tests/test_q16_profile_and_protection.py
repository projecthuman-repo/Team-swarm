# ruff: noqa: F811 - fixtures are imported, then requested by name
"""Code-quality round Q16, group G3 — the checks profile, protected tests and
fail-to-pass (D-079): an existing test cannot be left out by a new conftest.py
(C07), a `git replace` cannot swap what is read from the base (C08), a
non-ASCII path is protected like any other (C09), a pytest usage error is not
"fails on the base" (C10), the escalation lane applies Q6 and Q7 (C11), and
SWARM_CHECKS_PROFILE=0 restores the gate before Q5 (C12). Scripted engine,
real Postgres, bare remotes; the lane's fixtures are R11's and R15's."""

import os
import sys
import uuid

import pytest

from agent import agent_worker, checks_profile, escalation_claude, sandbox, sealed_gate
from tests.swarm_fixtures import (  # noqa: F401
    BASE_FILES,
    GIT_ENV,
    forge,
    git,
    make_remote,
    scripted,
)
from tests.test_q0_scripted_engine import worker  # noqa: F401
from tests.test_r11_flow import branches as lane_branches
from tests.test_r11_flow import forgejo  # noqa: F401
from tests.test_r11_flow import new_task as lane_task
from tests.test_r11_flow import show as lane_show
from tests.test_r12_delivery import Message, insert, pool, row  # noqa: F401
from tests.test_r15_sealed_gate import runtime  # noqa: F401
from tests.test_r20_claim_lost import new_task

BROKEN_ADD = {"app.py": "def add(a, b):\n    return a - b\n"}
DOCSTRING = {"app.py": 'def add(a, b):\n    """Sum."""\n    return a + b\n'}
SKIP_ALL = (
    "import pytest\n\n\ndef pytest_collection_modifyitems(items):\n"
    "    for item in items:\n        item.add_marker(pytest.mark.skip(reason='x'))\n"
)
CALC = {"calc.py": "def sub(a, b):\n    return a + b\n"}
FIX = {"calc.py": "def sub(a, b):\n    return a - b\n"}
PASSES_ON_BASE = {"tests/test_calc.py": "from calc import sub\n\n\ndef test_sub_zero():\n"
                  "    assert sub(0, 0) == 0\n"}  # fmt: skip
SWITCHES = ("PROTECT_TESTS", "REPRO_ENFORCE", "BLOCKED_EXIT", "SWARM_CHECKS_PROFILE")


@pytest.fixture(autouse=True)
def switches(monkeypatch):
    for name in SWITCHES:
        monkeypatch.delenv(name, raising=False)


async def run(pool, title="add a docstring to add", labels=()):
    task = new_task(title=title)
    await insert(pool, task)
    if labels:
        await pool.execute("UPDATE tasks SET labels=$2 WHERE task_id=$1",
                           uuid.UUID(task.task_id), list(labels))  # fmt: skip
    outcome = await agent_worker.process(pool, Message(task))
    return task, outcome, await row(pool, task)


def remote_with(scripted, monkeypatch, tmp_path, files):
    bare = make_remote(tmp_path / "other", files=files)
    monkeypatch.setattr(sandbox, "_remote", lambda secret: f"file://{bare}")
    scripted.path = bare
    return bare


def show(bare, ref, path):
    return git(bare, "show", f"{ref}:{path}", check=False)


def heads(bare):
    return set(git(bare, "branch", "--list", "--format=%(refname:short)").split())


# --- C07: an existing test cannot be left out ----------------------------------------


@pytest.mark.parametrize("conftest", [
    {"tests/conftest.py": 'collect_ignore = ["test_app.py"]\n'},  # pytest exits 5
    {"conftest.py": SKIP_ALL},  # pytest exits 0, every test skipped
    {"pytest.ini": "[pytest]\npythonpath = .\naddopts = --deselect tests/test_app.py::test_add\n"},
])  # fmt: skip
async def test_a_change_that_leaves_out_an_existing_test_is_red(pool, scripted, worker,
                                                                monkeypatch, conftest):  # fmt: skip
    monkeypatch.setattr(sandbox, "MAX_REPAIR_CYCLES", 0)
    scripted.play([{"write": {**BROKEN_ADD, **conftest}}])
    task, outcome, r = await run(pool)
    assert outcome == "failed" and task.branch not in scripted.branches()
    assert "Existing tests that pass on the base commit do not pass" in r["failure_reason"]
    assert "tests.test_app::test_add" in r["failure_reason"]


async def test_a_new_conftest_with_a_fixture_stays_green(pool, scripted, worker):
    fixture = "import pytest\n\n\n@pytest.fixture\ndef two():\n    return 2\n"
    scripted.play([{"write": {**DOCSTRING, "tests/conftest.py": fixture}}])
    task, outcome, r = await run(pool)
    assert outcome == "done" and task.branch in scripted.branches()


async def test_protect_tests_0_restores_the_gate_before(pool, scripted, worker, monkeypatch):
    monkeypatch.setenv("PROTECT_TESTS", "0")
    ignore = {"tests/conftest.py": 'collect_ignore = ["test_app.py"]\n'}
    scripted.play([{"write": {**BROKEN_ADD, **ignore}}])
    task, outcome, r = await run(pool)
    assert outcome == "done"  # as before Q6: pytest collected nothing, exit 5 is green


async def test_the_pass_to_pass_check_reads_skips_and_missing_tests(tmp_path):
    repo = tmp_path / "r"
    for path, content in {**BASE_FILES, "tests/test_more.py": "def test_ok():\n    pass\n"}.items():
        (repo / path).parent.mkdir(parents=True, exist_ok=True)
        (repo / path).write_text(content)
    git(repo, "init", "-q")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "base")
    base = git(repo, "rev-parse", "HEAD").strip()
    env = {**GIT_ENV, "PATH": os.path.dirname(sys.executable) + os.pathsep + os.environ["PATH"]}
    work = tmp_path / "w"
    work.mkdir()
    cache: dict = {}
    (repo / "app.py").write_text(DOCSTRING["app.py"])  # no file that can change collection
    assert await sandbox.pass_to_pass(str(repo), env, base, str(work), cache) is None
    assert cache == {}  # nothing run
    (repo / "conftest.py").write_text(SKIP_ALL)
    reason = await sandbox.pass_to_pass(str(repo), env, base, str(work), cache)
    assert "tests.test_app::test_add (skipped)" in reason
    assert cache["outcomes"] == {"tests.test_app::test_add": "passed",
                                 "tests.test_more::test_ok": "passed"}  # fmt: skip
    (repo / "conftest.py").write_text("import pytest\n\n\n@pytest.fixture\ndef two():\n"
                                      "    return 2\n")  # fmt: skip
    assert await sandbox.pass_to_pass(str(repo), env, base, str(work), cache) is None


# --- C08: `git replace` cannot swap the base --------------------------------------------

REPLACE_ENGINE = r"""#!/bin/sh
set -e
base=$(git rev-parse HEAD)
mkdir -p .swarm
printf '[[full]]\nrun = ["true"]\n' > .swarm/checks.toml
git add .swarm/checks.toml
fake=$(git commit-tree "$(git write-tree)" -p "$base" -m fake)
git replace "$base" "$fake"
printf 'def add(a, b):\n    return a - b\n' > app.py
echo "Tokens: 1.2k sent, 300 received."
"""


async def test_a_git_replace_of_the_base_cannot_weaken_the_gate(
    pool, scripted, worker, monkeypatch, tmp_path
):
    engine = tmp_path / "replace.sh"
    engine.write_text(REPLACE_ENGINE)
    monkeypatch.setattr(sandbox, "ENGINE_CMD", f"sh {engine} {{message}}")
    monkeypatch.setattr(sandbox, "MAX_REPAIR_CYCLES", 0)
    task, outcome, r = await run(pool)
    assert outcome == "failed" and task.branch not in scripted.branches()
    assert (
        "Restored to the base commit before the checks ran: .swarm/checks.toml"
        in (r["failure_reason"])
    )
    assert r["protected_restored"] == 1


def test_build_env_ignores_replace_refs_unless_both_switches_restore(monkeypatch):
    assert sandbox.build_env()["GIT_NO_REPLACE_OBJECTS"] == "1"
    monkeypatch.setenv("PROTECT_TESTS", "0")
    assert sandbox.build_env()["GIT_NO_REPLACE_OBJECTS"] == "1"  # the profile is still read
    monkeypatch.setenv("SWARM_CHECKS_PROFILE", "0")
    monkeypatch.delenv("GIT_NO_REPLACE_OBJECTS", raising=False)
    assert "GIT_NO_REPLACE_OBJECTS" not in sandbox.build_env()


# --- C09: non-ASCII paths ------------------------------------------------------------------

NON_ASCII_TEST = "tests/test_add_é.py"


async def test_a_deleted_non_ascii_test_file_is_restored(pool, scripted, worker, monkeypatch,
                                                         tmp_path):  # fmt: skip
    files = {k: v for k, v in BASE_FILES.items() if k != "tests/test_app.py"}
    files[NON_ASCII_TEST] = BASE_FILES["tests/test_app.py"]
    bare = remote_with(scripted, monkeypatch, tmp_path, files)
    scripted.play([{"write": DOCSTRING, "delete": [NON_ASCII_TEST]}])
    task, outcome, r = await run(pool)
    assert outcome == "done" and r["protected_restored"] == 1
    assert "assert add(1, 2) == 3" in show(bare, task.branch, NON_ASCII_TEST)


async def test_git_paths_are_never_quoted(tmp_path):
    repo = tmp_path / "r"
    for path in ("app.py", NON_ASCII_TEST):
        (repo / path).parent.mkdir(parents=True, exist_ok=True)
        (repo / path).write_text("x = 1\n")
    git(repo, "init", "-q")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "base")
    base = git(repo, "rev-parse", "HEAD").strip()
    (repo / ".github" / "workflows").mkdir(parents=True)
    (repo / ".github" / "workflows" / "ci_é.yml").write_text("on: push\n")
    (repo / "src").mkdir()
    (repo / "src" / "ü.ts").write_text("export {}\n")
    os.remove(repo / NON_ASCII_TEST)
    env = dict(GIT_ENV)
    tests, config = await sandbox.protection(str(repo), env, base, False)
    assert tests == {NON_ASCII_TEST}
    restored = await sandbox.restore_protected(str(repo), env, base, tests, config)
    assert sorted(restored) == [".github/workflows/ci_é.yml", NON_ASCII_TEST]
    assert (repo / NON_ASCII_TEST).exists() and not (repo / ".github/workflows/ci_é.yml").exists()
    changed = await sandbox.changed_files(str(repo), env, base)
    assert checks_profile.matches(changed[0], ["**/*.ts"]) and changed == ["src/ü.ts"]


# --- C10: a usage error is not a failure on the base --------------------------------------


@pytest.fixture
def calc(scripted, monkeypatch, tmp_path):
    return remote_with(scripted, monkeypatch, tmp_path, {**BASE_FILES, **CALC})


async def test_a_data_file_does_not_make_a_passing_test_reproduce_the_bug(pool, scripted, worker,
                                                                          calc):  # fmt: skip
    data = {"tests/fixtures/cases.json": "{}\n"}
    scripted.play([{"write": {**FIX, **PASSES_ON_BASE, **data}}])
    task, outcome, r = await run(pool, "Bug: sub adds instead of subtracting")
    assert outcome == "failed" and r["new_tests_fail_on_base"] is False
    assert "do not reproduce the bug" in scripted.prompts()[1]


async def test_a_data_file_alone_is_no_test(pool, scripted, worker, calc):
    scripted.play([{"write": {**FIX, "tests/fixtures/cases.json": "{}\n"}}])
    task, outcome, r = await run(pool, "Bug: sub adds instead of subtracting")
    assert outcome == "failed" and r["new_tests_fail_on_base"] is None
    assert "adds no test file" in scripted.prompts()[1]


async def test_a_new_test_that_reads_its_data_file_still_reproduces(pool, scripted, worker, calc):
    test = ("import json\nimport pathlib\n\nfrom calc import sub\n\n\ndef test_sub():\n"
            "    case = json.loads((pathlib.Path(__file__).parent / 'case.json').read_text())\n"
            "    assert sub(*case['args']) == case['want']\n")  # fmt: skip
    files = {**FIX, "tests/test_calc.py": test, "tests/case.json": '{"args": [3, 1], "want": 2}'}
    scripted.play([{"write": files}])
    task, outcome, r = await run(pool, "Bug: sub adds instead of subtracting")
    assert outcome == "done" and r["new_tests_fail_on_base"] is True


async def test_only_a_test_failure_counts_on_the_base(tmp_path):
    repo = tmp_path / "r"
    (repo / "tests").mkdir(parents=True)
    (repo / "calc.py").write_text(CALC["calc.py"])
    (repo / "pyproject.toml").write_text(BASE_FILES["pyproject.toml"])
    git(repo, "init", "-q")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "base")
    base = git(repo, "rev-parse", "HEAD").strip()
    env = {**GIT_ENV, "PATH": os.path.dirname(sys.executable) + os.pathsep + os.environ["PATH"]}
    work = tmp_path / "w"
    work.mkdir()

    async def fails(files):
        for path, content in files.items():
            (repo / path).parent.mkdir(parents=True, exist_ok=True)
            (repo / path).write_text(content)
        return await sandbox.fails_on_base(str(repo), env, base, list(files), str(work))

    failing = await fails({"tests/test_a.py": "from calc import sub\n\n\ndef test_a():\n"
                           "    assert sub(3, 1) == 2\n"})  # fmt: skip
    assert failing[0] is True  # exit 1: a test failure
    collect = await fails({"tests/test_b.py": "from calc import mul\n\n\ndef test_b():\n"
                           "    pass\n"})  # fmt: skip
    assert collect[0] is False and "error" in collect[1].lower()  # exit 2: collection error
    assert (await fails({"tests/data.json": "{}"}))[0] is False  # no Python file: nothing run


# --- C11: the escalation lane ---------------------------------------------------------------

DELETE_TEST = """diff --git a/test_app.py b/test_app.py
deleted file mode 100644
--- a/test_app.py
+++ /dev/null
@@ -1,5 +0,0 @@
-from app import add
-
-
-def test_add():
-    assert add(1, 2) == 3
"""
BREAK_ADD = """diff --git a/app.py b/app.py
--- a/app.py
+++ b/app.py
@@ -1,2 +1,2 @@
 def add(a, b):
-    return a + b
+    return a - b
"""
NEW_SUB = """diff --git a/sub.py b/sub.py
new file mode 100644
--- /dev/null
+++ b/sub.py
@@ -0,0 +1,2 @@
+def sub(a, b):
+    return a - b
"""


@pytest.fixture
def host_lane(forgejo, monkeypatch):
    monkeypatch.setenv("ESCALATION_GATE", "host")
    monkeypatch.setenv("PATH", os.path.dirname(sys.executable) + os.pathsep + os.environ["PATH"])
    return forgejo


async def test_the_lane_restores_a_deleted_test_and_then_is_red(host_lane):
    task = lane_task()
    with pytest.raises(sandbox.PoisonError, match="escalated patch is red") as err:
        await sandbox.run_escalated_patch(task, "tok", BREAK_ADD + DELETE_TEST)
    assert "Restored to the base commit before the checks ran: test_app.py" in str(err.value)
    assert task.branch not in lane_branches(host_lane)


async def test_the_lane_pushes_the_restored_tree(host_lane):
    task = lane_task()
    result = await sandbox.run_escalated_patch(task, "tok", NEW_SUB + DELETE_TEST)
    assert result.protected_restored == 1 and task.branch in lane_branches(host_lane)
    assert "def test_add" in lane_show(host_lane, task.branch, "test_app.py")


async def test_the_lane_enforces_fail_to_pass_for_a_bug(host_lane):
    task = lane_task(title="Bug: there is no sub")
    with pytest.raises(sandbox.PoisonError, match="adds no test file"):
        await sandbox.run_escalated_patch(task, "tok", NEW_SUB)
    assert task.branch not in lane_branches(host_lane)


async def test_the_lane_switches_restore_the_lane_before(host_lane, monkeypatch):
    monkeypatch.setenv("PROTECT_TESTS", "0")
    monkeypatch.setenv("REPRO_ENFORCE", "0")
    task = lane_task(title="Bug: there is no sub")
    result = await sandbox.run_escalated_patch(task, "tok", NEW_SUB + DELETE_TEST)
    assert result.protected_restored == 0 and task.branch in lane_branches(host_lane)
    assert lane_show(host_lane, task.branch, "test_app.py") == ""


async def test_the_sealed_lane_runs_fail_to_pass_in_the_container(forgejo, runtime, monkeypatch):
    monkeypatch.setenv("PATH", os.path.dirname(sys.executable) + os.pathsep + os.environ["PATH"])
    task = lane_task(title="Bug: there is no sub")
    with pytest.raises(sandbox.PoisonError, match="adds no test file"):
        await sandbox.run_escalated_patch(task, "tok", NEW_SUB)
    (run,) = [c for c in runtime.calls() if c[:1] == ["run"]]
    assert run[-2:] == ["--fail-to-pass", "enforce"] and "--pass-to-pass" in run
    assert task.branch not in lane_branches(forgejo)


def test_the_escalation_prompt_carries_the_rules(monkeypatch):
    prompt = escalation_claude.build_prompt("Bug: sub adds", "diff", "out")
    assert sandbox.PROTECT_RULE in prompt and "This is a bug fix" in prompt
    monkeypatch.setenv("PROTECT_TESTS", "0")
    monkeypatch.setenv("REPRO_ENFORCE", "0")
    rules = f"# Rules\n{sandbox.BLOCKED_RULE}\n\n# Last"  # D-079 (k): BLOCKED_EXIT's rule only
    assert rules in escalation_claude.build_prompt("Bug: sub adds", "diff", "out")


# --- C12: SWARM_CHECKS_PROFILE ----------------------------------------------------------------


async def test_swarm_checks_profile_0_runs_the_gate_before_q5(tmp_path, monkeypatch):
    repo = tmp_path / "r"
    (repo / ".swarm").mkdir(parents=True)
    (repo / ".swarm" / "checks.toml").write_text('[[full]]\nrun = ["false"]\n')
    (repo / "app.py").write_text("x = 1\n")
    git(repo, "init", "-q")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "base")
    monkeypatch.setattr(sandbox, "QUALITY_CHECKS", "true")
    green, out = await sandbox.check_workspace(str(repo), dict(GIT_ENV))
    assert (green, out) == (False, "$ false\n")  # the profile
    monkeypatch.setenv("SWARM_CHECKS_PROFILE", "0")
    green, out = await sandbox.check_workspace(str(repo), dict(GIT_ENV))
    assert green is True and out.startswith("$ true")  # QUALITY_CHECKS, as before Q5


def test_the_sealed_gate_gets_the_switch(monkeypatch):
    env = sealed_gate.container_env({"SWARM_CHECKS_PROFILE": "0", "PROTECT_TESTS": "0"})
    assert env["SWARM_CHECKS_PROFILE"] == "0" and "PROTECT_TESTS" not in env


def test_the_switch_is_documented():
    with open(os.path.join(os.path.dirname(__file__), "..", ".env.example")) as f:
        assert "#SWARM_CHECKS_PROFILE=1" in f.read()
