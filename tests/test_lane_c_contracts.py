"""Lane C, C6: what every piece of these three kinds has to keep, whoever wrote it
(docs/EXTENDING.md). Each class takes the entry of every registered piece of its kind;
`make conformance` runs them for the pieces it was asked for (scripts/conformance.py).

task-source     ingest/<file>.py, `python -m ingest.<file> once`: one pass, then the end
result-place    scripts/<file>.sh with REPO=<name>: the merged work goes to its home
swarm-service   deploy/<file>.yaml#<service>: a container beside the swarm's own
"""

import ast
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
import yaml

from scripts import conformance
from tests import git_host
from tests.conftest import DATABASE_URL
from tests.test_lane_c_publish import Homed

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
CANARY = "canary-3f9a1c77d2"


def entries(kind):
    folder = os.environ.get("SWARM_EXTENSIONS") or conformance.EXTENSIONS
    only = os.environ.get("CONFORMANCE_NAME") or None
    found, _ = conformance.pieces(folder)
    return [
        pytest.param(p, id=p.name)
        for p in found
        if p.kind == kind and only in (None, p.name) and not p.wrong
    ]


def file_of(piece):
    return os.path.join(ROOT, conformance.place(piece.entry)[0])


# --- a source of tasks ----------------------------------------------------------------------


class Answers:
    """A server that says one thing to everybody, and what it was asked."""

    def __init__(self):
        self.asked, self.status, self.body, me = [], 200, b"{}", self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802
                me.asked.append((self.command, self.path, dict(self.headers)))
                self.rfile.read(int(self.headers.get("Content-Length") or 0))
                # some servers show in an error what they were sent
                body = me.body + json.dumps(dict(self.headers)).encode() * (me.status >= 400)
                self.send_response(me.status, f"no {self.headers.get('Authorization', '')}")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            do_POST = do_PATCH = do_PUT = do_GET  # noqa: N815

            def log_message(self, *a):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()


@pytest.fixture
async def database():
    """One of its own, empty, with the swarm's tables: never the running swarm's."""
    asyncpg = pytest.importorskip("asyncpg")
    try:
        admin = await asyncpg.connect(DATABASE_URL, timeout=3)
    except (OSError, asyncpg.PostgresError, TimeoutError) as err:
        if os.environ.get("REQUIRE_POSTGRES") == "1":
            pytest.fail(f"needs a Postgres at DATABASE_URL: {err}")
        pytest.skip(f"needs a Postgres at DATABASE_URL: {err}")
    name = f"conformance_{uuid.uuid4().hex[:12]}"
    await admin.execute(f"CREATE DATABASE {name}")
    try:
        conn = await asyncpg.connect(DATABASE_URL, database=name, timeout=3)
        with open(os.path.join(ROOT, "db", "schema.sql")) as f:
            await conn.execute("CREATE EXTENSION IF NOT EXISTS vector;" + f.read())
        yield conn, f"{DATABASE_URL.rpartition('/')[0]}/{name}"
        await conn.close()
    finally:
        await admin.execute(f"DROP DATABASE {name} WITH (FORCE)")
        await admin.close()


@pytest.mark.parametrize("piece", entries("task-source"))
class TestTaskSource:
    def once(self, piece, vault, home, **more):
        word = piece.name.upper().replace("-", "_")
        env = {k: v for k, v in os.environ.items()
               if not re.search(r"TOKEN|KEY|SECRET|PROXY|^AGENT_|_proxy$", k)}  # fmt: skip
        env |= {
            "PYTHONPATH": ROOT, "OPENBAO_ADDR": vault.url, "OPENBAO_TOKEN": "x",
            "OPENBAO_INJECTED_DIR": "/nonexistent", "FORGEJO_URL": "http://127.0.0.1:9",
            "DATABASE_URL": "postgres://nobody@127.0.0.1:9/none",
            "SWARM_REPOS": "swarm/app", f"{word}_HOMES": "swarm/app=team/app",
            f"{word}_API_URL": f"{home.url}/api", **more,
        }  # fmt: skip
        r = subprocess.run([sys.executable, file_of(piece), "once"], cwd=ROOT, env=env, text=True,
                           capture_output=True, timeout=60)  # fmt: skip
        assert CANARY not in r.stdout + r.stderr, "it prints its token"
        return r.returncode, r.stdout + r.stderr

    def test_it_refuses_an_agents_container(self, piece):
        vault, home = Answers(), Answers()
        code, said = self.once(piece, vault, home, AGENT_ROLE="backend")
        assert code != 0 and said.strip(), "it runs where an agent does, or ends without a word"
        assert not vault.asked and not home.asked, "it had asked already"

    def test_without_its_token_it_asks_nobody_and_says_so(self, piece):
        vault, home = Answers(), Answers()
        vault.status = 404
        code, said = self.once(piece, vault, home)
        where = f"secret/data/swarm/{piece.name}"
        assert vault.asked and where in vault.asked[0][1], f"it does not lease {where}"
        assert where in said, f"it does not say that {where} is missing"
        assert not home.asked, "it asked without a token"

    def test_a_vault_that_does_not_answer_is_an_error(self, piece):
        vault, home = Answers(), Answers()
        vault.status = 503
        code, said = self.once(piece, vault, home)
        assert code != 0 and said.strip(), "it ends well without its token"
        assert not home.asked

    async def test_a_home_that_refuses_is_an_error_that_shows_no_token(self, piece, database):
        vault, home, (conn, address) = Answers(), Answers(), database
        vault.body = json.dumps({"data": {"data": {"token": CANARY}}}).encode()
        home.status = 401
        code, said = self.once(piece, vault, home, DATABASE_URL=address)
        assert home.asked, f"it did not ask its home, or does not read *_API_URL: {said[-300:]}"
        assert CANARY in str(home.asked[0][2]), "it asked without its token"
        assert CANARY not in home.asked[0][1], "the token is in the address"
        assert code != 0 and said.strip(), "it ends well though its home refused it"
        assert not await conn.fetchval("SELECT count(*) FROM tasks")

    def test_it_leaves_the_stream_to_the_outbox(self, piece):
        tree = ast.parse(open(file_of(piece)).read())
        for node in ast.walk(tree):
            names = [a.name for a in node.names] if isinstance(node, ast.Import) else []
            names += [node.module or ""] if isinstance(node, ast.ImportFrom) else []
            assert not [n for n in names if n.split(".")[0] == "nats"], "it talks to NATS itself"
            called = node.func if isinstance(node, ast.Call) else None
            assert getattr(called, "attr", "") != "publish", "it publishes past the outbox"

    def test_it_is_off_as_shipped(self, piece):
        word = piece.name.upper().replace("-", "_")
        with open(os.path.join(ROOT, ".env.example")) as f:
            on = re.findall(rf"^\s*{word}_\w+=\S+", f.read(), re.M)
        assert not on, "a setting of it is on in .env.example"
        module = os.path.basename(file_of(piece)).removesuffix(".py")
        with open(os.path.join(ROOT, "deploy", "compose.yaml")) as f:
            for name, service in yaml.safe_load(f)["services"].items():
                if module in str(service.get("command", "")):
                    assert service.get("profiles"), f"the service {name} starts it by itself"


# --- a place results go ----------------------------------------------------------------------


@pytest.mark.parametrize("piece", entries("result-place"))
class TestResultPlace:
    @pytest.fixture
    def tree(self, tmp_path, piece):
        (tmp_path / "there").mkdir()
        with git_host.Host(str(tmp_path / "there")) as host:
            tree = Homed(tmp_path, host)
            tree.there(b_txt="the swarm's\n")
            shutil.copy2(file_of(piece), tree.dir / "scripts")
            tree.command = f"scripts/{os.path.basename(file_of(piece))}"
            tree.gh("gh in")
            yield tree

    def run(self, tree, **more):
        r = subprocess.run(["bash", tree.command], cwd=tree.dir, text=True, capture_output=True,
                           env=tree.env | {"REPO": "app"} | more, timeout=60)  # fmt: skip
        said = r.stdout + r.stderr
        shown = said + tree.calls() + self.read(tree, "gh.calls")
        for secret in ("the-login", "s3cret-value"):
            assert secret not in shown, "it shows a login, or has one on a command line"
        merges = re.search(r"\bpr merge\b|/merge\b", self.read(tree, "gh.calls") + tree.calls())
        assert not merges, "it merges"
        return r.returncode, said

    @staticmethod
    def read(tree, name):
        path = tree.stub / name
        return path.read_text() if path.exists() else ""

    def test_it_adds_a_branch_of_its_own_and_moves_no_other(self, tree, piece):
        tree.login()
        before = tree.refs()
        code, said = self.run(tree)
        assert code == 0, said[-300:]
        after = tree.refs()
        assert {k: after.get(k) for k in before} == before, "it moved or deleted a branch there"
        new = set(after) - set(before)
        assert all(ref.startswith("refs/heads/swarm/") for ref in new), f"it made {sorted(new)}"

    def test_it_forces_nothing(self, tree, piece):
        """A branch that it made has somebody else's commit now."""
        tree.login()
        before = tree.refs()
        self.run(tree)
        theirs = tree.commit(tree.work, z_txt="typed there\n")
        for ref in set(tree.refs()) - set(before):
            tree.git(tree.work, "push", "-qf", tree.src, f"{theirs}:{ref}")
        before = tree.refs()
        tree.merged(c_txt="more\n")
        code, said = self.run(tree)
        assert tree.refs() == before, "it wrote over somebody's commits"
        assert (code != 0 and said.strip()) or theirs not in before.values(), "it says nothing"

    def test_a_default_branch_is_refused(self, tree, piece):
        """The branch that it made is the default one there now."""
        tree.login()
        before = tree.refs()
        self.run(tree)
        for ref in set(tree.refs()) - set(before):
            tree.git(tree.src, "symbolic-ref", "HEAD", ref)
            before = tree.refs()
            tree.merged(c_txt="more\n")
            code, said = self.run(tree)
            assert tree.refs() == before and code != 0 and said.strip()

    def test_without_a_login_it_is_an_error(self, tree, piece):
        before = tree.refs()
        code, said = self.run(tree)
        assert code != 0 and said.strip(), "it ends well though nothing arrived"
        assert tree.refs() == before

    def test_without_a_started_swarm_it_is_an_error(self, tree, piece):
        tree.login()
        tree.state("")
        before = tree.refs()
        code, said = self.run(tree)
        assert code != 0 and said.strip() and tree.refs() == before


# --- a service beside the swarm's -----------------------------------------------------------


@pytest.mark.parametrize("piece", entries("swarm-service"))
class TestSwarmService:
    @pytest.fixture
    def service(self, piece):
        path, name = conformance.place(piece.entry)
        with open(os.path.join(ROOT, path)) as f:
            self.every = yaml.safe_load(f)["services"]
        with open(os.path.join(ROOT, "deploy", "compose.yaml")) as f:
            self.shipped = yaml.safe_load(f)["services"]
        assert name in self.every, f"{piece.entry}: no such service"
        return self.every[name]

    @staticmethod
    def environment(service):
        given = service.get("environment") or {}
        if isinstance(given, list):
            given = dict(line.partition("=")[::2] for line in given)
        return {k: "" if v is None else str(v) for k, v in given.items()}

    def test_it_is_off_and_changes_no_service_of_the_swarm(self, piece, service):
        assert service.get("profiles"), "it starts with every `make start`: give it a profile"
        path = conformance.place(piece.entry)[0]
        if path != "deploy/compose.yaml":
            both = set(self.every) & set(self.shipped)
            assert not both, f"it changes {', '.join(sorted(both))}"

    def test_what_runs_an_agent_has_no_way_out(self, piece, service):
        """And what has a way out holds neither an agent nor the container runtime."""
        nets = service.get("networks") or ["default"]
        assert "network_mode" not in service, "it is on this machine's own network"
        agent = "AGENT_ROLE" in self.environment(service) or re.search(
            r"swarm-(agent|target|engine)", str(service.get("image", ""))
        )
        if agent:
            assert set(nets) == {"swarm-internal"}, "an agent on a network with a way out"
        assert "docker.sock" not in str(service.get("volumes", "")), "it holds the runtime"

    def test_it_is_confined(self, piece, service):
        assert not service.get("privileged"), "it is privileged"
        assert service.get("cap_drop") == ["ALL"], "cap_drop: [ALL]"
        assert "no-new-privileges:true" in (service.get("security_opt") or [])
        for port in service.get("ports") or []:
            assert re.match(r"(127\.0\.0\.1|\$\{SWARM_BIND_ADDR:-127\.0\.0\.1\}):", str(port)), (
                f"the port {port} is open to everybody"
            )

    def test_no_secret_is_written_into_it(self, piece, service):
        """What the development swarm has everywhere (compose.yaml) is not one."""
        everywhere = {v for s in self.shipped.values() for v in self.environment(s).values()}
        for name, value in self.environment(service).items():
            secret = conformance.SECRET_NAME.search(name) or "@" in value
            assert not (secret and value and value not in everywhere), (
                f"{name} is written into it: lease it from OpenBao"
            )
        assert not conformance.TOKEN.search(str(service)), "a token is written into it"

    def test_its_image_is_built_here_or_locked(self, piece, service):
        image = str(service.get("image", ""))
        if re.match(r"swarm-[a-z-]+:dev$", image):
            assert service.get("pull_policy") == "never", "pull_policy: never, it is built here"
            return
        assert "@sha256:" in image, f"{image or 'no image'}: name it with its digest"
        with open(os.path.join(ROOT, "deploy", "images.lock")) as f:
            assert image.partition("@")[2] in f.read(), "deploy/images.lock does not have it"
