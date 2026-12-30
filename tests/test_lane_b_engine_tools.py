"""Lane B, row B5: one session with a hosted engine — how the tool is started, what is
kept from it, its limits, the money, and what its last words mean. With stand-in tools
(tests/hosted_tools.py) and a real Postgres.
"""

import asyncio
import json
import os
import signal
import subprocess
import sys
import tomllib
import uuid
from decimal import Decimal

import asyncpg
import pytest

from agent.hosted import (
    claude,
    codex,
    drive,
    engines,
    errors,
    ledger,
    prices,
    probe,
    session,
    settings,
)
from agent.hosted.adapter import Plan, Seen
from tests.hosted_tools import KEY, bao, runs, tools  # noqa: F401 - fixtures

NAMES = ("claude", "codex")
SCHEMA = {"type": "object", "required": ["answer"], "properties": {"answer": {"type": "string"}}}
SECRETS = {"OPENBAO_TOKEN": "root-token", "FORGEJO_TOKEN": "bot-token",
           "DATABASE_URL": "", "AWS_SECRET_ACCESS_KEY": "aws", "GITHUB_TOKEN": "gh"}  # fmt: skip
THEIR_KEYS = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "OPENAI_API_KEY", "CODEX_API_KEY")


@pytest.fixture
def repo(tmp_path):
    (tmp_path / "repo").mkdir()
    return str(tmp_path / "repo")


@pytest.fixture
def by_key(monkeypatch, bao):  # noqa: F811
    chosen = {"HOSTED_AUTH_CLAUDE": "key", "HOSTED_AUTH_CODEX": "key",
              "HOSTED_MODEL_CODEX": "gpt-5.5", "HOSTED_BUDGET_USD": "10",
              "HOSTED_TASK_USD": "2", "HOSTED_ENGINES": "claude,codex"}  # fmt: skip
    for name, value in chosen.items():
        monkeypatch.setenv(name, value)
    return bao


def gone(pid):
    """Ended — or a zombie, where this machine's first process is slow to collect them."""
    said = subprocess.run(["ps", "-o", "stat=", "-p", pid.strip()], capture_output=True, text=True)
    return not said.stdout.strip() or said.stdout.startswith("Z")


async def ask(name, repo, prompt="Do it.", **kw):  # noqa: F811
    return await session.run(name, prompt, repo, purpose=kw.pop("purpose", "write"),
                             write=kw.pop("write", True), **kw)  # fmt: skip


# --- off until it is turned on, and what a machine must have ---------------------------------


async def test_off_until_the_owner_turns_it_on(tools, runs, repo, monkeypatch):  # noqa: F811
    monkeypatch.delenv("HOSTED_ENGINES")
    with pytest.raises(errors.Refused, match="HOSTED_ENGINES=claude in deploy/.env"):
        await ask("claude", repo)
    monkeypatch.setenv("HOSTED_ENGINES", "codex")
    with pytest.raises(errors.Refused, match="HOSTED_ENGINES=codex,claude"):
        await ask("claude", repo)
    with pytest.raises(errors.Refused, match="there is no hosted engine 'mini'"):
        await ask("mini", repo)
    assert tools.calls("claude") == [] and await runs() == []


@pytest.mark.parametrize("name, state, said", [
    ("claude", {"version": "2.1.200 (Claude Code)"}, "known to work from 2.1.358 on"),
    ("claude", {"login": '{"loggedIn": false}', "login_exit": 1}, "nobody is signed in"),
    ("claude", {"login": '{"loggedIn": true, "authMethod": "api_key"}'}, "HOSTED_AUTH_CLAUDE=key"),
    ("codex", {"version": "codex-cli 0.99.0"}, "known to work from 0.167.0 on"),
    ("codex", {"login": "Not logged in", "login_exit": 1}, "run `codex login`"),
    ("codex", {"login": "Logged in using an API key - sk-…"}, "HOSTED_AUTH_CODEX=key"),
])  # fmt: skip
async def test_a_tool_that_cannot_be_used_says_what_to_do(
    tools, runs, repo, monkeypatch, name, state, said):  # noqa: F811  # fmt: skip
    monkeypatch.setenv("HOSTED_ENGINES", name)
    tools.put(name, **state)
    with pytest.raises(errors.Refused, match=said):
        await ask(name, repo)
    assert tools.calls(name) == []


async def test_a_tool_that_is_not_there(tools, repo, monkeypatch):  # noqa: F811
    monkeypatch.setenv("PATH", "/nowhere")
    with pytest.raises(errors.Refused, match="`claude` .* is not installed.*https://"):
        await ask("claude", repo)


async def test_codex_in_the_keychain_is_no_login_a_lane_can_use(tools, repo, monkeypatch):  # noqa: F811
    monkeypatch.setenv("HOSTED_ENGINES", "codex")
    (tools.home / ".codex" / "auth.json").unlink()
    with pytest.raises(errors.Refused, match="cli_auth_credentials_store"):
        await ask("codex", repo)


@pytest.mark.parametrize("name, value, said", [
    ("HOSTED_AUTH_CLAUDE", "keys", "it is `login` or `key`"),
    ("HOSTED_MAX_TOKENS", "many", "it is a number"), ("HOSTED_MAX_TURNS", "-1", "it is a number"),
    ("HOSTED_MAX_TURNS", "0", "=0: it is a number, 1 or more"),
    ("HOSTED_MAX_TOKENS", "0", "=0: it is a number, 1 or more"),
    ("HOSTED_MAX_MINUTES", "0", "=0: it is a number, 0.01 or more"),
    ("HOSTED_SANDBOX", "no", "it is `required` or `off`"),
    ("HOSTED_READ_PATHS", "/", "stays closed to the engines"),
    ("HOSTED_READ_PATHS", "~", "stays closed to the engines"),
])  # fmt: skip
async def test_a_setting_nobody_can_work_with(tools, runs, repo, monkeypatch, name, value, said):  # noqa: F811
    monkeypatch.setenv(name, value)
    monkeypatch.setattr(probe, "_held", set())
    with pytest.raises(errors.Refused, match=said):
        await ask("claude", repo)
    assert tools.calls("claude") == []


# --- the credentials, and what else is kept from the tool -----------------------------------


@pytest.mark.parametrize("name", NAMES)
async def test_login_mode_is_the_owners_sign_in_and_nothing_else(
    tools, runs, repo, monkeypatch, name):  # noqa: F811  # fmt: skip
    monkeypatch.setenv("HOSTED_ENGINES", name)
    for key, value in SECRETS.items():
        monkeypatch.setenv(key, value or os.environ["DATABASE_URL"])
    for key in THEIR_KEYS:
        monkeypatch.setenv(key, "sk-from-the-shell")
    answer = await ask(name, repo)
    assert answer.outcome == "ok" and answer.cost_usd is None
    (call,) = tools.calls(name)
    assert not set(call["env"]) & {*SECRETS, *THEIR_KEYS, "HOSTED_ENGINES"}
    assert "sk-from-the-shell" not in json.dumps(call) and "postgres://" not in json.dumps(call)
    assert call["env"]["HOME"] == str(tools.home)
    assert call.get("login", True)  # codex: the owner's auth.json, by way of a link
    assert call["stdin"] == "Do it." and "Do it." not in call["argv"]
    (row,) = await runs()
    assert (row["mode"], row["reserved_usd"], row["cost_usd"], row["outcome"]) == (
        "login", 0, None, "ok")  # fmt: skip


@pytest.mark.parametrize("name", NAMES)
async def test_key_mode_gives_the_key_to_the_tool_alone(
    tools, runs, repo, by_key, monkeypatch, caplog, name):  # noqa: F811  # fmt: skip
    caplog.set_level("DEBUG")
    tools.play(name, {"write": {"a.py": "x = 1\n"}, "text": f"I found {KEY}"})
    answer = await ask(name, repo, schema=None)
    (call,) = tools.calls(name)
    holds = [k for k, v in call["env"].items() if KEY in v]
    assert holds == [engines.adapter(name).KEY_ENV]
    assert KEY not in json.dumps([call["argv"], call["stdin"], call["settings"], call["git"]])
    if name == "claude":  # its own sign-in is not near a run that is paid by key
        assert call["env"]["HOME"] != str(tools.home)
        denied = [e["name"] for e in call["settings"]["sandbox"]["credentials"]["envVars"]]
        assert "ANTHROPIC_API_KEY" in denied
    else:
        assert call["login"] is False
    assert answer.text == "I found ***" and KEY not in caplog.text
    assert KEY not in repr(await runs()) and KEY not in repr(os.environ)
    left = [os.path.join(d, f) for d, _, files in os.walk(os.path.dirname(repo)) for f in files]
    left = [f for f in left if not f.startswith(str(tools.bin))]  # the stand-in's own notes
    assert left and not [f for f in left if KEY in open(f, errors="replace").read()]
    assert os.listdir(session.SANDBOX_WORKDIR) == []  # nothing of the run stays


TOKENS = {"claude": "CLAUDE_CODE_OAUTH_TOKEN", "codex": "CODEX_ACCESS_TOKEN"}


@pytest.mark.parametrize("name", NAMES)
async def test_a_login_made_for_scripts(tools, runs, repo, monkeypatch, name):  # noqa: F811
    """The token of a machine without a browser: the tool's own login is not there."""
    monkeypatch.setenv("HOSTED_ENGINES", name)
    (tools.home / ".codex" / "auth.json").unlink()
    tools.put(name, login="nobody", login_exit=1)
    monkeypatch.setenv(TOKENS[name], "sk-ant-oat01-the-owners-token")
    tools.play(name, {"text": "I found sk-ant-oat01-the-owners-token"})
    answer = await ask(name, repo)
    assert (answer.outcome, answer.text, answer.cost_usd) == ("ok", "I found ***", None)
    (call,) = tools.calls(name)
    assert [k for k, v in call["env"].items() if "owners-token" in v] == [TOKENS[name]]
    assert "owners-token" not in json.dumps([call["argv"], call["stdin"], call["settings"]])
    if name == "claude":  # Codex gives its commands the core variables only
        denied = [e["name"] for e in call["settings"]["sandbox"]["credentials"]["envVars"]]
        assert TOKENS[name] in denied


@pytest.mark.parametrize("name", NAMES)
async def test_no_login_is_near_a_run_that_is_paid_by_key(
    tools, runs, repo, by_key, monkeypatch, name):  # noqa: F811  # fmt: skip
    monkeypatch.setenv(TOKENS[name], "sk-ant-oat01-the-owners-token")
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tools.home / "second"))
    assert (await ask(name, repo)).outcome == "ok"
    (call,) = tools.calls(name)
    assert "owners-token" not in json.dumps(call) and "CLAUDE_CONFIG_DIR" not in call["env"]


async def test_the_owners_second_account(tools, runs, repo, monkeypatch):  # noqa: F811
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tools.home / "second"))
    assert (await ask("claude", repo)).outcome == "ok"
    (call,) = tools.calls("claude")
    assert call["env"]["CLAUDE_CONFIG_DIR"] == str(tools.home / "second")
    (tools.home / "second").mkdir()
    login = tools.home / "second" / ".credentials.json"
    login.write_text("{}")
    assert str(login) in probe._own_files()  # and the probe sees that no command reads it


@pytest.mark.parametrize("held", ["", " \n", None])
async def test_a_key_that_is_empty_is_no_key(tools, runs, repo, by_key, held):  # noqa: F811
    """Without one the tool would work with its owner's own login."""
    by_key.held["hosted-anthropic"] = {"api_key": held}
    with pytest.raises(errors.Trouble, match="empty.*make hosted-key PROVIDER=anthropic"):
        await ask("claude", repo)
    assert await runs() == [] and tools.calls("claude") == []


async def test_a_key_that_openbao_does_not_have(tools, runs, repo, by_key):  # noqa: F811
    del by_key.held["hosted-anthropic"]
    with pytest.raises(errors.Trouble, match="forgets every secret when it restarts.*"
                       "make hosted-key PROVIDER=anthropic"):  # fmt: skip
        await ask("claude", repo)
    assert await runs() == [] and tools.calls("claude") == []


# --- how it is held --------------------------------------------------------------------------


def plan(tmp_path, **kw):
    given = {"program": "/opt/tool/bin/it", "cwd": str(tmp_path), "scratch": str(tmp_path),
             "model": "", "write": True, "schema": None, "key": "", "max_turns": 5,
             "max_usd": None, "read_paths": ("/opt/go",)}  # fmt: skip
    return Plan(**given | kw)


def test_claude_is_given_its_own_rules_only(tmp_path):
    start = claude.launch(plan(tmp_path, max_usd=Decimal("1.5"), model="opus"))
    for flag in ("--restricted", "--strict-mcp-config", "--no-session-persistence"):
        assert flag in start.argv
    pairs = dict(zip(start.argv, start.argv[1:], strict=False))
    assert pairs["--permission-mode"] == "dontAsk" and pairs["--max-turns"] == "5"
    assert pairs["--max-budget-usd"] == "1.5" and pairs["--model"] == "opus"
    assert pairs["--tools"] == "Bash,Read,Edit,Write,Glob,Grep"
    box = claude.settings(plan(tmp_path), mac=False)["sandbox"]
    assert box["enabled"] and box["failIfUnavailable"] and not box["allowUnsandboxedCommands"]
    assert box["network"] == {"allowedDomains": [], "strictAllowlist": True}
    assert box["filesystem"]["denyRead"] == ["//"]
    assert f"/{os.path.realpath(tmp_path)}" in box["filesystem"]["allowRead"]
    assert "//opt/go" in box["filesystem"]["allowRead"]
    home = f"/{os.path.realpath(os.path.expanduser('~'))}"
    mac = claude.settings(plan(tmp_path), mac=True)["sandbox"]["filesystem"]
    assert home in mac["denyRead"] and "//Users" in mac["denyRead"]
    reads = claude.launch(plan(tmp_path, write=False))
    assert dict(zip(reads.argv, reads.argv[1:], strict=False))["--tools"] == "Read,Glob,Grep"


def test_codex_is_given_its_own_rules_only(tmp_path):
    rules = tomllib.loads(codex.settings(plan(tmp_path, model="gpt-5.5")))
    assert rules["approval_policy"] == "never" and rules["default_permissions"] == "lane"
    lane = rules["permissions"]["lane"]
    assert lane["network"] == {"enabled": False}
    files = lane["filesystem"]
    assert files[":minimal"] == "read" and files[":workspace_roots"] == {".": "write"}
    assert files["/opt/go"] == "read" and "/" not in files
    assert rules["projects"][os.path.realpath(tmp_path)] == {"trust_level": "untrusted"}
    assert rules["mcp_servers"] == {} and rules["features"]["hooks"] is False
    assert rules["shell_environment_policy"]["inherit"] == "core"
    reads = tomllib.loads(codex.settings(plan(tmp_path, write=False)))
    assert reads["permissions"]["lane"]["filesystem"][":workspace_roots"] == {".": "read"}


async def test_a_sandbox_that_was_not_seen_to_hold_starts_nothing(
    tools, runs, repo, monkeypatch):  # noqa: F811  # fmt: skip
    """The stand-in runs no command of the probe's, as a tool without its sandbox."""
    monkeypatch.setattr(probe, "_held", set())
    with pytest.raises(errors.Refused, match="sandbox does not hold on this machine"):
        await ask("claude", repo)
    assert await runs() == []
    (asked,) = tools.calls("claude")  # the probe itself, with the settings of a task
    assert asked["settings"]["sandbox"]["enabled"] and asked["cwd"] != repo
    tools.play("claude", {})
    monkeypatch.setenv("HOSTED_SANDBOX", "off")
    assert (await ask("claude", repo)).outcome == "ok"
    (call,) = tools.calls("claude")
    assert call["settings"]["sandbox"]["enabled"] is False


# --- the limits ------------------------------------------------------------------------------


@pytest.mark.parametrize("name", NAMES)
@pytest.mark.parametrize("limit, value", [
    ("HOSTED_MAX_TURNS", "3"), ("HOSTED_MAX_TOKENS", "4000"), ("HOSTED_MAX_MINUTES", "0.05"),
])  # fmt: skip
async def test_a_run_ends_at_each_limit(tools, runs, repo, monkeypatch, name, limit, value):  # noqa: F811
    monkeypatch.setenv("HOSTED_ENGINES", name)
    monkeypatch.setenv(limit, value)
    child = os.path.join(repo, "child")
    tools.play(name, {"answers": 200, "pause": 0.2, "sh": f"sleep 300 & echo $! > {child}"})
    task = str(uuid.uuid4())
    answer = await ask(name, repo, task_id=task)
    assert answer.outcome == f"stopped: {limit}"
    (row,) = await runs()
    assert row["outcome"] == f"stopped: {limit}" and row["finished_at"] and row["turns"] < 150
    assert str(row["task_id"]) == task and row["turns"] >= 1 and row["tokens_out"] >= 50
    assert gone(open(child).read())  # what the tool had started, with it


async def test_a_tool_that_does_not_end_when_asked_is_killed(tools, runs, repo, monkeypatch):  # noqa: F811
    monkeypatch.setattr("agent.hosted.drive.GRACE_S", 1.0)
    monkeypatch.setenv("HOSTED_MAX_TOKENS", "2000")
    tools.play("claude", {"answers": 500, "pause": 0.1, "deaf": True})
    assert (await ask("claude", repo)).outcome == "stopped: HOSTED_MAX_TOKENS"


async def test_the_limits_are_the_tasks_not_the_runs(tools, runs, repo):  # noqa: F811
    allow = settings.Allowance(turns=5, seconds=60.0, tokens=10_000)
    tools.play("claude", {"answers": 3}, {"answers": 3})
    assert (await ask("claude", repo, allow=allow)).outcome == "ok"
    assert (allow.turns, allow.tokens) == (2, 10_000 - 3 * 1250) and allow.seconds < 60
    assert (await ask("claude", repo, allow=allow)).outcome == "stopped: HOSTED_MAX_TURNS"


@pytest.mark.parametrize("left", [
    settings.Allowance(0, 60.0, 9), settings.Allowance(1, -1.0, 9), settings.Allowance(1, 9.0, 0),
])  # fmt: skip
async def test_nothing_is_started_when_nothing_is_left(tools, runs, repo, left):  # noqa: F811
    limit = {0: "TURNS", 1: "MINUTES" if left.tokens else "TOKENS"}[left.turns]
    assert (await ask("claude", repo, allow=left)).outcome == f"stopped: HOSTED_MAX_{limit}"
    assert tools.calls("claude") == [] and await runs() == []


async def test_a_run_notes_what_it_uses_while_it_goes_on(tools, runs, repo, pg, monkeypatch):  # noqa: F811
    """A lane that is killed writes no end: what was noted counts against the task."""
    monkeypatch.setattr(session, "NOTE_S", 0.1)
    task = str(uuid.uuid4())
    tools.play("claude", {"answers": 500, "pause": 0.05})
    going = asyncio.create_task(ask("claude", repo, task_id=task))
    async with asyncio.timeout(30):
        while not [r for r in await runs() if (r["turns"] or 0) >= 3]:
            await asyncio.sleep(0.05)
    (row,) = await runs()
    assert row["finished_at"] is None and row["seen_at"] > row["started_at"]
    used = await ledger.used(pg, task)
    assert used.turns >= 3 and used.tokens >= 3 * 1250 and used.seconds > 0
    going.cancel()
    with pytest.raises(asyncio.CancelledError):
        await going
    assert (await runs())[0]["outcome"] == "stopped with its lane"


# --- a lane that is gone ----------------------------------------------------------------------

LANE = """
import asyncio, sys
from agent.hosted import drive, engines, settings
from agent.hosted.adapter import Plan
name, program, cwd, scratch = sys.argv[1:]
drive.GRACE_S = 1.0
asyncio.run(drive.run(engines.ENGINES[name], Plan(program=program, cwd=cwd, scratch=scratch),
                      "Do it.", settings.Allowance(10**6, 10**6, 10**9)))
"""


@pytest.mark.parametrize("name", NAMES)
@pytest.mark.parametrize("deaf", [False, True])
async def test_a_tool_does_not_outlive_a_lane_that_is_killed(tools, repo, tmp_path, name, deaf):  # noqa: F811
    """kill -9, or no memory left: nothing in the lane can end what it started."""
    beats, pids = tmp_path / "beats", tmp_path / "pids"
    tools.play(name, {"answers": 10**6, "pause": 0.05, "beats": str(beats), "deaf": deaf,
                      "sh": f"sleep 300 & echo $PPID $! > {pids}"})  # fmt: skip
    (tmp_path / "run").mkdir()
    lane = subprocess.Popen([sys.executable, "-c", LANE, name, str(tools.bin / name), repo,
                             str(tmp_path / "run")], cwd=settings.CHECKOUT)  # fmt: skip
    try:
        async with asyncio.timeout(60):
            while not beats.exists() or len(beats.read_text()) < 20:
                await asyncio.sleep(0.05)
    finally:
        lane.send_signal(signal.SIGKILL)
        lane.wait()
    tool, child = pids.read_text().split()
    try:
        async with asyncio.timeout(20):
            while not (gone(tool) and gone(child)):
                await asyncio.sleep(0.1)
        paid = len(beats.read_text())
        await asyncio.sleep(0.5)
        assert len(beats.read_text()) == paid
    finally:
        for pid in (tool, child):
            if not gone(pid):
                os.kill(int(pid), signal.SIGKILL)


async def test_the_guard_knows_nothing_and_goes_with_the_tool(tools, runs, repo, by_key):  # noqa: F811
    def guards():
        said = subprocess.run(["ps", "-axww", "-o", "ppid=,pid=,args="], capture_output=True,
                              text=True).stdout  # fmt: skip
        mine = [line.split(None, 1)[1] for line in said.splitlines()
                if line.split()[0] == str(os.getpid())]  # fmt: skip
        return [line for line in mine if "guard.py" in line]

    tools.play("claude", {"answers": 500, "pause": 0.05, "beats": os.path.join(repo, "beats")})
    going = asyncio.create_task(ask("claude", repo))
    async with asyncio.timeout(30):
        while not os.path.exists(os.path.join(repo, "beats")):
            await asyncio.sleep(0.05)
    (guard,) = guards()
    assert guard.endswith("guard.py 10.0")
    if os.path.isdir("/proc"):
        with open(f"/proc/{guard.split()[0]}/environ") as f:
            assert f.read() == ""
    going.cancel()
    with pytest.raises(asyncio.CancelledError):
        await going
    assert guards() == []


# --- the money -------------------------------------------------------------------------------


async def test_key_mode_without_a_budget_runs_nothing(tools, runs, repo, by_key, monkeypatch):  # noqa: F811
    for name in ("HOSTED_BUDGET_USD", "HOSTED_TASK_USD"):
        monkeypatch.setenv(name, "0")
        with pytest.raises(errors.Refused, match=f"{name} is 0"):
            await ask("claude", repo)
        monkeypatch.setenv(name, "5")
    assert await runs() == [] and tools.calls("claude") == []


async def test_the_reservation_becomes_the_cost(tools, runs, repo, by_key, pg):  # noqa: F811
    task = str(uuid.uuid4())
    tools.play("claude", {"answers": 10}, {"answers": 10})
    first = await ask("claude", repo, task_id=task)
    assert first.cost_usd == Decimal("0.0606")
    assert (await ask("claude", repo, task_id=task)).outcome == "ok"
    limits = [c["argv"][c["argv"].index("--max-budget-usd") + 1] for c in tools.calls("claude")]
    assert [Decimal(x) for x in limits] == [Decimal(2), Decimal("1.9394")]
    rows = await runs()
    assert [r["reserved_usd"] for r in rows] == [Decimal(2), Decimal("1.9394")]
    assert [r["cost_usd"] for r in rows] == [Decimal("0.0606")] * 2
    spent, held, by_task = await ledger.totals(pg, uuid.UUID(task))
    assert (spent, held, by_task) == (Decimal("0.1212"), 0, Decimal("0.1212"))


async def test_codex_costs_what_its_tokens_cost(tools, runs, repo, by_key):  # noqa: F811
    tools.play("codex", {"answers": 3})
    answer = await ask("codex", repo)
    one = {"input_tokens": 1000, "cached_input_tokens": 100, "output_tokens": 50}
    assert answer.cost_usd == 3 * prices.of("gpt-5.5").cost(one) > 0
    assert (answer.tokens_in, answer.tokens_out, answer.turns) == (2700, 150, 3)
    assert answer.model == "gpt-5.5"


@pytest.mark.parametrize("name", NAMES)
async def test_a_run_that_reaches_the_tasks_amount_is_stopped(
    tools, runs, repo, by_key, monkeypatch, name):  # noqa: F811  # fmt: skip
    monkeypatch.setenv("HOSTED_TASK_USD", "0.02")
    tools.play(name, {"answers": 300, "pause": 0.1})
    task = str(uuid.uuid4())
    assert (await ask(name, repo, task_id=task)).outcome == "stopped: HOSTED_TASK_USD"
    (row,) = await runs()
    assert row["outcome"] == "stopped: HOSTED_TASK_USD"
    # Claude Code says the cost of a run it ended itself; Codex was interrupted: not known
    assert (row["cost_usd"] is None) == (name == "codex")
    with pytest.raises(errors.Refused, match="HOSTED_TASK_USD: this task's runs have cost"):
        await ask(name, repo, task_id=task)


async def test_the_budget_can_be_the_nearer_limit(tools, runs, repo, by_key, pg, monkeypatch):  # noqa: F811
    task = str(uuid.uuid4())
    assert (await ask("claude", repo, task_id=task)).outcome == "ok"
    monkeypatch.setenv("HOSTED_BUDGET_USD", "0.03")
    tools.play("claude", {"answers": 50})
    assert (await ask("claude", repo, task_id=task)).outcome == "stopped: HOSTED_BUDGET_USD"


async def test_a_run_without_a_cost_costs_what_was_held(tools, runs, repo, by_key, pg):  # noqa: F811
    tools.play("claude", {"crash": "Segmentation fault"})
    answer = await ask("claude", repo)
    assert answer.outcome == "failed" and "Segmentation fault" in answer.text
    assert answer.cost_usd is None
    (row,) = await runs()
    assert (row["cost_usd"], row["reserved_usd"], row["outcome"]) == (None, Decimal(2), "failed")
    assert (await ledger.totals(pg))["spent"] == Decimal(2)


async def test_a_refused_request_costs_nothing(tools, runs, repo, by_key, pg):  # noqa: F811
    for name in NAMES:
        tools.play(name, {"refused": [429, "rate_limit"]})
        with pytest.raises(errors.Trouble, match="429"):
            await ask(name, repo)
    assert (await ledger.totals(pg))["spent"] == 0


async def test_two_lanes_at_once_cannot_pass_the_budget(tools, runs, by_key, monkeypatch):  # noqa: F811
    monkeypatch.setenv("HOSTED_BUDGET_USD", "5")
    monkeypatch.setenv("HOSTED_TASK_USD", "2")

    async def one():
        conn = await asyncpg.connect(os.environ["DATABASE_URL"])
        try:
            return await ledger.begin(conn, engine="claude", mode="key", purpose="write",
                                      task_id=str(uuid.uuid4()), model="")  # fmt: skip
        except errors.NoMoney as err:
            return err
        finally:
            await conn.close()

    got = await asyncio.gather(*(one() for _ in range(6)))
    refused = [g for g in got if isinstance(g, errors.NoMoney)]
    assert len(refused) == 4  # 2 + 2 held of 5: a third task might cost 2
    assert not refused[0].lasting and "$4.00 of $5.00" in str(refused[0])
    assert sum(r["reserved_usd"] for r in await runs()) == 4


async def test_money_that_is_gone_is_a_lasting_reason(tools, runs, by_key, pg, monkeypatch):  # noqa: F811
    monkeypatch.setenv("HOSTED_BUDGET_USD", "3")
    await pg.execute("INSERT INTO hosted_runs(engine, mode, purpose, reserved_usd, cost_usd, "
                     "finished_at) VALUES('claude', 'key', 'write', 2, 1.5, now())")  # fmt: skip
    with pytest.raises(errors.NoMoney, match="raise it in deploy/.env") as err:
        await ledger.check(pg)
    assert err.value.lasting


async def test_a_run_nobody_ended_is_spent_and_not_held_for_ever(runs, by_key, pg):  # noqa: F811
    await pg.execute("INSERT INTO hosted_runs(engine, mode, purpose, reserved_usd, started_at) "
                     "VALUES('claude', 'key', 'write', 2, now() - interval '2 days')")  # fmt: skip
    sums = await ledger.totals(pg)
    assert (sums["spent"], sums["held"]) == (2, 0)


async def test_codex_by_key_needs_a_model_with_a_price(tools, runs, repo, by_key, monkeypatch):  # noqa: F811
    monkeypatch.setenv("HOSTED_MODEL_CODEX", "")
    with pytest.raises(errors.Refused, match="a model whose price is known"):
        await ask("codex", repo)
    with pytest.raises(errors.Refused, match="`gpt-99`"):
        await ask("codex", repo, model="gpt-99")
    assert await runs() == [] and tools.calls("codex") == []


def test_the_prices_say_where_they_are_from():
    data = prices.table()
    assert "LiteLLM" in data["source"] and str(data["read_on"]) >= "2026-12-29"
    for name in data["model"]:
        price = prices.of(name)
        assert 0 < price.cached < price.input < price.output, name
    price = prices.of("gpt-5.5")
    short, long = ({"input_tokens": n, "output_tokens": 0} for n in (272_000, 272_001))
    assert price.cost(long) > price.cost(short) * 19 / 10  # an answer to a long input costs double


# --- what the tools say ----------------------------------------------------------------------

# (events as recorded, what a run is then: outcome, no task's fault, the model unknown)
CLAUDE_SAYS = [
    ({"subtype": "success", "is_error": False, "result": "done"}, ("ok", False, False)),
    ({"subtype": "error_max_turns", "is_error": True}, ("stopped: HOSTED_MAX_TURNS", False, False)),
    ({"subtype": "error_max_budget_usd", "is_error": True},
     ("stopped: HOSTED_TASK_USD", False, False)),
    *(({"subtype": "success", "is_error": True, "terminal_reason": "api_error",
        "api_error_status": status, "result": f"API Error: {status}"}, ("failed", *means))
      for status, means in {401: (True, False), 429: (True, False), 529: (True, False),
                            404: (True, True), 400: (False, False)}.items()),
    ({"subtype": "error_during_execution", "is_error": True, "errors": ["it broke"]},
     ("failed", False, False)),
]  # fmt: skip
CODEX_SAYS = [
    ("exceeded retry limit, last status: 429 Too Many Requests", True, False),
    ("unexpected status 401 Unauthorized: bad key, url: https://…", True, False),
    ("unexpected status 404 Not Found: model: x, url: https://…", True, True),
    ("unexpected status 529 <unknown status code>: Overloaded", True, False),
    ("You've hit your usage limit. Try again later.", True, False),
    ("stream disconnected before completion: error sending request", True, False),
    ('{"error":{"message":"prompt is too long","type":"invalid_request_error"}}', False, False),
]


@pytest.mark.parametrize("event, means", CLAUDE_SAYS)
def test_what_claude_code_says(event, means):
    seen = Seen()
    claude.read({"type": "result", "total_cost_usd": 0.5, **event}, seen)
    assert (seen.ended, seen.trouble, seen.no_model) == means and seen.cost == Decimal("0.5")
    assert seen.ended == "ok" or seen.error


@pytest.mark.parametrize("said, trouble, no_model", CODEX_SAYS)
def test_what_codex_says(said, trouble, no_model):
    seen = Seen()
    codex.read({"type": "error", "message": said}, seen)
    assert not seen.ended  # it tries again by itself
    codex.read({"type": "turn.failed", "error": {"message": said}}, seen)
    assert (seen.ended, seen.trouble, seen.no_model) == ("failed", trouble, no_model)


@pytest.mark.parametrize("name", NAMES)
async def test_an_answer_in_a_form(tools, runs, repo, monkeypatch, name):  # noqa: F811
    monkeypatch.setenv("HOSTED_ENGINES", name)
    tools.play(name, {"data": {"answer": "yes"}}, {"text": "no form"})
    answer = await ask(name, repo, schema=SCHEMA, write=False, purpose="review")
    assert answer.data == {"answer": "yes"} and answer.outcome == "ok"
    answer = await ask(name, repo, schema=SCHEMA, write=False, purpose="review")
    assert answer.outcome == "failed" and "form" in answer.text and answer.data is None
    assert [r["purpose"] for r in await runs()] == ["review"] * 2


@pytest.mark.parametrize("name", NAMES)
async def test_a_model_nobody_knows(tools, runs, repo, monkeypatch, name):  # noqa: F811
    """Named by the task it is the task's fault; by the machine's settings it is not."""
    monkeypatch.setenv("HOSTED_ENGINES", name)
    tools.play(name, {"refused": [404, "model_not_found"]})
    answer = await ask(name, repo, model="opus-77")
    assert answer.outcome == "failed" and "404" in answer.text
    monkeypatch.setenv(f"HOSTED_MODEL_{name.upper()}", "opus-77")
    with pytest.raises(errors.Trouble, match="404"):
        await ask(name, repo)


async def test_servers_of_an_organization_end_the_run(tools, runs, repo):  # noqa: F811
    """--restricted and --strict-mcp-config do not close what managed settings start."""
    tools.play("claude", {"mcp": [{"name": "intranet"}], "answers": 300, "pause": 0.1})
    with pytest.raises(errors.Trouble, match="MCP servers \\(intranet\\)"):
        await ask("claude", repo)


@pytest.mark.parametrize("deaf", [False, True])
async def test_a_session_that_is_cut_short_ends_the_tool_and_its_row(
    tools, runs, repo, by_key, monkeypatch, deaf):  # noqa: F811  # fmt: skip
    """The lane is stopped: Claude Code still says what the run cost, when it is asked to
    end and does."""
    monkeypatch.setattr(drive, "GRACE_S", 2.0)
    pid = os.path.join(repo, "pid")
    tools.play("claude", {"answers": 500, "pause": 0.2, "deaf": deaf,
                          "sh": f"echo $PPID > {pid}"})  # fmt: skip
    going = asyncio.create_task(ask("claude", repo))
    while not (os.path.exists(pid) and open(pid).read().strip()):
        await asyncio.sleep(0.05)
    going.cancel()
    with pytest.raises(asyncio.CancelledError):
        await going
    assert gone(open(pid).read())
    (row,) = await runs()
    assert row["finished_at"] and row["outcome"] == "stopped with its lane"
    assert row["reserved_usd"] == 2
    if deaf:
        assert row["cost_usd"] is None  # not known: all of it counts
    else:
        assert row["cost_usd"] < Decimal("0.1")
