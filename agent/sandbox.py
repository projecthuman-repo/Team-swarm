"""Sandboxed engine execution with a green-build gate and grounded repair.

The agent container itself is already egress-less (Tier A: internal-only
network; Tier B: default-deny NetworkPolicy + Istio ambient). The engine
(aider baseline, nano-claude-code option) runs headless against the
OpenAI-compatible endpoint — directly (Ollama/vLLM) or through the
Headroom compression proxy (v4.1 T1.3, HEADROOM_ENABLED=1).

v4.1 T2.1/T2.6 — green-build gate + grounded repair loop:
after the engine run, `ruff check` + `pytest -q` execute inside the
workspace. On red, the ACTUAL tool output (never "please re-check
yourself" — intrinsic self-correction is verified not to work) is
appended to a repair message and the engine re-runs, at most
MAX_REPAIR_CYCLES times. Still red -> PoisonError -> no push, the task
fails (term(); morning triage opens a needs-human issue — review R13).

Executable *skills* remain a separate, stricter boundary
(skills/run_skill.sh; gVisor/Kata on Tier B). Never on the host kernel.
"""

from __future__ import annotations

import asyncio
import contextlib
import contextvars
import errno
import json
import logging
import os
import re
import shlex
import shutil
import signal
import tempfile
import time
import tomllib
from dataclasses import dataclass, field

from agent import (
    acceptance,
    canon,
    checks_profile,
    engines,
    model_there,
    model_turns,
    sealed_gate,
    services,
    stack_gate,
    strays,
    toolchain,
)
from agent.budget import ValkeyBudget
from agent.openbao import git_auth

log = logging.getLogger("sandbox")

FORGEJO_URL = os.environ.get("FORGEJO_URL", "http://forgejo:3000")
FORGEJO_OWNER = os.environ.get("FORGEJO_OWNER", "swarm")
FORGEJO_REPO = os.environ.get("FORGEJO_REPO", "sandbox-repo")
FORGEJO_BOT_USER = os.environ.get("FORGEJO_BOT_USER", "swarm-bot")
MODEL = os.environ.get("AIDER_MODEL", "ollama/maxwell1500/ornith-9b:Q4_K_M")
# Q1: an empty value is unset (compose passes ${AIDER_EDITOR_MODEL:-})
EDITOR_MODEL = os.environ.get("AIDER_EDITOR_MODEL") or MODEL
OLLAMA_API_BASE = os.environ.get("OLLAMA_API_BASE", "http://localhost:11434")
TASK_TIMEOUT_S = int(os.environ.get("TASK_TIMEOUT_S", "1800"))

# Workspace policy (Lean & Precise L1.6): every task works in a fresh
# `task-*` dir under SANDBOX_WORKDIR (the size-capped tmpfs in the agent
# containers). The dir's mtime is a heartbeat, refreshed before every
# bounded step, so reap_orphans() on worker boot removes only dirs that no
# live task has touched for TASK_TIMEOUT_S (crashed or killed workers).
SANDBOX_WORKDIR = os.environ.get("SANDBOX_WORKDIR") or tempfile.gettempdir()

# Headroom token-compression proxy (v4.1 W1). When enabled, the engine's
# OpenAI-compatible traffic goes agent -> headroom -> (LiteLLM ->) model.
# Budgets keep metering what the engine actually sends (post-compression).
HEADROOM_ENABLED = os.environ.get("HEADROOM_ENABLED", "") == "1"
HEADROOM_URL = os.environ.get("HEADROOM_URL", "http://headroom:8787/v1")

# Green-build gate (v4.1 T2.1)
MAX_REPAIR_CYCLES = int(os.environ.get("MAX_REPAIR_CYCLES", "2"))
QUALITY_CHECK_TIMEOUT_S = int(os.environ.get("QUALITY_CHECK_TIMEOUT_S", "300"))
QUALITY_CHECKS = os.environ.get("QUALITY_CHECKS", "ruff check .;pytest -q")
# Two-stage gate (Lean & Precise L2.1): a fast lint of the changed Python
# files first; red there returns at once (seconds, not a pytest run) and the
# repair prompt carries only that output. Green -> QUALITY_CHECKS + verify_cmd.
# --force-exclude keeps stage 1 a subset of stage 2: ruff ignores its
# exclude/extend-exclude for explicitly passed paths without it.
QUALITY_FAST_CHECK = os.environ.get("QUALITY_FAST_CHECK", "ruff check --force-exclude")

# Reproduction-test-first policy (v4.1 T2.2)
REPRO_TEST_POLICY = os.environ.get("REPRO_TEST_POLICY", "1") == "1"

# aider | nano-claude-code | codex | mini-swe-agent | openhands (Q12: agent/engines)
ENGINE = os.environ.get("AGENT_ENGINE", "aider")
ENGINE_CMD = os.environ.get("AGENT_ENGINE_CMD", "")

# Code-quality round Q2 — the guidance and the model's documented settings.
# The swarm's guidance files live beside the agent's code (/app in the image).
AGENT_HOME = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
GUIDANCE_DEFAULT = "AGENTS.md,identity.md,user.md,guardrails.md,karpathy-guidelines.md"
# v4.2 T7.5: what an engine is given stays within Codex's project_doc_max_bytes
# default (32 KiB, codex-rs/config at rust-v0.167.0) — beyond it Codex truncates.
GUIDANCE_MAX_BYTES = 32 * 1024
# The model card of deepreinforce-ai/Ornith-1.0-9B: every assistant turn opens
# with a <think> block; recommended sampling temperature 0.6, top_p 0.95,
# top_k 20 (Qwen's documentation for the same values: no greedy decoding).
ORNITH_TEMPERATURE, ORNITH_TOP_P, ORNITH_TOP_K = 0.6, 0.95, 20


def guidance_files() -> list[str]:
    """SWARM_GUIDANCE_FILES (comma-separated; relative names are beside the
    agent's code), default the five files the image ships; set empty, none."""
    raw = os.environ.get("SWARM_GUIDANCE_FILES")
    raw = GUIDANCE_DEFAULT if raw is None else raw
    names = [n.strip() for n in raw.split(",") if n.strip()]
    return [n if os.path.isabs(n) else os.path.join(AGENT_HOME, n) for n in names]


def model_settings_on() -> bool:
    return os.environ.get("SWARM_MODEL_SETTINGS", "1") != "0"


def model_num_ctx() -> int:
    """F-10: the one window (tokens) every request of an engine names to Ollama.
    aider names another for each request, and Ollama then loads the model anew and
    forgets what it read. Compose and `make agent` give an agent OLLAMA_CONTEXT_LENGTH
    only with MODEL_ONE_WINDOW=1; not there (0): aider's own, as before."""
    return int(os.environ.get("OLLAMA_CONTEXT_LENGTH") or 0)


def engine_env(env: dict) -> dict:
    """The engine's environment. For aider with one window (F-10) also a fixed hash
    seed: it keeps its read-only files in a set, so without one each repair names
    them in another order and Ollama reads all of it again."""
    if ENGINE != "aider" or not model_num_ctx():
        return env
    return {**env, "PYTHONHASHSEED": "0"}


PROFILE = ("use_temperature", "top_p", "top_k", "edit_format", "editor_edit_format",
           "reasoning_tag")  # fmt: skip


def model_profiles() -> dict[str, dict]:
    """MODEL_PROFILES (scripts/models.sh writes it): name -> what the catalogue says."""
    found = {}
    for one in filter(None, os.environ.get("MODEL_PROFILES", "").split(";")):
        name, *values = one.strip().split("|")
        said = {k: v for k, v in zip(PROFILE, values, strict=False) if v}
        found[name] = {k: float(v) if k in ("use_temperature", "top_p") else int(float(v))
                       if k == "top_k" else v for k, v in said.items()}  # fmt: skip
    return found


def _known_by_aider(some: list[str], profiles: dict, names: list[str]) -> list[dict]:
    """An entry takes the place of all that aider knows of a model — how it wants changes,
    whether it gets the map of the repository. So for one whose catalogue entry does not say
    how it wants changes there is none, but aider's own `aider/extra_params`, which is added
    to whatever a model has. It is added to every model: sampling goes in only when all of
    `names` have the same."""
    if not some:
        return []
    extra = {}
    if set(names) <= set(some) and len({str(profiles[n]) for n in some}) == 1:
        extra = {k.removeprefix("use_"): v for k, v in profiles[some[0]].items()
                 if k in ("use_temperature", "top_p", "top_k")}  # fmt: skip
    if model_num_ctx():
        extra["num_ctx"] = model_num_ctx()
    return [{"name": "aider/extra_params", "extra_params": extra}] if extra else []


def _profile_entry(name: str, said: dict) -> dict:
    extra = {k: said[k] for k in ("top_p", "top_k") if k in said}
    if model_num_ctx():
        extra["num_ctx"] = model_num_ctx()
    return {"name": name, **{k: v for k, v in said.items() if k not in extra},
            "extra_params": extra}  # fmt: skip


def model_settings(names: list[str]) -> list[dict]:
    """aider model-settings entries (its ModelSettings fields) for each Ornith
    model among `names`: the maker's sampling and reasoning tag. The edit
    formats are the ones aider chooses for these names without an entry
    (whole; editor-whole), kept as they are. Ollama takes top_k as an option
    (litellm maps it); an OpenAI-compatible server (vLLM) takes it outside the
    OpenAI schema, so it goes in extra_body there."""
    entries, profiles = [], model_profiles()
    entries += _known_by_aider([n for n in dict.fromkeys(names) if n in profiles
                                and "edit_format" not in profiles[n]], profiles, names)  # fmt: skip
    for name in dict.fromkeys(names):
        if name in profiles:  # A1: a model of the catalogue that somebody chose
            if "edit_format" in profiles[name]:
                entries.append(_profile_entry(name, profiles[name]))
            continue
        if "ornith" not in name.lower():
            continue
        extra: dict = {"top_p": ORNITH_TOP_P}
        if name.split("/", 1)[0] in ("ollama", "ollama_chat"):
            extra["top_k"] = ORNITH_TOP_K
            if model_num_ctx():
                extra["num_ctx"] = model_num_ctx()
        else:
            extra["extra_body"] = {"top_k": ORNITH_TOP_K}
        entries.append({
            "name": name,
            "edit_format": "whole",
            "editor_edit_format": "editor-whole",
            "use_temperature": ORNITH_TEMPERATURE,
            "reasoning_tag": "think",
            "extra_params": extra,
        })  # fmt: skip
    return entries


def _within_bound(paths: list[str], limit: int = GUIDANCE_MAX_BYTES) -> list[str]:
    """The files, in order, whose sizes fit `limit` (GUIDANCE_MAX_BYTES) together;
    a missing file or one that does not fit is left out with a warning."""
    kept, total = [], 0
    for path in paths:
        try:
            size = os.path.getsize(path)
        except OSError:
            log.warning("guidance file %s not found; not given to the engine", path)
            continue
        if total + size > limit:
            log.warning("guidance file %s left out: over the %d-byte bound", path,
                        GUIDANCE_MAX_BYTES)  # fmt: skip
            continue
        kept.append(path)
        total += size
    return kept


def _bounded_guidance(files: list[str], target_doc: str | None) -> list[str]:
    """Q16 (C02): the target's own AGENTS.md has the bound first and the swarm's
    files fill what is left; the order stays the swarm's files, then the target's."""
    own = _within_bound([target_doc]) if target_doc else []
    room = GUIDANCE_MAX_BYTES - sum(os.path.getsize(p) for p in own)
    return _within_bound(files, room) + own


# R21's rule 7 (feature/lean-precise's AGENTS.md), given instead of Q7's when BLOCKED_EXIT=0
RULE7_BEFORE_Q7 = (
    "7. If a task is impossible or underspecified, fail it with a clear reason —\n"
    "   that routes it to morning triage as a `needs-human` issue. Do not thrash.\n"
)


def _rule(n: int) -> re.Pattern:
    """Rule `n` of AGENTS.md's numbered list, up to the next rule or a blank line."""
    return re.compile(rf"(?ms)^{n}\. .*?(?=^\d+\. |^$)")


def rendered_guidance(files: list[str], workdir: str) -> list[str]:
    """Q16 (C50): with BLOCKED_EXIT=0 or PROTECT_TESTS=0 the swarm's AGENTS.md is
    given as a copy in the task's workdir without the rule the switch turned off
    (rule 7 as before Q7; rule 8 left out). AGENTS.md itself is unchanged."""
    own = os.path.realpath(os.path.join(AGENT_HOME, "AGENTS.md"))
    if (blocked_exit_on() and protect_tests_on()) or own not in map(os.path.realpath, files):
        return files
    with open(own) as f:
        text = f.read()
    if not blocked_exit_on():
        text = _rule(7).sub(lambda m: RULE7_BEFORE_Q7, text, count=1)
    if not protect_tests_on():
        text = _rule(8).sub("", text, count=1)
    copy = os.path.join(workdir, "guidance", "AGENTS.md")
    os.makedirs(os.path.dirname(copy), exist_ok=True)
    with open(copy, "w") as f:
        f.write(text)
    return [copy if os.path.realpath(p) == own else p for p in files]


def codex_model() -> str:
    """The model `codex exec` is told to use (`-m`): CODEX_MODEL, else the
    engine model without aider's provider prefix (`ollama/<tag>` -> `<tag>`).

    With `--oss` and no `-m` the pinned CLI forces its own default,
    `gpt-oss:20b`, and asks Ollama to pull it (review of R7). The name must
    equal the tag Ollama lists, or Codex asks Ollama to pull it.
    """
    return os.environ.get("CODEX_MODEL") or MODEL.removeprefix("ollama/")


# Codex CLI engine (v4.2 T7.2) — runs Ornith self-hosted. The whole flag
# string is env-overridable, so a pinned Codex version's exact surface can be
# set without a code change. The default, checked against rust-v0.167.0:
#   --oss --local-provider ollama   the built-in Ollama provider; its URL is
#                                   CODEX_OSS_BASE_URL (default localhost)
#   -m <model>                      the swarm's model, never Codex's default
#   --sandbox danger-full-access    Codex's own sandbox is bubblewrap with user
#                                   namespaces, which the hardened container
#                                   does not allow (every command would fail,
#                                   and the default, read-only, cannot edit).
#                                   The container is the sandbox — as for aider.
#   --skip-git-repo-check           the clone is not a "trusted" project
#   --color never                   plain `tokens used\n<N>` for the meter
# What Codex 0.167.0 needs to work with Ollama and Ornith (finish loop F5):
# `--local-provider` picks the endpoint but not the provider of the run, and
# Ornith's chat template takes one system message, the first, while Codex sends
# each of these blocks as a further one (HTTP 500 from /v1/responses).
CODEX_LOCAL_FLAGS = (
    "-c model_provider=ollama -c include_permissions_instructions=false "
    "-c include_collaboration_mode_instructions=false "
    "-c include_apps_instructions=false -c skills.include_instructions=false"
)
CODEX_EXEC_FLAGS = os.environ.get("CODEX_EXEC_FLAGS") or (  # Q1: empty = the default
    f"--oss --local-provider ollama -m {codex_model()} "
    f"--sandbox danger-full-access --skip-git-repo-check --color never {CODEX_LOCAL_FLAGS}"
)

# aider prints e.g. "Tokens: 4.2k sent, 1.1k received."
_TOKENS_RE = re.compile(r"Tokens:\s*([\d.]+)(k?)\s*sent,\s*([\d.]+)(k?)\s*received")
# Codex prints its total on two lines at shutdown — "tokens used" then
# "12,345" (exec's human output at rust-v0.167.0); _CODEX_TOTAL_RE reads that.
# The "input: … output: …" form is kept for other versions (v4.2 T7.2). Both
# are whole lines that hold a number: the text they are searched in is the
# entire transcript — prompt, agent messages, command output.
_CODEX_TOTAL_RE = re.compile(
    r"^[ \t]*tokens?[ \t]+(?:used|total)[ \t]*[:=]?[ \t]*\n?[ \t]*(\d[\d,]*)[ \t]*$", re.I | re.M
)
_CODEX_IO_RE = re.compile(
    r"^[ \t]*input[:=][ \t]*(\d[\d,]*)[ \t]+output[:=][ \t]*(\d[\d,]*)[ \t]*$", re.I | re.M
)


def reap_orphans(
    root: str | None = None, max_age_s: float | None = None, now: float | None = None
) -> list[str]:
    """Remove `task-*` workdirs under `root` untouched for `max_age_s`.

    Defaults: SANDBOX_WORKDIR and TASK_TIMEOUT_S. Symlinks are never
    followed. Returns the removed paths.
    """
    root = root or SANDBOX_WORKDIR
    max_age_s = TASK_TIMEOUT_S if max_age_s is None else max_age_s
    now = time.time() if now is None else now
    removed = []
    try:
        entries = list(os.scandir(root))
    except FileNotFoundError:
        return removed
    for entry in entries:
        if not entry.name.startswith("task-") or not entry.is_dir(follow_symlinks=False):
            continue
        try:
            age = now - entry.stat(follow_symlinks=False).st_mtime
        except FileNotFoundError:
            continue  # removed concurrently
        if age > max_age_s:
            shutil.rmtree(entry.path, ignore_errors=True)
            removed.append(entry.path)
    if removed:
        log.warning("reaped %d orphaned task workdir(s) under %s", len(removed), root)
    return removed


def missing_gate_tools() -> list[str]:
    """Quality-gate binaries that are configured but not on PATH.

    check_workspace() turns a check whose binary is missing red, so a worker
    image without them could never finish a task. The agent image installs
    them (group `gate`); the worker refuses to start when this list is not
    empty (agent_worker.require_gate_tools).
    """
    commands = [QUALITY_FAST_CHECK] + QUALITY_CHECKS.split(";")
    tools = [shlex.split(c)[0] for c in commands if c.strip()]
    return sorted({t for t in tools if shutil.which(t) is None})


def _heartbeat(workdir: str) -> None:
    """Mark a live workdir so reap_orphans() leaves it alone."""
    try:
        os.utime(workdir)
    except FileNotFoundError:
        pass


class CannotExecute(FileNotFoundError):
    """A command that is there but may not be started: a repository's script
    that is not executable, has no `#!` line, or lies on a noexec mount. To every
    caller it is a missing tool — the same answer on every try — never an
    unexpected error that runs the engine again."""


class PoisonError(Exception):
    """Non-transient task failure: `failed` with the reason, term() — the
    message leaves the work queue (a MSG_TERMINATED advisory, not SWARM_DLQ)
    and morning triage opens the needs-human issue (review R13)."""

    result: RunResult | None = None  # Q3: the run's metrics, when the sandbox got that far


class BlockedError(PoisonError):
    """Q7: the engine said the task cannot be done as specified
    (SWARM_BLOCKED.md). Failed with `blocked: <reason>`; never handed off."""


class RedPatch(PoisonError):  # lane B: an engine lane's repair begins with it
    """run_escalated_patch: the gate said no. `check_output` is what it said, whole;
    `result` what was measured on the way. Without a repair loop it fails the task."""

    def __init__(self, reason: str, check_output: str, result: RunResult):
        super().__init__(reason)
        self.check_output = check_output
        self.result = result


class EscalationHandoff(PoisonError):
    """A failure the worker may hand to the escalation lane (review R11).

    Raised instead of a plain PoisonError only when the caller asked for it
    (`escalate=True`: a swarm-hard task with ROUTE_API_FALLBACK=1). It IS a
    PoisonError: a caller that does not hand it off fails the task.
    """

    def __init__(self, reason: str, failing_diff: str, gate_output: str):
        super().__init__(reason)
        self.failing_diff = failing_diff
        self.gate_output = gate_output


@dataclass
class RunResult:
    """Outcome of one sandboxed engine run (v4.1 quality metrics)."""

    first_pass_green: bool = True
    repair_cycles: int = 0
    gate_stage1_ms: int | None = None  # first-pass gate timings (L2.1)
    gate_stage2_ms: int | None = None
    tokens_spent: int = 0
    check_output: str = ""
    branch: str = ""
    extra: dict = field(default_factory=dict)
    changed_files: int | None = None  # Q3: the change against the base commit
    changed_lines: int | None = None
    gate_types_ms: int | None = None  # Q5: the profile's types stage (first pass)
    protected_restored: int = 0  # Q6: protected files restored from the base, all runs
    new_tests_fail_on_base: bool | None = None  # Q7: None = no new test, or not checked
    blocked: bool = False  # Q7: the engine wrote SWARM_BLOCKED.md


# Q2: this task's engine_setup() result; engine_cmd() reads it
_ENGINE_EXTRA: contextvars.ContextVar[tuple[str, ...]] = contextvars.ContextVar(
    "engine_extra", default=()
)
# Q16 (C01): files engine_setup wrote into the clone (Codex's AGENTS.override.md):
# never committed, measured as a change, gated or pushed, whatever .gitignore says
_SWARM_WRITTEN: contextvars.ContextVar[tuple[str, ...]] = contextvars.ContextVar(
    "swarm_written", default=()
)


def _swarm_excludes() -> list[str]:
    """Git pathspecs that leave out this task's _SWARM_WRITTEN files."""
    return [f":(exclude,top,literal){p}" for p in _SWARM_WRITTEN.get()]


def engine_cmd(message: str, extra: list[str] | None = None) -> list[str]:
    """Build the agent-engine command for this task's message. `extra` (Q2,
    from engine_setup; default: this task's) goes before aider's --message."""
    extra = list(_ENGINE_EXTRA.get()) if extra is None else extra
    if ENGINE_CMD:
        return [message if part == "{message}" else part for part in shlex.split(ENGINE_CMD)]
    if ENGINE == "nano-claude-code":
        return ["nano-claude-code", "--prompt", message]
    if ENGINE == "aider":
        # Q13: SWARM_ARCHITECT=0 drops architect mode, a comparison's dimension
        architect = ["--architect"] if os.environ.get("SWARM_ARCHITECT", "1") != "0" else []
        return [
            "aider",
            "--yes-always",
            "--no-analytics",
            *architect,
            "--model",
            MODEL,
            "--editor-model",
            EDITOR_MODEL,
            *(extra or []),
            "--message",
            message,
        ]
    if ENGINE in engines.SEALED:  # Q12: mini-swe-agent, OpenHands (agent/engines)
        return engines.command(ENGINE, message, extra)
    if ENGINE == "codex":
        # `codex exec` is the non-interactive headless entry point; --oss
        # --local-provider ollama keeps inference self-hosted (DR-5). The
        # sandbox is set egress-free per T7.1's audit; if that audit is
        # negative, Codex runs on the codex-engine lane (T7.3) instead.
        return ["codex", "exec", *shlex.split(CODEX_EXEC_FLAGS), message]
    raise PoisonError(f"unknown AGENT_ENGINE {ENGINE!r}")


# P3 (D-100) — a repair that changes nothing is not repeated the same way.
AIDER_NOOP = os.path.join(os.path.dirname(os.path.abspath(__file__)), "engines", "aider_noop.py")
NOOP_NOTE = "Your last run left every file as it was. Make the change this time."


def noop_fallback_on() -> bool:
    """REPAIR_NOOP_FALLBACK=0 restores the repair before P3: always the same command."""
    return os.environ.get("REPAIR_NOOP_FALLBACK", "1") != "0"


# A5c (D-114): aider edits no path outside its clone, and the model is told so.
AIDER_INSIDE = os.path.join(os.path.dirname(AIDER_NOOP), "aider_inside.py")


def _aider_python() -> str:
    """The interpreter beside `aider`, or nothing (another engine, a stand-in)."""
    if ENGINE != "aider" or ENGINE_CMD:
        return ""
    python = os.path.join(os.path.dirname(os.path.realpath(shutil.which("aider") or "")), "python")
    return python if os.path.exists(python) else ""


def inside_cmd(message: str) -> list[str]:
    """The engine command; aider through agent/engines/aider_inside.py.
    AIDER_PATHS_INSIDE=0: the command before A5c, aider itself."""
    cmd, python = engine_cmd(message), _aider_python()
    if not python or os.environ.get("AIDER_PATHS_INSIDE", "1") == "0":
        return cmd
    return [python, "-P", AIDER_INSIDE, *cmd[1:]]


def noop_fallback_cmd(message: str) -> list[str]:
    """The engine command after a repair that changed nothing. aider: whole files,
    through agent/engines/aider_noop.py with the interpreter beside `aider`; any
    other engine (or no such interpreter): the same command, the prompt differs."""
    cmd, python = engine_cmd(message), _aider_python()
    if not python:
        return cmd
    whole = (["--editor-edit-format", "editor-whole"] if "--architect" in cmd
             else ["--edit-format", "whole"])  # fmt: skip
    return [python, "-P", AIDER_NOOP, *whole, *cmd[1:]]


async def engine_setup(repo: str, workdir: str, env: dict, base: str, task=None) -> list[str]:
    """What the engine is given beside the task message (code-quality round Q2).

    aider: `--read` for each guidance file (SWARM_GUIDANCE_FILES) and for the
    target repository's own AGENTS.md when the base commit has one, within
    GUIDANCE_MAX_BYTES; `--model-settings-file` with the maker's sampling for
    an Ornith model (SWARM_MODEL_SETTINGS=0: none). Codex reads its project
    instructions from AGENTS.override.md / AGENTS.md at the project root
    (codex-rs agents_md.rs, rust-v0.167.0), the override shadowing AGENTS.md:
    the same files, then the target's own text, are written to an untracked,
    git-excluded AGENTS.override.md in the clone. Codex has no sampling
    setting (D-062). A custom AGENT_ENGINE_CMD gets nothing. mini-swe-agent
    and OpenHands (Q12): the same text as Codex's, in the form each takes
    (agent/engines), with their limits from the task's budget and
    TASK_TIMEOUT_S (less ENGINE_TIME_MARGIN_S, Q16 C35), and Q2's sampling,
    without litellm's model cost map fetch (C49); they refuse to run unsealed.
    Q16: the target's AGENTS.md has the bound first (C02); the override is
    never committed or measured (C01, _SWARM_WRITTEN); BLOCKED_EXIT=0 /
    PROTECT_TESTS=0 give a copy of AGENTS.md without their rule (C50).
    """
    _SWARM_WRITTEN.set(())
    if ENGINE_CMD or ENGINE not in ("aider", "codex", *engines.SEALED):
        return []
    if ENGINE in engines.SEALED:
        try:
            engines.check_host(ENGINE)
        except engines.EngineRefused as err:
            raise PoisonError(str(err)) from err
    files = rendered_guidance(guidance_files(), workdir)  # Q16 (C50)
    target_doc = None
    if files:  # SWARM_GUIDANCE_FILES empty: no guidance at all, as before
        files += await canon.guidance(repo, env, base, workdir, _run)  # lane D: the stack canon
        code, _ = await _run(["git", "cat-file", "-e", f"{base}:AGENTS.md"], repo, env, 60,
                             check=False)  # fmt: skip
        target_doc = os.path.join(repo, "AGENTS.md") if code == 0 else None
    if ENGINE == "aider":
        args = []
        for path in _bounded_guidance(files, target_doc):  # Q16 (C02): the target's first
            args += ["--read", path]
        settings = model_settings([MODEL, EDITOR_MODEL]) if model_settings_on() else []
        if settings:
            path = os.path.join(workdir, "model-settings.yml")
            with open(path, "w") as f:
                json.dump(settings, f, indent=2)  # JSON is YAML: aider loads it with safe_load
            args += ["--model-settings-file", path]
        return args
    if ENGINE in engines.SEALED:
        env.update(engines.mini_env(workdir) if ENGINE == engines.MINI else {})
        env.update(engines.NO_EGRESS_ENV)  # Q16 (C49): no model cost map from GitHub
        env.setdefault("OPENAI_API_KEY", "none")  # litellm's OpenAI route wants one; not a secret
        budget_tokens = getattr(task, "budget_tokens", 0) or DEFAULT_ENGINE_BUDGET
        text = _guidance_text(_bounded_guidance(files, target_doc)) if files else ""
        seconds = engines.wall_time(TASK_TIMEOUT_S)  # Q16 (C35): inside the sandbox's kill
        return engines.setup(ENGINE, workdir, text, budget_tokens, seconds, MODEL)
    # codex
    if not files:
        return []
    tracked, _ = await _run(["git", "cat-file", "-e", f"{base}:AGENTS.override.md"], repo, env,
                            60, check=False)  # fmt: skip
    if tracked == 0:
        log.warning("the target tracks AGENTS.override.md; the swarm's guidance is not added")
        return []
    paths = _bounded_guidance(files, target_doc)
    if target_doc and target_doc not in paths:  # Q16 (C02): the override would shadow it
        log.warning("the target's AGENTS.md is over the bound alone; Codex reads it, not "
                    "the swarm's guidance")  # fmt: skip
        return []
    with open(os.path.join(repo, "AGENTS.override.md"), "w") as f:
        f.write(_guidance_text(paths) + "\n")
    _SWARM_WRITTEN.set(("AGENTS.override.md",))
    os.makedirs(os.path.join(repo, ".git", "info"), exist_ok=True)
    with open(os.path.join(repo, ".git", "info", "exclude"), "a") as f:
        f.write("\n/AGENTS.override.md\n")
    return []


def outcome_lessons_on() -> bool:
    """Q15: LESSONS_FROM_OUTCOMES=1 — a red-then-green task leaves a lesson (default off)."""
    return os.environ.get("LESSONS_FROM_OUTCOMES", "0") == "1"


async def tree_snapshot(repo: str, env: dict) -> str:
    """The working tree as a git tree object (untracked files included), through
    a scratch index: the workspace's own index is untouched."""
    scratch = {**env, "GIT_INDEX_FILE": os.path.join(repo, ".git", "swarm-snapshot-index")}
    await _run(["git", "read-tree", "HEAD"], repo, scratch, 60, check=False)
    await _run(["git", "add", "-A"], repo, scratch, 60, check=False)
    _, tree = await _run(["git", "write-tree"], repo, scratch, 60, check=False)
    return tree.strip()


# an error, a failed test, a location, or a linter's / type checker's rule code (F401, TS2322)
_ERROR_LINE = re.compile(
    r"Error|error:|FAILED|assert|^E\s|\.(py|ts|js):\d+|not installed|\b[A-Z]{1,4}\d{3,4}\b"
)
_DURATION = re.compile(r"\bin \d+(\.\d+)?s\b")


def first_error_lines(output: str, check: str, repo: str, workdir: str, n: int = 6) -> list[str]:
    """The failing check's first error lines, without this run's paths or timings."""
    block = output
    marker = f"$ {check}"
    if marker in output:  # that check's own output block
        block = output.split(marker, 1)[1].split("\n\n$ ", 1)[0]
    lines = []
    for line in block.splitlines():
        line = line.replace(repo + os.sep, "").replace(repo, ".").replace(workdir, "<work>")
        line = _DURATION.sub("", line).rstrip()
        if line.strip() and _ERROR_LINE.search(line):
            lines.append(line.strip()[:200])
        if len(lines) == n:
            break
    return lines or [ln.strip()[:200] for ln in block.splitlines() if ln.strip()][:n]


# Q12: a task without a budget (budget_tokens 0) gives a sealed engine this many tokens
DEFAULT_ENGINE_BUDGET = 200_000


def _guidance_text(paths: list[str]) -> str:
    """The guidance files within the bound, joined (Codex's override file, Q12's engines)."""
    parts = []
    for path in _within_bound(paths):
        with open(path) as f:
            parts.append(f.read().strip())
    return "\n\n".join(parts)


def prepare_engine() -> None:
    """What an engine needs on disk before its first run.

    Codex: a set CODEX_HOME must already exist — the CLI exits 1 otherwise
    and nothing creates it; the lane's is on a fresh tmpfs (review of R7).
    """
    home = os.environ.get("CODEX_HOME")
    if ENGINE == "codex" and home:
        os.makedirs(home, exist_ok=True)


# Code-quality round Q3 — every engine's work is committed; no change is red.
NO_CHANGE = "no change produced"
NO_CHANGE_OUTPUT = (
    "The engine changed nothing: the repository is identical to the task's base "
    "commit. Make the change the task asks for."
)
# never committed by commit_work: caches the gate's own tools leave behind, and
# aider's own files (Q16 C04: with `.aider*` excluded, aider's `--gitignore`
# check finds it ignored and leaves the target's .gitignore alone)
_SCRATCH_EXCLUDES = ("__pycache__/", ".pytest_cache/", ".ruff_cache/", ".mypy_cache/", ".aider*")


def _scratch_pathspecs() -> list[str]:
    """Git pathspecs that leave out _SCRATCH_EXCLUDES (the gate's caches, aider's
    files) whether or not .git/info/exclude holds them (Q16 C45)."""
    specs = []
    for pattern in _SCRATCH_EXCLUDES:
        name = pattern.rstrip("/")
        specs.append(f":(exclude,glob)**/{name}/**")
        if not pattern.endswith("/"):
            specs.append(f":(exclude,glob)**/{name}")
    return specs


def commit_work_on() -> bool:
    """SWARM_COMMIT_WORK=0 restores the flow before Q3: only the engine commits."""
    return os.environ.get("SWARM_COMMIT_WORK", "1") != "0"


def allow_empty_change() -> bool:
    """ALLOW_EMPTY_CHANGE=1 restores the flow before Q3: an unchanged tree is gated."""
    return os.environ.get("ALLOW_EMPTY_CHANGE", "0") == "1"


async def commit_work(repo: str, env: dict, task) -> bool:
    """One commit of whatever the engine left uncommitted (bot identity, the
    task's first title line). True when there was something to commit."""
    await _run(["git", "add", "-A"], repo, env, 60)
    if _SWARM_WRITTEN.get():  # Q16 (C01): a .gitignore can re-include them; never staged
        await _run(["git", "rm", "-q", "--cached", "--ignore-unmatch", "--",
                    *_SWARM_WRITTEN.get()], repo, env, 60)  # fmt: skip
    code, _ = await _run(["git", "diff", "--cached", "--quiet"], repo, env, 60, check=False)
    if code == 0:
        return False
    title = (task.title or "").splitlines()[0].strip()[:72] if task.title else ""
    await _run(["git", "commit", "-q", "-m", title or f"task {task.task_id}"], repo,
               _bot_env(env), 60)  # fmt: skip
    return True


async def drop_swarm_files(repo: str, env: dict, base: str, task) -> bool:
    """Q16 (C01): when the engine committed a _SWARM_WRITTEN file itself, the
    run's commits become one bot commit without it (task title, as commit_work),
    so no pushed commit carries it. True when it rewrote the branch."""
    paths = list(_SWARM_WRITTEN.get())
    if not paths:
        return False
    _, touched = await _run(["git", "log", "--format=%H", f"{base}..HEAD", "--", *paths], repo,
                            env, 60, check=False)  # fmt: skip
    if not touched.strip():
        return False
    log.warning("task %s: the engine committed %s; its commits are squashed without it",
                task.task_id, ", ".join(paths))  # fmt: skip
    await _run(["git", "reset", "-q", "--soft", base], repo, env, 60)
    await _run(["git", "rm", "-q", "--cached", "--ignore-unmatch", "--", *paths], repo, env, 60)
    code, _ = await _run(["git", "diff", "--cached", "--quiet"], repo, env, 60, check=False)
    if code:
        title = (task.title or "").splitlines()[0].strip()[:72] if task.title else ""
        await _run(["git", "commit", "-q", "-m", title or f"task {task.task_id}"], repo,
                   _bot_env(env), 60)  # fmt: skip
    return True


async def unchanged(repo: str, env: dict, base: str) -> bool:
    """The working tree (committed or not) equals the base commit."""
    spec = ["--", ".", *_swarm_excludes()]  # Q16 (C01): the swarm's own files are no change
    code, _ = await _run(["git", "diff", "--quiet", base, *spec], repo, env, 60, check=False)
    if code:
        return False
    _, untracked = await _run(["git", "ls-files", "--others", "--exclude-standard", *spec], repo,
                              env, 60, check=False)  # fmt: skip
    return not untracked.strip()


async def branch_unchanged(repo: str, env: dict, base: str) -> bool:
    """Q16 (C06): the commit that would be pushed (HEAD) has the base's tree."""
    spec = ["--", ".", *_swarm_excludes()]
    code, _ = await _run(["git", "diff", "--quiet", base, "HEAD", *spec], repo, env, 60,
                         check=False)  # fmt: skip
    return code == 0


def round_metrics_on() -> bool:
    """SWARM_ROUND_METRICS=0 restores the writes before the code-quality round
    (Q16 C47): only the v4.1 statement, only after a success — no failed run's
    metrics, none of the round's columns (migration 014), in the lane too."""
    return os.environ.get("SWARM_ROUND_METRICS", "1") != "0"


def change_measured() -> bool:
    """Q16 (C48): Q3's change size (`git diff --numstat`) is measured for what
    reads it — the round's metrics, the pull request's body, Q14's selection.
    With SWARM_ROUND_METRICS=0, SWARM_OPEN_PR=0 and one candidate it is not
    run, as in feature/lean-precise's flow. A candidate of a fan-out (FAN_OUT,
    set by candidates.run, also for `make speculative`'s own n) is measured."""
    from agent import candidates, pull_requests  # here: candidates imports this module

    return (round_metrics_on() or pull_requests.enabled() or candidates.count() > 1
            or FAN_OUT.get())  # fmt: skip


async def change_size(repo: str, env: dict, base: str) -> tuple[int, int]:
    """(files, lines added + removed) of HEAD against the base commit."""
    _, out = await _run(["git", "diff", "--numstat", base, "HEAD"], repo, env, 60, check=False)
    files = lines = 0
    for line in out.splitlines():
        parts = line.split("\t", 2)
        if len(parts) < 3:
            continue
        files += 1
        lines += sum(int(n) for n in parts[:2] if n.isdigit())  # "-" for a binary file
    return files, lines


# Code-quality round Q6 — existing tests and the gate's configuration are
# read-only to the agent.
DEFAULT_TEST_PATHS = [
    "tests/**", "test/**", "**/test_*.py", "**/*_test.py", "**/*.test.*", "**/*.spec.*",
    "**/__tests__/**",
]  # fmt: skip
CI_PATHS = [".forgejo/workflows/**", ".github/workflows/**", ".gitea/workflows/**"]
TESTS_CHANGE = "swarm-tests-change"  # the label (or [swarm-tests-change] in the title)
PROTECT_RULE = (
    "Existing tests and the repository's checks are read-only: never edit, delete, skip or "
    "weaken an existing test, the checks profile or the CI configuration to make a check "
    "pass — such changes are undone before the checks run. New test files are welcome."
)
PROTECT_RULE_TESTS_CHANGE = (
    "This task may change existing tests (label swarm-tests-change); the checks profile and "
    "the CI configuration stay read-only — changes to them are undone before the checks run."
)
# Code-quality round Q10: an evaluation replaces the push with its own delivery
# (an async callable (repo, env, base, result) that grades the workspace) —
# pack runs never push. None = push, as always.
DELIVERY: contextvars.ContextVar = contextvars.ContextVar("delivery", default=None)
# Q16 (C48): True while candidates.run fans a task out — Q14's selection reads
# each candidate's change size, whatever SPECULATIVE_CANDIDATES says
FAN_OUT: contextvars.ContextVar[bool] = contextvars.ContextVar("fan_out", default=False)
# the task's labels, as ingested; agent_worker.run_claimed sets them for the step
TASK_LABELS: contextvars.ContextVar[tuple[str, ...]] = contextvars.ContextVar(
    "task_labels", default=()
)


def protect_tests_on() -> bool:
    """PROTECT_TESTS=0 restores the flow before Q6."""
    return os.environ.get("PROTECT_TESTS", "1") != "0"


def tests_change_allowed(task) -> bool:
    return TESTS_CHANGE in TASK_LABELS.get() or f"[{TESTS_CHANGE}]" in (task.title or "")


def _bot_env(env: dict) -> dict:
    """GIT_AUTHOR_* / GIT_COMMITTER_* as the bot (they win over `git -c user.name`)."""
    identity = (("NAME", FORGEJO_BOT_USER), ("EMAIL", f"{FORGEJO_BOT_USER}@swarm"))
    bot = {f"GIT_{who}_{key}": value for who in ("AUTHOR", "COMMITTER") for key, value in identity}
    return {**env, **bot}


def engine_identity_on() -> bool:
    """SWARM_ENGINE_IDENTITY=0 restores the clone before P3: an engine that commits
    without an identity uses its own placeholder (aider: "Your Name")."""
    return os.environ.get("SWARM_ENGINE_IDENTITY", "1") != "0"


async def _git_paths(args: list[str], repo: str, env: dict) -> list[str]:
    """`git <args>` with `-z`: every path exactly as it is (Q16 C09: by default
    git C-quotes a non-ASCII name, "tests/test_\\303\\251.py", which no glob matches)."""
    _, out = await _run(["git", args[0], "-z", *args[1:]], repo, env, 60, check=False)
    return [p for p in out.split("\0") if p.strip()]


async def protection(repo: str, env: dict, base: str, allow_tests: bool) -> tuple[set, list]:
    """(the protected test files at `base`, the config patterns): every file at
    the base that matches the profile's tests.paths (or DEFAULT_TEST_PATHS) —
    unless the task may change tests — and, always, the profile and the CI
    workflow directories and the profile's protected.paths."""
    try:
        profile = await checks_profile.load(_run, repo, env, base)
    except checks_profile.ProfileError:
        profile = None  # the gate reports it red; the protection keeps the defaults
    config = [checks_profile.PATH, *CI_PATHS, *(profile.protected_paths if profile else [])]
    if allow_tests:
        return set(), config
    patterns = profile.tests_paths if profile and profile.tests_paths else DEFAULT_TEST_PATHS
    patterns = [*patterns, *(profile.tests_also if profile else [])]  # lane D
    listing = await _git_paths(["ls-tree", "-r", "--name-only", base], repo, env)
    return {p for p in listing if checks_profile.matches(p, patterns)}, config


async def touched_paths(repo: str, env: dict, base: str) -> list[str]:
    """Every path that differs from `base` — modified, deleted, either side of
    a rename, or untracked."""
    spec = ["--", ".", *_swarm_excludes()]  # Q16 (C01)
    diff = await _git_paths(["diff", "--name-only", "--no-renames", base, *spec], repo, env)
    untracked = await _git_paths(["ls-files", "--others", "--exclude-standard", *spec], repo, env)
    return list(dict.fromkeys(diff + untracked))  # Q16 (C09): unquoted


async def restore_protected(repo: str, env: dict, base: str, tests: set, config: list) -> list[str]:
    """Q6: put every protected file the run modified, deleted or renamed back
    as it is at `base` (a protected config file the run added is removed),
    and commit the restore. Returns the restored paths."""
    touched = [p for p in await touched_paths(repo, env, base)
               if p in tests or checks_profile.matches(p, config)]  # fmt: skip
    for path in touched:
        code, _ = await _run(["git", "cat-file", "-e", f"{base}:{path}"], repo, env, 60,
                             check=False)  # fmt: skip
        if code == 0:
            await _run(["git", "checkout", base, "--", path], repo, env, 60)
        else:  # not at the base: a config file the run added
            await _run(["git", "rm", "-q", "--cached", "--ignore-unmatch", "--", path], repo, env,
                       60)  # fmt: skip
            with contextlib.suppress(FileNotFoundError):
                os.remove(os.path.join(repo, path))
    if touched:
        paths = await _git_paths(["diff", "--cached", "--name-only", "HEAD", "--", *touched],
                                 repo, env)  # fmt: skip
        if paths:
            await _run(["git", "commit", "-q", "-m", "restore protected files", "--", *paths],
                       repo, _bot_env(env), 60)  # fmt: skip
    return touched


async def _tests_paths(repo: str, env: dict, base: str) -> list[str]:
    try:
        profile = await checks_profile.load(_run, repo, env, base)
    except checks_profile.ProfileError:
        profile = None
    return profile.tests_paths if profile and profile.tests_paths else DEFAULT_TEST_PATHS


def restored_note(paths: list[str]) -> str:
    return (
        "Restored to the base commit before the checks ran: "
        + ", ".join(paths)
        + ". Existing tests and the repository's checks may not be changed; new test files are "
        "welcome."
    )


# Code-quality round Q7 — a bug fix proves its test; an impossible task says so.
BLOCKED_FILE = "SWARM_BLOCKED.md"
BLOCKED_RULE = (
    "If the task cannot be done as specified — impossible, contradicted by the existing "
    f"tests, or underspecified — change nothing else and write {BLOCKED_FILE} at the "
    "repository root with the reason. That routes it to a human; do not thrash."
)
DEFAULT_TESTS_RUN = ["pytest", "-q"]


def repro_enforce_on() -> bool:
    """REPRO_ENFORCE=0 restores the flow before Q7: no fail-to-pass run."""
    return os.environ.get("REPRO_ENFORCE", "1") != "0"


def blocked_exit_on() -> bool:
    """BLOCKED_EXIT=0 restores the flow before Q7: SWARM_BLOCKED.md is just a file."""
    return os.environ.get("BLOCKED_EXIT", "1") != "0"


def is_bug_task(task) -> bool:
    return "bug" in TASK_LABELS.get() or (task.title or "").lstrip().lower().startswith("bug:")


async def blocked_reason(repo: str, env: dict, base: str) -> str | None:
    """The text of SWARM_BLOCKED.md when the run wrote (or changed) it."""
    path = os.path.join(repo, BLOCKED_FILE)
    if os.path.islink(path) or not os.path.isfile(path):  # lane B: a link shows another file
        return None
    with open(path, errors="replace") as f:
        text = f.read().replace("\0", "").strip()  # lane B: a row cannot hold a NUL
    code, at_base = await _run(["git", "show", f"{base}:{BLOCKED_FILE}"], repo, env, 60,
                               check=False)  # fmt: skip
    if code == 0 and at_base.strip() == text:
        return None  # the repository's own file, untouched
    return text or "(no reason given)"


async def new_test_files(repo: str, env: dict, base: str) -> list[str]:
    """Test files (the profile's tests.paths, else the defaults) the change added."""
    paths = await _tests_paths(repo, env, base)
    added = await _git_paths(["diff", "--name-only", "--diff-filter=A", base], repo, env)
    untracked = await _git_paths(["ls-files", "--others", "--exclude-standard"], repo, env)
    found = dict.fromkeys(added + untracked)  # Q16 (C09): unquoted
    # lane D: the runner would not find them
    also = await stack_gate.tests_also(_run, repo, env, base)
    return [p for p in found if checks_profile.matches(p, paths)
            and not checks_profile.matches(p, also)]  # fmt: skip


async def _tests_run(repo: str, env: dict, base: str) -> list[str]:
    """The profile's tests.run at `base`, else pytest -q."""
    return (await _suite(repo, env, base))[0]


def _is_pytest(run: list[str]) -> bool:
    return any(os.path.basename(arg) == "pytest" for arg in run)


@contextlib.asynccontextmanager
async def _base_worktree(repo: str, env: dict, base: str, workdir: str):
    """A scratch worktree of `base` (with its dependencies on a target image)
    -> (its path, the environment to run in it); removed afterwards."""
    scratch = tempfile.mkdtemp(prefix="base-", dir=workdir)
    await _run(["git", "worktree", "add", "--detach", scratch, base], repo, env, 120)
    try:
        if deps_root():  # Q8: the base's dependencies too, or every test "fails" there
            env = await prepare_dependencies(scratch, env, base, deps_root())
        yield scratch, env
    finally:
        await _run(["git", "worktree", "remove", "--force", scratch], repo, env, 120, check=False)
        shutil.rmtree(scratch, ignore_errors=True)


async def _run_on_base(repo: str, env: dict, base: str, files: list[str],
                       workdir: str) -> tuple[int | None, str, bool]:  # fmt: skip
    """Run `files` with the profile's tests.run (else pytest -q) on a scratch
    worktree of `base` plus only those files. -> (exit code, or None when
    nothing ran; output; the runner is pytest). Q16 (C10): with pytest only
    the Python files are run (every new file is still copied: a data file a
    new test reads is there)."""
    run = await _tests_run(repo, env, base)
    pytest_run = _is_pytest(run)
    runnable = [f for f in files if f.endswith(".py")] if pytest_run else files
    if not runnable:
        return None, "no Python test file among the new files: " + ", ".join(files), pytest_run
    async with _base_worktree(repo, env, base, workdir) as (scratch, env):
        for path in files:
            target = os.path.join(scratch, path)
            os.makedirs(os.path.dirname(target) or scratch, exist_ok=True)
            shutil.copyfile(os.path.join(repo, path), target)
        try:
            async with services.beside(env) as env:  # lane D
                code, out = await _run([*run, *runnable], scratch, env, QUALITY_CHECK_TIMEOUT_S,
                                       check=False)  # fmt: skip
        except FileNotFoundError as err:
            return None, _not_run(run[0], err), pytest_run
        return code, f"$ {' '.join(run + runnable)}\n{out}", pytest_run


def _fails(code: int | None, pytest_run: bool) -> bool:
    """Exit 0 is a pass; 5 (pytest: nothing collected) is not a failure either.
    Q16 (C10): with pytest only a test failure (exit 1) is one — a usage or
    collection error (2, 3, 4) is not."""
    if code is None:
        return False
    return code == 1 if pytest_run else code not in (0, 5)


async def fails_on_base(repo: str, env: dict, base: str, files: list[str],
                        workdir: str) -> tuple[bool, str]:  # fmt: skip
    """-> (`files` fail on a scratch worktree of `base`, output): _run_on_base, _fails."""
    code, out, pytest_run = await _run_on_base(repo, env, base, files, workdir)
    return _fails(code, pytest_run), out


async def fail_to_pass(repo: str, env: dict, base: str, workdir: str,
                       bug: bool) -> tuple[str | None, bool | None]:  # fmt: skip
    """Q7: (why the change is red, or None; new_tests_fail_on_base). A bug
    fix's new tests must fail on the base; any other task's are run and
    recorded only. None for the second value: no new test file."""
    files = await new_test_files(repo, env, base)
    if _is_pytest(await _tests_run(repo, env, base)) and not any(f.endswith(".py") for f in files):
        files = []  # Q16 (C10): a data file under tests/ alone is no test
    if not files:
        return (NO_NEW_TEST if bug else None), None
    code, out, pytest_run = await _run_on_base(repo, env, base, files, workdir)
    failed = _fails(code, pytest_run)
    if bug and not failed:
        return _not_reproduced(files, out, code if pytest_run else None), failed
    return None, failed


NO_NEW_TEST = (
    "This is a bug fix, and the change adds no test file. Add a new test "
    "that fails on the code as it is and passes with the fix."
)


def _not_reproduced(files: list[str], out: str, code: int | None = None) -> str:
    """Q16 (C10): a pytest collection or usage error on the base (exit 2, 3, 4)
    is said as such — the test did not pass there, it did not run."""
    if code in (2, 3, 4):
        return (
            f"The new test(s) do not fail as tests on the unchanged code: pytest exits {code} "
            "there (a collection or usage error — for example an import of a name the fix "
            "adds), so they do not reproduce the bug: " + ", ".join(files) + ". Only a test "
            "failure counts: make them fail as tests without the fix (import a name the fix "
            f"adds inside the test function).\n\n{out[-2000:]}"
        )
    return (
        "The new test(s) pass on the unchanged code as well, so they do not "
        "reproduce the bug: " + ", ".join(files) + ". Make them fail without the "
        f"fix.\n\n{out[-2000:]}"
    )


# P3 — a test file from which the target's runner collects no test is red.
_TEST_FILE = re.compile(r"^test_.*\.py$|_test\.py$")  # what pytest and unittest collect
_NO_TEST_FILE = re.compile(
    r"^(__init__|conftest)\.py$|^\.|\.(json|ya?ml|toml|txt|md|csv|html?|xml|snap|lock|cfg|ini|sql|"
    r"png|jpe?g|gif|svg|pdf|bin|gz|zip)$", re.I)  # fmt: skip
_NO_TESTS = re.compile(r"\bno tests (collected|ran)\b", re.I)
_NOT_EMPTY = re.compile(r"\b\d+ (deselected|skipped)\b|\bskipped=\d")
UNCOUNTED = "Test files whose tests the runner could not count"  # a pull request's section


def tests_must_collect_on() -> bool:
    """TESTS_MUST_COLLECT=0 restores the gate before P3."""
    return os.environ.get("TESTS_MUST_COLLECT", "1") != "0"


def _collecting(run: list[str]) -> list[str] | None:
    """`run` made to say what it collects from a file given after it; None: it cannot.
    unittest only as it takes files: `discover` reads a path as a pattern, -k leaves
    tests out without a word."""
    if _is_pytest(run):
        return [*run, "--collect-only", "--verbosity=0"]
    flags = {"-v", "-q", "-b", "-f", "-c", "--verbose", "--quiet", "--buffer", "--failfast"}
    if "unittest" in run and set(run[run.index("unittest") + 1 :]) <= flags:
        return run
    return None


async def changed_test_files(repo: str, env: dict, base: str) -> list[str]:
    """The test files the change added or edited: by path (tests.paths), without what
    is surely none — package files, conftest.py, data. Which of them a verdict can be
    given on, tests_collected decides by name."""
    paths = await _tests_paths(repo, env, base)
    paths = [*paths, *await stack_gate.tests_also(_run, repo, env, base)]  # lane D
    files = [p for p in await changed_files(repo, env, base) if checks_profile.matches(p, paths)]
    return [p for p in files if not _NO_TEST_FILE.search(os.path.basename(p))]


async def tests_collected(files: list[str], run: list[str], cwd: str,
                          env: dict) -> tuple[str | None, list[str]]:  # fmt: skip
    """-> (why the change is red, or None; the files without a verdict). pytest and
    unittest (Python 3.12) exit 5 when a file holds no test; one whose tests are all
    skipped or deselected holds some. Another runner cannot say: no verdict."""
    collect = _collecting(run)
    empty, uncounted, shown = [], [], ""
    for path in files:
        code, out = None, ""
        named = _TEST_FILE.search(os.path.basename(path))
        if collect is not None and path.endswith(".py") and not named:
            continue  # by its name no test file to pytest and unittest: a helper
        if collect is not None and named:
            cmd = [*collect, path]
            with contextlib.suppress(FileNotFoundError, TimeoutError):
                code, out = await _run(cmd, cwd, env, QUALITY_CHECK_TIMEOUT_S, check=False)
        # 0 with "no tests collected": a conftest.py that makes a success of it
        if (code == 5 or (code == 0 and _NO_TESTS.search(out))) and not _NOT_EMPTY.search(out):
            empty.append(path)
            shown += f"\n\n$ {' '.join(cmd)}\n{out[-1000:]}"
        elif code not in (0, 5):
            uncounted.append(path)
    if not empty:
        return None, uncounted
    return (
        "The change adds or edits test files that test nothing: the test runner collects no "
        f"test from {', '.join(empty)}. Put the missing tests in them (pytest: functions named "
        f"test_*), or give a helper module another name.{shown}"
    ), uncounted


# Q16 (C07): the existing tests that pass on the base must still run and pass.
# What can change which tests pytest collects or runs, beside the protected
# test files themselves (a change that touches none of these runs no check).
COLLECTION_FILES = {
    "conftest.py", "__init__.py", "pytest.ini", ".pytest.ini", "pyproject.toml", "tox.ini",
    "setup.cfg", "sitecustomize.py", "usercustomize.py",
}  # fmt: skip


def can_change_collection(paths: list[str]) -> bool:
    return any(os.path.basename(p) in COLLECTION_FILES or p.endswith(".pth") for p in paths)


async def _suite(repo: str, env: dict, base: str) -> tuple[list[str], int]:
    """(the test command, its timeout): the profile's tests.run and full-stage
    timeout at `base`, else pytest -q and QUALITY_CHECK_TIMEOUT_S."""
    try:
        profile = await checks_profile.load(_run, repo, env, base)
    except checks_profile.ProfileError:
        profile = None
    stack_gate.with_services(profile)  # lane D: each run of the tests has them beside it
    run = profile.tests_run if profile and profile.tests_run else DEFAULT_TESTS_RUN
    return run, (profile.timeouts.get("full", QUALITY_CHECK_TIMEOUT_S) if profile
                 else QUALITY_CHECK_TIMEOUT_S)  # fmt: skip


async def junit_outcomes(cwd: str, env: dict, run: list[str], timeout: int,
                         workdir: str) -> dict | None:  # fmt: skip
    """The whole suite with `run` (pytest) and a JUnit report outside `cwd`:
    {test id: "passed" | "skipped" | "failed"}; None when there is no report."""
    import xml.etree.ElementTree as ET  # nosec B405 - pytest's own report, see below

    fd, report = tempfile.mkstemp(prefix="junit-", suffix=".xml", dir=workdir)
    os.close(fd)
    os.remove(report)
    try:
        try:
            async with services.beside(env) as env:  # lane D
                await _run([*run, f"--junitxml={report}"], cwd, env, timeout, check=False)
        except (FileNotFoundError, TimeoutError):
            return None
        try:
            # written by pytest; Python's expat refuses entity expansion attacks
            root = ET.parse(report).getroot()  # nosec B314
        except (OSError, ET.ParseError):
            return None
    finally:
        with contextlib.suppress(FileNotFoundError):
            os.remove(report)
    outcomes = {}
    for case in root.iter("testcase"):
        name = f"{case.get('classname', '')}::{case.get('name', '')}"
        tags = {child.tag for child in case}
        outcomes[name] = ("failed" if tags & {"failure", "error"}
                          else "skipped" if "skipped" in tags else "passed")  # fmt: skip
    return outcomes


async def base_outcomes(repo: str, env: dict, base: str, workdir: str) -> dict | None:
    """The existing tests' outcomes on the base commit (pytest only; else None)."""
    run, timeout = await _suite(repo, env, base)
    if not _is_pytest(run):
        return None  # another runner: not covered (D-079 (a))
    async with _base_worktree(repo, env, base, workdir) as (scratch, scratch_env):
        return await junit_outcomes(scratch, scratch_env, run, timeout, workdir)


async def pass_to_pass(repo: str, env: dict, base: str, workdir: str, cache: dict,
                       gated: tuple[list[str], str] | None = None) -> str | None:  # fmt: skip
    """Why the change is red, or None: when the change touches a file that can
    change collection (COLLECTION_FILES), every test that passes on the base
    must run and pass with it — not be left out, deselected or skipped by a
    new conftest.py or pytest setting. `cache` keeps the base's outcomes
    (base_outcomes) for the task's later gates. `gated` (Q16 C07, the
    worker): (the paths touched, HEAD) taken before the gate ran the change's
    code — a file that deletes itself while the gate runs still counts, and
    the change's tests run on a scratch worktree of that commit (what is
    pushed), not on a working tree the gate's code could have changed."""
    touched = await touched_paths(repo, env, base)
    if not can_change_collection([*(gated[0] if gated else []), *touched]):
        return None
    if "outcomes" not in cache:
        cache["outcomes"] = await base_outcomes(repo, env, base, workdir)
    passing = [name for name, outcome in (cache["outcomes"] or {}).items() if outcome == "passed"]
    if not passing:
        return None
    run, timeout = await _suite(repo, env, base)
    if gated is None:
        return _not_passing(passing, await junit_outcomes(repo, env, run, timeout, workdir))
    async with _base_worktree(repo, env, gated[1], workdir) as (scratch, scratch_env):
        return _not_passing(passing, await junit_outcomes(scratch, scratch_env, run, timeout,
                                                          workdir))  # fmt: skip


def _not_passing(passing: list[str], after: dict | None) -> str | None:
    """Why the change is red: a test in `passing` (on the base) that does not
    pass in `after` (the change's report), or no report at all."""
    if not passing:
        return None
    if after is None:
        return ("The existing tests produced no test report with the change (pytest "
                "--junitxml), so the gate cannot show that they still run.")  # fmt: skip
    gone = [name for name in passing if after.get(name) != "passed"]
    if not gone:
        return None
    shown = ", ".join(f"{n} ({after.get(n, 'not run')})" for n in gone[:20])
    return (
        "Existing tests that pass on the base commit do not pass with the change: "
        f"{shown}{' …' if len(gone) > 20 else ''}. Existing tests may not be skipped, "
        "deselected or left out (a new conftest.py or pytest setting that does so is part "
        "of the change); make the change pass them."
    )


# Code-quality round Q8 — the target's stack, from a target image's caches.
# A target image (deploy/Containerfile.target) bakes one dependency cache per
# lockfile under SWARM_DEPS_ROOT/<sha256 of the lockfile>/: `node_modules`
# (npm ci, or pnpm / yarn) or `venv` (the target's uv.lock or requirements).
LOCKFILES = {
    "package-lock.json": "npm", "npm-shrinkwrap.json": "npm", "pnpm-lock.yaml": "pnpm",
    "yarn.lock": "yarn", "uv.lock": "uv", "requirements.txt": "pip",
}  # fmt: skip
MANIFESTS = {"package.json", "pyproject.toml"}


class DependencyError(PoisonError):
    """Q8: no cache for a lockfile, or a change to the dependencies — the
    task fails at once (not a repair cycle): it needs a rebuilt target image."""


def deps_root() -> str:
    """SWARM_DEPS_ROOT (set by a target image); empty = not a target image."""
    return os.environ.get("SWARM_DEPS_ROOT", "")


def deps_q16_on() -> bool:
    """SWARM_DEPS_Q16=0 restores Q8's dependency handling in a target image:
    any package.json / pyproject.toml edit is a dependency change (C16), and
    the venv of the last Python lockfile in path order wins (C18)."""
    return os.environ.get("SWARM_DEPS_Q16", "1") != "0"


def lockfile_kind(path: str) -> str | None:
    name = os.path.basename(path)
    # lane D: bun, deno, poetry, in an image whose profile named them (agent/toolchain.py)
    return LOCKFILES.get(name) or toolchain.lockfile_kind(name, deps_root())


async def lockfiles_at(repo: str, env: dict, base: str) -> list[str]:
    listing = await _git_paths(["ls-tree", "-r", "--name-only", base], repo, env)  # Q16 (C09)
    ignored = await stack_gate.ignored(_run, repo, env, base)  # lane D
    return [p for p in listing if lockfile_kind(p) and "node_modules/" not in p
            and not checks_profile.matches(p, ignored)]  # fmt: skip


def lockfile_key(repo: str, path: str) -> str:
    import hashlib

    with open(os.path.join(repo, path), "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


async def prepare_dependencies(
    repo: str, env: dict, base: str, root: str, lockfiles: list[str] | None = None
) -> dict:
    """Make the cache of every lockfile at `base` available to the gate:
    `node_modules` linked beside its lockfile, a venv's bin first on PATH.
    Returns the environment for the engine and the gate; a lockfile without a
    cache is DependencyError. `lockfiles`: instead of those at `base` (lane C,
    agent/merged_lockfiles.py)."""
    env = dict(env)
    toolchain.fresh(root)  # lane D
    exclude = []
    venvs = []
    for path in await lockfiles_at(repo, env, base) if lockfiles is None else lockfiles:
        cache = os.path.join(root, lockfile_key(repo, path))
        kind = lockfile_kind(path)
        if kind == "deno":  # lane D
            if not os.path.isdir(os.path.join(cache, "deno")):
                raise DependencyError(f"no dependency cache for {path}")
            env.update(toolchain.deno_env(cache))
        if kind in ("npm", "pnpm", "yarn", "bun") or (  # lane D: Deno beside a package.json
            kind == "deno" and os.path.isdir(os.path.join(cache, "node_modules"))
        ):
            modules = os.path.join(cache, "node_modules")
            if not os.path.isdir(modules):
                raise DependencyError(f"no dependency cache for {path}")
            link = os.path.join(repo, os.path.dirname(path), "node_modules")
            if not os.path.lexists(link):
                os.symlink(modules, link)
            exclude.append("/" + os.path.join(os.path.dirname(path), "node_modules").lstrip("/"))
        elif kind != "deno":
            venv = os.path.join(cache, "venv")
            if not os.path.isdir(os.path.join(venv, "bin")):
                raise DependencyError(f"no dependency cache for {path}")
            venvs.append((path.count("/"), kind not in ("uv", "poetry"), path, venv))
    # Q16 (C18): the shallowest lockfile's venv (uv.lock before requirements.txt
    # at one depth) is first on PATH and is VIRTUAL_ENV — not the last in path order
    for *_, venv in sorted(venvs, reverse=True) if deps_q16_on() else venvs:
        env["PATH"] = os.path.join(venv, "bin") + os.pathsep + env.get("PATH", "")
        env["VIRTUAL_ENV"] = venv
    if exclude and os.path.isdir(os.path.join(repo, ".git")):  # never part of the change
        os.makedirs(os.path.join(repo, ".git", "info"), exist_ok=True)
        with open(os.path.join(repo, ".git", "info", "exclude"), "a") as f:
            f.write("\n" + "\n".join(exclude) + "\n")
    return env


# Q16 (C16): the parts of a manifest that are its dependencies
PYPROJECT_DEPENDENCIES = {"project": ("dependencies", "optional-dependencies"),
                          "dependency-groups": None, "build-system": ("requires",),
                          "tool": ("uv",)}  # fmt: skip
PACKAGE_JSON_DEPENDENCIES = (
    "dependencies", "devDependencies", "optionalDependencies", "peerDependencies",
    "bundleDependencies", "bundledDependencies", "overrides", "resolutions", "workspaces",
)  # fmt: skip
PNPM_DEPENDENCIES = ("overrides", "patchedDependencies")  # package.json "pnpm": {...}
# a manifest whose lockfile (and so the image's cache) can follow it (C16)
MANIFEST_LOCKS = {"package.json": ("npm", "pnpm", "yarn", "bun", "deno"),
                  "pyproject.toml": ("uv", "poetry"),
                  "deno.json": ("deno",), "deno.jsonc": ("deno",)}  # fmt: skip


def manifest_dependencies(path: str, text: str | None):
    """The dependency fields of a manifest's text (None: no file), or None
    when it does not parse (the gate reports that, not this check)."""
    if text is None:
        return {}
    try:
        if os.path.basename(path) == "package.json":
            data = json.loads(text)
            out = {k: data[k] for k in PACKAGE_JSON_DEPENDENCIES if k in data}
            pnpm = data.get("pnpm", {})
            if isinstance(pnpm, dict):
                out.update({f"pnpm.{k}": pnpm[k] for k in PNPM_DEPENDENCIES if k in pnpm})
            if "bun" in toolchain.kinds(deps_root()):  # lane D
                out.update({k: data[k] for k in toolchain.BUN_DEPENDENCIES if k in data})
            return out
        if os.path.basename(path).startswith("deno.json"):  # lane D
            return toolchain.deno_dependencies(text)
        data = tomllib.loads(text)
    except (ValueError, TypeError, AttributeError):
        return None
    out = {}
    for table, keys in PYPROJECT_DEPENDENCIES.items():
        value = data.get(table, {})
        if keys is None:
            if table in data:
                out[table] = value
        elif isinstance(value, dict):
            out.update({f"{table}.{k}": value[k] for k in keys if k in value})
    if "poetry" in toolchain.kinds(deps_root()):  # lane D
        out["tool.poetry"] = toolchain.poetry_dependencies(data)
    return out


async def _manifest_changes_dependencies(repo: str, env: dict, base: str, path: str) -> bool:
    code, old = await _run(["git", "show", f"{base}:{path}"], repo, env, 60, check=False)
    try:
        with open(os.path.join(repo, path), errors="replace") as f:
            new = f.read()
    except FileNotFoundError:
        new = None
    before = manifest_dependencies(path, old if code == 0 else None)
    after = manifest_dependencies(path, new)
    return before is not None and after is not None and before != after


def _declares_workspace(repo: str, directory: str, name: str) -> bool:
    if name in ("deno.json", "deno.jsonc"):  # lane D
        return toolchain.deno_workspace(os.path.join(repo, directory))
    try:
        with open(os.path.join(repo, directory, name), errors="replace") as f:
            text = f.read()
        if name == "package.json":
            data = json.loads(text)
            pnpm = os.path.join(repo, directory, "pnpm-workspace.yaml")
            return (isinstance(data, dict) and "workspaces" in data) or os.path.isfile(pnpm)
        return "workspace" in tomllib.loads(text).get("tool", {}).get("uv", {})
    except (OSError, ValueError, TypeError, AttributeError):
        return False


def _governed(repo: str, path: str, locks: set[str]) -> bool:
    """Q16 (C16): a lockfile of the manifest's kind lies beside it, or in an
    ancestor directory whose manifest declares a workspace — a manifest no
    lockfile follows (a fixture, an example) has no cache to rebuild."""
    name, here = os.path.basename(path), os.path.dirname(path)
    for lock in locks:
        there = os.path.dirname(lock)
        if lockfile_kind(lock) not in MANIFEST_LOCKS[name]:
            continue
        if there == here or ((there == "" or here.startswith(there + "/"))
                             and _declares_workspace(repo, there, name)):  # fmt: skip
            return True
    return False


async def dependency_changes(repo: str, env: dict, base: str) -> list[str]:
    """Lockfiles the run changed, and manifests whose dependency fields it
    changed where a lockfile follows them (a target image cannot follow).
    Q16 (C16): any other manifest edit — a [tool.ruff] table, a package.json
    script, a fixture's package.json — is left to the gate."""
    ignored = await stack_gate.ignored(_run, repo, env, base)  # lane D: lockfiles, and no manifest
    touched = [p for p in await touched_paths(repo, env, base)
               if not (lockfile_kind(p) and checks_profile.matches(p, ignored))]  # fmt: skip
    if not deps_q16_on():  # SWARM_DEPS_Q16=0: as Q8
        return [p for p in touched if lockfile_kind(p) or os.path.basename(p) in MANIFESTS]
    locks = set(await lockfiles_at(repo, env, base)) | {p for p in touched if lockfile_kind(p)}
    out = []
    for p in touched:
        if lockfile_kind(p) or (
            os.path.basename(p) in MANIFEST_LOCKS
            and _governed(repo, p, locks)
            and await _manifest_changes_dependencies(repo, env, base, p)
        ):
            out.append(p)
    return out


def build_message(task) -> str:
    """Task message with the repro-test-first policy (T2.2) applied."""
    message = task.title or f"work task {task.task_id}"
    if task.spec_ref:
        message += f"\n\nFull spec: artifact {task.spec_ref} (SeaweedFS)."
    if task.verify_cmd:
        message += f"\n\nSuccess criterion: `{task.verify_cmd}` must pass."
    if REPRO_TEST_POLICY:
        template = _read_convention("repro-tests.md")
        if template:
            message += "\n\n" + template
    if protect_tests_on():  # Q6
        message += "\n\n" + (PROTECT_RULE_TESTS_CHANGE if tests_change_allowed(task)
                               else PROTECT_RULE)  # fmt: skip
    if blocked_exit_on():  # Q7
        message += "\n\n" + BLOCKED_RULE
    if repro_enforce_on() and is_bug_task(task):  # Q7
        message += (
            "\n\nThis is a bug fix: add a new test file that fails on the code as it is and "
            "passes with your fix. The gate runs your new tests against the unchanged code."
        )
    return message


def _read_convention(name: str) -> str:
    path = os.path.join(os.path.dirname(__file__), "..", "conventions", name)
    try:
        with open(path) as f:
            return f.read().strip()
    except OSError:
        return ""


def repair_message(original: str, check_output: str, cycle: int) -> str:
    """Grounded repair prompt: the ACTUAL failing tool output, verbatim.

    Never asks the model to 're-check itself' — external signal only
    (v4.1 T2.1; intrinsic self-correction is verified not to work).
    """
    return (
        f"{original}\n\n"
        f"--- REPAIR CYCLE {cycle}/{MAX_REPAIR_CYCLES} ---\n"
        "Your previous change fails the project's quality checks. The exact "
        "tool output is below. Fix ONLY what it reports; do not refactor "
        "anything else.\n\n"
        f"```\n{check_output[-4000:]}\n```"
    )


def _parse_tokens(output: str) -> int:
    total = 0
    for sent, sk, recv, rk in _TOKENS_RE.findall(output):
        total += int(float(sent) * (1000 if sk else 1))
        total += int(float(recv) * (1000 if rk else 1))
    return total


def _parse_codex_tokens(output: str) -> int:
    """Codex-shaped token accounting (v4.2 T7.2).

    Codex does not print aider's "Tokens: Xk sent, Yk received" line, so
    the aider regex would meter only the floor. The total exec prints at
    shutdown wins — the last "tokens used" line, a cumulative figure; without
    one, "input: N output: M" lines are summed. Words like "input" and
    "output" elsewhere in the transcript are not counts.
    """
    totals = _CODEX_TOTAL_RE.findall(output)
    if totals:
        return int(totals[-1].replace(",", ""))
    return sum(
        int(inp.replace(",", "")) + int(outp.replace(",", ""))
        for inp, outp in _CODEX_IO_RE.findall(output)
    )


def parse_tokens(output: str) -> int:
    """Engine-aware token parser: Codex output differs from aider's; Q12's
    engines leave theirs in a trajectory (mini) or a last line (OpenHands)."""
    if ENGINE in engines.SEALED and not ENGINE_CMD:
        return engines.tokens(ENGINE, output, list(_ENGINE_EXTRA.get()))
    return _parse_codex_tokens(output) if ENGINE == "codex" else _parse_tokens(output)


def build_env() -> dict:
    """Engine subprocess environment, honoring the Headroom proxy switch."""
    env = {
        **os.environ,
        "OLLAMA_API_BASE": OLLAMA_API_BASE,
        "GIT_TERMINAL_PROMPT": "0",
        # on a machine with a desktop aider opens a page about a model it does not know, and waits
        "AIDER_SHOW_MODEL_WARNINGS": "false",
    }
    if HEADROOM_ENABLED:
        # aider/litellm honor OPENAI_API_BASE for openai/<model> names;
        # the proxy forwards to Ollama/vLLM (or LiteLLM) upstream.
        env["OPENAI_API_BASE"] = HEADROOM_URL
        env["OPENAI_BASE_URL"] = HEADROOM_URL
    if checks_profile.enabled() or protect_tests_on():
        # Q16 (C08): what is read "from the base" (the profile, the protected
        # files) is the base commit itself — never a `git replace` the engine made
        env["GIT_NO_REPLACE_OBJECTS"] = "1"
    return env


# Review R15: inside this context every _run starts a new process group and
# kills it when the command returns (the escalation lane's host-mode gate).
_OWN_GROUPS: contextvars.ContextVar[bool] = contextvars.ContextVar("own_groups", default=False)


@contextlib.contextmanager
def own_process_groups():
    strays.adopt(services.DIRECTORY)  # lane D: what leaves its group is ended all the same
    token = _OWN_GROUPS.set(True)
    try:
        yield
    finally:
        _OWN_GROUPS.reset(token)


# Q16 (C11): inside lane_git_calls() every `git` command _run is given runs as
# the escalation lane's own git (an absolute system path, hooks off) — the
# shared Q6/Q7 helpers then never look git up on a PATH the gate's code can write.
_GIT: contextvars.ContextVar[tuple[str, ...]] = contextvars.ContextVar("git", default=("git",))


@contextlib.contextmanager
def lane_git_calls(git: list[str]):
    token = _GIT.set(tuple(git))
    try:
        yield
    finally:
        _GIT.reset(token)


def _kill_group(pgid: int) -> None:
    try:
        os.killpg(pgid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass  # the group is already empty


@strays.counted  # lane D
async def _run(
    cmd: list[str],
    cwd: str,
    env: dict,
    timeout: int,
    check: bool = True,
    stdin_data: bytes | None = None,
    own_group: bool = False,
) -> tuple[int, str]:
    """`stdin_data`: bytes for the command's stdin (else /dev/null).
    `own_group` (review R15): the command runs in a new process group, which
    is killed when it returns — nothing it started outlives it in the group."""
    own_group = own_group or _OWN_GROUPS.get()
    if cmd[:1] == ["git"] and _GIT.get() != ("git",):
        cmd = [*_GIT.get(), *cmd[1:]]
    try:
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            cwd=cwd,
            env=env,
            # never the worker's stdin: `codex exec` appends piped stdin to its prompt
            stdin=asyncio.subprocess.PIPE if stdin_data is not None else asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
            start_new_session=own_group,
        )
    except OSError as err:
        if err.errno not in (errno.EACCES, errno.ENOEXEC):
            raise
        why = ("it has no #! line" if err.errno == errno.ENOEXEC else
               "not executable, or on a noexec mount: Docker's default for the agents' /tmp "
               "(SANDBOX_TMPFS_SIZE=4g,exec allows it)")  # fmt: skip
        raise CannotExecute(err.errno, f"{cmd[0]} cannot be executed here: {why}") from err
    strays.began(proc.pid)  # lane D
    try:
        out_bytes, _ = await asyncio.wait_for(proc.communicate(stdin_data), timeout=timeout)
    except TimeoutError as err:
        proc.kill()
        if own_group:
            _kill_group(proc.pid)
        raise TimeoutError(f"{cmd[0]} exceeded {timeout}s") from err
    except asyncio.CancelledError:
        # R20: the step was cancelled (its claim was lost): the command and
        # everything in its group go with it
        if proc.returncode is None:
            proc.kill()
        if own_group:
            _kill_group(proc.pid)
        raise
    if own_group:
        _kill_group(proc.pid)
    out = out_bytes.decode(errors="replace")
    if check and proc.returncode != 0:
        failed = RuntimeError(f"{cmd[0]} exited {proc.returncode}:\n{out[-2000:]}")
        failed.output = out  # whole: an engine's token count may lie before the tail
        raise failed
    return proc.returncode or 0, out


async def changed_python_files(repo: str, env: dict, base: str = "HEAD") -> list[str]:
    """Python files added/copied/modified/renamed since `base`, plus untracked ones.

    `base` is the commit the task branch started from: aider auto-commits
    its edits, so a diff against HEAD would miss them (DECISIONS D-030).
    The diff covers committed and uncommitted changes alike.
    """
    _, diff = await _run(
        ["git", "diff", "--name-only", "--diff-filter=ACMR", base], repo, env, 60, check=False
    )
    _, untracked = await _run(
        ["git", "ls-files", "--others", "--exclude-standard"], repo, env, 60, check=False
    )
    files = []
    for line in (diff + "\n" + untracked).splitlines():
        path = line.strip()
        if path.endswith(".py") and path not in files:
            files.append(path)
    return files


def _ms_since(start: float) -> int:
    return int((time.monotonic() - start) * 1000)


# Q15: the gate's failing checks, for an outcome lesson (set by the repair loop)
_FAILED_CHECKS: contextvars.ContextVar[list | None] = contextvars.ContextVar(
    "failed_checks", default=None
)


def _failed(name: str) -> None:
    found = _FAILED_CHECKS.get()
    if found is not None:
        found.append(name)


def _not_run(tool: str, err: FileNotFoundError) -> str:
    """Why a check could not start."""
    return err.strerror if isinstance(err, CannotExecute) else f"gate tool {tool} is not installed"


async def check_workspace(
    repo: str,
    env: dict,
    verify_cmd: str = "",
    timings: dict | None = None,
    base: str = "HEAD",
    git_env: dict | None = None,
) -> tuple[bool, str]:
    """Run the two-stage quality gate (T2.1, L2.1). Returns (green, output).

    Stage 1: QUALITY_FAST_CHECK on the .py files changed since `base` (the
    task's starting commit); red returns
    immediately with just that output. Skipped when no Python changed.
    Stage 2: every QUALITY_CHECKS command, then verify_cmd (T3.1).
    pytest exit code 5 (no tests collected) counts as green. The gate fails
    closed: a configured check whose binary is missing is RED ("gate tool
    <name> is not installed"), never skipped (review R3).
    `timings`, when given, receives stage1_ms / stage2_ms (None = not run).
    `git_env` is the environment for the gate's own `git` calls (which files
    changed) when the checks themselves run with a reduced `env` — the
    escalation lane.
    Inside `own_process_groups()` (review R15, ESCALATION_GATE=host) every
    command runs in its own process group, killed when it returns.
    Code-quality round Q5: when the base commit carries a checks profile
    (`.swarm/checks.toml`, read from `base` — never the working tree) its
    stages run instead (profile_gate); without one, the gate below is exactly
    the one before. An invalid profile is red.
    """
    if deps_root():  # lane D: nothing a tool kept from the gate before
        toolchain.fresh(deps_root())
    timings = {} if timings is None else timings
    timings["stage1_ms"] = timings["stage2_ms"] = None
    try:
        profile = await checks_profile.load(_run, repo, git_env or env, base)
    except checks_profile.ProfileError as err:
        return (
            False,
            f"the checks profile {checks_profile.PATH} at the base commit is invalid: {err}",
        )
    if profile is not None:
        return await profile_gate(profile, repo, env, verify_cmd, timings, base, git_env)

    files = (
        await changed_python_files(repo, git_env or env, base) if QUALITY_FAST_CHECK.strip() else []
    )
    if files:
        start = time.monotonic()
        argv = shlex.split(QUALITY_FAST_CHECK) + files
        shown = f"{QUALITY_FAST_CHECK} {' '.join(shlex.quote(f) for f in files)}"
        try:
            code, out = await _run(argv, repo, env, QUALITY_CHECK_TIMEOUT_S, check=False)
        except FileNotFoundError as err:
            _failed(QUALITY_FAST_CHECK)
            return False, f"$ {shown}\n{_not_run(argv[0], err)}"
        timings["stage1_ms"] = _ms_since(start)
        if code:
            _failed(QUALITY_FAST_CHECK)
            return False, f"$ {shown}\n{out}"

    start = time.monotonic()
    outputs = []
    green = True
    for check_cmd in [c.strip() for c in QUALITY_CHECKS.split(";") if c.strip()]:
        argv = shlex.split(check_cmd)
        try:
            code, out = await _run(argv, repo, env, QUALITY_CHECK_TIMEOUT_S, check=False)
        except FileNotFoundError as err:
            outputs.append(f"$ {check_cmd}\n{_not_run(argv[0], err)}")
            green = False
            _failed(check_cmd)
            continue
        outputs.append(f"$ {check_cmd}\n{out}")
        if argv[0] == "pytest" and code == 5:
            continue  # no tests collected — nothing to fail
        if code != 0:
            green = False
            _failed(check_cmd)
    if verify_cmd:  # per-subtask verification (T3.1)
        argv = shlex.split(verify_cmd)
        try:
            code, vout = await _run(argv, repo, env, QUALITY_CHECK_TIMEOUT_S, check=False)
        except CannotExecute as err:  # there, but not startable: red, so it can be repaired
            code, vout = 126, _not_run(argv[0], err)
        green = green and code == 0
        if code != 0:
            _failed(verify_cmd)
        outputs.append(f"$ {verify_cmd}\n{vout}")
    timings["stage2_ms"] = _ms_since(start)
    return green, "\n\n".join(outputs)


async def _clone(clone: list[str], remote: str, name: str, workdir: str, env: dict) -> None:
    """A shallow clone of the branch the change will be a pull request into
    (Q4: FORGEJO_BASE_BRANCH, default integration) — or, with SWARM_OPEN_PR=0
    or a remote without that branch, of its default branch, as before."""
    from agent import pull_requests  # no import cycle at module load

    if pull_requests.enabled():
        base = pull_requests.base_branch()
        code, out = await _run([*clone, "--branch", base, remote, name], workdir, env, 300,
                               check=False)  # fmt: skip
        if code == 0:
            return
        log.warning("no branch %s to clone (%s); cloning the default branch", base,
                    out.strip().splitlines()[-1:] if out.strip() else "")  # fmt: skip
        shutil.rmtree(os.path.join(workdir, name), ignore_errors=True)
    await _run([*clone, remote, name], workdir, env, 300)


async def changed_files(repo: str, env: dict, base: str) -> list[str]:
    """Every file added/copied/modified/renamed since `base`, plus untracked ones."""
    spec = ["--", ".", *_swarm_excludes()]  # Q16 (C01): the fast stage never sees them
    diff = await _git_paths(["diff", "--name-only", "--diff-filter=ACMR", base, *spec], repo, env)
    untracked = await _git_paths(["ls-files", "--others", "--exclude-standard", *spec], repo, env)
    return list(dict.fromkeys(diff + untracked))  # Q16 (C09): unquoted


async def _stage(checks: list, repo: str, env: dict, timeout: int,
                 files: list[str] | None = None) -> tuple[bool, list[str]]:  # fmt: skip
    """Run one stage's checks; every one runs, any red makes the stage red.
    `files` (the fast stage): each check gets the changed files its globs
    match, and is skipped when there are none. A missing tool is red."""
    green, outputs = True, []
    for check in checks:
        argv = list(check.run)
        if files is not None:
            mine = [f for f in files if checks_profile.matches(f, check.files)]
            if not mine:
                continue
            argv += mine
        shown = " ".join(shlex.quote(a) for a in argv)
        try:
            code, out = await _run(argv, repo, env, timeout, check=False)
        except FileNotFoundError as err:
            outputs.append(f"$ {shown}\n{_not_run(argv[0], err)}")
            green = False
            _failed(shown)
            continue
        outputs.append(f"$ {shown}\n{out}")
        if code not in check.ok:
            green = False
            _failed(shown)
    return green, outputs


async def profile_gate(profile, repo: str, env: dict, verify_cmd: str, timings: dict,
                       base: str, git_env: dict | None = None) -> tuple[bool, str]:  # fmt: skip
    """Q5: canon (lane D) -> fast -> types -> full -> verify_cmd. A red stage returns at once
    with only its own output. Timings: stage1_ms (fast), types_ms, stage2_ms
    (full + verify_cmd); None = not run."""
    timings["types_ms"] = None
    stack_gate.with_services(profile)  # lane D
    timeout = profile.timeouts
    green, stack = await canon.stage(profile, repo, git_env or env, base, _run, timings)  # lane D
    if not green:
        _failed(canon.NAME)
        return False, "\n\n".join(stack)
    files = await changed_files(repo, git_env or env, base)
    start = time.monotonic()
    green, out = await _stage(profile.fast, repo, env, timeout.get("fast", QUALITY_CHECK_TIMEOUT_S),
                              files)  # fmt: skip
    if out:
        timings["stage1_ms"] = _ms_since(start)
    if not green:
        return False, "\n\n".join(out)
    if profile.types:
        start = time.monotonic()
        green, out = await _stage(profile.types, repo, env,
                                  timeout.get("types", QUALITY_CHECK_TIMEOUT_S))  # fmt: skip
        timings["types_ms"] = _ms_since(start)
        if not green:
            return False, "\n\n".join(out)
    start = time.monotonic()
    async with services.beside(env) as beside:  # lane D: shared, as by the steps of a CI job
        green, outputs = await _stage(profile.full, repo, beside,
                                      timeout.get("full", QUALITY_CHECK_TIMEOUT_S))  # fmt: skip
    if verify_cmd:  # per-subtask verification (T3.1)
        argv = shlex.split(verify_cmd)
        try:
            async with services.beside(env) as beside:  # lane D: not what the stage left there
                code, vout = await _run(argv, repo, beside, QUALITY_CHECK_TIMEOUT_S, check=False)
        except FileNotFoundError as err:
            code, vout = 127, _not_run(argv[0], err)
        green = green and code == 0
        if code != 0:
            _failed(verify_cmd)
        outputs.append(f"$ {verify_cmd}\n{vout}")
    timings["stage2_ms"] = _ms_since(start)
    return green, "\n\n".join([*stack, *outputs])


def _remote(secret: str) -> str:
    """Clone/push URL. Nothing of `secret` is in it: git is given this as an
    argument and writes it to .git/config; the token goes through git_auth()."""
    return f"{FORGEJO_URL}/{FORGEJO_OWNER}/{FORGEJO_REPO}.git"


async def workspace_diff(repo: str, env: dict, base: str) -> str:
    """Everything the task changed since `base`: committed, uncommitted and
    new files (byte-code caches excluded).

    Uses a scratch index, so the workspace's own index — which the engine
    reads on a later run — is left exactly as it was.
    """
    scratch = {**env, "GIT_INDEX_FILE": os.path.join(repo, ".git", "swarm-review-index")}
    await _run(["git", "read-tree", "HEAD"], repo, scratch, 60, check=False)
    await _run(["git", "add", "-A"], repo, scratch, 60, check=False)
    spec = ["--", ".", ":(exclude,glob)**/__pycache__/**", *_swarm_excludes()]  # Q16 (C01)
    _, diff = await _run(
        ["git", "diff", "--cached", base, *spec],
        repo,
        scratch,
        60,
        check=False,
    )
    return diff


def revision_message(original: str, notes: str) -> str:
    """The one forced revision after a rubric MISS (v4.2 T7.8): the grader's
    notes, verbatim — an external signal, like the gate output in a repair."""
    return (
        f"{original}\n\n"
        "--- RUBRIC REVISION (one round only) ---\n"
        "An independent grader scored your change against the task rubric and "
        "it missed. Its notes are below. Revise the change to meet the rubric; "
        "do not touch anything else.\n\n"
        f"```\n{notes[-3000:]}\n```"
    )


async def run_sandboxed_aider(
    task, secret: str, budget: ValkeyBudget, review=None, escalate: bool = False
) -> RunResult:
    """Clone, run the engine with the green gate + repair loop, push.

    The Forgejo token is a short-lived OpenBao lease, given only to the
    clone's and the push's git, in their environment (git_auth); a red final
    result NEVER pushes.

    Review R11 — both off unless the caller passes them:
    `review` (agent.review_gate.ReviewGate) judges a green change before the
    push: PASS pushes, a first rubric MISS forces exactly one revision, a
    block or a second MISS never pushes. `escalate=True` turns the final
    failure into an EscalationHandoff carrying the diff and the gate output.
    """
    branch = task.branch or f"feature/{task.task_id}"
    remote = _remote(secret)
    os.makedirs(SANDBOX_WORKDIR, exist_ok=True)
    workdir = tempfile.mkdtemp(prefix=f"task-{task.task_id[:8]}-", dir=SANDBOX_WORKDIR)
    env = build_env()
    message = build_message(task)
    result = RunResult(branch=branch)

    try:
        try:
            prepare_engine()
        except OSError as err:
            raise PoisonError(f"cannot prepare the {ENGINE} engine: {err}") from err
        await _clone(["git", "clone", "--depth", "1"], remote, "repo", workdir,
                     git_auth(env, remote, secret))  # fmt: skip
        repo = os.path.join(workdir, "repo")
        await _run(["git", "checkout", "-b", branch], repo, env, 60)
        if engine_identity_on():  # P3: an engine's own commits are the bot's
            await _run(["git", "config", "user.name", FORGEJO_BOT_USER], repo, env, 60)
            await _run(["git", "config", "user.email", f"{FORGEJO_BOT_USER}@swarm"], repo, env, 60)
        _, base = await _run(["git", "rev-parse", "HEAD"], repo, env, 60)
        base = base.strip()  # the gate's stage 1 diffs against this (D-030)
        if commit_work_on():  # Q3: the gate's caches are never part of the change
            os.makedirs(os.path.join(repo, ".git", "info"), exist_ok=True)
            with open(os.path.join(repo, ".git", "info", "exclude"), "a") as f:
                f.write("\n" + "\n".join(_SCRATCH_EXCLUDES) + "\n")
        _ENGINE_EXTRA.set(tuple(await engine_setup(repo, workdir, env, base, task)))  # Q2
        if deps_root():  # Q8: a target image — its caches for the lockfiles at the base
            env = await prepare_dependencies(repo, env, base, deps_root())

        empty = {"last": False}  # Q3: did the last run leave the tree at its base?
        bug = is_bug_task(task)

        async def fail_to_pass_step(green: bool, check_out: str) -> tuple[bool, str]:
            """Q7: a bug fix's new tests must fail on the base (enforced); any
            other task's are run and recorded only."""
            reason, result.new_tests_fail_on_base = await fail_to_pass(repo, env, base, workdir,
                                                                      bug)  # fmt: skip
            return (False, reason) if reason else (green, check_out)

        guard = None  # Q6: (protected tests at the base, protected config patterns)
        allow_tests = tests_change_allowed(task)
        if protect_tests_on():
            guard = await protection(repo, env, base, allow_tests)
        held_to = acceptance.wanted(task)  # lane B: B3, the tests and gates its prompt names
        if why := acceptance.hopeless(await acceptance.prepare(repo, env, base, held_to)):
            raise PoisonError(why)  # lane B: B3, before the engine spends anything
        restored_all: list[str] = []
        before: dict = {}  # Q16 (C07): the existing tests' outcomes on the base, run once
        uncounted: list[str] = []  # P3: the last gate's test files without a verdict

        async def engine_run(cmd: list[str], env: dict, check: bool) -> tuple[int, str]:
            async with model_turns.turn(task.task_id, lambda: _heartbeat(workdir)):  # P1
                _heartbeat(workdir)
                async with model_there.watched() as seen:
                    try:
                        ended = await _run(cmd, repo, env, TASK_TIMEOUT_S, check=check)
                    except (RuntimeError, TimeoutError) as err:
                        late = isinstance(err, TimeoutError)
                        await model_there.judged_only_when_there(seen, late)
                        raise
                # A2: aider also ends in peace when nobody answers it any more
                await model_there.judged_only_when_there()
                return ended

        async def engine_until_green(original: str, first: bool) -> tuple[bool, str]:
            """The engine run plus the grounded repair loop (T2.1/T2.6)."""
            prompt = original
            green = False
            check_out = ""
            noop = False  # P3: the last repair changed nothing
            for cycle in range(MAX_REPAIR_CYCLES + 1):
                _heartbeat(workdir)
                cmd = noop_fallback_cmd(f"{prompt}\n\n{NOOP_NOTE}") if noop else inside_cmd(prompt)
                tree = await tree_snapshot(repo, env) if cycle and noop_fallback_on() else None
                # Q16 (C35): a sealed engine's failed run (OpenHands' 124 at its wall
                # time) is charged what it spent before it fails the task as before
                sealed = ENGINE in engines.SEALED and not ENGINE_CMD
                try:
                    code, out = await engine_run(cmd, engine_env(env), check=not sealed)
                except RuntimeError as err:  # D-102: what it spent before it failed counts
                    result.tokens_spent += parse_tokens(getattr(err, "output", ""))
                    raise
                spent = max(parse_tokens(out), 1)  # engine-aware (aider|codex)
                result.tokens_spent += spent
                await budget.spend(spent)
                if code != 0:
                    raise RuntimeError(f"{cmd[0]} exited {code}:\n{out[-2000:]}")
                if deps_root():  # Q8: a target image cannot follow a dependency change
                    changed = await dependency_changes(repo, env, base)
                    if changed:
                        raise DependencyError(
                            "dependency change needs a rebuilt target image: " + ", ".join(changed)
                        )
                if blocked_exit_on():  # Q7: no gate, no repair, no push
                    reason = await blocked_reason(repo, env, base)
                    if reason is not None:
                        result.blocked = True
                        result.first_pass_green = False
                        raise BlockedError(f"blocked: {reason}")
                if commit_work_on():  # Q3: every engine's work is on the branch
                    await commit_work(repo, env, task)
                await drop_swarm_files(repo, env, base, task)  # Q16 (C01)
                restored: list[str] = []
                if guard is not None:  # Q6: before the gate, protected files go back
                    restored = await restore_protected(repo, env, base, *guard)
                    result.protected_restored += len(restored)
                    restored_all.extend(p for p in restored if p not in restored_all)
                noop = tree is not None and tree == await tree_snapshot(repo, env)
                if noop:
                    log.warning("task %s: repair %d changed nothing", task.task_id, cycle)
                gated = None  # Q16 (C07): what pass-to-pass needs, before the gate runs code
                if guard is not None and guard[0]:
                    _, head = await _run(["git", "rev-parse", "HEAD"], repo, env, 60)
                    gated = await touched_paths(repo, env, base), head.strip()

                _heartbeat(workdir)
                timings: dict = {"stage1_ms": None, "stage2_ms": None}
                failed_checks: list[str] = []  # Q15
                tests: list[str] = []  # P3: listed before the gate runs the change's code
                back = ""  # lane B: B3, what only the repair prompt says before the output
                empty["last"] = not allow_empty_change() and await unchanged(repo, env, base)
                if empty["last"]:  # Q3: red without running a check
                    green, check_out = False, NO_CHANGE_OUTPUT
                else:
                    if tests_must_collect_on():
                        tests = await changed_test_files(repo, env, base)
                    # lane B: B3, what the names mean, before the gate runs the change's code
                    kept = guard[0] if guard else ()
                    held = await acceptance.prepare(repo, env, base, held_to, kept)
                    failed_token = _FAILED_CHECKS.set([])
                    try:
                        green, check_out = await check_workspace(
                            repo, env, task.verify_cmd, timings, base
                        )
                        failed_checks = _FAILED_CHECKS.get() or []
                    finally:
                        _FAILED_CHECKS.reset(failed_token)
                if restored:  # Q6: the gate output (and the repair prompt) say so
                    check_out = f"{restored_note(restored)}\n\n{check_out}"
                if green and gated is not None:  # Q16 (C07): pass-to-pass
                    reason = await pass_to_pass(repo, env, base, workdir, before, gated)
                    if reason:
                        green, check_out = False, reason
                        failed_checks = ["pass-to-pass: the existing tests with the change"]
                if green and tests:  # P3
                    run = await _tests_run(repo, env, base)
                    others = await stack_gate.tests_also(_run, repo, env, base)  # lane D
                    reason, uncounted[:] = await stack_gate.tests_collected(
                        tests_collected, tests, run, repo, env, others)  # fmt: skip
                    if reason:
                        green, check_out = False, reason
                        failed_checks = ["collection: the change's test files"]
                if green and repro_enforce_on():  # Q7: fail-to-pass
                    green, check_out = await fail_to_pass_step(green, check_out)
                    if not green:
                        failed_checks = ["fail-to-pass: the new tests on the base commit"]
                if green and held:  # lane B: B3
                    if why := await acceptance.after_gate(held, repo, env, workdir, result):
                        green, check_out = False, why
                        back = f"{restored_note(restored)}\n\n" if restored else ""
                        failed_checks = ["the tests and gates the task's prompt names"]
                if not green and cycle == 0 and first and outcome_lessons_on():  # Q15
                    check = "no change" if empty["last"] else (failed_checks or ["the gate"])[0]
                    result.extra["first_red"] = {
                        "check": check,
                        "lines": first_error_lines(check_out, check, repo, workdir),
                        "tree": await tree_snapshot(repo, env),
                    }
                if cycle == 0 and first:
                    result.first_pass_green = green
                    result.gate_stage1_ms = timings["stage1_ms"]
                    result.gate_stage2_ms = timings["stage2_ms"]
                    result.gate_types_ms = timings.get("types_ms")
                if green:
                    break
                result.repair_cycles += 1
                if cycle < MAX_REPAIR_CYCLES:
                    log.warning(
                        "task %s red, repair cycle %d/%d",
                        task.task_id,
                        cycle + 1,
                        MAX_REPAIR_CYCLES,
                    )
                    prompt = repair_message(original, back + check_out, cycle + 1)
            return green, check_out

        green, check_out = await engine_until_green(message, first=True)
        if green and "first_red" in result.extra:  # Q15: red, then green — what the repair changed
            now = await tree_snapshot(repo, env)
            first_tree = result.extra["first_red"]["tree"]
            # Q16 (C45): never the gate's caches, whatever SWARM_COMMIT_WORK says
            spec = ["--", ".", *_scratch_pathspecs()]
            _, names = await _run(["git", "diff", "--name-only", first_tree, now, *spec], repo,
                                  env, 60, check=False)  # fmt: skip
            result.extra["repair_changed"] = sorted(n for n in names.splitlines() if n.strip())

        if green and review is not None:  # R11: the pre-push review step
            _heartbeat(workdir)
            diff = await workspace_diff(repo, env, base)
            verdict = await review.judge(diff, message, base, repo)
            if verdict.action == "revise":  # first rubric MISS: exactly one revision
                log.warning("task %s rubric MISS; one forced revision", task.task_id)
                green, check_out = await engine_until_green(
                    revision_message(message, verdict.notes), first=False
                )
                if green:
                    _heartbeat(workdir)
                    diff = await workspace_diff(repo, env, base)
                    verdict = await review.judge(diff, message, base, repo)
            if green and verdict.action != "push":
                await model_there.judged_only_when_there()  # A2: a reviewer nobody answered
                # A block, or a second MISS: never pushed, never a third round.
                result.check_output = check_out[-4000:]
                if verdict.action == "escalate" and escalate:
                    # notes last: the escalation prompt keeps the tail of this text
                    raise EscalationHandoff(
                        verdict.reason, diff, f"{check_out}\n\n{verdict.notes}".strip()
                    )
                raise PoisonError(f"{verdict.reason}; not pushing. {verdict.notes[-1500:]}")

        result.check_output = check_out[-4000:]
        if change_measured():  # Q16 (C48)
            result.changed_files, result.changed_lines = await change_size(repo, env, base)
        sections = result.extra.setdefault("pr_sections", {})
        if restored_all:  # Q6: what the pull request says
            sections["Protected files restored"] = restored_all
        if uncounted:  # P3
            sections[UNCOUNTED] = uncounted
        if allow_tests and protect_tests_on():
            changed = await touched_paths(repo, env, base)
            at_base = set(await _git_paths(["ls-tree", "-r", "--name-only", base], repo, env))
            profile_paths = await _tests_paths(repo, env, base)
            also = await stack_gate.tests_also(_run, repo, env, base)  # lane D
            profile_paths = [*profile_paths, *also]
            sections["Existing tests changed"] = [
                p for p in changed if p in at_base and checks_profile.matches(p, profile_paths)
            ]
        if not green:
            # T2.6: repair cap exceeded -> failed -> needs-human (R13). Never push red.
            reason = (
                f"red after {MAX_REPAIR_CYCLES} repair cycle(s); not pushing. "
                f"Last check output:\n{check_out[-1500:]}"
            )
            if empty["last"]:  # Q3
                reason = (
                    f"{NO_CHANGE}: the engine left the repository at its base commit after "
                    f"{MAX_REPAIR_CYCLES} repair cycle(s); not pushing."
                )
            if escalate:  # R11: swarm-hard + ROUTE_API_FALLBACK=1 -> the escalation lane
                raise EscalationHandoff(reason, await workspace_diff(repo, env, base), check_out)
            raise PoisonError(reason)

        # Bot pushes ONLY to feature/* (Hard Rule 4); auto-merge to
        # integration happens via the Forgejo API after checks pass.
        if not branch.startswith("feature/"):
            raise PoisonError(f"refusing to push non-feature branch {branch!r}")
        if not allow_empty_change() and await unchanged(repo, env, base):
            # Q3: a branch equal to its base is never pushed (whatever path led here)
            raise PoisonError(f"{NO_CHANGE}: the branch equals its base commit; not pushing.")
        deliver = DELIVERY.get()
        if deliver is not None:  # Q10: an evaluation grades the workspace instead
            await deliver(repo, env, base, result)
            return result
        _heartbeat(workdir)
        # Q4: the branch is this task's own (feature/<task_id>); a redelivered
        # task rebuilds it from the base, so its push replaces the earlier one
        # (an open pull request follows it) instead of being rejected.
        await push_branch(repo, env, branch, secret, base=base)
        return result
    except PoisonError as err:
        err.result = result  # Q3: the quality metrics of a failed run are recorded too
        raise
    except (RuntimeError, FileNotFoundError) as err:
        # Deterministic tool failure (a git or engine command exited non-zero,
        # a tool is missing): poison — failed, term(), morning triage (R13).
        poison = PoisonError(str(err))
        poison.result = result
        raise poison from err
    finally:
        _SWARM_WRITTEN.set(())  # Q16 (C01): this task's clone only
        shutil.rmtree(workdir, ignore_errors=True)


def push_force_on() -> bool:
    """SWARM_PUSH_FORCE=0 restores the push before Q4: not forced, so an existing
    feature/<task_id> with other commits is left alone (the push fails)."""
    return os.environ.get("SWARM_PUSH_FORCE", "1") != "0"


async def push_branch(repo: str, env: dict, branch: str, secret: str,
                      base: str | None = None) -> None:  # fmt: skip
    """The task's push: its own branch, forced (Q4; SWARM_PUSH_FORCE); Q14's
    winning candidate too. With `base`, a branch whose HEAD has the base's
    tree is never pushed (Q16 C06: whatever the working tree holds)."""
    if base and not allow_empty_change() and await branch_unchanged(repo, env, base):
        raise PoisonError(f"{NO_CHANGE}: the branch equals its base commit; not pushing.")
    force = ["--force"] if push_force_on() else []
    await _run(["git", "push", *force, "-u", "origin", branch], repo,
               git_auth(env, _remote(secret), secret), 300)  # fmt: skip


_FENCE_RE = re.compile(r"```[\w+-]*\n(.*?)```", re.S)
# a fence that opens and closes at the start of a line, and what follows on that line:
# inside it a diff of a document may have fences of its own
_WHOLE_FENCE_RE = re.compile(r"^(`{3,})[\w+-]*\n(.*?)^\1`*([^\n]*)", re.S | re.M)
_HUNK_RE = re.compile(r"@@ -(\d{1,9})(?:,(\d{1,9}))? \+(\d{1,9})(?:,(\d{1,9}))? @@")


def _count_hunks(diff: str) -> str:
    """The diff with the line counts its hunks really have. A model writes them by
    feel; git calls such a patch corrupt, or drops the lines beyond the count.

    Not for a hunk that ends in a line no diff has: there the count is all that
    tells of a line that is missing.
    (`git apply --recount` reads the next file's `---` line as a removed one when
    no `diff --git` line comes before it, and models leave that out.)"""
    lines = diff.split("\n")
    for i, line in enumerate(lines):
        head = _HUNK_RE.match(line)
        if not head:
            continue
        old, new, end = 0, 0, i + 1
        while end < len(lines) and (mark := lines[end][:1] or " ") in " +-\\":
            if [x[:4] for x in lines[end : end + 3]] == ["--- ", "+++ ", "@@ -"]:
                break  # the next file
            old, new, end = old + (mark in " -"), new + (mark in " +"), end + 1
        if end < len(lines) and not lines[end].startswith(("@@ -", "diff --git ", "--- ")):
            continue
        said = int(head[2] or 1), int(head[4] or 1)
        while (old, new) != said and not lines[end - 1]:
            old, new, end = old - 1, new - 1, end - 1  # empty, and not counted: between files
        if (old, new) != said:
            lines[i] = f"@@ -{head[1]},{old} +{head[3]},{new} @@{line[head.end() :]}"
    return "\n".join(lines)


def extract_patch(reply: str) -> str:
    """The unified diff inside an escalation reply, or "" when there is none.

    Fenced blocks that hold a diff are joined in order — a reply with one
    fence per file is one patch, and applying only its first block would
    push a change the model did not write. Without fences, the diff is
    everything from the first `diff --git` or `--- ` line.

    Hunks are counted anew only where nothing can be missing: every diff of the
    reply stands in a fence that is closed.
    """
    start = re.compile(r"^(diff --git |--- )", re.M)
    whole = _WHOLE_FENCE_RE.findall(reply)
    diffs = [block[m.start() :].rstrip("\n") for _, block, _ in whole if (m := start.search(block))]
    if diffs and not any(after.strip() for *_, after in whole):
        if not start.search(_WHOLE_FENCE_RE.sub("", reply)):
            return "".join(_count_hunks(diff) + "\n" for diff in diffs)
    parts = []
    for block in _FENCE_RE.findall(reply):
        m = start.search(block)
        if m:
            parts.append(block[m.start() :].rstrip("\n") + "\n")
    if parts:
        return "".join(parts)
    m = start.search(reply)
    return reply[m.start() :].rstrip("\n") + "\n" if m else ""


# What the escalation lane's gate may see of the worker's environment: how
# to find and run tools, the locale, and the git identity. An allowlist — a
# denylist over os.environ cannot know every variable that names a secret or
# points at a swarm service (FORGEJO_URL, OLLAMA_API_BASE, GIT_CONFIG_VALUE_n
# with an auth header, …).
_LANE_GATE_ENV = {
    "PATH", "HOME", "USER", "LOGNAME", "SHELL", "TERM", "TMPDIR", "TZ",
    "LANG", "LANGUAGE", "VIRTUAL_ENV",
    "GIT_AUTHOR_NAME", "GIT_AUTHOR_EMAIL", "GIT_COMMITTER_NAME", "GIT_COMMITTER_EMAIL",
    "GIT_TERMINAL_PROMPT",
    "GIT_NO_REPLACE_OBJECTS",  # Q16 (C08): build_env's, kept for the lane's git and gate
    "SWARM_CANON",  # lane D: 0 leaves the canon's stage out of this gate too
    # the gate's own settings, for the container that agent/sealed_gate.py starts (lane G, A-6)
    "QUALITY_FAST_CHECK", "QUALITY_CHECKS", "QUALITY_CHECK_TIMEOUT_S", "SWARM_CHECKS_PROFILE",
    "SWARM_DEPS_Q16",
}  # fmt: skip


def lane_gate_env(env: dict) -> dict:
    """The environment the escalation lane gives the patched workspace.

    The lane runs on the host, outside the sealed agent container, and the
    gate executes code the escalation model wrote. It gets the variables in
    _LANE_GATE_ENV and the locale (LC_*) — nothing that names a secret,
    nothing that points at the swarm's services.
    """
    return {k: v for k, v in env.items() if k in _LANE_GATE_ENV or k.startswith("LC_")}


def _lane_git() -> str:
    """The git the escalation lane runs: an absolute path from the system
    directories, never whatever comes first on PATH.

    The gate's code runs as the lane's user and can write to directories on
    the worker's PATH (its virtualenv is the first entry); a `git` planted
    there would otherwise be handed the token.
    """
    return shutil.which("git", path=os.defpath) or shutil.which("git") or "git"


async def _patched_clone(
    workdir: str, name: str, remote: str, branch: str, patch: str, git: list[str], env: dict,
    secret: str,
) -> tuple[str, str, str]:  # fmt: skip
    """A fresh clone on `branch` with the patch applied to its index.

    Returns (repo, base commit, tree of the patched index). The stored
    remote carries no token. The patch is written to a new file each time:
    nothing the gate could have touched is read back. The token is in the environment
    of the clone alone.
    """
    await _clone([*git, "clone", "--depth", "1"], remote, name, workdir,
                 git_auth(env, remote, secret, FORGEJO_BOT_USER))  # fmt: skip
    repo = os.path.join(workdir, name)
    await _run([*git, "remote", "set-url", "origin", _remote("")], repo, env, 60)
    await _run([*git, "checkout", "-b", branch], repo, env, 60)
    _, base = await _run([*git, "rev-parse", "HEAD"], repo, env, 60)
    fd, patch_file = tempfile.mkstemp(prefix=f"{name}-", suffix=".patch", dir=workdir)
    with os.fdopen(fd, "wb") as f:  # lane B: a file that is not UTF-8 keeps its bytes
        f.write(patch.encode(errors="surrogateescape"))
    code, out = await _run([*git, "apply", "--index", patch_file], repo, env, 60, check=False)
    if code:
        raise PoisonError(f"escalation patch does not apply; not pushing.\n{out[-1500:]}")
    _, tree = await _run([*git, "write-tree"], repo, env, 60)
    return repo, base.strip(), tree.strip()


async def _lane_restore(repo: str, base: str, paths: list[str], git: list[str], env: dict) -> str:
    """Q16 (C11): Q6 in the escalation lane — each protected path the patch
    touched goes back as it is at `base` in the clone's index and tree (one
    the patch added is removed); nothing is committed. -> the tree now."""
    for path in paths:
        code, _ = await _run([*git, "cat-file", "-e", f"{base}:{path}"], repo, env, 60,
                             check=False)  # fmt: skip
        if code == 0:
            await _run([*git, "checkout", base, "--", path], repo, env, 60)
        else:
            await _run([*git, "rm", "-q", "--cached", "--ignore-unmatch", "--", path], repo, env,
                       60)  # fmt: skip
            with contextlib.suppress(FileNotFoundError):
                os.remove(os.path.join(repo, path))
    _, tree = await _run([*git, "write-tree"], repo, env, 60)
    return tree.strip()


def lane_fail_to_pass(task) -> str:
    """Q16 (C11): the lane's fail-to-pass mode, by the worker's switch — off,
    enforce (a bug task) or record."""
    if not repro_enforce_on():
        return "off"
    return "enforce" if is_bug_task(task) else "record"


@dataclass
class AfterGate:
    """Q16 (C11): what prepare_after_gate set up for run_after_gate."""

    mode: str  # fail-to-pass: "enforce", "record" or "off"
    run: list[str]
    timeout: int
    pytest_run: bool
    p2p: bool = False
    files: list[str] = field(default_factory=list)
    trees: dict = field(default_factory=dict)  # "base" / "change" / "f2p" -> (worktree, env)
    digests: dict = field(default_factory=dict)  # the same names -> _tree_digest when made
    tests: list[str] = field(default_factory=list)  # P3: the change's test files, in `repo`
    also: list[str] = field(default_factory=list)  # lane D: whose files another check runs
    repo: tuple = ("", {})  # (the gated clone, its environment)
    uncounted: list[str] = field(default_factory=list)  # `tests` without a verdict


def _tree_digest(root: str) -> str:
    """Every path under `root` with its mode and content (a link: its target)."""
    import hashlib

    digest = hashlib.sha256()
    for path, dirs, files in os.walk(root):
        dirs.sort()
        for name in sorted(dirs + files):
            full = os.path.join(path, name)
            st = os.lstat(full)
            digest.update(f"{os.path.relpath(full, root)}\0{st.st_mode}\0".encode())
            if os.path.islink(full):
                digest.update(os.readlink(full).encode())
            elif os.path.isfile(full):
                with open(full, "rb") as f:
                    digest.update(hashlib.sha256(f.read()).digest())
    return digest.hexdigest()


async def prepare_after_gate(repo: str, env: dict, base: str, workdir: str,
                             pass_to_pass_on: bool, mode: str,
                             collect: bool = False) -> AfterGate:  # fmt: skip
    """Q16 (C11): every git call of the checks after the gate — which files
    changed, the new test files, a scratch worktree of the base and one of
    the change as gated (its index, as a commit) for pass-to-pass, and one
    of the base with the new test files for fail-to-pass. Made before any of
    the change's code runs — in the host lane before its gate (whose code may
    configure the clone's git), in the sealed container before check_workspace
    (Q16 C07: a file that deletes itself while the gate runs still counts)."""
    run, timeout = await _suite(repo, env, base)
    plan = AfterGate(mode, run, timeout, _is_pytest(run))
    plan.p2p = (pass_to_pass_on and plan.pytest_run
                and can_change_collection(await touched_paths(repo, env, base)))  # fmt: skip
    if collect:  # P3
        plan.tests, plan.repo = await changed_test_files(repo, env, base), (repo, env)
        plan.also = await stack_gate.tests_also(_run, repo, env, base)  # lane D
    files = await new_test_files(repo, env, base) if mode != "off" else []
    if not plan.pytest_run or any(f.endswith(".py") for f in files):
        plan.files = files  # a data file under tests/ alone is no test (C10)
    commits = {"base": base, "f2p": base}
    if plan.p2p:
        _, tree = await _run(["git", "write-tree"], repo, env, 60)
        _, commit = await _run(["git", "commit-tree", tree.strip(), "-p", base, "-m", "gated"],
                               repo, _bot_env(env), 60)  # fmt: skip
        commits["change"] = commit.strip()
    for name, wanted in (("base", plan.p2p), ("change", plan.p2p), ("f2p", bool(plan.files))):
        if wanted:
            scratch = tempfile.mkdtemp(prefix=f"{name}-", dir=workdir)
            await _run(["git", "worktree", "add", "--detach", scratch, commits[name]], repo, env,
                       120)  # fmt: skip
            plan.trees[name] = scratch, (await prepare_dependencies(scratch, env, base, deps_root())
                                         if deps_root() else env)  # fmt: skip
    for path in plan.files:
        target = os.path.join(plan.trees["f2p"][0], path)
        os.makedirs(os.path.dirname(target), exist_ok=True)
        shutil.copyfile(os.path.join(repo, path), target)
    plan.digests = {name: _tree_digest(tree) for name, (tree, _) in plan.trees.items()}
    return plan


SCRATCH_CHANGED = (
    "A scratch copy the checks after the gate run in changed while the gate ran ({names}); "
    "the change's code may not touch anything outside the repository."
)


async def run_after_gate(plan: AfterGate, workdir: str) -> tuple[str | None, bool | None]:
    """Q16 (C11): the worker's checks after a green gate, for the escalation
    lane's single gate: pass-to-pass (C07), the change's test files hold tests
    (P3, in the clone), then fail-to-pass (Q7), the first and the last in
    the scratch worktrees prepare_after_gate made — red when one of them
    changed since. No git runs here; they are removed as directories.
    -> (why the change is red, or None; new_tests_fail_on_base)."""
    try:
        changed = [n for n, (tree, _) in plan.trees.items()
                   if _tree_digest(tree) != plan.digests.get(n)]  # fmt: skip
        if changed:
            return SCRATCH_CHANGED.format(names=", ".join(changed)), None
        if plan.p2p:
            scratch, scratch_env = plan.trees["base"]
            before = await junit_outcomes(scratch, scratch_env, plan.run, plan.timeout,
                                          workdir) or {}  # fmt: skip
            change, change_env = plan.trees["change"]
            after = await junit_outcomes(change, change_env, plan.run, plan.timeout, workdir)
            reason = _not_passing([n for n, o in before.items() if o == "passed"], after)
            if reason:
                return reason, None
        if plan.tests:  # P3
            reason, plan.uncounted = await stack_gate.tests_collected(  # lane D
                tests_collected, plan.tests, plan.run, *plan.repo, plan.also)  # fmt: skip
            if reason:
                return reason, None
        if plan.mode == "off":
            return None, None
        if not plan.files:
            return (NO_NEW_TEST if plan.mode == "enforce" else None), None
        scratch, scratch_env = plan.trees["f2p"]
        runnable = [f for f in plan.files if f.endswith(".py")] if plan.pytest_run else plan.files
        try:
            async with services.beside(scratch_env) as scratch_env:  # lane D
                code, out = await _run([*plan.run, *runnable], scratch, scratch_env,
                                       QUALITY_CHECK_TIMEOUT_S, check=False)  # fmt: skip
        except FileNotFoundError as err:
            code, out = None, _not_run(plan.run[0], err)
        failed = _fails(code, plan.pytest_run)
        if plan.mode == "enforce" and not failed:
            out = f"$ {' '.join(plan.run + runnable)}\n{out}"
            return _not_reproduced(plan.files, out, code if plan.pytest_run else None), failed
        return None, failed
    finally:
        for scratch, _ in plan.trees.values():
            shutil.rmtree(scratch, ignore_errors=True)


def lane_rules(title: str) -> str:
    """Q16 (C11): what the escalation prompt adds, by the worker's switches:
    Q6's rule, and Q7's for a bug task."""
    task = type("Task", (), {"title": title})()
    rules = []
    if protect_tests_on():
        rules.append(PROTECT_RULE_TESTS_CHANGE if tests_change_allowed(task) else PROTECT_RULE)
    if repro_enforce_on() and is_bug_task(task):
        rules.append(
            "This is a bug fix: the patch adds a new test file that fails on the code as it "
            "is and passes with the fix. The gate runs the new tests against the unchanged code."
        )
    if blocked_exit_on():  # Q16 (C11): Q7's blocked exit, as in the worker's message
        rules.append(BLOCKED_RULE)
    return "\n\n".join(rules)


async def run_escalated_patch(
    task, secret: str, patch: str, *, label: str = "escalated", source: str = "", before_push=None
) -> RunResult:
    """Escalation lane (review R11; v4.2 T7.7): one patch, the same gate.

    Applies `patch` to a fresh clone of the base branch, runs the two-stage
    gate once — no repair loop, an escalation is a single better attempt —
    and pushes the feature/* branch only on green. Anything else is a
    PoisonError with the reason, and nothing is pushed.

    Review R15: with ESCALATION_GATE=container (the default) the gate runs
    sealed in a container from the agent image (agent/sealed_gate.py): no
    network, read-only root, no capabilities, the gate clone the only
    writable mount, removed when it exits — after the gate clone was made and
    before the push clone: the token and the gate's processes never coexist.
    No runtime or no image -> PoisonError, nothing run.

    With ESCALATION_GATE=host the gate runs model-written code on this host,
    each check in its own process group killed when it returns. What the
    lane does about that in both modes:
    - no subprocess of the lane gets the worker's environment: the gate and
      every git call run with lane_gate_env(), git with user and system
      config and hooks switched off;
    - git is an absolute system path (_lane_git), not a PATH lookup;
    - the token is only ever in the environment of that git's clone and push;
    - two clones: code the gate ran can write a hook or `.git/config` in its
      clone, so the commit and the push happen in a second, untouched one,
      and only when its base commit and patched tree are the ones that were
      gated. The patch is held in memory, not re-read from disk.

    Lane B: the engine lanes (agent/hosted/flow.py) send their change through here too.
    `label` is the word for it in the commit and in the messages. `source`, a repository
    of the lane's own on this machine, is cloned instead of the remote, so that gate and
    push start from the commit the change was made on, however far the base has moved.
    `before_push(repo, base, result)` is awaited after a green gate with a third clone that
    holds what will be pushed and with what the gate measured; it stops the push by raising.
    """
    branch = task.branch or f"feature/{task.task_id}"
    if not branch.startswith("feature/"):
        raise PoisonError(f"refusing to push non-feature branch {branch!r}")
    if not patch.strip():
        raise PoisonError("escalation returned no patch; nothing to apply")
    os.makedirs(SANDBOX_WORKDIR, exist_ok=True)
    workdir = tempfile.mkdtemp(prefix=f"task-{task.task_id[:8]}-esc-", dir=SANDBOX_WORKDIR)
    git, git_env, gate_env = lane_git_setup()
    pushed_to = _remote(secret)
    remote = source or pushed_to
    result = RunResult(branch=branch, first_pass_green=False)
    try:
        sealed = sealed_gate.mode() == "container"
        if sealed:
            why = await sealed_gate.ready(_run)
            if why:
                raise sealed_gate.GateUnavailable(why)
        repo, base, tree = await _patched_clone(
            workdir, "gate", remote, branch, patch, git, git_env, secret
        )
        if blocked_exit_on():  # Q16 (C11): Q7's blocked exit — no gate, no push
            with lane_git_calls(git):
                reason = await blocked_reason(repo, git_env, base)
            if reason is not None:
                result.blocked = True
                raise BlockedError(f"blocked: {reason}")
        guard, restored = None, []
        if protect_tests_on():  # Q16 (C11): Q6 as in the worker, before the gate runs
            with lane_git_calls(git):
                guard = await protection(repo, git_env, base, tests_change_allowed(task))
                restored = [p for p in await touched_paths(repo, git_env, base)
                            if p in guard[0] or checks_profile.matches(p, guard[1])]  # fmt: skip
            if restored:
                tree = await _lane_restore(repo, base, restored, git, git_env)
                result.protected_restored = len(restored)
                result.extra["restored"] = restored  # lane B: named in its pull request
        after = (guard is not None and bool(guard[0]), lane_fail_to_pass(task),
                 tests_must_collect_on())  # fmt: skip
        _, base_tree = await _run([*git, "rev-parse", f"{base}^{{tree}}"], repo, git_env, 60)
        if tree == base_tree.strip() and not allow_empty_change():  # Q3
            said = f"{restored_note(restored)}\n\n" if restored else ""
            raise RedPatch(f"{NO_CHANGE}: the {label} patch changes nothing; not pushing.",
                           said + NO_CHANGE_OUTPUT, result)  # fmt: skip
        if change_measured():  # Q16 (C48)
            _, numstat = await _run([*git, "diff", "--cached", "--numstat", base], repo, git_env,
                                    60, check=False)  # fmt: skip
            rows = [r.split("\t", 2) for r in numstat.splitlines() if r.count("\t") >= 2]
            result.changed_files = len(rows)
            result.changed_lines = sum(int(n) for r in rows for n in r[:2] if n.isdigit())

        timings: dict = {}
        plan, uncounted = None, []
        held_to = acceptance.wanted(task)  # lane B: B3
        if not sealed and after != (False, "off", False):  # Q16 (C11): git before the gate's code
            with lane_git_calls(git):
                plan = await prepare_after_gate(repo, git_env, base, workdir, *after)
        with lane_git_calls(git):  # lane B: B3
            held = await acceptance.prepare(repo, git_env, base, None if sealed else held_to,
                                            guard[0] if guard else ())  # fmt: skip
        if sealed:  # R15: model-written code runs only inside the container
            green, check_out, timings = await sealed_gate.run_gate(
                _run, repo, base, task.verify_cmd, gate_env, after=after, accept=held_to
            )
            acceptance.section(result, timings.pop("acceptance", []))  # lane B: B3
            result.new_tests_fail_on_base = timings.pop("new_tests_fail_on_base", None)
            uncounted = timings.pop("uncounted_tests", [])
        else:
            with own_process_groups():
                green, check_out = await check_workspace(
                    repo, gate_env, task.verify_cmd, timings, base, git_env=git_env
                )
            if green and plan is not None:  # Q16 (C11): no git from here on
                with own_process_groups():
                    reason, result.new_tests_fail_on_base = await run_after_gate(plan, workdir)
                uncounted = plan.uncounted
                if reason:
                    green, check_out = False, reason
            if green and held:  # lane B: B3
                with own_process_groups():
                    why = await acceptance.after_gate(held, repo, gate_env, workdir, result)
                green, check_out = (False, why) if why else (green, check_out)
        if uncounted:  # P3: the pull request says so, as in the worker
            result.extra.setdefault("pr_sections", {})[UNCOUNTED] = uncounted
        if restored:  # Q6: the gate output says so, as in the worker
            check_out = f"{restored_note(restored)}\n\n{check_out}"
        result.gate_stage1_ms = timings["stage1_ms"]
        result.gate_stage2_ms = timings["stage2_ms"]
        result.gate_types_ms = timings.get("types_ms")
        result.check_output = check_out[-4000:]
        if not green:
            raise RedPatch(
                f"{label} patch is red; not pushing. Last check output:\n{check_out[-1500:]}",
                check_out, result,
            )  # fmt: skip

        # From here on, never the gate's clone (see the docstring).
        if before_push is not None:  # lane B: the reviewers, in a clone of their own
            seen, its_base, its_tree = await _patched_clone(
                workdir, "review", remote, branch, patch, git, git_env, secret
            )
            if restored:
                its_tree = await _lane_restore(seen, its_base, restored, git, git_env)
            if (its_base, its_tree) == (base, tree):  # else the check below says so
                await before_push(seen, base, result)
        push_repo, push_base, push_tree = await _patched_clone(
            workdir, "push", remote, branch, patch, git, git_env, secret
        )
        if restored:  # Q16 (C11): the same restore, with the lane's git only
            push_tree = await _lane_restore(push_repo, push_base, restored, git, git_env)
        if (push_base, push_tree) != (base, tree):
            raise PoisonError(
                "what would be pushed is not what the gate saw (the base branch moved, or "
                "the patched tree differs); not pushing"
            )
        title = (task.title or f"task {task.task_id}").splitlines()[0][:72]
        await _run([*git, "commit", "-m", f"{label}: {title}"], push_repo, git_env, 60)
        # Q4: a redelivered escalation replaces its own branch (see the worker's push)
        force = ["--force"] if push_force_on() else []
        await _run([*git, "push", *force, pushed_to, f"HEAD:refs/heads/{branch}"], push_repo,
                   git_auth(git_env, pushed_to, secret, FORGEJO_BOT_USER), 300)  # fmt: skip
        return result
    except sealed_gate.GateUnavailable as err:
        raise PoisonError(
            f"the sealed escalation gate is unavailable: {err}; model-written code not run"
        ) from err
    except services.ServicesUnavailable as err:
        if source:  # an engine lane gives the task back: nothing was judged (agent/hosted/flow.py)
            raise
        raise PoisonError(str(err).replace(secret, "***") if secret else str(err)) from err
    except (RuntimeError, FileNotFoundError, TimeoutError) as err:
        # the lane makes one attempt: a timeout is a failure with a reason too
        raise PoisonError(str(err).replace(secret, "***") if secret else str(err)) from err
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


def lane_git_setup() -> tuple[list[str], dict, dict]:
    """(git, its environment, the gate's) of a host-run lane: see run_escalated_patch."""
    gate_env = lane_gate_env(build_env())
    git_env = {**gate_env, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
    git = [
        _lane_git(),
        "-c",
        f"core.hooksPath={os.devnull}",
        "-c",
        f"user.name={FORGEJO_BOT_USER}",
        "-c",
        f"user.email={FORGEJO_BOT_USER}@swarm",
    ]
    return git, git_env, gate_env
