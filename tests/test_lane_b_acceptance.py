# ruff: noqa: F811 - fixtures are imported, then requested by name
"""Lane B, row B3: a prompt's named tests and gates are a stage of the gate — in the role
worker, the escalation lane (sealed and on the host) and the local check —, and the pull
request lists them. Real git repositories and real pytest runs; the engine is scripted,
Forgejo a double. What each test runner's report says: tests/test_lane_b_runners.py."""

import asyncio
import fcntl
import json
import os
import re
import shlex
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import types
import uuid

import pytest
import yaml

from agent import (
    acceptance,
    agent_worker,
    checks_profile,
    ci_acceptance,
    ci_checker,
    ci_sandbox,
    escalation,
    escalation_worker,
    named_gates,
    sandbox,
    sealed_gate,
)
from agent.gen.swarm.v1 import task_pb2
from scripts.swarm_status import reason
from tests.swarm_fixtures import BASE_FILES, forge, git, scripted  # noqa: F401
from tests.test_p2_gates import judge, served  # noqa: F401
from tests.test_q0_scripted_engine import SLUGIFY, worker  # noqa: F401
from tests.test_q5_checks_profile import profile_toml, repo_at_base
from tests.test_r11_flow import GOOD_PATCH, Pool, branches, fake_escalate, forgejo  # noqa: F401
from tests.test_r11_flow import insert as insert_claimed
from tests.test_r12_delivery import Message, insert, pool, row  # noqa: F401
from tests.test_r15_sealed_gate import run_call, runtime  # noqa: F401
from tests.test_r20_claim_lost import new_task

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PY = sys.executable
ENV = {**os.environ, "PATH": os.path.dirname(PY) + os.pathsep + os.environ["PATH"]}
FULL = [{"run": ["ruff", "check", "."]}, {"run": ["pytest", "-q"]}]
PROFILE = profile_toml(
    fast=[{"run": ["ruff", "check", "--force-exclude"], "files": ["**/*.py"]},
          {"run": ["shellcheck"], "files": ["**/*.sh"]}],
    types=[{"run": ["python", "-m", "compileall", "-q", "app.py"]}],
    full=FULL,
)  # fmt: skip
TEST = "tests/test_slug.py::test_slugify"


def names(tests=(), gates=(), allow=()):
    return {"tests": list(tests), "gates": list(gates), "allow_missing_gates": list(allow)}


def pack(tests=(), gates=(), allow=(), repository=""):
    return task_pb2.PackPrompt(pack="shop", prompt="2", repository=repository, tests=tests,
                               gates=gates, allow_missing_gates=allow)  # fmt: skip


def stage(repo, base, wanted, tmp_path, protected=()):
    """The stage as every gate runs it: prepared, the repository's own checks, judged."""
    work = tmp_path / f"work-{uuid.uuid4().hex[:6]}"
    work.mkdir()

    async def go():
        held = await acceptance.prepare(str(repo), ENV, base, wanted, protected)
        green, out = await sandbox.check_workspace(str(repo), ENV, "", {}, base)
        assert green, out
        return await acceptance.judge(held, str(repo), ENV, str(work))

    results, red = asyncio.run(go())
    return {r["name"]: (r["ok"], r["said"]) for r in results}, red


def changed_repo(tmp_path, change, profile=PROFILE):
    files = {**BASE_FILES, **({".swarm/checks.toml": profile} if profile else {})}
    repo, base = repo_at_base(tmp_path, files)
    for path, text in change.items():
        (repo / path).parent.mkdir(parents=True, exist_ok=True)
        (repo / path).write_text(text)
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "change")
    return repo, base


# --- gates ---------------------------------------------------------------------------------

GATES = checks_profile.parse(profile_toml(
    fast=[{"run": ["uv", "run", "ruff", "format", "--check"], "files": ["**/*.py"]}],
    types=[{"run": ["npx", "tsc", "--noEmit"]}],
    full=[{"run": ["uv", "run", "--no-sync", "ruff", "check", "."]},
          {"run": ["python", "-m", "pytest", "-q"]}, {"run": ["npm", "run", "lint"]},
          {"run": ["make", "docs-check"]}],
))  # fmt: skip


@pytest.mark.parametrize("name,found", [
    ("full", ["ruff check", "pytest", "lint", "docs-check"]),
    ("Types", ["tsc"]),
    ("fast", ["ruff format"]),
    ("ruff", ["ruff format", "ruff check"]),
    ("ruff check", ["ruff check"]),
    ("ruff format", ["ruff format"]),
    ("RUFF  Check", ["ruff check"]),
    ("pytest", ["pytest"]),
    ("pytest -q", ["pytest"]),
    ("uv run pytest", ["pytest"]),
    ("python -m pytest -q", ["pytest"]),
    ("tsc", ["tsc"]),
    ("npx tsc --noEmit", ["tsc"]),
    ("lint", ["lint"]),
    ("npm run lint", ["lint"]),
    ("make docs-check", ["docs-check"]),
    ("docs-check", ["docs-check"]),
    ("uv", []), ("npx", []), ("python", []), ("make", []), ("run", []), ("ruf", []),
    ("mypy", []), ("ruff check src", []), ("a ' b", []), ("", []),
])  # fmt: skip
def test_what_a_gates_name_means(name, found):
    checks = [" ".join(check.run) for _, check in named_gates.resolve(name, GATES)]
    assert len(checks) == len(found)
    assert all(short in run for short, run in zip(found, checks, strict=True))


@pytest.mark.parametrize("command,names", [
    ("coverage report --fail-under=80", ["coverage", "coverage report"]),
    ("uv run coverage run -m pytest -q", ["coverage", "coverage run", "pytest", "pytest -q"]),
    ("uvx ruff check .", ["ruff", "ruff check", "uvx ruff"]),
    ("uvx ruff@latest check .", ["ruff", "Ruff check"]),
    ("uv tool run ruff check .", ["ruff", "uv tool run ruff"]),
    ("pipx run ruff check .", ["ruff", "pipx run ruff check"]),
    ("cargo clippy --all", ["clippy", "cargo clippy", "cargo"]),
    ("yarn workspace web lint", ["lint"]),
    ("make -C web lint", ["lint", "make -C web lint", "make lint"]),
    ("uv sync --locked", ["uv", "uv sync"]),
    ("sh -c 'a && b'", ["sh"]),
    ("python -c pass", ["python"]),
    ("node --test", ["node", "node --test"]),
])  # fmt: skip
def test_a_check_is_known_by_its_program_whatever_starts_it(command, names):
    profile = checks_profile.Profile(full=[checks_profile.Check(run=shlex.split(command))])
    for name in names:
        (result,) = named_gates.results([name], [], profile, [])
        assert result["ok"] and result["said"] == f"green: `{command}`", name


@pytest.mark.parametrize("command", [
    "coverage run -m pytest", "coverage report", "uvx ruff check .", "uv tool run ruff", "uv sync",
    "uv run", "pipx list", "npm ci", "npm", "npm test", "make", "make lint", "python x.py",
    "python -c pass", "sh -c true", "bash scripts/check.sh", "node --test", "go vet ./...",
    "cargo", "cargo fmt --check", "corepack enable", "env", "timeout 5", "pre-commit run -a",
])  # fmt: skip
def test_every_program_that_is_said_to_be_there_is(command):
    """A name that is refused is refused with the names there are: each must be one."""
    profile = checks_profile.Profile(full=[checks_profile.Check(run=command.split())])
    (refused,) = named_gates.results(["nothing-of-this-name"], [], profile, [])
    there = re.fullmatch(r"does not exist here \(there are (.*)\)", refused["said"])[1].split(", ")
    assert there[0] == "full" and len(there) > 1
    assert all(r["ok"] for r in named_gates.results(there, [], profile, [])), there


def test_a_stage_without_a_check_does_not_exist():
    empty = checks_profile.parse(profile_toml(full=[{"run": ["pytest"]}]))
    (types_, fast) = named_gates.results(["types", "fast"], ["Fast"], empty, ["a.py"])
    assert not types_["ok"] and types_["said"] == "does not exist here (there are full, pytest)"
    assert fast["ok"] and fast["said"] == "does not exist here; the pack allows that"


def test_the_gates_of_a_green_change(tmp_path):
    repo, base = changed_repo(tmp_path, SLUGIFY)
    wanted = names(gates=["fast", "types", "full", "pytest", "shellcheck", "ruff check .", "docs",
                          "e2e"], allow=["e2e"])  # fmt: skip
    found, red = stage(repo, base, wanted, tmp_path)
    assert found == {
        "fast": (True, "green: `ruff check --force-exclude`"),
        "types": (True, "green: `python -m compileall -q app.py`"),
        "full": (True, "green: `ruff check .`, `pytest -q`"),
        "pytest": (True, "green: `pytest -q`"),
        "shellcheck": (True, "no changed file it applies to"),
        "ruff check .": (True, "green: `ruff check .`"),
        "docs": (False, "does not exist here (there are fast, types, full, ruff, shellcheck, "
                        "compileall, pytest)"),
        "e2e": (True, "does not exist here; the pack allows that"),
    }  # fmt: skip
    assert "gate `docs`: does not exist here" in red and "e2e" not in red


def test_without_a_profile_the_gates_are_the_agents_own(tmp_path):
    repo, base = changed_repo(tmp_path, SLUGIFY, profile="")
    found, red = stage(repo, base, names([TEST], ["ruff", "full", "types"]), tmp_path)
    assert found[TEST] == (True, "passed")
    assert found["ruff"] == (True, "green: `ruff check --force-exclude`, `ruff check .`")
    assert found["full"] == (True, "green: `ruff check .`, `pytest -q`")
    assert not found["types"][0] and "`types`" in red


AGENTS = {"SWARM_CHECKS_PROFILE": "1", "QUALITY_FAST_CHECK": "ruff check --force-exclude",
          "QUALITY_CHECKS": "ruff check .;pytest -q"}  # fmt: skip


@pytest.mark.parametrize("settings,profile,more", [
    ({}, "", []),  # the defaults
    ({"QUALITY_CHECKS": "ruff check .; pytest -q;python -m compileall -q app.py"}, "",
     ["python -m compileall -q app.py"]),
    ({"QUALITY_FAST_CHECK": "ruff check --select F"}, "", ["ruff check --select F"]),
    ({"QUALITY_FAST_CHECK": "", "QUALITY_CHECKS": "pytest -q"}, "", []),  # fewer: none is left out
    ({"QUALITY_CHECKS": "false"}, PROFILE, []),  # the agents read the profile, as the check does
    ({"SWARM_CHECKS_PROFILE": "0", "QUALITY_CHECKS": "pytest -q;ruff check app.py"}, PROFILE,
     ["ruff check app.py"]),
])  # fmt: skip
def test_the_local_check_knows_the_agents_gate(tmp_path, settings, profile, more):
    """Its sandbox has the defaults; a name means there what it means to the agents."""
    repo, base = changed_repo(tmp_path, SLUGIFY, profile=profile)
    asked = more or ["pytest"]
    wanted = {**names([TEST], asked), "agents_gate": {**AGENTS, **settings}}
    held = asyncio.run(acceptance.prepare(str(repo), ENV, base, wanted))
    assert [named_gates.shown(c) for c in held.more.fast + held.more.full] == more
    assert acceptance.hopeless(held) is None
    found, red = stage(repo, base, wanted, tmp_path)
    assert red == "" and all(found[name][1].startswith("green: `") for name in asked)
    without, _ = stage(repo, base, names([TEST], asked), tmp_path)
    assert [without[name][0] for name in asked] == [not more] * len(asked)


def test_a_check_of_the_agents_gate_alone_can_be_red(tmp_path):
    repo, base = changed_repo(tmp_path, SLUGIFY, profile="")
    settings = {**AGENTS, "QUALITY_CHECKS": "ruff check .;python -c 'exit(\"too bad\")'"}
    found, red = stage(repo, base, {**names([TEST]), "agents_gate": settings}, tmp_path)
    assert found == {} and "too bad" in red and "QUALITY_CHECKS" in red


def test_a_runner_of_the_agents_gate_judges_in_the_local_check_too(tmp_path):
    repo, base = changed_repo(tmp_path, {"src/a.test.ts": "x\n"}, profile="")
    settings = {**AGENTS, "QUALITY_CHECKS": "npx vitest run"}
    wanted = {**names(["src/a.test.ts > adds up", TEST]), "agents_gate": settings}
    held = asyncio.run(acceptance.prepare(str(repo), ENV, base, wanted))
    assert [run for _, run in held.runners] == [["pytest", "-q"], ["npx", "vitest", "run"]]


def test_a_change_cannot_add_the_gate_it_is_asked_for(tmp_path):
    forged = profile_toml(full=[{"run": ["true"]}, {"run": ["docs"]}],
                          extra='[tests]\nrun = ["true"]\n')  # fmt: skip
    repo, base = changed_repo(tmp_path, {**SLUGIFY, ".swarm/checks.toml": forged})
    found, _ = stage(repo, base, names([TEST], ["docs"]), tmp_path)
    assert not found["docs"][0] and found[TEST] == (True, "passed")  # by the base's pytest


# --- tests ---------------------------------------------------------------------------------


def test_a_named_test_is_missing_until_it_is_written(tmp_path):
    repo, base = changed_repo(tmp_path, {"slug.py": SLUGIFY["slug.py"]})
    found, red = stage(repo, base, names([TEST, "test_add"]), tmp_path)
    assert found == {TEST: (False, "there is no such file"), "test_add": (True, "passed")}
    assert f"- test `{TEST}`: there is no such file" in red and "`test_add`" not in red
    git(repo, "reset", "-q", "--hard", base)
    for path, text in SLUGIFY.items():
        (repo / path).write_text(text)
    assert not stage(repo, base, names([TEST]), tmp_path)[0][TEST][0]  # git has not got it
    assert "git does not track it" in stage(repo, base, names([TEST]), tmp_path)[1]
    git(repo, "add", "-A")
    assert stage(repo, base, names([TEST]), tmp_path) == ({TEST: (True, "passed")}, "")


def test_a_test_the_gate_itself_writes_does_not_count(tmp_path):
    """The change's code runs in the gate and could write what is asked for."""
    writes = ("import pathlib\n\npathlib.Path('tests/test_slug.py').write_text('def "
              "test_slugify(): pass\\n')\n")  # fmt: skip
    empty = {"tests/test_slug.py": "def test_other():\n    pass\n"}
    repo, base = changed_repo(tmp_path, {**empty, "tests/conftest.py": writes})
    found, _ = stage(repo, base, names([TEST]), tmp_path)
    assert found[TEST] == (False, "its file tests/test_slug.py changed while the checks ran")


def test_a_conftest_that_leaves_the_test_out_is_seen(tmp_path):
    drops = "def pytest_collection_modifyitems(items):\n    items[:] = items[:1]\n"
    two = {"tests/test_slug.py": "def test_a():\n    pass\n\n\ndef test_slugify():\n    pass\n"}
    repo, base = changed_repo(tmp_path, {**two, "tests/conftest.py": drops})
    found, _ = stage(repo, base, names([TEST]), tmp_path)
    assert found[TEST] == (False, "the test runner finds no test of this name")


def test_tests_under_other_names_are_told_to_the_model_that_repairs(tmp_path):
    """A small model writes nine good tests and none with the name that was asked for."""
    tests = "".join(f"def test_slugify_{i}():\n    pass\n\n\n" for i in range(9))
    repo, base = changed_repo(tmp_path, {"tests/test_slug.py": tests.rstrip() + "\n"})
    found, why = stage(repo, base, names([TEST, f"{TEST}_twice"]), tmp_path)
    assert found[TEST] == (False, "the test runner finds no test of this name")
    told = ("In `tests/test_slug.py` the test runner reports tests that the task does not name: "
            "`test_slugify_0`, `test_slugify_1`, ")  # fmt: skip
    assert why.startswith(told) and why.count("the test runner reports") == 1
    assert "`test_slugify_7` and 1 more. A missing test has to be called exactly as" in why


@pytest.mark.parametrize("wanted, there, said", [
    ([TEST], ["test_slugify", "test_other"], "does not name: `test_other`. A missing"),
    ([TEST], ["test_slugify"], ""),  # the one there is asked for too, also without its file
    (["test_slugify"], ["test_slugify"], ""), (["TestA::test_b"], ["TestA"], ""),
    (["tests/test_slug.py::TestA::test_b"], ["TestA"], ""),
])  # fmt: skip
def test_only_what_no_name_of_the_task_means_is_told(tmp_path, wanted, there, said):
    texts = {"TestA": "class TestA:\n    def test_b(self):\n        pass"}
    text = "\n\n\n".join(texts.get(n, f"def {n}():\n    pass") for n in there) + "\n"
    repo, base = changed_repo(tmp_path, {"tests/test_slug.py": text})
    _, why = stage(repo, base, names([*wanted, f"{TEST}_twice"]), tmp_path)
    assert f"{TEST}_twice" in why
    assert said in why if said else why.startswith("The repository's own checks pass.")


def test_the_tests_of_an_existing_file_are_no_wrong_names(tmp_path):
    """Whoever judges need not know that it is protected: the local check does not."""
    repo, base = changed_repo(tmp_path, {"src/new.py": "X = 1\n"})
    old = next(p for p in BASE_FILES if p.startswith("tests/test_"))
    _, why = stage(repo, base, names([f"{old}::test_not_there"]), tmp_path)
    assert why.startswith("The repository's own checks pass.")


def test_a_suite_is_no_other_name_of_the_tests_in_it():
    """go reports TestSlug beside TestSlug/empty, node slugify beside slugify > empty."""
    file = "slug_test.go"
    paths = [["TestSlug"], ["TestSlug", "empty"], ["TestSlug", "long"], ["TestB"]]
    tests = [{"file": file, "path": p, "outcome": "passed", "said": ""} for p in paths]
    asked = [f"{file}::TestSlug/empty", f"{file}::TestSlug/blank"]
    split = {name: tuple(name.split("::")) for name in asked}
    reports = {name: [acceptance.Report(tests)] for name in asked}
    results = [{"name": asked[1], "said": acceptance._NO_NAME}]
    said = acceptance._other_names(acceptance.Held(asked, []), split, reports, results)
    assert "does not name: `TestSlug > long`, `TestB`. A missing" in said
    del tests[1:]  # nor when it has none yet
    assert acceptance._other_names(acceptance.Held(asked, []), split, reports, results) == ""


@pytest.mark.parametrize("path, rest, said", [
    (["TestA"], "TestA/a case", True), (["TestA", "a_case"], "TestA/a case/deep", True),
    (["TestB"], "TestA/a case", False), (["TestA"], "TestA", False),
    # a flat test("slugify") is no suite: node, vitest and jest report none
    (["slugify"], "slugify > empty", False), (["slugify keeps"], '"slugify keeps digits"', False),
])  # fmt: skip
def test_a_suite_around_a_name(path, rest, said):
    assert acceptance.swarm_names.begins(path, rest) is said


def test_the_names_of_other_tests_leave_room_for_what_was_put_back():
    """repair_message() keeps the last 4000 characters of both."""
    results = [{"kind": "test", "name": TEST, "ok": False, "said": acceptance._NO_NAME}]
    note = sandbox.restored_note([f"tests/test_module_{n}.py" for n in range(12)])
    texts = [acceptance.red(results, ["x" * 1500], "OTHERS" + "y" * n) for n in range(0, 3000, 50)]
    told = [text for text in texts if text.startswith("OTHERS")]
    assert 0 < len(told) < len(texts) and max(map(len, told)) + len(note) + 2 <= 4000


def test_the_other_names_take_no_room_from_what_a_runner_said():
    one = {"kind": "test", "name": TEST, "ok": False, "said": "fails"}
    words = "x" * acceptance.MAX_WORDS
    assert acceptance.red([one], [words], "In `a` …").startswith("In `a` …\n\nxxx")
    assert acceptance.red([one], [words], "y" * 3000) == acceptance.red([one], [words])


def test_an_existing_test_file_is_named_as_what_a_change_cannot_touch(tmp_path):
    repo, base = changed_repo(tmp_path, SLUGIFY)
    wanted = names(["tests/test_app.py::test_new"])
    found, _ = stage(repo, base, wanted, tmp_path, protected={"tests/test_app.py"})
    assert "swarm-tests-change" in found["tests/test_app.py::test_new"][1]
    assert "swarm-tests-change" not in stage(repo, base, wanted, tmp_path)[1]


def test_the_red_text_fits_a_repair_prompt(tmp_path):
    many = [f"tests/test_slug.py::test_number_{n}" for n in range(300)]
    repo, base = changed_repo(tmp_path, SLUGIFY)
    _, red = stage(repo, base, names(many), tmp_path)
    assert len(red) < 4000 and many[0] in red
    first = re.search(r"the first (\d+) of 300:\n", red)
    assert red[first.end() :].count("\n- test") == int(first[1]) - 1 > 10
    assert acceptance.RULE in sandbox.repair_message("x", red, 1)


def test_foreign_words_are_code_in_one_line():
    (line,) = acceptance.lines(
        [{"kind": "test", "name": "a`b\n@all", "ok": True, "said": "passed"}]
    )
    assert line == "test `a'b @all`: passed"


async def test_nothing_named_is_nothing_done(monkeypatch):
    async def never(*a, **k):
        raise AssertionError("no command is needed")

    monkeypatch.setattr(sandbox, "_run", never)
    assert await acceptance.prepare("/nowhere", {}, "HEAD", None) is None
    assert acceptance.hopeless(None) is None
    task = new_task()
    assert acceptance.wanted(task) is None  # no pack
    task.pack.CopyFrom(pack())
    assert acceptance.wanted(task) is None  # a prompt that names nothing
    task.pack.tests.append("test_a")
    assert acceptance.wanted(task) == names(["test_a"])
    monkeypatch.setenv("SWARM_ACCEPTANCE", "0")
    assert acceptance.wanted(task) is None


# --- the role worker -----------------------------------------------------------------------

UNTESTED = {"slug.py": SLUGIFY["slug.py"]}


async def run_task(pool, held, **kw):
    task = new_task(title="add slugify", pack=held, **kw)
    await insert(pool, task)
    return task, await agent_worker.process(pool, Message(task))


async def test_a_change_without_its_named_test_is_repaired_and_the_pull_request_lists_them(
    pool, scripted, forge, worker, monkeypatch
):
    monkeypatch.setenv("SWARM_OPEN_PR", "1")
    scripted.play([{"write": UNTESTED, "commit": "add slugify"},
                   {"write": SLUGIFY, "commit": "add its test"}])  # fmt: skip
    task, outcome = await run_task(pool, pack([TEST], ["ruff", "e2e"], ["e2e"]))
    assert outcome == "done"
    r = await row(pool, task)
    assert (r["status"], r["first_pass_green"], r["repair_cycles"]) == ("done", False, 1)
    first, second = scripted.prompts()
    assert "REPAIR CYCLE 1/" in second and f"test `{TEST}`: there is no such file" in second
    assert acceptance.RULE in second and "REPAIR" not in first
    assert "def test_slugify" in scripted.show(f"feature/{task.task_id}", "tests/test_slug.py")
    (pr,) = forge.pulls
    section = pr["body"].split(f"### {acceptance.TITLE}\n")[1]
    assert section.splitlines()[:3] == [
        f"- test `{TEST}`: passed",
        "- gate `ruff`: green: `ruff check --force-exclude`, `ruff check .`",
        "- gate `e2e`: does not exist here; the pack allows that",
    ]


async def test_a_repair_hears_what_was_put_back_and_which_tests_have_other_names(
    pool, scripted, worker
):
    old, new = "tests/test_app.py", "tests/test_slug.py"
    first = {**SLUGIFY, old: BASE_FILES[old] + "\n\nX = 1\n",
             new: SLUGIFY[new].replace("def test_", "def test_it_")}  # fmt: skip
    scripted.play([{"write": first, "commit": "a"}, {"write": SLUGIFY, "commit": "b"}])
    _, outcome = await run_task(pool, pack([TEST]))
    assert outcome == "done"
    second = scripted.prompts()[1]
    assert f"Restored to the base commit before the checks ran: {old}." in second
    assert "tests that the task does not name: `test_it_slugify`" in second


async def test_a_change_that_never_brings_its_named_test_is_never_pushed(pool, scripted, worker):
    scripted.play([{"write": UNTESTED, "commit": "add slugify"}, {"append": {"slug.py": "#\n"}},
                   {"append": {"slug.py": "# x\n"}}])  # fmt: skip
    task, outcome = await run_task(pool, pack([TEST]))
    assert outcome == "failed" and scripted.branches() == {"integration"}
    r = await row(pool, task)
    assert r["status"] == "failed" and r["repair_cycles"] == sandbox.MAX_REPAIR_CYCLES + 1
    assert r["failure_reason"].endswith(f"\n- test `{TEST}`: there is no such file")
    assert reason(r["failure_reason"]).endswith("there is no such file")  # `make status`
    assert TEST in r["gate_output"]


async def test_a_skipped_named_test_is_never_pushed(pool, scripted, worker):
    text = "import pytest\n\n\n@pytest.mark.skip(reason='later')\ndef test_slugify():\n    pass\n"
    scripted.play([{"write": {**SLUGIFY, "tests/test_slug.py": text}}])
    task, outcome = await run_task(pool, pack([TEST]))
    assert outcome == "failed" and scripted.branches() == {"integration"}
    assert "is skipped: `later`" in (await row(pool, task))["failure_reason"]


async def test_what_no_change_can_bring_is_refused_before_the_engine_runs(pool, scripted, worker):
    scripted.play([{"write": SLUGIFY, "commit": "add slugify"}])
    task, outcome = await run_task(pool, pack([TEST, "src/a.test.ts > adds up"], ["mypy"]))
    assert outcome == "failed" and scripted.prompts() == []
    why = (await row(pool, task))["failure_reason"]
    assert "gate `mypy`: does not exist here" in why and "adds up`: no verdict" in why
    assert TEST not in why and scripted.branches() == {"integration"}


@pytest.mark.parametrize("held,switch", [(None, "1"), (pack([TEST]), "0")], ids=["no pack", "off"])
async def test_without_names_or_switched_off_the_gate_is_the_one_before(
    pool, scripted, worker, monkeypatch, held, switch
):
    monkeypatch.setenv("SWARM_ACCEPTANCE", switch)
    scripted.play([{"write": UNTESTED, "commit": "add slugify"}])
    task, outcome = await run_task(pool, held)
    assert outcome == "done" and f"feature/{task.task_id}" in scripted.branches()
    assert len(scripted.prompts()) == 1


# --- the escalation lane -------------------------------------------------------------------


def test_the_sealed_gates_command_and_result_with_names_and_without(monkeypatch):
    args = ("/usr/bin/docker", "n", "/w", "b", "", {}, (True, "enforce", True))
    before, held = sealed_gate.command(*args), names([TEST], ["ruff"])
    assert sealed_gate.command(*args, accept=held) == [*before, "--accept"]
    assert "--accept" not in before and before[-2:] == ["--fail-to-pass", "enforce"]

    def said(**result):
        text = json.dumps({"green": True, "output": "ok", "stage1_ms": 1, "stage2_ms": 2, **result})
        return f"{sealed_gate.MARKER} n1 {text}"

    plain = (True, "ok", {"stage1_ms": 1, "stage2_ms": 2})
    assert sealed_gate.parse(said(), "n1") == plain
    assert sealed_gate.parse(said(acceptance=[]), "n1") == plain  # nobody asked
    both = [{"kind": "test", "name": TEST, "ok": True, "said": "passed"},
            {"kind": "gate", "name": "ruff", "ok": True, "said": "green"}]  # fmt: skip
    green, _, timings = sealed_gate.parse(said(acceptance=both), "n1", held)
    assert green and timings["acceptance"] == both
    for wrong in ({}, {"acceptance": both[:1]}, {"acceptance": "yes"}, {"acceptance": [{}]}):
        green, out, _ = sealed_gate.parse(said(**wrong), "n1", held)
        assert green is False and "unreadable" in out, wrong


@pytest.mark.parametrize("mode", ["container", "host"])
@pytest.mark.parametrize("test,ok", [("test_slug.py::test_slugify", True),
                                     ("test_slug.py::test_more", False)])  # fmt: skip
async def test_an_escalated_patch_is_held_to_the_names_too(
    pg, forgejo, runtime, forge, monkeypatch, mode, test, ok
):
    monkeypatch.setenv("ESCALATION_GATE", mode)
    monkeypatch.setenv("SWARM_OPEN_PR", "1")
    pool, task = Pool(pg), new_task(title="[swarm-hard] add slugify", pack=pack([test], ["ruff"]))
    await insert_claimed(pg, task)
    assert await escalation.hand_off(pool, task, "red", "diff", "output", "backend-test")
    assert await escalation.claim(pool, task.task_id, "escalation-1")
    done = await escalation_worker.handle(pool, task, escalate_fn=fake_escalate(GOOD_PATCH),
                                          lease=lambda name: "leased-tok")  # fmt: skip
    assert done is ok and (task.branch in branches(forgejo)) is ok
    if ok:
        (pr,) = forge.pulls
        listed = pr["body"].split(f"### {acceptance.TITLE}\n")[1].splitlines()[:2]
        assert listed[0] == f"- test `{test}`: passed" and listed[1].startswith("- gate `ruff`")
    else:
        why = await pg.fetchval("SELECT failure_reason FROM tasks")
        assert f"test `{test}`: the test runner finds no test of this name" in why
    if mode == "container":
        assert run_call(runtime.calls())[-1] == "--accept"
        assert test not in json.dumps(runtime.calls())  # the names come on stdin


async def test_the_lane_opens_a_pull_request_without_sections_as_before(monkeypatch):
    asked = []
    monkeypatch.setenv("SWARM_OPEN_PR", "1")
    monkeypatch.setattr(escalation_worker.pull_requests, "open_pull_request",
                        lambda *a, **k: asked.append(k) or {"number": 3})  # fmt: skip

    async def fetchval(*a):
        return None

    pool = types.SimpleNamespace(fetchval=fetchval)
    for extra in ({}, {"pr_sections": {}}, {"pr_sections": {"A": ["b"]}}):
        result = sandbox.RunResult(branch="feature/x", extra=extra)
        assert await escalation_worker.open_pr(pool, new_task(), result, "s") == 3
    assert asked == [{"ext_id": None}] * 2 + [{"ext_id": None, "sections": {"A": ["b"]}}]


# --- the local check -----------------------------------------------------------------------


@pytest.fixture
def box(tmp_path, monkeypatch):
    """The real sandbox (agent/ci_sandbox.py) behind the real socket, one check at a time."""
    where = str(tmp_path / "s")
    monkeypatch.setattr(ci_checker, "SOCKET", where)
    server = socket.socket(socket.AF_UNIX)
    server.bind(where)
    server.listen(4)
    state = types.SimpleNamespace(requests=0, old=False)

    def run():
        while True:
            try:
                conn, _ = server.accept()
            except OSError:
                return
            state.requests += 1
            ci_sandbox.REPO = str(tmp_path / f"sandboxed{state.requests}")
            with conn:
                # the sandbox keeps the bundle in one place of its container's /tmp: here
                # another test process may be at it (scripts and shards run several)
                with open(os.path.join(tempfile.gettempdir(), "swarm-bundle.lock"), "w") as lock:
                    fcntl.flock(lock, fcntl.LOCK_EX)
                    ci_sandbox.serve(conn)

    monkeypatch.setattr(ci_sandbox, "REPO", "")
    monkeypatch.setenv("PATH", ENV["PATH"])
    real = ci_sandbox.gate

    async def gate(base, env, accept=None, **more):  # lane C: human_head
        # an image from before
        return await real(base, env, None if state.old else accept, **more)

    monkeypatch.setattr(ci_sandbox, "gate", gate)
    threading.Thread(target=run, daemon=True).start()
    yield state
    server.shutdown(socket.SHUT_RDWR)
    server.close()


REAL = ci_checker.in_the_sandbox


@pytest.fixture
def pulled(judge, box, pg, monkeypatch):
    """`judge` of tests/test_p2_gates.py — a repository, a Forgejo in memory — with the real
    sandbox, the tasks' table, and a pull request from the branch of a task."""
    monkeypatch.setattr(ci_checker, "in_the_sandbox", REAL)
    for path, text in {**BASE_FILES, ".swarm/checks.toml": PROFILE, "a.py": ""}.items():
        judge.change(path, text, ref="refs/heads/integration")
        git(judge.work, "branch", "-f", "integration", "HEAD")
    judge.task = new_task(title="add slugify")
    judge.ref, judge.label = f"feature/{judge.task.task_id}", ""
    inner = ci_checker.api

    def api(method, path, **kw):
        got = inner(method, path, **kw)
        if "head" in got:
            got["head"] |= {"ref": judge.ref, "label": judge.label or judge.ref}
        return got

    monkeypatch.setattr(ci_checker, "api", api)
    monkeypatch.setattr(ci_acceptance.time, "sleep", lambda s: None)

    async def publish(held):
        schema = await pg.fetchval("SELECT current_schema()")
        url = os.environ.get("DATABASE_URL", "postgres://postgres:dev@127.0.0.1:5432/swarm")
        monkeypatch.setenv("DATABASE_URL", f"{url}?search_path={schema}")
        if held is not None:
            judge.task.pack.CopyFrom(held)
        await insert_claimed(pg, judge.task)
        await pg.execute("UPDATE tasks SET payload=$1", judge.task.SerializeToString())

    async def check():
        judge.said.clear()
        return await asyncio.to_thread(judge.check)

    judge.publish, judge.verdict, judge.box = publish, check, box
    return judge


def push(judge, files):
    git(judge.work, "checkout", "-qf", "--detach", "integration")
    for path, text in files.items():
        (judge.work / path).parent.mkdir(parents=True, exist_ok=True)
        (judge.work / path).write_text(text)
    git(judge.work, "add", "-A")
    git(judge.work, "commit", "-qm", "the change")
    git(judge.work, "push", "-qf", str(judge.bare), "HEAD:refs/pull/1/head")
    return git(judge.work, "rev-parse", "HEAD").strip()


async def test_a_pull_request_that_lacks_a_named_test_stays_unmerged(pulled):
    await pulled.publish(pack([TEST], ["ruff"], repository="Swarm/app"))
    head = push(pulled, UNTESTED)
    assert await pulled.verdict() is None  # nothing to merge
    (review,) = pulled.reviews
    assert (review["event"], review["commit_id"]) == ("REQUEST_CHANGES", head)
    assert review["body"].splitlines()[:5] == [
        f"gates red in acceptance: test {TEST}",
        "",
        f"{acceptance.TITLE}:",
        "",
        f"- test `{TEST}`: there is no such file",
    ]
    head = push(pulled, SLUGIFY)
    assert await pulled.verdict() == head
    assert pulled.reviews[1]["event"] == "APPROVED"
    assert pulled.reviews[1]["body"].startswith("gates green (")
    assert f"- test `{TEST}`: passed" in pulled.reviews[1]["body"]
    assert any("held to 1 tests and 1 gates that prompt 2 of shop names" in x for x in pulled.said)


async def test_a_branch_that_is_gone_is_known_by_its_name(pulled):
    await pulled.publish(pack([TEST]))
    push(pulled, UNTESTED)
    pulled.ref, pulled.label = "refs/pull/1/head", pulled.ref
    assert await pulled.verdict() is None
    assert pulled.reviews[0]["body"].startswith(f"gates red in acceptance: test {TEST}")


async def test_what_is_red_before_the_names_says_nothing_of_them(pulled):
    await pulled.publish(pack([TEST]))
    push(pulled, {**SLUGIFY, "tests/test_bad.py": "def test_bad():\n    assert 0\n"})
    assert await pulled.verdict() is None
    assert pulled.reviews[0]["body"].startswith("gates red in full: pytest -q")
    assert acceptance.TITLE not in pulled.reviews[0]["body"]


async def test_a_name_means_in_the_check_what_it_means_to_the_agents(pulled, monkeypatch):
    """The sandbox of the check has the default settings, the agents have deploy/.env's."""
    more = "python -m compileall -q app.py broken"
    monkeypatch.setenv("QUALITY_CHECKS", f"ruff check .;pytest -q;{more}")
    await pulled.publish(pack([TEST], ["compileall"]))
    pulled.change(".swarm/checks.toml", None, ref="refs/heads/integration")
    git(pulled.work, "branch", "-f", "integration", "HEAD")
    bad = {**SLUGIFY, "ruff.toml": 'exclude = ["broken"]\n', "broken/x.py": "def :\n"}
    push(pulled, bad)
    assert await pulled.verdict() is None
    assert pulled.reviews[0]["body"].startswith(f"gates red in acceptance: {more}\n")
    assert "SyntaxError" in pulled.reviews[0]["body"]
    head = push(pulled, {**bad, "broken/x.py": "x = 1\n"})
    assert await pulled.verdict() == head
    assert f"- gate `compileall`: green: `{more}`" in pulled.reviews[1]["body"]
    # one that is held to nothing is judged as before
    pulled.ref = "feature/by-hand"
    head = push(pulled, bad)
    assert await pulled.verdict() == head


@pytest.mark.parametrize("case", ["no pack", "person", "no task", "other branch", "off",
                                  "old table", "no table"])  # fmt: skip
async def test_what_is_judged_as_before(pulled, pg, monkeypatch, case):
    await pulled.publish(None if case == "no pack" else pack([TEST]))
    if case == "person":
        pulled.author = "a-human"
        monkeypatch.setenv("DATABASE_URL", "postgres://127.0.0.1:1/none")  # it is not asked
    elif case == "no task":
        await pg.execute("DELETE FROM tasks")
    elif case == "other branch":
        pulled.ref = "feature/by-hand"
        monkeypatch.setenv("DATABASE_URL", "postgres://127.0.0.1:1/none")
    elif case == "off":
        monkeypatch.setenv("SWARM_ACCEPTANCE", "0")
        monkeypatch.setenv("DATABASE_URL", "postgres://127.0.0.1:1/none")
    elif case == "old table":
        await pg.execute("ALTER TABLE tasks DROP COLUMN payload")
    elif case == "no table":
        await pg.execute("DROP TABLE tasks CASCADE")
    head = push(pulled, UNTESTED)
    assert await pulled.verdict() == ("" if case == "person" else head)
    (review,) = pulled.reviews
    assert review["event"] == "APPROVED" and "\n" not in review["body"]


async def test_a_database_that_does_not_answer_is_no_green(pulled, monkeypatch):
    await pulled.publish(pack([TEST]))
    push(pulled, SLUGIFY)
    monkeypatch.setenv("DATABASE_URL", "postgres://u:hidden@127.0.0.1:1/none")
    monkeypatch.setattr(ci_acceptance, "DATABASE_WAIT_S", 0.2)
    with pytest.raises(ci_checker.NotChecked, match="the database does not say") as why:
        await pulled.verdict()
    assert "hidden" not in str(why.value) and pulled.reviews == [] and pulled.box.requests == 0
    assert "waiting for the database" in pulled.said


async def test_a_task_of_another_repository_is_not_this_pull_requests(pulled):
    await pulled.publish(pack([TEST], repository="swarm/other"))
    push(pulled, SLUGIFY)
    with pytest.raises(ci_checker.NotChecked, match="swarm/other"):
        await pulled.verdict()
    assert pulled.reviews == []


async def test_a_sandbox_that_does_not_know_the_names_is_red(pulled):
    await pulled.publish(pack([TEST]))
    push(pulled, SLUGIFY)
    pulled.box.old = True
    assert await pulled.verdict() is None
    assert "its image is older than the checker's" in pulled.reviews[0]["body"]


# --- POST /accept, and its client ----------------------------------------------------------


@pytest.fixture
def address(pulled, monkeypatch):
    from http.server import ThreadingHTTPServer

    server = ThreadingHTTPServer(("127.0.0.1", 0), ci_checker.Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_port}"
    monkeypatch.setenv("GATE_CHECKER_URL", url)
    yield url
    server.shutdown()
    server.server_close()


def merged(judge, files):
    """`files` on integration. -> its new tip"""
    head = push(judge, files)
    git(judge.work, "push", "-qf", str(judge.bare), "HEAD:refs/heads/integration")
    git(judge.work, "branch", "-f", "integration", "HEAD")
    return head


async def test_the_tip_of_integration_is_judged_on_request(pulled, address):
    since = git(pulled.work, "rev-parse", "integration").strip()
    tip, said = merged(pulled, SLUGIFY), []
    result = await asyncio.to_thread(acceptance.ask, names([TEST], ["fast", "shellcheck"]), since,
                                     said.append)  # fmt: skip
    assert (result["green"], result["stage"], result["commit"]) == (True, "", tip)
    assert [(r["name"], r["said"]) for r in result["acceptance"]] == [
        (TEST, "passed"),
        ("fast", "green: `ruff check --force-exclude`"),
        ("shellcheck", "no changed file it applies to"),
    ]
    assert f"integration at {tip}" in said and said[-1].startswith("gates green (fast ")
    # without `since` no file is changed; what is missing is red, and says so
    result = await asyncio.to_thread(
        acceptance.ask, names(["test_gone"], ["fast"]), None, said.append
    )
    assert (result["green"], result["stage"]) == (False, "acceptance")
    assert [r["said"] for r in result["acceptance"]] == [
        "the test runner finds no test of this name", "no changed file it applies to"
    ]  # fmt: skip
    assert said[-1] == "gates red in acceptance: test test_gone" and pulled.reviews == []


async def test_the_profile_is_the_tips(pulled, address):
    since = git(pulled.work, "rev-parse", "integration").strip()
    red = profile_toml(types=[{"run": ["false"]}], full=FULL)
    merged(pulled, {**SLUGIFY, ".swarm/checks.toml": red})
    result = await asyncio.to_thread(acceptance.ask, names([TEST]), since, lambda line: None)
    assert (result["green"], result["stage"], result["acceptance"]) == (False, "types", [])


async def test_a_question_that_is_not_answered(pulled, address, monkeypatch):
    def ask(since=None, **kw):
        return asyncio.to_thread(acceptance.ask, names([TEST]), since, lambda line: None)

    with pytest.raises(acceptance.Unavailable, match="no commit of integration"):
        await ask("0" * 40)
    with pytest.raises(acceptance.Unavailable, match="HTTP 400 since: the full ID"):
        await ask("main")
    monkeypatch.setenv("GATE_CHECKER_URL", "http://127.0.0.1:1")
    with pytest.raises(acceptance.Unavailable, match="does not answer"):
        await ask()
    monkeypatch.setenv("SWARM_ACCEPTANCE", "0")
    with pytest.raises(acceptance.Unavailable, match="SWARM_ACCEPTANCE=0"):
        await ask()
    assert pulled.box.requests == 0


async def test_only_a_well_formed_question_is_taken(pulled, address, monkeypatch):
    import requests

    def post(path="/accept", **kw):
        resp = requests.post(address + path, timeout=10, **kw)
        return resp.status_code

    def all_of_them():
        assert post("/check/1", json={}) == 404
        assert post(data=b"") == 413
        assert post(data=b" " * (ci_acceptance.MAX_BODY + 1)) == 413
        for wrong in ("[]", "{", '{"x": []}', '{"tests": "a"}', '{"tests": [1]}', '{"tests": [""]}',
                      '{"tests": ["a\\nb"]}', '{"gates": ["' + "x" * 501 + '"]}',
                      json.dumps({"tests": ["a"] * 501}), '{"since": "integration"}',
                      '{"since": 3}'):  # fmt: skip
            assert post(data=wrong.encode()) == 400, wrong
        monkeypatch.setenv("SWARM_ACCEPTANCE", "0")
        assert post(json={}) == 503

    await asyncio.to_thread(all_of_them)
    assert pulled.box.requests == 0


async def test_one_check_at_a_time(pulled, address, monkeypatch):
    monkeypatch.setattr(ci_checker, "ALIVE_S", 0.1)
    said = []
    ci_checker._one_at_a_time.acquire()
    try:
        waits = asyncio.create_task(asyncio.to_thread(acceptance.ask, names(), None, said.append))
        deadline = time.monotonic() + 10
        while "another check runs" not in said and time.monotonic() < deadline:
            await asyncio.sleep(0.05)
        assert pulled.box.requests == 0 and "another check runs" in said
    finally:
        ci_checker._one_at_a_time.release()
    assert (await waits)["green"] is True and not ci_checker._one_at_a_time.locked()


@pytest.fixture
def slow(tmp_path, monkeypatch):
    """A sandbox that works until `slow.end` is set, and ends as the real one does."""
    where = str(tmp_path / "slow")
    monkeypatch.setattr(ci_checker, "SOCKET", where)
    monkeypatch.setattr(ci_checker, "ALIVE_S", 0.05)
    server = socket.socket(socket.AF_UNIX)
    server.bind(where)
    server.listen(4)
    state = types.SimpleNamespace(end=threading.Event(), started=0, ended=0)

    def run():
        while True:
            try:
                conn, _ = server.accept()
            except OSError:
                return
            with conn:
                state.started += 1
                request = json.loads(ci_sandbox.read_line(conn, ci_sandbox.MAX_REQUEST))
                ci_sandbox.read_exactly(conn, request["size"], os.devnull)
                state.end.wait(60)
                state.ended += 1
                conn.sendall(json.dumps({"green": True, "stage": "", "output": "", "stages": {},
                                         "acceptance": []}).encode())  # fmt: skip

    threading.Thread(target=run, daemon=True).start()
    yield state
    state.end.set()
    server.shutdown(socket.SHUT_RDWR)
    server.close()


def until(true, seconds=20):
    deadline, pause = time.monotonic() + seconds, threading.Event()
    while not true() and time.monotonic() < deadline:
        pause.wait(0.02)  # `pulled` takes the waiting out of time.sleep()
    return true()


@pytest.mark.parametrize("request_", [
    b"POST /accept HTTP/1.1\r\nHost: x\r\nContent-Length: 2\r\n\r\n{}",
    b"GET /check/1 HTTP/1.1\r\nHost: x\r\n\r\n",
], ids=["accept", "check"])  # fmt: skip
async def test_a_caller_that_goes_away_does_not_free_the_sandbox(pulled, address, slow, request_):
    """The next check would find it busy, and be red for that."""
    await pulled.publish(None)
    push(pulled, SLUGIFY)

    def leave():
        lock = ci_checker._one_at_a_time
        with socket.create_connection(address.removeprefix("http://").split(":")) as caller:
            caller.sendall(request_)
            heard = b""
            while b"the checks run" not in heard:
                heard += caller.recv(4096)
        # a line every 0.05 s, to nobody: forty of them
        assert not until(lambda: not lock.locked(), 2) and (slow.started, slow.ended) == (1, 0)
        slow.end.set()
        assert until(lambda: not lock.locked()) and slow.ended == 1
        return acceptance.ask(names(), None, lambda line: None)

    assert (await asyncio.to_thread(leave))["green"] is True and slow.started == 2


async def test_a_caller_that_says_nothing_is_not_waited_for(pulled, address, monkeypatch):
    monkeypatch.setattr(ci_acceptance, "CALLER_S", 0.2)

    def half():
        with socket.create_connection(address.removeprefix("http://").split(":")) as caller:
            caller.settimeout(20)
            caller.sendall(b"POST /accept HTTP/1.1\r\nHost: x\r\nContent-Length: 20\r\n\r\n{")
            return caller.recv(100)

    assert await asyncio.to_thread(half) == b"" and pulled.box.requests == 0


async def test_a_sandbox_that_breaks_off_is_no_verdict(pulled, address, monkeypatch):
    def broken(bundle, say):
        raise ConnectionResetError("the sandbox is gone")

    monkeypatch.setattr(ci_checker, "in_the_sandbox", broken)
    with pytest.raises(acceptance.Unavailable, match="not checked: the sandbox is gone"):
        await asyncio.to_thread(acceptance.ask, names(), None, lambda line: None)
    assert not ci_checker._one_at_a_time.locked()


def test_the_checker_runs_as_main_with_one_lock():
    """agent.ci_checker is `__main__` in its container: nothing may import it again."""
    code = ("import sys, runpy; sys.argv = ['x'];\n"
            "import agent.ci_acceptance\n"
            "assert 'agent.ci_checker' not in sys.modules")  # fmt: skip
    subprocess.run([PY, "-c", code], check=True, cwd=os.path.dirname(os.path.dirname(__file__)))


def _made(*args, **env) -> str:
    env = {k: v for k, v in os.environ.items() if k not in SETTINGS} | env
    cmd = ["make", "--no-print-directory", "-n", "compose", "ARGS=config", *args]
    return subprocess.run(cmd, cwd=ROOT, env=env, capture_output=True, text=True, check=True).stdout


SETTINGS = ("SWARM_ACCEPTANCE", *acceptance.SETTINGS)


def test_the_switch_reaches_the_local_check_when_it_is_set():
    """gate-checker's environment is a list of its own, without the switch."""
    assert "compose.acceptance.yaml" not in _made()
    assert "-f deploy/compose.acceptance.yaml" in _made(SWARM_ACCEPTANCE="0")
    assert _compose("compose.acceptance.yaml")["gate-checker"]["environment"][
        "SWARM_ACCEPTANCE"] == "${SWARM_ACCEPTANCE:-1}"  # fmt: skip


def _compose(name):
    with open(os.path.join(ROOT, "deploy", name)) as f:
        return yaml.safe_load(f)["services"]


def test_the_settings_of_the_agents_gate_reach_the_local_check():
    """As they are given to the agents; the sandbox's own checks stay what they are."""
    services = _compose("compose.acceptance.yaml")
    assert list(services) == ["gate-checker"] and list(services["gate-checker"]) == ["environment"]
    agents = _compose("compose.yaml")["agent-backend"]["environment"]
    given = services["gate-checker"]["environment"]
    assert given == {name: agents[name] for name in SETTINGS}
    for name in SETTINGS:
        assert "-f deploy/compose.acceptance.yaml" in _made(**{name: "a; b $x"}), name
        assert "-f deploy/compose.acceptance.yaml" in _made(f"{name}=0"), name


def test_the_settings_are_found_in_the_env_file(tmp_path):
    copy = tmp_path / "copy"
    for path in ("Makefile", "mk/lane-b.mk", "scripts/dotenv_value.sh"):
        (copy / path).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(os.path.join(ROOT, path), copy / path)
    (copy / "deploy").mkdir()
    env = {k: v for k, v in os.environ.items() if k not in SETTINGS}
    for text, there in (("OTHER=1\n", False), ("QUALITY_CHECKS=ruff check .;mypy a # b\n", True)):
        (copy / "deploy" / ".env").write_text(text)
        cmd = ["make", "--no-print-directory", "-n", "compose", "ARGS=config"]
        said = subprocess.run(cmd, cwd=copy, env=env, capture_output=True, text=True, check=True)
        assert ("compose.acceptance.yaml" in said.stdout) is there
