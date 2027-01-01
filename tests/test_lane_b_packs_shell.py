"""Lane B, second round, row B11: what the gate runs of a pack's shell blocks, really run.

tests/fixtures/packs/shell.txt holds blocks, all of them made up, each below a line `%% <what>`:
`red`: when pytest, mypy and ruff fail, the block has to fail too, or nobody runs it and that is
said. `green`: when they pass, it has to pass. `note`: nobody runs it, and that is said."""

import os
import re
import shlex
import shutil
import subprocess

import pytest

from agent.packs import check, program, verify
from agent.packs.registry import Repository

HERE = os.path.dirname(os.path.abspath(__file__))
IMAGE = {"pytest", "ruff", "mypy", "python", "python3", "bash", "sh", "git", "jq"}
CHECKS = ("pytest", "ruff", "mypy")
FILES = {
    "README.md": "# Harbour\n", "lock/gate.py": "def level():\n    return 1\n",
    ".env.example": "A=1\n", "tests/lock/test_gate.py": "", "services/lock/tests/a.py": "",
    "web/package.json": "{}\n",
}  # fmt: skip


def blocks():
    with open(os.path.join(HERE, "fixtures", "packs", "shell.txt"), encoding="utf-8") as f:
        found = re.split(r"(?m)^%% (red|green|note)\n", f.read())[1:]
    return [pytest.param(found[i], found[i + 1].rstrip("\n"), id=f"{found[i]}-{i // 2}")
            for i in range(0, len(found), 2)]  # fmt: skip


@pytest.fixture(scope="module")
def made(tmp_path_factory):
    """A repository on the disk, and tools that fail or pass as they are told to."""
    root = tmp_path_factory.mktemp("harbour")
    for name, text in FILES.items():
        path = root / "work" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    (root / "bin").mkdir()
    for name in CHECKS:
        tool = root / "bin" / name
        tool.write_text('#!/bin/bash\necho "OK ${0##*/} $*: 1 passed"; exit "$ENDS"\n')
        tool.chmod(0o755)
    who = ["-c", "user.name=a", "-c", "user.email=a@example.org"]
    for args in (["init", "-q"], ["add", "-A"], ["commit", "-qm", "a"]):
        subprocess.run(["git", "-C", root / "work", *who, *args], check=True, capture_output=True)
    return root


@pytest.fixture
def tree(made, tmp_path, monkeypatch):
    monkeypatch.setattr(verify.shutil, "which", lambda name: name if name in IMAGE else None)
    monkeypatch.setattr(verify, "_module", lambda name: name in IMAGE)
    return shutil.copytree(made, tmp_path / "tree")


def run(tree, script, ends):
    env = {**os.environ, "PATH": f"{tree / 'bin'}:{os.environ['PATH']}", "ENDS": ends}
    return subprocess.run(shlex.split(script), cwd=tree / "work", env=env, capture_output=True,
                          text=True, timeout=30, stdin=subprocess.DEVNULL)  # fmt: skip


@pytest.mark.parametrize(("what", "block"), blocks())
def test_the_gate_ends_as_the_checks_do(tree, what, block):
    text = ("# Harbour — prompt pack\n\n## Prompt 1 — The lock\n\n**Your task.** Build it.\n\n"
            f"### Verify\n```bash\n{block}\n```\n")  # fmt: skip
    repository = Repository("swarm/harbour", FILES, FILES.__getitem__)
    packs = check.read_all([("harbour.md", text.encode())], strict=False)
    program.check(packs, repository, every=True)
    assert not packs[0].problems
    judged = verify.of(packs[0].prompts[0], repository)
    script = verify.script(judged)
    if what == "note" or not script:
        assert what != "green" and not script, block
        assert any(one.why for one in judged), block
        return
    came = run(tree, script, "1" if what == "red" else "0")
    assert (came.returncode != 0) == (what == "red"), (block, script, came.stdout, came.stderr)
