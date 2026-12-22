# ruff: noqa: E501 - the scripted histories are data
"""Code-quality round Q16 (G4, the reader's review of D-080).

C13: a held-out file is a test unless it fails at the fix without a test
module's name — a Jest `__tests__/` file, a `test/<name>.js` and a profile's
own test names are mined again. C15: only an import path into the checkout
(an editable install) is shadowed, so the miner sees what the grader sees.
C16: a manifest counts only where a lockfile follows it; pnpm's overrides
count. Switches: MINE_PACK_Q16, SWARM_DEPS_Q16, TARGET_NODE_Q16 restore the
behaviour before Q16.
"""

import asyncio
import hashlib
import json
import os
import shutil

import pytest

from agent import sandbox, sealed_gate
from tests.swarm_fixtures import git
from tests.test_q16_target_and_packs import (
    CALC,
    FIXED,
    LOCK,
    PY,
    PYPROJECT,
    TEST_SUB,
    changes,
    commit,
    mine_pack,
    new_repo,
    profile_init,
    target_image,
)

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
needs_node = pytest.mark.skipif(not shutil.which("node"), reason="Node is not present here")
NODE_TEST = ("const t = require('node:test');\nconst a = require('node:assert');\n"
             "const sub = require('{up}src/sub.js');\n"
             "t.test('sub', () => a.strictEqual(sub(3, 1), 2));\n")  # fmt: skip


@pytest.fixture
def py_path(monkeypatch):
    import sys

    monkeypatch.setenv("PATH", os.path.dirname(sys.executable) + os.pathsep + os.environ["PATH"])
    for name in ("FORGEJO_TOKEN", "SWARM_DEPS_ROOT", "MINE_PACK_Q16", "PYTHONPATH"):
        monkeypatch.delenv(name, raising=False)


def mine(repo, tmp_path):
    return mine_pack.mine(str(repo), str(tmp_path / "p"), 10, workdir=str(tmp_path))


# --- C13: a real test under another name is mined, a helper still is not run as one ---


@needs_node
@pytest.mark.parametrize("test_path, up", [
    ("src/__tests__/sub.js", "../../"),  # Jest's convention, a default glob
    ("test/sub.js", "../"),  # node --test / mocha under test/
])  # fmt: skip
def test_a_node_test_without_a_marker_in_its_name_is_mined(tmp_path, py_path, test_path, up):
    repo = new_repo(tmp_path)
    commit(repo, {".swarm/checks.toml": '[tests]\nrun = ["node", "--test"]\n',
                  "src/sub.js": "module.exports = (a, b) => a + b;\n"}, "base")  # fmt: skip
    fix = commit(repo, {"src/sub.js": "module.exports = (a, b) => a - b;\n",
                        test_path: NODE_TEST.format(up=up)}, "Fix sub")  # fmt: skip
    valid, rejected = mine(repo, tmp_path)
    assert rejected == [] and [v["fix"] for v in valid] == [fix]
    assert valid[0]["fail_to_pass"] == [test_path]


def test_a_profiles_own_test_names_are_mined(tmp_path, py_path):
    repo = new_repo(tmp_path)
    commit(repo, {"calc.py": CALC, "pyproject.toml": PYPROJECT,
                  ".swarm/checks.toml": '[tests]\npaths = ["checks/**"]\n'
                                        'run = ["python", "-m", "pytest", "-q"]\n'}, "base")  # fmt: skip
    commit(repo, {"calc.py": FIXED, "checks/check_sub.py": TEST_SUB,
                  "checks/conftest.py": "import pytest\n"}, "Fix sub")  # fmt: skip
    valid, rejected = mine(repo, tmp_path)
    assert rejected == [] and valid[0]["fail_to_pass"] == ["checks/check_sub.py"]
    assert valid[0]["pass_to_pass"] == []  # the conftest fails at the fix: held out, not a test


def test_a_test_module_that_fails_at_the_fix_still_rejects(tmp_path, py_path):
    repo = new_repo(tmp_path)
    commit(repo, {"calc.py": CALC, "pyproject.toml": PYPROJECT}, "base")
    commit(repo, {"calc.py": FIXED, "tests/test_sub.py": TEST_SUB.replace("== 2", "== 9"),
                  "tests/conftest.py": "import pytest\n"}, "Fix sub")  # fmt: skip
    valid, rejected = mine(repo, tmp_path)
    assert valid == [] and [r["reason"] for r in rejected] == [
        "held-out tests fail at the fixing commit: tests/test_sub.py"
    ]


# --- C15: the miner imports what the grader imports -----------------------------------


@pytest.mark.parametrize("layout", ["calc.py", "src/calc/__init__.py"])
def test_a_test_only_an_added_path_could_import_is_rejected_as_the_grader_would(tmp_path, py_path,
                                                                                 layout):  # fmt: skip
    repo = new_repo(tmp_path)
    commit(repo, {layout: CALC}, "base")  # no pythonpath setting, plain `pytest -q`, no install
    commit(repo, {layout: FIXED, "tests/test_sub.py": TEST_SUB}, "Fix sub")
    valid, rejected = mine(repo, tmp_path)
    assert valid == [] and [r["reason"] for r in rejected] == [
        "held-out tests fail at the fixing commit: tests/test_sub.py"
    ]


def test_only_import_paths_into_the_checkout_are_shadowed(tmp_path, py_path, monkeypatch):
    repo = tmp_path / "checkout"
    (repo / "src").mkdir(parents=True)
    tree = new_repo(tmp_path, "tree")
    commit(tree, {"a.py": "x = 1\n"}, "base")
    monkeypatch.setenv("PYTHONPATH", os.pathsep.join([str(repo / "src"), str(tmp_path / "x")]))
    assert mine_pack.checkout_paths(str(repo), str(tree), dict(os.environ)) == [str(tree / "src")]
    monkeypatch.setenv("PYTHONPATH", str(tmp_path / "x"))
    env = mine_pack.tree_env(str(repo), str(tree), "HEAD")
    assert env["PYTHONPATH"] == str(tmp_path / "x")  # nothing added: the grader's environment


# --- C16: only a manifest a lockfile follows, and pnpm's own fields ---------------------

PKG = {"name": "x", "devDependencies": {"left-pad": "1.3.0"}}


def test_a_manifest_no_lockfile_follows_is_not_a_dependency_change(tmp_path):
    base = {"pyproject.toml": PY, "uv.lock": "version = 1\n",
            "tests/fixtures/app/package.json": json.dumps(PKG)}  # fmt: skip
    edit = {"tests/fixtures/app/package.json": json.dumps({**PKG, "devDependencies": {}})}
    assert changes(tmp_path / "a", base, edit) == []
    edit = {"pyproject.toml": PY.replace('"requests"', '"rich"')}  # requirements.txt only
    assert changes(tmp_path / "b", {"pyproject.toml": PY, "requirements.txt": "requests\n"},
                   edit) == []  # fmt: skip


def test_a_workspace_members_manifest_follows_the_root_lockfile(tmp_path):
    root = {"name": "w", "workspaces": ["packages/*"]}
    base = {"package.json": json.dumps(root), "package-lock.json": LOCK,
            "packages/a/package.json": json.dumps(PKG),
            "tests/fixtures/app/package.json": json.dumps(PKG)}  # fmt: skip
    edit = {"packages/a/package.json": json.dumps({**PKG, "dependencies": {"x": "1"}})}
    assert changes(tmp_path / "a", base, edit) == ["packages/a/package.json"]
    member = '[project]\nname = "m"\nversion = "0"\ndependencies = []\n'
    base = {"pyproject.toml": PY + '\n[tool.uv.workspace]\nmembers = ["pkgs/*"]\n',
            "uv.lock": "version = 1\n", "pkgs/m/pyproject.toml": member}  # fmt: skip
    edit = {"pkgs/m/pyproject.toml": member.replace("[]", '["rich"]')}
    assert changes(tmp_path / "b", base, edit) == ["pkgs/m/pyproject.toml"]
    root.pop("workspaces")  # not a workspace: a nested manifest is its own
    base = {"package.json": json.dumps(root), "package-lock.json": LOCK,
            "packages/a/package.json": json.dumps(PKG)}  # fmt: skip
    edit = {"packages/a/package.json": json.dumps({**PKG, "dependencies": {"x": "1"}})}
    assert changes(tmp_path / "c", base, edit) == []


def test_pnpm_overrides_are_a_dependency_change(tmp_path):
    base = {"package.json": json.dumps(PKG), "pnpm-lock.yaml": "lockfileVersion: '9.0'\n"}
    for i, extra in enumerate(({"overrides": {"a": "1"}}, {"patchedDependencies": {"a": "p"}})):
        edit = {"package.json": json.dumps({**PKG, "pnpm": extra})}
        assert changes(tmp_path / str(i), base, edit) == ["package.json"]


# --- the switches restore the behaviour before Q16 ------------------------------------


def test_swarm_deps_q16_0_restores_q8_in_a_target_image(tmp_path, monkeypatch):
    monkeypatch.setenv("SWARM_DEPS_Q16", "0")
    base = {"pyproject.toml": PY, "uv.lock": "version = 1\n"}
    assert changes(tmp_path / "a", base, {"pyproject.toml": PY + "\n[tool.ruff]\n"}) == [
        "pyproject.toml"
    ]
    repo = new_repo(tmp_path, "pv", "main")
    files = {"uv.lock": "version = 1\n", "website/requirements.txt": "sphinx\n"}
    rev = commit(repo, files, "base")
    root = tmp_path / "deps"
    venv = {p: root / hashlib.sha256(c.encode()).hexdigest() / "venv" for p, c in files.items()}
    for v in venv.values():
        (v / "bin").mkdir(parents=True)
    env = asyncio.run(sandbox.prepare_dependencies(str(repo), {"PATH": "/usr/bin"}, rev, str(root)))
    assert env["VIRTUAL_ENV"] == str(venv["website/requirements.txt"])  # the last, as Q8
    assert sealed_gate.container_env({"SWARM_DEPS_Q16": "0"})["SWARM_DEPS_Q16"] == "0"


def test_mine_pack_q16_0_mines_as_q9(tmp_path, py_path, monkeypatch):
    monkeypatch.setenv("MINE_PACK_Q16", "0")
    repo = new_repo(tmp_path)
    commit(repo, {"calc.py": CALC, "pyproject.toml": PYPROJECT}, "base")
    commit(repo, {"calc.py": FIXED, "tests/test_sub.py": TEST_SUB,
                  "tests/conftest.py": "import pytest\n"}, "Fix sub")  # fmt: skip
    out = tmp_path / "p"
    (out / "old").mkdir(parents=True)
    (out / "old" / "task.json").write_text('{"id": "old"}\n')
    valid, rejected = mine_pack.mine(str(repo), str(out), 10, workdir=str(tmp_path))
    assert valid == [] and [r["reason"] for r in rejected] == [
        "held-out tests fail at the fixing commit: tests/conftest.py"
    ]
    assert (out / "old" / "task.json").is_file()  # an earlier run's instance is kept
    git(tmp_path, "clone", "-q", "-b", "integration", str(repo), "clone")
    git(tmp_path / "clone", "branch", "-qm", "integration", "work")
    assert mine_pack.branch_of(str(tmp_path / "clone")) == "HEAD"  # origin/integration not tried
    assert "PYTHONPATH" not in mine_pack.tree_env(str(repo), str(tmp_path), "HEAD")


def test_target_node_q16_0_restores_the_node_value(tmp_path, monkeypatch):
    monkeypatch.setenv("TARGET_NODE_Q16", "0")
    (tmp_path / "package.json").write_text(json.dumps({"engines": {"node": ">=18 <21"}}))
    assert profile_init.propose(str(tmp_path))["toolchain"]["node"] == "1821"
    (tmp_path / ".swarm").mkdir()
    (tmp_path / ".swarm" / "checks.toml").write_text('[toolchain]\nnode = "1821"\n')
    assert target_image.toolchain(str(tmp_path)) == {"node": "1821"}


def test_the_switches_are_documented():
    with open(os.path.join(ROOT, ".env.example")) as f:
        text = f.read()
    for name in ("SWARM_DEPS_Q16", "MINE_PACK_Q16", "TARGET_NODE_Q16"):
        assert f"#{name}=1 " in text, name
