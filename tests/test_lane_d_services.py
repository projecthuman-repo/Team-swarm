"""Services beside the checks (PHC-fit round, lane D, D2): `[services]` of a profile, the
process 1 of a service's container, and what every gate does with them. The real services
in their sealed containers: scripts/lane_d_proofs.sh."""

import asyncio
import contextlib
import importlib.util
import json
import os
import pathlib
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import textwrap
import threading
import time
import tomllib
import types

import pytest
import yaml

from agent import (
    checks_profile,
    ci_checker,
    ci_sandbox,
    gate_entry,
    sandbox,
    sealed_gate,
    services,
    stack_gate,
)

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
CATALOG = services.catalog()


@pytest.fixture
def tmp_path():
    """A short one: a socket's path has at most 104 letters on macOS (108 on Linux), whose own
    folder for temporary files is half as long already."""
    with tempfile.TemporaryDirectory(prefix="d2-", dir="/tmp") as folder:
        yield pathlib.Path(folder).resolve()


def module(path):
    name = os.path.basename(path).removesuffix(".py")
    spec = importlib.util.spec_from_file_location(name, os.path.join(ROOT, path))
    made = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(made)
    return made


# what stands for a service: it numbers its connections and echoes. The first is the look
# whether it is ready, so a run's own begin with 2
ECHO = """
import os, socket, sys, threading
s = socket.create_server(("127.0.0.1", int(sys.argv[1])))
n = 0
def serve(c, n):
    c.sendall(b"%d " % n)
    while data := c.recv(65536):
        c.sendall(data)
    c.close()
while True:
    c, _ = s.accept()
    n += 1
    threading.Thread(target=serve, args=(c, n), daemon=True).start()
"""


def read(path):
    with open(os.path.join(ROOT, path)) as f:
        return f.read()


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


# --- the profile ---------------------------------------------------------------------------


def profile(text):
    return checks_profile.parse('[[full]]\nrun = ["true"]\n' + textwrap.dedent(text))


def test_a_profile_names_services_and_their_settings():
    assert profile("").services == {} == profile("[services]\n").services
    got = profile("""
        [services]
        nats = {}
        [services.postgres.env]
        DB = "postgresql+asyncpg://{user}:{password}@{host}:{port}/{database}?ssl=disable"
    """).services
    assert got["nats"] == CATALOG["nats"]["env"]
    assert list(got["postgres"]) == ["DB"]


@pytest.mark.parametrize(
    "text, why",
    [
        ("[services]\nmysql = {}", "there are apicurio, nats, openbao, postgres"),
        ("[services]\npostgres = true", "`env` only"),
        ("[services]\npostgres = { version = 17 }", "`env` only"),
        ("[services.postgres]\nenv = 1", "table of settings"),
        ("[services.postgres.env]\nDB = 1", "a setting's name with a text"),
        ('[services.postgres.env]\n"A B" = "x"', "a setting's name with a text"),
        ('[services.postgres.env]\nDB = "{home}"', "DB may name {database}, {host}"),
        ('[services.postgres.env]\nDB = "{host.__class__}"', "DB may name"),
        ('[services.postgres.env]\nDB = "{}"', "DB may name"),
        ('[services.postgres.env]\nDB = "{host"', "expected '}'"),
        ('[services.postgres.env]\nDB = "{port:zz}"', "has no format"),
        ('[services.postgres.env]\nDB = "{host:{nope}}"', "has no format"),
        ('[services.postgres.env]\nDB = "{host!q}"', "has no format"),
        (
            '[services]\nvalkey = {}\n[services.nats.env]\nVALKEY_URL = "{host}"',
            "both set VALKEY_URL",
        ),
        ("services = 1", ""),
    ],
)
def test_a_form_nobody_can_serve_is_refused(text, why):
    with pytest.raises(checks_profile.ProfileError) as err:
        if text.startswith("services ="):
            checks_profile.parse(text + '\n[[full]]\nrun = ["true"]\n')
        profile(text)
    assert why in str(err.value)


def proposed(tmp_path, monkeypatch, example, **files):
    monkeypatch.syspath_prepend(os.path.join(ROOT, "scripts"))
    import profile_stack

    (tmp_path / ".env.example").write_text(example)
    for name, text in files.items():
        (tmp_path / name).write_text(text)
    out = {"services": {}}
    profile_stack.beside(profile_stack.Tree(str(tmp_path)), out)
    services.parse(out["services"])  # whatever it is, a profile can say it
    return out["services"]


@pytest.mark.parametrize(
    "line, setting",
    [
        ("A=postgres://u:p@db/x", {"A": "postgres://{user}:{password}@{host}:{port}/{database}"}),
        ("A='postgresql+asyncpg://db/x?pool=5&sslmode=require&schema=${SCHEMA}&ssl=1'",
         {"A": "postgresql+asyncpg://{user}:{password}@{host}:{port}/{database}"
               "?pool=5&sslmode=disable"}),
        ("A=postgres://db/x?schema={s}", {"A": "postgres://{user}:{password}@{host}:{port}/{database}"}),
        ("DÖT=postgres://db/x", None),
    ],
)  # fmt: skip
def test_what_is_proposed_from_an_address_can_be_used(tmp_path, monkeypatch, line, setting):
    said = proposed(tmp_path, monkeypatch, line + "\n")
    if setting is None:
        assert said == {}
    else:
        assert setting.items() <= said["postgres"]["env"].items()
        for text in setting.values():
            text.format(host="h", port=1, user="u", password="p", database="d")


def test_a_service_of_ours_has_no_tls(tmp_path, monkeypatch):
    said = proposed(tmp_path, monkeypatch, "REDIS=rediss://x:6380/0\nV=valkeys://x\n")
    assert said["valkey"]["env"]["REDIS"] == "redis://{host}:{port}"
    assert said["valkey"]["env"]["V"] == "valkey://{host}:{port}"


# --- one run ----------------------------------------------------------------------------------


class Service:
    """serve.py with a service of its own, started again when it ends, as its container is."""

    def __init__(self, tmp, name="echo", port=None, ready=None):
        self.home, self.port = tmp / f"{name}-image", port or free_port()
        self.home.mkdir()
        (tmp / "run" / name).mkdir(parents=True)
        shutil.copy(os.path.join(ROOT, "deploy/services/serve.py"), self.home)
        (self.home / "echo.py").write_text(ECHO)
        run = [sys.executable, str(self.home / "echo.py"), str(self.port)]
        table = {"port": self.port, "run": run, "values": {"user": "u"},
                 "ready": ready or [{"tcp": self.port}]}  # fmt: skip
        lines = [f"{k} = {json.dumps(v)}" for k, v in table.items() if k not in ("values", "ready")]
        lines += ['values = { user = "u" }', "ready = [" + ", ".join(
            "{ " + ", ".join(f"{k} = {json.dumps(v)}" for k, v in r.items()) + " }"
            for r in table["ready"]) + "]"]  # fmt: skip
        (self.home / "services.toml").write_text(f"[{name}]\n" + "\n".join(lines) + "\n")
        self.name, self.socket = name, tmp / "run" / name / "service.sock"
        self.data = tmp / f"{name}-data"
        self.data.mkdir()
        self.starts, self.process, self.stopped = 0, None, False

    def start(self):
        env = {"PATH": "/usr/bin:/bin", "SERVICE_DATA": str(self.data),
               "SERVICE_SOCKET": str(self.socket), "SERVICE_ONE_USER": "1"}  # fmt: skip
        self.starts += 1
        self.process = subprocess.Popen(
            [sys.executable, str(self.home / "serve.py"), self.name], env=env,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, start_new_session=True,
        )  # fmt: skip

    async def keep(self):
        while not self.stopped:
            if self.process is None or self.process.poll() is not None:
                self.start()
            await asyncio.sleep(0.02)

    def stop(self):
        self.stopped = True
        with contextlib.suppress(ProcessLookupError):
            os.killpg(self.process.pid, signal.SIGKILL)


@contextlib.asynccontextmanager
async def running(*them):
    tasks = [asyncio.create_task(s.keep()) for s in them]
    try:
        yield
    finally:
        for s, t in zip(them, tasks, strict=True):
            s.stop()
            t.cancel()


@pytest.fixture
def machine(tmp_path, monkeypatch):
    """A service `echo` that a profile names, and nothing else this module knows."""
    service = Service(tmp_path)
    monkeypatch.setattr(services, "DIRECTORY", str(tmp_path / "run"))
    monkeypatch.setattr(
        services,
        "catalog",
        lambda path="": {"echo": {"port": service.port, "values": {"user": "u"}}},
    )
    monkeypatch.setattr(services, "ABSENT_S", 20)
    # here the service is a child of this very process, which would end it as a left-over
    monkeypatch.setattr(services.strays, "adopt", lambda directory: None)
    services.want(types.SimpleNamespace(services={"echo": {"ECHO": "{user}@{host}:{port}"}}))
    yield service
    services.want(None)


async def talk(address, data=b""):
    host, _, port = address.partition("@")[2].partition(":")
    reader, writer = await asyncio.open_connection(host, int(port))
    writer.write(data)
    writer.write_eof()
    said = await asyncio.wait_for(reader.read(), 10)
    writer.close()
    return said


async def test_a_run_has_the_service_to_itself_and_the_next_one_a_new_one(machine):
    async with running(machine):
        for _ in range(3):
            async with services.beside({"A": "1"}) as env:
                assert env["A"] == "1"
                assert await talk(env["ECHO"], b"x" * 300_000) == b"2 " + b"x" * 300_000
                assert await talk(env["ECHO"], b"again") == b"3 again"
        # the count began again each time: another process, not the same one
        assert machine.starts >= 3


async def test_two_runs_take_turns(machine):
    order = []

    async def run(name):
        async with services.beside({}) as env:
            order.append(name)
            assert (await talk(env["ECHO"], b"x")).startswith(b"2 ")
            await asyncio.sleep(0.3)
            order.append(name)

    async with running(machine):
        await asyncio.gather(*(asyncio.create_task(run(n)) for n in "abc"))
    assert order[::2] == order[1::2] and sorted(order[::2]) == ["a", "b", "c"]


async def test_a_run_inside_a_run_uses_the_same_ones(machine):
    async with running(machine), services.beside({}) as env:
        async with services.beside(env) as inner:
            assert inner is env


async def test_a_taken_port_gives_another_one_and_the_setting_says_so(machine):
    # the service listens on this machine's loopback here, so its port is taken
    async with running(machine), services.beside({}) as env:
        assert not env["ECHO"].endswith(f":{machine.port}")
        assert await talk(env["ECHO"], b"x") == b"2 x"


async def ask(path, line):
    reader, writer = await asyncio.open_unix_connection(str(path))
    writer.write(line + b"\n")
    writer.write_eof()
    said = await asyncio.wait_for(reader.read(), 10)
    writer.close()
    return said


async def test_without_the_runs_token_nobody_gets_in(machine):
    async with running(machine), services.beside({}) as env:
        assert await ask(machine.socket, b'{"lease": 5}') == b'{"busy": true}\n'
        for line in (b"{}", b"[]", b"no", b"", b'{"token": "", "port": %d}' % machine.port,
                     b'{"token": "x", "port": %d}' % machine.port, b'{"token": 1}'):  # fmt: skip
            assert await ask(machine.socket, line) == b""
        assert await talk(env["ECHO"], b"x") == b"2 x"  # and none of them ended the run


async def test_only_the_services_own_ports_are_reached(machine):
    other = await asyncio.start_server(lambda r, w: w.close(), "127.0.0.1", 0)
    port = other.sockets[0].getsockname()[1]
    async with running(machine):
        while not machine.socket.exists():
            await asyncio.sleep(0.02)
        reader, writer = await asyncio.open_unix_connection(str(machine.socket))
        writer.write(b'{"lease": 30}\n')
        said = json.loads(await reader.readline())
        assert said["ports"] == {"port": machine.port}
        line = json.dumps({"token": said["token"], "port": port}).encode()
        assert await ask(machine.socket, line) == b""
        writer.close()
    other.close()


async def test_a_service_that_is_not_there_is_not_a_green_run(machine, monkeypatch):
    with pytest.raises(services.ServicesUnavailable, match="echo.*does not answer"):
        shutil.rmtree(machine.socket.parent)  # not even its folder: no waiting
        async with services.beside({}):
            pytest.fail("a run without its service")
    machine.socket.parent.mkdir()
    monkeypatch.setattr(services, "ABSENT_S", 0.5)
    began = time.monotonic()
    with pytest.raises(services.ServicesUnavailable):
        async with services.beside({}):
            pytest.fail("a run without its service")
    assert 0.4 < time.monotonic() - began < 10


async def hold(service, seconds):
    """Another run's lease: what ends it."""
    while True:
        with contextlib.suppress(OSError):
            reader, writer = await asyncio.open_unix_connection(str(service.socket))
            writer.write(b'{"lease": %d}\n' % seconds)
            if b"token" in await reader.readline():
                return reader, writer
        await asyncio.sleep(0.02)


async def end(service):
    """As `services.sh down`, a new container or a crash does, in the middle of a run."""
    service.stopped = True
    os.killpg(service.process.pid, signal.SIGKILL)
    service.process.wait()


async def test_a_service_that_ends_before_the_run_does_is_no_verdict(machine):
    async with running(machine):
        with pytest.raises(services.ServicesUnavailable, match="service echo ended before"):
            async with services.beside({}):
                await end(machine)


async def test_nor_is_what_a_run_says_that_failed_for_want_of_it(machine):
    async with running(machine):
        with pytest.raises(services.ServicesUnavailable, match="service echo ended before"):
            async with services.beside({}):
                await end(machine)
                raise TimeoutError("the tests waited for it")


async def test_a_run_that_fails_beside_a_service_that_is_there_says_its_own(machine):
    async with running(machine):
        with pytest.raises(TimeoutError, match="its own"):
            async with services.beside({}):
                raise TimeoutError("its own")


async def test_a_program_of_the_service_that_ended_is_no_service(machine):
    """Process 1 is there, what it ran is not: the socket still answers for half a second."""
    async with running(machine):
        with pytest.raises(services.ServicesUnavailable):
            async with services.beside({}):
                machine.stopped = True
                out = subprocess.run(["pgrep", "-P", str(machine.process.pid)], check=True,
                                     capture_output=True, text=True).stdout  # fmt: skip
                os.kill(int(out), signal.SIGKILL)
                await asyncio.sleep(0.05)


async def test_a_lease_ends_when_its_time_is_over(machine):
    async with running(machine):
        reader, writer = await hold(machine, 1)
        assert await asyncio.wait_for(reader.read(), 5) == b""  # nobody closed it but time
        writer.close()


async def test_waiting_for_another_run_is_not_the_same_as_a_service_that_is_away(
    machine, monkeypatch
):
    monkeypatch.setattr(services, "ABSENT_S", 0.5)
    async with running(machine):
        _, writer = await hold(machine, 30)

        async def later():
            await asyncio.sleep(1.5)
            writer.close()

        freed = asyncio.create_task(later())
        async with services.beside({}) as env:
            assert (await talk(env["ECHO"], b"x")).startswith(b"2 ")
        await freed


async def test_a_gate_with_a_budget_waits_no_longer_all_in_all(machine, monkeypatch):
    monkeypatch.setattr(services, "waited", 0.0)
    monkeypatch.setattr(services, "budget", 1.0)
    async with running(machine):
        async with services.beside({}):
            pass
        first = services.waited
        _, writer = await hold(machine, 30)
        for _ in range(2):  # the second time nothing is left of it
            since = time.monotonic()
            with pytest.raises(services.ServicesUnavailable, match="was with other runs"):
                async with services.beside({}):
                    pass
        assert time.monotonic() - since < 0.5 and first < services.waited < 2
        writer.close()


async def test_services_are_taken_in_one_order_whatever_the_profile_says(machine, monkeypatch):
    asked = []

    async def lease(name, since):
        asked.append(name)
        raise services.ServicesUnavailable("x")

    monkeypatch.setattr(services, "_lease", lease)
    for names in (["b", "a"], ["a", "b"]):
        services.want(types.SimpleNamespace(services={n: {} for n in names}))
        with pytest.raises(services.ServicesUnavailable):
            async with services.beside({}):
                pass
    assert asked == ["a", "a"]


async def test_what_an_earlier_run_left_is_gone_before_and_after(machine, monkeypatch):
    said = []

    async def sweep():
        said.append("sweep")
        return True

    async def line(reader):
        got = await real(reader)
        said.append(next(iter(got), "closed"))
        return got

    real = services._line
    monkeypatch.setattr(services.strays, "sweep", sweep)
    monkeypatch.setattr(services, "_line", line)
    async with running(machine), services.beside({}):
        pass
    assert said == ["sweep", "token", "here", "sweep"]


async def test_without_services_nothing_is_asked(monkeypatch):
    monkeypatch.setattr(services, "DIRECTORY", "/nowhere")
    monkeypatch.setattr(services, "catalog", lambda path="": pytest.fail("read for nothing"))
    services.want(profile(""))
    env = {"A": "1"}
    async with services.beside(env) as got:
        assert got is env


def test_what_a_run_left_in_the_sockets_folder_is_gone(machine):
    """The folder outlives the container, and a service can run code of the change."""
    folder = machine.socket.parent
    (folder / "left").write_text("x")
    (folder / "sub").mkdir()
    (folder / "sub" / "x").write_text("x")
    (folder / "link").symlink_to(machine.home)
    machine.start()
    try:
        until = time.monotonic() + 20
        while not machine.socket.exists() and time.monotonic() < until:
            time.sleep(0.02)
        assert os.listdir(folder) == ["service.sock"]
        assert (machine.home / "serve.py").exists()  # the link went, not what it led to
    finally:
        machine.stop()


def test_a_service_that_never_answers_ends(tmp_path):
    service = Service(tmp_path, ready=[{"command": ["false"]}])
    text = (service.home / "serve.py").read_text()
    (service.home / "serve.py").write_text(text.replace("START_S = 180", "START_S = 1"))
    service.start()
    try:
        assert service.process.wait(timeout=30) != 0
        assert "not ready after 1 s" in service.process.stdout.readline()
        assert not service.socket.exists()
    finally:
        service.stop()


# --- the gates ------------------------------------------------------------------------------------


@pytest.fixture
def repo(tmp_path):
    path = tmp_path / "repo"
    path.mkdir()
    for args in (["init", "-q"], ["config", "user.name", "x"], ["config", "user.email", "x@y.z"]):
        subprocess.run(["git", *args], cwd=path, check=True)

    def commit(checks):
        (path / ".swarm").mkdir(exist_ok=True)
        (path / ".swarm/checks.toml").write_text(textwrap.dedent(checks))
        subprocess.run(["git", "add", "-A"], cwd=path, check=True)
        subprocess.run(["git", "commit", "-qm", "x"], cwd=path, check=True)
        return subprocess.run(["git", "rev-parse", "HEAD"], cwd=path, check=True,
                              capture_output=True, text=True).stdout.strip()  # fmt: skip

    return path, commit


SAYS = """
    [[fast]]
    run = ["sh", "-c", "echo fast=$ECHO"]
    files = ["**"]
    [[types]]
    run = ["sh", "-c", "echo types=$ECHO"]
    [[full]]
    run = ["sh", "-c", "echo full=$ECHO; exit 0"]
    [[full]]
    run = ["sh", "-c", "echo second=$ECHO; exit 0"]
    [services.echo.env]
    ECHO = "{user}@{host}:{port}"
"""


def env():
    return {"PATH": os.environ["PATH"], "HOME": "/tmp"}


async def test_the_full_stage_shares_them_and_the_verify_command_has_new_ones(machine, repo):
    path, commit = repo
    (path / "ask.py").write_text(
        "import os, socket, sys\n"
        "host, port = os.environ['ECHO'].partition('@')[2].split(':')\n"
        "with socket.create_connection((host, int(port))) as s:\n"
        "    print(sys.argv[1], 'was connection', s.recv(9).decode())\n"
    )
    ask = '    [[full]]\n    run = ["python3", "ask.py", "{}"]\n'
    base = commit(ask.format("first") + ask.format("second") + SAYS)
    services.want(None)  # the gate itself asks for what the profile names
    async with running(machine):
        green, out = await sandbox.check_workspace(
            str(path), env(), "python3 ask.py verify", {}, base
        )
    assert green, out
    # the first connection of each is the look whether it is ready
    assert re.findall(r"^(\w+) was connection (\d)", out, re.M) == [
        ("first", "2"), ("second", "3"), ("verify", "2")]  # fmt: skip
    assert re.search(r"^full=u@127\.0\.0\.1:\d+$", out, re.M)
    assert not re.search(r"^(fast|types)=.+$", out, re.M)


async def test_a_red_fast_stage_never_asks_for_a_service(machine, repo):
    path, commit = repo
    base = commit(SAYS.replace("echo fast=$ECHO", "exit 1"))
    (path / "new").write_text("x")
    green, out = await sandbox.check_workspace(str(path), env(), "", {}, base)  # nothing runs
    assert not green and "full" not in out


async def test_every_other_run_of_the_tests_has_its_own(machine, repo, tmp_path):
    path, commit = repo
    base = commit(SAYS + '    [tests]\n    paths = ["t/*"]\n    run = ["sh"]\n')
    (path / "t").mkdir()
    (path / "t/x.sh").write_text('echo "seen=$ECHO"\nexit 1\n')
    work = tmp_path / "work"
    work.mkdir()
    async with running(machine):
        code, out, _ = await sandbox._run_on_base(str(path), env(), base, ["t/x.sh"], str(work))
    assert code == 1 and "seen=u@127.0.0.1:" in out


async def test_the_checks_after_the_gate_have_them_too(machine, repo, tmp_path, monkeypatch):
    """pass-to-pass, whether a test file holds tests, and fail-to-pass: each imports or runs
    the tests, and the profile's services are of the base."""
    path, commit = repo
    (path / "tests").mkdir()
    (path / "tests/test_a.py").write_text(
        "import os\nassert os.environ['ECHO'].startswith('u@')\ndef test_a(): pass\n"
    )
    base = commit(SAYS)
    fresh = []
    talked = services.beside

    @contextlib.asynccontextmanager
    async def counted(env):
        async with talked(env) as out:
            fresh.append(out["ECHO"])
            yield out

    monkeypatch.setattr(services, "beside", counted)
    services.want(None)  # nobody said so yet
    async with running(machine):
        run, timeout = await sandbox._suite(str(path), env(), base)
        assert run[0] == "pytest"
        said = await sandbox.junit_outcomes(str(path), env(), run, timeout, str(tmp_path))
        assert set(said.values()) == {"passed"} and len(fresh) == 1
        files = ["tests/test_a.py", "tests/conftest.py"]
        said = await stack_gate.tests_collected(
            sandbox.tests_collected, files, run, str(path), env(), []
        )
        assert said == (None, [])
        assert len(fresh) == 2
        (path / "tests/test_b.py").write_text(
            "import os\ndef test_b(): assert not os.environ['ECHO'].startswith('u@')\n"
        )
        subprocess.run(["git", "add", "-A"], cwd=path, check=True)
        work = tmp_path / "after"
        work.mkdir()
        plan = await sandbox.prepare_after_gate(str(path), env(), base, str(work), False, "on")
        before = len(fresh)
        reason, fails = await sandbox.run_after_gate(plan, str(work))
        assert (reason, fails) == (None, True) and len(fresh) == before + 1


HOLDER = """
import os, socket, sys, time
if os.fork(): sys.exit()
{setsid}
if os.fork(): sys.exit()
nothing = os.open("/dev/null", os.O_RDWR)
for i in 0, 1, 2: os.dup2(nothing, i)
while True:
    s = socket.socket(socket.AF_UNIX)
    try:
        s.connect(sys.argv[1])
        s.sendall(b'{{"lease": 60}}\\n')
        if b"token" in s.recv(4096):
            time.sleep(60)
    except OSError:
        time.sleep(0.01)
"""


@pytest.mark.parametrize("setsid", ["", "os.setsid()"])
def test_no_gate_leaves_a_program_to_the_next_command(machine, repo, tmp_path, setsid):
    """In a process of its own, as the pull request's sandbox and the sealed gate have it: they
    are not told to give each command its group, as the agents' worker is."""
    path, commit = repo
    (path / "hold.py").write_text(HOLDER.format(setsid=setsid))
    hold = ["python3", "hold.py", str(machine.socket)]
    base = commit(f"[[types]]\nrun = {json.dumps(hold)}\n" + textwrap.dedent(SAYS))
    script = tmp_path / "gate.py"
    script.write_text(
        textwrap.dedent(f"""
        import asyncio, json, sys
        sys.path.insert(0, {ROOT!r})
        from agent import ci_sandbox, sandbox, services
        services.DIRECTORY = {str(tmp_path / "run")!r}
        services.catalog = lambda path="": {{
            "echo": {{"port": {machine.port}, "values": {{"user": "u"}}}}}}
        services.BUSY_S = 4
        ci_sandbox.REPO = {str(path)!r}
        assert not sandbox._OWN_GROUPS.get()
        print(json.dumps(asyncio.run(ci_sandbox.gate({base!r}, {env()!r}))))
    """)
    )

    async def judged():
        async with running(machine):
            process = await asyncio.create_subprocess_exec(
                sys.executable, str(script), stdout=subprocess.PIPE, stderr=subprocess.PIPE
            )
            return await asyncio.wait_for(process.communicate(), 40)

    out, err = asyncio.run(judged())
    said = json.loads(out.splitlines()[-1]) if out else {}
    assert said.get("green") is True, (said, err.decode())


async def test_what_one_candidate_has_for_another_runs_beside_them(machine, repo, tmp_path):
    from agent import candidates

    path, commit = repo
    (path / "test_a.py").write_text("def test_a(): pass\n")
    base = commit(SAYS)
    other = tmp_path / "other"
    shutil.copytree(path, other)
    (other / "test_b.py").write_text(
        "import os\ndef test_b(): assert os.environ['ECHO'].startswith('u@')\n"
    )
    result = types.SimpleNamespace(tokens_spent=0)
    pair = [
        candidates.Candidate(0, True, result=result, repo=str(path), env=env(), base=base,
                             tests=[]),
        candidates.Candidate(1, True, result=result, repo=str(other), env=env(), base=base,
                             tests=["test_b.py"]),
    ]  # fmt: skip
    services.want(None)
    async with running(machine):
        await candidates.cross_test(pair, str(tmp_path))
    assert (pair[0].score, pair[0].tested) == (1, 1)


def entry(path, base, capsys, monkeypatch):
    monkeypatch.setattr(sys, "stdin", types.SimpleNamespace(readline=lambda: "n0nce\n"))
    gate_entry.main(["--repo", str(path), "--base", base])
    line = next(x for x in capsys.readouterr().out.splitlines() if "n0nce" in x)
    return json.loads(line.partition("n0nce ")[2])


def test_the_sealed_gate_is_red_and_says_which(machine, repo, capsys, monkeypatch):
    path, commit = repo
    base = commit(SAYS)
    shutil.rmtree(machine.socket.parent)
    said = entry(path, base, capsys, monkeypatch)
    assert said["green"] is False and "the service echo" in said["output"]
    assert said["unavailable"] is True
    with pytest.raises(services.ServicesUnavailable, match="the service echo"):
        sealed_gate.parse(f"{sealed_gate.MARKER} n0 {json.dumps(said)}\n", "n0")
    del said["unavailable"]
    assert sealed_gate.parse(f"{sealed_gate.MARKER} n0 {json.dumps(said)}\n", "n0")[0] is False


async def test_the_escalation_lane_pushes_nothing_without_them(repo, monkeypatch, tmp_path):
    """No verdict is not a green one: the task fails with the reason, the secret left out."""
    path, commit = repo
    base = commit(SAYS)
    clones = []

    async def clone(workdir, name, *_):
        clones.append(name)
        (path / "new.py").write_text("x = 1\n")
        subprocess.run(["git", "add", "-A"], cwd=path, check=True)
        tree = subprocess.run(["git", "write-tree"], cwd=path, check=True, capture_output=True,
                              text=True).stdout.strip()  # fmt: skip
        return str(path), base, tree

    async def gone(*_, **__):
        raise services.ServicesUnavailable("the service echo is not there (s3cret)")

    monkeypatch.setenv("ESCALATION_GATE", "host")
    monkeypatch.setattr(sandbox, "SANDBOX_WORKDIR", str(tmp_path / "work"))
    monkeypatch.setattr(sandbox, "_lane_git", lambda: "git")
    monkeypatch.setattr(sandbox, "_patched_clone", clone)
    monkeypatch.setattr(sandbox, "check_workspace", gone)
    task = types.SimpleNamespace(task_id="t-1", title="x", branch="feature/x", verify_cmd="",
                                 type="", labels=[])  # fmt: skip
    with pytest.raises(sandbox.PoisonError, match=r"echo is not there \(\*\*\*\)"):
        await sandbox.run_escalated_patch(task, "s3cret", "diff")
    assert clones == ["gate"]  # the clone that pushes is never made


def test_the_sealed_gate_waits_for_half_of_its_time(tmp_path, monkeypatch):
    def words():
        return sealed_gate.command("docker", "n", str(tmp_path), "b" * 40, "", {})

    monkeypatch.setenv("ESCALATION_GATE_TIMEOUT_S", "600")
    monkeypatch.delenv("CHECK_SERVICES", raising=False)
    assert "--services-wait" not in words()
    monkeypatch.setenv("CHECK_SERVICES", "postgres")
    cmd = words()
    assert cmd[cmd.index("--services-wait") + 1] == "300"
    assert cmd.index("--services-wait") > cmd.index("agent.gate_entry")
    monkeypatch.setattr(services, "budget", None)
    monkeypatch.setattr(sys, "stdin", types.SimpleNamespace(readline=lambda: "n0nce\n"))
    gate_entry.main(["--repo", str(tmp_path), "--base", "x", "--services-wait", "300"])
    assert services.budget == 300


async def test_a_time_limit_spent_on_waiting_is_no_verdict(repo, monkeypatch):
    path, commit = repo
    base = commit('[[full]]\nrun = ["sleep", "20"]\n')
    monkeypatch.setattr(ci_sandbox, "REPO", str(path))
    monkeypatch.setattr(ci_sandbox, "GATE_TIMEOUT_S", 1)
    for waited, unknown in ((0.0, False), (61.0, True)):
        monkeypatch.setattr(services, "waited", waited)
        said = await ci_sandbox.gate(base, env())
        assert (said["green"], said["not_checked"]) == (False, unknown), said


async def test_a_pull_request_whose_service_was_not_there_has_no_verdict(
    machine, repo, monkeypatch
):
    path, commit = repo
    base = commit(SAYS)
    monkeypatch.setattr(ci_sandbox, "REPO", str(path))
    async with running(machine):
        said = await ci_sandbox.gate(base, env())
    assert (said["green"], said["not_checked"]) == (True, False), said
    shutil.rmtree(machine.socket.parent)
    said = await ci_sandbox.gate(base, env())
    assert (said["green"], said["not_checked"]) == (False, True) and "service echo" in said[
        "output"
    ]


@pytest.mark.parametrize("extra", [{}, {"not_checked": False}, {"not_checked": True}])
def test_the_checker_says_nothing_about_what_was_not_checked(extra, tmp_path, monkeypatch):
    answer = {
        "green": False,
        "stage": "setup",
        "failed": [],
        "output": "why",
        "stages": {},
        **extra,
    }
    bundle = tmp_path / "bundle"
    bundle.write_bytes(b"x")
    monkeypatch.setattr(ci_checker, "SOCKET", str(tmp_path / "s"))
    with socket.socket(socket.AF_UNIX) as server:
        server.bind(ci_checker.SOCKET)
        server.listen()

        def sandbox_once():
            conn, _ = server.accept()
            with conn:
                got = b""
                while not got.endswith(b"\nx"):
                    got += conn.recv(1 << 16)
                conn.sendall(json.dumps(answer).encode() + b"\n")

        thread = threading.Thread(target=sandbox_once)
        thread.start()
        asked = {"base": "b", "head": "h", "path": str(bundle)}
        if extra.get("not_checked"):
            with pytest.raises(ci_checker.NotChecked, match="why"):
                ci_checker.in_the_sandbox(asked, print)
        else:
            assert ci_checker.in_the_sandbox(asked, print) == answer
        thread.join()


# --- the containers -----------------------------------------------------------------------------


def test_each_service_is_an_image_a_container_and_a_volume():
    compose = yaml.safe_load(read("deploy/compose.services.yaml"))
    stages = re.findall(r"^FROM .* AS (\S+)$", read("deploy/Containerfile.services"), re.M)
    for name, known in CATALOG.items():
        assert name in stages
        it = compose["services"][f"check-{name}"]
        assert it["image"] == f"swarm-check-{name}:dev"
        assert it["network_mode"] == "none" and "networks" not in it and "ports" not in it
        assert it["read_only"] is True and it["cap_drop"] == ["ALL"]
        # what process 1 needs to start the service as one user and go on as another, and gives up
        assert it["cap_add"] == ["SETGID", "SETUID"] and "user" not in it and "init" not in it
        assert it["security_opt"] == ["no-new-privileges=true"]
        assert it["volumes"] == [f"check-{name}:/run/service"] and it["restart"] == "unless-stopped"
        assert it["profiles"] == ["checks"] and it["pids_limit"] and it["mem_limit"]
        assert f"check-{name}" in compose["volumes"]
        assert known["what"] and known["port"] and known["run"] and known["ready"]
        services.parse({name: {}})  # its own settings name what it says
    assert {n for n in compose["services"] if n.startswith("check-")} == {
        f"check-{n}" for n in CATALOG
    }


def test_whatever_runs_a_gate_has_the_sockets_and_cannot_write_there():
    compose = yaml.safe_load(read("deploy/compose.services.yaml"))["services"]
    base = yaml.safe_load(read("deploy/compose.yaml"))["services"]
    gates = {n for n, s in base.items() if "AGENT_ROLE" in (s.get("environment") or {})}
    gates.add("gate-sandbox")
    assert {n for n in compose if not n.startswith("check-")} == gates and len(gates) >= 7
    wanted = [f"check-{n}:/run/services/{n}:ro" for n in CATALOG]
    for name in gates:
        assert sorted(compose[name]["volumes"]) == sorted(wanted) and list(compose[name]) == [
            "volumes"
        ]


def test_the_sealed_gate_of_the_escalation_lane_has_the_sockets(tmp_path, monkeypatch):
    def mounts():
        cmd = sealed_gate.command("docker", "n", str(tmp_path), "b" * 40, "", {})
        return [cmd[i + 1] for i, x in enumerate(cmd) if x == "-v" and "check-" in cmd[i + 1]]

    monkeypatch.delenv("CHECK_SERVICES", raising=False)
    assert mounts() == []
    monkeypatch.setenv("CHECK_SERVICES", "postgres, nats")
    assert mounts() == ["deploy_check-postgres:/run/services/postgres:ro",
                        "deploy_check-nats:/run/services/nats:ro"]  # fmt: skip


@pytest.mark.parametrize("value, there", [("", False), ("postgres,nats", True)])
def test_compose_reads_the_file_only_when_services_are_named(value, there):
    run = {**os.environ, "SWARM_DOTENV_IGNORE": os.path.join(ROOT, "deploy", ".env"),
           "CHECK_SERVICES": value}  # fmt: skip
    out = subprocess.run(["make", "-n", "compose", "ARGS=ps"], cwd=ROOT, env=run, check=True,
                         capture_output=True, text=True).stdout  # fmt: skip
    assert ("compose.services.yaml" in out) is there


def test_every_image_is_locked_and_has_its_licence():
    text = read("deploy/Containerfile.services")
    locked = dict(re.findall(r"^(\S+)\t(sha256:\w{64})$", read("deploy/images.lock"), re.M))
    licences = read("conventions/licensing.md")
    stages = set(re.findall(r"^FROM .* AS (\S+)$", text, re.M))
    refs = re.findall(r"^FROM (\S+?)@(sha256:\w{64}) ", text, re.M)
    every = [x for x in re.findall(r"^FROM (\S+)", text, re.M) if x not in stages]
    assert len(refs) == len(every) >= 8  # none without its digest; a further service adds its own
    for ref, digest in refs:
        assert locked[ref] == digest
        assert f"`{ref}@{digest}`" in licences


def test_the_script_knows_the_services_of_the_compose_file():
    said = subprocess.run(["bash", "-c", "sed -n 's/^  check-\\([a-z]*\\):$/\\1/p' "
                           "deploy/compose.services.yaml | sort -u"], cwd=ROOT, check=True,
                          capture_output=True, text=True).stdout.split()  # fmt: skip
    assert said == sorted(CATALOG)
    with open(os.path.join(ROOT, "conventions/extensions.d/lane-d.toml"), "rb") as f:
        kinds = {e["kind"] for e in tomllib.load(f)["extension"]}
    assert "check-service" in kinds


def test_the_images_own_volume_is_no_place_to_leave_something():
    """pgvector's image declares one: Docker would make a volume that outlives the container."""
    it = yaml.safe_load(read("deploy/compose.services.yaml"))["services"]["check-postgres"]
    assert [t for t in it["tmpfs"] if t.startswith("/var/lib/postgresql/data:")] == [
        "/var/lib/postgresql/data:size=4k,mode=0555"]  # fmt: skip
    assert "rm -f -v " in read("scripts/services.sh")


def test_a_build_that_fails_takes_no_service_away(tmp_path):
    log = tmp_path / "log"
    stub = tmp_path / "docker"
    stub.write_text(f"""#!/bin/sh
echo "$*" >> {log}
case "$1" in ps) echo c0ffee ;; build) exit 1 ;; esac
""")
    stub.chmod(0o755)
    run = {**os.environ, "RUNTIME": str(stub), "SWARM_LOG_DIR": str(tmp_path)}
    done = subprocess.run(["bash", "scripts/services.sh", "up", "nats"], cwd=ROOT, env=run,
                          capture_output=True, text=True)  # fmt: skip
    said = log.read_text()
    assert done.returncode and "build " in said and "rm " not in said, said + done.stderr
    subprocess.run(["bash", "scripts/services.sh", "down"], cwd=ROOT, env=run, check=True)
    assert log.read_text().count("rm -f -v c0ffee") == len(CATALOG)


# --- process 1 of a service's container ---------------------------------------------------------


@pytest.fixture
def one(tmp_path, monkeypatch):
    monkeypatch.setenv("SERVICE_ONE_USER", "1")
    return module("deploy/services/serve.py")


def test_short_lives_in_a_row_are_followed_by_a_long_one(one, tmp_path, monkeypatch):
    slept = []
    monkeypatch.setattr(one.time, "sleep", slept.append)
    folder = tmp_path / "run"
    folder.mkdir()
    for lived, expected in ((1, 0), (1, 0), (1, 0), (1, 0), (2, 1), (1, 1), (60, 1), (1, 1)):
        (folder / "left").mkdir()  # and nothing else stays
        shorts = one.empty(str(folder))
        assert not list(folder.iterdir())
        one.rest(str(folder), shorts, lived)
        assert len(slept) == expected
    assert slept == [one.SHORT_S + 0.5 - 2]


def test_the_guard_steps_down_before_anybody_can_talk_to_it(one, tmp_path, monkeypatch):
    said = []
    for name in ("empty", "start", "step_down", "not_dumpable"):
        monkeypatch.setattr(one, name, lambda *_, name=name: said.append(name))

    async def serve(service, process):
        said.append("serve")
        raise SystemExit(0)  # what follows is its container's end

    monkeypatch.setattr(one, "serve", serve)
    monkeypatch.setattr(one.signal, "signal", lambda *_: None)
    with pytest.raises(SystemExit):
        one.main(["serve.py", "nats"])
    assert said == ["empty", "start", "step_down", "not_dumpable", "serve"]


def test_what_a_service_prints_is_passed_on_to_a_limit(one, tmp_path):
    code = f"import sys\nfor i in range(100): print('x' * {one.OUTPUT // 10})\nprint('done')"
    script = tmp_path / "x.py"
    script.write_text(
        f"import importlib.util, subprocess, sys\n"
        f"spec = importlib.util.spec_from_file_location('s', {one.__file__!r})\n"
        f"s = importlib.util.module_from_spec(spec); spec.loader.exec_module(s)\n"
        f"p = subprocess.Popen([sys.executable, '-c', {code!r}], stdout=subprocess.PIPE)\n"
        f"s.pass_on(p.stdout)\nassert p.wait() == 0\n"
    )
    out = subprocess.run([sys.executable, str(script)], check=True, capture_output=True, env=env())
    assert len(out.stdout) == one.OUTPUT


def test_the_service_is_another_user_than_what_guards_it(tmp_path):
    """Root only may choose; how it is in the container: scripts/lane_d_proofs.sh services."""
    if os.geteuid() != 0:
        pytest.skip("root only")
    code = (
        "import json, os, runpy, subprocess, sys\n"
        f"s = runpy.run_path({os.path.join(ROOT, 'deploy/services/serve.py')!r})\n"
        "ids = lambda: [os.getresuid(), os.getresgid(), os.getgroups()]\n"
        "ask = [sys.executable, '-Sc', 'import json, os; print(json.dumps("
        "[os.getresuid(), os.getresgid(), os.getgroups()]))']\n"
        "it = json.loads(subprocess.check_output(ask, cwd='/', **s['as_service']()))\n"
        "s['step_down']()\n"
        "s['not_dumpable']()\n"
        "caps = [x for x in open('/proc/self/status') if x.startswith('CapEff')]\n"
        "print(json.dumps([it, ids(), caps[0].split()[1]]))\n"
        "import ctypes\nassert ctypes.CDLL(None).prctl(3) == 0\n"
    )
    python = shutil.which("python3", path="/usr/bin:/bin") or sys.executable
    done = subprocess.run([python, "-c", code.replace("sys.executable", repr(python))], cwd="/",
                          capture_output=True, text=True, env=env())  # fmt: skip
    assert done.returncode == 0, done.stderr
    it, me, caps = json.loads(done.stdout)
    assert it == [[10001] * 3, [10001] * 3, []] and me == [[10002] * 3, [10002] * 3, []]
    assert int(caps, 16) == 0


def test_a_repository_without_services_after_one_with_some_leaves_none_chosen(tmp_path):
    """`CHECK_SERVICES= # make start` is the value "# make start" for compose, and the next
    `make start` ended there (seen)."""
    for name in ("product_lib.sh", "services_lib.sh", "dotenv_value.sh"):
        (tmp_path / "scripts").mkdir(exist_ok=True)
        shutil.copy(os.path.join(ROOT, "scripts", name), tmp_path / "scripts")
    (tmp_path / "deploy").mkdir()
    keep = """. scripts/product_lib.sh; . scripts/services_lib.sh
        CHECK_SERVICES="$1"; keep_services; unset CHECK_SERVICES
        echo "$(chosen CHECK_SERVICES)|$(ours CHECK_SERVICES && echo ours)"; cat deploy/.env"""
    said = []
    for chosen in ("", "postgres,nats", "", ""):
        run = ["bash", "-c", keep, "_", chosen]
        done = subprocess.run(run, cwd=tmp_path, capture_output=True, text=True)
        said.append(done.stdout.splitlines())
    assert said[0][0] == "|ours"  # a machine that never had any gets no line
    assert said[1] == ["postgres,nats|ours", "CHECK_SERVICES=postgres,nats # make start"]
    assert said[2] == said[3] == ["|ours", 'CHECK_SERVICES="" # make start']
