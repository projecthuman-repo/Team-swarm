# ruff: noqa: F401 - fixtures are imported by the tests that request them
"""Code-quality round Q0: what every scripted-engine test shares.

`scripted` — the sandbox wired to a bare "remote" (one base commit on
`integration`) and to the scripted engine (tests/fake_engine.py) as
AGENT_ENGINE_CMD; `scripted.play([...])` sets the script, `scripted.prompts()`
reads what the engine was told, `scripted.branches()` / `.show()` read the
remote. `forge` — a fake Forgejo API over HTTP (labels, issues, pull
requests, branch protection), extended by the later tasks of the round.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import types
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from agent import sandbox

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
FAKE_ENGINE = os.path.join(ROOT, "tests", "fake_engine.py")
GIT_IDENTITY = {
    "GIT_AUTHOR_NAME": "t",
    "GIT_AUTHOR_EMAIL": "t@example.invalid",
    "GIT_COMMITTER_NAME": "t",
    "GIT_COMMITTER_EMAIL": "t@example.invalid",
}
GIT_ENV = {**os.environ, **GIT_IDENTITY}

BASE_FILES = {
    "app.py": "def add(a, b):\n    return a + b\n",
    "tests/test_app.py": "from app import add\n\n\ndef test_add():\n    assert add(1, 2) == 3\n",
    "pyproject.toml": '[tool.pytest.ini_options]\npythonpath = ["."]\n',
}


def git(cwd, *args, check=True) -> str:
    return subprocess.run(["git", *args], cwd=cwd, env=GIT_ENV, capture_output=True,
                          text=True, check=check).stdout  # fmt: skip


def make_remote(root, files=None, branch="integration", history=()):
    """A bare repository with one commit of `files` on `branch` (then one
    commit per entry of `history`, each a {path: content} dict)."""
    seed = root / "seed"
    seed.mkdir(parents=True)
    git(seed, "init", "-q", "-b", branch)
    for path, content in (BASE_FILES if files is None else files).items():
        target = seed / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content)
    git(seed, "add", "-A")
    git(seed, "commit", "-qm", "base")
    for i, change in enumerate(history):
        for path, content in change.items():
            target = seed / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content)
        git(seed, "add", "-A")
        git(seed, "commit", "-qm", f"change {i + 1}")
    bare = root / "remote.git"
    git(root, "clone", "-q", "--bare", str(seed), str(bare))
    return bare


@pytest.fixture
def scripted(tmp_path, monkeypatch):
    bare = make_remote(tmp_path / "forge")
    work = tmp_path / "work"
    script = tmp_path / "engine-script.json"
    script.write_text("[]")
    monkeypatch.setattr(sandbox, "_remote", lambda secret: f"file://{bare}")
    monkeypatch.setattr(sandbox, "SANDBOX_WORKDIR", str(work))
    monkeypatch.setattr(sandbox, "ENGINE", "custom")
    monkeypatch.setattr(sandbox, "ENGINE_CMD", f"{sys.executable} {FAKE_ENGINE} {{message}}")
    monkeypatch.setenv("FAKE_ENGINE_SCRIPT", str(script))
    for key, value in GIT_IDENTITY.items():
        monkeypatch.setenv(key, value)
    # the gate's tools (ruff, pytest) are the ones next to this interpreter
    monkeypatch.setenv("PATH", os.path.dirname(sys.executable) + os.pathsep + os.environ["PATH"])

    def play(entries):
        script.write_text(json.dumps(entries))
        for leftover in (str(script) + ".state", str(script) + ".log"):
            if os.path.exists(leftover):
                os.remove(leftover)

    def prompts():
        try:
            with open(str(script) + ".log") as f:
                return [json.loads(line)["argv"][-1] for line in f]
        except FileNotFoundError:
            return []

    def branches():
        out = git(bare, "branch", "--list", "--format=%(refname:short)")
        return set(out.split())

    def show(ref, path):
        return git(bare, "show", f"{ref}:{path}", check=False)

    def log(ref):
        return git(bare, "log", "--format=%s", ref, check=False).splitlines()

    def rev(ref):
        return git(bare, "rev-parse", ref, check=False).strip()

    return types.SimpleNamespace(path=bare, work=work, script=script, play=play,
                                 prompts=prompts, branches=branches, show=show, log=log,
                                 rev=rev, tmp=tmp_path)  # fmt: skip


class FakeForgejo:
    """Forgejo 11's API, as much of it as the swarm calls, over HTTP:

    GET/POST /api/v1/repos/{o}/{r}/labels           (labels by id only)
    POST     /api/v1/repos/{o}/{r}/issues
    GET/POST /api/v1/repos/{o}/{r}/pulls            (list: ?state=&page=&limit=)
    POST     /api/v1/repos/{o}/{r}/pulls/{n}/merge  (merge_when_checks_succeed)
    GET      /api/v1/repos/{o}/{r}/branch_protections/{name}
    """

    def __init__(self, owner="swarm", repo="sandbox-repo"):
        self.prefix = f"/api/v1/repos/{owner}/{repo}"
        self.labels = [{"id": 1, "name": "swarm-ready"}, {"id": 7, "name": "needs-human"}]
        self.issues, self.pulls, self.merges, self.tokens = [], [], [], []
        self.protections: dict[str, dict] = {}
        self.down = False  # every call 503
        self.fail_next = 0  # the next N calls 500
        forge = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _reply(self, code, body):
                data = json.dumps(body).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def _refused(self) -> bool:
                forge.tokens.append(self.headers.get("Authorization"))
                if forge.down:
                    self._reply(503, {"message": "down"})
                    return True
                if forge.fail_next:
                    forge.fail_next -= 1
                    self._reply(500, {"message": "internal error"})
                    return True
                return False

            def do_GET(self):
                if self._refused():
                    return
                path, _, query = self.path.partition("?")
                params = dict(p.split("=", 1) for p in query.split("&") if "=" in p)
                if path == forge.prefix + "/labels":
                    page, limit = int(params.get("page", 1)), int(params.get("limit", 50))
                    self._reply(200, forge.labels[(page - 1) * limit : page * limit])
                elif path == forge.prefix + "/pulls":
                    state = params.get("state", "open")
                    found = [p for p in forge.pulls if state == "all" or p["state"] == state]
                    page, limit = int(params.get("page", 1)), int(params.get("limit", 50))
                    self._reply(200, found[(page - 1) * limit : page * limit])
                elif path.startswith(forge.prefix + "/pulls/") and path.count("/") >= 8:
                    # GET /pulls/{base}/{head}: the newest pull request for that pair
                    rest = path[len(forge.prefix + "/pulls/") :]
                    base, _, head = rest.partition("/")
                    found = [p for p in forge.pulls
                             if p["base"]["ref"] == base and p["head"]["ref"] == head]  # fmt: skip
                    if found:
                        self._reply(200, found[-1])
                    else:
                        self._reply(404, {"message": "not found"})
                elif path.startswith(forge.prefix + "/issues/") and path.endswith("/comments"):
                    number = int(path.rsplit("/", 2)[1])  # Q15: an issue's comments, oldest first
                    found = [i for i in forge.issues if i["number"] == number]
                    if found:
                        self._reply(200, found[0].get("comments", []))
                    else:
                        self._reply(404, {"message": "not found"})
                elif path.startswith(forge.prefix + "/issues/"):
                    number = int(path.rsplit("/", 1)[1])
                    found = [i for i in forge.issues if i["number"] == number]
                    if found:
                        self._reply(200, found[0])
                    else:
                        self._reply(404, {"message": "not found"})
                elif path.startswith(forge.prefix + "/branch_protections/"):
                    name = path.rsplit("/", 1)[1]
                    if name in forge.protections:
                        self._reply(200, {"rule_name": name, **forge.protections[name]})
                    else:
                        self._reply(404, {"message": "not found"})
                else:
                    self._reply(404, {})

            def do_POST(self):
                if self._refused():
                    return
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])) or b"{}")
                if self.path == forge.prefix + "/labels":
                    label = {"id": 100 + len(forge.labels), **body}
                    forge.labels.append(label)
                    self._reply(201, label)
                elif self.path == forge.prefix + "/issues":
                    if not all(isinstance(x, int) for x in body.get("labels", [])):
                        self._reply(422, {"message": "labels: must be a list of label ids"})
                        return
                    number = len(forge.issues) + len(forge.pulls) + 1
                    forge.issues.append({"number": number, **body})
                    self._reply(201, {"number": number})
                elif self.path == forge.prefix + "/pulls":
                    head, base = body.get("head"), body.get("base")
                    if any(p["head"]["ref"] == head and p["state"] == "open" for p in forge.pulls):
                        self._reply(409, {"message": "pull request already exists"})
                        return
                    number = len(forge.issues) + len(forge.pulls) + 1
                    url = f"http://forge/swarm/sandbox-repo/pulls/{number}"
                    pull = {"number": number, "state": "open", "title": body.get("title"),
                            "body": body.get("body", ""), "head": {"ref": head},
                            "base": {"ref": base}, "html_url": url}  # fmt: skip
                    forge.pulls.append(pull)
                    self._reply(201, pull)
                elif self.path.startswith(forge.prefix + "/pulls/") and self.path.endswith(
                    "/merge"
                ):
                    number = int(self.path.split("/")[-2])
                    forge.merges.append({"number": number, **body})
                    self._reply(200, {})
                else:
                    self._reply(404, {})

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()


@pytest.fixture
def forge(monkeypatch):
    fake = FakeForgejo()
    monkeypatch.setenv("FORGEJO_URL", fake.url)
    monkeypatch.setenv("FORGEJO_OWNER", "swarm")
    monkeypatch.setenv("FORGEJO_REPO", "sandbox-repo")
    yield fake
    fake.server.shutdown()
