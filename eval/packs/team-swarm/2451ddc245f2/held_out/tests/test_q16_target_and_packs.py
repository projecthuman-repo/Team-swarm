# ruff: noqa: E501 - the scripted histories are data
"""Code-quality round Q16 (G4) — the target image and the mined packs.

C13: helpers and data under tests.paths are held out but not run. C14: a
scratch worktree gets the target's dependencies. C15: an editable install
does not leak the checkout's code. C16: only a dependency change fails the
task. C17: AGENT_IMAGE from deploy/.env reaches the lane's sealed gate. C18:
the root venv wins. C19: a mined pack is rebuilt, not added to. C20: a plain
clone is mined from origin's integration. C21: a node range gives its major.
"""

import asyncio
import glob
import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys

import pytest

from agent import sandbox, sealed_gate
from tests.swarm_fixtures import git

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))


def _load(name: str):
    spec = importlib.util.spec_from_file_location(f"{name}_q16g4",
                                                  os.path.join(ROOT, "scripts", f"{name}.py"))  # fmt: skip
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


mine_pack = _load("mine_pack")
target_image = _load("target_image")
profile_init = _load("profile_init")


def commit(repo, files: dict, message: str) -> str:
    for path, content in files.items():
        (repo / path).parent.mkdir(parents=True, exist_ok=True)
        (repo / path).write_text(content)
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", message)
    return git(repo, "rev-parse", "HEAD").strip()


def new_repo(tmp_path, name="r", branch="integration"):
    repo = tmp_path / name
    repo.mkdir(parents=True)
    git(repo, "init", "-q", "-b", branch)
    return repo


CALC = "def sub(a, b):\n    return a + b\n"
FIXED = "def sub(a, b):\n    return a - b\n"
TEST_SUB = "from calc import sub\n\n\ndef test_sub():\n    assert sub(3, 1) == 2\n"
PYPROJECT = '[tool.pytest.ini_options]\npythonpath = ["."]\n'


@pytest.fixture
def py_path(monkeypatch):
    monkeypatch.setenv("PATH", os.path.dirname(sys.executable) + os.pathsep + os.environ["PATH"])
    monkeypatch.delenv("FORGEJO_TOKEN", raising=False)
    monkeypatch.delenv("SWARM_DEPS_ROOT", raising=False)


# --- C13: helpers and data are held out, not run --------------------------------------


@pytest.mark.parametrize("extra", [
    {"tests/conftest.py": "import pytest\n"},
    {"tests/data/cases.json": '[[3, 1, 2]]\n'},
    {"tests/helpers.py": "ONE = 1\n", "tests/__init__.py": ""},
])  # fmt: skip
def test_a_commit_that_also_changes_a_helper_is_mined(tmp_path, py_path, extra):
    repo = new_repo(tmp_path)
    commit(repo, {"calc.py": CALC, "pyproject.toml": PYPROJECT}, "base")
    fix = commit(repo, {"calc.py": FIXED, "tests/test_sub.py": TEST_SUB, **extra}, "Fix sub")
    out = tmp_path / "p"
    valid, rejected = mine_pack.mine(str(repo), str(out), 10, workdir=str(tmp_path))
    assert rejected == [] and [v["fix"] for v in valid] == [fix]
    assert valid[0]["fail_to_pass"] == ["tests/test_sub.py"] and valid[0]["pass_to_pass"] == []
    for path in extra:  # held out all the same: the runner copies them in
        assert (out / valid[0]["id"] / "held_out" / path).is_file()


def test_a_commit_that_changes_only_a_helper_is_not_a_candidate(tmp_path, py_path):
    repo = new_repo(tmp_path)
    commit(repo, {"calc.py": CALC, "pyproject.toml": PYPROJECT}, "base")
    commit(repo, {"calc.py": FIXED, "tests/conftest.py": "X = 1\n"}, "Fix sub, conftest")
    assert mine_pack.mine(str(repo), str(tmp_path / "p"), 10, workdir=str(tmp_path)) == ([], [])


def test_test_modules_are_named_like_tests():
    for path in ("tests/test_sub.py", "tests/sub_test.py", "test/sub.test.js",
                 "src/a.spec.ts", "pkg/x_test.go"):  # fmt: skip
        assert mine_pack.is_test_module(path), path
    for path in ("tests/conftest.py", "tests/__init__.py", "tests/data/cases.json",
                 "tests/test_cases.json", "test/helpers.js"):  # fmt: skip
        assert not mine_pack.is_test_module(path), path


# --- C14: the scratch worktree gets the target's dependencies (Node) ------------------

LOCK = '{"lockfileVersion": 3}\n'
MINUS = "module.exports = (a, b) => a - b;\n"


def node_history(tmp_path):
    repo = new_repo(tmp_path)
    commit(repo, {
        "package.json": '{"name": "x"}\n', "package-lock.json": LOCK, ".gitignore": "node_modules/\n",
        ".swarm/checks.toml": '[tests]\npaths = ["test/**"]\nrun = ["node", "--test"]\n',
        "src/sub.js": "const minus = require('minus');\nmodule.exports = (a, b) => a + b;\n",
    }, "base")  # fmt: skip
    commit(repo, {
        "src/sub.js": "const minus = require('minus');\nmodule.exports = minus;\n",
        "test/sub.test.js": "const t = require('node:test');\nconst a = require('node:assert');\n"
                            "const sub = require('../src/sub.js');\n"
                            "t.test('sub', () => a.strictEqual(sub(3, 1), 2));\n",
    }, "Fix sub")  # fmt: skip
    return repo


needs_node = pytest.mark.skipif(not shutil.which("node"), reason="Node is not present here")


@needs_node
def test_a_node_target_is_mined_with_the_checkouts_node_modules(tmp_path, py_path):
    repo = node_history(tmp_path)
    (repo / "node_modules" / "minus").mkdir(parents=True)
    (repo / "node_modules" / "minus" / "index.js").write_text(MINUS)
    valid, rejected = mine_pack.mine(str(repo), str(tmp_path / "p"), 10, workdir=str(tmp_path))
    assert rejected == [] and valid[0]["fail_to_pass"] == ["test/sub.test.js"]


@needs_node
def test_a_node_target_is_mined_with_a_target_images_caches(tmp_path, py_path, monkeypatch):
    repo = node_history(tmp_path)
    root = tmp_path / "deps"
    module = root / hashlib.sha256(LOCK.encode()).hexdigest() / "node_modules" / "minus"
    module.mkdir(parents=True)
    (module / "index.js").write_text(MINUS)
    monkeypatch.setenv("SWARM_DEPS_ROOT", str(root))
    valid, rejected = mine_pack.mine(str(repo), str(tmp_path / "p"), 10, workdir=str(tmp_path))
    assert rejected == [] and valid[0]["fail_to_pass"] == ["test/sub.test.js"]


def test_a_lockfile_without_a_cache_rejects_the_candidate(tmp_path, py_path, monkeypatch):
    repo = node_history(tmp_path)
    monkeypatch.setenv("SWARM_DEPS_ROOT", str(tmp_path / "no-deps"))
    valid, rejected = mine_pack.mine(str(repo), str(tmp_path / "p"), 10, workdir=str(tmp_path))
    assert valid == [] and [r["reason"] for r in rejected] == [
        "no dependency cache for package-lock.json"
    ]


# --- C15: an editable install of the target does not leak the checkout's code ---------


def test_an_editable_install_does_not_hide_the_worktrees_code(tmp_path, monkeypatch):
    repo = new_repo(tmp_path)
    commit(repo, {"src/calc/__init__.py": CALC,
                  ".swarm/checks.toml": '[tests]\npaths = ["tests/**"]\n'
                                        'run = ["python", "-m", "pytest", "-q"]\n'}, "base")  # fmt: skip
    commit(repo, {"src/calc/__init__.py": FIXED, "tests/test_sub.py": TEST_SUB}, "Fix sub")
    venv = tmp_path / "venv"
    subprocess.run([sys.executable, "-m", "venv", "--without-pip", str(venv)], check=True)
    site = glob.glob(str(venv / "lib" / "python*" / "site-packages"))[0]
    pytest_site = os.path.dirname(os.path.dirname(pytest.__file__))
    with open(os.path.join(site, "host.pth"), "w") as f:
        f.write(pytest_site + "\n")
    with open(os.path.join(site, "_editable_impl_calc.pth"), "w") as f:  # `uv sync`'s editable
        f.write(str(repo / "src") + "\n")
    monkeypatch.setenv("PATH", str(venv / "bin") + os.pathsep + os.environ["PATH"])
    monkeypatch.delenv("SWARM_DEPS_ROOT", raising=False)
    valid, rejected = mine_pack.mine(str(repo), str(tmp_path / "p"), 10, workdir=str(tmp_path))
    assert rejected == [] and valid[0]["fail_to_pass"] == ["tests/test_sub.py"]


# --- C16: only a dependency change fails the task in a target image ---------------------


def changes(tmp_path, base_files: dict, edit: dict) -> list[str]:
    repo = new_repo(tmp_path, "dc", "main")
    base = commit(repo, base_files, "base")
    for path, content in edit.items():
        if content is None:
            (repo / path).unlink()
        else:
            (repo / path).write_text(content)
    return asyncio.run(sandbox.dependency_changes(str(repo), dict(os.environ), base))


PY = '[project]\nname = "x"\nversion = "0"\ndependencies = ["requests"]\n'
PKG = {"name": "x", "scripts": {"test": "node --test"}, "devDependencies": {"typescript": "5.9.3"}}


@pytest.mark.parametrize("edit, expected", [
    ({"pyproject.toml": PY + "\n[tool.ruff]\nline-length = 100\n"}, []),
    ({"pyproject.toml": PY.replace('"requests"', '"requests", "rich"')}, ["pyproject.toml"]),
    ({"pyproject.toml": PY + '\n[dependency-groups]\ndev = ["pytest"]\n'}, ["pyproject.toml"]),
    ({"package.json": json.dumps({**PKG, "scripts": {"test": "node --test test/"}})}, []),
    ({"package.json": json.dumps({**PKG, "devDependencies": {"typescript": "5.9.2"}})}, ["package.json"]),
    ({"package.json": None}, ["package.json"]),
    ({"uv.lock": "version = 2\n"}, ["uv.lock"]),
])  # fmt: skip
def test_only_a_dependency_change_needs_a_rebuilt_image(tmp_path, edit, expected):
    base = {"pyproject.toml": PY, "uv.lock": "version = 1\n", "package.json": json.dumps(PKG),
            "package-lock.json": LOCK}  # fmt: skip
    assert changes(tmp_path, base, edit) == expected


def test_a_new_manifest_without_dependencies_is_not_a_dependency_change(tmp_path):
    assert changes(tmp_path, {"a.py": "x = 1\n"}, {"pyproject.toml": "[tool.ruff]\n"}) == []
    assert changes(tmp_path / "2", {"a.py": "x = 1\n"}, {"pyproject.toml": PY}) == [
        "pyproject.toml"
    ]


# --- C17: AGENT_IMAGE in deploy/.env reaches the lane's sealed gate ---------------------

FAKE_RT = """#!/bin/sh
echo "$*" >> "{log}"
[ "$1 $2" = "image inspect" ] && exit "${{FAKE_INSPECT:-0}}"
exit 0
"""
FAKE_PY = """#!/bin/sh
exec "{python}" -c 'import sys; sys.path.insert(0, "{root}"); from agent import sealed_gate; print("gate image", sealed_gate.image())'
"""


def lane(tmp_path, dotenv: str, inspect: int = 0, **env) -> tuple[str, list[str]]:
    copy = tmp_path / "lane"
    (copy / "scripts").mkdir(parents=True)
    (copy / "deploy").mkdir()
    for name in ("escalation_lane.sh", "dotenv_value.sh"):
        shutil.copy2(os.path.join(ROOT, "scripts", name), copy / "scripts" / name)
    (copy / "deploy" / ".env").write_text(dotenv)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    log = tmp_path / "rt.log"
    for name, text in (("rt", FAKE_RT.format(log=log)), ("uv", "#!/bin/sh\nexit 0\n")):
        (bin_dir / name).write_text(text)
        (bin_dir / name).chmod(0o755)
    (tmp_path / "env" / "bin").mkdir(parents=True)
    fake_python = tmp_path / "env" / "bin" / "python"
    fake_python.write_text(FAKE_PY.format(python=sys.executable, root=ROOT))
    fake_python.chmod(0o755)
    run_env = {k: v for k, v in os.environ.items()
               if k not in ("AGENT_IMAGE", "ESCALATION_GATE_IMAGE", "ESCALATION_GATE")}  # fmt: skip
    run_env.update(PATH=f"{bin_dir}{os.pathsep}{os.environ['PATH']}", RUNTIME=str(bin_dir / "rt"),
                   ESCALATION_ENV=str(tmp_path / "env"), FAKE_INSPECT=str(inspect), **env)  # fmt: skip
    out = subprocess.run(["bash", str(copy / "scripts" / "escalation_lane.sh")], env=run_env,
                         capture_output=True, text=True, timeout=60)  # fmt: skip
    assert out.returncode == 0, out.stderr
    return out.stdout, log.read_text().splitlines() if log.exists() else []


def test_agent_image_in_deploy_env_is_the_lanes_gate_image(tmp_path):
    out, calls = lane(tmp_path, "AGENT_IMAGE=swarm-target-x:dev\n")
    assert "gate image swarm-target-x:dev" in out
    assert not any(c.startswith("build") for c in calls)


def test_a_missing_target_image_is_never_built_from_the_agent_containerfile(tmp_path):
    out, calls = lane(tmp_path, 'AGENT_IMAGE="swarm-target-x:dev"\n', inspect=1)
    assert "gate image swarm-target-x:dev" in out
    assert not any(c.startswith("build") for c in calls)


def test_the_shell_and_escalation_gate_image_still_win(tmp_path):
    out, _ = lane(tmp_path / "a", "AGENT_IMAGE=from-env:dev\n", AGENT_IMAGE="from-shell:dev")
    assert "gate image from-shell:dev" in out
    out, calls = lane(tmp_path / "b", "AGENT_IMAGE=from-env:dev\n", inspect=1,
                      ESCALATION_GATE_IMAGE="gate:dev")  # fmt: skip
    assert "gate image gate:dev" in out
    assert "build -f deploy/Containerfile.agent -t gate:dev ." in calls


def test_without_agent_image_the_lane_builds_the_agent_image_as_before(tmp_path):
    out, calls = lane(tmp_path, "# nothing\n", inspect=1)
    assert "gate image swarm-agent:dev" in out
    assert "build -f deploy/Containerfile.agent -t swarm-agent:dev ." in calls


async def test_a_missing_target_image_names_make_target_image(monkeypatch):
    monkeypatch.setattr(sealed_gate.os, "getuid", lambda: 1000)
    monkeypatch.setenv("RUNTIME", "/bin/sh")
    monkeypatch.delenv("ESCALATION_GATE_IMAGE", raising=False)
    monkeypatch.setenv("AGENT_IMAGE", "swarm-target-x:dev")

    async def absent(*args, **kwargs):
        return 1, ""

    why = await sealed_gate.ready(absent)
    assert "swarm-target-x:dev (AGENT_IMAGE) is not built" in why and "make target-image" in why
    assert "Containerfile.agent" not in why


# --- C18: the root lockfile's venv is the gate's python -------------------------------


def test_the_root_venv_wins_over_a_nested_requirements(tmp_path):
    repo = new_repo(tmp_path, "pv", "main")
    files = {"uv.lock": "version = 1\n", "pyproject.toml": PY,
             "website/requirements.txt": "sphinx\n", "a/requirements.txt": "docutils\n"}  # fmt: skip
    base = commit(repo, files, "base")
    root = tmp_path / "deps"
    venv = {p: root / hashlib.sha256(c.encode()).hexdigest() / "venv"
            for p, c in files.items() if p != "pyproject.toml"}  # fmt: skip
    for v in venv.values():
        (v / "bin").mkdir(parents=True)
    env = asyncio.run(sandbox.prepare_dependencies(str(repo), {"PATH": "/usr/bin"}, base,
                                                   str(root)))  # fmt: skip
    path = env["PATH"].split(os.pathsep)
    assert path[0] == str(venv["uv.lock"] / "bin") and env["VIRTUAL_ENV"] == str(venv["uv.lock"])
    assert path[1:3] == [str(venv["a/requirements.txt"] / "bin"),
                         str(venv["website/requirements.txt"] / "bin")]  # fmt: skip


# --- C19: a pack mined again loses the earlier run's instances --------------------------


def test_mining_again_replaces_the_earlier_instances(tmp_path, py_path):
    repo = new_repo(tmp_path)
    commit(repo, {"calc.py": CALC, "pyproject.toml": PYPROJECT}, "base")
    commit(repo, {"calc.py": FIXED, "tests/test_sub.py": TEST_SUB}, "Fix sub")
    out = tmp_path / "p"
    (out / "notes").mkdir(parents=True)  # not an instance: kept
    (valid,), _ = mine_pack.mine(str(repo), str(out), 10, workdir=str(tmp_path))
    assert [t["id"] for t in mine_pack.load_pack(str(out))] == [valid["id"]]
    assert mine_pack.mine(str(repo), str(out), 0, workdir=str(tmp_path)) == ([], [])
    assert mine_pack.load_pack(str(out)) == [] and (out / "notes").is_dir()


# --- C20: a plain clone is mined from origin's integration ------------------------------


def test_a_plain_clone_is_mined_from_origins_integration(tmp_path, py_path, capsys):
    origin = new_repo(tmp_path, "origin", "main")
    commit(origin, {"calc.py": CALC, "pyproject.toml": PYPROJECT}, "base")
    git(origin, "checkout", "-qb", "integration")
    fix = commit(origin, {"calc.py": FIXED, "tests/test_sub.py": TEST_SUB}, "Fix sub")
    git(origin, "checkout", "-q", "main")
    git(tmp_path, "clone", "-q", str(origin), "clone")
    clone = tmp_path / "clone"
    assert mine_pack.branch_of(str(clone)) == "origin/integration"
    valid, _ = mine_pack.mine(str(clone), str(tmp_path / "p"), 10, workdir=str(tmp_path))
    assert [v["fix"] for v in valid] == [fix]
    assert "mine-pack: walking origin/integration" in capsys.readouterr().err


# --- C21: a node range gives its first major, and a bad value stops the build ----------


@pytest.mark.parametrize("engines, major", [
    (">=18 <21", "18"), ("^20 || ^22", "20"), ("20.x", "20"), ("~18.17.0", "18"), ("", "22"),
])  # fmt: skip
def test_the_node_major_is_the_first_number_of_the_range(tmp_path, engines, major):
    (tmp_path / "package.json").write_text(json.dumps({"engines": {"node": engines}}))
    assert profile_init.propose(str(tmp_path))["toolchain"]["node"] == major


def test_a_node_value_that_is_not_a_major_stops_the_build(tmp_path):
    (tmp_path / ".swarm").mkdir()
    (tmp_path / ".swarm" / "checks.toml").write_text('[toolchain]\nnode = "1821"\n')
    with pytest.raises(target_image.TargetError, match="node = '1821'"):
        target_image.toolchain(str(tmp_path))
    (tmp_path / ".swarm" / "checks.toml").write_text('[toolchain]\nnode = "20"\n')
    assert target_image.toolchain(str(tmp_path)) == {"node": "20"}
