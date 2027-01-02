# ruff: noqa: E501, F811 - fixtures are imported, then requested by name
"""PHC-fit round, A2: a model server on another machine. ssh is a stand-in here; on the real
one: docs/loop/lane-a/evidence.tsv, `A2 a task on a model server behind a tunnel`."""

import asyncio
import contextlib
import http.client
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
import types
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from agent import agent_worker, model_there, put_back, sandbox
from tests.swarm_fixtures import scripted  # noqa: F401
from tests.test_lane_a_models import BY_NAME, SHIPPED, machine  # noqa: F401
from tests.test_p1_commands import ROOT
from tests.test_q0_scripted_engine import Budget
from tests.test_r12_delivery import new_task, pool  # noqa: F401
from tests.test_r19_agent_limits import compose_cli

# as ssh -L does: it takes a connection here at once, and closes it when nobody is there
SSH = r"""#!PYTHON
import os, socket, sys, threading, time
here = os.environ["WAY"]
open(f"{here}/asked", "a").write("\x1f".join(sys.argv[1:]) + "\n")
if os.path.exists(f"{here}/refused"):
    sys.exit("swarm@far: Permission denied (publickey).")
_, port, _, far = sys.argv[sys.argv.index("-L") + 1].split(":")
s = socket.socket(); s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
s.bind(("127.0.0.1", int(port))); s.listen(9)
open(f"{here}/pid", "w").write(str(os.getpid()))
def copy(a, b):
    try:
        while data := a.recv(65536): b.sendall(data)
    except OSError: pass
    for x in (a, b):
        try: x.shutdown(socket.SHUT_RDWR)
        except OSError: pass
while True:
    c, _ = s.accept()
    try: far_end = socket.create_connection(("127.0.0.1", int(open(f"{here}/far").read())))
    except OSError: c.close(); continue
    for pair in ((c, far_end), (far_end, c)): threading.Thread(target=copy, args=pair, daemon=True).start()
"""


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def far():
    """The model server on the other machine."""
    seen = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            seen.append((self.path, self.headers["Host"]))
            body = b'{"version":"far"}'
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield types.SimpleNamespace(port=server.server_port, seen=seen)
    server.shutdown()


@pytest.fixture
def tunnel(tmp_path, far):
    """deploy/model_tunnel.py as its container runs it."""
    ssh = tmp_path / "ssh"
    ssh.write_text(SSH.replace("PYTHON", sys.executable))
    ssh.chmod(0o755)
    (tmp_path / "far").write_text(str(far.port))
    listens, state = free_port(), tmp_path / "state"
    env = {"PATH": f"{tmp_path}:{os.environ['PATH']}", "WAY": str(tmp_path), "MODEL_SSH": "swarm@far:2200",
           "MODEL_SERVER_PORT": "11434", "TUNNEL_PORT": str(free_port()), "TUNNEL_STATE": str(state),
           "LISTEN_PORT": str(listens), "MODEL_HOLD_S": "20"}  # fmt: skip
    run = subprocess.Popen([sys.executable, "-I", f"{ROOT}/deploy/model_tunnel.py"], env=env)

    def says(word, seconds=25):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            with contextlib.suppress(OSError):
                if word in state.read_text():
                    return state.read_text().strip()
            time.sleep(0.05)
        raise AssertionError(f"not {word!r} but {state.read_text()!r}")

    def get(path="/api/version", timeout=25):
        c = http.client.HTTPConnection("127.0.0.1", listens, timeout=timeout)
        c.request("GET", path, headers={"Host": "ollama:11434"})
        answer = c.getresponse()
        return answer.status, answer.read().decode()

    yield types.SimpleNamespace(says=says, get=get, dir=tmp_path, env=env, run=run)
    run.terminate()
    run.wait(20)


def test_the_tunnel_forwards_one_port_and_nothing_else(tunnel, far):
    assert tunnel.says("up") == "up"
    assert tunnel.get() == (200, '{"version":"far"}')
    assert far.seen[-1] == ("/api/version", "localhost")  # Ollama refuses another Host
    words = (tunnel.dir / "asked").read_text().splitlines()[0].split("\x1f")
    assert words[-2:] == ["--", "swarm@far"] and words[words.index("-p") + 1] == "2200"
    assert words[words.index("-L") + 1] == f"127.0.0.1:{tunnel.env['TUNNEL_PORT']}:127.0.0.1:11434"
    for option in ("BatchMode=yes", "ExitOnForwardFailure=yes", "ServerAliveInterval=15",
                   "StrictHostKeyChecking=accept-new", "ForwardAgent=no"):  # fmt: skip
        assert option in words
    assert "-F" in words and words[words.index("-F") + 1] == "/dev/null" and "-N" in words


def test_a_request_waits_for_a_tunnel_that_broke(tunnel):
    tunnel.says("up")
    os.kill(int((tunnel.dir / "pid").read_text()), signal.SIGKILL)
    assert re.match(r"down since \d\d:\d\d:\d\d UTC: ", tunnel.says("down"))
    begun = time.monotonic()
    assert tunnel.get()[0] == 200  # it came back meanwhile
    assert 0.3 < time.monotonic() - begun < 20
    assert tunnel.says("up") == "up"


def test_since_when_is_the_first_moment_and_not_the_last_try(tunnel):
    """And a try that takes long is no sign-in: ssh does not hold its end here yet."""
    tunnel.says("up")
    ssh = tunnel.dir / "ssh"
    ssh.write_text(
        "#!/bin/sh\nsleep 7\necho 'ssh: connect to host far port 22: timed out' >&2\nexit 255\n"
    )
    os.kill(int((tunnel.dir / "pid").read_text()), signal.SIGKILL)
    first = tunnel.says("down").split(" UTC")[0]
    end = time.monotonic() + 9
    while time.monotonic() < end:
        assert "signed in" not in (tunnel.dir / "state").read_text()
        time.sleep(0.2)
    assert tunnel.says("timed out").startswith(first)


def test_why_it_is_down_is_said(tunnel):
    tunnel.says("up")
    (tunnel.dir / "refused").touch()
    os.kill(int((tunnel.dir / "pid").read_text()), signal.SIGKILL)
    assert "Permission denied (publickey)" in tunnel.says("Permission")
    (tunnel.dir / "far").write_text(str(free_port()))  # nobody listens there
    (tunnel.dir / "refused").unlink()
    assert "nothing answers on port 11434 of that machine" in tunnel.says("nothing answers", 60)


def test_the_tunnel_ends_with_its_container(tunnel):
    tunnel.says("up")
    pid = int((tunnel.dir / "pid").read_text())
    tunnel.run.terminate()
    tunnel.run.wait(20)
    end = time.monotonic() + 10
    while time.monotonic() < end:
        with contextlib.suppress(ProcessLookupError):
            os.kill(pid, 0)
            time.sleep(0.1)
            continue
        return
    raise AssertionError("ssh goes on")


# --- the containers -----------------------------------------------------------------------


def rendered(**env):
    cli = compose_cli()
    files = subprocess.run(["bash", "scripts/runtime_inputs.sh", "compose"], cwd=ROOT, text=True,
                           capture_output=True, check=True,
                           env={"PATH": os.environ["PATH"], "SWARM_DOTENV_IGNORE": f"{ROOT}/deploy/.env"} | env)  # fmt: skip
    out = subprocess.run([cli, "compose", "-f", "deploy/compose.yaml", *files.stdout.split(), "--profile", "swarm",
                          "config", "--format", "json"], cwd=ROOT, text=True, capture_output=True,
                         env={"PATH": os.environ["PATH"], "HOME": "/root"} | env)  # fmt: skip
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)["services"]


def test_the_service_holds_the_tunnel_and_opens_no_port_to_a_network():
    remote = rendered(MODEL_SERVER="remote", MODEL_SSH="me@far", OLLAMA_CONTEXT_LENGTH="16384")
    plain = rendered()
    ollama = remote["ollama"]
    assert ollama["image"] == "swarm-tunnel:dev" and ollama["read_only"] is True
    assert ollama["user"] == "65534:65534" and ollama["cap_drop"] == ["ALL"]
    assert [p["host_ip"] for p in ollama["ports"]] == ["127.0.0.1"]
    assert [(v["type"], v["target"]) for v in ollama["volumes"]] == [("volume", "/ssh")]
    assert set(ollama["environment"]) == {"MODEL_SSH", "MODEL_SERVER_PORT", "MODEL_HOLD_S"}
    for name in plain:  # nobody else learns of the other machine, or gets the key
        if name != "ollama":
            assert remote[name] == plain[name], name


# --- the setup ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    "target", ["", "far", "me@far -oProxyCommand=x", "-x@far", "me@far:x", "me@far;id"]
)
def test_an_address_is_an_address(machine, target):
    copy(machine)
    r = subprocess.run(["bash", "scripts/model_remote.sh", "prepare"], cwd=machine.dir, text=True,
                       env=machine.env | {"MODEL_SSH": target}, capture_output=True)  # fmt: skip
    assert r.returncode == 1 and "MODEL_SSH" in r.stderr
    assert "ssh " not in machine.calls()


def copy(machine):
    shutil.copy2(f"{ROOT}/scripts/model_remote.sh", machine.dir / "scripts")


FAR = "0, NVIDIA Far Card, 49152, 48500\n\n131000000 kB\n32\n"


def answers(machine, look=FAR, rc=0):
    """The tunnel's image: ssh there says `look`, ssh-keygen makes a key."""
    docker = (machine.stub / "docker").read_text()
    (machine.stub / "look").write_text(look)
    more = f"""case "$*" in
  *"--entrypoint ssh swarm-tunnel:dev"*) echo "$*" >> "$STUB/calls"; cat "$STUB/look"{" >&2" if rc else ""}; exit {rc} ;;
  *"--entrypoint ssh-keygen swarm-tunnel:dev"*) echo "ssh-ed25519 AAAApublic swarm-model"; exit 0 ;;
  *"--entrypoint sh swarm-tunnel:dev"*ssh-keygen*) echo "PRIVATE KEY"; exit 0 ;;
  "exec "*"cat /tmp/tunnel") cat "$STUB/tunnel"; exit 0 ;;
esac
"""
    (machine.stub / "docker").write_text(docker.replace("#!/bin/bash\n", "#!/bin/bash\n" + more, 1))
    copy(machine)


REMOTE = {"MODEL_SERVER": "remote", "MODEL_SSH": "me@far"}


def test_start_measures_that_machine_and_chooses_for_it(machine):
    answers(machine)
    tag = "maxwell1500/ornith-35b:Q8_0"
    machine.serves({tag: "x", "all-minilm:latest": "y"}, "on-pull")
    said = machine.starts(**REMOTE)
    assert "me@far lets the tunnel in" in said and "choice: ornith-35b-q8" in said
    text = machine.env_file()
    for line in (
        "MODEL_SERVER=remote",
        "MODEL_SSH=me@far",
        "MODEL_WAIT=1",
        f"AIDER_MODEL=ollama/{tag}",
    ):
        assert f"{line} # make start\n" in text
    assert "MODEL_SSH_KEY" not in text
    key = machine.dir / "deploy/.secrets/model-ssh/key"
    assert key.read_text() == "PRIVATE KEY\n" and key.stat().st_mode & 0o777 == 0o600
    assert "PRIVATE" not in machine.calls() + said
    assert machine.pulled()[0] == tag  # it goes to that machine: the model server's own API
    out = machine.make("doctor").stdout
    assert (
        "NVIDIA Far Card, 49152 MiB, 48500 free; me@far has 32 processors, 127929 MiB of memory"
        in out
    )
    ignored = subprocess.run(
        ["git", "check-ignore", "-q", "deploy/.secrets/model-ssh/key"], cwd=ROOT
    )
    assert ignored.returncode == 0


def test_the_line_for_the_other_machine_allows_two_things(machine):
    answers(machine, look="Permission denied (publickey).\n", rc=255)
    r = machine.make("start", HOSTPORTS="0", **REMOTE)
    assert r.returncode != 0
    [line] = [x for x in r.stderr.splitlines() if "ssh-ed25519" in x]
    assert line.startswith('restrict,port-forwarding,permitopen="127.0.0.1:11434",permitlisten="')
    assert line.endswith('" ssh-ed25519 AAAApublic swarm-model')
    # `port-forwarding` alone gives `ssh -R` back, and permitopen is of -L only
    assert 'permitlisten="127.0.0.1:1"' in line
    assert re.search(r'command="((?:[^"\\]|\\")*)" ssh-ed25519', line)  # sshd(8): \" within


@pytest.mark.parametrize("name", [
    "x\t1\tn[$(touch PWNED)0]", "x\x1b]0;title\x07", "$(touch PWNED)", "a[$(touch PWNED)]",
])  # fmt: skip
def test_what_the_other_machine_says_is_never_run(machine, name):
    pwned = machine.tmp / "pwned"
    evil = name.replace("PWNED", str(pwned))
    answers(machine, look=f"0, {evil}, 49152, 48500\n1, y, n[$(touch {pwned})0], $(touch {pwned})\nLinux\n"
            f"131000000 kB\nn[$(touch {pwned})0]\n16\n")  # fmt: skip
    (machine.dir / "deploy/.secrets/model-ssh").mkdir()
    (machine.dir / "deploy/.secrets/model-ssh/key").write_text("k")
    out = machine.make("doctor", **REMOTE).stdout
    assert "choice: ornith-35b-q8" in out and "me@far has 16 processors" in out
    assert "\x1b" not in out and "\x07" not in out and "\t" not in out
    subprocess.run(["bash", "scripts/models.sh", "list"], cwd=machine.dir, env=machine.env | REMOTE)
    assert not pwned.exists()


def test_a_mac_there_is_a_mac(machine):
    answers(machine, look="Darwin\n68719476736\n12\n")
    (machine.dir / "deploy/.secrets/model-ssh").mkdir()
    (machine.dir / "deploy/.secrets/model-ssh/key").write_text("k")
    assert "choice: ornith-35b-q8" in machine.make("doctor", **REMOTE).stdout


def test_a_choice_for_another_machine_is_made_anew(machine):
    answers(machine)
    tag = "maxwell1500/ornith-35b:Q8_0"
    machine.serves({tag: "x", SHIPPED: "x", "all-minilm:latest": "y"})
    machine.starts(**REMOTE)
    assert "remote=me@far" in (machine.dir / "deploy/.local/speed").read_text()
    (machine.stub / "look").write_text("0, Small, 8192, 8000\nLinux\n1 kB\n4\n")
    said = machine.starts(MODEL_SSH="me@small")
    assert "chosen for another machine" in said and "choice: ornith-9b " in said
    assert "remote=me@small" in (machine.dir / "deploy/.local/speed").read_text()
    machine.starts(MODEL_SERVER="container")
    text = machine.env_file()
    assert "MODEL_WAIT" not in text and "AIDER_MODEL" not in text
    assert "OLLAMA_CONTEXT_LENGTH=16384" in text
    machine.starts(**REMOTE, AIDER_MODEL=f"ollama/{tag}")  # typed: a person's
    machine.starts(MODEL_SERVER="container")
    assert f"AIDER_MODEL=ollama/{tag}" in machine.env_file()


def test_the_disk_of_the_other_machine_is_not_this_one(machine):
    answers(machine)
    tag = BY_NAME["ornith-35b-q8"]["tag"]
    machine.tool("df", "printf 'x\\nfs 1 1 9000000 1%% /\\n'")
    machine.serves({tag: BY_NAME["ornith-35b-q8"]["digest"]}, "on-pull")
    (machine.dir / "deploy/.secrets/model-ssh").mkdir()
    (machine.dir / "deploy/.secrets/model-ssh/key").write_text("k")
    r = machine.make("model-use", "NAME=ornith-35b-q8", **REMOTE)
    assert r.returncode == 0 and machine.pulled() == [tag], r.stderr


def test_ones_own_key_and_the_made_one_are_not_mixed_up(machine):
    answers(machine)
    keys, own = machine.dir / "deploy/.secrets/model-ssh", machine.tmp / "own"
    own.write_text("OWN\n")
    prepare = ["bash", "scripts/model_remote.sh", "prepare"]
    for given, key, ours in (
        (None, "PRIVATE KEY\n", True),
        (own, "OWN\n", False),
        (None, "PRIVATE KEY\n", True),
    ):
        env = machine.env | REMOTE | ({"MODEL_SSH_KEY": str(given)} if given else {})
        subprocess.run(prepare, cwd=machine.dir, env=env, check=True)
        assert (keys / "key").read_text() == key and (keys / "ours").exists() is ours


@pytest.mark.parametrize("why, line", [
    ("Permission denied (publickey).", "authorized_keys"),
    ("Host key verification failed.", "model_remote.sh forget"),
    ("ssh: connect to host far port 22: No route to host", ""),
])  # fmt: skip
def test_the_advice_is_for_the_reason(machine, why, line):
    answers(machine, look=why + "\n", rc=255)
    (machine.dir / "deploy/.local/logs").mkdir(parents=True, exist_ok=True)
    r = subprocess.run(["bash", "scripts/model_remote.sh", "prepare"], cwd=machine.dir, text=True,
                       env=machine.env | REMOTE, capture_output=True)  # fmt: skip
    assert r.returncode == 1 and why in r.stderr
    assert (line in r.stderr) if line else r.stderr.count("\n") == 1, r.stderr


def test_a_report_does_not_name_the_other_machine():
    text = open(f"{ROOT}/scripts/report.sh").read()
    names = text[text.index("names() {") : text.index("names | awk")]
    said = subprocess.run(["bash", "-c", "here=/x HOME=/h; other_checkout() { :; }; ours() { false; }; all_repos() { :; }; LOCAL=/none\n"
                           "chosen() { [ $1 = MODEL_SSH ] && echo alice@gpu.corp.example:22; }\n" + names + "names"],
                          capture_output=True, text=True).stdout  # fmt: skip
    for name in ("alice@gpu.corp.example:22", "alice@gpu.corp.example", "gpu.corp.example"):
        assert f"{name}\t[#4]\n" in said
    assert "alice\t[#2]\n" in said


def test_vllm_there_is_asked_for_its_own_name(machine):
    answers(machine)
    with open(machine.stub / "curl") as f:
        curl = f.read()
    (machine.stub / "curl").write_text(curl.replace(
        "  */api/tags)", '  */v1/models) echo \'{"data":[{"id":"Ornith-1.0-35B"}]}\' ;;\n  */api/tags) exit 22 ;;\n  */never)', 1))  # fmt: skip
    env = REMOTE | {"MODEL_SERVER_PORT": "8000"}
    machine.starts(AIDER_MODEL="openai/Ornith-1.0-35B", **env)
    assert machine.pulled() == []
    r = machine.make("start", HOSTPORTS="0", AIDER_MODEL="openai/other", **env)
    assert r.returncode != 0 and "me@far does not serve other: Ornith-1.0-35B" in r.stderr


def test_status_and_doctor_say_that_the_tunnel_is_down(machine):
    answers(machine, look="ssh: connect to host far port 22: No route to host\n", rc=255)
    (machine.dir / "deploy/.secrets/model-ssh").mkdir()
    (machine.dir / "deploy/.secrets/model-ssh/key").write_text("k")
    (machine.stub / "tunnel").write_text("down since 10:00:00 UTC: No route to host\n")
    machine.state("up postgres\nup openbao\nup forgejo\nup ollama\n")
    out = machine.make("status", **REMOTE).stdout
    assert (
        "tunnel   to me@far is down since 10:00:00 UTC: No route to host — tasks wait until it is back"
        in out
    )
    out = machine.make("doctor", **REMOTE).stdout
    assert "missing  the machine with the model does not answer: ssh: connect to host far" in out
    (machine.stub / "tunnel").write_text("up\n")
    assert "tunnel   to me@far is up" in machine.make("status", **REMOTE).stdout


# --- tasks wait ---------------------------------------------------------------------------


async def test_nobody_is_asked_unless_it_is_switched_on(monkeypatch):
    monkeypatch.setattr(model_there, "_why_away", lambda: pytest.fail("asked"))
    monkeypatch.delenv("MODEL_WAIT", raising=False)
    await model_there.wait()
    await model_there.judged_only_when_there()


async def test_one_late_answer_takes_nobodys_work_away(monkeypatch):
    monkeypatch.setenv("MODEL_WAIT", "1")
    monkeypatch.setattr(model_there, "LOOK_S", 0.01)
    looks = iter(["late", ""])
    monkeypatch.setattr(model_there, "_why_away", lambda: next(looks))
    await model_there.judged_only_when_there()


async def test_a_run_whose_limit_an_outage_used_up_is_given_back(monkeypatch):
    monkeypatch.setenv("MODEL_WAIT", "1")
    monkeypatch.setattr(model_there, "LOOK_S", 0.05)
    monkeypatch.setattr(model_there, "ANSWER_S", 0)
    monkeypatch.setattr(model_there, "SHORT_S", 0.2)
    begun = time.monotonic()
    monkeypatch.setattr(model_there, "_why_away",
                        lambda: "away" if 0.1 < time.monotonic() - begun < 0.6 else "")  # fmt: skip
    async with model_there.watched() as seen:
        await asyncio.sleep(0.9)
    assert 0.2 < seen.away_s < 0.8
    with pytest.raises(model_there.ModelAway, match="which its time limit then ended"):
        await model_there.judged_only_when_there(seen, timed_out=True)
    await model_there.judged_only_when_there(seen)  # any other end is judged


async def test_the_time_of_a_lost_run_does_not_count(monkeypatch):
    """Else enough outages end a task with `wall clock exceeded`."""
    added = []

    async def add(task_id, seconds):
        added.append(seconds)

    async def worked(task_id):
        return 0.0

    async def lost(*a, **kw):
        await asyncio.sleep(0.05)
        raise error

    class Breaker:
        def __init__(self, *a):
            pass

        async def check(self, now):
            pass

    monkeypatch.setenv("MODEL_TURNS", "1")
    monkeypatch.setattr(agent_worker.model_turns, "add_worked", add)
    monkeypatch.setattr(agent_worker.model_turns, "worked", worked)
    monkeypatch.setattr(agent_worker, "CircuitBreaker", Breaker)
    monkeypatch.setattr(agent_worker, "handle_task", lost)
    source = open(f"{ROOT}/agent/agent_worker.py").read()
    part = source[
        source.index("        # P1: the wall clock counts the work") : source.index(
            "    with own_process_groups():  # the step"
        )
    ]
    code = "async def step(task, pool, budget, heartbeat):\n" + "\n".join(
        x[4:] for x in part.splitlines()
    )
    space = dict(vars(agent_worker))
    exec(code, space)  # noqa: S102 - the step as it stands in the worker
    for error, counts in ((model_there.ModelAway("x"), False), (RuntimeError("x"), True)):
        with pytest.raises(type(error)):
            await space["step"](new_task(), None, None, None)
        assert (added[-1] > 0) is counts


def test_the_agents_of_the_api_tier_ask_the_gateway_and_never_wait():
    import yaml

    with open(f"{ROOT}/deploy/compose.api-tier.yaml") as f:
        services = yaml.safe_load(f.read().replace("!reset null", "null"))["services"]
    assert {s["environment"]["MODEL_WAIT"] for s in services.values()} == {"0"}


def test_the_graph_waits_as_the_agents_do():
    source = open(f"{ROOT}/agent/orchestrator_langgraph.py").read()
    loop = source[source.rindex("    while True:") :]
    assert loop.index("await model_there.wait()") < loop.index("sub.fetch(")


async def test_no_task_is_taken_while_the_model_server_is_away(monkeypatch, caplog):
    monkeypatch.setenv("MODEL_WAIT", "1")
    monkeypatch.setattr(model_there, "LOOK_S", 0.01)
    looks = iter(["it does not answer"] * 3 + [""])
    monkeypatch.setattr(model_there, "_why_away", lambda: next(looks))
    caplog.set_level("INFO")
    await model_there.wait()
    assert next(looks, None) is None
    assert caplog.text.count("no task is taken: it does not answer") == 1  # once, not each time
    source = open(f"{ROOT}/agent/agent_worker.py").read()
    loop = source[source.index("while True:  # event-driven pull") :]
    assert loop.index("await model_there.wait()") < loop.index("sub.fetch(")


@pytest.mark.parametrize(
    "model, path", [("ollama/x:1", "/api/version"), ("openai/x", "/v1/models")]
)
def test_what_is_asked_is_the_engines_own_server(monkeypatch, far, model, path):
    monkeypatch.setattr(sandbox, "MODEL", model)
    monkeypatch.setenv("OLLAMA_API_BASE", f"http://127.0.0.1:{far.port}")
    monkeypatch.setenv("OPENAI_API_BASE", f"http://127.0.0.1:{far.port}/v1")
    assert model_there._why_away() == "" and far.seen[-1][0] == path
    monkeypatch.setenv("OLLAMA_API_BASE", f"http://127.0.0.1:{free_port()}")
    monkeypatch.setenv("OPENAI_API_BASE", os.environ["OLLAMA_API_BASE"])
    assert "does not answer (ConnectionError)" in model_there._why_away()


@pytest.mark.parametrize("ends", ["in peace", "in an error", "at its limit"])
async def test_an_engine_that_lost_its_model_is_not_judged(monkeypatch, scripted, ends):
    """aider ends in peace after its last retry, and has changed nothing: red, before."""
    real = sandbox._run

    async def run(cmd, cwd, env, *a, **kw):
        if "aider" not in str(cmd[0]):
            return await real(cmd, cwd, env, *a, **kw)
        if ends == "in an error":
            raise RuntimeError("aider exited 1")
        if ends == "at its limit":
            raise TimeoutError("4200 s")
        return 0, "litellm.APIConnectionError"

    monkeypatch.setattr(sandbox, "_run", run)
    monkeypatch.setenv("MODEL_WAIT", "1")
    monkeypatch.setattr(model_there, "_why_away", lambda: "no answer")
    with pytest.raises(model_there.ModelAway, match="went away during the work: no answer"):
        await sandbox.run_sandboxed_aider(new_task(), "", budget=Budget())


async def test_its_task_goes_back_as_it_was(pool, monkeypatch):
    task = new_task(repo="swarm/other", queue="other")
    tid = uuid.UUID(task.task_id)
    await pool.execute(
        "INSERT INTO tasks(task_id, role, status, claimed_by, title, branch, budget_tokens, payload) "
        "VALUES($1, 'backend', 'claimed', $2, 't', 'feature/x', 1, $3)",
        tid, agent_worker.WORKER_ID, task.SerializeToString())  # fmt: skip
    undone, acked = [], []

    class Counts:
        async def decr(self, key):
            undone.append(key)

    async def ack():
        acked.append(1)

    async def quiet(*a, **kw):
        pass

    monkeypatch.setattr(put_back, "client", Counts)
    monkeypatch.setattr(agent_worker, "trace", quiet)
    m = types.SimpleNamespace(data=task.SerializeToString(), ack=ack)
    assert await model_there.ModelAway("away").put_back(pool, m, task, None) == "given-back"
    row = await pool.fetchrow(
        "SELECT status, claimed_by, last_error, attempt FROM tasks WHERE task_id=$1", tid
    )
    assert tuple(row) == ("pending", None, "away", 0)
    [sent] = await pool.fetch("SELECT subject, payload FROM outbox")
    assert sent["subject"] == "swarm.tasks.repo.other.backend" and sent["payload"] == m.data
    assert acked and undone == [f"attempts:{task.task_id}"]


def test_the_engines_lanes_give_back_the_same_way():
    from agent.hosted import flow

    assert issubclass(flow.GivenBack, put_back.PutBack)
    assert flow.GivenBack("x\0", True).lasting and str(flow.GivenBack("x\0")) == "x"


def test_every_look_for_secrets_goes_into_the_folders(tmp_path, monkeypatch):
    """deploy/.secrets had files alone before: `make conformance` stopped at the folder."""
    from scripts import conformance

    keys = tmp_path / "deploy/.secrets/model-ssh"
    keys.mkdir(parents=True)
    kind = "PRIVATE KEY"  # not beside its header here: the hooks look for that
    (keys / "key").write_text(f"-----BEGIN OPENSSH {kind}-----\nc2VjcmV0LWtleQ\n-----END\n")
    (keys / "key.pub").write_text("ssh-ed25519 AAAAthepublichalf swarm-model\n")
    (keys.parent / "a.token").write_text("a-token-of-somebody\n")
    (keys.parent / "b.env").write_text("SOME_TOKEN=another-one\n")
    monkeypatch.setattr(conformance, "ROOT", str(tmp_path))
    wanted = {"c2VjcmV0LWtleQ", "a-token-of-somebody", "another-one"}
    assert wanted <= set(conformance.secrets())
    assert not {"AAAAthepublichalf", "PRIVATE", "SOME_TOKEN=another-one"} & set(
        conformance.secrets()
    )
    for name in ("selftest", "walkthrough", "product_check"):
        text = open(f"{ROOT}/scripts/{name}.sh").read()
        assert re.search(r"find .*deploy/\.secrets\"? -type f ! -name '\*\.pub'", text), name
