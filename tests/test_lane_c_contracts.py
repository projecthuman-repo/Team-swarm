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
import socket
import subprocess
import sys
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
import yaml

from agent.agent_worker import task_pb2
from scripts import conformance
from tests import git_host
from tests.conftest import DATABASE_URL
from tests.test_lane_c_publish import Homed

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
CANARY = "canary-3f9a1c77d2"
FROM_THE_SHELL = "canary-of-the-shell-81"


def entries(kind):
    folder = os.environ.get("SWARM_EXTENSIONS") or conformance.EXTENSIONS
    only = os.environ.get("CONFORMANCE_NAME") or None
    found, _ = conformance.pieces(folder)
    return [
        pytest.param(p, id=p.name)
        for p in found
        if p.kind == kind and only in (None, p.name) and not p.wrong
    ]


def last(said):
    """The line that says why: a report shows one."""
    return (said.strip().splitlines() or ["it says nothing"])[-1][-300:]


def file_of(piece):
    return os.path.join(ROOT, conformance.place(piece.entry)[0])


# --- a source of tasks ----------------------------------------------------------------------


class Answers:
    """A server that says one thing to everybody, and what it was asked."""

    def __init__(self, says=None):
        # says: "GET /its/address" -> the answer; everything else is not there
        self.asked, self.status, self.body, self.queries, me = [], 200, b"{}", {}, self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802
                me.asked.append((self.command, self.path, dict(self.headers)))
                self.rfile.read(int(self.headers.get("Content-Length") or 0))
                status, body = me.status, me.body
                if says is not None and status == 200:
                    whole = f"{self.command} {self.path}"
                    asked, _, query = whole.partition("?")
                    said = says.get(whole, says.get(asked))
                    # the same address with another query is the next page: there is none
                    another = me.queries.setdefault(asked, query) != query
                    if whole not in says and isinstance(said, list) and another:
                        said = []
                    status = 200 if whole in says or asked in says else 404
                    body = json.dumps(said).encode()
                # some servers show in an error what they were sent
                body += json.dumps(dict(self.headers)).encode() * (status >= 400)
                self.send_response(status, f"no {self.headers.get('Authorization', '')}")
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


@pytest.fixture
def stream():
    """Where NATS would be: who knocks here talks to it past the outbox."""
    with socket.create_server(("127.0.0.1", 0)) as listens:
        listens.settimeout(0.2)
        yield listens


PASS_S = int(os.environ.get("CONFORMANCE_PASS_S") or 60)
ROLES = ("backend", "frontend", "review", "triage")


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
            # the first one is not the one whose issues these are
            "SWARM_REPOS": "swarm/first= swarm/app=app", f"{word}_HOMES": "swarm/app=team/app",
            f"{word}_API_URL": f"{home.url}/api", f"{word}_TOKEN": FROM_THE_SHELL, **more,
        }  # fmt: skip
        try:
            r = subprocess.run([sys.executable, file_of(piece), "once"], cwd=ROOT, env=env,
                               text=True, capture_output=True, timeout=PASS_S)  # fmt: skip
        except subprocess.TimeoutExpired:
            pytest.fail(f"it did not end: `once` is one pass, and {PASS_S} s are over")
        assert CANARY not in r.stdout + r.stderr, "it prints its token"
        asked = home.asked + vault.asked
        assert not [a for a in asked if CANARY in a[1]], "the token is in the address"
        assert FROM_THE_SHELL not in r.stdout + r.stderr + str(asked), (
            f"it takes {word}_TOKEN from the environment: its token is a lease"
        )
        return r.returncode, r.stdout + r.stderr

    def test_it_refuses_an_agents_container(self, piece):
        def one(role):
            vault, home = Answers(), Answers()
            return *self.once(piece, vault, home, AGENT_ROLE=role), vault.asked + home.asked

        with ThreadPoolExecutor() as pool:
            for role, (code, said, asked) in zip(ROLES, pool.map(one, ROLES), strict=True):
                assert code != 0 and said.strip(), f"it runs in an agent's container: {role}"
                assert not asked, f"it had asked already: {role}"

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
        assert not home.asked, "it asked without a token"

    async def test_a_home_that_refuses_is_an_error_that_shows_no_token(self, piece, database):
        vault, home, (conn, address) = Answers(), Answers(), database
        vault.body = json.dumps({"data": {"data": {"token": CANARY}}}).encode()
        home.status = 401
        code, said = self.once(piece, vault, home, DATABASE_URL=address)
        assert home.asked, f"it did not ask its home, or does not read *_API_URL: {last(said)}"
        assert CANARY in str(home.asked[0][2]), "it asked without its token"
        assert code != 0 and said.strip(), "it ends well though its home refused it"
        assert not await conn.fetchval("SELECT count(*) FROM tasks"), "it made a task of a refusal"

    async def test_an_issue_becomes_one_task_of_its_repository(self, piece, database, stream):
        """`task-source.<name>.json`, beside the file that registers it, says what its home
        answers when one issue is ready there: {"GET /repos/…": …}, below <NAME>_API_URL."""
        folder = os.environ.get("SWARM_EXTENSIONS") or conformance.EXTENSIONS
        path = os.path.join(folder, f"task-source.{piece.name}.json")
        assert os.path.exists(path), f"what its home answers is not in {os.path.basename(path)}"
        with open(path) as f:
            says = {k.replace(" ", " /api", 1): v for k, v in json.load(f).items()}
        vault, home, (conn, address) = Answers(), Answers(says), database
        vault.body = json.dumps({"data": {"data": {"token": CANARY}}}).encode()
        nats = f"nats://127.0.0.1:{stream.getsockname()[1]}"
        for time in ("once", "again"):
            home.queries.clear()
            code, said = self.once(piece, vault, home, DATABASE_URL=address, NATS_URL=nats)
            assert code == 0, f"read {time}, it ends with an error: {last(said)}"
            tasks = await conn.fetch("SELECT task_id, ext_id, status FROM tasks")
            assert len(tasks) == 1, f"{len(tasks)} tasks of one issue, read {time}"
            sent = await conn.fetch("SELECT subject, payload FROM outbox")
            assert len(sent) == 1, f"{len(sent)} rows in the outbox for one task"
        task = task_pb2.Task.FromString(sent[0]["payload"])
        assert task.repo == "swarm/app", f"it went to {task.repo or 'nobody'}, not to swarm/app"
        its = str(tasks[0]["task_id"]), f"swarm.tasks.repo.app.{task.role}"
        assert (task.task_id, sent[0]["subject"]) == its, "the row in the outbox is not that task's"
        assert tasks[0]["ext_id"].startswith(f"{piece.name}:"), "its ext_id is not its own"
        with pytest.raises(TimeoutError):
            stream.accept()
            pytest.fail("it talks to NATS itself")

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
            tree.there()
            tree.by_the_swarm(tree.merged(b_txt="the swarm's\n"))
            shutil.copy2(file_of(piece), tree.dir / "scripts")
            tree.command = f"scripts/{os.path.basename(file_of(piece))}"
            tree.gh("gh in")
            yield tree

    def run(self, tree, **more):
        curl = tree.stub / "curl"
        curl.unlink(missing_ok=True)
        curl.write_text(f'#!/bin/bash\necho "curl $*" >> "{tree.stub}/lines"\n')
        curl.chmod(0o755)
        # git writes down what it was started with, and what it starts
        lines = {"GIT_TRACE2_EVENT": str(tree.stub / "git.lines"), "GIT_TRACE2_REDACT": "0"}
        env = tree.env | {"REPO": "app"} | lines | more
        r = subprocess.run(["bash", tree.command], cwd=tree.dir, text=True, capture_output=True,
                           env=env, timeout=60)  # fmt: skip
        said = r.stdout + r.stderr
        started = [x for x in self.read(tree, "git.lines").splitlines() if '"argv"' in x]
        lines = "\n".join([*started, self.read(tree, "lines"), self.read(tree, "gh.calls"),
                           tree.calls()])  # fmt: skip
        if not started:  # it is git that says it
            raise LookupError("git's own account is not there")
        for secret in ("the-login", "s3cret-value"):
            assert secret not in said, "it shows a login"
            assert secret not in lines, "a login is on a command line"
        merges = re.search(r"\bpr merge\b|/merge\b", lines)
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
        assert code == 0, f"it ends with an error: {last(said)}"
        after = tree.refs()
        assert {k: after.get(k) for k in before} == before, "it moved or deleted a branch there"
        new = {k: v for k, v in after.items() if k not in before}
        assert all(ref.startswith("refs/heads/swarm/") for ref in new), f"it made {sorted(new)}"
        assert tree.at("integration") in new.values(), "the swarm's integration did not arrive"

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
        assert theirs in before.values(), "there is no branch of its own to add to"
        assert code != 0 and said.strip(), "it does not say that it left somebody's commits alone"

    def test_a_default_branch_is_refused(self, tree, piece):
        """The branch that it made is the default one there now."""
        tree.login()
        before = tree.refs()
        self.run(tree)
        made = set(tree.refs()) - set(before)
        assert made, "it made no branch"
        for ref in made:
            tree.git(tree.src, "symbolic-ref", "HEAD", ref)
            before = tree.refs()
            tree.merged(c_txt="more\n")
            code, said = self.run(tree)
            assert tree.refs() == before, "it wrote to the default branch"
            assert code != 0 and said.strip(), "it does not say why the default branch stays"

    def test_without_a_login_it_is_an_error(self, tree, piece):
        code, said = self.run(tree)
        assert code != 0 and said.strip(), "it ends well though nothing arrived"

    def test_without_a_started_swarm_it_is_an_error(self, tree, piece):
        tree.login()
        tree.state("")
        before = tree.refs()
        code, said = self.run(tree)
        done = code == 0 or not said.strip() or tree.refs() != before
        assert not done, "it ends well though nothing runs"


# --- a service beside the swarm's -----------------------------------------------------------

# What a service may say. What is not here opens it (cap_add, pid, devices, extends,
# volumes_from, use_api_socket …), or nobody has thought of it yet: then think, and add it
MAY = set(
    "build cap_drop command container_name cpus depends_on deploy entrypoint env_file "
    "environment expose extra_hosts gpus healthcheck hostname image init labels logging "
    "mem_limit network_mode networks pids_limit ports profiles pull_policy read_only restart "
    "security_opt shm_size stop_grace_period stop_signal tmpfs ulimits user volumes "
    "working_dir".split()
)
AGENT = re.compile(r"swarm-(agent|target|engine|codex)|\bagent(\.|/)\w+|\bAGENT_ROLE\b"
                   r"|Containerfile\.(agent|target|engine|codex)")  # fmt: skip
SECRETS = os.path.join(ROOT, "deploy", ".secrets", "")


@pytest.mark.parametrize("piece", entries("swarm-service"))
class TestSwarmService:
    @pytest.fixture
    def service(self, piece):
        path, name = conformance.place(piece.entry)
        self.path = os.path.join(ROOT, path)
        with open(self.path) as f:
            self.file = yaml.safe_load(f)
        with open(os.path.join(ROOT, "deploy", "compose.yaml")) as f:
            self.compose = yaml.safe_load(f)
        self.every, self.shipped = self.file["services"], self.compose["services"]
        if name not in self.every:
            raise LookupError(f"{piece.entry}: no such service")
        return self.every[name]

    @staticmethod
    def environment(service):
        given = service.get("environment") or {}
        if isinstance(given, list):
            given = {k: v if is_ else None for k, is_, v in (x.partition("=") for x in given)}
        # a name alone takes the shell's value
        return {k: f"${{{k}}}" if v is None else str(v) for k, v in given.items()}

    def built_from(self, service):
        """What says which image it becomes and what that starts."""
        build = service.get("build") or {}
        build = {"context": build} if isinstance(build, str) else build
        context = os.path.join(ROOT, "deploy", str(build.get("context", ".")))
        path = os.path.join(context, str(build.get("dockerfile", "Dockerfile")))
        text = str(build.get("dockerfile_inline", ""))
        if os.path.isfile(path):
            with open(path) as f:
                text += f.read()
        text = re.sub(r"\\[ \t]*\n(?:[ \t]*#.*\n)*", " ", text)  # one instruction on several lines
        said = re.findall(r"^\s*(?:ARG|ENV|FROM|CMD|ENTRYPOINT|COPY\s+--from).*", text, re.M | re.I)
        return " ".join([str(build), *said])

    @staticmethod
    def elsewhere(said):
        """A name of the swarm's own project, of this machine, or that is not known before."""
        name = str(said.get("name") or "")
        return bool(re.match(r"(deploy|swarm-)|(host|none|bridge|podman)$|.*\$", name))

    @staticmethod
    def sources(service):
        """Where each volume comes from: a path of this machine, or a volume's name."""
        for one in service.get("volumes") or []:
            if isinstance(one, dict):
                yield str(one.get("source") or ""), str(one)
            else:  # a colon in ${NAME:-…} is none; without one it is a place in the container
                found = re.match(r"((?:\$\{[^}]*\}|[^:$])*):", one)
                yield found[1] if found else "", one

    def test_it_is_off_and_changes_nothing_of_the_swarm(self, piece, service):
        assert service.get("profiles"), "it starts with every `make start`: give it a profile"
        if os.path.samefile(self.path, os.path.join(ROOT, "deploy", "compose.yaml")):
            return
        name = conformance.place(piece.entry)[1]
        others = sorted(set(self.every) - set(self.shipped) - {name})
        assert not others, f"the file has {', '.join(others)} as well, which nobody looked at"
        more = [k for k in self.file if k not in ("services", "networks", "volumes")]
        assert not [k for k in more if not k.startswith("x-")], f"it has {', '.join(more)}"
        both = sorted(set(self.every) & set(self.shipped))
        for kind in ("networks", "volumes"):  # `swarm-internal: { internal: false }`
            said = {k for k, v in (self.file.get(kind) or {}).items() if v}
            both += sorted(said & set(self.compose[kind]))
        assert not both, f"it changes {', '.join(both)}"
        for key, said in (self.file.get("networks") or {}).items():
            said = said or {}
            assert not said.get("external") and not self.elsewhere(said), (
                f"the network {key} is somebody else's, or this machine's"
            )
        for key, said in (self.file.get("volumes") or {}).items():
            said = said or {}
            memory = (said.get("driver_opts") or {}).get("type") == "tmpfs"
            named = self.elsewhere(said)
            assert not (said.get("external") or named or said.get("driver_opts") and not memory), (
                f"the volume {key} is somebody else's, or a folder of this machine"
            )
        used = {source for source, _ in self.sources(service)} & set(self.compose["volumes"])
        assert not used, f"it takes the swarm's volume {', '.join(sorted(used))}"

    def test_what_runs_an_agent_has_no_way_out(self, piece, service):
        """And what has a way out holds neither an agent nor the container runtime."""
        mode = service.get("network_mode")
        assert mode in (None, "none"), "it is on this machine's own network"
        nets = set() if mode else set(service.get("networks") or ["default"])
        starts = " ".join([*(str(service.get(k)) for k in ("image", "command", "entrypoint")),
                           self.built_from(service)])  # fmt: skip
        if "AGENT_ROLE" in self.environment(service) or AGENT.search(starts):
            assert nets <= {"swarm-internal"}, "an agent on a network with a way out"
        for source, line in self.sources(service):
            assert not re.search(r"\.sock\b", line), "it holds the runtime"
            if re.fullmatch(r"\$\{\w+:-/dev/null\}", source) and line.endswith(":ro"):
                continue  # one file that the user names, to be read
            assert not re.match(r"[/~]|.*\$", source), f"it has {source} of this machine"
            if source.startswith(".") or "/" in source:
                here = os.path.normpath(os.path.join(ROOT, "deploy", source)) + "/"
                # neither the secrets, nor something of them, nor a folder that they are in
                secrets = here.startswith(SECRETS) or SECRETS.startswith(here)
                assert here.startswith(f"{ROOT}/") and not secrets, (
                    f"it has {source} of this machine"
                )

    def test_it_is_confined(self, piece, service):
        assert not (more := sorted(set(service) - MAY)), (
            f"{', '.join(more)}: not what a service may say (MAY, tests/test_lane_c_contracts.py)"
        )
        assert service.get("cap_drop") == ["ALL"], "cap_drop: [ALL]"
        assert service.get("security_opt") == ["no-new-privileges:true"], (
            'security_opt: ["no-new-privileges:true"]'
        )
        for port in service.get("ports") or []:
            assert re.match(r"(127\.0\.0\.1|\$\{SWARM_BIND_ADDR:-127\.0\.0\.1\}):", str(port)), (
                f"the port {port} is open to everybody"
            )

    def test_no_secret_is_written_into_it(self, piece, service):
        """What the development swarm has everywhere (compose.yaml) is not one."""
        everywhere = {v for s in self.shipped.values() for v in self.environment(s).values()}
        for name, value in self.environment(service).items():
            names = [name, *re.findall(r"\$\{?(\w+)", value)]
            secret = any(map(conformance.SECRET_NAME.search, names)) or "@" in value
            assert not (secret and value and value not in everywhere), (
                f"{name} is written into it, or the shell's: lease it from OpenBao"
            )
        for part in ("command", "entrypoint", "healthcheck", "labels", "build"):
            words = re.sub(r"[^A-Za-z0-9]+", "_", str(service.get(part) or ""))
            assert not conformance.SECRET_NAME.search(words), f"its {part} names a secret"
        files = service.get("env_file") or []
        for one in files if isinstance(files, list) else [files]:
            path = os.path.normpath(one["path"] if isinstance(one, dict) else one)
            # its own token of OpenBao's (scripts/openbao_access.sh, A5b): never the store's root
            # token, nor one of this machine's own commands
            its = re.fullmatch(r"\.secrets/openbao/(\w+)\.env", path)
            token = its and its.group(1) not in ("root", "server", "engine", "lane", "host")
            assert path.startswith(".local/") or token, f"its environment is read from {path}"
        assert not conformance.TOKEN.search(str(service)), "a token is written into it"

    def test_its_image_is_built_here_or_locked(self, piece, service):
        image = str(service.get("image", ""))
        if re.match(r"swarm-[a-z-]+:dev$", image):
            assert service.get("pull_policy") == "never", "pull_policy: never, it is built here"
            return
        assert "@sha256:" in image, f"{image or 'no image'}: name it with its digest"
        with open(os.path.join(ROOT, "deploy", "images.lock")) as f:
            assert image.partition("@")[2] in f.read(), "deploy/images.lock does not have it"
