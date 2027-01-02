#!/usr/bin/env python3
"""Propose a checks profile for a repository from its manifests (code-quality
round Q5) and print it — `make profile-init TARGET=<checkout>`.

Reads, when present: pyproject.toml (ruff, mypy, pytest — as tool sections or
dependencies), package.json (eslint, the type-check script or TypeScript, the
test script and runner: Node's built-in runner, jest, vitest), go.mod and
Cargo.toml. Prints a `.swarm/checks.toml` the gate accepts; review it, commit
it to the target repository, and the swarm's gate reads it from each task's
base commit. Format: conventions/checks-profile.md.

    python scripts/profile_init.py <checkout> [--output <file>]
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tomllib

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from agent import checks_profile  # noqa: E402
from scripts import profile_stack  # noqa: E402

PY_TESTS = ["tests/**", "test/**", "**/test_*.py", "**/*_test.py"]
JS_TESTS = ["test/**", "tests/**", "**/__tests__/**", "**/*.test.*", "**/*.spec.*"]
JS_FILES = ["**/*.ts", "**/*.tsx", "**/*.js", "**/*.jsx", "**/*.mjs", "**/*.cjs"]


def _toml(path: str) -> dict:
    try:
        with open(path, "rb") as f:
            return tomllib.load(f)
    except (OSError, tomllib.TOMLDecodeError):
        return {}


def _python(root: str, out: dict) -> None:
    data = _toml(os.path.join(root, "pyproject.toml"))
    if not data and not os.path.exists(os.path.join(root, "setup.py")):
        return
    tool = data.get("tool", {})
    deps = " ".join(
        data.get("project", {}).get("dependencies", [])
        + [d for group in data.get("dependency-groups", {}).values() for d in group
           if isinstance(d, str)]
        + [d for extra in data.get("project", {}).get("optional-dependencies", {}).values()
           for d in extra]
    ).lower()  # fmt: skip
    out["toolchain"]["python"] = "3.12"
    if "ruff" in tool or "ruff" in deps:
        out["fast"].append({"run": ["ruff", "check", "--force-exclude"], "files": ["**/*.py"]})
        out["full"].append({"run": ["ruff", "check", "."]})
    if "mypy" in tool or "mypy" in deps:
        out["types"].append({"run": ["mypy", "."]})
    if "pytest" in tool or "pytest" in deps or os.path.isdir(os.path.join(root, "tests")):
        out["full"].append({"run": ["pytest", "-q"], "ok": [0, 5]})
        out["tests"] = {"paths": PY_TESTS, "run": ["pytest", "-q"]}


def _node(root: str, out: dict) -> None:
    try:
        with open(os.path.join(root, "package.json")) as f:
            pkg = json.load(f)
    except (OSError, json.JSONDecodeError):
        return
    scripts = pkg.get("scripts", {})  # their presence only: npm does not run in a target image
    deps = {**pkg.get("dependencies", {}), **pkg.get("devDependencies", {})}
    engines = pkg.get("engines", {}).get("node", "")
    m = re.search(r"\d+", engines)  # Q16 (C21): the first number of a range, not all its digits
    major = m.group(0) if m else "22"
    if os.environ.get("TARGET_NODE_Q16", "1") == "0":  # as before Q16: every digit before a "."
        major = "".join(c for c in engines.split(".")[0] if c.isdigit()) or "22"
    out["toolchain"]["node"] = major
    # Q8: every command runs `node` itself — a target image carries the node
    # binary but not npm/npx (Artistic-2.0), so package scripts are not run
    if "eslint" in deps:
        out["fast"].append({"run": ["node", "node_modules/eslint/bin/eslint.js"],
                            "files": JS_FILES})  # fmt: skip
    if "typescript" in deps:
        out["types"].append({"run": ["node", "node_modules/typescript/bin/tsc", "--noEmit"]})
    if "vitest" in deps:
        run = ["node", "node_modules/vitest/vitest.mjs", "run"]
    elif "jest" in deps:
        run = ["node", "node_modules/jest/bin/jest.js"]
    else:
        run = ["node", "--test"]  # Node's built-in test runner
    if "test" in scripts or "vitest" in deps or "jest" in deps:
        out["full"].append({"run": run})
    out["tests"] = {"paths": JS_TESTS, "run": run}


def _go(root: str, out: dict) -> None:
    if os.path.exists(os.path.join(root, "go.mod")):
        out["toolchain"]["go"] = "1"
        out["types"].append({"run": ["go", "vet", "./..."]})
        out["full"].append({"run": ["go", "test", "./..."]})
        out["tests"] = {"paths": ["**/*_test.go"], "run": ["go", "test"]}


def _cargo(root: str, out: dict) -> None:
    if os.path.exists(os.path.join(root, "Cargo.toml")):
        out["toolchain"]["rust"] = "1"
        out["types"].append({"run": ["cargo", "check", "--offline"]})
        out["full"].append({"run": ["cargo", "test", "--offline"]})
        out["tests"] = {"paths": ["tests/**"], "run": ["cargo", "test", "--offline", "--test"]}


def propose(root: str) -> dict:
    out: dict = {"fast": [], "types": [], "full": [], "tests": {}, "toolchain": {}}
    for detect in (_python, _node, _go, _cargo):
        detect(root, out)
    out["protected"] = {"paths": [".forgejo/**", ".github/**"]}
    if os.environ.get("PROFILE_STACK", "1") != "0":  # lane D: 0 = the proposal of 4.4
        profile_stack.extend(root, out)  # the further tools, services and the canon
    return out


def _value(v) -> str:
    return json.dumps(v, ensure_ascii=False)  # JSON strings, lists and numbers are TOML values


def render(profile: dict) -> str:
    lines = [
        "# Proposed by `make profile-init` (scripts/profile_init.py) — review, then",
        "# commit as .swarm/checks.toml. Format: conventions/checks-profile.md.",
        "",
    ]
    head, tail = profile_stack.lines(profile)  # lane D
    lines += head
    for stage in checks_profile.STAGES:
        for check in profile[stage]:
            lines.append(f"[[{stage}]]")
            for key in ("run", "files", "ok"):
                if key in check:
                    lines.append(f"{key} = {_value(check[key])}")
            lines.append("")
    for section in ("tests", "protected", "toolchain"):
        if profile.get(section):
            lines.append(f"[{section}]")
            for key, value in profile[section].items():
                lines.append(f"{key} = {_value(value)}")
            lines.append("")
    lines += tail
    if not any(profile[s] for s in checks_profile.STAGES):
        lines.append("# No checks found in the manifests: add them by hand.")
    return "\n".join(lines).rstrip() + "\n"


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    p.add_argument("target", help="a checkout of the repository")
    p.add_argument("--output", help="write the profile here instead of printing it")
    args = p.parse_args(argv)
    if not os.path.isdir(args.target):
        print(f"profile-init: {args.target} is not a directory", file=sys.stderr)
        return 2
    text = render(propose(args.target))
    checks_profile.parse(text)  # never print a profile the gate would refuse
    if args.output:
        with open(args.output, "w") as f:
            f.write(text)
    else:
        sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
