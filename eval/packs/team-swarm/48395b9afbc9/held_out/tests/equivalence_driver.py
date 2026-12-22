#!/usr/bin/env python3
"""Run fixed scripted-engine scenarios through one tree's sandbox flow and
print what is observable, as JSON (code-quality round Q16, §7).

    python tests/equivalence_driver.py <tree root> <fake engine path>

Run from the tree root (its `agent` package is imported). The engine commits
its own work; the caller sets every switch of the round to its restoring
value. Printed per scenario: the outcome, the run's counters, the prompts the
engine received, and the remote afterwards (branches, commit subjects and
authors, the pushed tree's blobs) — never anything time- or path-dependent.
"""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import tempfile

TREE, FAKE_ENGINE = sys.argv[1], sys.argv[2]
sys.path[:0] = [TREE, os.path.join(TREE, "agent", "gen")]

from swarm.v1 import task_pb2  # noqa: E402

from agent import sandbox  # noqa: E402

BASE = {
    "app.py": "def add(a, b):\n    return a + b\n",
    "tests/test_app.py": "from app import add\n\n\ndef test_add():\n    assert add(1, 2) == 3\n",
    "pyproject.toml": '[tool.pytest.ini_options]\npythonpath = ["."]\n',
}
SLUG = {
    "slug.py": "def slugify(text):\n    return '-'.join(text.lower().split())\n",
    "tests/test_slug.py": (
        "from slug import slugify\n\n\ndef test_slugify():\n    assert slugify('A b') == 'a-b'\n"
    ),
}
RED = {**SLUG, "slug.py": "import os\n\n\n" + SLUG["slug.py"]}  # ruff F401
SCENARIOS = {
    "commits-its-work": [{"write": SLUG, "commit": "add slugify"}],
    "red-then-repaired": [
        {"write": RED, "commit": "add slugify"},
        {"write": SLUG, "commit": "drop the unused import"},
    ],
    "red-to-the-end": [  # every repair still red, each a different change
        {
            "write": {**RED, "slug.py": f"import {mod}\n\n\n" + SLUG["slug.py"]},
            "commit": f"try {mod}",
        }
        for mod in ("os", "sys", "re")
    ],
}
IDENTITY = {
    "GIT_AUTHOR_NAME": "t",
    "GIT_AUTHOR_EMAIL": "t@x",
    "GIT_COMMITTER_NAME": "t",
    "GIT_COMMITTER_EMAIL": "t@x",
}


def git(cwd, *args):
    return subprocess.run(
        ["git", *args],
        cwd=cwd,
        check=True,
        capture_output=True,
        text=True,
        env={**os.environ, **IDENTITY},
    ).stdout


class Budget:
    async def spend(self, n):
        pass

    async def spent(self):
        return 0


def remote_with_base(root: str) -> str:
    seed, bare = os.path.join(root, "seed"), os.path.join(root, "remote.git")
    os.makedirs(seed)
    git(seed, "init", "-q", "-b", "integration")
    for path, content in BASE.items():
        os.makedirs(os.path.dirname(os.path.join(seed, path)) or seed, exist_ok=True)
        with open(os.path.join(seed, path), "w") as f:
            f.write(content)
    git(seed, "add", "-A")
    git(seed, "commit", "-qm", "base")
    git(root, "clone", "-q", "--bare", seed, bare)
    return bare


def observe(bare: str) -> dict:
    branches = git(bare, "branch", "--list", "--format=%(refname:short)").split()
    out = {
        "branches": sorted(
            b if not b.startswith("feature/") else "feature/<task>" for b in branches
        )
    }
    for b in branches:
        if b.startswith("feature/"):
            out["log"] = git(bare, "log", "--format=%s|%an|%ae", b).splitlines()
            out["tree"] = git(bare, "ls-tree", "-r", b).splitlines()
    return out


async def scenario(name: str, entries: list, root: str) -> dict:
    work = os.path.join(root, name)
    os.makedirs(work)
    bare = remote_with_base(work)
    script = os.path.join(work, "script.json")
    with open(script, "w") as f:
        json.dump(entries, f)
    os.environ["FAKE_ENGINE_SCRIPT"] = script
    sandbox._remote = lambda secret: f"file://{bare}"
    sandbox.SANDBOX_WORKDIR = os.path.join(work, "sandbox")
    task = task_pb2.Task(
        task_id="00000000-0000-4000-8000-000000000001",
        role="backend",
        title="add slugify",
        branch="feature/00000000-0000-4000-8000-000000000001",
    )
    try:
        result = await sandbox.run_sandboxed_aider(task, "tok", budget=Budget())
        outcome = "pushed"
        counters = {
            "first_pass_green": result.first_pass_green,
            "repair_cycles": result.repair_cycles,
            "tokens": result.tokens_spent,
        }
    except Exception as err:  # noqa: BLE001 - the outcome is what is compared
        outcome = f"{type(err).__name__}: {str(err).splitlines()[0]}"
        counters = {}
    with open(script + ".log") as f:
        prompts = [json.loads(line)["argv"][-1] for line in f]
    return {"outcome": outcome, "counters": counters, "prompts": prompts, **observe(bare)}


async def main() -> None:
    sandbox.ENGINE_CMD = f"{sys.executable} {FAKE_ENGINE} {{message}}"
    with tempfile.TemporaryDirectory() as root:
        out = {name: await scenario(name, entries, root) for name, entries in SCENARIOS.items()}
    print(json.dumps(out, indent=1, sort_keys=True))


if __name__ == "__main__":
    asyncio.run(main())
