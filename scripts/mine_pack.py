#!/usr/bin/env python3
"""Mine a task pack with held-out tests from a repository's history
(code-quality round Q9) — `make mine-pack TARGET=<checkout> PACK=<name> MAX=100`.

Walks the first-parent history of the repository's integration branch (else
main, else HEAD; a local branch, else origin's). A candidate is a commit that
changes at least one file under the profile's `tests.paths` (else the swarm's
default globs). For each candidate, the parent is the base and the commit is
the fix; every file under `tests.paths` the commit added or changed is held
out (conftest, helpers and data too). Validation, in the target's own
environment (run this where its dependencies are installed — a target image,
whose caches each scratch worktree gets, or its own virtualenv, where an
editable install of the target is shadowed by the worktree's copy; a
checkout's node_modules is linked into the worktree):

  - each held-out file is run with the profile's `tests.run` (else
    `pytest -q`) at the base (with the held-out files copied in) and at the fix;
  - a file not named like a test module (`test_*.py`, `*_test.py`,
    `*.test.js`, `*.spec.ts`, …) that fails at the fix is not a test (a
    conftest, helper or data file): held out, not run by the grader;
  - fail-to-pass: fails at the base, passes at the fix; pass-to-pass: passes
    at both; a test module that fails at the fix rejects the candidate;
  - at least one fail-to-pass file, and at least one non-test file changed.

MINE_PACK_Q16=0 mines as Q9 did (every held-out file is a test, the miner's
own environment, local branches only, a rerun keeps earlier instances).

Valid instances go to eval/packs/<PACK>/<id>/ — task.json and held_out/ (the
test files at the fixing commit, which the engine never sees); the rest to
eval/packs/<PACK>/rejected.jsonl with the reason. A pack mined again loses
the instances of the earlier run first. The task text is the linked
Forgejo issue's title and body when the commit names one (`#<n>`) and
FORGEJO_TOKEN is set, else the commit message, cut before any patch text.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)

from agent import checks_profile, sandbox  # noqa: E402
from agent.sandbox import DEFAULT_TEST_PATHS, DEFAULT_TESTS_RUN  # noqa: E402

FRONTEND = (".ts", ".tsx", ".js", ".jsx", ".vue", ".svelte", ".css", ".scss", ".html")
_ISSUE = re.compile(r"(?:^|[\s(])#(\d+)\b")
_PATCH = re.compile(r"^(diff --git |--- a/|Index: |\+\+\+ b/)", re.M)
# Q16 (C13): a file under tests.paths is run only when it is named like a test
# module; a conftest, helper or data file is held out (copied) but not run
_CODE = r"\.(py|[cm]?[jt]sx?|go|rb)"
_TEST_MODULE = re.compile(rf"^(test_.+\.py|.+[._-](test|spec){_CODE}|test-.+{_CODE})$")
TIMEOUT_S = int(os.environ.get("MINE_TEST_TIMEOUT_S", "600"))


def q16_on() -> bool:
    """MINE_PACK_Q16=0 mines as Q9 did: every changed file under tests.paths is
    run as a test (C13), in the miner's own environment (C14, C15), from a
    local branch only (C20), and a pack mined again keeps its earlier
    instances (C19)."""
    return os.environ.get("MINE_PACK_Q16", "1") != "0"


def git(repo: str, *args: str, check: bool = True) -> str:
    return subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True,
                          check=check).stdout  # fmt: skip


def branch_of(repo: str) -> str:
    for name in ("integration", "main"):  # Q16 (C20): a plain clone has origin's only
        for ref in (name, f"origin/{name}") if q16_on() else (name,):
            if git(repo, "rev-parse", "--verify", "--quiet", ref, check=False).strip():
                return ref
    return "HEAD"


def is_test_module(path: str) -> bool:
    return bool(_TEST_MODULE.match(os.path.basename(path)))


def profile_at(repo: str, rev: str):
    text = git(repo, "show", f"{rev}:{checks_profile.PATH}", check=False)
    try:
        return checks_profile.parse(text) if text else None
    except checks_profile.ProfileError:
        return None


def task_text(message: str, issue: dict | None) -> tuple[str, str]:
    if issue:
        return issue.get("title", "").strip(), (issue.get("body") or "").strip()
    m = _PATCH.search(message)
    text = (message[: m.start()] if m else message).strip()
    title, _, body = text.partition("\n")
    return title.strip(), body.strip()


def fetch_issue(number: int) -> dict | None:
    token = os.environ.get("FORGEJO_TOKEN")
    if not token:
        return None
    import requests

    url = os.environ.get("FORGEJO_URL", "http://localhost:3000").rstrip("/")
    owner = os.environ.get("FORGEJO_OWNER", "swarm")
    repo = os.environ.get("FORGEJO_REPO", "sandbox-repo")
    try:
        resp = requests.get(f"{url}/api/v1/repos/{owner}/{repo}/issues/{number}",
                            headers={"Authorization": f"token {token}"}, timeout=30)  # fmt: skip
    except requests.RequestException:
        return None
    return resp.json() if resp.status_code == 200 else None


def size(repo: str, base: str, fix: str, code_files: list[str]) -> dict:
    diff = git(repo, "diff", "--unified=0", base, fix, "--", *code_files) if code_files else ""
    numstat = git(repo, "diff", "--numstat", base, fix, "--", *code_files) if code_files else ""
    lines = sum(int(n) for row in numstat.splitlines() for n in row.split("\t")[:2] if n.isdigit())
    hunks = sum(1 for line in diff.splitlines() if line.startswith("@@"))
    return {"files": len(code_files), "hunks": hunks, "lines": lines}


def checkout_paths(repo: str, tree: str, env: dict) -> list[str]:
    """The worktree's copies of the import paths that lie in the checkout —
    an editable install of the target (Q16 C15) — for the python on PATH.
    Nothing else is added, so a held-out test imports what the grader's run
    of `tests_run` would (pack_eval.grade)."""
    found = [shutil.which(n, path=env.get("PATH")) for n in ("python", "python3")]
    python = next(filter(None, found), None)
    if not python:
        return []
    script = "import json, sys; print(json.dumps(sys.path[1:]))"  # [0]: the cwd of -c
    try:
        proc = subprocess.run([python, "-c", script], cwd=tree, env=env, capture_output=True,
                              text=True, timeout=60)  # fmt: skip
        entries = json.loads(proc.stdout)
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return []
    real = os.path.realpath(repo)
    out = []
    for entry in entries:
        path = os.path.realpath(entry) if entry else ""
        if path == real or path.startswith(real + os.sep):
            out.append(os.path.normpath(os.path.join(tree, os.path.relpath(path, real))))
    return out


def tree_env(repo: str, tree: str, rev: str) -> dict:
    """The environment the held-out tests run in, in the scratch worktree
    `tree` of `rev` (Q16 C14, C15): a target image's caches (SWARM_DEPS_ROOT;
    a lockfile without one is sandbox.DependencyError), else the checkout's
    node_modules linked beside each lockfile; an import path into the
    checkout (an editable install of the target) is shadowed by the
    worktree's copy."""
    env = dict(os.environ)
    if not q16_on():
        return env
    if sandbox.deps_root():
        env = asyncio.run(sandbox.prepare_dependencies(tree, env, rev, sandbox.deps_root()))
    else:
        for path in asyncio.run(sandbox.lockfiles_at(tree, env, rev)):
            if sandbox.lockfile_kind(path) not in ("npm", "pnpm", "yarn"):
                continue
            modules = os.path.join(repo, os.path.dirname(path), "node_modules")
            link = os.path.join(tree, os.path.dirname(path), "node_modules")
            if os.path.isdir(modules) and not os.path.lexists(link):
                os.symlink(modules, link)
    first = checkout_paths(repo, tree, env)
    if first:
        env["PYTHONPATH"] = os.pathsep.join([*first, *filter(None, [env.get("PYTHONPATH")])])
    return env


def run_tests(repo: str, rev: str, run: list[str], files: list[str], held: dict[str, bytes],
              workdir: str) -> dict[str, bool]:  # fmt: skip
    """{file: passed} for each held-out file at `rev`, the held-out copies in place."""
    tree = tempfile.mkdtemp(prefix="mine-", dir=workdir)
    git(repo, "worktree", "add", "--detach", "-f", tree, rev)
    try:
        for path, data in held.items():
            target = os.path.join(tree, path)
            os.makedirs(os.path.dirname(target) or tree, exist_ok=True)
            with open(target, "wb") as f:
                f.write(data)
        env = tree_env(repo, tree, rev)
        out = {}
        for path in files:
            try:
                proc = subprocess.run([*run, path], cwd=tree, capture_output=True, env=env,
                                      timeout=TIMEOUT_S)  # fmt: skip
                out[path] = proc.returncode == 0
            except (subprocess.TimeoutExpired, FileNotFoundError):
                out[path] = False
        return out
    finally:
        git(repo, "worktree", "remove", "--force", tree, check=False)
        shutil.rmtree(tree, ignore_errors=True)


def mine(target: str, out_dir: str, max_instances: int = 100, workdir: str | None = None,
         repository: str | None = None) -> tuple[list[dict], list[dict]]:  # fmt: skip
    target = os.path.abspath(target)
    workdir = workdir or tempfile.mkdtemp(prefix="mine-pack-")
    branch = branch_of(target)
    print(f"mine-pack: walking {branch}", file=sys.stderr)
    commits = git(target, "rev-list", "--first-parent", branch).split()
    valid, rejected = [], []
    os.makedirs(out_dir, exist_ok=True)
    for name in os.listdir(out_dir) if q16_on() else ():  # Q16 (C19): earlier instances go
        if os.path.isfile(os.path.join(out_dir, name, "task.json")):
            shutil.rmtree(os.path.join(out_dir, name))
    for fix in commits:
        if len(valid) >= max_instances:
            break
        parents = git(target, "rev-list", "--parents", "-n", "1", fix).split()[1:]
        if not parents:
            continue  # the root commit has no base
        base = parents[0]
        profile = profile_at(target, base)
        paths = profile.tests_paths if profile and profile.tests_paths else DEFAULT_TEST_PATHS
        run = profile.tests_run if profile and profile.tests_run else DEFAULT_TESTS_RUN
        changed = git(target, "diff", "--name-status", "--no-renames", base, fix).splitlines()
        held_paths, code = [], []
        for line in changed:
            status, _, path = line.partition("\t")
            if checks_profile.matches(path, paths):
                if status != "D":
                    held_paths.append(path)
            else:
                code.append(path)
        if not held_paths:
            continue  # not a candidate: no test file changed
        record = {"commit": fix, "base": base}
        if not code:
            rejected.append({**record, "reason": "no non-test change"})
            continue
        held = {p: subprocess.run(["git", "show", f"{fix}:{p}"], cwd=target, capture_output=True,
                                  check=True).stdout for p in held_paths}  # fmt: skip
        try:
            at_base = run_tests(target, base, run, held_paths, held, workdir)
            at_fix = run_tests(target, fix, run, held_paths, {}, workdir)
        except sandbox.DependencyError as err:  # a lockfile the target image has no cache for
            rejected.append({**record, "reason": str(err)})
            continue
        # Q16 (C13): a file not named like a test module (a conftest, helper or
        # data file — or a test under another name) that fails at the fixing
        # commit is not a test: held out, not run by the grader
        tests = [p for p in held_paths if not q16_on() or is_test_module(p) or at_fix[p]]
        if not tests:
            continue  # not a candidate: no test among the changed files
        failing_at_fix = [p for p in tests if not at_fix[p]]
        if failing_at_fix:
            rejected.append({**record, "reason": "held-out tests fail at the fixing commit: "
                             + ", ".join(failing_at_fix)})  # fmt: skip
            continue
        f2p = [p for p in tests if not at_base[p]]
        p2p = [p for p in tests if at_base[p]]
        if not f2p:
            reason = "held-out tests pass at the base (no fail-to-pass)"
            rejected.append({**record, "reason": reason})
            continue
        message = git(target, "log", "-1", "--format=%B", fix)
        m = _ISSUE.search(message)
        issue = fetch_issue(int(m.group(1))) if m else None
        title, body = task_text(message, issue)
        labels = [lb["name"] for lb in (issue or {}).get("labels", []) if "name" in lb]
        front = sum(1 for p in code if p.endswith(FRONTEND))
        instance = {
            "id": fix[:12],
            "repository": repository or target,
            "base": base,
            "fix": fix,
            "title": title,
            "body": body,
            "labels": labels,
            "role": "frontend" if front * 2 > len(code) else "backend",
            "fail_to_pass": f2p,
            "pass_to_pass": p2p,
            "tests_run": run,
            "reference": size(target, base, fix, code),
        }
        inst_dir = os.path.join(out_dir, instance["id"])
        for path, data in held.items():
            dest = os.path.join(inst_dir, "held_out", path)
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            with open(dest, "wb") as f:
                f.write(data)
        with open(os.path.join(inst_dir, "task.json"), "w") as f:
            json.dump(instance, f, indent=2)
            f.write("\n")
        valid.append(instance)
    with open(os.path.join(out_dir, "rejected.jsonl"), "w") as f:
        for item in rejected:
            f.write(json.dumps(item) + "\n")
    return valid, rejected


def load_pack(pack_dir: str) -> list[dict]:
    """The instances of a pack, each with `dir` (where held_out/ is)."""
    out = []
    for name in sorted(os.listdir(pack_dir)):
        path = os.path.join(pack_dir, name, "task.json")
        if os.path.isfile(path):
            with open(path) as f:
                out.append({**json.load(f), "dir": os.path.dirname(path)})
    return out


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    p.add_argument("target", help="a checkout of the repository (its history is mined)")
    p.add_argument("--pack", required=True, help="pack name: eval/packs/<pack>/")
    p.add_argument("--max", type=int, default=100)
    p.add_argument("--repository", help="what task.json records as the repository")
    p.add_argument("--packs-dir", default=os.path.join(ROOT, "eval", "packs"))
    args = p.parse_args(argv)
    out_dir = os.path.join(args.packs_dir, args.pack)
    valid, rejected = mine(args.target, out_dir, args.max, repository=args.repository)
    print(f"mine-pack: {len(valid)} valid instance(s) in {out_dir}; "
          f"{len(rejected)} rejected (rejected.jsonl)")  # fmt: skip
    return 0


if __name__ == "__main__":
    sys.exit(main())
