"""The test runners whose word on one test can be read (lane B, row B3).

A runner is one entry of RUNNERS: how it is recognised in a command of the checks
profile, which files are its own, how the tests of some files (or of all) are run so that
it leaves a report, and what reads that report. The report never comes from words on the
screen: every runner has a reporter of ours, or its own machine-readable stream. The
reporters lie beside this file and are copied, with the names that are asked for, into a
new directory outside the repository; the report appears there. Files are named by their
whole path, for a runner may work in another directory than the repository's root (`uv run
--directory backend pytest`, a conftest.py that changes it):

    {"tests": [{"file", "path": [suite …, name], "outcome", "said"}], "errors": [{"file", "said"}]}

`outcome` is passed, failed, skipped, xfailed, deselected or "not run". A whole file is
run, never one test of it: a test that needs the ones before it is judged as the
repository's own check judges it.

Another runner: one more entry, a test of it against the real tool in
tests/test_lane_b_runners.py, and its row in conventions/extensions.d/lane-b.toml.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
from collections.abc import Callable
from dataclasses import dataclass, field

from agent.commands import unwrapped
from agent.test_runners import go

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = re.compile(r"\.(?:[cm]?[jt]sx?)$")
MAX_REPORT = 64 * 2**20
OUTCOMES = {"passed", "failed", "skipped", "xfailed", "deselected", "not run"}


@dataclass(frozen=True)
class Runner:
    name: str
    files: re.Pattern  # the files it can run
    recognised: Callable[[list[str]], bool]
    # (the profile's command, the files' whole paths or [], the new directory) -> the
    # command, and what is added to its environment
    command: Callable[[list[str], list[str], str], tuple[list[str], dict[str, str]]]
    copies: tuple[str, ...] = ()
    read: Callable[[str, str], dict] | None = None  # (the output, the repository) -> a report
    ids: bool = False  # `file::name` is the runner's own id: it begins with the outermost class


@dataclass
class Report:
    tests: list[dict] = field(default_factory=list)
    errors: list[dict] = field(default_factory=list)
    out: str = ""  # what the command wrote
    why: str = ""  # no report: why not
    ids: bool = False  # its runner's


def _runs(*words: str) -> Callable[[list[str]], bool]:
    return lambda run: unwrapped(run)[: len(words)] == list(words)


def _without(run: list[str], names: tuple[str, ...]) -> list[str]:
    """`run` without these options and their values."""
    kept, skip = [], False
    for arg in run:
        if skip:
            skip = False
        elif arg in names:
            skip = True
        elif not arg.startswith(tuple(f"{name}=" for name in names)):
            kept.append(arg)
    return kept


def _pytest(run: list[str], files: list[str], where: str) -> tuple[list[str], dict[str, str]]:
    # `env PYTHONPATH=src pytest`: the command's own comes after ours
    run = [arg.replace("=", f"={where}{os.pathsep}", 1) if arg.startswith("PYTHONPATH=") else arg
           for arg in run]  # fmt: skip
    # a file of another part of the repository, which this command cannot import, must not
    # keep its own files from running
    ours = ["-p", "swarm_pytest", "--continue-on-collection-errors"]
    return [*run, *ours, *files], {"PYTHONPATH": where}


def _is_unittest(run: list[str]) -> bool:
    return _runs("unittest")(run) and "-m" in run


def _unittest(run: list[str], files: list[str], where: str) -> tuple[list[str], dict[str, str]]:
    at = run.index("unittest")
    rest = run[at + 1 :]
    # `discover` takes no files: the reporter leaves out what is not asked for
    files = [] if "discover" in rest else files
    return [*run[: at - 1], os.path.join(where, "swarm_unittest.py"), *rest, *files], {}


def _vitest(run: list[str], files: list[str], where: str) -> tuple[list[str], dict[str, str]]:
    return [*run, *files, f"--reporter={os.path.join(where, 'swarm_vitest.mjs')}"], {}


def _jest(run: list[str], files: list[str], where: str) -> tuple[list[str], dict[str, str]]:
    # `--reporters` takes every word after it: the files come first
    exact = [*files, "--runTestsByPath"] if files else []
    return [*run, *exact, f"--reporters={os.path.join(where, 'swarm_jest.cjs')}"], {}


def _is_node_test(run: list[str]) -> bool:
    return _runs("node")(run) and "--test" in run


def _node_test(run: list[str], files: list[str], where: str) -> tuple[list[str], dict[str, str]]:
    run = _without(run, ("--test-reporter", "--test-reporter-destination"))
    at = run.index("--test") + 1  # after the first file node reads no more options
    ours = [f"--test-reporter={os.path.join(where, 'swarm_node.mjs')}",
            f"--test-reporter-destination={os.path.join(where, 'report.json')}"]  # fmt: skip
    return [*run[:at], *ours, *run[at:], *files], {}


# in this order: the first that recognises a command runs it
RUNNERS = (
    Runner("pytest", re.compile(r"\.py$"), _runs("pytest"), _pytest,
           ("swarm_pytest.py", "swarm_names.py"), ids=True),
    Runner("unittest", re.compile(r"\.py$"), _is_unittest, _unittest,
           ("swarm_unittest.py", "swarm_names.py")),
    Runner("vitest", SCRIPT, _runs("vitest"), _vitest, ("swarm_vitest.mjs",)),
    Runner("jest", SCRIPT, _runs("jest"), _jest, ("swarm_jest.cjs",)),
    Runner("node --test", SCRIPT, _is_node_test, _node_test, ("swarm_node.mjs",)),
    Runner("go test", re.compile(r"_test\.go$"), go.recognised, go.command, (), go.read),
)  # fmt: skip


def of(run: list[str]) -> Runner | None:
    return next((r for r in RUNNERS if r.recognised(run)), None)


async def report(runner: Runner, run: list[str], files: list[str], bare: list[str], repo: str,
                 env: dict, timeout: int, workdir: str) -> Report:  # fmt: skip
    """Run the tests of `files` — with none: all — and read what became of them. `bare`:
    names without a file; the reporters that can leave out the files without one."""
    from agent import sandbox

    top = os.path.realpath(repo)
    paths = [os.path.join(top, name) for name in files]
    where = tempfile.mkdtemp(prefix="named-", dir=workdir)
    try:
        for name in runner.copies:
            shutil.copyfile(os.path.join(HERE, name), os.path.join(where, name))
        with open(os.path.join(where, "names.json"), "w") as f:
            json.dump({"root": top, "files": paths, "bare": bare}, f)
        cmd, more = runner.command(run, paths, where)
        if more.get("PYTHONPATH") and env.get("PYTHONPATH"):
            more["PYTHONPATH"] += os.pathsep + env["PYTHONPATH"]
        got = Report(ids=runner.ids)
        try:
            _, got.out = await sandbox._run(cmd, repo, {**env, **more}, timeout, check=False)
        except FileNotFoundError as err:
            got.why = sandbox._not_run(cmd[0], err)
            return got
        except TimeoutError as err:
            got.why = str(err)
            return got
        try:
            said = runner.read(got.out, top) if runner.read else _read(where)
            got.tests, got.errors = _checked(said["tests"], top), _checked(said["errors"], top)
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as err:
            got.why = f"it left no report that can be read ({type(err).__name__}: {err})"
        return got
    finally:
        shutil.rmtree(where, ignore_errors=True)


def _read(where: str) -> dict:
    path = os.path.join(where, "report.json")
    if os.path.getsize(path) > MAX_REPORT:
        raise ValueError("a report of more than 64 MB")
    with open(path) as f:
        return json.load(f)


def _checked(records: list, top: str) -> list[dict]:
    """The records with their files as the repository names them; what is not of the
    form raises."""
    found = []
    for one in records:
        file = one["file"]
        if file is not None:
            file = os.path.relpath(os.path.realpath(os.path.join(top, file)), top)
        clean = {"file": file, "said": str(one.get("said") or "")}
        if "outcome" in one:
            if one["outcome"] not in OUTCOMES:
                raise ValueError(f"an unknown outcome {one['outcome']!r}")
            clean |= {"path": [str(p) for p in one["path"]], "outcome": one["outcome"]}
        found.append(clean)
    return found
