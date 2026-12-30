# ruff: noqa: F811 - fixtures are imported, then requested by name
"""D-113: the leased bot token is in no command line and in no .git/config.

Real git against a real HTTP remote that answers nobody without the token
(`git http-backend`). A `git` first on PATH notes the arguments of every git
process, its children's too (git's own trace2 log), what the clone holds
after each command, and which commands were given the token at all."""

import base64
import glob
import json
import os
import re
import shutil
import stat
import subprocess
import threading
import types
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from agent import candidates, sandbox
from agent.openbao import git_auth
from tests.swarm_fixtures import ROOT, git, scripted  # noqa: F401
from tests.test_elevation import learn
from tests.test_q0_scripted_engine import SLUGIFY, Budget
from tests.test_r11_flow import GOOD_PATCH
from tests.test_r20_claim_lost import new_task

TOKEN = "l3ased-b0t-t0ken"
GIT = shutil.which("git")


def forms():
    """The token as it is, and what stands in the base64 of anything that holds it."""
    cores = [TOKEN]
    for before in range(3):
        coded = base64.b64encode(b"x" * before + TOKEN.encode()).decode().rstrip("=")
        cores.append(coded[(before * 4 + 2) // 3 :][:-1])
    return cores


def holds_the_token(text):
    return any(form in text for form in forms())


SHIM = """#!/bin/sh
export GIT_TRACE2_EVENT=NOTES/trace GIT_TRACE2_REDACT=0
given=no; [ -z "$(env | grep -F -f NOTES/forms)" ] || given=yes
echo "$given $*" >> NOTES/calls
REAL "$@"; code=$?
at=.; for a in "$@"; do last=$a; done
case " $* " in *" clone "*) at=$last ;; esac
if [ -d "$at/.git" ]; then
  (cd "$at" && pwd) >> NOTES/looked
  grep -rlF -f NOTES/forms "$at/.git" >> NOTES/kept
fi
exit $code
"""


def backend(root):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def answer(self):
            said = self.headers.get("Authorization", "")
            if said.startswith("Basic "):  # what an address with a token in it becomes
                said = base64.b64decode(said[6:]).decode()
            if TOKEN not in said:
                self.send_response(401)
                self.send_header("WWW-Authenticate", 'Basic realm="Forgejo"')
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            path, _, query = self.path.partition("?")
            body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            if self.headers.get("Transfer-Encoding") == "chunked":
                while size := int(self.rfile.readline(), 16):
                    body += self.rfile.read(size)
                    self.rfile.readline()
            env = {
                "PATH": os.environ["PATH"], "GIT_PROJECT_ROOT": str(root), "PATH_INFO": path,
                "GIT_HTTP_EXPORT_ALL": "1", "REMOTE_USER": "swarm-bot", "QUERY_STRING": query,
                "REQUEST_METHOD": self.command, "CONTENT_LENGTH": str(len(body)),
                "CONTENT_TYPE": self.headers.get("Content-Type", ""),
                "HTTP_CONTENT_ENCODING": self.headers.get("Content-Encoding", ""),
                "GIT_PROTOCOL": self.headers.get("Git-Protocol", ""),
            }  # fmt: skip
            out = subprocess.run([GIT, "http-backend"], env=env, input=body, capture_output=True)
            head, _, data = out.stdout.partition(b"\r\n\r\n")
            fields = dict(x.split(": ", 1) for x in head.decode().split("\r\n") if x)
            self.send_response(int(fields.pop("Status", "200").split()[0]))
            for name, value in fields.items():
                self.send_header(name, value)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        do_GET = do_POST = answer

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


@pytest.fixture
def forgejo(scripted, tmp_path, monkeypatch):
    """The scripted sandbox, its remote behind HTTP and a token; `git` takes notes."""
    served = tmp_path / "served" / sandbox.FORGEJO_OWNER / f"{sandbox.FORGEJO_REPO}.git"
    served.parent.mkdir(parents=True)
    scripted.path.rename(served)
    scripted.path.symlink_to(served)
    server = backend(tmp_path / "served")
    notes = tmp_path / "notes"
    notes.mkdir()
    (notes / "forms").write_text("\n".join(forms()) + "\n")
    shim = tmp_path / "bin" / "git"
    shim.parent.mkdir()
    shim.write_text(SHIM.replace("NOTES", str(notes)).replace("REAL", GIT))
    shim.chmod(shim.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setenv("PATH", f"{shim.parent}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("no_proxy", "127.0.0.1")
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    monkeypatch.setenv("GIT_TERMINAL_PROMPT", "0")
    monkeypatch.setattr(sandbox, "_lane_git", lambda: str(shim))
    monkeypatch.setattr(sandbox, "FORGEJO_URL", f"http://127.0.0.1:{server.server_port}")
    monkeypatch.setattr(sandbox, "_remote", REMOTE)

    def lines(name):
        path = notes / name
        return path.read_text().splitlines() if path.exists() else []

    def traced():
        events = [json.loads(x) for x in lines("trace")]
        return [e["argv"] for e in events if e["event"] in ("start", "child_start", "exec")]

    yield types.SimpleNamespace(bare=scripted, url=sandbox.FORGEJO_URL, lines=lines, traced=traced)
    server.shutdown()
    server.server_close()


REMOTE = sandbox._remote  # the real one, before `scripted` replaces it


def the_token_was_only_in_the_environment(forgejo, clones, pushes=1):
    calls = forgejo.lines("calls")
    assert not [c for c in calls if holds_the_token(c)]
    traced = forgejo.traced()
    assert any("remote-http" in " ".join(argv) for argv in traced)  # git's children are in it
    assert not [argv for argv in traced if holds_the_token(" ".join(argv))]
    given = [re.search(r"\b(clone|push)\b", c) for c in calls if c.startswith("yes ")]
    assert None not in given  # no other git command is handed the token
    named = [m.group(1) for m in given]
    assert (named.count("clone"), named.count("push")) == (clones, pushes)
    assert len(forgejo.lines("looked")) > clones  # after the clone and the commands after it
    assert forgejo.lines("kept") == []  # not .git/config, no log, nothing under .git


async def test_the_worker(forgejo):
    forgejo.bare.play([{"write": SLUGIFY}])
    task = new_task()
    result = await sandbox.run_sandboxed_aider(task, TOKEN, budget=Budget())
    assert "slug.py" in git(forgejo.bare.path, "ls-tree", "--name-only", result.branch)
    the_token_was_only_in_the_environment(forgejo, clones=1)


async def test_the_winner_of_several_candidates(forgejo):
    forgejo.bare.play([{"write": SLUGIFY}, {"write": SLUGIFY}])
    result = await candidates.run(new_task(), TOKEN, budget=Budget(), hard=True, n=2)
    assert result.branch in forgejo.bare.branches()
    the_token_was_only_in_the_environment(forgejo, clones=2)


async def test_the_escalation_lane(forgejo, monkeypatch):
    monkeypatch.setenv("ESCALATION_GATE", "host")
    task = new_task()
    result = await sandbox.run_escalated_patch(task, TOKEN, sandbox.extract_patch(GOOD_PATCH))
    assert result.branch in forgejo.bare.branches()
    the_token_was_only_in_the_environment(forgejo, clones=2)  # the gate's, and the push's


async def test_no_finished_clone_holds_the_token(forgejo, monkeypatch):
    forgejo.bare.play([{"write": SLUGIFY}])
    await sandbox.run_sandboxed_aider(new_task(), TOKEN, budget=Budget())
    monkeypatch.setenv("ESCALATION_GATE", "host")
    await sandbox.run_escalated_patch(new_task(), TOKEN, sandbox.extract_patch(GOOD_PATCH))
    clones = {x.rsplit("/", 1)[-1] for x in forgejo.lines("looked")}
    assert {"repo", "gate", "push"} <= clones  # the worker's, and the lane's two
    assert forgejo.lines("kept") == []  # not .git/config, nothing under .git


def test_the_morning_learn_pull_request(forgejo, monkeypatch):
    asked = []
    monkeypatch.setattr(learn, "FORGEJO", forgejo.url)
    monkeypatch.setattr(learn, "OWNER", sandbox.FORGEJO_OWNER)
    monkeypatch.setattr(learn, "REPO", sandbox.FORGEJO_REPO)
    answer = types.SimpleNamespace(raise_for_status=lambda: None)
    monkeypatch.setattr(learn.requests, "post", lambda *a, **k: asked.append(k) or answer)
    branch = learn.open_learn_pr("- a correction", TOKEN)
    assert branch in forgejo.bare.branches() and asked[0]["json"]["head"] == branch
    the_token_was_only_in_the_environment(forgejo, clones=1)


async def test_a_refused_token_leaves_the_users_own_logins_alone(forgejo, tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    (home / ".gitconfig").write_text(
        f'[credential]\n\thelper = "!f() {{ echo $1 >> {tmp_path}/asked; }}; f"\n'
    )
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.delenv("GIT_CONFIG_GLOBAL", raising=False)
    monkeypatch.setenv("GIT_ASKPASS", f"{tmp_path}/no-such-program")
    monkeypatch.delenv("GIT_TERMINAL_PROMPT")
    with pytest.raises(sandbox.PoisonError, match="git exited 128") as failed:
        await sandbox.run_sandboxed_aider(new_task(), "expired", budget=Budget())
    assert "expired" not in str(failed.value) and "no-such-program" not in str(failed.value)
    assert not (tmp_path / "asked").exists()


def test_what_git_is_given():
    env = {"A": "b", "GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "x.y", "GIT_CONFIG_VALUE_0": "z"}
    out = git_auth(env, "http://me@forgejo:3000/swarm/app.git", "t")
    assert out == {
        **env, "GIT_CONFIG_COUNT": "3",
        "GIT_CONFIG_KEY_1": "http.http://forgejo:3000/.extraHeader",
        "GIT_CONFIG_VALUE_1": "Authorization: token t",
        "GIT_CONFIG_KEY_2": "credential.helper", "GIT_CONFIG_VALUE_2": "",
        "GIT_ASKPASS": "", "GIT_TERMINAL_PROMPT": "0",
    }  # fmt: skip
    assert "GIT_CONFIG_KEY_1" not in env  # the caller's own stays as it was
    assert git_auth(env, "http://forgejo:3000/a/b.git", "") is env  # nothing to give
    assert git_auth(env, "file:///a/b.git", "t") is env  # nobody there to give it to


def test_the_token_is_found_in_whatever_base64_holds_it():
    for user in ("", "b", "ab", "swarm-bot"):
        assert holds_the_token(base64.b64encode(f"{user}:{TOKEN}".encode()).decode())
    assert not holds_the_token(base64.b64encode(b"swarm-bot:another-token").decode())


async def test_a_failed_poll_of_telegram_does_not_log_the_token(monkeypatch, caplog):
    from agent import openbao
    from ingest import chat_ingress

    class Stop(Exception):
        pass

    def refused(url, **kw):
        raise chat_ingress.requests.ConnectionError(f"Max retries exceeded with url: {url}")

    async def stop(seconds):
        raise Stop

    monkeypatch.setattr(openbao, "lease_secret", lambda name: TOKEN)
    monkeypatch.setattr(chat_ingress, "_get", refused)
    monkeypatch.setattr(chat_ingress.asyncio, "sleep", stop)
    with pytest.raises(Stop):
        await chat_ingress.telegram_loop(None)
    assert "/bot***/getUpdates" in caplog.text and TOKEN not in caplog.text


def test_no_script_gives_curl_a_token_as_an_argument():
    for path in glob.glob(os.path.join(ROOT, "scripts", "*.sh")):
        code = [x for x in open(path).read().splitlines() if not x.lstrip().startswith("#")]
        if path.endswith("/images.sh"):  # a registry's token for anybody, no secret
            code = [x for x in code if "Bearer $token" not in x]
        named = r"""-H ["'](Authorization|X-Vault-Token)|://[^/ ]*\$[^/ ]*(token|TOKEN)[^/ ]*@"""
        assert not [x for x in code if re.search(named, x)], path
