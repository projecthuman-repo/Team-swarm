"""What the packs of one program share: ADR numbers, invariants, gates, migrations."""

from __future__ import annotations

import re

from .model import ID, Named, Pack, id_key
from .registry import Repository

_MIGRATION = re.compile(
    r"(?<![\w-])((?:[\w.-]+/)*migrations?/(?:[\w.-]+/)*(\d{3,14})[-_][\w.-]*\w)"
)
CHECKED = ("INV-", "ADR-")  # these resolve wherever a pack names them


def in_order(packs: list[Pack]) -> list[Pack]:
    """By the number their headers give; those without one as they came."""
    if any(p.number is not None for p in packs):
        return sorted(packs, key=lambda p: (p.number is None, p.number or 0))
    return packs


def check(packs: list[Pack], repository: Repository | None) -> None:
    """Problems go to the pack they are in. The packs come in the program's order."""
    readable = [p for p in packs if p.form not in ("", "design tool")]
    _numbers(readable)
    _ids(readable, repository)
    _gates(readable)
    _migrations(readable, repository)


def _numbers(packs: list[Pack]) -> None:
    names: dict[str, Pack] = {}
    places: dict[tuple[str, int], Pack] = {}
    for pack in packs:
        if pack.name in names:
            pack.problem(0, f"pack `{pack.name}` is also {names[pack.name].path}")
        names.setdefault(pack.name, pack)
        if pack.number is not None:
            other = places.setdefault((pack.program, pack.number), pack)
            if other is not pack:
                pack.problem(0, f"its number {pack.number} is also that of {other.path}")
    programs = {p.program for p in packs if p.program}
    if len(programs) > 1:
        packs[-1].problem(0, "packs of different programs: " + ", ".join(sorted(programs)))


def _ids(packs: list[Pack], repository: Repository | None) -> None:
    """Assigned once, never orphaned; every ID named resolves to something."""
    assigned: dict[str, tuple[Pack, int, str]] = {}
    for pack in packs:
        for kind in (pack.adrs, pack.invariants):
            for name, (title, line) in kind.items():
                key = id_key(name)
                if key in assigned:
                    other, at, _ = assigned[key]
                    pack.problem(line, f"{name} is already assigned by {other.path}:{at}")
                    continue
                rule = repository.rule(name) if repository else None
                if repository and rule and title and not _same(title, rule.title()):
                    pack.problem(line, f"{name} is taken in {repository.name}: "
                                       f"{rule.path}:{rule.line} “{rule.title()}”")  # fmt: skip
                assigned[key] = (pack, line, title)
        for name, (_, line) in pack.adrs.items():
            if not any(id_key(name) in _named(p.text + p.title) for p in pack.prompts):
                pack.problem(line, f"{name} is assigned and no prompt uses it")
        _resolve(pack, assigned, repository)


def _resolve(pack: Pack, assigned: dict[str, tuple[Pack, int, str]],
             repository: Repository | None) -> None:  # fmt: skip
    seen: set[tuple[str, int]] = set()
    named = [(c, "constraint ") for p in pack.prompts for c in p.constraints]
    for i, line in enumerate(pack.lines, 1):
        named += [(Named(name, i), "") for name in ID.findall(line) if name.startswith(CHECKED)]
    for constraint, what in named:
        key = id_key(constraint.name)
        if key in assigned or (constraint.name, constraint.line) in seen:
            continue
        seen.add((constraint.name, constraint.line))
        if repository is None:
            if what:
                pack.problem(constraint.line, f"{constraint.name}: no repository to look it up in")
        elif repository.rule(constraint.name) is None:
            pack.problem(constraint.line, f"{what}{constraint.name} resolves to nothing: neither "
                         f"{repository.name} defines it nor a pack up to this one")  # fmt: skip


def _named(text: str) -> set[str]:
    return {id_key(name) for name in ID.findall(text)}


def _same(a: str, b: str) -> bool:
    """One title within the other, whatever stands between the words."""
    x, y = (re.sub(r"[^a-z0-9]+", "", title.lower()) for title in (a, b))
    return bool(x and y) and (x in y or y in x)


def _gates(packs: list[Pack]) -> None:
    """A later pack drops no gate an earlier one had."""
    before: dict[str, Pack] = {}
    for pack in packs:
        own = pack.all_gates()
        if not own:
            continue
        missing = [name for name in before if name not in {g.name for g in own}]
        if missing:
            first = min((g.line for g in own), default=0)
            left = ", ".join(f"{name} ({before[name].path})" for name in missing)
            pack.problem(first, f"the gate list only grows, and this pack leaves out {left}")
        for gate in own:
            before.setdefault(gate.name, pack)
        if pack.gates:
            listed = {g.name for g in pack.gates}
            for gate in (g for p in pack.prompts for g in p.gates if g.name not in listed):
                pack.problem(gate.line, f"gate {gate.name} is not in the header's list")


def _migrations(packs: list[Pack], repository: Repository | None) -> None:
    """New migrations rise: each number once, in the order the prompts come."""
    there = repository.migrations if repository else {}
    top, where = max(there, default=-1), repository.name if repository else ""
    taken: dict[int, tuple[str, Pack, int]] = {}
    for pack in packs:
        for path, number, line in _named_migrations(pack):
            name = path.rsplit("/", 1)[-1]
            if number in there and there[number].rsplit("/", 1)[-1] == name:
                continue  # it is there: a pack that has run, or a file a prompt reads
            if number in taken:
                other, holder, at = taken[number]
                if other != name:
                    pack.problem(line, f"migration number {number} is taken by {other} "
                                       f"({holder.path}:{at})")  # fmt: skip
                continue
            if number in there:
                pack.problem(line, f"migration number {number} is taken by {there[number]} in "
                                   f"{where}")  # fmt: skip
            elif number < top:
                pack.problem(line, f"migration {name} comes after number {top}: migrations rise")
            taken[number] = (name, pack, line)
            top = max(top, number)


def _named_migrations(pack: Pack) -> list[tuple[str, int, int]]:
    """(path, number, line): the header's list, else as the prompts name them."""
    listed = []
    for entry in pack.migrations:
        m = re.search(r"(?:^|/)(\d{1,14})(?:[-_].*)?$", entry.name)
        if m:
            listed.append((entry.name, int(m[1]), entry.line))
        else:
            pack.problem(entry.line, f"`{entry.name}` is no migration (a number, or 0007_name.sql)")
    if listed or not pack.prompts:
        return listed
    ends = [n.line for n in (*pack.checklist[:1], *([pack.stop] if pack.stop else []))]
    span = range(pack.prompts[0].line, min(ends, default=len(pack.lines) + 1))
    return [(m[1], int(m[2]), i) for i in span for m in _MIGRATION.finditer(pack.lines[i - 1])]
