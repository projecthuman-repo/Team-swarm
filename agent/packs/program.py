"""What the packs of one program share: ADR numbers, invariants, gates, migrations."""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import replace

from . import again, documents, known, leftover, migrations, verify
from .acceptance import ids_in
from .model import Named, Pack, id_key
from .registry import OVER, SETTINGS, Repository, Rule, is_decision, own_of, words

CHECKED = ("INV-", "ADR-")  # these resolve wherever a pack names them
_FILE = re.compile(r"(?<![\w./-])[\w.-]+(?:/[\w.-]+)+")


def in_order(packs: list[Pack]) -> list[Pack]:
    """By the number their headers give; those without one as they came."""
    if any(p.number is not None for p in packs):
        return sorted(packs, key=lambda p: (p.number is None, p.number or 0))
    return packs


def check(packs: list[Pack], repository: Repository | None, every: bool = False) -> None:
    """Problems go to the pack they are in. The packs come in the program's order. With `every`,
    as the commands ask for it, a note names each registry that gave way to a text elsewhere, and
    each document that a pack in one of the forms here leans on and nobody has."""
    readable = [p for p in packs if p.form not in ("", "design tool")]
    for pack in readable:
        known.bind(pack, repository, readable)
    _numbers(readable)
    _depends(readable)
    _ids(readable, repository)
    _gates(readable)
    _migrations(readable, repository)
    absent = documents.Names(())
    alone = [p for p in readable if p.form == known.WRITTEN and not p.program]
    for pack in alone if len(readable) > 1 else ():
        pack.note(0, "no product is named in it, so it is in no series: what the headers of the "
                     "other packs define is not known here. `product:` in its header says "
                     "it")  # fmt: skip
    for pack in readable:
        if every or pack.form == known.WRITTEN:
            known.look(pack, readable, repository, absent)
        if pack.form == known.WRITTEN:  # its task holds its whole text, and a reviewer reads it
            verify.settle(pack, repository)
            verify.look(pack, repository)
        else:
            leftover.look(pack, repository)
            again.look(pack)
        if repository:
            again.registries(pack, repository, every)


def check_each(packs: list[Pack], repository: Repository | None) -> list[Pack]:
    """The packs of a directory, which may belong to several programs: each program by itself,
    one after the other. What a pack runs by is its name, and that is one pack's everywhere."""
    programs = list(dict.fromkeys(p.program for p in packs))
    if len([name for name in programs if name]) < 2:
        check(packs, repository, every=True)
        return packs
    beside = [in_order([p for p in packs if p.program == name]) for name in programs]
    for its in beside:
        check(its, repository, every=True)
    names: dict[str, Pack] = {}
    for pack in (pack for its in beside for pack in its):
        other = names.setdefault(pack.name, pack)
        if other.program != pack.program:
            pack.problem(0, f"pack `{pack.name}` is also {other.path}")
    return [pack for its in beside for pack in its]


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


def place_of(name: str, program: str) -> int | None:
    """The number in `lumen-03`, for a pack of the program `lumen` whose header has another
    name for itself."""
    m = (
        re.fullmatch(rf"{re.escape(program)}[-_ ]?0*([0-9]{{1,6}})", name, re.I)
        if program
        else None
    )
    return int(m[1]) if m else None


def _depends(packs: list[Pack]) -> None:
    order = {pack.name.lower(): i for i, pack in enumerate(packs)}
    places = {(p.program, p.number): i for i, p in enumerate(packs) if p.number is not None}
    for i, pack in enumerate(packs):
        for name in pack.depends_on:
            at = order.get(name.lower())
            if at is None:
                at = places.get((pack.program, place_of(name, pack.program)))
            if at is None:
                pack.note(pack.depends_at, f"it depends on {name}, which is not among these packs")
            elif at >= i:
                pack.problem(pack.depends_at, f"it depends on {name}, which "
                             + ("is this pack" if at == i else "comes later"))  # fmt: skip


def _ids(packs: list[Pack], repository: Repository | None) -> None:
    """Assigned once, never orphaned; every ID named resolves to something."""
    assigned: dict[str, tuple[Pack, int, str]] = {}
    for pack in packs:
        for kind in (pack.adrs, pack.invariants):
            for name, (title, line) in kind.items():
                key = id_key(name)
                if key in assigned:
                    other, at, _ = assigned[key]
                    _say(pack, line, f"{name} is already assigned by {other.path}:{at}")
                    continue
                if repository and (rule := repository.rule(name)):
                    where = f"{repository.name}: {rule.path}:{rule.line}"
                    said = f" “{rule.title}”" if rule.title else ""
                    ours = words(title)
                    if ours and not _own(ours, rule, kind is pack.invariants):
                        _say(pack, line, f"{name} is taken in {where}{said}" if said else
                             f"{name} exists in {where}, and no title there says "
                             "whether it is this pack's")  # fmt: skip
                    elif ours != words(rule.title):  # it has run already, or it is another's
                        pack.note(line, f"{name} exists in {where}{said}: that is what binds")
                assigned[key] = (pack, line, title)
        used = {id_key(c.name) for p in pack.prompts for c in p.constraints}
        for prompt in pack.prompts:
            text = f"{prompt.title}\n{prompt.text}"
            used |= _named(text) | {id_key(name) for path in _FILE.findall(text)
                                    if (name := own_of(path)[0])}  # fmt: skip
        for name, (_, line) in pack.adrs.items():
            if id_key(name) not in used:
                _say(pack, line, f"{name} is assigned and no prompt uses it")
        _resolve(pack, {*assigned, *known.series(packs, pack).ids}, repository, packs)


def _say(pack: Pack, line: int, message: str) -> None:
    """A problem of a pack in one of the forms here; of one that somebody wrote before there
    were any, a problem with STRICT=1 only."""
    (pack.doubt if pack.form == known.WRITTEN else pack.problem)(line, message)


def _resolve(pack: Pack, assigned: set[str], repository: Repository | None,
             packs: list[Pack]) -> None:  # fmt: skip
    seen: set[tuple[str, int]] = set()
    noted: set[str] = set()
    lost: set[str] = set()  # without STRICT=1 an ID that is known nowhere is said once
    named = [(c, "constraint ") for p in pack.prompts for c in p.constraints]
    if pack.form == known.WRITTEN:
        named += [(one, "") for one in known.everywhere(pack, repository, packs)]
        up_to = known.series(packs, pack)
        assigned = {*up_to.ids, *up_to.said}
    else:
        for i, line in enumerate(pack.lines, 1):
            named += [(Named(name, i), "") for name in ids_in(line) if name.startswith(CHECKED)]
    if repository:
        pack.defined = {c.name for c, _ in named if repository.rule(c.name)}
    for constraint, what in named:
        key = id_key(constraint.name)
        if (constraint.name, constraint.line) in seen or key in lost:
            continue
        seen.add((constraint.name, constraint.line))
        rule = repository.rule(constraint.name) if repository else None
        if rule and rule.unread and what:
            better = " and ".join(rule.unread[:3])
            _say(pack, constraint.line, f"{what}{constraint.name}: {better} comes first and is "
                         f"not understood, and {rule.path}:{rule.line} would bind instead. Write "
                         f"`- {constraint.name}: …` there, or name the registry in "
                         f"{SETTINGS}")  # fmt: skip
        elif rule and rule.also and what:
            places = " and ".join([f"{rule.path}:{rule.line}", *rule.also[:3]])
            here = all(at.rpartition(":")[0] == rule.path for at in rule.also)
            instead = f"or name the registry in {SETTINGS}" if not here else (
                "or let no line that only speaks of the rule begin with the ID")  # fmt: skip
            _say(pack, constraint.line, f"{what}{constraint.name} is defined in "
                         f"{len(rule.also) + 1} places: {places}. Which one binds? Give the other "
                         f"a number of its own, {instead}")  # fmt: skip
        if rule and what and key not in noted:
            noted.add(key)
            _note(pack, constraint, rule)
        if rule or key in assigned:
            continue
        if repository is None:
            if what:
                lost |= set() if pack.strict else {key}
                pack.doubt(constraint.line, f"{constraint.name}: no repository to look it up in")
            continue
        holds = ", ".join(known.stands(constraint.name, repository)[:3])
        holds = f"; not read as a definition: {holds}" if holds else ""
        if pack.strict:
            pack.problem(constraint.line, f"{what}{constraint.name} resolves to nothing: neither "
                         f"{repository.name} defines it nor a pack up to this "
                         f"one{holds}")  # fmt: skip
            continue
        lost.add(key)
        pack.note(constraint.line, f"{constraint.name} resolves to nothing: neither "
                  f"{repository.name} defines it nor a pack up to this one{holds}. The task says "
                  "so to the model, which is not to make up what it means")  # fmt: skip


def _note(pack: Pack, constraint: Named, rule: Rule) -> None:
    """What a person should know about a rule that binds a prompt."""
    name, place = constraint.name, f"{rule.path}:{rule.line}"
    if rule.cut:
        lost = "" if rule.decided else (
            "; the decision itself is cut, or no heading says where it is" if is_decision(name)
            else "; its beginning is cut too")  # fmt: skip
        pack.note(constraint.line, f"{name} is long: the task gets the main part and the path, "
                                   f"{place}{lost}")  # fmt: skip
    if OVER.search(rule.status):
        pack.note(constraint.line, f"{name} may bind no more, {place} says “{rule.status}”")
    if rule.others and not rule.also:
        pack.note(constraint.line, f"{name}: {place} binds; {', '.join(rule.others[:3])} has more "
                                   "or less of it, or an exception")  # fmt: skip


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
            _say(pack, first, f"the gate list only grows, and this pack leaves out {left}")
        for gate in own:
            before.setdefault(gate.name, pack)
        if pack.gates:
            listed = {g.name for g in pack.gates}
            for gate in (g for p in pack.prompts for g in p.gates if g.name not in listed):
                _say(pack, gate.line, f"gate {gate.name} is not in the header's list")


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
                if (m := migrations.named(entry.name)) and m.file.isdecimal()}  # fmt: skip
        found, more = _named_migrations(pack, there)
        told = len(pack.problems)
        for i, (m, line) in enumerate([*found, *more]):
            if i == len(found) and len(pack.problems) > told:
                break  # the header's list first
            in_repo = there.get(m.place, {}).get(m.number, {})
            last = top.get(m.place, ()) if i < len(found) else max(there.get(m.place, [()]))
            if m.name in in_repo:  # a pack that has run, or a file a prompt reads
                if (line, m.number) in bare:
                    pack.note(line, f"migration number {_shown(m.number)} is {m.place}{m.file}, "
                                    "which exists: another one needs its own number")  # fmt: skip
                continue
            if (m.place, m.number) in taken:
                other, holder, at = taken[m.place, m.number]
                if other.name != m.name:
                    holds = f"{other.file} ({holder.path}:{at})"
                    _say(pack, line, f"migration number {_shown(m.number)} is taken by {holds}")
                continue
            if in_repo and repository:
                _say(pack, line, f"migration number {_shown(m.number)} is taken by "
                                   f"{m.place}{min(in_repo.values())} in "
                                   f"{repository.name}")  # fmt: skip
            elif m.number < last:
                _say(pack, line, f"migration {m.file} comes after number "
                                   f"{_shown(last)}: migrations rise")  # fmt: skip
            taken[m.place, m.number] = (m, pack, line)
            top[m.place] = max(top.get(m.place, m.number), m.number)


def _shown(number: tuple[int, ...]) -> str:
    return ".".join(str(n) for n in number)


Told = list[tuple[migrations.Migration, int]]  # (migration, line)


def _named_migrations(pack: Pack, there: dict) -> tuple[Told, Told]:
    """The migrations of the header's list, else as the prompts name them; and what the
    prompts name beside such a list. An entry without a path is what the prompts call by its
    name or number, else it is in the only directory of migrations there is, or in the one
    that holds all the others."""
    places = [p for p in there if all(q.startswith(p) for q in there)] or list(there)
    told: Told = []
    if pack.prompts:
        ends = [n.line for n in (*pack.checklist[:1], *([pack.stop] if pack.stop else []))]
        span = range(pack.prompts[0].line, min(ends, default=len(pack.lines) + 1))
        lines = [(i, pack.lines[i - 1]) for i in span]
        told = [(_in_app(m, places), i) for i, line in lines for m in migrations.in_text(line)]
        for i, line in lines:
            for one in migrations.by_name(line, there):
                same = [t for t, _ in told if t.name == one.name] or [
                    replace(one, place=p) for p in there if one.name in there[p].get(one.number, {})
                ]
                told += _placed(pack, one, i, places, same, lines)
    listed: Told = []
    for entry in pack.migrations:
        if re.fullmatch(r"\d+\s*(?:-|–|\.\.+|…|to|bis)\s*\d+", entry.name):
            _say(pack, entry.line, f"`{entry.name}` is a range: write every number out")
        elif (m := migrations.named(entry.name)) is None:
            _say(pack, entry.line, f"`{entry.name}` is no migration (a number, or 0007_name.sql)")
        elif m.place:
            listed.append((_in_app(m, places), entry.line))
        else:
            listed += _placed(pack, m, entry.line, places, [t for t, _ in told if t.number ==
                              m.number and (t.name == m.name or m.file.isdecimal())])  # fmt: skip
    if not pack.migrations:
        return sorted(told, key=lambda one: one[1]), []
    return listed, [one for one in told if one[0] not in [m for m, _ in listed]]


def _placed(pack: Pack, m: migrations.Migration, line: int, places: list[str],
            same: list[migrations.Migration], lines: Iterable[tuple[int, str]] = ()
            ) -> Told:  # fmt: skip
    """A migration that is named without its directory, in the one it is in."""
    if not same and len(places) > 1:
        near = [p for p in places if any(p in text for i, text in lines if abs(i - line) < 20)]
        if len(near) != 1:
            _say(pack, line, f"which directory is migration {m.file} in: "
                               f"{' or '.join(places[:5])}?")  # fmt: skip
            return []
        places = near
    return [(one, line) for one in dict.fromkeys(same or [replace(m, place=(*places, "")[0])])]


def _in_app(m: migrations.Migration, places: list[str]) -> migrations.Migration:
    """`db/migrations/0004_a.sql` where only `api/db/migrations/` is there."""
    found = [place for place in places if place.endswith(f"/{m.place}")]
    return replace(m, place=found[0]) if m.place not in places and len(found) == 1 else m
