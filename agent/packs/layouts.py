"""Packs as people have written them, taken apart line by line (lane B, row B8).

headings.py says which headings name prompts. Here each line that is not empty gets one place:

    header     the title, and the block with the pack's data
    shared     what stands above the prompts it holds for: the pack's, or a phase's
    prompt     a prompt, from its heading to where the next thing begins
    checklist  the list a person goes through at the end, and the STOP gate
    people     what a person reads: an audit, how to run the pack, notes after the prompts

A prompt reaches to the next prompt, to a heading that is over prompts, or to one of its own
level that is no part of it. The parts of a prompt may stand one level above it.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field

from . import headings as search
from . import outline
from .chapters import (
    bare,
    by_a_person,
    closes,
    for_every,
    for_people,
    governs,
    is_checklist,
    is_contents,
)
from .markdown import ITEM, Heading, fenced, fences, heading, headings, plain, words
from .model import Named, Pack, Prompt
from .outline import Found, Mark, Outline, grouped, parts_in

PLACES = ("header", "shared", "prompt", "checklist", "people")
FORM = "written"
# STOP on a line of its own, about what comes next: no part of a prompt
_STOP = re.compile(
    r"^\s*(?:#{1,6}\s+)?(?:>\s*)?(?:[^\w\s*_-]{1,4}\s*)?(?:\*\*|__)?[^\w\s*_-]{0,3}\s*"
    r"(?:STOP\b(?!\s+(?:conditions?|and\s+ask|if|when|criteria|the)\b)|Stop gate\b)"
)
_WHO = r"(?:person|human|owner|operator|maintainer)"
_NEXT = re.compile(
    r"\b(?:pack|phase|part|stage|next|confirm\w*|approv\w*|review\w*|"
    r"before|gate|sign[- ]?off|continue|proceed|go on)\b|"
    rf"\b(?:for|by|until|wait\w*|ask|hand|tell|call|get)\b[^.]*\b{_WHO}s?\b|\b{_WHO}s?\b\s+(?:"
    r"must|has|have|needs?|will|checks?|reads?|looks?|signs?|decides?|merges?|says?|goes|go|tests?|"
    r"runs?|walks?|tries|does|opens?)\b",
    re.I,
)
# **STOP:** if the table exists, ask the owner: the prompt's own
_OWN_STOP = re.compile(r"^\W*(?:if|when|where|whenever|should|unless|in case|as soon as|"
                       r"once)\b|^\W*and\s+(?:[\w’']+\s+){1,5}(?:if|when|whenever|unless)\b(?!.*\b(?:"
                       r"packs?|phases?)\b)|\b(?:any|every|nobody|never|whoever|anything)\b",
                       re.I)  # fmt: skip
# it names what may not begin yet
_BEFORE_WHAT = re.compile(
    r"\b(?:before|until|do not (?:start|begin|open|go)|don[’']t (?:start|begin)|not start|"
    r"prior to)\b"
    r".{0,60}\b(?:packs?|phases?|parts?|stages?|milestones?|prompts?|next one)\b",
    re.I)  # fmt: skip
# **Phase 1 — Land** (week 1), **Phase 1: Land** — what it is for
_BOLD_AND_MORE = re.compile(
    r"^\s{0,3}(\*\*|__)(.{3,120}?)\1\s*(?:\([^()]{1,60}\)|[—–:|·-]\s.*)\s*$"
)
_BLOCK = re.compile(r"(?m)^\s{0,3}(?:`{3,}|~{3,})\s*(?:text|txt|prompt|markdown|md)?\s*$")
_CHAPTERS = 5  # so many chapters before the one with the prompts make a plan of the file
# chapters that hold for every prompt where they stand below the last one
_RULES = {
    "definition of done", "out of scope", "non goals", "not in scope", "acceptance",
    "acceptance criteria", "stop conditions", "quality bar", "commit", "commit messages",
    "coding standards", "code style", "tech stack", "scope", "scope lock", "you must not",
    "security",
    "verification", "done when", "gates", "ci gates",
}  # fmt: skip
_GENERAL = re.compile(r"\b(?:overview|introduction|intro|summary|product|vision|goals?|"
                      r"scope|context|"
                      r"background|stack|standards?|architecture|glossary|decisions?|purpose|"
                      r"prompts?|setup|style)\b")  # fmt: skip


@dataclass
class Scope:
    """What the prompts below a heading have in common; the first is the whole file."""

    level: int
    title: str = ""
    number: str = ""
    ranges: list[range] = field(default_factory=list)
    at: int = -1


@dataclass
class Taken:
    """A file taken apart."""

    places: list[str]
    prompts: list[tuple[Mark, range, list[Scope]]] = field(default_factory=list)
    checklists: list[range] = field(default_factory=list)
    stops: list[tuple[int, range]] = field(default_factory=list)  # (prompts before it, its lines)
    people: list[tuple[int, str]] = field(default_factory=list)  # (index, title) of each heading
    whole: Scope = field(default_factory=lambda: Scope(0))


def take_apart(lines: list[str], found: Found, header: set[int]) -> Taken:
    """`lines` with the header blanked; `header`: its lines, by index. A line that is empty has
    the place of those around it."""
    heads = headings(lines)
    if found.kind == "bold":  # lines in bold are the prompts' headings
        heads += [Heading(m.at, 6, m.title) for m in found.marks if not heading(lines[m.at])]
    heads = sorted([*heads, *_bold_phases(lines, found.marks)], key=lambda h: h.at)
    taken = _Apart(Outline(lines, heads), found.marks).taken()
    _put(taken, sorted(header), "header")
    return taken


def _bold_phases(lines: list[str], marks: list[Mark]) -> list[Heading]:
    """`**PHASE 2 — Readers**` alone on its line over the headings of its prompts: at most one
    between two prompts, and the first above the first of them."""
    skip, found = fenced(lines), []
    for i, line in enumerate(lines):
        m = None if i in skip else outline.BOLD_LINE.match(line) or _BOLD_AND_MORE.match(line)
        if m and grouped(plain(m[2])):
            more = re.match(r"\s*[—–:|·-]", line[m.end(2) + 2 :])  # — what it is for
            whole = plain(line) if more else plain(m[2])
            found.append(Heading(i, max(m.level for m in marks), whole.rstrip(" :")))
    places = [sum(1 for m in marks if m.at < h.at) for h in found]
    fit = len(found) > 1 and not places[0] and len(set(places)) == len(places)
    return found if fit and places[-1] < len(marks) else []


def _put(out: Taken, where: range | list[int], place: str) -> None:
    for i in where:
        out.places[i] = place


def _is_stop(line: str) -> bool:
    m = _STOP.match(line)
    return bool(
        m
        and (
            m[0].lower().endswith("gate")
            or _NEXT.search(rest := line[m.end() :])
            and not (
                _OWN_STOP.search(rest)
                and not _BEFORE_WHAT.search(rest)
                and not re.search(r"(?i)\b(?:next|start|begin|open|go (?:on|to))\b", rest)
            )
            or not re.search(r"\w", line[m.end() :])
        )
    )


def _stops(h: Heading) -> bool:
    """`## Stop gate — …`, `## 3. STOP before Phase 2`."""
    return _is_stop("# " + re.sub(r"^\W*(?:\d{1,3}[.)]\s+)?", "", plain(h.title)))


def _a_pack(title: str) -> bool:
    return bool(
        re.match(r"\W*pack\b", title, re.I) and grouped(title) or outline.A_PACK.search(title)
    )


class _Apart:
    """Where each prompt ends, which headings stand over prompts, and what is left."""

    def __init__(self, out: Outline, marks: list[Mark]) -> None:
        self.out, self.marks, self.lines = out, marks, out.lines
        self.skip = fenced(out.lines)
        self.at = {m.at for m in marks}
        self.head = {h.at: h for h in out.heads}
        self.regions = [
            [h for h in out.heads if m.at < h.at < after]
            for m, after in zip(marks, [*[m.at for m in marks[1:]], len(out.lines)], strict=True)
        ]
        often: Counter[str] = Counter()
        for m, region in zip(marks, self.regions, strict=True):
            often.update({bare(h.title) for h in region if h.level <= m.level})
        half = max(2, len(marks) / 2)
        self.of_a_phase = self._of_a_phase()
        self.often = {name for name, n in often.items() if n >= half} - self.of_a_phase
        self.counted = any(outline.by_count(h.title) for region in self.regions for h in region
                           if bare(h.title) in self.often)  # fmt: skip
        everywhere: Counter[str] = Counter()
        for region in self.regions:
            everywhere.update({bare(h.title) for h in region})
        self.twice = {name for name, n in everywhere.items() if n > 1}
        self.holders = {g.at for m in marks for g in out.over[m.at]
                        if g.at not in self.at and g is not out.title}  # fmt: skip
        self.parts = [self._parts_of(n) for n in range(len(marks))]
        self.own = {at for some in self.parts for at in some}
        self.chains = self._chains()
        self.scopes: dict[int, Scope] = {}

    def _of_a_phase(self) -> set[str]:
        """The headings on the level of the prompts that only the last prompt of a phase has
        below it: `### Exit criteria` of phase 1, and of phase 2."""
        phase = [next((g.at for g in self.out.over[m.at] if g is not self.out.title
                       and g.at not in self.at and bare(g.title) not in outline.PARTS), None)
                 for m in self.marks]  # fmt: skip
        if None in phase or len(set(phase)) < 2:
            return set()
        ends = [n + 1 == len(phase) or phase[n + 1] != at for n, at in enumerate(phase)]
        where: dict[str, set[bool]] = {}
        for m, region, last in zip(self.marks, self.regions, ends, strict=True):
            for h in region:
                if h.level == m.level:
                    where.setdefault(bare(h.title), set()).add(last)
        if all(ends):  # one prompt in each: only what says so
            return {name for name in where if re.match(
                r"(?:exit|phase|gate|milestone|(?:after|at the end of|end of|closing) "
                r"(?:this |the )?(?:phase|part|pack))\b", name)}  # fmt: skip
        return {name for name, seen in where.items() if seen == {True}}

    # --- where a prompt ends

    def _parts_of(self, n: int) -> list[int]:
        """The headings of a prompt's level or above that are parts of it all the same: those
        that other prompts have as well (### Pack L9-00, and below it ## Context), or those
        with a part's name that stand between two prompts."""
        mark, high = self.marks[n], []
        clear = True  # nothing but parts up to the next prompt
        region = [h for h in self.regions[n] if h.level <= mark.level]
        always = (
            any(bare(h.title) in self.often for h in region)
            or len(self.marks) == 1
            and self._alone(mark, region)
        )
        for k, h in enumerate(region):
            name = bare(h.title)
            part = name in outline.PARTS or name in self.often
            inside = always and any(bare(g.title) in self.often for g in region[k + 1 :])
            if (grouped(h.title) and name not in self.often or _a_pack(h.title)
                    or h.at in self.holders and not (always and part)
                    or for_people(h.title) and name not in self.often and not inside
                    or always and not self.counted and outline.by_count(h.title)  # 11. Budget
                    or name in self.of_a_phase or self._of_the_pack(h, n)
                    or _stops(h)):  # fmt: skip
                clear = False
                break
            high.append((h, part))
        if always:
            last = max((k for k, (_, part) in enumerate(high) if part), default=-1)
            return [h.at for h, _ in high[: last + 1]]
        if clear and n + 1 < len(self.marks) and high and all(
                bare(h.title) in outline.PARTS for h, _ in high):  # fmt: skip
            return [h.at for h, _ in high]
        return []

    def _alone(self, mark: Mark, region: list[Heading]) -> bool:
        """The one prompt of a file, with its parts on its own level: nothing stands right below
        it, or a line or two and no part of a prompt."""
        own = [x for x in self.out.own(self.head[mark.at]) if re.search(r"\w", x)]
        names = {bare(h.title) for h in region} & outline.PARTS
        return not own and len(names) > 1 or 0 < len(own) < 4 and not parts_in(own) and bool(
            names & outline.TELLING)  # fmt: skip

    def _of_the_pack(self, h: Heading, n: int) -> bool:
        """A checklist for the whole pack or a phase; one that each prompt has is its own."""
        if not is_checklist(h.title) or bare(h.title) in self.twice:
            return False
        if re.search(r"\b(?:pack|phase|part)\b", bare(h.title)):
            return True
        mark = self.marks[n]
        after = [g for g in self.regions[n] if g.at > h.at and g.level > mark.level]
        return h.level <= mark.level or "completion" in bare(h.title) and not after

    def _end(self, n: int) -> int:
        """The line after the last one of a prompt."""
        mark, own = self.marks[n], self.parts[n]
        end = self.marks[n + 1].at if n + 1 < len(self.marks) else len(self.lines)
        last = max(own, default=-1)
        lowest = min((self.head[at].level for at in own), default=0)
        for h in self.regions[n]:
            if h.at <= last:
                continue
            closing = n == len(self.marks) - 1 and self._closes(h, mark)
            if (h.level <= max(mark.level, lowest) or h.at in self.holders or closing
                    or self._of_the_pack(h, n) or _stops(h) and h.level < 4):  # fmt: skip
                end = h.at
                break
        return self._before_a_stop(n, end)

    def _closes(self, h: Heading, mark: Mark) -> bool:
        """An appendix or how to run the pack, below the last prompt and one level lower."""
        name = bare(h.title)
        if name in self.twice or name in outline.PARTS and name not in ("references",):
            return False
        if for_people(h.title) and re.search(r"\b(?:pack|prompts|document)\b", name):
            return True
        after = [g for g in self.out.heads if g.at > h.at and g.level <= h.level]
        return h.level == mark.level + 1 and closes(h.title) and not any(
            bare(g.title) in outline.PARTS for g in after)  # fmt: skip

    def _before_a_stop(self, n: int, end: int) -> int:
        """A prompt that ends with the STOP before the next pack ends above it. A STOP in the
        middle of a prompt, or in a list, is the prompt's own: the prompt goes on below it, and
        only behind the last one of a phase or of the file there is room for a remark."""
        mark = self.marks[n]
        last = n + 1 == len(self.marks) or self.chains[n] != self.chains[n + 1]
        begins: list[int] = []  # the first line of each paragraph
        blank = True
        for i in range(mark.at + 1, end):
            text = self.lines[i].strip()
            rule = bool(re.fullmatch(r"(?:-{3,}|\*{3,}|_{3,})", text)) and i not in self.skip
            if text and not rule and (blank or _is_stop(text) and outline.BOLD_LINE.match(text)):
                begins.append(i)
            blank = not text or rule
        for k, i in enumerate(begins):
            if i in self.skip or not _is_stop(self.lines[i]):
                continue
            after = range(i + 1, end)
            if any(j in self.skip or heading(self.lines[j]) or ITEM.match(self.lines[j])
                   for j in after):  # fmt: skip
                continue
            alone = k == len(begins) - 1 and not (self.lines[i + 1 : i + 2] and i + 1 < end
                                                  and self.lines[i + 1].strip())  # fmt: skip
            if alone or last and _BEFORE_WHAT.search(self.lines[i]) and not parts_in(
                    [self.lines[j] for j in after]):  # fmt: skip
                return i
        return end

    # --- which headings stand over prompts

    def _chains(self) -> list[list[int]]:
        """Of each prompt the headings it stands under, the outermost first, without the title. A
        phase on the level of the prompts holds those that follow it."""
        flat = self._flat()
        chains: list[list[int]] = []
        for n, m in enumerate(self.marks):
            over = [g for g in reversed(self.out.over[m.at]) if g is not self.out.title]
            chain = [g.at for g in over if g.at not in self.at and g.at not in self.own]
            held = next((k for k in range(n - 1, -1, -1)
                         if {g.at for g in over} & set(self.parts[k])), None)  # fmt: skip
            if held is not None:  # its parts stand above it, and so they close its chapter
                chain = [at for at in chains[held] if self.head[at].level < m.level
                         and at not in chain] + chain  # fmt: skip
            beside = [h for h in self.out.heads if h.at < m.at and h.level <= m.level]
            for h in reversed(beside):
                if h.level < m.level and h.at not in self.own and h.at not in self.at:
                    break
                if h.at in flat and h.level == m.level:
                    chain.append(h.at)
                    break
            chains.append(chain)
        return chains

    def _flat(self) -> set[int]:
        """The phases and areas that stand on the level of their prompts."""
        found: set[int] = set()
        areas: set[int] = set()
        for n, m in enumerate(self.marks):
            before = [h for h in self.out.heads if h.level <= m.level and h.at < m.at and (
                n == 0 or h.at > self.marks[n - 1].at) and h.at not in self.own]  # fmt: skip
            same = []
            for h in reversed(before):
                if h.level < m.level:
                    break
                same.append(h)
            for h in same:
                if grouped(h.title) and h is not self.out.title and not (
                        is_checklist(h.title) or for_people(h.title)):  # fmt: skip
                    found.add(h.at)
                    break
            if same and not found and not self._said(same[0]):
                areas.add(same[0].at)
        first = {h.at for h in self.out.heads if h.at < self.marks[0].at}
        if not found and areas - first and areas & first:
            found = areas
        return found

    def _said(self, h: Heading) -> bool:
        """What a heading says of itself: no area of the work."""
        name = bare(h.title)
        return bool(h is self.out.title or name in outline.PARTS or name in _RULES
                    or outline.by_word(h.title) or by_a_person(h.title)
                    or governs(h.title) or for_people(h.title) or is_checklist(h.title)
                    or _stops(h) or _GENERAL.search(name))  # fmt: skip

    # --- what stands between two prompts

    def _scope(self, at: int) -> Scope:
        if at not in self.scopes:
            h = self.head[at]
            self.scopes[at] = Scope(h.level, h.title, _number(h.title), at=at)
        return self.scopes[at]

    def taken(self) -> Taken:
        taken = Taken([""] * len(self.lines))
        plan = self._plan()
        begin = 0
        for n in range(len(self.marks) + 1):
            stop = self.marks[n].at if n < len(self.marks) else len(self.lines)
            self._between(taken, range(begin, stop), n, plan)
            if n < len(self.marks):
                mark, end = self.marks[n], self._end(n)
                scopes = [taken.whole, *(self._scope(at) for at in self.chains[n])]
                taken.prompts.append((mark, range(mark.at + 1, end), scopes))
                _put(taken, range(mark.at, end), "prompt")
                begin = end
        return taken

    def _plan(self) -> int:
        """The level of the chapters when the prompts are one chapter of a longer plan, else 0."""
        if not self.chains[0]:
            return 0
        chapter, title = self.head[self.chains[0][0]], self.out.title
        before = [h for h in self.out.heads if h.at < chapter.at and h.level == chapter.level]
        counted = re.match(r"^\W*(\d{1,2})[.):]?\s", chapter.title)
        about = outline.PROMPTS.search(chapter.title)
        whole = title and outline.PROMPTS.search(title.title)
        named = title and len(before) > 1 and re.search(
            r"(?i)\b(?:(?:development|project|implementation|delivery|build) plan|roadmap)\b",
            title.title)  # fmt: skip
        if about and not grouped(chapter.title) and not whole and (named or
                len(before) >= _CHAPTERS or counted and int(counted[1]) > _CHAPTERS):  # fmt: skip
            return chapter.level
        return 0

    def _around(self, h: Heading, n: int) -> int | None:
        """The heading over prompts that a chapter between them stands under."""
        over = [g.at for g in self.out.over[h.at]]
        chains = [set(c) for c in self.chains]
        holders = set().union(*chains)
        if (inner := next((at for at in over if at in holders), None)) is not None:
            return inner
        for k in (n - 1, n):  # beside a phase on the level of its prompts
            if 0 <= k < len(self.chains) and self.chains[k]:
                at = self.chains[k][-1]
                if at < h.at and self.head[at].level == h.level == self.marks[k].level:
                    return at
        return None

    def _place(self, h: Heading, n: int, plan: int) -> tuple[str, Scope | None]:
        """(the place of a chapter that holds no prompts, the scope of what it says)"""
        every, around = for_every(h.title), self._around(h, n)
        scope = self._ruled(h, around) if around is not None else None
        first = next((k for k, c in enumerate(self.chains) if around is None or around in c), 0)
        name = bare(h.title)
        if n and is_checklist(h.title):
            return "checklist", None
        if n and _stops(h) or 0 < n < len(self.marks) and by_a_person(h.title):
            return "stop", None
        if plan and h.level <= plan and not every:
            return "people", None
        if governs(h.title):
            return "shared", scope
        if for_people(h.title) or n and outline.by_word(h.title):
            return "people", None
        rules = name in _RULES or re.search(
            r"^(?:the )?(?:tech(?:nology)? stack|environment|quality gates|gate stack|naming|"
            r"acceptance bar|commit)\b", name)  # fmt: skip
        return ("shared" if n <= first or rules else "people"), scope

    def _ruled(self, h: Heading, around: int) -> Scope | None:
        """What a chapter below a phase speaks for: the phase, or all that it names itself."""
        over = self.head[around]
        if not for_every(h.title):
            return self._scope(around)
        said = re.sub(r"[^a-z0-9]+", " ", h.title.lower())
        if h.level <= over.level or re.search(
                r"\b(?:whole|entire|(?:all|every) (?:packs?|phases?)|series)\b", said):  # fmt: skip
            return None
        if re.search(r"\bpack\b", said) and not _a_pack(over.title):  # ## Phase 2, in this pack
            return next((self._scope(g.at) for g in self.out.over[h.at]
                         if g is not self.out.title and _a_pack(g.title)), None)  # fmt: skip
        return self._scope(around)

    def _between(self, taken: Taken, span: range, n: int, plan: int) -> None:
        """The lines between two prompts, above the first or below the last, each to its place."""
        lines, title = self.lines, self.out.title
        zone = [h for h in self.out.heads if h.at in span]
        first = zone[0].at if zone else span.stop
        if any(line.strip() for line in lines[span.start : first]):
            where = range(span.start, first)
            if n == 0:
                _share(taken, taken.whole, where)
            elif _is_stop(next((x for x in lines[span.start : first] if x.strip()), "")):
                _put(taken, where, "checklist")
                taken.stops.append((n, where))
            else:
                _put(taken, where, "people")
        holders = {at for chain in self.chains for at in chain}
        # (level, place, scope, whether it says rules) of the chapter above
        held: tuple[int, str, Scope, bool] | None = None
        for h, after in zip(zone, [*[g.at for g in zone[1:]], span.stop], strict=False):
            whole = range(h.at, after)
            if n == 0 and is_contents(h.title):
                listed = next((i for i in whole[1:] if (line := lines[i]).strip() and not (
                    ITEM.match(line) or line[0] in " \t|")), after)  # fmt: skip
                _put(taken, range(h.at, listed), "people")
                taken.people.append((h.at, h.title))
                around = self._around(h, n)
                _share(taken, self._scope(around) if around is not None else taken.whole,
                       range(listed, after))  # fmt: skip
                held = (h.level, "people", taken.whole, False)
                continue
            if title and h.at == title.at:
                _put(taken, range(h.at, h.at + 1), "header")
                _share(taken, taken.whole, range(h.at + 1, after))
                held = None
            elif h.at in holders:
                _share(taken, self._scope(h.at), whole)
                held = None
            elif held and h.level > held[0] and not (
                    held[1] == "people" and for_every(h.title)
                    or held[1] == "shared" and not held[3] and for_people(h.title)):  # fmt: skip
                if held[1] == "shared":
                    _share(taken, held[2], whole)
                else:
                    _put(taken, whole, held[1])
                    if held[1] == "checklist":
                        self._gate(taken, whole, n)
            else:
                place, scope = self._place(h, n, plan)
                scope = scope or taken.whole
                if not (held and h.level > held[0]):
                    held = (h.level, "checklist" if place == "stop" else place, scope,
                            governs(h.title))  # fmt: skip
                if place == "shared":
                    _share(taken, scope, whole)
                elif place == "people":
                    _put(taken, whole, "people")
                    taken.people.append((h.at, h.title))
                else:
                    _put(taken, whole, "checklist")
                    if place == "stop":
                        taken.stops.append((n, whole))
                    else:
                        self._gate(taken, whole, n)

    def _gate(self, taken: Taken, whole: range, prompts: int) -> None:
        """A checklist, and the STOP that stands below it on a line of its own."""
        for i in whole[1:]:
            if i not in self.skip and not ITEM.match(self.lines[i]) and _is_stop(self.lines[i]):
                taken.stops.append((prompts, range(i, whole.stop)))
                taken.checklists.append(range(whole.start, i))
                return
        taken.checklists.append(whole)


def _number(title: str) -> str:
    """The number of a phase, for prompts that are counted anew in each."""
    m = outline.GROUPED.match(title)
    if m:
        return re.split(r"\s", m[0].strip())[-1]
    m = re.search(rf"\b(?:swarm|prompt|build)\s+pack\s+#?({outline.NUMBER})", title, re.I)
    return m[1] if m else ""


def _share(out: Taken, scope: Scope, where: range) -> None:
    _put(out, where, "shared")
    scope.ranges.append(where)


# --- the pack -------------------------------------------------------------------------------


def read(pack: Pack, text: list[str], found: Found) -> None:
    """The prompts of `found` and what stands around them, into the pack. `text`: its lines as
    they were written, without what is commented out."""
    pack.form = FORM
    taken = take_apart(pack.lines, found, pack.header)
    title = next((i for i, place in enumerate(taken.places) if place == "header" and
                  i not in pack.header), None)  # fmt: skip
    if title is not None:
        written = headings(pack.lines[title : title + 1])
        pack.title = pack.title or (written[0].title if written else "")
    for i, why in found.doubts:
        pack.problem(i + 1, why)
    for i, why in found.notes:
        pack.note(i + 1, why)
    for i, why in search.overlooked(pack.lines, found):
        pack.problem(i + 1, why)
    raw = ["" if i in pack.header else line for i, line in enumerate(text)]
    pack.context = "\n\n".join(x for x in (*pack.says, _joined(raw, taken.whole.ranges)) if x)
    pack.shared += [r for r in taken.whole.ranges]
    for mark, span, scopes in taken.prompts:
        if not heading(text[mark.at]) and re.fullmatch(r"\s*[-=]{3,}\s*", _at(text, mark.at + 1)):
            span = range(span.start + 1, span.stop)  # the line below an underlined heading
        prompt = Prompt(number=mark.number, title=mark.title, line=mark.at + 1, span=span)
        prompt.text = "\n".join(raw[span.start : span.stop]).strip("\n").rstrip()
        prompt.shared = "\n\n".join(t for s in scopes[1:] if (t := _joined(raw, s.ranges, True)))
        prompt.above = [r for s in scopes[1:] for r in s.ranges] if prompt.shared else []
        prompt.phase = " · ".join(s.title for s in scopes[1:])
        if not prompt.text.strip():
            pack.problem(mark.at + 1, f"prompt {mark.number} has no text")
        if not prompt.title:
            prompt.title = _first_words(prompt.text) or f"Prompt {mark.number}"
            pack.note(mark.at + 1, f"prompt {mark.number} has no title: “{prompt.title}”")
        pack.prompts.append(prompt)
    _numbers(pack, taken)
    _end_of(pack, taken)
    _as_told(pack, taken)
    pack.places = [_place(place, line, kept) for place, line, kept in
                   zip(taken.places, pack.raw or text, text, strict=True)]  # fmt: skip
    left = [t for _, t in taken.people]
    if left:
        shown = ", ".join(f"“{t}”" for t in left[:6])
        shown += f" and {len(left) - 6} more" if len(left) > 6 else ""
        pack.note(taken.people[0][0] + 1, f"for people, in no prompt's task: {shown}")


def _at(lines: list[str], i: int) -> str:
    return lines[i] if i < len(lines) else ""


def _place(place: str, line: str, kept: str) -> str:
    """Of a line in the file; what is commented out is nobody's task."""
    return "" if not line.strip() else place if kept.strip() else "people"


def _joined(lines: list[str], ranges: list[range], headed: bool = False) -> str:
    """The text of some ranges; a heading with nothing below it says nothing."""
    parts = ["\n".join(lines[r.start : r.stop]).strip("\n").rstrip() for r in ranges]
    said = [p for p in parts if re.search(r"\w", p)]
    if headed and all(len([x for x in p.splitlines() if x.strip()]) < 2 for p in said):
        return ""
    return "\n\n".join(said)


def _first_words(text: str) -> str:
    line = next((x for x in text.splitlines() if re.search(r"\w", x) and not x.strip().startswith(
        ("```", "~~~"))), "")  # fmt: skip
    return plain(re.sub(r"^\W+", "", line))[:80]


def _as_told(pack: Pack, taken: Taken) -> None:
    """The header says how many prompts there are. In a file of several packs it speaks of the
    first."""
    if not pack.told:
        return
    first = next((s for s in (taken.prompts[0][2] if taken.prompts else ())[1:]
                  if _a_pack(s.title) and s.at < pack.told.line - 1), None)  # fmt: skip
    here = sum(1 for _, _, scopes in taken.prompts if first is None or first in scopes)
    if int(pack.told.name) != here:
        pack.problem(pack.told.line, f"the header says {pack.told.name} prompts, {here} are here")


def _numbers(pack: Pack, taken: Taken) -> None:
    """Prompts run in the order of the file. Counted anew in each part, a number gets the
    part's in front of it: 2/1."""
    numbers = [p.number.lower() for p in pack.prompts]
    if len(set(numbers)) < len(numbers):
        areas: list[int] = []
        named = []
        for _, _, scopes in taken.prompts:
            inner = next((s for s in reversed(scopes[1:]) if s.number), None) or (
                scopes[1] if len(scopes) > 1 else None)  # fmt: skip
            if inner and inner.at not in areas:
                areas.append(inner.at)
            named.append((inner.number or str(areas.index(inner.at) + 1)) if inner else "")
        full = [f"{part}/{p.number}" if part else p.number
                for part, p in zip(named, pack.prompts, strict=True)]  # fmt: skip
        if len({f.lower() for f in full}) == len(full):
            for prompt, number in zip(pack.prompts, full, strict=True):
                prompt.number = number
            return
        seen: dict[str, int] = {}
        for prompt in pack.prompts:
            key = prompt.number.lower()
            if key in seen:
                pack.problem(prompt.line, f"prompt {prompt.number} is here a second time, first in "
                                          f"line {seen[key]}")  # fmt: skip
            seen.setdefault(key, prompt.line)
        return
    for before, prompt in zip(pack.prompts, pack.prompts[1:], strict=False):
        if outline.earlier(prompt.number, before.number):
            pack.note(prompt.line, f"prompt {prompt.number} stands below {before.number} and runs "
                                   "after it: the order of the file counts")  # fmt: skip
    for a, b, gone in outline.missing([p.number for p in pack.prompts]):
        if gone.lower() not in numbers:
            line = next(p.line for p in pack.prompts if p.number == b)
            pack.note(line, f"prompt {b} follows {a}: nothing here is called {gone}")


def _end_of(pack: Pack, taken: Taken) -> None:
    for where in taken.checklists:
        pack.checklist += _items(pack.lines, where)
    for before, where in taken.stops:
        said = plain(pack.lines[where.start].lstrip("#> "))
        rest = "\n".join(pack.lines[where.start + 1 : where.stop]).strip()
        gate = Named(f"{said}\n{rest}".strip(), where.start + 1)
        if before >= len(pack.prompts):
            pack.stop = pack.stop or gate
        else:
            pack.holds[before] = gate


def _items(lines: list[str], where: range) -> list[Named]:
    items: list[Named] = []
    for i in where:
        if m := ITEM.match(lines[i]):
            items.append(Named(m[1].strip(), i + 1))
        elif items and lines[i][:1].isspace() and lines[i].strip():
            items[-1] = Named(f"{items[-1].name} {lines[i].strip()}", items[-1].line)
    return items


# --- how many lines went where --------------------------------------------------------------


def places_of(pack: Pack) -> list[str]:
    """The place of every line of a pack, whatever its form."""
    if pack.places:
        return pack.places
    raw = pack.raw or pack.lines
    places = ["people" if line.strip() else "" for line in raw]

    def put(where: range | set[int], place: str) -> None:
        for i in where:
            if i < len(raw) and raw[i].strip():
                places[i] = place

    for span in pack.shared:
        put(span, "shared")
    for prompt in pack.prompts:
        put(range(prompt.line - 1, max(prompt.span.stop, prompt.line)), "prompt")
    if pack.checklist or pack.stop:
        first = min([c.line for c in pack.checklist[:1]] + ([pack.stop.line] if pack.stop else []))
        last = max((p.span.stop for p in pack.prompts), default=0)
        put({i for i in range(last, len(raw)) if i >= first - 1 or _names_the_end(raw[i])},
            "checklist")  # fmt: skip
    put(pack.header, "header")
    title = next((h for h in headings(pack.lines) if h.level == 1), None)
    if title and places[title.at] == "shared":
        places[title.at] = "header"
    return places


def _names_the_end(line: str) -> bool:
    h = headings([line])
    return bool(h and ("checklist" in words(h[0].title) or _is_stop(line)))


def ledger(pack: Pack) -> dict[str, int]:
    """place -> how many lines that are not empty went there; every one went somewhere."""
    count = Counter(place for place in places_of(pack) if place)
    return {place: count[place] for place in PLACES}


def told(pack: Pack) -> str:
    """The line of the check that says so."""
    raw = pack.raw or pack.lines
    count = ledger(pack)
    all_ = sum(1 for line in raw if line.strip())
    names = {"prompt": "prompts", "shared": "shared text", "people": "notes for people"}
    lost = all_ - sum(count.values())
    return (f"lines  {all_}: " + ", ".join(f"{names.get(p, p)} {count[p]}" for p in PLACES)
            + (f" — {lost} nowhere" if lost else ""))  # fmt: skip


def layout_of(pack: Pack) -> str:
    """How the prompts are written, for the person who checks the pack."""
    texts = [p.text for p in pack.prompts]
    if not texts:
        return ""

    def most(test) -> bool:
        return sum(1 for t in texts if test(t)) * 2 >= len(texts)

    if most(lambda t: _BLOCK.search(t) and _mostly_fenced(t)):
        return "each prompt in a fenced block"
    if most(lambda t: len(parts_in(t.splitlines())) > 1):
        return "prompts in named parts"
    if most(lambda t: re.search(r"(?i)\*{0,2}done when\b", t)):
        return "compact prompts"
    return "prompts in free text"


def _mostly_fenced(text: str) -> bool:
    lines = text.splitlines()
    inside = {i for a, b in fences(outline.mended(lines)[0]) for i in range(a, b + 1)}
    return len(inside) * 2 >= sum(1 for line in lines if line.strip())
