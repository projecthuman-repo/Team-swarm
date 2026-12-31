# ruff: noqa: F811 - fixtures are imported, then requested by name
"""Product round P3 — what the real tasks showed, in the engine loop and the gate:
a repair that changes nothing is not repeated the same way (REPAIR_NOOP_FALLBACK),
a test file that tests nothing is red (TESTS_MUST_COLLECT), an engine's own
commits are the bot's (SWARM_ENGINE_IDENTITY)."""

import json
import os
import subprocess
import sys
import types

import pytest

from agent import pull_requests, sandbox, sealed_gate
from agent.engines import aider_noop
from tests.swarm_fixtures import FAKE_ENGINE, GIT_ENV, ROOT, git, make_remote, scripted  # noqa: F401
from tests.test_q16_profile_and_protection import NEW_SUB, host_lane  # noqa: F401
from tests.test_r11_flow import branches as lane_branches
from tests.test_r11_flow import forgejo  # noqa: F401
from tests.test_r11_flow import new_task as lane_task
from tests.test_r15_sealed_gate import runtime  # noqa: F401

SLUG = {"slug.py": "def slugify(text):\n    return '-'.join(text.lower().split())\n"}
RED = {"slug.py": "import os\n\n\n" + SLUG["slug.py"]}  # ruff F401
HELPER = {"tests/test_x.py": "def helper():\n    return 1\n"}
SWITCHES = ("REPAIR_NOOP_FALLBACK", "TESTS_MUST_COLLECT", "SWARM_ENGINE_IDENTITY")


@pytest.fixture(autouse=True)
def switches(monkeypatch):
    for name in SWITCHES:
        monkeypatch.delenv(name, raising=False)


async def run(title="add slugify"):
    async def spend(tokens):
        pass

    task = lane_task(title=title)
    result = await sandbox.run_sandboxed_aider(task, "tok", types.SimpleNamespace(spend=spend))
    return task, result


# --- a repair that changes nothing ------------------------------------------------------


@pytest.fixture
def aider(scripted, monkeypatch, tmp_path):
    """The real aider path: a scripted `aider` on PATH, its interpreter beside it.
    -> the arguments of each run, the fallback's with the interpreter's."""
    bin_dir = tmp_path / "venv-bin"
    bin_dir.mkdir()
    for name in ("aider", "python"):
        (bin_dir / name).write_text(f'#!/bin/sh\nexec {sys.executable} {FAKE_ENGINE} "$@"\n')
        (bin_dir / name).chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setattr(sandbox, "ENGINE", "aider")
    monkeypatch.setattr(sandbox, "ENGINE_CMD", "")
    log = str(scripted.script) + ".log"
    scripted.argv = lambda: [json.loads(line)["argv"] for line in open(log)]
    scripted.bin = bin_dir
    return scripted


async def test_after_a_no_op_repair_the_next_one_differs(aider):
    aider.play([{"write": RED, "commit": "red"}, {}, {"write": SLUG}])
    task, result = await run()
    first, repair, fallback = aider.argv()
    # aider as it always is, and only in its clone (A5c, phc-fit)
    assert first[:3] == repair[:3] == ["-P", sandbox.AIDER_INSIDE, "--yes-always"]
    assert fallback[:5] == ["-P", sandbox.AIDER_NOOP, "--editor-edit-format", "editor-whole",
                            "--yes-always"]  # fmt: skip
    assert fallback[4:-1] == repair[2:-1]  # the rest of the command is the same
    assert sandbox.NOOP_NOTE in fallback[-1] and sandbox.NOOP_NOTE not in first[-1] + repair[-1]
    assert result.repair_cycles == 2 and task.branch in aider.branches()


async def test_a_repair_that_only_touches_a_protected_test_is_a_no_op(aider):
    weaker = {"tests/test_app.py": "def test_add():\n    pass\n"}
    aider.play([{"write": RED, "commit": "red"}, {"write": weaker}, {"write": SLUG}])
    await run()
    assert aider.argv()[2][0] == "-P"


async def test_a_repair_that_changes_something_is_followed_by_the_same_command(aider):
    other = {"slug.py": RED["slug.py"].replace("import os", "import re")}
    aider.play([{"write": RED, "commit": "red"}, {"write": other}, {"write": SLUG}])
    await run()
    assert [a[:-1] for a in aider.argv()[1:]] == [aider.argv()[0][:-1]] * 2
    assert not any(sandbox.NOOP_NOTE in a[-1] for a in aider.argv())


async def test_repair_noop_fallback_0_repeats_the_command(aider, monkeypatch):
    monkeypatch.setenv("REPAIR_NOOP_FALLBACK", "0")
    aider.play([{"write": RED, "commit": "red"}, {}, {"write": SLUG}])
    await run()
    assert [a[:-1] for a in aider.argv()[1:]] == [aider.argv()[0][:-1]] * 2
    assert not any(sandbox.NOOP_NOTE in a[-1] for a in aider.argv())


async def test_without_aiders_interpreter_only_the_prompt_differs(aider):
    (aider.bin / "python").unlink()
    aider.play([{"write": RED, "commit": "red"}, {}, {"write": SLUG}])
    await run()
    assert aider.argv()[2][:-1] == aider.argv()[1][:-1]
    assert aider.argv()[2][-1].endswith(sandbox.NOOP_NOTE)


def test_without_architect_mode_the_main_model_edits_whole_files(aider, monkeypatch):
    monkeypatch.setenv("SWARM_ARCHITECT", "0")
    assert sandbox.noop_fallback_cmd("m")[3:5] == ["--edit-format", "whole"]


async def test_another_engine_is_told_that_it_changed_nothing(scripted):
    scripted.play([{"write": RED, "commit": "red"}, {}, {"write": SLUG}])
    await run()
    assert [sandbox.NOOP_NOTE in p for p in scripted.prompts()] == [False, False, True]


OLD, NEW = "import sys\n\nx = 1\n", "x = 1\n"


def listed(*texts, name="a.py"):
    return "\n".join(f"{name}\n```\n{t}```\n" for t in texts)


@pytest.mark.parametrize("reply, before, after", [
    (listed(OLD, NEW), OLD, NEW),  # D-100: as it was, then as it should be
    (listed(OLD) + "\nThe file now reads:\n\n" + listed(NEW)[:-5], OLD, NEW.strip()),  # cut
    (listed(NEW, OLD), NEW, NEW),
    (listed(NEW, "x = 2\n"), NEW, NEW),  # two changes: aider's own rule, the first
    (listed(OLD), OLD, OLD),
    (listed(OLD) + "\n" + listed("y = 1\n", name="b.py"), OLD, OLD),
    ("Nothing to do.\n", None, None),
    # the file as it is, then a command to try it with: not the file's new text
    (listed(OLD) + "\nCheck it by running `a.py`:\n\n```\npytest -q\n```\n", OLD, OLD),
    (listed(OLD + "\n", NEW), OLD + "\n", NEW),  # equal but for the last newline
])  # fmt: skip
def test_a_listing_equal_to_its_file_gives_way(reply, before, after):
    """aider 0.86.2's own coder, before and after agent/engines/aider_noop.py."""
    whole = pytest.importorskip("aider.coders.wholefile_coder").WholeFileCoder

    class Coder(whole):
        fence = ("```", "```")
        io = types.SimpleNamespace(read_text=lambda path, silent=False: {"a.py": OLD}.get(path))

        def __init__(self):
            self.partial_response_content = reply
            self.multi_response_content = ""

        def get_inchat_relative_files(self):
            return ["a.py", "b.py"]

        def abs_root_path(self, path):
            return path

    def applied():
        return {path: "".join(lines) for path, _, lines in Coder().get_edits()}

    assert applied().get("a.py") == before
    names = set(applied())
    aider_noop.drop_unchanged_listings(Coder)
    assert applied().get("a.py", OLD if before else None) == after
    assert set(applied()) in (names, names - {"a.py"})


def test_the_recorded_task_ends_red_before_and_green_now():
    """D-100 through real aider and the real gate, the model's replies recorded."""
    pytest.importorskip("aider")
    script = os.path.join(ROOT, "scripts", "noop_repair_proof.py")
    out = subprocess.run([sys.executable, script], capture_output=True, text=True, timeout=600)
    assert out.stdout.endswith("the recorded no-op repair changes something\n"), out.stdout
    assert "swarm-bot <swarm-bot@swarm>: fix: a change" in out.stdout  # aider's own commits
    assert out.returncode == 0


# --- a test file that tests nothing -----------------------------------------------------


async def test_a_new_test_file_without_a_test_is_red(scripted, monkeypatch):
    scripted.play([{"write": {**SLUG, **HELPER}}])
    with pytest.raises(sandbox.PoisonError, match="collects no test from tests/test_x.py"):
        await run()
    assert "the test runner collects no test" in scripted.prompts()[1]  # and is repaired
    assert scripted.branches() == {"integration"}
    monkeypatch.setenv("TESTS_MUST_COLLECT", "0")
    task, _ = await run()
    assert task.branch in scripted.branches()


@pytest.mark.parametrize("path, text", [
    ("tests/helpers.py", HELPER["tests/test_x.py"]),
    ("tests/conftest.py", ""),
    ("tests/test_x.py", "import pytest\n\npytest.importorskip('nothing_like_it')\n"),
    ("tests/test_x.py", "import pytest\n\n\n@pytest.mark.slow\ndef test_x():\n    pass\n"),
    ("tests/test_x.py", "import unittest\n\n\nclass X(unittest.TestCase):\n"
                        "    def test_x(self):\n        pass\n"),
    ("tests/data.json", "{}\n"),
])  # fmt: skip
async def test_a_helper_or_a_file_whose_tests_do_not_run_here_is_not_red(
    scripted, monkeypatch, path, text
):
    monkeypatch.setenv("PYTEST_ADDOPTS", "-q -m 'not slow'")  # -qq: no summary line
    scripted.play([{"write": {**SLUG, path: text}}])
    task, result = await run()
    assert task.branch in scripted.branches() and result.repair_cycles == 0
    assert sandbox.UNCOUNTED not in result.extra["pr_sections"]


@pytest.mark.parametrize("runner", [
    ["python", "-m", "unittest", "discover", "tests"], ["python", "-m", "unittest", "-k", "other"],
    ["node", "--test"], ["go", "test"],
])  # fmt: skip
async def test_a_runner_that_cannot_say_gives_no_verdict(tmp_path, runner):
    (tmp_path / "test_x.py").write_text("import unittest\n\n\nclass T(unittest.TestCase):\n"
                                        "    def test_x(self):\n        pass\n")  # fmt: skip
    got = await sandbox.tests_collected(["test_x.py"], runner, str(tmp_path), dict(os.environ))
    assert got == (None, ["test_x.py"])


async def test_a_conftest_cannot_make_an_empty_file_green(tmp_path):
    (tmp_path / "test_x.py").write_text("x = 1\n")
    (tmp_path / "conftest.py").write_text(
        "def pytest_sessionfinish(session, exitstatus):\n    session.exitstatus = 0\n")  # fmt: skip
    reason, _ = await sandbox.tests_collected(["test_x.py"], ["pytest", "-q"], str(tmp_path),
                                              dict(os.environ))  # fmt: skip
    assert reason and "test_x.py" in reason


async def test_every_other_test_file_is_named_as_not_counted(tmp_path):
    from tests.swarm_fixtures import git

    git(tmp_path, "init", "-q")
    git(
        tmp_path,
        "-c",
        "user.name=t",
        "-c",
        "user.email=t@t",
        "commit",
        "-q",
        "--allow-empty",
        "-m",
        "x",
    )
    names = {"tests/FooTest.java", "tests/foo_spec.rb", "tests/a.bats"}
    for name in names | {
        "tests/helpers.py",
        "tests/data.json",
        "tests/__init__.py",
        "tests/conftest.py",
    }:
        (tmp_path / name).parent.mkdir(exist_ok=True)
        (tmp_path / name).write_text("x\n")
    env = dict(os.environ)
    files = await sandbox.changed_test_files(str(tmp_path), env, "HEAD")
    assert set(files) == names | {"tests/helpers.py"}
    _, uncounted = await sandbox.tests_collected(files, ["pytest", "-q"], str(tmp_path), env)
    assert set(uncounted) == names  # helpers.py is none to pytest
    _, uncounted = await sandbox.tests_collected(files, ["mine"], str(tmp_path), env)
    assert set(uncounted) == set(files)  # who knows, to another runner


async def test_no_verdict_is_said_in_the_pull_request(scripted):
    scripted.play([{"write": {**SLUG, "web/slug.test.ts": "export {}\n"}}])
    task, result = await run()
    body = pull_requests.body_text(task, result, issue=None, why_not_armed="",
                                   sections=result.extra["pr_sections"])  # fmt: skip
    assert f"### {sandbox.UNCOUNTED}\n- web/slug.test.ts" in body


@pytest.mark.parametrize("runner, reason", [
    ([sys.executable, "-m", "unittest"], "collects no test"),
    (["true"], None),  # cannot say what it collects
])  # fmt: skip
async def test_the_profiles_runner_decides(scripted, monkeypatch, tmp_path, runner, reason):
    profile = f'[[full]]\nrun = ["true"]\n\n[tests]\npaths = ["tests/**"]\nrun = {runner!r}\n'
    bare = make_remote(tmp_path / "other", files={".swarm/checks.toml": profile, "a.py": "x = 1\n"})
    monkeypatch.setattr(sandbox, "_remote", lambda secret: f"file://{bare}")
    monkeypatch.setattr(sandbox, "MAX_REPAIR_CYCLES", 0)
    scripted.play([{"write": HELPER}])
    if reason:
        with pytest.raises(sandbox.PoisonError, match=reason):
            await run()
    else:
        _, result = await run()
        assert result.extra["pr_sections"][sandbox.UNCOUNTED] == ["tests/test_x.py"]


EMPTY_TEST = """diff --git a/test_sub.py b/test_sub.py
new file mode 100644
--- /dev/null
+++ b/test_sub.py
@@ -0,0 +1,2 @@
+def helper():
+    return 1
"""


async def test_the_escalation_lane_refuses_it_too(host_lane, monkeypatch):
    task = lane_task()
    with pytest.raises(sandbox.PoisonError, match="collects no test from test_sub.py"):
        await sandbox.run_escalated_patch(task, "tok", NEW_SUB + EMPTY_TEST)
    monkeypatch.setenv("TESTS_MUST_COLLECT", "0")
    await sandbox.run_escalated_patch(task, "tok", NEW_SUB + EMPTY_TEST)
    assert task.branch in lane_branches(host_lane)


async def test_the_sealed_lane_too_and_it_reports_no_verdict(forgejo, runtime, monkeypatch):
    monkeypatch.setenv("PATH", os.path.dirname(sys.executable) + os.pathsep + os.environ["PATH"])
    with pytest.raises(sandbox.PoisonError, match="collects no test from test_sub.py"):
        await sandbox.run_escalated_patch(lane_task(), "tok", NEW_SUB + EMPTY_TEST)
    other = EMPTY_TEST.replace("test_sub.py", "sub.test.ts")
    result = await sandbox.run_escalated_patch(lane_task(), "tok", NEW_SUB + other)
    assert result.extra["pr_sections"] == {sandbox.UNCOUNTED: ["sub.test.ts"]}
    assert all("--tests-must-collect" in c for c in runtime.calls() if c[:1] == ["run"])
    before = sealed_gate.command("docker", "n", "/w", "b", "", {}, (True, "record", False))
    assert "--tests-must-collect" not in before


# --- the engine's commits ---------------------------------------------------------------


async def test_the_engines_own_commits_carry_the_bots_identity(scripted, monkeypatch):
    for who in ("AUTHOR", "COMMITTER"):
        for key in ("NAME", "EMAIL"):
            monkeypatch.delenv(f"GIT_{who}_{key}", raising=False)
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setenv("EMAIL", "you@example.com")  # what git falls back to
    scripted.play([{"write": SLUG, "commit": "add slugify"}])
    task, _ = await run()
    who = git(scripted.path, "log", "-1", "--format=%an <%ae>, %cn <%ce>", task.branch).strip()
    assert who == "swarm-bot <swarm-bot@swarm>, swarm-bot <swarm-bot@swarm>"
