"""What the packs of one program share: ADR numbers, invariants, gates, migrations."""

from __future__ import annotations

import re
from dataclasses import replace

from . import migrations
from .acceptance import ids_in
from .model import Named, Pack, id_key
from .registry import SETTINGS, Repository, Rule, is_decision, words

CHECKED = ("INV-", "ADR-")  # these resolve wherever a pack names them
# a status with which a decision binds nobody any more
_OVER = re.compile(
    r"\b(?:super[sc]eded|deprecated|rejected|withdrawn|retired|obsolete|replaced by"
    r"|ersetzt|abgelöst|abgelehnt|veraltet)(?![a-z])", re.I)  # fmt: skip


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
                if repository and (rule := repository.rule(name)):
                    where = f"{repository.name}: {rule.path}:{rule.line}"
                    said = f" “{rule.title}”" if rule.title else ""
                    ours = words(title)
                    if ours and not _own(ours, rule, kind is pack.invariants):
                        pack.problem(line, f"{name} is taken in {where}{said}" if said else
                                     f"{name} exists in {where}, and no title there says "
                                     "whether it is this pack's")  # fmt: skip
                    elif ours != words(rule.title):  # it has run already, or it is another's
                        pack.note(line, f"{name} exists in {where}{said}: that is what binds")
                assigned[key] = (pack, line, title)
        used = {id_key(c.name) for p in pack.prompts for c in p.constraints}
        for prompt in pack.prompts:
            used |= _named(f"{prompt.title}\n{prompt.text}")
        for name, (_, line) in pack.adrs.items():
            if id_key(name) not in used:
                pack.problem(line, f"{name} is assigned and no prompt uses it")
        _resolve(pack, assigned, repository)


def _resolve(pack: Pack, assigned: dict[str, tuple[Pack, int, str]],
             repository: Repository | None) -> None:  # fmt: skip
    seen: set[tuple[str, int]] = set()
    noted: set[str] = set()
    named = [(c, "constraint ") for p in pack.prompts for c in p.constraints]
    for i, line in enumerate(pack.lines, 1):
        named += [(Named(name, i), "") for name in ids_in(line) if name.startswith(CHECKED)]
    for constraint, what in named:
        key = id_key(constraint.name)
        if (constraint.name, constraint.line) in seen:
            continue
        seen.add((constraint.name, constraint.line))
        rule = repository.rule(constraint.name) if repository else None
        if rule and rule.also and what:
            places = " and ".join([f"{rule.path}:{rule.line}", *rule.also[:3]])
            here = all(at.rpartition(":")[0] == rule.path for at in rule.also)
            instead = f"or name the registry in {SETTINGS}" if not here else (
                "or let no line that only speaks of the rule begin with the ID")  # fmt: skip
            pack.problem(constraint.line, f"{what}{constraint.name} is defined in "
                         f"{len(rule.also) + 1} places: {places}. Which one binds? Give the other "
                         f"a number of its own, {instead}")  # fmt: skip
        if rule and what and key not in noted:
            noted.add(key)
            _note(pack, constraint, rule)
        if rule or key in assigned:
            continue
        if repository is None:
            if what:
                pack.problem(constraint.line, f"{constraint.name}: no repository to look it up in")
        else:
            pack.problem(constraint.line, f"{what}{constraint.name} resolves to nothing: neither "
                         f"{repository.name} defines it nor a pack up to this one")  # fmt: skip


def _note(pack: Pack, constraint: Named, rule: Rule) -> None:
    """What a person should know about a rule that binds a prompt."""
    name, place = constraint.name, f"{rule.path}:{rule.line}"
    if rule.cut:
        lost = "" if rule.decided else (
            "; the decision itself is cut, or no heading says where it is" if is_decision(name)
            else "; its beginning is cut too")  # fmt: skip
        pack.note(constraint.line, f"{name} is long: the task gets the main part and the path, "
                                   f"{place}{lost}")  # fmt: skip
    if _OVER.search(rule.status):
        pack.note(constraint.line, f"{name} may bind no more, {place} says “{rule.status}”")


def _named(text: str) -> set[str]:
    return {id_key(name) for name in ids_in(text)}


def _own(ours: str, rule: Rule, invariant: bool) -> bool:
    """Whether what is in the repository is what the pack assigns: one title within the
    other, word by word; an invariant's stands in its text as well."""
    theirs = words(rule.title)
    if theirs and (ours in theirs or theirs in ours):
        return True
    return invariant and ours in words(rule.text)


def _gates(packs: list[Pack]) -> None:
    """A later pack drops no gate an earlier one had."""
    before: dict[str, Pack] = {}
    for pack in packs:
        own = pack.all_gates()
        missing = [name for name in before if name not in {g.name for g in own}]
        if missing:
            first = min((g.line for g in own), default=pack.prompts[0].line if pack.prompts else 0)
            left = ", ".join(f"{name} ({before[name].path})" for name in missing)
            pack.problem(first, f"the gate list only grows, and this pack leaves out {left}")
        for gate in own:
            before.setdefault(gate.name, pack)
        if pack.gates:
            listed = {g.name for g in pack.gates}
            for gate in (g for p in pack.prompts for g in p.gates if g.name not in listed):
                pack.problem(gate.line, f"gate {gate.name} is not in the header's list")


def _migrations(packs: list[Pack], repository: Repository | None) -> None:
    """New migrations rise, in each directory of them: a number once, in the order the
    prompts come."""
    listed = [migrations.named(entry.name) for pack in packs for entry in pack.migrations]
    there = migrations.in_tree(repository.paths, {m.place for m in listed if m and m.place}) \
        if repository else {}  # fmt: skip
    top: dict[str, tuple[int, ...]] = {place: max(numbers) for place, numbers in there.items()}
    taken: dict[tuple[str, tuple[int, ...]], tuple[migrations.Migration, Pack, int]] = {}
    for pack in packs:
        bare = {(entry.line, m.number) for entry in pack.migrations
                if (m := migrations.named(entry.name)) and m.file.isdigit()}  # fmt: skip
        for m, line in _named_migrations(pack, list(there)):
            in_repo = there.get(m.place, {}).get(m.number, {})
            if m.name in in_repo:  # a pack that has run, or a file a prompt reads
                if (line, m.number) in bare:
                    pack.note(line, f"migration number {_shown(m.number)} is {m.place}{m.file}, "
                                    "which exists: another one needs its own number")  # fmt: skip
                continue
            if (m.place, m.number) in taken:
                other, holder, at = taken[m.place, m.number]
                if other.name != m.name:
                    holds = f"{other.file} ({holder.path}:{at})"
                    pack.problem(line, f"migration number {_shown(m.number)} is taken by {holds}")
                continue
            if in_repo:
                where = (
                    f"{m.place}{min(in_repo.values())} in {repository.name if repository else ''}"
                )
                pack.problem(line, f"migration number {_shown(m.number)} is taken by {where}")
            elif m.number < top.get(m.place, ()):
                pack.problem(line, f"migration {m.file} comes after number "
                                   f"{_shown(top[m.place])}: migrations rise")  # fmt: skip
            taken[m.place, m.number] = (m, pack, line)
            top[m.place] = max(top.get(m.place, m.number), m.number)


def _shown(number: tuple[int, ...]) -> str:
    return ".".join(str(n) for n in number)


def _named_migrations(pack: Pack, places: list[str]) -> list[tuple[migrations.Migration, int]]:
    """(migration, line): the header's list, else as the prompts name them. An entry
    without a path is what the prompts call by its name or number, else it is in the only
    directory of migrations there is, or in the one that holds all the others."""
    places = [p for p in places if all(q.startswith(p) for q in places)] or places
    told: list[tuple[migrations.Migration, int]] = []
    if pack.prompts:
        ends = [n.line for n in (*pack.checklist[:1], *([pack.stop] if pack.stop else []))]
        span = range(pack.prompts[0].line, min(ends, default=len(pack.lines) + 1))
        told = [(m, i) for i in span for m in migrations.in_text(pack.lines[i - 1])]
    listed = []
    for entry in pack.migrations:
        m = migrations.named(entry.name)
        if m is None:
            pack.problem(entry.line, f"`{entry.name}` is no migration (a number, or 0007_name.sql)")
            continue
        same = [] if m.place else [t for t, _ in told if t.number == m.number
                                   and (t.name == m.name or m.file.isdigit())]  # fmt: skip
        if not (m.place or same) and len(places) > 1:
            pack.problem(entry.line, f"which directory is migration {entry.name} in: "
                                     f"{' or '.join(places[:5])}?")  # fmt: skip
            continue
        if not (m.place or same) and places:
            m = replace(m, place=places[0])
        listed += [(one, entry.line) for one in dict.fromkeys(same or [m])]
    return listed or told
