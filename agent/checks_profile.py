"""A repository's checks profile — `.swarm/checks.toml` (code-quality round Q5).

Read from the task's BASE commit (`git show <base>:.swarm/checks.toml`),
never from the working tree: a change cannot rewrite the checks that judge
it. Every command is an argv list — no shell. The format, in full, is in
conventions/checks-profile.md:

    [[fast]]                  # on changed files of any language, matched by `files`
    run = ["ruff", "check", "--force-exclude"]
    files = ["**/*.py"]

    [[types]]                 # type checks
    run = ["mypy", "--ignore-missing-imports", "app"]

    [[full]]                  # tests and whole-tree checks
    run = ["pytest", "-q"]
    ok = [0, 5]               # exit codes that count as green (default [0])

    [tests]
    paths = ["tests/**", "**/test_*.py"]   # globs that identify test files
    run = ["pytest", "-q"]                 # runs a list of test files (appended)

    [protected]
    paths = [".forgejo/**"]

    [timeouts]                # seconds per command, by stage (default QUALITY_CHECK_TIMEOUT_S)
    fast = 120
    types = 600
    full = 1800

    [toolchain]               # what a target image needs (Q8)
    node = "22"
    python = "3.12"
    uv_groups = ["agent"]     # optional, for uv.lock: groups and extras beside its defaults
    uv_extras = ["postgres"]
    apt = ["make", "jq"]      # optional: Debian packages the checks need
    opa = "1"                 # optional: more tools, [[toolchain.tools]] and containerfile
                              #   (agent/toolchain.py)

    [canon]                   # optional: what of conventions/canon.toml does not hold here
    allow = ["Express"]       #   (agent/canon.py)

    [services]                # optional: what runs beside the tests, new for each run
    postgres = {}             #   (agent/services.py, deploy/services/services.toml)
"""

from __future__ import annotations

import os
import re
import tomllib
from dataclasses import dataclass, field

from agent import canon, services
from agent import toolchain as tools

PATH = ".swarm/checks.toml"
STAGES = ("fast", "types", "full")
TOOLCHAIN_LISTS = ("uv_groups", "uv_extras", "apt")
_KEYS = {"fast", "types", "full", "tests", "protected", "timeouts", "toolchain",
         "canon", "services"}  # fmt: skip


class ProfileError(Exception):
    """The profile at the base commit is not valid; the gate is red (fail closed)."""


@dataclass
class Check:
    run: list[str]
    files: list[str] = field(default_factory=list)  # fast only: which changed files
    ok: tuple[int, ...] = (0,)


@dataclass
class Profile:
    fast: list[Check] = field(default_factory=list)
    types: list[Check] = field(default_factory=list)
    full: list[Check] = field(default_factory=list)
    tests_paths: list[str] = field(default_factory=list)
    tests_also: list[str] = field(default_factory=list)  # tests that `run` cannot run
    tests_run: list[str] = field(default_factory=list)
    protected_paths: list[str] = field(default_factory=list)
    timeouts: dict[str, int] = field(default_factory=dict)
    toolchain: dict[str, str | list] = field(default_factory=dict)
    canon: dict = field(default_factory=dict)  # agent/canon.py
    services: dict[str, dict[str, str]] = field(default_factory=dict)  # agent/services.py


def _argv(value, where: str) -> list[str]:
    if not isinstance(value, list) or not value or not all(isinstance(v, str) for v in value):
        raise ProfileError(f"{where}: `run` must be a non-empty list of strings (an argv)")
    return list(value)


def _strings(value, where: str) -> list[str]:
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise ProfileError(f"{where} must be a list of strings")
    return list(value)


def parse(text: str) -> Profile:
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as err:
        raise ProfileError(f"not valid TOML: {err}") from err
    unknown = set(data) - _KEYS
    if unknown:
        raise ProfileError(f"unknown section(s): {', '.join(sorted(unknown))}")
    profile = Profile()
    for stage in STAGES:
        entries = data.get(stage, [])
        if not isinstance(entries, list):
            raise ProfileError(f"[{stage}] must be an array of tables ([[{stage}]])")
        for i, entry in enumerate(entries):
            where = f"[[{stage}]] #{i + 1}"
            if not isinstance(entry, dict):
                raise ProfileError(f"{where} must be a table")
            extra = set(entry) - {"run", "files", "ok"}
            if extra:
                raise ProfileError(f"{where}: unknown key(s) {', '.join(sorted(extra))}")
            files = _strings(entry.get("files", []), f"{where} files")
            if stage == "fast" and not files:
                raise ProfileError(f"{where}: a fast check names the `files` it applies to")
            ok = entry.get("ok", [0])
            if not isinstance(ok, list) or not all(isinstance(c, int) for c in ok) or not ok:
                raise ProfileError(f"{where}: `ok` must be a list of exit codes")
            getattr(profile, stage).append(
                Check(run=_argv(entry.get("run"), where), files=files, ok=tuple(ok))
            )
    tests = data.get("tests", {})
    profile.tests_paths = _strings(tests.get("paths", []), "[tests] paths")
    profile.tests_also = _strings(tests.get("also", []), "[tests] also")  # lane D
    if "run" in tests:
        profile.tests_run = _argv(tests["run"], "[tests]")
    profile.protected_paths = _strings(data.get("protected", {}).get("paths", []),
                                       "[protected] paths")  # fmt: skip
    for stage, seconds in data.get("timeouts", {}).items():
        if stage not in STAGES or not isinstance(seconds, int) or seconds <= 0:
            raise ProfileError(f"[timeouts] {stage}: a stage name and a positive number of seconds")
        profile.timeouts[stage] = seconds
    toolchain = data.get("toolchain", {})
    lists = (*TOOLCHAIN_LISTS, "tools", "python_skip", "node_writes", "ignore")
    if not all(isinstance(v, str) for k, v in toolchain.items() if k not in lists):
        raise ProfileError("[toolchain] values are version strings")
    for name in TOOLCHAIN_LISTS:
        _strings(toolchain.get(name, []), f"[toolchain] {name}")
    try:
        profile.protected_paths += tools.parse(toolchain)  # lane D: agent/toolchain.py
        profile.canon = canon.parse(data.get("canon", {}))
        profile.services = services.parse(data.get("services", {}))
    except (tools.ToolchainError, canon.CanonError, services.ServicesError) as err:
        raise ProfileError(f"{err}") from err
    profile.toolchain = dict(toolchain)
    return profile


_GLOB_CACHE: dict[str, re.Pattern] = {}


def _compile(pattern: str) -> re.Pattern:
    """`**` any number of directories, `*` within one name, `?` one character."""
    if pattern not in _GLOB_CACHE:
        out, i = "", 0
        while i < len(pattern):
            if pattern.startswith("**/", i):
                out, i = out + "(?:.*/)?", i + 3
            elif pattern.startswith("**", i):
                out, i = out + ".*", i + 2
            elif pattern[i] == "*":
                out, i = out + "[^/]*", i + 1
            elif pattern[i] == "?":
                out, i = out + "[^/]", i + 1
            else:
                out, i = out + re.escape(pattern[i]), i + 1
        _GLOB_CACHE[pattern] = re.compile(out + r"\Z")
    return _GLOB_CACHE[pattern]


def matches(path: str, patterns: list[str]) -> bool:
    return any(_compile(p).match(path) for p in patterns)


def enabled() -> bool:
    """SWARM_CHECKS_PROFILE=0 restores the gate before Q5 (Q16 C12): no profile
    is read, so every repository is judged as one without `.swarm/checks.toml`."""
    return os.environ.get("SWARM_CHECKS_PROFILE", "1") != "0"


async def load(run, repo: str, env: dict, base: str) -> Profile | None:
    """The profile at `base`, or None when the base commit has none (or
    SWARM_CHECKS_PROFILE=0). `run` is agent.sandbox._run (no import cycle).
    Invalid -> ProfileError."""
    if not enabled():
        return None
    code, out = await run(["git", "show", f"{base}:{PATH}"], repo, env, 60, check=False)
    if code != 0:
        exists, _ = await run(["git", "cat-file", "-e", f"{base}:{PATH}"], repo, env, 60,
                              check=False)  # fmt: skip
        if exists != 0:
            return None
        raise ProfileError(f"cannot read {PATH} at {base[:12]}: {out.strip()[-300:]}")
    return parse(out)
