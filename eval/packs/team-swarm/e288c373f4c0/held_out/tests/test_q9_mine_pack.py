# ruff: noqa: F811, E501 - fixtures are imported by name; the scripted history is data
"""Code-quality round Q9 — task packs with held-out tests, mined from history."""

import importlib.util
import json
import os
import sys

import pytest

from tests.swarm_fixtures import forge, git, make_remote  # noqa: F401

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
spec = importlib.util.spec_from_file_location(
    "mine_pack_q9", os.path.join(ROOT, "scripts", "mine_pack.py")
)
mine_pack = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mine_pack)

BASE = {
    "calc.py": "def add(a, b):\n    return a + b\n\n\ndef sub(a, b):\n    return a + b\n",
    "tests/test_add.py": "from calc import add\n\n\ndef test_add():\n    assert add(1, 2) == 3\n",
    "pyproject.toml": '[tool.pytest.ini_options]\npythonpath = ["."]\n',
}
FIXED_SUB = "def add(a, b):\n    return a + b\n\n\ndef sub(a, b):\n    return a - b\n"
HISTORY = [
    # 1 a valid instance: the fix and a test that fails without it
    ({"calc.py": FIXED_SUB,
      "tests/test_sub.py": "from calc import sub\n\n\ndef test_sub():\n    assert sub(3, 1) == 2\n"},
     "Fix sub, which added (fixes #7)\n\nThe subtraction was an addition.\n\n"
     "diff --git a/calc.py b/calc.py\n--- a/calc.py\n+++ b/calc.py\n"),
    # 2 the held-out test passes at the base already
    ({"calc.py": FIXED_SUB + "\n\ndef mul(a, b):\n    return a * b\n",
      "tests/test_add_more.py": "from calc import add\n\n\ndef test_zero():\n    assert add(0, 0) == 0\n"},
     "Add mul"),
    # 3 the held-out test fails at the fixing commit
    ({"calc.py": FIXED_SUB + "\n\ndef mul(a, b):\n    return a * b\n\n\ndef div(a, b):\n"
                 "    return a // b\n",
      "tests/test_div.py": "from calc import div\n\n\ndef test_div():\n    assert div(7, 2) == 3.5\n"},
     "Add div"),
    # 4 no non-test change
    ({"tests/test_more.py": "def test_true():\n    assert 1 == 1\n"}, "More tests"),
    # 5 no test change: not a candidate
    ({"README.md": "calc\n"}, "Docs"),
]  # fmt: skip


@pytest.fixture
def history(tmp_path, monkeypatch):
    seed = tmp_path / "repo"
    seed.mkdir()
    git(seed, "init", "-q", "-b", "integration")
    for path, content in BASE.items():
        (seed / path).parent.mkdir(parents=True, exist_ok=True)
        (seed / path).write_text(content)
    git(seed, "add", "-A")
    git(seed, "commit", "-qm", "base")
    shas = []
    for files, message in HISTORY:
        for path, content in files.items():
            (seed / path).parent.mkdir(parents=True, exist_ok=True)
            (seed / path).write_text(content)
        git(seed, "add", "-A")
        git(seed, "commit", "-qm", message)
        shas.append(git(seed, "rev-parse", "HEAD").strip())
    # the target's environment: this interpreter's pytest
    monkeypatch.setenv("PATH", os.path.dirname(sys.executable) + os.pathsep + os.environ["PATH"])
    monkeypatch.delenv("FORGEJO_TOKEN", raising=False)
    return seed, shas


def test_the_miner_emits_the_valid_instance_and_rejects_the_invalid_ones(history, tmp_path):
    repo, shas = history
    out = tmp_path / "packs" / "fixture"
    valid, rejected = mine_pack.mine(str(repo), str(out), 100, workdir=str(tmp_path))
    (inst,) = valid
    assert inst["fix"] == shas[0] and inst["base"] == git(repo, "rev-parse", f"{shas[0]}~1").strip()
    assert inst["fail_to_pass"] == ["tests/test_sub.py"] and inst["pass_to_pass"] == []
    assert inst["title"] == "Fix sub, which added (fixes #7)"
    assert inst["body"] == "The subtraction was an addition."  # cut before the patch text
    assert inst["reference"] == {"files": 1, "hunks": 1, "lines": 2}
    assert inst["role"] == "backend" and inst["tests_run"] == ["pytest", "-q"]
    held = out / inst["id"] / "held_out" / "tests" / "test_sub.py"
    assert "assert sub(3, 1) == 2" in held.read_text()
    reasons = {r["commit"]: r["reason"] for r in rejected}
    assert reasons[shas[1]] == "held-out tests pass at the base (no fail-to-pass)"
    assert reasons[shas[2]].startswith(
        "held-out tests fail at the fixing commit: tests/test_div.py"
    )
    assert reasons[shas[3]] == "no non-test change"
    assert shas[4] not in reasons  # not a candidate at all
    lines = (out / "rejected.jsonl").read_text().splitlines()
    assert len(lines) == 3 and all(json.loads(x)["reason"] for x in lines)
    (task,) = mine_pack.load_pack(str(out))
    assert task["id"] == inst["id"] and task["dir"].endswith(inst["id"])


def test_max_limits_the_valid_instances(history, tmp_path):
    repo, _ = history
    valid, _ = mine_pack.mine(str(repo), str(tmp_path / "p"), 0, workdir=str(tmp_path))
    assert valid == []


def test_a_linked_issue_supplies_the_task_text(history, tmp_path, forge, monkeypatch):
    repo, shas = history
    forge.issues.append({"number": 7, "title": "sub adds", "body": "It should subtract.",
                         "labels": [{"id": 3, "name": "bug"}]})  # fmt: skip
    monkeypatch.setenv("FORGEJO_TOKEN", "tok")
    valid, _ = mine_pack.mine(str(repo), str(tmp_path / "p"), 100, workdir=str(tmp_path))
    (inst,) = valid
    assert (inst["title"], inst["body"], inst["labels"]) == ("sub adds", "It should subtract.",
                                                             ["bug"])  # fmt: skip
    assert "token tok" in forge.tokens


def test_the_miner_uses_the_profile_at_the_base(tmp_path, monkeypatch):
    """A profile's tests.paths decide what is a test file."""
    seed = tmp_path / "r"
    seed.mkdir()
    git(seed, "init", "-q", "-b", "main")
    prof = '[tests]\npaths = ["checks/**"]\nrun = ["pytest", "-q"]\n'
    for path, content in {**BASE, ".swarm/checks.toml": prof}.items():
        (seed / path).parent.mkdir(parents=True, exist_ok=True)
        (seed / path).write_text(content)
    git(seed, "add", "-A")
    git(seed, "commit", "-qm", "base")
    (seed / "calc.py").write_text(FIXED_SUB)
    (seed / "checks").mkdir()
    (seed / "checks" / "test_sub.py").write_text(
        "from calc import sub\n\n\ndef test_sub():\n    assert sub(3, 1) == 2\n"
    )
    git(seed, "add", "-A")
    git(seed, "commit", "-qm", "fix sub")
    monkeypatch.setenv("PATH", os.path.dirname(sys.executable) + os.pathsep + os.environ["PATH"])
    valid, _ = mine_pack.mine(str(seed), str(tmp_path / "p"), 10, workdir=str(tmp_path))
    assert [v["fail_to_pass"] for v in valid] == [["checks/test_sub.py"]]


def test_the_golden_pack_is_the_smoke_pack():
    with open(os.path.join(ROOT, "eval", "golden", "README.md")) as f:
        assert "the **smoke pack**" in f.read()
    assert len([n for n in os.listdir(os.path.join(ROOT, "eval", "golden"))
                if n.endswith(".json")]) == 10  # fmt: skip
