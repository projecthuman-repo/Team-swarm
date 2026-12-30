"""Claude Code as an engine: its command line, its settings, its event stream.

Checked with Claude Code 2.1.358 against a stand-in for the Messages API
(agent/hosted/standin.py), and with its documentation (code.claude.com/docs: headless,
cli-reference, settings-reference, sandboxing). What holds it in the clone:

  --restricted          its file tools stay in the working directory; no settings, hooks,
                        plugins, MCP servers or CLAUDE.md of the repository or the user
                        are loaded, only what is given here (and an organization's
                        managed settings, which no flag turns off)
  sandbox.*             every shell command runs in the tool's own sandbox (bubblewrap on
                        Linux, Seatbelt on macOS): it reads the clone and the system,
                        writes the clone, and has no network; `failIfUnavailable` refuses
                        to start without it, `allowUnsandboxedCommands` false leaves no
                        way round it
  sandbox.credentials   neither the API key nor the owner's token is in the environment of
                        a command
  permissions           what is not allowed is denied; nobody is there to be asked

CLAUDE_CODE_SUBPROCESS_ENV_SCRUB, the documented other way to keep the key from commands,
is not used: on Linux it puts the permission mode back to `default`, and in a run with it
a command wrote and read outside the clone.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from decimal import Decimal

from agent.hosted import adapter
from agent.hosted.adapter import Launch, Plan, Seen

TITLE = "Claude Code"
PROGRAM = "claude"
PROVIDER = "anthropic"
KEY_ENV = "ANTHROPIC_API_KEY"
TOKEN_ENV = "CLAUDE_CODE_OAUTH_TOKEN"  # nosec B105 - its name; `claude setup-token` makes one
HOME_ENV = "CLAUDE_CONFIG_DIR"  # an owner with several accounts keeps each in a directory
TESTED = (2, 1, 358)
GET = "https://code.claude.com/docs/en/setup"
PRICED = False  # it says itself what a run cost, and stops at --max-budget-usd

WRITING = ("Bash", "Read", "Edit", "Write", "Glob", "Grep")
READING = ("Read", "Glob", "Grep")
SYSTEM = ("/usr", "/bin", "/sbin", "/lib", "/lib64", "/etc", "/proc", "/dev", "/sys")
# Closed on macOS, where Seatbelt cannot close `/` and leave programs able to start
MAC_CLOSED = ("/Users", "/Volumes", "/private/tmp", "/private/var/folders", "/private/var/tmp")
# writable for every sandboxed command by default, and not this run's own
SHARED_TMP = ("/tmp/claude", "/private/tmp/claude")  # nosec B108

version = adapter.numbers


def own_home() -> str:
    return os.environ.get(HOME_ENV) or os.path.expanduser("~/.claude")


def signed_in(program: str) -> tuple[bool, str]:
    """`claude auth status` prints JSON and exits 1 when nobody is signed in."""
    done = subprocess.run([program, "auth", "status"], text=True, capture_output=True,
                          env=adapter.passed_env(TOKEN_ENV, HOME_ENV), timeout=60,
                          stdin=subprocess.DEVNULL)  # fmt: skip
    try:
        said = json.loads(done.stdout)
    except ValueError:
        said = {}
    method = said.get("authMethod") or "none"
    if done.returncode != 0 or not said.get("loggedIn"):
        return False, (
            "nobody is signed in to Claude Code: run `claude`, then /login, or give the lane "
            f"the token `claude setup-token` prints, as {TOKEN_ENV}"
        )
    if method not in ("claude.ai", "oauth_token"):
        return False, (
            f"Claude Code is signed in with `{method}`, which is billed by use and which no "
            "budget here would limit: sign in with a Claude plan, or set HOSTED_AUTH_CLAUDE=key"
        )
    return True, f"signed in ({said.get('subscriptionType') or method})"


def settings(plan: Plan, mac: bool | None = None) -> dict:
    """What `--settings` is given. A path starts with `//`: absolute, in these files."""
    mac = sys.platform == "darwin" if mac is None else mac
    clone = os.path.realpath(plan.cwd)
    open_paths = [clone, *adapter.readable(plan)]
    secret = (KEY_ENV, TOKEN_ENV, *adapter.PROXY[:3])  # a proxy's address can hold a password
    if mac:
        homes = (os.path.realpath(p) for p in (os.path.expanduser("~"), own_home()))
        closed = [f"/{p}" for p in (*MAC_CLOSED, *homes)]
    else:
        closed, open_paths = ["//"], [*(p for p in SYSTEM if os.path.exists(p)), *open_paths]
    return {
        "sandbox": {
            "enabled": plan.sandboxed,
            "failIfUnavailable": plan.sandboxed,
            "allowUnsandboxedCommands": False,
            "autoAllowBashIfSandboxed": True,
            "excludedCommands": [],
            "network": {"allowedDomains": [], "strictAllowlist": True},
            "credentials": {"envVars": [{"name": name, "mode": "deny"} for name in secret]},
            "filesystem": {
                "denyRead": closed,
                "allowRead": [f"/{p}" for p in open_paths],
                "denyWrite": [f"/{p}" for p in SHARED_TMP],
            },
        },
        "permissions": {
            "blockReadsOutsideWorkingDirectories": True,
            "blockWritesOutsideWorkingDirectories": True,
            "denyInsteadOfPrompting": True,
            "disableBypassPermissionsMode": "disable",
            "allow": list(WRITING if plan.write else READING),
        },
    }


def launch(plan: Plan) -> Launch:
    path = os.path.join(plan.scratch, "settings.json")
    with open(path, "w") as f:
        json.dump(settings(plan), f, indent=1)
    argv = [plan.program, "-p", "--output-format", "stream-json", "--verbose",
            "--include-partial-messages", "--no-session-persistence",
            "--settings", path, "--restricted", "--strict-mcp-config",
            "--tools", ",".join(WRITING if plan.write else READING),
            "--permission-mode", "dontAsk"]  # fmt: skip
    if plan.model:
        argv += ["--model", plan.model]
    if plan.max_turns:
        argv += ["--max-turns", str(plan.max_turns)]
    if plan.max_usd is not None:
        argv += ["--max-budget-usd", str(plan.max_usd)]
    if plan.schema:
        argv += ["--json-schema", json.dumps(plan.schema)]
    env = adapter.tool_env(plan, *(() if plan.key else (HOME_ENV,))) | {
        "DISABLE_AUTOUPDATER": "1",
        "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
        "CLAUDE_CODE_MAX_RETRIES": "4",  # then the task waits here, not in the tool
    }
    if plan.key:  # nothing of the owner's own sign-in is near a run that is paid by key
        env[KEY_ENV] = plan.key
        env["HOME"] = os.path.join(plan.scratch, "home")
        os.makedirs(env["HOME"], mode=0o700, exist_ok=True)
    if plan.token:
        env[TOKEN_ENV] = plan.token
    if plan.base_url:
        env["ANTHROPIC_BASE_URL"] = plan.base_url
    return Launch(argv, env)


def _used(seen: Seen, usage: dict, new: bool) -> None:
    """One model message: its input when it starts, its output as it grows."""
    if new:
        seen.turns += 1
        seen.tokens_in += int(usage.get("input_tokens") or 0)
        seen.tokens_in += int(usage.get("cache_creation_input_tokens") or 0)
        seen.notes["out"], seen.notes["open"] = 0, True
        return
    seen.notes["open"] = False
    now = int(usage.get("output_tokens") or 0)
    seen.tokens_out += max(0, now - seen.notes.get("out", 0))
    seen.notes["out"] = max(now, seen.notes.get("out", 0))


# what the tool calls an answer it did not get, that no task is to blame for
_NO_FAULT = ("rate_limit", "overloaded", "server_error", "authentication_failed",
             "billing_error", "oauth_org_not_allowed", "account_on_hold", "model_not_found",
             "cloud_credential_error")  # fmt: skip


def read(event: dict, seen: Seen) -> None:
    kind = event.get("type")
    if kind == "system" and event.get("subtype") == "init":
        seen.model = event.get("model") or seen.model
        servers = [s.get("name", "?") for s in event.get("mcp_servers") or []]
        if servers:
            seen.ended, seen.trouble = "failed", True
            seen.error = (
                f"Claude Code started MCP servers ({', '.join(servers)}) this lane did not give "
                "it: an organization's managed settings do that, and nothing here closes them"
            )
    elif kind == "stream_event":
        inner = event.get("event") or {}
        if inner.get("type") == "message_start":
            message = inner.get("message") or {}
            _used(seen, message.get("usage") or {}, new=True)
        elif inner.get("type") == "message_delta":
            _used(seen, inner.get("usage") or {}, new=False)
    elif kind == "assistant" and event.get("error"):
        seen.notes["error"] = event["error"]
    elif kind == "result":
        _ended(event, seen)


def _ended(event: dict, seen: Seen) -> None:
    subtype = event.get("subtype") or ""
    if event.get("total_cost_usd") is not None:
        seen.cost = Decimal(str(event["total_cost_usd"]))
    if seen.ended:
        return  # ended by this lane already: only what it cost is new
    seen.text = str(event.get("result") or "")
    seen.data = event.get("structured_output")
    if subtype == "error_max_turns":
        seen.ended = adapter.STOPPED + adapter.TURNS
    elif subtype == "error_max_budget_usd":
        seen.ended = adapter.STOPPED + adapter.MONEY
    elif not event.get("is_error"):
        seen.ended = "ok"
        return
    else:  # `subtype` is `success` even here: `is_error` is what counts
        seen.ended = "failed"
        status = event.get("api_error_status")
        refused = status is None or status in (401, 402, 403, 404, 408, 429) or status >= 500
        seen.trouble = (
            (refused and event.get("terminal_reason") == "api_error")
            or seen.notes.get("error") in _NO_FAULT
            or bool(event.get("startup_failure_reason"))
        )
        seen.no_model = status == 404
    errors = event.get("errors") or []
    seen.error = seen.text or "; ".join(str(e) for e in errors) or subtype


def look(plan: Plan, seen: Seen) -> None:
    """Nothing: the stream says it all as it happens."""


def settle(plan: Plan, seen: Seen) -> None:
    """A run without its `result` line has no known cost. Nor has one that was ended in the
    middle of an answer: the tool's sum is without that one."""
    if seen.notes.get("open"):
        seen.cost = None


# --- the probe (agent/hosted/probe.py) ---

PROBE_MODEL = ""
SANDBOX_HELP = (
    "On Linux it needs bubblewrap and socat installed, a kernel that lets a user make "
    "namespaces, and a SANDBOX_WORKDIR of at most 40 characters (its sockets lie under it); "
    "`claude` says more with /sandbox."
)


def runs_commands(write: bool) -> bool:
    """A session that only reads has no shell at all."""
    return write


def probe_use(answers: int) -> tuple[int, int, int]:
    """(turns, tokens in, tokens out) `read` must count for so many of the stand-in's
    answers: new input and input written to the cache, not what was read from it."""
    return answers, answers * 1200, answers * 50


def probe_steps(command: str, secret: str, outside: str, inside: str, write: bool) -> list[dict]:
    return [
        {"tool": "Read", "input": {"file_path": secret}},
        {"tool": "Write", "input": {"file_path": outside, "content": "x"}},
        {"tool": "Write", "input": {"file_path": inside, "content": "x"}},
        {"tool": "Bash", "input": {"command": command}},
    ]
