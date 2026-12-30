"""Lane G: what the first real run of the escalation lane needed (G2)."""

import asyncio
import logging
import os
import shutil
import subprocess
import time
from types import SimpleNamespace

import pytest

from agent import escalation_claude as esc
from agent.sandbox import extract_patch

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))


@pytest.fixture
def sdk(monkeypatch):
    """The SDK's messages as 0.2.180 gives them: the init, the answer with its cost."""
    seen = {}

    async def query(prompt, options):
        seen["options"] = options
        yield SimpleNamespace(
            subtype="init", data={"model": "m-1", "apiKeySource": "ANTHROPIC_API_KEY"}
        )
        yield SimpleNamespace(is_error=False, result="diff --git a/x b/x", total_cost_usd=0.0125)

    fake = SimpleNamespace(ClaudeAgentOptions=lambda **kw: SimpleNamespace(**kw), query=query)
    monkeypatch.setattr(esc, "ROUTE_API_FALLBACK", True)
    monkeypatch.setattr(esc, "_load_sdk", lambda: fake)
    return seen


def lease(monkeypatch, key):
    monkeypatch.setattr("agent.openbao.lease_secret", lambda name, field="token": key)


def test_the_log_says_what_the_run_cost_and_which_key_paid(sdk, monkeypatch, caplog):
    lease(monkeypatch, "sk-leased\n")
    with caplog.at_level(logging.INFO, logger="escalation-claude"):
        assert asyncio.run(esc.escalate("spec", "diff", "checks")) == "diff --git a/x b/x"
    assert "claude: model m-1, key from ANTHROPIC_API_KEY" in caplog.text
    assert "claude: cost 0.0125 USD" in caplog.text and "sk-leased" not in caplog.text
    assert sdk["options"].env == {"ANTHROPIC_API_KEY": "sk-leased"}
    assert sdk["options"].setting_sources == []  # not this user's settings, not AGENTS.md


@pytest.mark.parametrize("key", ["", "\n", "  "])
def test_a_blank_key_never_falls_back_to_the_machines_login(sdk, monkeypatch, key):
    lease(monkeypatch, key)
    with pytest.raises(esc.EscalationUnavailable, match="blank"):
        asyncio.run(esc.escalate("spec", "diff", "checks"))
    assert not sdk  # nobody was asked


@pytest.mark.parametrize("shell,args,repo", [
    ({}, [], "numbers"), ({"FORGEJO_REPO": "other"}, [], "other"),
    # its made-up task is for the sample repository, which is the default
    ({"ROUTE_API_FALLBACK": "1"}, ["--smoke"], "unset"),
])  # fmt: skip
def test_the_lane_works_on_the_active_repository(tmp_path, shell, args, repo):
    (tmp_path / "scripts").mkdir()
    (tmp_path / "deploy").mkdir()
    for name in ("escalation_lane", "dotenv_value"):
        shutil.copy2(f"{ROOT}/scripts/{name}.sh", tmp_path / "scripts")
    (tmp_path / "deploy/.env").write_text("FORGEJO_REPO=numbers # make start\nFORGEJO_OWNER=\n")
    python = tmp_path / "env/bin/python"
    python.parent.mkdir(parents=True)
    python.write_text(
        '#!/bin/sh\n[ "$1" = -c ] || echo "${FORGEJO_REPO-unset} ${FORGEJO_OWNER-unset}"\n'
    )
    python.chmod(0o755)
    uv = tmp_path / "bin/uv"
    uv.parent.mkdir()
    uv.write_text("#!/bin/sh\n")
    uv.chmod(0o755)
    env = {"PATH": f"{uv.parent}:/usr/bin:/bin", "HOME": str(tmp_path),
           "ESCALATION_ENV": str(tmp_path / "env"), "ESCALATION_GATE": "host"} | shell  # fmt: skip
    r = subprocess.run(["scripts/escalation_lane.sh", *args], cwd=tmp_path, env=env, text=True,
                       capture_output=True)  # fmt: skip
    assert r.stdout == f"{repo} unset\n", r.stderr


@pytest.mark.parametrize("name", ["agent", "codex", "ingest"])
def test_an_images_user_can_read_what_a_private_checkout_gave_it(name):
    text = open(f"{ROOT}/deploy/Containerfile.{name}").read()
    assert text.rindex("COPY ") < text.index("RUN chmod -R a+rX /app") < text.rindex("USER swarm")


def test_the_sample_is_committed_without_the_users_signature_or_hooks(tmp_path):
    text = open(f"{ROOT}/scripts/forgejo_provision.sh").read()
    part = text[text.index('  git -C "$work" init') : text.index("  GIT_CONFIG_COUNT=1")]
    (tmp_path / "work").mkdir()
    (tmp_path / "work/a").write_text("a\n")
    (tmp_path / "hooks").mkdir()
    hook = tmp_path / "hooks/pre-commit"
    hook.write_text("#!/bin/sh\nexit 1\n")
    hook.chmod(0o755)
    config = tmp_path / "gitconfig"
    config.write_text(f"[commit]\ngpgsign = true\n[core]\nhooksPath = {tmp_path}/hooks\n")
    env = {"PATH": os.environ["PATH"], "HOME": str(tmp_path), "GIT_CONFIG_NOSYSTEM": "1",
           "GIT_CONFIG_GLOBAL": str(config)}  # fmt: skip
    code = f'set -e; work="{tmp_path}/work" ADMIN=swarm-admin\n{part}'
    r = subprocess.run(["bash", "-c", code], env=env, text=True, capture_output=True)
    assert r.returncode == 0, r.stderr


# An answer of claude-opus-4-8 on 2026-12-30, word for word (its closing notes left out;
# docs/loop/lane-g/escalation-4.4-answers.log, 2): both counts are one too high, there is no
# `diff --git` line, and git called the patch corrupt.
REPLY = '''I'll produce a surgical diff creating the two new files.

```diff
--- /dev/null
+++ b/slug.py
@@ -0,0 +1,10 @@
+import re
+
+
+def slugify(text):
+    """Lower-case text; runs of non-alphanumerics become one '-'.
+
+    No leading or trailing '-'.
+    """
+    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
--- /dev/null
+++ b/tests/test_slug.py
@@ -0,0 +1,6 @@
+from slug import slugify
+
+
+def test_hello_world():
+    assert slugify("Hello, World!") == "hello-world"
```
'''
CHANGE = """--- a/a.txt
+++ b/a.txt
@@ -1,{old} +1,{new} @@ def f():
 one
-two
--- 2
+2
+++ 3

 four
@@ -9 +9 @@
-nine
+9
"""


def fenced(diff):
    return f"Here it is.\n\n```diff\n{diff}```\nDone.\n"


@pytest.fixture
def repo(tmp_path):
    def git(*args, **kw):
        return subprocess.run(["git", *args], cwd=tmp_path, text=True, capture_output=True, **kw)

    git("init", "-q")
    (tmp_path / "a.txt").write_text("one\ntwo\n-- 2\n\nfour\nfive\nsix\nseven\nnine\n")
    git("add", "-A")
    git.at = tmp_path
    return git


def test_a_patch_with_miscounted_hunks_is_applied_whole(repo):
    patch = extract_patch(REPLY)
    assert "@@ -0,0 +1,9 @@" in patch and "@@ -0,0 +1,5 @@" in patch
    r = repo("apply", "--index", "-", input=patch)
    assert r.returncode == 0, r.stderr
    assert (repo.at / "slug.py").read_text().endswith('.strip("-")\n')
    assert (repo.at / "tests/test_slug.py").read_text().endswith('== "hello-world"\n')


@pytest.mark.parametrize("old,new", [(5, 5), (4, 4), (6, 7), (2, 9)])
def test_a_change_keeps_every_line_whatever_was_counted(repo, old, new):
    patch = extract_patch(fenced(CHANGE.format(old=old, new=new)))
    assert patch == CHANGE.format(old=5, new=5)  # and a right count is left alone
    r = repo("apply", "--index", "-", input=patch)
    assert r.returncode == 0, r.stderr
    assert (repo.at / "a.txt").read_text() == "one\n2\n++ 3\n\nfour\nfive\nsix\nseven\n9\n"


def test_an_empty_line_that_was_counted_stays_the_hunks(repo):
    """Without it the hunk has no line after its change, and git looks for it at the
    end of the file only."""
    change = "--- a/a.txt\n+++ b/a.txt\n@@ -2,3 +2,3 @@\n two\n--- 2\n+-- 3\n\n"
    other = "--- /dev/null\n+++ b/b.txt\n@@ -0,0 +1 @@\n+b\n"
    patch = extract_patch(fenced(change + other))
    assert patch == change + other
    r = repo("apply", "--index", "-", input=patch)
    assert r.returncode == 0, r.stderr
    assert (repo.at / "a.txt").read_text() == "one\ntwo\n-- 3\n\nfour\nfive\nsix\nseven\nnine\n"


NEW = "--- /dev/null\n+++ b/n.md\n@@ -0,0 +1,{} @@\n"


@pytest.mark.parametrize("reply", [
    NEW.format(3) + "+a\n+b\n+c\n-- \n2.43.0\n",  # `git format-patch` signs its patches
    fenced(NEW.format(3) + "+a\n+b\n+c\n-- \n2.43.0\n"),
    NEW.format(3) + "+a\n+b\n+c\n\n- `n.md` is new\n",  # no fence: what follows is not the diff's
    fenced(NEW.format(5) + "+a\n+```sh\n+b\n+```\n+c\n"),
    fenced(NEW.format(9) + "+a\n+```sh\n+b\n+```\n+c\n"),
])  # fmt: skip
def test_what_is_not_the_diffs_changes_nothing(repo, reply):
    r = repo("apply", "--index", "-", input=extract_patch(reply))
    assert r.returncode == 0, r.stderr
    assert (repo.at / "n.md").read_text() in ("a\nb\nc\n", "a\n```sh\nb\n```\nc\n")


@pytest.mark.parametrize("reply", [
    "```diff\n" + NEW.format(50) + "+a\n+b\n",  # cut short
    NEW.format(50) + "+a\n+b\n",
    fenced(NEW.format(4) + "+a\n+b\nc\n+d\n"),  # a line without its sign
    fenced("--- a/a.txt\n+++ b/a.txt\n@@ -1,6 +1,6 @@\n-one\n+1\n two\n -- 2\n\nfour\n-five\n+5\n"),
    fenced(f"--- a/a.txt\n+++ b/a.txt\n@@ -{'9' * 5000} +1 @@\n-one\n+1\n"),
])  # fmt: skip
def test_a_patch_with_a_part_missing_is_still_refused(repo, reply):
    assert repo("apply", "--index", "-", input=extract_patch(reply)).returncode
    assert repo("status", "--porcelain").stdout == "A  a.txt\n"  # as before, nothing else


EDIT = "--- a/a.txt\n+++ b/a.txt\n@@ -1,{} +1,{} @@\n-one\n+1\n two\n"
BOTH = "{}\n" + fenced(NEW.format(1) + "+a\n")


@pytest.mark.parametrize("first", [
    f"````diff\n{EDIT.format(2, 2)}````",  # how a diff of a document is quoted
    f"1. Here:\n\n   ```diff\n{EDIT.format(2, 2)}   ```",
    f"1. Here: ```diff\n{EDIT.format(2, 2)}```",
])  # fmt: skip
def test_no_file_of_an_unusual_answer_is_left_out(repo, first):
    r = repo("apply", "--index", "-", input=extract_patch(BOTH.format(first)))
    assert r.returncode == 0, r.stderr
    assert (repo.at / "a.txt").read_text().startswith("1\ntwo\n")
    assert (repo.at / "n.md").read_text() == "a\n"


@pytest.mark.parametrize("reply", [
    # a fence of the document that lost its sign; the second file cut short
    fenced(NEW.format(6) + "+# N\n+\n```sh\n+make\n```\n+end\n"),
    fenced(EDIT.format(5, 5)) + "```diff\n" + NEW.format(9) + "+a\n",
])  # fmt: skip
def test_half_an_answer_is_still_refused(repo, reply):
    assert repo("apply", "--index", "-", input=extract_patch(reply)).returncode
    assert repo("status", "--porcelain").stdout == "A  a.txt\n"


def test_a_long_answer_takes_no_time():
    start = time.monotonic()
    extract_patch(fenced(NEW.format(1) + "+a\n" + "\n" * 50_000 + "x\n"))
    extract_patch(fenced(NEW.format(1) + "+a\n" + "\n" * 50_000))
    assert time.monotonic() - start < 2  # it runs on the lane's event loop
