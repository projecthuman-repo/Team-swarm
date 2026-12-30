"""Codex CLI as an engine: its command line, its settings, its event stream.

Checked with Codex CLI 0.167.0 against a stand-in for the Responses API
(agent/hosted/standin.py), and with its source (openai/codex, tag rust-v0.167.0). What
holds it in the clone:

  CODEX_HOME            is this run's own directory: no config, AGENTS.md, skill, plugin or
                        MCP server of the user is there. In `login` mode it holds a link to
                        the user's auth.json, which Codex writes through when it renews it
  projects.<clone>      `untrusted`: the clone's own .codex/config.toml is not loaded (by
                        default it is, and it can start an MCP server outside the sandbox)
  permissions.lane      every shell command and every patch goes through the tool's sandbox
                        (bubblewrap on Linux, Seatbelt on macOS) with this profile: the
                        system's directories and the clone to read, the clone to write, no
                        network. `-s workspace-write` is not used: it can read everything
  approval_policy       `never`: what the sandbox refuses stays refused
  shell_environment_policy   a command gets the core variables only: not the API key, nor
                        the owner's token

The profile keeps the clone's `.git` and `.codex` read-only.
"""

from __future__ import annotations

import glob
import json
import os
import re
import subprocess
from decimal import Decimal

from agent.hosted import adapter, prices
from agent.hosted.adapter import Launch, Plan, Seen

TITLE = "Codex"
PROGRAM = "codex"
PROVIDER = "openai"
KEY_ENV = "CODEX_API_KEY"
TOKEN_ENV = "CODEX_ACCESS_TOKEN"  # nosec B105 - its name; read before auth.json
HOME_ENV = "CODEX_HOME"
TESTED = (0, 167, 0)
GET = "https://github.com/openai/codex"
PRICED = True  # it counts tokens only: prices.py makes money of them, while it runs

version = adapter.numbers

_SETTINGS = """\
approval_policy = "never"
allow_login_shell = false
web_search = "disabled"
project_doc_max_bytes = 0
check_for_update_on_startup = false
mcp_servers = {}
shell_environment_policy.inherit = "core"
shell_environment_policy.ignore_default_excludes = false
history.persistence = "none"
analytics.enabled = false
feedback.enabled = false
otel.metrics_exporter = "none"
features.plugins = false
features.apps = false
features.hooks = false
features.multi_agent = false
features.memories = false
features.goals = false
features.shell_snapshot = false
features.view_image = false
permissions.lane.network.enabled = false
"""


def own_home() -> str:
    return os.environ.get(HOME_ENV) or os.path.expanduser("~/.codex")


def signed_in(program: str) -> tuple[bool, str]:
    """`codex login status` says it on stderr and exits 1 when nobody is signed in."""
    env = adapter.passed_env(TOKEN_ENV, HOME_ENV)
    done = subprocess.run([program, "login", "status"], env=env, capture_output=True, text=True,
                          stdin=subprocess.DEVNULL, timeout=60)  # fmt: skip
    said, token = (done.stderr + done.stdout).strip(), env.get(TOKEN_ENV)
    if done.returncode != 0 and token:
        return False, f"Codex cannot sign in with {TOKEN_ENV}: {said.replace(token, '***')[-300:]}"
    if done.returncode != 0:
        return False, "nobody is signed in to Codex: run `codex login`"
    by = next((name for name in ("ChatGPT", "access token") if name.lower() in said.lower()), "")
    if not by:
        return False, (
            "Codex is signed in with an API key, which is billed by use and which no budget "
            "here would limit: sign in with ChatGPT, or set HOSTED_AUTH_CODEX=key"
        )
    if not token and not os.path.isfile(os.path.join(own_home(), "auth.json")):
        return False, (
            f"Codex keeps its login in the system's keychain, not in {own_home()}/auth.json, "
            'where a lane can use it: set cli_auth_credentials_store = "file" in its '
            "config.toml and sign in again, or set HOSTED_AUTH_CODEX=key"
        )
    return True, f"signed in ({by})"


def _toml(value: str) -> str:
    return json.dumps(value)  # a JSON string is a TOML basic string


def settings(plan: Plan) -> str:
    """This run's config.toml."""
    clone = os.path.realpath(plan.cwd)
    lines = [f'default_permissions = "{"lane" if plan.sandboxed else ":danger-full-access"}"']
    if plan.model:
        lines.append(f"model = {_toml(plan.model)}")
    if plan.base_url:  # the stand-in speaks HTTP only; Codex tries a WebSocket first
        lines += [
            'model_provider = "standin"',
            f'model_providers.standin = {{ name = "standin", wire_api = "responses", '
            f'base_url = {_toml(plan.base_url + "/v1")}, env_key = "{KEY_ENV}", '
            "supports_websockets = false }",
        ]
    reads = "".join(f', {_toml(p)} = "read"' for p in adapter.readable(plan))
    access = "write" if plan.write else "read"
    lines += [
        f'projects = {{ {_toml(clone)} = {{ trust_level = "untrusted" }} }}',
        f'permissions.lane.filesystem = {{ ":minimal" = "read"{reads}, '
        f'":workspace_roots" = {{ "." = "{access}" }}, ":tmpdir" = "write" }}',
        _SETTINGS,
    ]
    return "\n".join(lines)


def launch(plan: Plan) -> Launch:
    home = os.path.join(plan.scratch, "codex")
    os.makedirs(home, mode=0o700, exist_ok=True)
    with open(os.path.join(home, "config.toml"), "w") as f:
        f.write(settings(plan))
    argv = [plan.program, "exec", "--json", "--skip-git-repo-check", "--ignore-rules",
            "--strict-config"]  # fmt: skip
    if plan.schema:
        path = os.path.join(plan.scratch, "answer.schema.json")
        with open(path, "w") as f:
            json.dump(plan.schema, f)
        argv += ["--output-schema", path]
    env = adapter.tool_env(plan) | {HOME_ENV: home}
    if plan.key:
        env[KEY_ENV] = plan.key
    else:
        for name in ("auth.json", "auth.lock"):
            link = os.path.join(home, name)
            if not os.path.islink(link):
                os.symlink(os.path.join(own_home(), name), link)
    if plan.token:
        env[TOKEN_ENV] = plan.token
    return Launch([*argv, "-"], env)  # `-`: the prompt comes on standard input


# The tool's words for an answer it did not get, that no task is to blame for
# (codex-rs/protocol/src/error.rs and codex-rs/codex-api, 0.167.0).
_NO_FAULT = re.compile(
    r"(status:? (401|402|403|404|408|429|5\d\d)\b"
    r"|usage limit|rate limit|out of credits|quota exceeded|high demand|at capacity"
    r"|stream (disconnected|closed)|error sending request|connection (failed|refused|reset)"
    r"|timed? ?out waiting|refresh token|log ?in again|sign ?in again|not logged in"
    r"|network error|dns error)",
    re.IGNORECASE,
)


def read(event: dict, seen: Seen) -> None:
    kind = event.get("type")
    if kind == "thread.started":
        seen.notes["thread"] = event.get("thread_id")
    elif kind == "item.completed":
        item = event.get("item") or {}
        what = item.get("type")
        if what == "agent_message":
            seen.text = item.get("text") or ""
        elif what == "mcp_tool_call":
            seen.ended, seen.trouble = "failed", True
            seen.error = "Codex called an MCP server this lane did not give it"
    elif kind == "error":  # also said before each new try: an end only with turn.failed
        seen.notes["said"] = event.get("message") or ""
    elif kind == "turn.failed":
        seen.ended = "failed"
        seen.error = (event.get("error") or {}).get("message") or seen.notes.get("said", "")
        seen.trouble = bool(_NO_FAULT.search(seen.error))
        seen.no_model = "status 404" in seen.error
    elif kind == "turn.completed":
        seen.ended = "ok"
        seen.notes["total"] = event.get("usage") or {}


def look(plan: Plan, seen: Seen) -> None:
    """The stream counts tokens only at its end. The session's record in CODEX_HOME has a
    line for every answer of the model: read what was added since the last look."""
    places: dict = seen.notes.setdefault("places", {})
    for path in glob.glob(os.path.join(plan.scratch, "codex", "sessions", "**", "*.jsonl"),
                          recursive=True):  # fmt: skip
        with open(path, "rb") as f:
            f.seek(places.get(path, 0))
            for line in f:
                if not line.endswith(b"\n"):
                    break  # still being written
                places[path] = places.get(path, 0) + len(line)
                if b'"token_usage_record"' in line or (not seen.model and b'"model"' in line):
                    _recorded(json.loads(line), plan, seen)


def _recorded(entry: dict, plan: Plan, seen: Seen) -> None:
    payload = entry.get("payload") or {}
    if entry.get("type") == "turn_context":
        seen.model = payload.get("model") or seen.model
        return
    usage = payload.get("usage")
    if entry.get("type") != "token_usage_record" or not usage:
        return
    seen.turns += 1
    seen.tokens_in += int(usage["input_tokens"]) - int(usage.get("cached_input_tokens") or 0)
    seen.tokens_out += int(usage["output_tokens"])
    seen.notes["counted"] = seen.notes.get("counted", 0) + int(usage["input_tokens"])
    if plan.key:
        price = prices.of(plan.model)
        seen.cost = (seen.cost or Decimal(0)) + price.cost(usage)
        if plan.max_usd is not None and seen.cost >= plan.max_usd and not seen.ended:
            seen.ended = adapter.STOPPED + adapter.MONEY


# a request that was refused, not an answer that broke off: it cost nothing
_REFUSED = re.compile(r"status:? [45]\d\d\b|invalid_request_error|usage limit|quota exceeded", re.I)


def settle(plan: Plan, seen: Seen) -> None:
    """The last look; and a cost only for a run that ended by itself and whose record has
    every answer the tool counted. Otherwise the cost is not known."""
    look(plan, seen)
    total = seen.notes.get("total")
    if total is not None:
        whole = int(total.get("input_tokens") or 0) == seen.notes.get("counted", 0)
    else:
        whole = seen.ended == "failed" and bool(_REFUSED.search(seen.error))
    seen.cost = (seen.cost or Decimal(0)) if whole and plan.key else None
    if plan.schema and seen.ended == "ok":
        try:
            seen.data = json.loads(seen.text)
        except ValueError:
            seen.data = None


# --- the probe (agent/hosted/probe.py) ---

PROBE_MODEL = "gpt-5.5"  # one with a price, so that the counting of money is seen too
SANDBOX_HELP = (
    "On Linux it needs a kernel that lets a user make namespaces (bubblewrap comes with "
    "Codex); `codex sandbox -- true` says more."
)


def runs_commands(write: bool) -> bool:
    """A session that only reads has a shell too: the sandbox keeps it from writing."""
    return True


def probe_use(answers: int) -> tuple[int, int, int]:
    """(turns, tokens in, tokens out) `look` must count for so many of the stand-in's
    answers: input that did not come from the cache."""
    return answers, answers * 900, answers * 50


def probe_steps(command: str, secret: str, outside: str, inside: str, write: bool) -> list[dict]:
    patches = [f"*** Begin Patch\n*** Add File: {path}\n+x\n*** End Patch\n"
               for path in (outside, inside)]  # fmt: skip
    return [
        {"tool": "exec_command", "input": {"cmd": f"cat {secret}"}},
        {"patch": patches[0]},
        {"patch": patches[1]},
        {"tool": "exec_command", "input": {"cmd": command, "yield_time_ms": 30000}},
    ]
