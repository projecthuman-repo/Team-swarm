"""Lane C, C2: the local check of commits that change the dependencies, and the image that
`make sync` makes for them. The gate, git and the image's context are the real ones; the
caches are folders, and the container's shell runs here."""

import asyncio
import hashlib
import os
import shutil
import socket
import subprocess
import tempfile
import threading

import pytest

from agent import ci_checker, ci_sandbox
from tests.test_lane_c_commands import Several
from tests.test_p2_gates import GREEN, judge, sandbox, served  # noqa: F401 - fixtures

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
CHECK = """
[toolchain]
python = "3.12"
[[full]]
run = ["python3", "-c", "import os, sys; sys.exit(os.environ.get('VIRTUAL_ENV', '') != sys.argv[1])", "{venv}"]
"""  # noqa: E501


class Repo:
    """A base and a head, and the caches of an image."""

    def __init__(self, tmp, monkeypatch):
        self.path, self.deps = tmp / "repo", tmp / "deps"
        self.path.mkdir()
        self.deps.mkdir()
        self.git("init", "-q")
        monkeypatch.setenv("SWARM_DEPS_ROOT", str(self.deps))
        monkeypatch.setattr(ci_sandbox, "REPO", str(self.path))

    def git(self, *args):
        return subprocess.run(
            ["git", "-C", str(self.path), "-c", "user.name=a", "-c", "user.email=a@b", *args],
            check=True, capture_output=True, text=True).stdout.strip()  # fmt: skip

    def cache(self, text):
        venv = self.deps / hashlib.sha256(text.encode()).hexdigest() / "venv"
        (venv / "bin").mkdir(parents=True, exist_ok=True)
        return str(venv)

    def commit(self, files):
        for name in self.git("ls-files").splitlines():
            (self.path / name).unlink()
        for name, text in files.items():
            (self.path / name).parent.mkdir(parents=True, exist_ok=True)
            (self.path / name).write_text(text)
        self.git("add", "-A")
        self.git("commit", "-qm", "x")
        return self.git("rev-parse", "HEAD")

    def check(self, before, after, venv, human=True):
        profile = {".swarm/checks.toml": CHECK.replace("{venv}", venv)}
        base, head = self.commit(before | profile), self.commit(after | profile)
        env = {k: v for k, v in os.environ.items() if k != "VIRTUAL_ENV"}
        return asyncio.run(ci_sandbox.gate(base, env, human_head=head if human else ""))


@pytest.fixture
def repo(tmp_path, monkeypatch):
    return Repo(tmp_path, monkeypatch)


@pytest.mark.parametrize("before,after", [
    ({"uv.lock": "1"}, {"uv.lock": "2"}),
    ({"requirements.txt": "1"}, {"uv.lock": "2"}),  # one that is not there any more
    ({"uv.lock": "2"}, {"api/uv.lock": "2"}),
    ({"a.py": ""}, {"a.py": "", "uv.lock": "2"}),  # the first one there is
])  # fmt: skip
def test_the_sources_dependencies_are_what_its_commits_are_checked_with(repo, before, after):
    result = repo.check(before, after, repo.cache("2"))
    assert result["green"], result["output"]


def test_the_swarms_own_changes_are_checked_as_before(repo):
    result = repo.check({"requirements.txt": "1"}, {"uv.lock": "2"}, repo.cache("2"), human=False)
    assert not result["green"] and result["stage"] == "setup"
    # and a human's first lockfile that no image has is no reason to be red
    result = repo.check({"a.py": ""}, {"a.py": "", "uv.lock": "3"}, "")
    assert result["green"], result["output"]
    # one that changed is: there was a cache, and it is not that of the new one
    result = repo.check({"uv.lock": "2"}, {"uv.lock": "3"}, "")
    assert not result["green"] and "no dependency cache for uv.lock" in result["output"]


@pytest.mark.parametrize("before,after,name", [
    ({"uv.lock": "2"}, {"api/uv.lock": "3"}, "api/uv.lock"),
    ({"requirements.txt": "2"}, {"uv.lock": "3"}, "uv.lock"),
])  # fmt: skip
def test_one_in_the_place_of_another_is_not_left_out(repo, before, after, name):
    """Else the checks run without the dependencies, and may be green."""
    repo.cache("2")
    result = repo.check(before, after, "")
    assert not result["green"] and f"no dependency cache for {name}" in result["output"]


@pytest.mark.parametrize("to", ["missing.txt", ".."])
def test_a_link_with_a_lockfiles_name_is_no_lockfile(repo, to, monkeypatch):
    (repo.path / "requirements.txt").symlink_to(to)
    profile = {".swarm/checks.toml": CHECK.replace("{venv}", "")}
    repo.git("add", "-A")
    base = repo.commit(profile)
    (repo.path / "t").mkdir()
    (repo.path / "t/requirements.txt").symlink_to(to)
    repo.git("add", "-A")
    repo.git("commit", "-qm", "a link")
    # lane D's canon is red for such a link, a manifest by its name that nobody can read; this
    # is about the lockfiles alone
    env = {k: v for k, v in os.environ.items() if k != "VIRTUAL_ENV"} | {"SWARM_CANON": "0"}
    monkeypatch.setenv("SWARM_CANON", "0")
    result = asyncio.run(ci_sandbox.gate(base, env, human_head=repo.git("rev-parse", "HEAD")))
    assert result["green"], result["output"]


@pytest.mark.parametrize("human", [True, False])
def test_the_word_goes_from_the_checker_to_the_gate(sandbox, monkeypatch, tmp_path, human):  # noqa: F811
    """Over the socket: the checker's request, and what the sandbox makes of it."""
    asked = []

    async def after(repo, env, base, head, root):
        asked.append((base, head))
        return []

    monkeypatch.setattr("agent.merged_lockfiles.after_the_merge", after)
    monkeypatch.setenv("SWARM_DEPS_ROOT", str(tmp_path))
    base = sandbox.commit(**{"_dot_swarm__checks_dot_toml": GREEN})
    head = sandbox.commit(a_dot_py="x = 1\n")
    work = str(tmp_path / "work")
    subprocess.run(["git", "-C", work, "bundle", "create", "-q", f"{tmp_path}/b", "merge"],
                   check=True)  # fmt: skip
    with tempfile.TemporaryDirectory(dir="/tmp") as short, socket.socket(socket.AF_UNIX) as there:
        monkeypatch.setattr(ci_checker, "SOCKET", f"{short}/s")
        there.bind(f"{short}/s")
        there.listen(1)

        def answer():
            conn, _ = there.accept()
            with conn:
                ci_sandbox.serve(conn)

        thread = threading.Thread(target=answer, daemon=True)
        thread.start()
        bundle = {"base": base, "head": head, "path": f"{tmp_path}/b", "human": human}
        result = ci_checker.in_the_sandbox(bundle, print)
        thread.join(30)
    assert result["green"], result["output"]
    assert asked == ([(base, head)] if human else [])


def test_whose_pull_request_it_is_decides(judge, monkeypatch):  # noqa: F811
    seen = []
    monkeypatch.setattr(ci_checker, "in_the_sandbox", lambda bundle, say: seen.append(bundle) or {
        "green": True, "stage": "", "output": "", "failed": [], "stages": {}})  # fmt: skip
    judge.change("b.py", "b\n")
    for judge.author in ("swarm-bot", "swarm-admin"):
        judge.check()
    assert [b["human"] for b in seen] == [False, True]


def test_a_pull_request_that_was_turned_to_main_meanwhile_is_not_approved(judge):  # noqa: F811
    judge.change("b.py", "b\n")

    def turn():
        judge.base = "main"

    judge.during = turn
    with pytest.raises(ci_checker.NotChecked, match="into main"):
        judge.check()
    assert judge.reviews == []


def test_the_image_stands_on_the_commit_and_on_integration_too(tmp_path):
    """The open pull requests of the swarm are checked in it as well, before the merge."""
    tree = Several(tmp_path)
    for name in ("target_build.sh", "source_lib.sh", "repos_lib.sh"):
        shutil.copy2(f"{ROOT}/scripts/{name}", tree.dir / "scripts")
    work, copy = tree.repo("app"), tmp_path / "forgejo/swarm/app.git"
    git = lambda *args: subprocess.run(  # noqa: E731
        ["git", "-C", str(work), *args], env=tree.env, check=True, capture_output=True, text=True
    ).stdout.strip()
    (work / ".swarm").mkdir(exist_ok=True)
    (work / ".swarm/checks.toml").write_text('[toolchain]\npython = "3.12"\n')
    shas = {}
    for branch in ("integration", "sync/image"):
        (work / "requirements.txt").write_text(f"# {branch}\n")
        git("checkout", "-qB", branch)
        git("add", "-A")
        git("commit", "-qm", branch)
        shas[branch] = git("rev-parse", "HEAD")
    git("clone", "-q", "--bare", ".", str(copy))
    with open(tmp_path / "gitconfig", "a") as f:
        f.write(f'[url "{tmp_path}/forgejo/"]\ninsteadOf = http://localhost:3000/\n')
    tree.setting("FORGEJO_REPO=app # make start\nAGENT_IMAGE=swarm-target-app:dev\n")
    (tree.dir / "deploy/.secrets").mkdir(exist_ok=True)
    for who in ("bot", "admin"):
        (tree.dir / f"deploy/.secrets/swarm-{who}.token").write_text("s3cret-value\n")
    box, out = tmp_path / "container", tmp_path / "built"
    box.mkdir()
    (tree.stub / "docker").write_text(f"""#!/bin/bash
case "$*" in
  run*'sh -c'*) while [ "$1" != -c ]; do shift; done
    cd {ROOT} && PATH="{os.path.dirname(os.sys.executable)}:$PATH" exec sh -c "${{2//\\/tmp/{box}}}" "${{@:3}}" ;;
  build*) for one in "$@"; do [ -d "$one/deploy/target/deps" ] && cp -r "$one" {out}; done ;;
esac
""")  # noqa: E501

    def build(**env):
        return subprocess.run(["bash", "scripts/target_build.sh"], cwd=tree.dir, text=True,
                              env=tree.env | env, capture_output=True)  # fmt: skip

    r = build(TARGET_BRANCH="sync/image", TARGET_COMMIT=shas["sync/image"])
    assert r.returncode == 0, r.stdout + r.stderr
    found = {(d / "requirements.txt").read_text() for d in (out / "deploy/target/deps").iterdir()}
    assert found == {"# integration\n", "# sync/image\n"}
    r = build(TARGET_BRANCH="sync/image", TARGET_COMMIT=shas["integration"])
    assert r.returncode and "sync/image is not at" in r.stderr
    # an integration that no image can be made from: that is what the new commits mend
    git("checkout", "-q", "integration")
    (work / ".swarm/checks.toml").write_text('[toolchain]\npython = "2.0"\n')
    git("commit", "-qam", "broken")
    git("push", "-q", str(copy), "integration")
    shutil.rmtree(out)
    shutil.rmtree(box)
    box.mkdir()
    r = build(TARGET_BRANCH="sync/image", TARGET_COMMIT=shas["sync/image"])
    assert r.returncode == 0, r.stdout + r.stderr
    assert "note: without the dependencies that integration has now: " in r.stdout
    found = {(d / "requirements.txt").read_text() for d in (out / "deploy/target/deps").iterdir()}
    assert found == {"# sync/image\n"}
