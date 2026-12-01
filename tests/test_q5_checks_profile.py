# ruff: noqa: F811 - fixtures are imported, then requested by name
"""Code-quality round Q5 — each repository declares its checks
(`.swarm/checks.toml`, read from the base commit)."""

import asyncio
import json
import os
import subprocess
import sys

import pytest

from agent import agent_worker, checks_profile, sandbox, sealed_gate
from tests.swarm_fixtures import BASE_FILES, git, make_remote, scripted  # noqa: F401
from tests.test_q0_scripted_engine import SLUGIFY, worker  # noqa: F401
from tests.test_r12_delivery import Message, insert, pool, row  # noqa: F401
from tests.test_r20_claim_lost import new_task

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
PY = sys.executable


def tool(name: str, code: int = 0) -> list[str]:
    """A check that records its argv and exits `code`."""
    return [PY, "-c", f"import sys, json; print(json.dumps(['{name}', *sys.argv[1:]])); "
                      f"sys.exit({code})"]  # fmt: skip


def profile_toml(fast=(), types=(), full=(), extra="") -> str:
    out = []
    for stage, checks in (("fast", fast), ("types", types), ("full", full)):
        for check in checks:
            out.append(f"[[{stage}]]")
            out.append(f"run = {json.dumps(check['run'])}")
            if "files" in check:
                out.append(f"files = {json.dumps(check['files'])}")
            if "ok" in check:
                out.append(f"ok = {json.dumps(check['ok'])}")
    return "\n".join(out) + "\n" + extra


def repo_at_base(tmp_path, files):
    repo = tmp_path / "repo"
    repo.mkdir(parents=True)
    git(repo, "init", "-q")
    for path, content in files.items():
        (repo / path).parent.mkdir(parents=True, exist_ok=True)
        (repo / path).write_text(content)
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "base")
    return repo, git(repo, "rev-parse", "HEAD").strip()


@pytest.fixture
def recorded(monkeypatch):
    calls = []
    real = sandbox._run

    async def spy(cmd, cwd, env, timeout, check=True, **kw):
        calls.append(list(cmd))
        return await real(cmd, cwd, env, timeout, check=check, **kw)

    monkeypatch.setattr(sandbox, "_run", spy)
    return calls


def gate(repo, base, verify=""):
    timings: dict = {}
    env = {**os.environ, "PATH": os.path.dirname(PY) + os.pathsep + os.environ["PATH"]}
    green, out = asyncio.run(sandbox.check_workspace(str(repo), env, verify, timings, base))
    return green, out, timings


def not_git(calls):
    return [c for c in calls if c[0] != "git"]


def test_a_typescript_fast_check_runs_on_a_changed_ts_file(tmp_path, recorded):
    prof = profile_toml(fast=[{"run": tool("tslint"), "files": ["**/*.ts", "**/*.tsx"]},
                              {"run": tool("pylint"), "files": ["**/*.py"]}],
                        full=[{"run": tool("tests")}])  # fmt: skip
    repo, base = repo_at_base(tmp_path, {".swarm/checks.toml": prof, "src/a.ts": "let a = 1;\n"})
    (repo / "src" / "a.ts").write_text("let a = 2;\n")
    (repo / "src" / "b.ts").write_text("let b = 2;\n")  # new, untracked
    green, out, timings = gate(repo, base)
    assert green is True, out
    calls = not_git(recorded)
    assert calls[0] == [*tool("tslint"), "src/a.ts", "src/b.ts"]
    assert not any(c[:3] == tool("pylint") for c in calls)  # no changed .py file
    assert calls[-1] == tool("tests")
    assert isinstance(timings["stage1_ms"], int) and timings["types_ms"] is None


def test_a_red_types_stage_skips_full(tmp_path, recorded):
    prof = profile_toml(types=[{"run": tool("tsc", 2)}], full=[{"run": tool("tests")}])
    repo, base = repo_at_base(tmp_path, {".swarm/checks.toml": prof, "x.ts": "1\n"})
    green, out, timings = gate(repo, base, verify="true")
    assert green is False and '"tsc"' in out and '"tests"' not in out
    assert not any(c == tool("tests") or c == ["true"] for c in recorded)
    assert isinstance(timings["types_ms"], int) and timings["stage2_ms"] is None


def test_stages_run_in_order_and_verify_cmd_last(tmp_path, recorded):
    prof = profile_toml(fast=[{"run": tool("lint"), "files": ["*.py"]}],
                        types=[{"run": tool("types")}],
                        full=[{"run": tool("tests", 5), "ok": [0, 5]}])  # fmt: skip
    repo, base = repo_at_base(tmp_path, {".swarm/checks.toml": prof, "a.py": "x = 1\n"})
    (repo / "a.py").write_text("x = 2\n")
    green, out, timings = gate(repo, base, verify="true")
    assert green is True, out
    assert not_git(recorded) == [[*tool("lint"), "a.py"], tool("types"), tool("tests", 5),
                                 ["true"]]  # fmt: skip
    assert all(isinstance(timings[k], int) for k in ("stage1_ms", "types_ms", "stage2_ms"))


def test_a_profile_edited_in_the_working_tree_is_ignored(tmp_path):
    strict = profile_toml(full=[{"run": ["false"]}])
    repo, base = repo_at_base(tmp_path, {".swarm/checks.toml": strict})
    (repo / ".swarm" / "checks.toml").write_text(profile_toml(full=[{"run": ["true"]}]))
    git(repo, "commit", "-qam", "the engine relaxes the checks")
    green, out, _ = gate(repo, base)
    assert green is False and "$ false" in out


def test_a_profile_added_by_the_change_is_ignored(tmp_path, recorded):
    repo, base = repo_at_base(tmp_path, {"app.py": "x = 1\n"})
    (repo / ".swarm").mkdir()
    (repo / ".swarm" / "checks.toml").write_text(profile_toml(full=[{"run": ["true"]}]))
    gate(repo, base)
    assert ["true"] not in recorded and ["ruff", "check", "."] in recorded  # today's gate


def test_no_profile_runs_todays_commands_byte_for_byte(tmp_path, recorded):
    repo, base = repo_at_base(tmp_path, BASE_FILES)
    (repo / "app.py").write_text("def add(a, b):\n    return b + a\n")
    green, out, timings = gate(repo, base)
    assert green is True, out
    assert not_git(recorded) == [
        ["ruff", "check", "--force-exclude", "app.py"], ["ruff", "check", "."], ["pytest", "-q"],
    ]  # fmt: skip
    assert timings.keys() == {"stage1_ms", "stage2_ms"}  # no new key either


def test_an_invalid_profile_is_red(tmp_path, recorded):
    bad = '[[fast]]\nrun = "ruff check"\nfiles = ["*.py"]\n'  # a string, not an argv
    repo, base = repo_at_base(tmp_path, {".swarm/checks.toml": bad})
    green, out, _ = gate(repo, base)
    assert green is False and "is invalid" in out and "argv" in out
    assert not not_git(recorded)  # nothing ran


@pytest.mark.parametrize(
    "text, word",
    [
        ("[[fast]]\nrun = ['x']\n", "files"),
        ("[[full]]\nrun = ['x']\nshell = true\n", "unknown key"),
        ("[surprise]\n", "unknown section"),
        ("[timeouts]\nfull = -1\n", "positive"),
        ("[[full]]\nrun = []\n", "non-empty"),
        ("not toml [", "TOML"),
    ],
)
def test_the_parser_refuses(text, word):
    with pytest.raises(checks_profile.ProfileError, match=word):
        checks_profile.parse(text)


def test_a_missing_tool_in_a_profile_is_red(tmp_path):
    prof = profile_toml(full=[{"run": ["no-such-checker-xyz"]}])
    repo, base = repo_at_base(tmp_path, {".swarm/checks.toml": prof})
    green, out, _ = gate(repo, base)
    assert green is False and "gate tool no-such-checker-xyz is not installed" in out


@pytest.mark.parametrize(
    "path, patterns, hit",
    [
        ("src/a.ts", ["**/*.ts"], True),
        ("a.ts", ["**/*.ts"], True),
        ("src/a.tsx", ["**/*.ts"], False),
        ("tests/x/test_a.py", ["tests/**"], True),
        ("pkg/test_a.py", ["**/test_*.py"], True),
        ("pkg/a_test.py", ["**/test_*.py"], False),
        ("a/b/c.spec.js", ["**/*.spec.*"], True),
        ("src/a.py", ["*.py"], False),
    ],
)
def test_globs(path, patterns, hit):
    assert checks_profile.matches(path, patterns) is hit


def test_the_sealed_gate_carries_the_types_stage():
    out = f"{sealed_gate.MARKER} n1 {json.dumps({'green': True, 'output': 'o', 'stage1_ms': 1, 'stage2_ms': 2, 'types_ms': 3})}"  # noqa: E501
    assert sealed_gate.parse(out, "n1") == (True, "o", {"stage1_ms": 1, "stage2_ms": 2,
                                                         "types_ms": 3})  # fmt: skip
    entry = open(os.path.join(ROOT, "agent", "gate_entry.py")).read()
    assert '"types_ms": timings.get("types_ms")' in entry


async def test_the_types_stage_time_is_recorded(pool, worker, tmp_path, monkeypatch, scripted):
    prof = profile_toml(fast=[{"run": ["ruff", "check", "--force-exclude"], "files": ["**/*.py"]}],
                        types=[{"run": tool("types")}],
                        full=[{"run": ["pytest", "-q"], "ok": [0, 5]}])  # fmt: skip
    bare = make_remote(tmp_path / "p", files={**BASE_FILES, ".swarm/checks.toml": prof})
    monkeypatch.setattr(sandbox, "_remote", lambda secret: f"file://{bare}")
    scripted.play([{"write": SLUGIFY}])
    task = new_task()
    await insert(pool, task)
    assert await agent_worker.process(pool, Message(task)) == "done"
    r = await row(pool, task)
    assert isinstance(r["gate_types_ms"], int) and r["first_pass_green"] is True


# --- this repository's profile ---------------------------------------------------


def test_this_repositorys_profile_reproduces_its_gate():
    with open(os.path.join(ROOT, ".swarm", "checks.toml")) as f:
        prof = checks_profile.parse(f.read())
    assert [c.run for c in prof.fast] == [["ruff", "check", "--force-exclude"]]
    assert prof.fast[0].files == ["**/*.py"]
    assert [c.run for c in prof.full] == [["ruff", "check", "."], ["pytest", "-q"]]
    assert prof.full[1].ok == (0, 5)
    assert sandbox.QUALITY_FAST_CHECK == "ruff check --force-exclude"
    assert sandbox.QUALITY_CHECKS == "ruff check .;pytest -q"


def test_this_repositorys_types_stage_passes_today():
    with open(os.path.join(ROOT, ".swarm", "checks.toml")) as f:
        (types,) = checks_profile.parse(f.read()).types
    modules = [a for a in types.run if a.startswith("agent/")]
    assert len(modules) == 26 and "agent/sandbox.py" not in modules
    argv = [os.path.join(os.path.dirname(PY), types.run[0]), *types.run[1:]]
    out = subprocess.run(argv, cwd=ROOT, capture_output=True, text=True, timeout=600)
    assert out.returncode == 0, out.stdout[-2000:]


# --- make profile-init --------------------------------------------------------------


def init(tmp_path, files):
    root = tmp_path / "target"
    for path, content in files.items():
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_text(content)
    out = subprocess.run([PY, os.path.join(ROOT, "scripts", "profile_init.py"), str(root)],
                         capture_output=True, text=True, check=True)  # fmt: skip
    return root, out.stdout


def test_profile_init_proposes_a_python_profile_the_gate_accepts(tmp_path, recorded):
    pyproject = ('[project]\nname = "t"\nversion = "0"\n\n[dependency-groups]\n'
                 'dev = ["pytest>=8", "ruff>=0.7", "mypy>=1"]\n[tool.pytest.ini_options]\n'
                 'pythonpath = ["."]\n')  # fmt: skip
    files = {"pyproject.toml": pyproject, "app.py": "def add(a: int, b: int) -> int:\n"
             "    return a + b\n", "tests/test_app.py": "from app import add\n\n\n"
             "def test_add():\n    assert add(1, 2) == 3\n"}  # fmt: skip
    root, text = init(tmp_path, files)
    prof = checks_profile.parse(text)
    assert [c.run[0] for c in prof.fast] == ["ruff"] and [c.run for c in prof.types] == [
        ["mypy", "."]
    ]
    assert prof.tests_run == ["pytest", "-q"] and "tests/**" in prof.tests_paths
    # commit it to the target, change a file: the gate runs it green
    repo, base = repo_at_base(tmp_path / "g", {**files, ".swarm/checks.toml": text})
    (repo / "app.py").write_text("def add(a: int, b: int) -> int:\n    return b + a\n")
    green, out, timings = gate(repo, base)
    assert green is True, out
    assert ["mypy", "."] in recorded and isinstance(timings["types_ms"], int)


def test_profile_init_proposes_a_typescript_profile(tmp_path):
    pkg = {"name": "t", "scripts": {"typecheck": "tsc --noEmit", "test": "node --test"},
           "devDependencies": {"typescript": "5.6.3", "eslint": "9.0.0"},
           "engines": {"node": ">=22"}}  # fmt: skip
    _, text = init(tmp_path, {"package.json": json.dumps(pkg)})
    prof = checks_profile.parse(text)
    # Q8 (D-068 (c)): node itself runs every tool — a target image has no npm
    assert prof.fast[0].run == ["node", "node_modules/eslint/bin/eslint.js"]
    assert "**/*.ts" in prof.fast[0].files
    assert prof.types[0].run == ["node", "node_modules/typescript/bin/tsc", "--noEmit"]
    assert prof.full[0].run == ["node", "--test"]
    assert prof.tests_run == ["node", "--test"] and prof.toolchain == {"node": "22"}


def test_profile_init_says_when_it_found_nothing(tmp_path):
    _, text = init(tmp_path, {"README.md": "x\n"})
    assert "No checks found" in text and checks_profile.parse(text).full == []
