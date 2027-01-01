"""The prompts of a pack whose headings do not say `prompt`: their numbers do (lane B, row B8).

Every heading with a number belongs to a series: P1.1 and P1.2, Pack L9-00 and L9-01, A1 and A2,
Task 1.1, 3.1 and 3.2, and a line in bold that is written so. A series is what the prompts are,
the phases over them (P1 over 1.1), the steps in one (1, 2, 3 below P1.1), or a list of things a
plan speaks of (epics, stories, findings). Which of these it is shows in how they stand to each
other, in what is said below each, and in the chapter they stand in.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass

from .chapters import bare, for_people, governs, holds_the_prompts, ranked
from .markdown import Heading, fenced, plain
from .outline import (
    BOLD_LINE,
    BY_TASK,
    PARTS,
    PROMPTS,
    TELLING,
    THINGS,
    Found,
    Mark,
    Outline,
    Split,
    by_count,
    by_id,
    by_p,
    by_pack,
    by_word,
    digits_of,
    grouped,
    like_a_prompt,
    numbered,
    pack_title,
    parts_in,
    shape,
    split,
)

BOLD = 7  # the level of a line in bold: below every heading
# what a phase says of itself as well
_SOFT = {
    "goal", "goals", "context", "why", "purpose", "depends on", "dependencies", "exit criteria",
    "scope", "constraints", "rules", "out of scope", "deliverables", "summary", "gates",
}  # fmt: skip
_RANKS = {"bold": 4, "number": 3, "pack": 3, "id": 3, "task": 2, "step": 1, "count": 0}


@dataclass(frozen=True)
class One:
    """A heading with a number."""

    head: Heading
    said: Split
    kind: str
    series: tuple
    inside: bool  # in a chapter that says it holds the prompts

    @property
    def number(self) -> str:
        return self.said[0]


def find(lines: list[str], title: str = "") -> Found | None:
    """No heading says `prompt`: what the numbers say, or the chapter they stand in."""
    out = Outline(lines, _with_bold(lines))
    every = _candidates(out)
    doubts: list[tuple[int, str]] = []
    every = _on_their_level(out, every, doubts)
    fit = _fit(out, every, title)
    best = max(fit, key=lambda f: f[0]) if fit else None
    if not best or not best[0][0]:  # none in the chapter of the prompts
        placed = _by_place(out)
        if placed and (not best or placed[0]):
            return placed[1]
    if not best:
        return None
    some = best[1]
    if (h := _the_chapter(out)) and not some[0].inside:
        doubts.append((some[0].head.at, f"“{h.title}” holds no heading that names a prompt, and "
                                        f"“{some[0].head.title}” stands elsewhere: which are the "
                                        "prompts? (## Prompt 1 — … names one)"))  # fmt: skip
    if some[0].kind not in ("count", "task", "step"):
        some = _with_the_others(out, some, [s for _, s in fit if s is not best[1]])
    at = {one.head.at for one in some}
    first, last = min(at), max(_end(out, one) for one in some)
    found = Found(kind=some[0].kind)
    found.doubts = [(i, why) for i, why in doubts if first <= i <= last and i in at]
    if some[0].kind == "count" and (left := [x.head.title for x in every if x not in some and (
            x.series == some[0].series)]):  # fmt: skip
        shown = ", ".join(f"“{t}”" for t in left[:5]) + (" …" if len(left) > 5 else "")
        found.notes.append((first, f"counted like the prompts, and none of them: {shown}"))
    if some[0].kind == "count":
        found.doubts += _unlike(out, some)
    found.marks = [Mark(one.head.at, min(one.head.level, 6), one.number, one.said[1],
                        "count" if one.kind == "step" else one.kind)
                   for one in sorted(some, key=lambda one: one.head.at)]  # fmt: skip
    return _with_the_missing(out, _nested(out, found))


def _with_the_missing(out: Outline, found: Found) -> Found:
    """7.2 a level too low, between 7.1 and 7.3, or behind the last: it would run as a part of
    7.1, so a person says what it is."""
    have = {m.number.lower() for m in found.marks}
    series, told = {shape(m.number) for m in found.marks}, {i for i, _ in found.notes}
    for h in out.rest:
        x = by_count(h.title) or by_p(h.title, loose=True) or by_id(h.title)
        above = [m for m in found.marks if m.at < h.at]
        if not x or not above or h.at in told or x[0].lower() in have or (
                shape(x[0]) not in series or not _pieces(x[0]) > 1):  # fmt: skip
            continue
        a, b = digits_of(above[-1].number), digits_of(x[0])
        if a and b and (a[0], a[2], a[1] + 1) == (b[0], b[2], b[1]):
            found.doubts.append((h.at, f"“{h.title}” is numbered like the prompt after "
                                       f"{above[-1].number} and does not stand on their level: "
                                       "does it begin a prompt?"))  # fmt: skip
            have.add(x[0].lower())
    return found


def _end(out: Outline, one: One) -> int:
    return out.end(one.head)


def _with_bold(lines: list[str]) -> list[Heading]:
    """The headings, and the lines in bold that name a prompt: **Prompt 3 — …**, **P17.1 — …**"""
    out = Outline(lines)
    skip, more = fenced(lines), []
    for i, line in enumerate(lines):
        m = None if i in skip else BOLD_LINE.match(line)
        if not m or grouped(said := plain(m[2])) and not by_pack(said):
            continue
        x = by_word(said) or by_p(said) or by_id(said) or by_pack(said)
        if x and x[2]:
            more.append(Heading(i, BOLD, said))
    return sorted([*out.heads, *more], key=lambda h: h.at)


def _candidates(out: Outline) -> list[One]:
    chapters = [h for h in out.rest if PROMPTS.search(h.title) and h.level < BOLD
                and (not for_people(h.title) or holds_the_prompts(h.title))]  # fmt: skip
    level = min((h.level for h in chapters), default=0)
    chapters = [h for h in chapters if h.level == level]
    found = []
    for h in out.rest:
        if h in chapters or ranked(out, h):
            continue
        inside = any(c.at < h.at for c in chapters) and not _left(out, h, chapters)
        kind, x, more = "", None, ()
        if h.level == BOLD:
            kind, x = "bold", (by_word(h.title) or by_p(h.title) or by_id(h.title)
                               or by_pack(h.title))  # fmt: skip
            more = ("word",) if by_word(h.title) else ()
        elif x := by_p(h.title, loose=True):
            kind, more = "number", ("P",)
        elif (x := by_pack(h.title)) and (
                any(c.at < h.at for c in chapters) or _of_a_plan(x[0])):  # fmt: skip
            kind = "pack"
        elif (m := BY_TASK.match(h.title)) and (x := split(m)) and x[2]:
            word = m["word"].lower()
            kind, more = "step" if word == "step" else "task", (word, h.level)
        elif grouped(h.title):
            continue
        elif x := by_id(h.title, loose=True):
            kind = "id"
        elif (x := by_count(h.title)) and bare(x[1]) not in PARTS:
            kind, more = "count", (h.level,)
        if x and kind:
            same = () if kind in ("task", "step") or "word" in more else (shape(x[0]),)
            found.append(One(h, x, kind, (inside, kind, *more, *same), inside))
    return found


def _of_a_plan(number: str) -> bool:
    """`Pack L9-00` is one step of a lane, and a prompt whatever stands above it; `Pack 2` and
    `Pack LUMEN-04` hold prompts."""
    return bool(re.fullmatch(r"[A-Za-z]{1,2}\d{1,2}-\d{1,3}[a-z]?", number))


def _left(out: Outline, h: Heading, chapters: list[Heading]) -> bool:
    """Whether another chapter of the plan has begun since: 11 after 10. The sections of a
    prompt may stand on the level of its chapter, and they have no number."""
    chapter = next((c for c in reversed(chapters) if c.at < h.at), None)
    if not chapter:
        return False
    since = [g for g in out.heads if chapter.at < g.at <= h.at and g.level <= chapter.level]
    counted = by_count(chapter.title)
    return any(by_count(g.title) if counted else out.over[h.at] and g in out.over[h.at]
               and bare(g.title) not in PARTS for g in since)  # fmt: skip


# --- who stands over whom -----------------------------------------------------------------


def _on_their_level(out: Outline, every: list[One], doubts: list[tuple[int, str]]) -> list[One]:
    """Without the phases over the prompts, and without the steps in them."""
    gone: set[int] = set()
    for one in every:
        if one.head.at in gone:
            continue
        below = [x for x in every if x.series != one.series and x.head.at not in gone
                 and one.head.at < x.head.at < out.end(one.head)]  # fmt: skip
        near = [x for x in below if not any(y.head.at < x.head.at < out.end(y.head)
                                            for y in below if y is not x)]  # fmt: skip
        if not near:
            continue
        phase = _is_phase(out, one, near)
        if phase is None:
            shown = " and ".join(x.head.title for x in near[:2])
            doubts.append((one.head.at, f"“{one.head.title}” holds “{shown}”: is it the prompt, or "
                                        f"are they? (## Prompt {near[0].number} — … names "
                                        f"one)"))  # fmt: skip
        if phase:
            gone.add(one.head.at)
        else:
            gone.update(x.head.at for x in below)
    return [one for one in every if one.head.at not in gone]


def _pieces(number: str) -> int:
    return len(re.findall(r"\d+|(?<=[-_.])[A-Za-z]", number))


def _bare_number(number: str) -> str:
    return re.sub(r"^P-?(?=\d)", "", number.upper())


def _is_phase(out: Outline, one: One, near: list[One]) -> bool | None:
    """Whether a numbered heading is the phase over other numbered ones. None: it cannot be told."""
    text = out.own(one.head)
    said = any(re.search(r"\w", line) for line in text)
    deeper = all(re.match(rf"(?:{re.escape(_bare_number(one.number))}|"
                          rf"{re.search(r'[0-9]+', one.number)[0]})[-_.]",  # type: ignore[index]
                          _bare_number(x.number), re.I) or x.number.upper().startswith(
                          one.number.upper() + ".") for x in near)  # fmt: skip
    if len(near) == 1 and (
            _bare_number(near[0].number) == _bare_number(one.number)  # **Prompt 1.1** in ### P1.1
            or not (like_a_prompt(out.body(near[0].head)) or deeper and not said)):  # fmt: skip
        return False
    if near[0].kind == "step" and one.kind != "number":
        return False
    own = parts_in(text) & TELLING - _SOFT
    like = all(like_a_prompt(out.body(x.head)) for x in near)
    if own:
        return like and near[0].kind in ("number", "pack", "id", "bold")
    if near[0].kind in ("number", "pack", "id", "bold"):
        return True
    if _pieces(one.number) > 1 and not (deeper and like):  # 1, 2, 3 in P1.1 are its steps
        return False
    if like:
        return True
    if not deeper and near[0].kind != "task":
        return False
    return None if said else near[0].kind != "step"


# --- which series the prompts are -------------------------------------------------------------


def _fit(out: Outline, every: list[One], title: str) -> list[tuple[tuple, list[One]]]:
    """(how well it fits, the series) of each that may be the prompts."""
    pack = pack_title(out.heads, title)
    series: dict[tuple, list[One]] = {}
    for one in every:
        series.setdefault(one.series, []).append(one)
    fit = []

    def said(one: One) -> list[str]:
        """What stands below it. Its sections may stand a level above it."""
        body, n = out.body(one.head), out.index[one.head.at] + 1
        after = out.heads[n : n + 1]
        if any(re.search(r"\w", line) for line in body) or not after or (
                bare(after[0].title) not in PARTS):  # fmt: skip
            return body
        ends = [x.head.at for x in series[one.series] if x.head.at > one.head.at]
        return out.lines[one.head.at + 1 : min(ends, default=len(out.lines))]

    for some in series.values():
        kind, inside = some[0].kind, some[0].inside
        if kind in ("count", "task", "step"):
            if not pack and not inside:
                continue
            if not (some := _of_level(out, some)):
                continue
        like = [one for one in some if like_a_prompt(said(one))]
        most = len(like) * 2 >= len(some)
        parts = sum(len(parts_in(said(one))) for one in some) / len(some)
        things = kind != "pack" and bool(THINGS.match(some[0].number)) and not (
            most and parts >= 3 or all(_in_a_lane(out, one) for one in some))  # fmt: skip
        alone = len(some) > 1 and _alone(out, [one.head for one in some])
        if kind in ("number", "pack", "id"):
            if things and not most or not (most or inside or pack or alone):
                continue
            if kind == "id" and not (pack or inside or alone) and (parts < 2 or len(some) < 2):
                continue
            if not any(one.said[2] for one in some) and not (  # ### L01 Schema: no dash
                    len(some) > 1 and (most or inside)):  # fmt: skip
                continue
        if kind == "bold" and "word" not in some[0].series and (
                things or len(some) < 2 or not (most or inside or pack)):  # fmt: skip
            continue
        fit.append(((inside and (most or not things), not things, most, _RANKS[kind], parts,
                     len(some)), some))  # fmt: skip
    return fit


def _in_a_lane(out: Outline, one: One) -> bool:
    """A1 below `Lane A`, R2 below `Workstream R`: the letter is the lane's."""
    letters = re.match(r"[A-Za-z]+", one.number)
    return bool(letters) and any(re.search(rf"\b{letters[0]}\b", h.title)  # type: ignore[index]
                                 for h in out.over[one.head.at] if grouped(h.title))  # fmt: skip


def _with_the_others(out: Outline, best: list[One], rest: list[list[One]]) -> list[One]:
    """DB1, API1, AUTH1: series of their own on the level of the others."""
    levels = {one.head.level for one in best}
    grown = list(best)
    for some in rest:
        if some[0].kind in ("count", "task", "step") or some[0].inside != best[0].inside:
            continue
        for one in some:
            if one.head.level in levels and like_a_prompt(out.body(one.head)) and (
                    not THINGS.match(one.number) or _in_a_lane(out, one)
                    or len(parts_in(out.body(one.head))) > 2) and not any(
                    b.head.at < one.head.at < out.end(b.head) for b in best):  # fmt: skip
                grown.append(one)
    return grown


def _alone(out: Outline, heads: list[Heading]) -> bool:
    """Whether no other heading stands on the level of these, or above, but the title."""
    level = max(h.level for h in heads)
    return all(h in heads for h in out.rest if h.level <= level)


def _of_level(out: Outline, some: list[One]) -> list[One]:
    """Tasks and counted headings. Of the chapters 1 to 9 the prompts are those that have what a
    prompt has."""
    level = min(one.head.level for one in some)
    some = [one for one in some if one.head.level == level]
    like = [n for n, one in enumerate(some) if like_a_prompt(out.body(one.head))]
    if some[0].inside:
        parents = {tuple(h.at for h in out.over[one.head.at][:1]) for one in some}
        whole = {h.at for h in out.rest if h.level == level
                 and tuple(g.at for g in out.over[h.at][:1]) in parents}  # fmt: skip
        if whole == {one.head.at for one in some}:
            return some
    if some[0].kind != "count":
        return some if len(like) > 1 and len(like) * 2 >= len(some) else []
    if len(like) < 2:
        return []
    run = some[like[0] : like[-1] + 1]
    if len(run) < len(some) * 0.4 and len(like) < 3 or len(like) * 2 < len(run):
        return []
    return run


def _unlike(out: Outline, some: list[One]) -> list[tuple[int, str]]:
    like = [like_a_prompt(out.body(one.head)) for one in some]
    if sum(like) * 2 < len(some):
        return []
    return [(one.head.at, f"“{one.head.title}” stands between two prompts and has nothing a prompt "
                          "has: is it one? (## Prompt 1 — … names one)")
            for one, is_one in zip(some, like, strict=True) if not is_one]  # fmt: skip


def _nested(out: Outline, found: Found) -> Found:
    """Of one series: a number in a prompt that goes on with the prompt's own is a part of it."""
    marks, drop = found.marks, set()
    heads = {h.at: h for h in out.heads}
    for m in marks:
        under = {h.at for h in out.below(heads[m.at], [heads[x.at] for x in marks])}
        below = [x for x in marks if x.at in under]
        parts = [x for x in below if re.match(rf"{re.escape(m.number)}[-_.]\w", x.number, re.I)
                 or x.number.lower() == m.number.lower()]  # fmt: skip
        for x in parts:
            drop.add(x.at)
            found.notes.append((x.at, f"“{heads[x.at].title}” is a part of prompt {m.number}"))
    found.marks = [m for m in marks if m.at not in drop]
    return found


# --- the chapter that holds them ------------------------------------------------------------


def _by_place(out: Outline) -> tuple[bool, Found] | None:
    """(whether they have what a prompt has, the headings) in the chapter `Prompts`, where they
    have no number. A heading that only holds others is an area of the work."""
    for h in out.rest:
        if h.level == BOLD or not holds_the_prompts(h.title):
            continue
        below = list(_leaves(out, h))
        inner = {g.level for g in below}
        if len(inner) == 1 and any(bare(g.title) in PARTS and g.level < min(inner)
                                   for g in out.rest if g.at > h.at):  # fmt: skip
            # the sections of the prompts stand above them, and close the chapter
            below = [g for g in out.rest if g.at > h.at and g.level in inner
                     and not _left(out, g, [h]) and bare(g.title) not in PARTS]  # fmt: skip
        if below and not any(for_people(g.title) or governs(g.title) or numbered(g.title)
                             or by_count(g.title) for g in below):  # fmt: skip
            like = sum(like_a_prompt(out.body(g)) for g in below) * 2 >= len(below)
            return like, Found([Mark(g.at, g.level, str(n), g.title, "place")
                                for n, g in enumerate(below, 1)], "place")  # fmt: skip
    return None


def _the_chapter(out: Outline) -> Heading | None:
    """A chapter `Prompts` in which something is said."""
    return next((h for h in out.rest if h.level < BOLD and holds_the_prompts(h.title)
                 and sum(1 for line in out.body(h) if line.strip()) > 8), None)  # fmt: skip


def _leaves(out: Outline, h: Heading) -> Iterable[Heading]:
    for g in out.below(h, out.rest):
        if out.over[g.at][0] is not h or g.level == BOLD:
            continue
        inner = [x for x in out.below(g, out.rest) if out.over[x.at][0] is g and x.level < BOLD]
        own = out.own(g)
        if inner and not like_a_prompt(own) and not any(bare(x.title) in PARTS for x in inner) and (
                grouped(g.title) or any(like_a_prompt(out.body(x)) for x in inner)):  # fmt: skip
            yield from _leaves(out, g)
        else:
            yield g
