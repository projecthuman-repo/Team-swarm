#!/usr/bin/env python3
"""Inside a target image, with no network (code-quality round Q8): one
scripted task on the TypeScript fixture passes fast, types and full.

Run by scripts/target_image_smoke.sh as
    <runtime> run --rm --network none -v <fixture>:/fixture:ro
        -v tests/fake_engine.py:/tmp/fake_engine.py:ro <target image>
        python /app/scripts/target_task_smoke.py
The fixture's dependency cache comes from the image (SWARM_DEPS_ROOT); the
remote is a bare repository made from /fixture; the engine is the scripted
engine of tests/fake_engine.py. Prints PASS and exits 0, or says what failed.
"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import subprocess
import sys
import tempfile
import types

sys.path.insert(0, "/app")

from agent import sandbox  # noqa: E402

FIXTURE = os.environ.get("TARGET_FIXTURE", "/fixture")
ENGINE = os.environ.get("FAKE_ENGINE", "/tmp/fake_engine.py")  # nosec B108 - container path
GIT = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
       "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid"}  # fmt: skip


class Budget:
    async def spend(self, n):
        return None


def main() -> int:
    if not sandbox.deps_root():
        print("FAIL: SWARM_DEPS_ROOT is not set — not a target image")
        return 1
    root = tempfile.mkdtemp(prefix="target-smoke-")
    seed = os.path.join(root, "seed")
    shutil.copytree(FIXTURE, seed, ignore=shutil.ignore_patterns("node_modules", "build"))
    env = {**os.environ, **GIT}
    for cmd in (["git", "init", "-q", "-b", "integration"], ["git", "add", "-A"],
                ["git", "commit", "-qm", "base"]):  # fmt: skip
        subprocess.run(cmd, cwd=seed, env=env, check=True)
    bare = os.path.join(root, "remote.git")
    subprocess.run(["git", "clone", "-q", "--bare", seed, bare], env=env, check=True)
    script = os.path.join(root, "script.json")
    with open(script, "w") as f:
        json.dump([{"write": {
            "src/max.ts": "export function max(values: number[]): number {\n"
                          "  return Math.max(...values);\n}\n",
            "test/max.test.ts": 'import { test } from "node:test";\n'
                                'import { strictEqual } from "node:assert";\n'
                                'import { max } from "../src/max.js";\n\n'
                                'test("max", () => {\n  strictEqual(max([1, 3, 2]), 3);\n});\n',
        }}], f)  # fmt: skip
    os.environ.update(GIT, FAKE_ENGINE_SCRIPT=script, SWARM_OPEN_PR="0")
    sandbox._remote = lambda secret: f"file://{bare}"
    sandbox.SANDBOX_WORKDIR = os.path.join(root, "work")
    sandbox.ENGINE_CMD = f"{sys.executable} {ENGINE} {{message}}"
    task = types.SimpleNamespace(task_id="00000000-0000-0000-0000-00000000f008",
                                 title="add max", branch="feature/target-smoke", spec_ref="",
                                 verify_cmd="", role="backend")  # fmt: skip
    result = asyncio.run(sandbox.run_sandboxed_aider(task, "none", budget=Budget()))
    ok = result.first_pass_green and result.gate_types_ms is not None
    print(json.dumps({"first_pass_green": result.first_pass_green,
                      "gate_types_ms": result.gate_types_ms,
                      "gate_stage2_ms": result.gate_stage2_ms}))  # fmt: skip
    pushed = subprocess.run(["git", "rev-parse", "--verify", "feature/target-smoke"], cwd=bare,
                            capture_output=True).returncode == 0  # fmt: skip
    if ok and pushed:
        print("PASS: types (tsc --noEmit) and full (tsc, node --test) green, no network")
        return 0
    print(f"FAIL: green={result.first_pass_green} types_ms={result.gate_types_ms} pushed={pushed}")
    return 1


if __name__ == "__main__":
    sys.exit(main())
