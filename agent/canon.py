"""The stack canon at the gate and in the guidance (PHC-fit round, lane D, D4).

conventions/canon.toml is the rule; this module knows its form and none of its names. A
stage before all others compares what the change adds, in a manifest or a CI file, with
what the canon avoids, and is red when the repository's profile has not allowed it:

    [canon]
    allow = ["Express"]
    [[canon.entry]]            # replaces the canon's entry of this name, or adds one
    name = "cache"
    use = "Redis"

What is looked at is what agent/manifests.py reads: the manifests of npm, Deno, Python, Go
and Cargo; the images of Containerfiles, compose files, Kubernetes manifests and workflows;
Helm charts, and actions; and the paths of new files. A name its file had before, or that
another file of the change lost, is not added by it. A lockfile is not looked at: what a
dependency brings is not the change's choice. An entry of which nothing says where to look
is guidance, and the stage says which those are.

What is a manifest by its name and cannot be read (it does not parse, is too long, is a
link out of the repository) is red, unless it could not be read before either; any other
such file is named, not judged.

It applies to a repository with a checks profile; SWARM_CANON=0 turns it off, guidance
and stage: the gate before D4.
"""

from __future__ import annotations

import asyncio
import contextlib
import fnmatch
import json
import os
import re
import time
import tomllib
from dataclasses import dataclass, field
from typing import Any

from agent import manifests

PATH = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "conventions", "canon.toml"))
WHERE = ("npm", "pypi", "go", "crates", "images", "charts", "actions", "files")
MAX_FILE = 8 << 20
LONG = f"it is longer than {MAX_FILE >> 20} MB"
NAME = "canon"  # the stage's name


class CanonError(ValueError):
    """The canon, or a profile's `[canon]`, is not in the form this module reads."""


@dataclass
class Entry:
    name: str
    use: str
    why: str = ""
    avoid: dict[str, dict[str, list[str]]] = field(default_factory=dict)


def enabled() -> bool:
    return os.environ.get("SWARM_CANON", "1") != "0"


def _strings(value: Any) -> bool:
    return isinstance(value, list) and all(isinstance(v, str) and v for v in value)


def entries(tables: Any, where: str) -> list[Entry]:
    if not isinstance(tables, list):
        raise CanonError(f"{where} must be an array of tables")
    out: list[Entry] = []
    for i, table in enumerate(tables):
        at = f"{where} #{i + 1}"
        if not isinstance(table, dict) or not isinstance(table.get("name"), str):
            raise CanonError(f"{at} needs a `name`")
        at += f" ({table['name']})"
        extra = set(table) - {"name", "use", "why", "avoid"}
        if extra:
            raise CanonError(f"{at}: unknown key(s) {', '.join(sorted(extra))}")
        if not isinstance(table.get("use"), str) or not isinstance(table.get("why", ""), str):
            raise CanonError(f"{at}: `use` and `why` are text")
        avoid = table.get("avoid", {})
        if not isinstance(avoid, dict):
            raise CanonError(f"{at}: `avoid` is a table for each thing avoided")
        for thing, places in avoid.items():
            if (
                not isinstance(places, dict)
                or set(places) - set(WHERE)
                or not all(_strings(v) for v in places.values())
            ):
                raise CanonError(f"{at}: avoid {thing}: lists of names under {', '.join(WHERE)}")
        if any(e.name == table["name"] for e in out):
            raise CanonError(f"{at} is there twice")
        out.append(Entry(table["name"], table["use"], table.get("why", ""), avoid))
    return out


def parse(table: Any) -> dict:
    """Judge a profile's `[canon]`. -> it, checked"""
    if not isinstance(table, dict) or set(table) - {"allow", "entry"}:
        raise CanonError("[canon] has `allow` and [[canon.entry]] only")
    if not _strings(table.get("allow", [])):
        raise CanonError("[canon] allow must be a list of names")
    entries(table.get("entry", []), "[[canon.entry]]")
    return dict(table)


def load(override: dict | None = None, path: str = "") -> tuple[list[Entry], set[str]]:
    """(the canon with the repository's own entries in it, what it allows in lower case)"""
    path = path or PATH
    try:
        with open(path, "rb") as f:
            data = tomllib.load(f)
    except (OSError, tomllib.TOMLDecodeError) as err:
        raise CanonError(f"{path}: {err}") from err
    if set(data) - {"entry"}:
        raise CanonError(f"{path}: [[entry]] tables only")
    found = {e.name: e for e in entries(data.get("entry", []), "[[entry]]")}
    override = override or {}
    found.update({e.name: e for e in entries(override.get("entry", []), "[[canon.entry]]")})
    return list(found.values()), {name.lower() for name in override.get("allow", [])}


# --- the stage -----------------------------------------------------------------------------------


@dataclass
class Change:
    """What a change does to the files the canon could speak of."""

    before: dict[str, set] = field(default_factory=dict)  # path -> what it named
    after: dict[str, set] = field(default_factory=dict)
    added: list[str] = field(default_factory=list)  # paths that are new, that are gone
    removed: list[str] = field(default_factory=list)
    refused: dict[str, str] = field(default_factory=dict)  # path -> why it cannot be judged
    unread: dict[str, str] = field(default_factory=dict)  # the same, and that is no matter
    by_line: list[str] = field(default_factory=list)  # read less well than the others


def hits(name: str, patterns: list[str]) -> bool:
    return any(fnmatch.fnmatchcase(name.lower(), p.lower()) for p in patterns)


def judge(canon: list[Entry], allowed: set[str], change: Change) -> list[str]:
    """One line for each thing the change adds that the canon avoids. A name is added when
    its file did not have it and no file of the change lost it: what moved is not added."""
    from agent.checks_profile import matches

    # who knows what those have lost
    unread = {*change.refused, *change.unread, *change.by_line}
    lost = {n for path, names in change.before.items() if path not in unread
            for n in names - change.after.get(path, set())}  # fmt: skip
    named = [(path, where, name) for path, names in sorted(change.after.items())
             for where, name in sorted(names - change.before.get(path, set()) - lost)]  # fmt: skip
    out = [f"{path} cannot be judged: nobody can tell which image that is: {name}"
           for path, where, name in named if where == manifests.UNKNOWN]  # fmt: skip
    for entry in canon:
        for thing, places in entry.avoid.items():
            if thing.lower() in allowed:
                continue
            tail = f"{thing} is not in this stack. Use {entry.use}"
            tail += f" ({entry.why})." if entry.why else "."
            out += [f"{path} names {name}, new there: {tail}" for path, where, name in named
                    if hits(name, places.get(where, []))]  # fmt: skip
            patterns = places.get("files", [])
            gone = sum(matches(p, patterns) for p in change.removed)  # each may have a successor
            new = [p for p in sorted(change.added) if matches(p, patterns)]
            out += [f"{path} is a new file: {tail}" for path in new[gone:]]
    return out


async def _changes(repo: str, env: dict, base: str, run: Any) -> Change:
    out = Change()

    async def git(*args: str) -> list[str]:
        # a warning about line ends would stand in the listing: _run joins the two outputs
        _, said = await run(["git", "-c", "core.safecrlf=false", *args], repo, env, 60, check=False)
        return said.split("\0")

    said = await git("diff", "-z", "--raw", "--no-renames", base)
    links = {p for p, was in zip(said[1::2], said[::2], strict=False) if was.startswith(":120000")}
    status = {p: was[-1:] for p, was in zip(said[1::2], said[::2], strict=False)}
    status.update({p: "M" if p in status else "A" for p in
                   await git("ls-files", "-z", "--others", "--exclude-standard") if p})  # fmt: skip
    out.added = [p for p, s in status.items() if s == "A"]
    out.removed = [p for p, s in status.items() if s == "D"]
    listed = [e.partition("\t") for e in await git("ls-files", "-z", "--stage")]
    modes = {path: mode[:6] for mode, _, path in listed if path}
    included = _included(repo, {*modes, *status} - {*out.removed}) & set(status)
    at_once = asyncio.Semaphore(8)

    async def at_base(path: str, link: bool) -> str | None:
        async with at_once:
            code, text = await run(["git", "show", f"{base}:{path}"], repo, env, 60, check=False)
        if code == 0 and link:  # git shows where it leads
            text = await at_base(os.path.normpath(os.path.join(os.path.dirname(path), text)), False)
            if text is None:
                raise manifests.NotRead("it was a link out of the repository")
        return text if code == 0 else None

    async def one(path: str, there: str) -> None:
        """Compare `path`, whose text is in the file `there`: another one behind a link."""
        old = None
        try:
            old = None if status[there] == "A" else await at_base(there, there in links)
            before: set | None = _read(path, old)
        except manifests.NotRead:
            before = None
        try:
            now = _read(path, _text(repo, path), out.by_line)
        except manifests.NotRead as err:
            sure = err.deep or path in included or manifests.certain(path)
            (out.refused if sure and before is not None else out.unread)[path] = str(err)
        else:
            if before is None:  # by its words then: what stands there now stood there before
                words = _words(old or "")
                before = {n for n in now if _words(n[1]) <= words}
            out.after[path] = now
        out.before[path] = before or set()

    looked = {p: p for p in status if manifests.speaks(p) or p in included}
    top = os.path.realpath(repo)
    for path, mode in modes.items():  # a link nobody touched, to a file that changed
        if mode == "120000" and path not in status and manifests.speaks(path):
            there = os.path.relpath(os.path.realpath(os.path.join(top, path)), top)
            looked.update({path: there} if there in status else {})
    odd = {p for p in looked if "\ufffd" in p}
    for path in odd - {*out.removed}:
        table = out.refused if manifests.certain(path) else out.unread
        table[path] = "its name is not UTF-8"
    await asyncio.gather(*(one(p, there) for p, there in looked.items() if p not in odd))
    return out


def _included(repo: str, paths: set[str]) -> set[str]:
    """Those of `paths` that requirements files and setuptools read their lines from."""
    waiting = [p for p in paths if manifests.requirements(p)
               or os.path.basename(p) == "pyproject.toml"]  # fmt: skip
    found: set[str] = set()
    while waiting:
        path = waiting.pop()
        with contextlib.suppress(manifests.NotRead):
            more = (manifests.includes(path, _text(repo, path) or "") & paths) - found
            found |= more
            waiting += more
    return found


def _words(text: str) -> set[str]:
    return set(re.findall(r"[\w-]+", re.sub(r"[._-]+", "-", text.lower())))


def _read(path: str, text: str | None, by_line: list[str] | None = None) -> set:
    if text is not None and len(text) > MAX_FILE:
        raise manifests.NotRead(LONG)
    return set() if text is None else manifests.names_in(path, text, by_line)


def _text(repo: str, path: str) -> str | None:
    """The file as it is now; None when there is none. A link is followed inside the
    repository."""
    real = os.path.realpath(os.path.join(repo, path))
    if not real.startswith(os.path.realpath(repo) + os.sep):  # there, or only here not
        raise manifests.NotRead("it is a link out of the repository")
    if not os.path.isfile(real):
        return None
    with open(real, "rb") as f:
        data = f.read(MAX_FILE + 1)
    if len(data) > MAX_FILE:
        raise manifests.NotRead(LONG)
    wide = data.startswith((b"\xff\xfe", b"\xfe\xff"))
    return data.decode("utf-16" if wide else "utf-8", errors="replace")


def split(canon: list[Entry], allowed: set[str]) -> tuple[list[str], list[str]]:
    """(what the stage checks, what is guidance only), one line each"""
    checked, guidance = [], []
    for entry in canon:
        things = [t for t in entry.avoid if t.lower() not in allowed]
        seen = [t for t in things if any(entry.avoid[t].values())]
        if seen:
            checked.append(f"{entry.name}: {', '.join(seen)}")
        rest = [t for t in things if t not in seen]
        if rest or not entry.avoid:
            guidance.append(f"{entry.name}: {', '.join(rest) or entry.use}")
    return checked, guidance


async def stage(profile: Any, repo: str, env: dict, base: str, run: Any,
                timings: dict) -> tuple[bool, list[str]]:  # fmt: skip
    """The gate's first stage. -> (green, its output; nothing when the change touches no
    file the canon speaks of)"""
    from agent import checks_profile

    if not enabled():
        return True, []
    start = time.monotonic()
    try:
        canon, allowed = load(profile.canon)
    except CanonError as err:
        timings["canon_ms"] = int((time.monotonic() - start) * 1000)
        timings["canon_red"] = True
        return False, [f"$ {NAME}\nthe stack canon cannot be read: {err}"]
    change = await _changes(repo, env, base, run)
    patterns = [p for e in canon for places in e.avoid.values() for p in places.get("files", [])]
    if not (any(change.after.values()) or change.unread or change.refused or change.by_line
            or any(checks_profile.matches(p, patterns) for p in change.added)):  # fmt: skip
        return True, []
    found = judge(canon, allowed, change)
    refused = [f"{path} cannot be judged: {why}" for path, why in sorted(change.refused.items())]
    things = {t for e in canon for t in e.avoid if any(f": {t} is not in" in f for f in found)}
    timings["canon_ms"] = int((time.monotonic() - start) * 1000)
    timings["canon_red"] = bool(found or refused)
    checked, guidance = split(canon, allowed)
    lines = [f"$ {NAME}", *found, *refused]
    if things:
        whole = sorted({*profile.canon.get("allow", []), *things}, key=str.lower)
        lines += ["The owner of the repository can allow it in .swarm/checks.toml, with this in "
                  "place of an `allow` that is there:",
                  "[canon]", f"allow = {json.dumps(whole)}"]  # fmt: skip
    elif not found and not refused:
        lines.append("nothing added that the stack canon avoids")
    lines += [f"not judged: {path}: {why}" for path, why in sorted(change.unread.items())]
    if change.by_line:
        lines.append("read line by line, not as YAML: " + ", ".join(sorted(change.by_line)))
    if unknown := sorted(allowed - {t.lower() for e in canon for t in e.avoid}):
        lines.append(f"[canon] allow names {', '.join(unknown)}, which nothing here avoids")
    lines.append("checked here: " + ("; ".join(checked) or "nothing"))
    lines.append("guidance only, not checked: " + ("; ".join(guidance) or "nothing"))
    return not timings["canon_red"], ["\n".join(lines)]


# --- the guidance ----------------------------------------------------------------------------


def text(canon: list[Entry], allowed: set[str]) -> str:
    lines = ["# The stack this repository is built on", "",
             "Use what stands first; do not add what it replaces. A change that adds something",
             "marked (checked) to a manifest or a CI file is refused.", ""]  # fmt: skip
    for entry in canon:
        line = f"- {entry.name}: {entry.use}"
        things = [t for t in entry.avoid if t.lower() not in allowed]
        if things:
            line += "; not " + ", ".join(
                t + (" (checked)" if any(entry.avoid[t].values()) else "") for t in things
            )
        here = [t for t in entry.avoid if t.lower() in allowed]
        if here:
            line += f"; {', '.join(here)} is allowed in this repository"
        why = f". {entry.why[:1].upper()}{entry.why[1:]}" if entry.why else ""
        lines.append(f"{line}{why}.")
    return "\n".join(lines) + "\n"


async def guidance(repo: str, env: dict, base: str, workdir: str, run: Any) -> list[str]:
    """The canon as one more guidance file for the engine, when the repository has a
    checks profile; nothing when it cannot be read (the gate says that)."""
    from agent import checks_profile

    if not enabled():
        return []
    try:
        profile = await checks_profile.load(run, repo, env, base)
        if profile is None:
            return []
        canon, allowed = load(profile.canon)
    except (checks_profile.ProfileError, CanonError):
        return []
    path = os.path.join(workdir, "guidance", "STACK.md")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text(canon, allowed))
    return [path]
