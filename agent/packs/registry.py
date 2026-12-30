"""The registries of a repository: which invariants and decisions exist, and their text.

A pack names what binds a prompt by ID alone (INV-027, ADR-0041). The ID is looked up in
the repository the pack is for — ADR files, invariant files, then its documents — and the
text found there travels with the task. A mention is no definition: an ID is defined by a
heading, a list item, a table row or a YAML entry that begins with it, and an ADR also by
its file's name (0041-one-ledger.md). `.swarm/packs.toml` may name other places:
`registries = ["architecture/rules/**"]`.
"""

from __future__ import annotations

import base64
import os
import re
import subprocess  # nosec B404 - git, with an argv
import tarfile
import tempfile
import tomllib
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from functools import cached_property
from typing import IO

from agent import checks_profile

from .markdown import HEADING, fenced
from .model import ID, id_key

SETTINGS = ".swarm/packs.toml"
FIRST = (
    "**/adr/**", "**/adrs/**", "**/decisions/**", "**/architecture-decisions/**",
    "**/invariants/**", "**/*invariant*", "**/*Invariant*", "**/*INVARIANT*",
    "**/*adr*.md", "**/*ADR*.md", "**/*decision*.md", "**/*DECISION*.md",
)  # fmt: skip
THEN = ("*.md", "docs/**", "doc/**", "conventions/**", "architecture/**")
TEXT = (".md", ".mdx", ".markdown", ".txt", ".adoc", ".rst", ".yaml", ".yml", ".toml", ".json")
MAX_FILE = 1_000_000
MAX_TEXT = 4000  # of one rule, with the task
_ADR_FILE = re.compile(
    r"(?:^|/)(?:adr[-_ ]?)?0*(\d{1,5})[-_ ][^/]*\.(?:md|mdx|markdown|adoc|rst|txt)$", re.I
)
_LEAD = r"^\s*(?:[-*+]\s+|\d+[.)]\s+)?(?:\[[ xX]\]\s+)?[\"'`*_\[]{0,3}"
_DEFINED = re.compile(_LEAD + rf"({ID.pattern})[\"'`*_\]]{{0,3}}\s*(?:[:—–.·|-]|\*\*|$)")
_ROW = re.compile(rf"^\s*\|\s*[`*_\[]{{0,3}}({ID.pattern})[^|]*\|.*\S")
_ENTRY = re.compile(
    rf"^\s*(?:-\s+)?[\"']?id[\"']?\s*[:=]\s*[\"']?({ID.pattern})[\"']?\s*,?\s*$", re.I
)
_MIGRATION = re.compile(r"(?:^|/)migrations?/(?:.*/)?(\d{3,14})[-_][^/]+$")


@dataclass(frozen=True)
class Rule:
    """What an ID stands for in the repository."""

    id: str
    text: str
    path: str
    line: int

    def title(self) -> str:
        first = next((x for x in self.text.splitlines() if x.strip()), "")
        first = re.sub(rf"^[\s#*|`_\[\]-]*(?:{ID.pattern}|(?:ADR[ -]?)?\d+(?=[.:)]))?"
                       r"[\s:—–.·|*`)\]-]*", "", first)  # fmt: skip
        return first.strip(" |*`").split(" | ")[0]


class Repository:
    """The files of one commit: their paths, and the text of those that are read."""

    def __init__(self, name: str, paths: Iterable[str], read: Callable[[str], str]) -> None:
        self.name = name
        self.paths = sorted(paths)
        self._read = read

    def read(self, path: str) -> str:
        return self._read(path)

    def has(self, path: str) -> bool:
        return path in self._known

    @cached_property
    def _known(self) -> set[str]:
        return set(self.paths)

    # --- where it comes from ---------------------------------------------------------

    @classmethod
    def at(cls, checkout: str, ref: str = "HEAD", name: str = "") -> Repository:
        """One commit of a local clone."""

        def git(*args: str) -> bytes:
            return subprocess.run(  # nosec B603 B607
                ["git", "-c", "safe.directory=*", "-C", checkout, *args],
                check=True, capture_output=True, timeout=120).stdout  # fmt: skip

        listed = git("ls-tree", "-r", "-z", "--name-only", ref).decode(errors="replace")
        return cls(name or os.path.basename(os.path.abspath(checkout)),
                   [p for p in listed.split("\0") if p],
                   lambda path: git("show", f"{ref}:{path}").decode(errors="replace"))  # fmt: skip

    @classmethod
    def cloned(cls, address: str, branch: str, name: str, token: str = "") -> Repository:
        """The tip of a branch. The token goes to git in its environment, not on a
        command line."""
        env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
        if token:
            basic = base64.b64encode(f"swarm-bot:{token}".encode()).decode()
            env |= {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "http.extraHeader",
                    "GIT_CONFIG_VALUE_0": f"Authorization: Basic {basic}"}  # fmt: skip
        with tempfile.TemporaryDirectory(prefix="pack-repo-") as tmp:
            done = subprocess.run(  # nosec B603 B607
                ["git", "clone", "-q", "--depth", "1", "--branch", branch, address, tmp],
                capture_output=True, timeout=300, env=env)  # fmt: skip
            if done.returncode:
                said = done.stderr.decode(errors="replace").strip()
                raise OSError(f"cannot clone {name} ({branch}): {said[-300:]}")
            whole = cls.at(tmp, name=name)
            texts = {p: whole.read(p) for p in whole.paths if whole.wanted(p)}
        return cls(name, whole.paths, lambda path: texts.get(path, ""))

    @classmethod
    def active(cls) -> Repository:
        """`integration` of the repository the swarm works on, from the local Forgejo."""
        from agent.openbao import lease_secret

        url = os.environ.get("FORGEJO_URL", "http://localhost:3000").rstrip("/")
        name = "/".join((os.environ.get("FORGEJO_OWNER", "swarm"),
                         os.environ.get("FORGEJO_REPO", "sandbox-repo")))  # fmt: skip
        return cls.cloned(f"{url}/{name}.git", os.environ.get("FORGEJO_BASE_BRANCH", "integration"),
                          name, lease_secret("forgejo"))  # fmt: skip

    @classmethod
    def archived(cls, members: Iterable[tuple[str, bytes]], name: str) -> Repository:
        """What `git archive` wrote, as (path, content)."""
        texts = {path: data.decode(errors="replace") for path, data in members}
        return cls(name, texts, texts.__getitem__)

    # --- its registries ----------------------------------------------------------------

    def wanted(self, path: str) -> bool:
        """Files this module ever reads."""
        return path == SETTINGS or path == checks_profile.PATH or self._place(path) < 2

    @cached_property
    def places(self) -> tuple[str, ...]:
        """The registries `.swarm/packs.toml` names, before the usual ones."""
        if not self.has(SETTINGS):
            return FIRST
        try:
            named = tomllib.loads(self.read(SETTINGS)).get("registries", [])
        except tomllib.TOMLDecodeError as err:
            raise ValueError(f"{SETTINGS} is not valid TOML: {err}") from err
        return (*[str(n) for n in named], *FIRST)

    def _place(self, path: str) -> int:
        """0: a registry, 1: a document, 2: neither."""
        if not path.lower().endswith(TEXT) or path.startswith((".git/", "node_modules/")):
            return 2
        if checks_profile.matches(path, list(self.places)):
            return 0
        return 1 if checks_profile.matches(path, list(THEN)) else 2

    @cached_property
    def rules(self) -> dict[str, Rule]:
        """Every defined ID (id_key) -> its rule: registries first, then documents."""
        found: dict[str, Rule] = {}
        ranked = sorted((self._place(p), p) for p in self.paths)
        for place, path in ranked:
            if place > 1:
                break
            text = self.read(path)
            if len(text) > MAX_FILE:
                continue
            for rule in _defined_in(path, text):
                found.setdefault(id_key(rule.id), rule)
            m = _ADR_FILE.search(path)
            if m and re.search(
                r"(?:^|/)(?:adrs?|decisions|architecture-decisions)/|adr[-_ ]?\d", path, re.I
            ):
                name = f"ADR-{int(m[1])}"
                found.setdefault(name, Rule(f"ADR-{m[1]}", _bounded(text), path, 1))
        return found

    def rule(self, name: str) -> Rule | None:
        return self.rules.get(id_key(name))

    @cached_property
    def migrations(self) -> dict[int, str]:
        """Number -> path of the migrations in the tree."""
        return {int(m[1]): p for p in self.paths if (m := _MIGRATION.search(p))}


def _defined_in(path: str, text: str) -> list[Rule]:
    lines = text.splitlines()
    skip = fenced(lines) if path.lower().endswith((".md", ".mdx", ".markdown")) else set()
    rules = []
    for i, line in enumerate(lines):
        if i in skip:
            continue
        if heading := HEADING.match(line):
            m = _DEFINED.match(heading[2]) or re.match(rf"^\W*({ID.pattern})\b", heading[2])
            if m:
                rules.append(
                    Rule(m[1], _bounded(_under(lines, i, len(heading[1]), skip)), path, i + 1)
                )
        elif m := _ROW.match(line):
            rules.append(Rule(m[1], _bounded(line.strip()), path, i + 1))
        elif m := _ENTRY.match(line):
            rules.append(Rule(m[1], _bounded(_entry(lines, i)), path, i + 1))
        elif m := _DEFINED.match(line):
            rules.append(Rule(m[1], _bounded(_item(lines, i)), path, i + 1))
    return rules


def _under(lines: list[str], at: int, level: int, skip: set[int]) -> str:
    """A heading and its text, to the next heading of its level or above."""
    for end in range(at + 1, len(lines)):
        m = None if end in skip else HEADING.match(lines[end])
        if m and len(m[1]) <= level:
            return "\n".join(lines[at:end])
    return "\n".join(lines[at:])


def _item(lines: list[str], at: int) -> str:
    """A line and what continues it: to a blank line or the next line not deeper."""
    indent = _indent(lines[at])
    end = at + 1
    while end < len(lines) and lines[end].strip():
        starts = re.match(r"^\s*(?:[-*+]|\d+[.)])\s", lines[end]) or _DEFINED.match(lines[end])
        if starts and _indent(lines[end]) <= indent:
            break
        end += 1
    return "\n".join(lines[at:end])


def _entry(lines: list[str], at: int) -> str:
    """A YAML, TOML or JSON entry around its `id:`: what is as deep as the id is."""
    deep = _indent(re.sub(r"^(\s*)-(\s)", r"\1 \2", lines[at]))
    first = at
    while first > 0 and not lines[first].lstrip().startswith("- ") and lines[first - 1].strip() \
            and _indent(re.sub(r"^(\s*)-(\s)", r"\1 \2", lines[first - 1])) >= deep:  # fmt: skip
        first -= 1
    end = at + 1
    while end < len(lines) and (not lines[end].strip() or _indent(lines[end]) >= deep):
        if lines[end].lstrip().startswith(("[[", "- ")) and _indent(lines[end]) <= _indent(
            lines[first]
        ):
            break
        end += 1
    return "\n".join(lines[first:end]).strip()


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip())


def _bounded(text: str) -> str:
    text = text.strip()
    if len(text) <= MAX_TEXT:
        return text
    return text[: text.rfind("\n", 0, MAX_TEXT) if "\n" in text[:MAX_TEXT] else MAX_TEXT] + "\n…"


def unpacked(stream: IO[bytes], prefix: str) -> tuple[list[bytes], list[tuple[str, bytes]]]:
    """(the files outside `prefix` in their order, those under it) of one or more tar
    archives in a row. Nothing is written: the members are read, never extracted, and a
    file of the repository that is no text keeps only its name."""
    outside: list[bytes] = []
    inside: list[tuple[str, bytes]] = []
    with tarfile.open(fileobj=stream, mode="r|", ignore_zeros=True) as tar:
        for member in tar:
            data = tar.extractfile(member) if member.isfile() else None
            if data is None:
                continue
            path = member.name
            if path.startswith(prefix):
                wanted = path.lower().endswith(TEXT)
                inside.append((path[len(prefix) :], data.read(MAX_FILE + 1) if wanted else b""))
            else:
                outside.append(data.read())
    return outside, inside
