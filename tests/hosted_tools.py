# ruff: noqa: F811 - a fixture is an argument of the next one
"""Lane B, row B5: stand-ins for the tools of the engine lanes, and for OpenBao.

`tools` puts a `claude` and a `codex` on the PATH. They take the flags the lane gives the
real ones and refuse any other, write down how they were started, change the files they
are told to, and print the event streams of Claude Code 2.1.358 and Codex CLI 0.167.0.
The events are recorded from those two (runs in a container without a network, against
agent/hosted/standin.py), with the fields agent/hosted/{claude,codex}.py reads. As the real
ones they go on when nobody reads what they say.

    tools.play("claude", {"write": {"a.py": "x = 1\\n"}, "text": "done"}, …one for each run)
    tools.calls("claude")     how each run was started: argv, env, stdin, files
"""

from __future__ import annotations

import json
import os
import sys
import threading
import types
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from agent import openbao
from agent.hosted import crossreview, probe, session
from tests.conftest import DATABASE_URL

KEY = "sk-ant-api03-this-is-the-key"  # what the stand-in OpenBao holds

TOOL = r"""
import json, os, signal, subprocess, sys, time

HERE = os.path.dirname(os.path.realpath(__file__))
NAME = os.path.basename(__file__)
STATE = json.load(open(f"{HERE}/{NAME}.json"))
ARGS = sys.argv[1:]
if ARGS == ["--version"]:
    print(STATE["version"])
    sys.exit(0)
if ARGS in (["auth", "status"], ["login", "status"]):
    if os.environ.get({"claude": "CLAUDE_CODE_OAUTH_TOKEN", "codex": "CODEX_ACCESS_TOKEN"}[NAME]):
        STATE["login"], STATE["login_exit"] = STATE["by_token"], 0
    print(STATE["login"], file=sys.stdout if NAME == "claude" else sys.stderr)
    sys.exit(STATE["login_exit"])

FLAGS = {
    "claude": {"-p": 0, "--output-format": 1, "--verbose": 0, "--include-partial-messages": 0,
               "--no-session-persistence": 0, "--settings": 1, "--restricted": 0,
               "--strict-mcp-config": 0, "--tools": 1, "--permission-mode": 1, "--model": 1,
               "--max-turns": 1, "--max-budget-usd": 1, "--json-schema": 1},
    "codex": {"exec": 0, "--json": 0, "--skip-git-repo-check": 0, "--ignore-rules": 0,
              "--strict-config": 0, "--output-schema": 1, "-": 0},
}[NAME]
given, rest = {}, list(ARGS)
while rest:
    flag = rest.pop(0)
    if flag not in FLAGS:
        sys.exit(f"error: unknown option '{flag}'")
    given[flag] = rest.pop(0) if FLAGS[flag] else True

call = {"argv": ARGS, "env": dict(os.environ), "cwd": os.getcwd(), "stdin": sys.stdin.read()}
if NAME == "claude":
    call["settings"] = json.load(open(given["--settings"]))
else:
    home = os.environ["CODEX_HOME"]
    call["settings"] = open(f"{home}/config.toml").read()
    call["login"] = os.path.exists(f"{home}/auth.json")
call["git"] = open(".git/config").read() if os.path.isfile(".git/config") else ""
n = 0
while True:
    try:
        with open(f"{HERE}/{NAME}.calls/{n:03}.json", "x") as f:
            json.dump(call, f)
        break
    except FileExistsError:
        n += 1
run = STATE["runs"][min(n, len(STATE["runs"]) - 1)]


def say(**event):
    try:
        print(json.dumps(event), flush=True)
    except BrokenPipeError:
        pass


def answered():
    if "beats" in run:  # a line for each answer that would have been paid
        with open(run["beats"], "a") as f:
            f.write("x\n")
    time.sleep(run.get("pause", 0))


def claude():
    answers = 0
    model = given.get("--model", "claude-opus-5-6")

    def result(subtype, error=False, text="", **more):
        say(type="result", subtype=subtype, is_error=error, num_turns=answers, result=text,
            total_cost_usd=round(answers * STATE["usd"], 6), **more)
        sys.exit(1 if error else 0)

    def asked_to_end(*_):
        result("error_during_execution", True, errors=["[ede_diagnostic] interrupted"])

    signal.signal(signal.SIGINT, signal.SIG_IGN if run.get("deaf") else asked_to_end)
    say(type="system", subtype="init", model=model, mcp_servers=run.get("mcp", []),
        permissionMode="dontAsk", apiKeySource="ANTHROPIC_API_KEY")

    def refused(status, kind):  # as recorded for 429, 401, 404, 400
        text = f"API Error: Request rejected ({status})"
        say(type="assistant", error=kind, message={"model": "<synthetic>", "content": []})
        result("success", True, text, terminal_reason="api_error", api_error_status=status)

    if "refused" in run:
        refused(*run["refused"])
    act()
    for _ in range(run.get("answers", 2)):
        if answers >= int(given.get("--max-turns", 10**9)):
            result("error_max_turns", True, errors=[f"Reached maximum number of turns ({answers})"])
        if answers * STATE["usd"] >= float(given.get("--max-budget-usd", 10**9)):
            result("error_max_budget_usd", True, errors=["Reached maximum budget"])
        usage = {"input_tokens": 1000, "cache_creation_input_tokens": 200,
                 "cache_read_input_tokens": 300, "output_tokens": 1}
        say(type="stream_event", event={"type": "message_start",
            "message": {"id": f"msg_{answers}", "model": model, "usage": usage}})
        say(type="stream_event", event={"type": "message_delta", "usage": {"output_tokens": 50}})
        say(type="stream_event", event={"type": "message_stop"})
        answers += 1
        answered()
    if "then_refused" in run:
        refused(*run["then_refused"])
    data = {"structured_output": run["data"]} if "data" in run and "--json-schema" in given else {}
    result("success", False, run.get("text", "done"), terminal_reason="completed", **data)


def codex():
    say(type="thread.started", thread_id="01a2c43c-a86c-7cc0-a8d9-6b6ed15465d9")
    say(type="turn.started")
    if run.get("deaf"):
        signal.signal(signal.SIGINT, signal.SIG_IGN)
    if "refused" in run:
        status, kind = run["refused"]
        text = (f"exceeded retry limit, last status: {status} Too Many Requests" if status == 429
                else kind if status == 400 else f"unexpected status {status} {kind}")
        say(type="error", message=text)
        say(type="turn.failed", error={"message": text})
        sys.exit(1)
    record = f"{os.environ['CODEX_HOME']}/sessions/2026/12/29"
    os.makedirs(record)
    config = call["settings"]
    model = config.split('model = "')[1].split('"')[0] if '\nmodel = "' in config else "gpt-5.5"
    with open(f"{record}/rollout-2026-12-29T23-57-19-01a2c43c.jsonl", "w") as f:
        def note(kind, **payload):
            f.write(json.dumps({"timestamp": "2026-12-29T23:57:19.433Z", "type": kind,
                                "payload": payload}) + "\n")
            f.flush()
        note("turn_context", model=model)
        act()
        many = run.get("answers", 2)
        for i in range(many):
            note("token_usage_record", response_id=f"resp_{i}", usage={
                "input_tokens": 1000, "cached_input_tokens": 100, "cache_write_input_tokens": 0,
                "output_tokens": 50, "reasoning_output_tokens": 10, "total_tokens": 1050})
            answered()
    text = run.get("text", "done")
    if "data" in run and "--output-schema" in given:
        text = json.dumps(run["data"])
    say(type="item.completed", item={"id": "item_1", "type": "agent_message", "text": text})
    say(type="turn.completed", usage={"input_tokens": 1000 * many, "output_tokens": 50 * many,
        "cached_input_tokens": 100 * many, "cache_write_input_tokens": 0,
        "reasoning_output_tokens": 10 * many})


def act():
    for path, text in run.get("write", {}).items():
        if text is None:
            os.remove(path)
            continue
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        with open(path, "w") as f:
            f.write(text)
        os.chmod(path, 0o755 if "/hooks/" in path else 0o644)
    if "sh" in run:
        subprocess.run(["sh", "-c", run["sh"]], check=True, stdout=subprocess.DEVNULL)
    if "crash" in run:
        print(run["crash"], file=sys.stderr)
        os.kill(os.getpid(), signal.SIGKILL)


claude() if NAME == "claude" else codex()
"""

SIGNED_IN = {
    "claude": {"version": "2.1.358 (Claude Code)", "login_exit": 0,
               "login": '{"loggedIn": true, "authMethod": "claude.ai", "subscriptionType": "max"}',
               "by_token": '{"loggedIn": true, "authMethod": "oauth_token"}'},
    "codex": {"version": "codex-cli 0.167.0", "login_exit": 0, "login": "Logged in using ChatGPT",
              "by_token": "Logged in using personal access token"},
}  # fmt: skip
# what a person's shell may say of the tools
THEIRS = ("CODEX_HOME", "CODEX_ACCESS_TOKEN", "CLAUDE_CODE_OAUTH_TOKEN", "CLAUDE_CONFIG_DIR")


@pytest.fixture
def tools(tmp_path, monkeypatch):
    here, home = tmp_path / "tools", tmp_path / "home"
    (home / ".codex").mkdir(parents=True)
    (home / ".codex" / "auth.json").write_text('{"tokens": "the owner\'s own"}')
    states = {}
    for name, state in SIGNED_IN.items():
        (here / f"{name}.calls").mkdir(parents=True)
        (here / name).write_text(f"#!{sys.executable}\n{TOOL}")
        (here / name).chmod(0o755)
        states[name] = {**state, "runs": [{}], "usd": 0.00606}

    def put(name, **new):
        states[name].update(new)
        (here / f"{name}.json").write_text(json.dumps(states[name]))

    def play(name, *runs):
        put(name, runs=list(runs))
        for old in (here / f"{name}.calls").iterdir():
            old.unlink()

    def calls(name):
        return [json.loads(p.read_text()) for p in sorted((here / f"{name}.calls").iterdir())]

    for name in states:
        put(name)
    path = [str(here), os.path.dirname(sys.executable), os.environ["PATH"]]
    monkeypatch.setenv("PATH", os.pathsep.join(path))
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("SANDBOX_WORKDIR", str(tmp_path / "work"))
    monkeypatch.setattr(session, "SANDBOX_WORKDIR", str(tmp_path / "work"))
    for name in list(os.environ):
        if name.startswith("HOSTED_") or name in (*THEIRS, "SWARM_HARD_ENGINE"):
            monkeypatch.delenv(name)
    monkeypatch.setenv("HOSTED_ENGINES", "claude")
    monkeypatch.setattr(session, "_usable", {})
    monkeypatch.setattr(crossreview, "_away", set())
    # what the stand-ins cannot show is taken as shown; tests of the probe empty this
    held = {(name, write) for name in states for write in (True, False)}
    monkeypatch.setattr(probe, "_held", held)
    return types.SimpleNamespace(play=play, calls=calls, put=put, home=home, bin=here)


@pytest.fixture
async def runs(pg, monkeypatch):
    """The `pg` schema, for the connections agent/hosted/session.py opens itself."""
    schema = await pg.fetchval("SELECT current_schema()")
    mark = "&" if "?" in DATABASE_URL else "?"
    monkeypatch.setenv("DATABASE_URL", f"{DATABASE_URL}{mark}search_path={schema}%2Cpublic")

    async def rows():
        return [dict(r) for r in await pg.fetch("SELECT * FROM hosted_runs ORDER BY run_id")]

    return rows


class Bao:
    """OpenBao's KV version 2, as much of it as the swarm calls, over HTTP."""

    def __init__(self):
        self.held = {"hosted-anthropic": {"api_key": KEY}, "hosted-openai": {"api_key": KEY},
                     "forgejo": {"token": "bot-token"}}  # fmt: skip
        self.sealed = False
        bao = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _answer(self, code, body):
                data = json.dumps(body).encode()
                self.send_response(code)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def _name(self):
                if bao.sealed or self.headers.get("X-Vault-Token") != "dev-root":
                    self._answer(503 if bao.sealed else 403, {"errors": []})
                    return None
                return self.path.removeprefix("/v1/secret/data/swarm/")

            def do_GET(self):
                if (name := self._name()) is None:
                    return
                if name in bao.held:
                    self._answer(200, {"data": {"data": bao.held[name]}})
                else:
                    self._answer(404, {"errors": []})

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                if (name := self._name()) is not None:
                    bao.held[name] = body["data"]
                    self._answer(200, {"data": {"version": 1}})

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()


@pytest.fixture
def bao(monkeypatch):
    fake = Bao()
    monkeypatch.setattr(openbao, "OPENBAO_ADDR", fake.url)
    monkeypatch.setattr(openbao, "OPENBAO_TOKEN", "dev-root")
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    monkeypatch.setenv("no_proxy", "127.0.0.1")
    yield fake
    fake.server.shutdown()
