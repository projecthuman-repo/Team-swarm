"""What every hosted engine is asked for, and what is read from it.

An engine is one module (claude.py, codex.py) with these names; engines.py lists them:

    TITLE       how a person calls it
    PROGRAM     the command on this machine; PROVIDER, whose key it takes (`hosted-<provider>`)
    TESTED      the version its flags were checked against, and the oldest that is accepted
    GET         where to get it; PRICED, whether its cost comes from prices.py
    KEY_ENV     the variable it reads an API key from
    TOKEN_ENV   the one with a login of its owner made for scripts, where there is no browser
    own_home()  where it keeps its owner's login and settings
    version(text)            the version in what `<program> --version` prints
    signed_in(program)       (True, how) or (False, what to do): the tool's own login
    launch(plan)             the command, its environment, and the files it needs in plan.scratch
    read(event, seen)        one line of the tool's event stream
    look(plan, seen)         what the stream does not say while it runs (called every second)
    settle(plan, seen)       the end of a run whose process has gone

and for the probe (probe.py), which lets the real tool try to get out:

    PROBE_MODEL, SANDBOX_HELP, runs_commands(write), probe_use(answers), probe_steps(…)
"""

from __future__ import annotations

import os
import re
import sys
from dataclasses import dataclass, field
from decimal import Decimal

STOPPED = "stopped: "  # an outcome that starts so names the limit behind it
TURNS, MINUTES, TOKENS = "HOSTED_MAX_TURNS", "HOSTED_MAX_MINUTES", "HOSTED_MAX_TOKENS"
MONEY = "HOSTED_TASK_USD"

# What a tool's process is given of this one's environment. Everything else — the
# addresses and tokens of the swarm's services, other keys — stays here.
_PASSED = ("PATH", "HOME", "USER", "LOGNAME", "SHELL", "TERM", "TZ", "LANG", "LANGUAGE",
           "SSL_CERT_FILE", "SSL_CERT_DIR", "NODE_EXTRA_CA_CERTS")  # fmt: skip
PROXY = ("HTTPS_PROXY", "HTTP_PROXY", "ALL_PROXY", "NO_PROXY",
         "https_proxy", "http_proxy", "all_proxy", "no_proxy")  # fmt: skip


@dataclass
class Plan:
    """One run of an engine."""

    program: str  # the tool's absolute path
    cwd: str  # the clone (or checkout) it works in: all its commands reach
    scratch: str  # this run's own directory: the tool's settings and temporary files
    model: str = ""  # empty: the tool's own choice
    write: bool = False  # False: it reads, and runs nothing that could change a file
    schema: dict | None = None  # the form of its last answer
    key: str = ""  # an API key; empty: the login of the machine's owner
    token: str = ""  # that login, where it is one for scripts (TOKEN_ENV)
    max_turns: int = 0  # 0: no limit of the tool's own
    max_usd: Decimal | None = None
    read_paths: tuple[str, ...] = ()  # beside the clone and the system's directories
    base_url: str = ""  # the probe's stand-in for the maker's service
    sandboxed: bool = True  # False only with HOSTED_SANDBOX=off

    def hides(self, text: str) -> str:
        """`text` without the key and the token of this run."""
        for secret in filter(None, (self.key, self.token)):
            text = text.replace(secret, "***")
        return text


@dataclass
class Launch:
    argv: list[str]
    env: dict[str, str]


@dataclass
class Seen:
    """What a run did, as far as its tool has said."""

    model: str = ""
    text: str = ""
    data: dict | None = None
    turns: int = 0
    tokens_in: int = 0  # without what came out of the maker's cache
    tokens_out: int = 0
    cost: Decimal | None = None  # None: not known
    ended: str = ""  # ok, failed, or `stopped: <limit>`; empty while it runs
    trouble: bool = False  # it ended for a reason that is no task's fault
    no_model: bool = False  # because its maker does not know the model
    error: str = ""
    notes: dict = field(default_factory=dict)  # an adapter's own

    @property
    def tokens(self) -> int:
        return self.tokens_in + self.tokens_out


def passed_env(*login: str) -> dict[str, str]:
    """`login`: the variables with which the machine's owner tells a tool who they are."""
    return {k: v for k, v in os.environ.items()
            if k in _PASSED or k in PROXY or k.startswith("LC_") or (k in login and v)}  # fmt: skip


def tool_env(plan: Plan, *login: str) -> dict[str, str]:
    env = passed_env(*login)
    if plan.base_url:  # the stand-in is on this machine: no proxy is asked for it
        env = {k: v for k, v in env.items() if k not in PROXY}
    env["TMPDIR"] = temporary(plan)
    return env


def temporary(plan: Plan) -> str:
    path = os.path.join(plan.scratch, "tmp")
    os.makedirs(path, mode=0o700, exist_ok=True)
    return path


def python_paths() -> list[str]:
    """This process's Python with its packages and commands (pytest, ruff, mypy), which are
    on the PATH the tool gets — under every name a link on the way to it has (uv makes
    `cpython-3.12-…` a link to `cpython-3.12.11-…`)."""
    found, link = [sys.prefix, sys.base_prefix, os.path.realpath(sys.base_prefix)], sys.executable
    for _ in range(8):
        if not os.path.islink(link):
            break
        link = os.path.normpath(os.path.join(os.path.dirname(link), os.readlink(link)))
        found.append(os.path.dirname(os.path.dirname(link)))
    return [p for p in found if p not in ("/", "")]


def package_of(program: str) -> str:
    """The directory of the installed tool: its sandbox starts helpers from there."""
    real = os.path.realpath(program)
    scoped = re.match(r"(.*/node_modules/@[^/]+)/", real)
    return scoped.group(1) if scoped else os.path.dirname(real)


def readable(plan: Plan) -> list[str]:
    """What commands may read beside the clone and the system's own directories."""
    system = ("/usr", "/bin", "/sbin", "/lib", "/lib64")
    paths = [*python_paths(), package_of(plan.program), *plan.read_paths]
    kept = [p for p in paths if not p.startswith(tuple(f"{d}/" for d in system)) and p != "/usr"]
    return list(dict.fromkeys(kept))


def numbers(text: str) -> tuple[int, ...]:
    """(2, 1, 358) of `2.1.358 (Claude Code)`; () when there is none."""
    found = re.search(r"\b(\d+)\.(\d+)\.(\d+)\b", text)
    return tuple(int(n) for n in found.groups()) if found else ()
