# ruff: noqa: F811 - fixtures are imported, then requested by name
"""Code-quality round Q12 — two more engines to compare, sealed.

The seal, each engine's invocation, its token parser and the scripted engine
standing in for it end to end run everywhere. With the real engine
environments installed from uv.lock (SWARM_ENGINE_TEST_HOME=<dir> holding
mini/ and openhands/, e.g. `UV_PROJECT_ENVIRONMENT=<dir>/mini uv sync --frozen
--no-install-project --only-group engine-mini`), the invocation is also checked
against the installed tool: its own help, and a run against a scripted
chat-completions server.
"""

import http.server
import importlib.util
import itertools
import json
import os
import subprocess
import sys
import threading

import pytest
import yaml

from agent import agent_worker, engines, sandbox
from agent.engines import MINI, OPENHANDS
from tests.swarm_fixtures import FAKE_ENGINE, scripted  # noqa: F401
from tests.test_q0_scripted_engine import SLUGIFY, worker  # noqa: F401
from tests.test_r12_delivery import Message, insert, pool, row  # noqa: F401
from tests.test_r20_claim_lost import new_task

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
ORNITH = "ollama/maxwell1500/ornith-9b:Q4_K_M"
REAL = os.environ.get("SWARM_ENGINE_TEST_HOME", "")

spec = importlib.util.spec_from_file_location("openhands_run", engines.OPENHANDS_RUNNER)
openhands_run = importlib.util.module_from_spec(spec)
spec.loader.exec_module(openhands_run)


@pytest.fixture(autouse=True)
def defaults(monkeypatch):
    for name in ("SWARM_MODEL_SETTINGS", "ENGINE_STEP_TOKENS", "ENGINE_ON_HOST"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("SWARM_ENGINE_HOME", "/opt/engines")


# --- the seal ------------------------------------------------------------------------


def test_a_sealed_engine_refuses_to_run_outside_its_container(monkeypatch, tmp_path):
    marker = tmp_path / "engine-sealed"
    monkeypatch.setattr(engines, "SEALED_MARKER", str(marker))
    for engine in engines.SEALED:
        with pytest.raises(engines.EngineRefused, match="ENGINE_ON_HOST=1"):
            engines.check_host(engine)
    for engine in ("aider", "codex", "custom"):
        engines.check_host(engine)  # the others are unaffected
    monkeypatch.setenv("ENGINE_ON_HOST", "1")
    engines.check_host(MINI)
    monkeypatch.delenv("ENGINE_ON_HOST")
    marker.touch()  # what deploy/Containerfile.engine creates
    engines.check_host(MINI)


def test_the_worker_refuses_to_start_with_a_sealed_engine_on_a_host(monkeypatch, tmp_path):
    monkeypatch.setattr(engines, "SEALED_MARKER", str(tmp_path / "absent"))
    monkeypatch.setattr(sandbox, "ENGINE", MINI)
    with pytest.raises(SystemExit, match="refusing to start: AGENT_ENGINE=mini-swe-agent"):
        agent_worker.refuse_unsealed_engine()
    monkeypatch.setenv("ENGINE_ON_HOST", "1")
    agent_worker.refuse_unsealed_engine()
    monkeypatch.delenv("ENGINE_ON_HOST")
    monkeypatch.setattr(sandbox, "ENGINE", "aider")
    agent_worker.refuse_unsealed_engine()  # today's engines start as before


# --- the invocation ---------------------------------------------------------------------


def test_the_mini_invocation(tmp_path):
    extra = engines.setup(MINI, str(tmp_path), "Be {{careful}}.", 200_000, 1800, ORNITH)
    config_path, trajectory = str(tmp_path / "mini-swarm.yaml"), str(tmp_path / "mini.traj.json")
    assert engines.command(MINI, "do it", extra) == [
        "/opt/engines/mini/bin/mini", "-y", "--exit-immediately", "-l", "0",
        "-c", engines.mini_builtin_config(), "-c", config_path, "-o", trajectory, "-t", "do it",
    ]  # fmt: skip
    with open(config_path) as f:
        config = yaml.safe_load(f)  # mini reads it with its YAML loader
    assert config["agent"]["step_limit"] == 25  # 200 000 / 8 000
    assert config["agent"]["wall_time_limit_seconds"] == 1800
    assert config["agent"]["system_template"] == (
        engines.MINI_SYSTEM_TEMPLATE + "\n{% raw %}Be {{careful}}.{% endraw %}\n"
    )
    assert config["model"] == {
        "model_name": ORNITH,
        "model_kwargs": {"temperature": 0.6, "top_p": 0.95, "top_k": 20},  # Q2's, as aider's
        "cost_tracking": "ignore_errors",
    }
    assert engines.mini_env(str(tmp_path))["MSWEA_CONFIGURED"] == "1"


def test_q2_sampling_follows_the_route_and_its_switch(tmp_path, monkeypatch):
    assert engines.sampling("openai/Ornith-1.0-35B") == {
        "temperature": 0.6, "top_p": 0.95, "extra_body": {"top_k": 20}}  # fmt: skip
    assert engines.sampling("ollama/qwen3:8b") == {}  # not the maker's model: the engine's own
    monkeypatch.setenv("SWARM_MODEL_SETTINGS", "0")
    assert engines.sampling(ORNITH) == {}


def test_the_limits_come_from_the_budget_and_the_timeout(monkeypatch):
    assert engines.limits(200_000, 1800) == (25, 1800)
    assert engines.limits(100, 60) == (1, 60)  # at least one step
    monkeypatch.setenv("ENGINE_STEP_TOKENS", "50000")
    assert engines.limits(200_000, 1800) == (4, 1800)


def test_the_openhands_invocation(tmp_path):
    extra = engines.setup(OPENHANDS, str(tmp_path), "Be careful.", 200_000, 1800, ORNITH)
    guidance = str(tmp_path / "openhands-guidance.md")
    cmd = engines.command(OPENHANDS, "do it", extra)
    assert cmd == [
        "/opt/engines/openhands/bin/python", engines.OPENHANDS_RUNNER, "--model", ORNITH,
        "--max-iterations", "25", "--timeout", "1800", "--temperature", "0.6",
        "--top-p", "0.95", "--top-k", "20", "--guidance-file", guidance, "--task", "do it",
    ]  # fmt: skip
    with open(guidance) as f:
        assert f.read() == "Be careful."
    args = openhands_run.parse(cmd[2:])  # the runner's own parser accepts all of it
    assert (args.max_iterations, args.top_k, args.task) == (25, 20.0, "do it")


def test_nothing_secret_is_on_the_command_line(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-secret-value")
    for engine in engines.SEALED:
        extra = engines.setup(engine, str(tmp_path), "", 200_000, 1800, ORNITH)
        assert "sk-secret-value" not in " ".join(engines.command(engine, "x", extra))


def test_the_token_parsers(tmp_path):
    trajectory = tmp_path / "t.json"
    usage = [{"prompt_tokens": 100, "completion_tokens": 20, "total_tokens": 120},
             {"prompt_tokens": 300, "completion_tokens": 30}]  # fmt: skip
    trajectory.write_text(json.dumps({"messages": [{"role": "system"}] + [
        {"role": "assistant", "extra": {"response": {"usage": u}}} for u in usage]}))  # fmt: skip
    assert engines.tokens(MINI, "", ["-o", str(trajectory)]) == 120 + 330
    assert engines.tokens(MINI, "", ["-o", str(tmp_path / "absent.json")]) == 0
    out = "noise\nopenhands tokens: prompt=1200 completion=300\n"
    assert engines.tokens(OPENHANDS, out, []) == 1500
    assert engines.tokens(OPENHANDS, "no line", []) == 0


# --- the scripted engine stands in, end to end (worker, Postgres, a bare remote) ------


@pytest.fixture
def stand_in(scripted, tmp_path, monkeypatch):
    home = tmp_path / "engines"
    for rel in ("mini/bin/mini", "openhands/bin/python"):
        path = home / rel
        path.parent.mkdir(parents=True)
        path.write_text(f'#!/bin/sh\nexec {sys.executable} {FAKE_ENGINE} "$@"\n')
        path.chmod(0o755)
    monkeypatch.setenv("SWARM_ENGINE_HOME", str(home))
    monkeypatch.setattr(sandbox, "ENGINE_CMD", "")
    monkeypatch.setattr(engines, "SEALED_MARKER", str(tmp_path / "absent"))
    return scripted


def argv_of(scripted):
    with open(str(scripted.script) + ".log") as f:
        return [json.loads(line)["argv"] for line in f]


@pytest.mark.parametrize("engine,shape", [(MINI, "mini"), (OPENHANDS, "openhands")])
async def test_the_scripted_engine_stands_in_end_to_end(pool, stand_in, worker, monkeypatch,
                                                       engine, shape):  # fmt: skip
    monkeypatch.setenv("ENGINE_ON_HOST", "1")
    monkeypatch.setattr(sandbox, "ENGINE", engine)
    stand_in.play([{"write": SLUGIFY, "tokens": shape}])
    task = new_task(title="add slugify", budget_tokens=80_000)
    await insert(pool, task)
    m = Message(task)
    assert await agent_worker.process(pool, m) == "done"
    branch = f"feature/{task.task_id}"
    assert "def slugify" in stand_in.show(branch, "slug.py")
    r = await row(pool, task)
    assert r["status"] == "done" and r["tokens_spent"] == 1500  # from the engine's own shape
    (argv,) = argv_of(stand_in)
    assert argv[-2:] == ["-t" if engine == MINI else "--task", argv[-1]]
    assert argv[-1].startswith("add slugify")
    if engine == MINI:
        assert argv[:5] == ["-y", "--exit-immediately", "-l", "0", "-c"]
    else:
        assert argv[0] == engines.OPENHANDS_RUNNER
        assert argv[argv.index("--max-iterations") + 1] == "10"  # 80 000 / 8 000


async def test_a_sealed_engine_never_runs_on_a_host(pool, stand_in, worker, monkeypatch):
    monkeypatch.setattr(sandbox, "ENGINE", MINI)
    stand_in.play([{"write": SLUGIFY, "tokens": "mini"}])
    task = new_task(title="add slugify")
    await insert(pool, task)
    assert await agent_worker.process(pool, Message(task)) == "failed"
    r = await row(pool, task)
    assert "runs only in the sealed engine container" in r["failure_reason"]
    assert not os.path.exists(str(stand_in.script) + ".log")  # the engine never ran
    assert f"feature/{task.task_id}" not in stand_in.branches()


# --- the image, the compose profile, the license gate -------------------------------------


def test_the_engine_image_installs_one_group_alone_and_marks_itself():
    with open(os.path.join(ROOT, "deploy", "Containerfile.engine")) as f:
        text = f.read()
    assert "uv sync --frozen --no-dev --no-install-project --only-group engine-mini" in text
    assert "UV_PROJECT_ENVIRONMENT=/opt/engines/mini" in text
    assert "touch /etc/swarm/engine-sealed" in text and engines.SEALED_MARKER in text
    assert "openhands) echo" in text and "exit 1" in text  # not evaluable: no image
    with open(os.path.join(ROOT, "pyproject.toml"), "rb") as f:
        import tomllib

        project = tomllib.load(f)
    groups = project["dependency-groups"]
    assert groups["engine-mini"] == ["mini-swe-agent==2.4.6"]
    assert groups["engine-openhands"] == ["openhands-sdk==1.65.0", "openhands-tools==1.65.0"]
    pairs = [{item["group"] for item in c} for c in project["tool"]["uv"]["conflicts"]]
    for engine in ("engine-mini", "engine-openhands"):
        for other in ("agent", "gate", "ingest", "headroom-proxy", "security", "dev"):
            assert {engine, other} in pairs
    assert {"engine-mini", "engine-openhands"} in pairs


def test_the_license_gate_judges_the_engine_image():
    sys.path.insert(0, os.path.join(ROOT, ".forgejo", "scripts"))
    import license_gate

    assert license_gate.IMAGES["engine"] == ["--only-group", "engine-mini"]  # Containerfile.engine
    assert not any("openhands" in image for image in license_gate.IMAGES)
    assert OPENHANDS in engines.NOT_EVALUABLE and "func-timeout" in engines.NOT_EVALUABLE[OPENHANDS]


def test_the_rendered_compose_shows_no_route_out():
    from tests.test_r19_agent_limits import compose_cli

    docker = compose_cli()
    env = {k: v for k, v in os.environ.items() if not k.startswith("AGENT_")}
    out = subprocess.run([docker, "compose", "-f", os.path.join(ROOT, "deploy", "compose.yaml"),
                          "--profile", "engines", "config", "--format", "json"], cwd=ROOT,
                         env=env, capture_output=True, text=True)  # fmt: skip
    assert out.returncode == 0, out.stderr[-500:]
    config = json.loads(out.stdout)
    service = config["services"]["mini-engine"]
    assert list(service["networks"]) == ["swarm-internal"]
    assert config["networks"]["swarm-internal"]["internal"] is True
    assert "ports" not in service and service["read_only"] is True
    assert service["cap_drop"] == ["ALL"]
    assert not any("sock" in str(v) for v in service.get("volumes", []))
    assert service["environment"]["AGENT_ENGINE"] == MINI
    assert service["build"]["dockerfile"].endswith("Containerfile.engine")
    assert not any("openhands" in name for name in config["services"])


def test_the_make_targets():
    def make(*args):
        return subprocess.run(["make", "-n", *args, "RUNTIME=podman"], cwd=ROOT,
                              capture_output=True, text=True, check=True).stdout  # fmt: skip

    out = make("engine-image")
    assert "-f deploy/Containerfile.engine --build-arg ENGINE=mini" in out
    assert "-t swarm-engine-mini:dev" in out
    assert "--profile engines up -d --build mini-engine" in make("engines")


# --- the installed tools (SWARM_ENGINE_TEST_HOME) -------------------------------------------

real = pytest.mark.skipif(not REAL, reason="set SWARM_ENGINE_TEST_HOME to the engine envs")


class ChatServer(http.server.BaseHTTPRequestHandler):
    """Chat completions that write hello.txt, then finish, in each engine's tool names."""

    bodies: list = []
    counter = itertools.count()

    def do_POST(self):  # noqa: N802 - the http.server interface
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        type(self).bodies.append(body)
        n = next(type(self).counter)
        names = [t["function"]["name"] for t in body.get("tools", [])]
        write = "printf 'hello\\n' > hello.txt"
        if "terminal" in names:  # OpenHands
            call = ("terminal", {"command": write, "security_risk": "LOW", "summary": "write"})
            if n % 2:
                call = ("finish", {"message": "done", "summary": "done"})
        else:  # mini-swe-agent
            call = ("bash", {"command": write if n % 2 == 0 else
                             "echo COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT"})  # fmt: skip
        message = {"role": "assistant", "content": "working", "tool_calls": [
            {"id": f"call_{n}", "type": "function",
             "function": {"name": call[0], "arguments": json.dumps(call[1])}}]}  # fmt: skip
        out = json.dumps({
            "id": f"c{n}", "object": "chat.completion", "created": 0, "model": body["model"],
            "choices": [{"index": 0, "finish_reason": "tool_calls", "message": message}],
            "usage": {"prompt_tokens": 100, "completion_tokens": 20, "total_tokens": 120},
        }).encode()  # fmt: skip
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)

    def log_message(self, *args):
        pass


@pytest.fixture
def chat(monkeypatch):
    monkeypatch.setattr(ChatServer, "bodies", [])
    monkeypatch.setattr(ChatServer, "counter", itertools.count())
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), ChatServer)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setenv("SWARM_ENGINE_HOME", REAL)
    yield f"http://127.0.0.1:{server.server_port}/v1"
    server.shutdown()


@real
def test_the_installed_mini_lists_every_flag_the_invocation_uses(tmp_path):
    env = {**os.environ, "COLUMNS": "200", **engines.mini_env(str(tmp_path))}
    help_text = subprocess.run([os.path.join(REAL, "mini", "bin", "mini"), "--help"], env=env,
                               capture_output=True, text=True, check=True).stdout  # fmt: skip
    for flag in ("--yolo", "-y", "--exit-immediately", "--cost-limit", "-l", "--config", "-c",
                 "--output", "-o", "--task", "-t"):  # fmt: skip
        assert f" {flag} " in help_text, flag
    version = subprocess.run([os.path.join(REAL, "mini", "bin", "python"), "-c",
                              "import minisweagent; print(minisweagent.__version__)"],
                             capture_output=True, text=True, check=True).stdout  # fmt: skip
    assert version.strip().splitlines()[-1] == "2.4.6"  # the locked version (after its banner)


def run_real(engine, chat, tmp_path, model="openai/ornith-scripted"):
    work, scratch = tmp_path / "repo", tmp_path / "scratch"
    work.mkdir()
    scratch.mkdir()
    extra = engines.setup(engine, str(scratch), "Rule: be {{careful}}.", 200_000, 300, model)
    env = {**os.environ, "OPENAI_API_BASE": chat, "OPENAI_API_KEY": "none", "HOME": str(scratch),
           "OPENHANDS_SUPPRESS_BANNER": "1"}  # fmt: skip
    if engine == MINI:
        env.update(engines.mini_env(str(scratch)))
    proc = subprocess.run(engines.command(engine, "Write hello.txt", extra), cwd=work, env=env,
                          capture_output=True, text=True, timeout=600)  # fmt: skip
    assert proc.returncode == 0, (proc.stdout + proc.stderr)[-2000:]
    return work, engines.tokens(engine, proc.stdout, extra)


@real
@pytest.mark.parametrize("engine", [MINI, OPENHANDS])
def test_the_installed_engine_runs_the_built_invocation(engine, chat, tmp_path):
    work, spent = run_real(engine, chat, tmp_path)
    assert (work / "hello.txt").read_text() == "hello\n"  # in process, in the task's clone
    assert spent == 240  # two model calls of 120
    first = ChatServer.bodies[0]
    assert (first["temperature"], first["top_p"], first["top_k"]) == (0.6, 0.95, 20)
    system = json.dumps(first["messages"][0]["content"])
    assert "Rule: be {{careful}}." in system  # the guidance, verbatim


@real
def test_the_installed_openhands_sdk_accepts_the_dry_run(tmp_path, monkeypatch):
    monkeypatch.setenv("SWARM_ENGINE_HOME", REAL)
    extra = engines.setup(OPENHANDS, str(tmp_path), "g", 200_000, 300, ORNITH)
    proc = subprocess.run([*engines.command(OPENHANDS, "x", extra), "--dry-run"],
                          env={**os.environ, "SWARM_ENGINE_HOME": REAL, "HOME": str(tmp_path),
                               "OPENHANDS_SUPPRESS_BANNER": "1"},
                          cwd=tmp_path, capture_output=True, text=True, timeout=600)  # fmt: skip
    assert proc.returncode == 0, proc.stderr[-2000:]
    assert "openhands tokens: prompt=0 completion=0" in proc.stdout


def test_the_engines_need_no_container_runtime():
    """In process: neither adapter names a container runtime or its socket."""
    for path in (engines.__file__, engines.OPENHANDS_RUNNER):
        with open(path) as f:
            text = f.read()
        for word in ("docker", "podman", ".sock", "DockerWorkspace", "RemoteWorkspace"):
            assert word not in text, (path, word)


@real
def test_the_image_check_passes_where_the_seal_and_the_engine_are(tmp_path, monkeypatch):
    """scripts/engine_image_check.py, which the runtime host runs inside the image."""
    spec = importlib.util.spec_from_file_location(
        "engine_image_check", os.path.join(ROOT, "scripts", "engine_image_check.py"))  # fmt: skip
    check = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(check)
    marker = tmp_path / "engine-sealed"
    marker.touch()
    monkeypatch.setattr(engines, "SEALED_MARKER", str(marker))
    monkeypatch.setenv("SWARM_ENGINE_HOME", REAL)
    assert check.main() == 0


def test_the_image_smoke_is_a_verify_integration_step():
    with open(os.path.join(ROOT, "Makefile")) as f:
        assert "./scripts/engine_image_smoke.sh" in f.read()
    with open(os.path.join(ROOT, "scripts", "engine_image_smoke.sh")) as f:
        smoke = f.read()
    assert "--network none" in smoke and "engine_image_check.py" in smoke
    assert "ENGINE=openhands" in smoke
