"""Finish loop F4: what can be checked of the provisioning without a Forgejo.
The real one is scripts/finish_proofs.sh forgejo-again and forgejo-push."""

import json
import os
import re
import shutil
import subprocess
import sys

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
SEED = os.path.join(ROOT, "deploy", "forgejo", "sandbox-repo")
# A Forgejo that remembers what was posted: argv and standard input are logged
CURL = r"""
import json, os, re, sys
log, state = os.environ["LOG"], os.environ["STATE"]
argv, stdin = sys.argv[1:], sys.stdin.read()
open(log, "a").write(json.dumps({"argv": argv, "stdin": stdin}) + "\n")
have = json.load(open(state))
url = next(a for a in argv if a.startswith("http"))
path, _, query = url.split("/repos/swarm/sandbox-repo", 1)[1].partition("?")
if argv[argv.index("-X") + 1] == "POST":
    body = json.loads(argv[argv.index("-d") + 1])
    have.setdefault(path, []).append(
        body.get("name") or body.get("new_branch_name") or body.get("branch_name"))
    json.dump(have, open(state, "w"))
elif path == "/labels":
    page = int(re.search(r"page=(\d+)", query)[1]) - 1
    print(json.dumps([{"name": n} for n in have.get(path, [])[page * 50 : page * 50 + 50]]))
else:
    kind, name = path.rsplit("/", 1)
    sys.exit(0 if name in have.get(kind, []) else 22)
"""


@pytest.fixture
def setup(tmp_path):
    (tmp_path / "curl.py").write_text(CURL)
    curl = tmp_path / "bin" / "curl"
    curl.parent.mkdir()
    curl.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{tmp_path}/curl.py" "$@"\n')
    curl.chmod(0o755)
    log, state = tmp_path / "log", tmp_path / "state"
    state.write_text("{}")

    def run():
        log.write_text("")
        env = {"PATH": f"{curl.parent}:{os.environ['PATH']}", "LOG": str(log), "STATE": str(state),
               "FORGEJO_TOKEN": "s3cret-t0ken"}  # fmt: skip
        r = subprocess.run([os.path.join(ROOT, "scripts", "forgejo_setup.sh")], env=env,
                           capture_output=True, text=True)  # fmt: skip
        assert r.returncode == 0, r.stderr
        return (
            r.stdout,
            [json.loads(x) for x in log.read_text().splitlines()],
            json.loads(state.read_text()),
        )

    return run


def test_the_admin_token_is_never_on_a_command_line(setup):
    out, calls, _ = setup()
    assert calls and "s3cret" not in out
    for call in calls:
        assert not any("s3cret" in a for a in call["argv"])
        assert call["stdin"] == "Authorization: token s3cret-t0ken\n"


def test_setup_creates_once(setup):
    out, _, first = setup()
    assert out.count("changed: created") == 9
    assert first["/branches"] == ["integration"]
    assert first["/branch_protections"] == ["main", "integration"]
    assert len(first["/labels"]) == 6 and "needs-human" in first["/labels"]
    out, calls, second = setup()
    assert "changed:" not in out and second == first
    assert all(c["argv"][c["argv"].index("-X") + 1] == "GET" for c in calls)


def test_labels_beyond_the_first_page_are_seen(setup, tmp_path):
    names = [f"area:{n}" for n in range(60)]
    (tmp_path / "state").write_text(json.dumps({"/labels": [*names, "swarm-ready"]}))
    out, _, state = setup()
    assert state["/labels"].count("swarm-ready") == 1 and len(state["/labels"]) == 66


def test_a_failure_is_no_longer_swallowed():
    text = open(os.path.join(ROOT, "scripts", "forgejo_setup.sh")).read()
    assert "|| true" not in text


def test_the_provisioning_puts_no_secret_on_a_command_line():
    text = open(os.path.join(ROOT, "scripts", "forgejo_provision.sh")).read()
    code = "\n".join(x for x in text.splitlines() if not x.lstrip().startswith("#"))
    assert not re.search(r"-H \"?(Authorization|X-Vault-Token)", code)
    assert "--password " not in code and "--random-password" in code
    assert "umask 077" in code
    ignored = subprocess.run(["git", "check-ignore", "-q", "deploy/.secrets/x"], cwd=ROOT)
    assert ignored.returncode == 0


def test_the_seed_passes_its_own_checks(tmp_path):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("COV_", "PYTEST_"))}
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    for cmd in (["ruff", "check", "--no-cache", "."],
                ["pytest", "-q", "-p", "no:cacheprovider"]):  # fmt: skip
        r = subprocess.run([sys.executable, "-m", *cmd], cwd=SEED, env=env, capture_output=True,
                           text=True)  # fmt: skip
        assert r.returncode == 0, r.stdout + r.stderr


def test_the_seed_has_the_bug_golden_task_002_describes():
    """Pages of 11 instead of 10, which the seed's tests do not notice."""
    code = "from tracker.pages import paginate; print(len(paginate(list(range(30)), 1)))"
    out = subprocess.run(
        [sys.executable, "-B", "-c", code], cwd=SEED, capture_output=True, text=True
    )
    assert out.stdout.strip() == "11"


def test_a_test_at_the_seeds_root_is_collected(tmp_path):
    """The sealed gate's own check (R15) puts one there; not run, it looks green."""
    copy = tmp_path / "seed"
    shutil.copytree(SEED, copy, ignore=shutil.ignore_patterns("__pycache__"))
    (copy / "test_at_the_root.py").write_text("def test_red():\n    assert False\n")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("COV_", "PYTEST_"))}
    cmd = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"]
    assert subprocess.run(cmd, cwd=copy, env=env, capture_output=True).returncode == 1
