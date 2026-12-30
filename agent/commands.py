"""Which program a command runs, without what only starts it: `uv run --no-sync python -m
pytest -q` is `pytest -q`, `npx tsc --noEmit` is `tsc --noEmit`, `npm run lint` and `make
lint` are `lint` (lane B, row B3)."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Starter:
    names: str
    words: str = ""  # its own words before the program: `uv run`, `uv tool run`
    needed: bool = False  # without those words it is the program itself: `uv sync`
    takes: tuple[str, ...] = ()  # its options that have a value
    own: str = ""  # an option with which it is the program itself: `python -c`, `node --test`
    check: bool = False  # it is a check as well: `coverage run -m pytest` is `coverage` too


_UV = ("--group", "--only-group", "--no-group", "--extra", "--no-extra", "--with", "-w",
       "--with-editable", "--with-requirements", "--from", "--python", "-p", "--package",
       "--directory", "--project", "-C", "-P", "--env-file", "--config-file", "--cache-dir",
       "--index", "--default-index", "--index-url", "-i", "--extra-index-url", "--find-links",
       "-f", "--constraints", "-c", "--overrides", "--exclude-newer", "--color")  # fmt: skip

_STARTERS = (
    Starter("uv|poetry|pdm|hatch|pipenv|rye", "run|tool run", True, _UV),
    Starter("uvx", takes=_UV),
    Starter("pipx", "run", True, (
        "--spec", "--python", "--with", "--index-url", "-i", "--pip-args", "--python-args",
        "--fetch-python", "--backend", "--cooldown")),
    Starter("npm|pnpm|yarn|bun", r"(?:workspace \S+ )?(?:run|run-script|exec|dlx|x)|workspace \S+",
            takes=("--prefix", "-w", "--workspace", "-C", "--dir", "--filter", "-F", "--cwd")),
    Starter("npx|bunx", takes=("-p", "--package", "-w", "--workspace", "--prefix")),
    Starter("corepack"),
    # `make -j 4 lint`: the option also goes without its number
    Starter("make|just", r"\d+", takes=(
        "-C", "-f", "-d", "--directory", "--file", "--justfile")),
    Starter("cargo", takes=("--color", "--config", "-Z", "-C"), check=True),
    Starter("env", takes=("-C", "--chdir", "-u", "--unset")),
    Starter("nice", takes=("-n", "--adjustment")),
    Starter("time|exec"),
    Starter("timeout", r"\d+(?:\.\d+)?[smhd]?", True, ("-k", "--kill-after", "-s", "--signal")),
    Starter("coverage", "run", True, (
        "--rcfile", "--source", "--data-file", "--include", "--omit", "--concurrency", "--context",
        "--debug", "--save-signal"), check=True),
    # these run a file, or a module after -m
    Starter(r"python[\d.]*", takes=("-X", "-W"), own=r"-[A-Za-z]*c"),
    Starter("node", takes=("-r", "--require", "--import"),
            own="--test|-c|--check|-e|--eval|-pe?|--print"),
    Starter("bash|sh", takes=("-o",), own="-[a-z]*c"),
)  # fmt: skip
_ASSIGNED = re.compile(r"^[A-Za-z_]\w*=(?!=)")
_VERSION = re.compile(r"(?<=.)(?:@|\[|[=<>~!]).*")  # ruff@latest, black==26.1, mypy[faster-cache]


def program(word: str) -> str:
    """`pytest` of /opt/venv/bin/pytest, `vitest` of node_modules/vitest/vitest.mjs."""
    return re.sub(r"\.(?:[cm]?js|py|sh|exe|cmd)$", "", _VERSION.sub("", os.path.basename(word)))


def _options(rest: list[str], takes: tuple[str, ...]) -> list[str]:
    while rest and (rest[0].startswith("-") or _ASSIGNED.match(rest[0])) and rest[0] != "-m":
        rest = rest[2:] if rest[0] in takes else rest[1:]
    return rest


def _starts(run: list[str]) -> tuple[Starter, list[str]] | None:
    """What the first word of `run` is and what it starts; None when it is the program
    itself."""
    name = program(run[0]).lower()
    starter = next((s for s in _STARTERS if re.fullmatch(s.names, name)), None)
    if starter is None:
        return None
    rest = _options(run[1:], starter.takes)
    before = run[1 : len(run) - len(rest)]
    if starter.own and any(re.fullmatch(starter.own, word) for word in before):
        return None
    said = re.match(rf"(?:{starter.words})(?= |$)", " ".join(rest[:3])) if starter.words else None
    if said:
        rest = _options(rest[said[0].count(" ") + 1 :], starter.takes)
    elif starter.needed and rest:
        return None
    return starter, rest[1:] if rest[:1] == ["-m"] else rest


def readings(run: list[str]) -> list[list[str]]:
    """What a check with this command is called, the outermost program first: its name and
    its arguments. One, unless a program that is a check itself starts another: `coverage
    run -m pytest` is `coverage` and `pytest`. [] when there are only words that start one."""
    found = []
    while run:
        started = _starts(run)
        if started is None or started[0].check:
            found.append([program(run[0]), *run[1:]])
        run = started[1] if started else []
    return found


def unwrapped(run: list[str]) -> list[str]:
    """The program that does the work, and its arguments: the innermost."""
    while run:
        started = _starts(run)
        if started is None:
            return [program(run[0]), *run[1:]]
        run = started[1]
    return []
