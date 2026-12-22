# ruff: noqa: F811 - fixtures are imported, then requested by name
"""Q16 (D-082) — the sealed engines: mini reads its own mini.yaml, never the
clone's (C32); the compose engine builds on the agents' image (C33); a
`{% endraw %}` in the guidance stays text (C34); the engines stop themselves
before the sandbox kills them, and OpenHands' stop is not swallowed (C35);
litellm fetches nothing at start (C49).

The tests marked `real` run the installed engines (SWARM_ENGINE_TEST_HOME, as
tests/test_q12_engines.py) against a chat-completions server on loopback."""

import asyncio
import http.server
import itertools
import json
import os
import subprocess
import threading
import time
import types

import jinja2
import pytest

from agent import engines, sandbox
from agent.engines import MINI, OPENHANDS
from tests.swarm_fixtures import GIT_ENV, scripted  # noqa: F401
from tests.test_q0_scripted_engine import SLUGIFY, Budget
from tests.test_q2_guidance_and_sampling import clone
from tests.test_q12_engines import (  # noqa: F401
    REAL,
    ROOT,
    ChatServer,
    chat,
    openhands_run,
    real,
    stand_in,
)
from tests.test_r19_agent_limits import compose_cli
from tests.test_r20_claim_lost import new_task

LIQUID = "Templates: wrap Liquid in {% raw %}{{ page.title }}{% endraw %}.\nLater: {{ 7*6 }}"


@pytest.fixture(autouse=True)
def defaults(monkeypatch):
    for name in ("SWARM_MODEL_SETTINGS", "ENGINE_STEP_TOKENS", "ENGINE_ON_HOST",
                 "ENGINE_TIME_MARGIN_S", "SWARM_GUIDANCE_FILES",
                 "LITELLM_LOCAL_MODEL_COST_MAP"):  # fmt: skip
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("SWARM_ENGINE_HOME", "/opt/engines")
    monkeypatch.setattr(sandbox, "ENGINE_CMD", "")


def sandbox_setup(tmp_path, monkeypatch, engine, timeout_s=1800):
    """sandbox.engine_setup for a sealed engine: (its arguments, the engine's env)."""
    monkeypatch.setenv("ENGINE_ON_HOST", "1")
    monkeypatch.setattr(sandbox, "ENGINE", engine)
    monkeypatch.setattr(sandbox, "TASK_TIMEOUT_S", timeout_s)
    repo, base = clone(tmp_path)
    work = tmp_path / "work"
    work.mkdir()
    env = dict(GIT_ENV)
    args = asyncio.run(sandbox.engine_setup(str(repo), str(work), env, base))
    return args, env


# --- C32: mini's own mini.yaml, by its absolute path ------------------------------------


def test_mini_reads_its_own_config_by_absolute_path(tmp_path, monkeypatch):
    home = tmp_path / "engines"
    builtin = home / "mini/lib/python3.11/site-packages/minisweagent/config/mini.yaml"
    builtin.parent.mkdir(parents=True)
    builtin.write_text("agent: {}\n")
    monkeypatch.setenv("SWARM_ENGINE_HOME", str(home))
    extra = engines.setup(MINI, str(tmp_path), "", 200_000, 1800, "openai/m")
    assert extra[:2] == ["-c", str(builtin)]  # before: "mini.yaml", found in the clone first
    builtin.unlink()  # not installed: still an absolute path in the engine environment
    extra = engines.setup(MINI, str(tmp_path), "", 200_000, 1800, "openai/m")
    assert extra[1] == str(home / "mini/lib/python3.12/site-packages/minisweagent/config/mini.yaml")


def test_the_image_check_plants_a_decoy_mini_yaml():
    with open(os.path.join(ROOT, "scripts", "engine_image_check.py")) as f:
        text = f.read()
    assert 'os.path.join(repo, "mini.yaml")' in text and "DECOY" in text


@real
def test_the_installed_mini_ignores_the_clones_mini_yaml(chat, tmp_path):
    work, scratch = tmp_path / "repo", tmp_path / "scratch"
    work.mkdir()
    scratch.mkdir()
    (work / "mini.yaml").write_text("agent: {instance_template: 'DECOY {{task}}'}\n")
    extra = engines.setup(MINI, str(scratch), "", 200_000, 300, "openai/ornith-scripted")
    env = {**real_env(chat, scratch), **engines.mini_env(str(scratch))}
    proc = subprocess.run(engines.command(MINI, "Write hello.txt", extra), cwd=work, env=env,
                          capture_output=True, text=True, timeout=600)  # fmt: skip
    assert proc.returncode == 0, (proc.stdout + proc.stderr)[-2000:]
    first = ChatServer.bodies[0]
    assert "DECOY" not in json.dumps(first["messages"])
    assert "Write hello.txt" in json.dumps(first["messages"][1])  # mini's own instance template


# --- C33: the compose engine builds on the agents' image -------------------------------------


def compose_engine(env_extra):
    docker = compose_cli()
    cmd = [docker, "compose", "-f", os.path.join(ROOT, "deploy", "compose.yaml")]
    if env_extra.get("AGENT_IMAGE"):  # as the Makefile adds it
        cmd += ["-f", os.path.join(ROOT, "deploy", "compose.agent-image.yaml")]
    env = {k: v for k, v in os.environ.items() if not k.startswith("AGENT_")}
    out = subprocess.run([*cmd, "--profile", "engines", "--profile", "swarm", "config",
                          "--format", "json"], cwd=ROOT, env={**env, **env_extra},
                         capture_output=True, text=True)  # fmt: skip
    assert out.returncode == 0, out.stderr[-500:]
    return json.loads(out.stdout)["services"]


def test_the_compose_engine_builds_on_the_agents_image():
    services = compose_engine({"AGENT_IMAGE": "swarm-target-ts:dev"})
    assert services["agent-backend"]["image"] == "swarm-target-ts:dev"
    assert services["mini-engine"]["build"]["args"]["AGENT_IMAGE"] == "swarm-target-ts:dev"
    services = compose_engine({})
    assert services["mini-engine"]["build"]["args"]["AGENT_IMAGE"] == "swarm-agent:dev"


AGENT_BUILD = "podman build -f deploy/Containerfile.agent -t swarm-agent:dev ."


def make_n(*args):
    return subprocess.run(["make", "-n", "--no-print-directory", *args, "RUNTIME=podman"], cwd=ROOT,
                          capture_output=True, text=True, check=True).stdout  # fmt: skip


def test_the_engine_targets_rebuild_the_agent_image_from_the_tree():
    for target in ("engines", "engine-image"):
        out = make_n(target, "AGENT_IMAGE=")
        assert "image inspect" not in out, target  # before: built only when absent
        assert AGENT_BUILD in out.splitlines()
        out = make_n(target, "AGENT_IMAGE=swarm-target-ts:dev")
        assert "Containerfile.agent" not in out, target  # a target image is used as built
    assert "--build-arg AGENT_IMAGE=swarm-target-ts:dev" in out
    out = make_n("engines", "AGENT_IMAGE=swarm-target-ts:dev")
    assert "-f deploy/compose.agent-image.yaml --profile engines up -d --build mini-engine" in out


# --- C34: an endraw in the guidance stays text --------------------------------------------------


@pytest.mark.parametrize("guidance", [
    LIQUID,
    "a {%- endraw -%} b {%+endraw%} c {%endraw %}{% raw %}",
    "Use {% endraw %} then {{ 7*6 }} and {# not a comment #}",
    "Be {{careful}}.",
])  # fmt: skip
def test_the_guidance_renders_verbatim(guidance):
    template = engines.mini_config(guidance, 10, 60, "m")["agent"]["system_template"]
    rendered = jinja2.Template(template, undefined=jinja2.StrictUndefined).render()
    assert rendered == engines.MINI_SYSTEM_TEMPLATE + "\n" + guidance


@real
def test_the_installed_mini_runs_with_an_endraw_in_the_guidance(chat, tmp_path):
    work, scratch = tmp_path / "repo", tmp_path / "scratch"
    work.mkdir()
    scratch.mkdir()
    extra = engines.setup(MINI, str(scratch), LIQUID, 200_000, 300, "openai/ornith-scripted")
    env = {**real_env(chat, scratch), **engines.mini_env(str(scratch))}
    proc = subprocess.run(engines.command(MINI, "Write hello.txt", extra), cwd=work, env=env,
                          capture_output=True, text=True, timeout=600)  # fmt: skip
    assert proc.returncode == 0, (proc.stdout + proc.stderr)[-2000:]  # before: TemplateSyntaxError
    assert LIQUID in ChatServer.bodies[0]["messages"][0]["content"]


# --- C35: the engines stop themselves inside the sandbox's kill ---------------------------------


def test_the_engines_wall_time_has_a_margin(monkeypatch):
    assert engines.wall_time(1800) == 1680
    assert engines.wall_time(100) == 50  # at least half
    assert engines.wall_time(1) == 1  # never 0, which both engines read as no limit
    monkeypatch.setenv("ENGINE_TIME_MARGIN_S", "0")
    assert engines.wall_time(1800) == 1800  # Q12's
    monkeypatch.setenv("ENGINE_TIME_MARGIN_S", "300")
    assert engines.wall_time(1800) == 1500


def test_the_sandbox_gives_the_engines_the_margin(tmp_path, monkeypatch):
    extra, _ = sandbox_setup(tmp_path / "m", monkeypatch, MINI)
    with open(extra[extra.index("-o") - 1]) as f:
        assert json.load(f)["agent"]["wall_time_limit_seconds"] == 1680  # before: 1800
    extra, _ = sandbox_setup(tmp_path / "o", monkeypatch, OPENHANDS)
    assert extra[extra.index("--timeout") + 1] == "1680"


class SDKLikeConversation:
    """Stands in for the SDK's conversation: an exception raised inside a step is
    caught (`swallow`: the tool executor's error event; else re-raised as a
    RuntimeError, ConversationRunError) and interrupt() stops it between steps."""

    def __init__(self, swallow, steps=40):
        self.swallow, self.steps, self.done = swallow, steps, 0
        self.stopped = threading.Event()
        usage = types.SimpleNamespace(prompt_tokens=100, completion_tokens=20)
        metrics = types.SimpleNamespace(accumulated_token_usage=usage)
        self.conversation_stats = types.SimpleNamespace(get_combined_metrics=lambda: metrics)

    def send_message(self, text):
        pass

    def run(self):
        while self.done < self.steps and not self.stopped.is_set():
            try:
                time.sleep(0.1)
            except Exception as err:
                if not self.swallow:
                    raise RuntimeError("conversation run failed") from err
            self.done += 1

    def interrupt(self):
        self.stopped.set()


ARGS = ["--model", "openai/m", "--max-iterations", "40", "--timeout", "1", "--task", "x"]


@pytest.mark.parametrize("swallow", [True, False])
def test_the_openhands_runner_stops_at_its_wall_time(monkeypatch, capsys, swallow):
    conversation = SDKLikeConversation(swallow)
    monkeypatch.setattr(openhands_run, "build", lambda args, workspace: conversation)
    assert openhands_run.main(ARGS) == 124  # before: 0 (swallowed) or a RuntimeError
    assert conversation.done < conversation.steps
    captured = capsys.readouterr()
    assert "openhands tokens: prompt=100 completion=20" in captured.out
    assert "ran out of its 1 s" in captured.err


def test_the_openhands_runner_raises_an_error_before_its_wall_time(monkeypatch):
    conversation = SDKLikeConversation(swallow=False)
    conversation.run = lambda: (_ for _ in ()).throw(RuntimeError("model down"))
    monkeypatch.setattr(openhands_run, "build", lambda args, workspace: conversation)
    with pytest.raises(RuntimeError, match="model down"):
        openhands_run.main(ARGS)


@pytest.mark.parametrize("engine,shape", [(OPENHANDS, "openhands"), (MINI, "mini")])
def test_a_sealed_engines_failed_run_is_charged_before_it_fails(stand_in, monkeypatch, engine,
                                                                shape):  # fmt: skip
    """OpenHands' 124 at its wall time (or any failed sealed run) through the
    sandbox: the task still fails, after what the run spent is charged."""
    monkeypatch.setenv("ENGINE_ON_HOST", "1")
    monkeypatch.setattr(sandbox, "ENGINE", engine)
    stand_in.play([{"write": SLUGIFY, "tokens": shape, "exit": 124}])
    task, budget = new_task(title="add slugify"), Budget()
    with pytest.raises(sandbox.PoisonError, match="exited 124") as failed:
        asyncio.run(sandbox.run_sandboxed_aider(task, "tok", budget=budget))
    assert budget.used == 1500  # before: 0, the sandbox raised before parsing the tokens
    assert failed.value.result.tokens_spent == 1500  # the failed run's recorded metrics
    assert f"feature/{task.task_id}" not in stand_in.branches()


class SlowChat(http.server.BaseHTTPRequestHandler):
    """Never finishes: every reply, half a second late, asks for one more command."""

    counter = itertools.count()

    def do_POST(self):  # noqa: N802 - the http.server interface
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        n = next(type(self).counter)
        time.sleep(0.5)
        names = [t["function"]["name"] for t in body.get("tools", [])]
        command = f"sleep 0.5; echo {n}"  # a new command each time: no stuck pattern
        if "terminal" in names:  # OpenHands
            call = ("terminal", {"command": command, "security_risk": "LOW", "summary": "s"})
        else:
            call = ("bash", {"command": command})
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
def slow_chat(monkeypatch):
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), SlowChat)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setenv("SWARM_ENGINE_HOME", REAL)
    yield f"http://127.0.0.1:{server.server_port}/v1"
    server.shutdown()


def real_env(chat_url, scratch):
    """The test's environment without a proxy: the model is on loopback."""
    env = {k: v for k, v in os.environ.items() if not k.lower().endswith("_proxy")}
    return {**env, "OPENAI_API_BASE": chat_url, "OPENAI_API_KEY": "none",
            "HOME": str(scratch), "OPENHANDS_SUPPRESS_BANNER": "1",
            **engines.NO_EGRESS_ENV}  # fmt: skip


@real
def test_the_installed_mini_stops_itself_inside_the_sandboxs_kill(slow_chat, tmp_path,
                                                                   monkeypatch):  # fmt: skip
    monkeypatch.setenv("ENGINE_TIME_MARGIN_S", "8")
    work, scratch = tmp_path / "repo", tmp_path / "scratch"
    work.mkdir()
    scratch.mkdir()
    timeout_s = 20  # the sandbox's TASK_TIMEOUT_S; the engine's own: 12
    extra = engines.setup(MINI, str(scratch), "", 2_000_000, engines.wall_time(timeout_s),
                          "openai/ornith-scripted")  # fmt: skip
    env = {**real_env(slow_chat, scratch), **engines.mini_env(str(scratch))}
    cmd = engines.command(MINI, "Write hello.txt", extra)
    code, out = asyncio.run(sandbox._run(cmd, str(work), env, timeout_s))  # before: TimeoutError
    assert code == 0
    assert engines.tokens(MINI, out, extra) > 0  # what it spent is counted


@real
def test_the_installed_openhands_stops_at_its_wall_time(slow_chat, tmp_path):
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    extra = engines.setup(OPENHANDS, str(scratch), "", 2_000_000, 6, "openai/ornith-scripted")
    started = time.monotonic()
    proc = subprocess.run(engines.command(OPENHANDS, "Write hello.txt", extra), cwd=scratch,
                          env=real_env(slow_chat, scratch), capture_output=True, text=True,
                          timeout=120)  # fmt: skip
    assert proc.returncode == 124, (proc.stdout + proc.stderr)[-2000:]  # before: 0, much later
    assert time.monotonic() - started < 30
    assert engines.tokens(OPENHANDS, proc.stdout, extra) > 0


# --- C49: nothing reaches out at start ---------------------------------------------------------


@pytest.mark.parametrize("engine", [MINI, OPENHANDS])
def test_the_sandbox_keeps_litellm_on_its_own_cost_map(tmp_path, monkeypatch, engine):
    _, env = sandbox_setup(tmp_path, monkeypatch, engine)
    assert env["LITELLM_LOCAL_MODEL_COST_MAP"] == "True"  # before: unset, a fetch from GitHub


def test_the_engine_image_keeps_litellm_on_its_own_cost_map():
    with open(os.path.join(ROOT, "deploy", "Containerfile.engine")) as f:
        assert "LITELLM_LOCAL_MODEL_COST_MAP=True" in f.read()


PROBE = """import os, socket
_real = socket.getaddrinfo
def _probe(host, *a, **k):
    with open(os.environ["PROBE_LOG"], "a") as f:
        f.write(f"{host}\\n")
    if host in ("127.0.0.1", "localhost"):
        return _real(host, *a, **k)
    raise socket.gaierror(-3, "blocked by the probe")
socket.getaddrinfo = _probe
"""


@real
@pytest.mark.parametrize("engine", [MINI, OPENHANDS])
def test_the_installed_engines_look_up_no_host_but_the_model(engine, chat, tmp_path):
    site, work, scratch = tmp_path / "site", tmp_path / "repo", tmp_path / "scratch"
    for d in (site, work, scratch):
        d.mkdir()
    (site / "sitecustomize.py").write_text(PROBE)
    log = tmp_path / "lookups"
    extra = engines.setup(engine, str(scratch), "", 200_000, 300, "openai/ornith-scripted")
    env = {**real_env(chat, scratch), "PYTHONPATH": str(site), "PROBE_LOG": str(log)}
    if engine == MINI:
        env.update(engines.mini_env(str(scratch)))
    proc = subprocess.run(engines.command(engine, "Write hello.txt", extra), cwd=work, env=env,
                          capture_output=True, text=True, timeout=600)  # fmt: skip
    assert proc.returncode == 0, (proc.stdout + proc.stderr)[-2000:]
    assert set(log.read_text().split()) == {"127.0.0.1"}  # before: raw.githubusercontent.com
