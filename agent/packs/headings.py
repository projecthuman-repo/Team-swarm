"""Which headings of a file name prompts, on whatever level they stand (lane B, row B8).

A prompt is named by the word (`## Prompt 04-A — …`, `### PROMPT-L01 — …`) or by a number of
the forms packs are written with (`## P1.1 — …`, `### Pack L9-00 — …` in a chapter of prompts,
`### L01 — …` under a pack's title). The number is kept whole, with its letters and its prefix.
The title of the file is none, nor is a phase, a part, an audit, a how-to, a decision, a closing
note or a heading in a fence. The outline of the file tells a phase from a prompt: a numbered
heading that stands over the prompts is the phase, whatever its number looks like. What looks
like a prompt and was not taken for one is told, so that none is lost in silence.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

from . import series
from .chapters import bare, for_people, governs, is_checklist, is_template, not_to_run, ranked
from .markdown import Heading, fences, heading, open_fence, plain, words
from .outline import (
    BOLD_LINE,
    BY_TASK,
    BY_TITLE,
    MARKDOWN,
    NO_SPACE,
    NUMBER,
    PARTS,
    RANGE,
    THINGS,
    Found,
    Mark,
    Outline,
    Split,
    by_count,
    by_id,
    by_p,
    by_word,
    by_word_for,
    by_word_late,
    digits_of,
    grouped,
    like_a_prompt,
    missing,
    numbered,
    parts_in,
    shape,
    split,
)

Named_ = tuple[Heading, Split]
_ANY = ("N", "X", "NN", "XX")  # ## Prompt N — Title
_NO_NUMBER = re.compile(r"^[^\w]{0,12}(?:the )?(?:[\w-]+ ){1,2}prompt\W*(?:\([^()]*\))?$", re.I)


def find(lines: list[str], title: str = "") -> Found:
    """The headings of `lines` that name prompts. `title`: that of the header."""
    out = Outline(lines)
    found = _by_the_word(out)
    if not found.marks:
        found = series.find(lines, title) or Found()
    if found.marks:
        found.notes += _others(out, found)
        found.marks, again = _no_index(out, found.marks)
        found.notes += again
    return found


# --- by the word ------------------------------------------------------------------------------


def _mark(h: Heading, x: Split, kind: str) -> Mark:
    return Mark(h.at, h.level, x[0], x[1], kind)


def _by_the_word(out: Outline) -> Found:
    """The word names them. A number alone names one beside them when it is of their series."""
    found = Found(kind="word")
    named = [(h, x) for h in out.rest if (x := by_word(h.title))]
    late = [(h, x) for h in out.rest if not by_word(h.title) and (x := by_word_late(h.title))
            and not for_people(h.title)]  # fmt: skip
    free = [(h, m) for h in out.rest if not by_word(h.title) and (m := BY_TITLE.match(h.title))]
    if not named:
        named, late = late, []
    if not named and not free:
        named = [(h, x) for h in out.rest if (x := by_word_for(h.title))]
    if not named:
        free = [(h, m) for h, m in free if not out.below(h, [g for g, _ in free])]
        found.marks = [Mark(h.at, h.level, str(n), m["rest"].strip(), "title")
                       for n, (h, m) in enumerate(free, 1)]  # fmt: skip
        return found
    named = _to_run(out, _without_ranges(out, named, found), found)
    if not any(x[2] for _, x in named):  # ## Prompt 1 Shelf: that is how this file writes them
        named = [(h, (x[0], x[1], True)) for h, x in named]
    parted = {x[0].lower() for _, x in named if x[2]}
    taken: list[Named_] = []
    for h, x in named:
        above = _inside(out, h, taken)
        if not x[2] and x[0].lower() in parted:  # Prompt 3 acceptance notes, beside Prompt 3 — …
            found.notes.append((h.at, f"“{h.title}” speaks of prompt {x[0]} and begins none"))
        elif above is None or _in_its_place(out, h, x, named, above, found):
            taken.append((h, x))
    taken = _without_holders(out, taken, found)
    taken += _named_late(out, taken, late, found)
    taken += _of_their_series(out, taken, found)
    taken.sort(key=lambda t: t[0].at)
    found.marks = [_mark(h, x, "word") for h, x in taken]
    for h, m in free:  # Prompt — Clean up, Final prompt: it gets the next number
        if any(t.level == h.level for t, _ in taken) and _inside(out, h, taken) is None:
            found.marks.append(Mark(h.at, h.level, "", m["rest"].strip(), "title"))
    found.marks.sort(key=lambda m: m.at)
    _counted_on(found)
    for h in out.rest:  # ## Kickoff prompt, ## Verification prompt
        if _NO_NUMBER.match(h.title) and any(h.level == t.level for t, _ in taken) and not (
                any(m.at == h.at for m in found.marks) or for_people(h.title)) and (
                like_a_prompt(out.body(h))):  # fmt: skip
            found.notes.append((h.at, f"“{h.title}” has no number: it is not run as a prompt of "
                                      "its own (## Prompt 0 — … makes it one)"))  # fmt: skip
    return found


def _to_run(out: Outline, named: list[Named_], found: Found) -> list[Named_]:
    """Without a template of a prompt, and without those that say they are not to be run."""
    counted = any(re.search(r"\d", x[0]) for _, x in named)
    kept, dropped = [], []
    if counted and not any(re.fullmatch(r"[A-Z]+", x[0]) and x[0] not in _ANY for _, x in named):
        found.notes += [(h.at, f"“{h.title}” is a template: it begins no prompt")
                        for h, x in named if x[0] in _ANY]  # fmt: skip
        named = [(h, x) for h, x in named if x[0] not in _ANY]
    for h, x in named:
        over = [g.title for g in out.over[h.at] if g is not out.title]
        if any(is_template(t) for t in over):
            dropped.append((h.at, f"“{h.title}” stands in a template or an example: it begins no "
                                  "prompt"))  # fmt: skip
        elif not_to_run(h.title) or any(
                not_to_run(t, whole=True) and not grouped(t) for t in over):  # fmt: skip
            dropped.append((h.at, f"“{h.title}” is not to be run, as it says itself: no prompt"))
        else:
            kept.append((h, x))
    if not kept:
        return named
    found.notes += dropped
    return kept


def _without_ranges(out: Outline, named: list[Named_], found: Found) -> list[Named_]:
    """`Prompt 1–2 — Foundations` over prompt 1 and prompt 2 is the phase of both."""
    kept = []
    for h, x in named:
        m = RANGE.match(h.title)
        below = {y[0].lower() for g, y in named if g in out.below(h, [g])}
        if m and m["first"].lower() in below:
            found.notes.append((h.at, f"“{h.title}” holds these prompts and is none itself"))
        elif m and m["last"].lower() != x[0].lower() and "–" in m[0] and re.match(
                r"\d", m["last"]) and not (  # Prompt 3 – 5 kinds of fish
                " – " in m[0] and re.match(r"\s+[a-z]", h.title[m.end() :])):  # fmt: skip
            found.doubts.append((h.at, f"“{h.title}” names a range of prompts and holds none of "
                                       "them: which are they? (## Prompt "
                                       f"{m['first']} — … names one)"))  # fmt: skip
            kept.append((h, x))
        else:
            kept.append((h, x))
    return kept


def _named_late(out: Outline, taken: list[Named_], late: list[Named_],
                found: Found) -> list[Named_]:  # fmt: skip
    """`Shop (web) — Prompt 2 — Page` between prompt 1 and prompt 3 begins prompt 2; `Notes —
    Prompt 1` begins none."""
    more: list[Named_] = []
    have = {x[0].lower() for _, x in taken}
    levels = {h.level for h, _ in taken}
    for h, x in late:
        if x[0].lower() in have or _inside(out, h, taken):
            found.notes.append((h.at, f"“{h.title}” speaks of prompt {x[0]} and begins none"))
        elif h.level in levels and _next_to(taken, h, x[0]):
            more.append((h, x))
        else:
            found.doubts.append((h.at, f"“{h.title}”: does it begin prompt {x[0]}? (## Prompt "
                                       f"{x[0]} — … if it does)"))  # fmt: skip
    return more


def _next_to(taken: list[Named_], h: Heading, number: str) -> bool:
    """Whether a number is the next of the prompt above it, or the one before that below."""
    before = [digits_of(x[0]) for g, x in taken if g.at < h.at][-1:]
    after = [digits_of(x[0]) for g, x in taken if g.at > h.at][:1]
    n = digits_of(number)
    return bool(n) and (
        any(d and (d[0], d[2]) == (n[0], n[2]) and n[1] == d[1] + 1 for d in before)
        or any(d and (d[0], d[2]) == (n[0], n[2]) and n[1] == d[1] - 1 for d in after))  # fmt: skip


def _counted_on(found: Found) -> None:
    have = {m.number.lower() for m in found.marks}
    for n, m in enumerate(found.marks):
        if m.number:
            continue
        before = next((x.number for x in reversed(found.marks[:n]) if x.number), "0")
        d = digits_of(before)
        number = f"{before}-{n + 1}"
        if d:
            width = len(before) - len(d[0])
            number = before[: len(before) - width] + (
                str(d[1] + 1).zfill(width) if d[2] == "9" else chr(64 + d[1] + 1))  # fmt: skip
        while number.lower() in have:
            number += "b"
        have.add(number.lower())
        found.marks[n] = Mark(m.at, m.level, number, m.title, m.kind)
        found.notes.append((m.at, f"“{m.title or 'this prompt'}” has no number: it is prompt "
                                  f"{number} here"))  # fmt: skip


def _inside(out: Outline, h: Heading, taken: list[Named_]) -> Named_ | None:
    """The prompt a heading stands in: one above it on a higher level, with no phase between."""
    over = {g.at for g in out.over[h.at]}
    holder = next((t for t in reversed(taken) if t[0].at in over), None)
    if holder and any(holder[0].at < g.at and grouped(g.title) for g in out.over[h.at]):
        return None
    return holder


def _in_its_place(out: Outline, h: Heading, x: Split, named: list[Named_], above: Named_,
                  found: Found) -> bool:  # fmt: skip
    """Whether a heading in a prompt that names a prompt begins one of its own: it does when
    its number is nowhere else; `Prompt 1 — what it left for you` in prompt 2 does not."""
    number = x[0].lower()
    elsewhere = [g for g, y in named if y[0].lower() == number and g is not h]
    if elsewhere or not x[2] or number == above[1][0].lower():
        found.notes.append((h.at, f"“{h.title}” in prompt {above[1][0]} speaks of prompt {x[0]} "
                                  "and begins none"))  # fmt: skip
        return False
    before = next((y[0] for g, y in reversed(named) if g.at < h.at), "")
    a, b = digits_of(before), digits_of(x[0])
    follows = a and b and a[0] == b[0] and a[2] == b[2] and b[1] == a[1] + 1
    if follows or number.startswith(above[1][0].lower()) or like_a_prompt(out.body(h)):
        return True
    found.doubts.append((h.at, f"“{h.title}” stands in prompt {above[1][0]} and is not the next "
                               "one: does it begin a prompt? (on the level of the others if it "
                               "does, without the number if it does not)"))  # fmt: skip
    return False


def _without_holders(out: Outline, taken: list[Named_], found: Found) -> list[Named_]:
    """`Prompt 2` over 2.1 and 2.2 with no words of its own is their heading."""
    kept = []
    for h, x in taken:
        parts = [g for g, y in taken if g is not h and g in out.below(h, [g])
                 and re.match(rf"{re.escape(x[0])}[-_.]\w", y[0], re.I)]  # fmt: skip
        if len(parts) > 1 and not any(re.search(r"\w", line) for line in out.own(h)):
            found.notes.append((h.at, f"“{h.title}” holds {len(parts)} prompts and is none itself"))
        else:
            kept.append((h, x))
    return kept


def _of_their_series(out: Outline, taken: list[Named_], found: Found) -> list[Named_]:
    """`### L03 — …` beside `### PROMPT-L02 — …`; no decision D1, no question Q2, no phase P1."""
    shapes = {shape(x[0]) for _, x in taken}
    shapes |= {f"P{one}" for one in shapes if one[:1] == "9"}  # P2.1 after Prompt 1.2
    levels = {h.level for h, _ in taken}
    have = {re.sub(r"^p-?(?=\d)", "", x[0].lower()) for _, x in taken}
    marks = [h for h, _ in taken]
    parents = {out.over[h.at][0].at if out.over[h.at] else -1 for h in marks}
    more: list[Named_] = []
    for h in out.rest:
        if by_word(h.title) or h in marks:
            continue
        x = by_p(h.title) or by_id(h.title)
        if not x and (_a_task(h.title) or by_count(h.title)):
            x = _beside(out, h, taken, found)
        if not x or h in marks or grouped(h.title) or out.below(h, marks) or ranked(out, h):
            continue
        if _inside(out, h, taken) or re.sub(r"^p-?(?=\d)", "", x[0].lower()) in have:
            continue
        like = like_a_prompt(out.body(h))
        over = out.over[h.at][0] if out.over[h.at] else None
        beside = h.level in levels and ((over.at if over else -1) in parents or bool(
            over and grouped(over.title) and any(  # in Pack 2, and the others in Pack 1
                g.at in parents and g.level == over.level and grouped(g.title)
                for g in out.heads)))  # fmt: skip
        if shape(x[0]) in shapes and (like or beside):
            more.append((h, x))
        elif beside and like and not THINGS.match(x[0]):
            found.doubts.append((h.at, f"“{h.title}” stands among the prompts and is not called "
                                       f"one: is it one? (## Prompt {x[0]} — … if it "
                                       f"is)"))  # fmt: skip
    return more


# ## 1. Metadata: what stands below is the pack's header
HEADER = re.compile(r"^(?:(?:fixed|pack) )*(?:metadata|header|front matter|info|facts|data)"
                    r"(?: header| block)?$")  # fmt: skip


def _a_task(title: str) -> bool:
    return bool((m := BY_TASK.match(title)) and split(m))


def _beside(out: Outline, h: Heading, taken: list[Named_], found: Found) -> None:
    """`## Task 1 — …` or `## 1. …` on the level of `## Prompt 2 — …`, with all that a prompt
    has: a person says whether it is one."""
    levels = {(g.level, out.over[g.at][0].at if out.over[g.at] else -1) for g, _ in taken}
    here = (h.level, out.over[h.at][0].at if out.over[h.at] else -1)
    if here in levels and len(parts_in(out.body(h))) > 2 and not (
            for_people(h.title) or governs(h.title) or is_checklist(h.title)
            or bare(h.title) in PARTS or HEADER.search(bare(h.title))):  # fmt: skip
        found.doubts.append((h.at, f"“{h.title}” stands among the prompts and is not called one: "
                                   "is it one? (## Prompt 1 — … if it is)"))  # fmt: skip


def _no_index(out: Outline, marks: list[Mark]) -> tuple[list[Mark], list[tuple[int, str]]]:
    """Without the headings of an overview, which names the prompts a second time."""
    if len({m.number.lower() for m in marks}) == len(marks):
        return marks, []
    areas: dict[int, list[Mark]] = {}
    for m in marks:
        over = [h for h in out.over.get(m.at, []) if h is not out.title]
        areas.setdefault(over[0].at if over else -1, []).append(m)
    ends = dict(
        zip([m.at for m in marks], [*[m.at for m in marks[1:]], len(out.lines)], strict=True)
    )
    said = {m.at: sum(1 for x in out.lines[m.at + 1 : ends[m.at]] if x.strip()) for m in marks}
    like = {m.at: like_a_prompt(out.lines[m.at + 1 : ends[m.at]]) for m in marks}
    heads = {h.at: h.title for h in out.heads}
    drop: dict[int, str] = {}
    for at, some in areas.items():
        others = {m.number.lower(): m for a, more in areas.items() if a != at
                  for m in more if m.at not in drop}  # fmt: skip
        twins = [t for m in some if (t := others.get(m.number.lower()))]
        if len(twins) < len(some):
            continue
        pairs = list(zip(some, twins, strict=True))
        title = heads.get(at, "")
        same = all(words(m.title) == words(t.title) for m, t in pairs)
        short = all(said[m.at] < min(4, said[t.at]) for m, t in pairs)
        told = not any(like[m.at] for m in some) and all(like[t.at] for t in twins)
        if (same or not grouped(title)) and (for_people(title) or told) or same and short:
            drop |= {m.at: f"“{heads.get(m.at, m.title)}” stands in an overview: it begins "
                           f"no prompt"
                     for m in some}  # fmt: skip
    return [m for m in marks if m.at not in drop], sorted(drop.items())


def _others(out: Outline, found: Found) -> list[tuple[int, str]]:
    """What is numbered as well and was not taken: one note for all of them."""
    at = {m.at for m in found.marks} | {i for i, _ in (*found.notes, *found.doubts)}
    marks = [h for h in out.heads if h.at in at]
    left = [h for h in out.rest if h.at not in at and numbered(h.title) and not grouped(h.title)
            and not out.below(h, marks) and not any(h in out.below(m,
            [h]) for m in marks)]  # fmt: skip
    if not left:
        return []
    shown = ", ".join(f"“{h.title}”" for h in left[:5]) + (f" and {len(left) - 5} more"
                                                           if len(left) > 5 else "")  # fmt: skip
    return [(left[0].at, f"numbered, and no prompt: {shown}")]


def _next_after(last: tuple[str, int, str], number: str) -> bool:
    d = digits_of(number)
    return bool(d and d[0] == last[0] and d[1] == last[1] + 1)


def _name_in(line: str, kind: str) -> Split | None:
    """The prompt that a line would begin were it a heading: ##Prompt 3 — …, **Prompt 3 — …**"""
    m = NO_SPACE.match(line) or BOLD_LINE.match(line)
    if m:
        x = by_word(plain(m[m.lastindex or 1]))
        return x if x and (x[2] or line.lstrip().startswith("#")) else None
    return None


def overlooked(lines: list[str], found: Found) -> Iterable[tuple[int, str]]:
    """(index, what is wrong) of the lines that name a prompt which is not among the found."""
    have = {m.number.lower() for m in found.marks}
    at = {m.at for m in found.marks} | {i for i, _ in (*found.notes, *found.doubts)}
    seqs = {shape(m.number) for m in found.marks}
    levels = {m.level for m in found.marks}
    gaps = {gap.lower() for *_, gap in missing([m.number for m in found.marks])}
    known = [d for m in found.marks if (d := digits_of(m.number))]
    blocks = fences(lines)
    broken = open_fence(lines)
    inside = {i: (a, b) for a, b in blocks for i in range(a, b + 1)}

    def wanted(number: str) -> bool:
        return shape(number) in seqs and (number.lower() in gaps or any(
            _next_after(d, number) for d in known))  # fmt: skip

    for i, line in enumerate(lines):
        if i in at:
            continue
        if i not in inside and (broken is None or i < broken):
            x = _name_in(line, found.kind)
            if x and x[0].lower() not in have and (NO_SPACE.match(line) or wanted(x[0])):
                yield i, (f"“{plain(line).lstrip('# ')}” begins like prompt {x[0]} and is no "
                          "heading (## Prompt …)")  # fmt: skip
            continue
        h = heading(line)
        x = (by_word(plain(h[1])) or found.kind != "word" and numbered(plain(h[1]))) if h else None
        if not x or x[0].lower() in have or not (h[0] in levels or by_word(plain(h[1]))):  # type: ignore[index]
            continue
        if broken is not None and i >= broken:
            yield broken, "this fence is never closed, and prompts stand below it"
            return
        written = bool(MARKDOWN.match(lines[inside[i][0]]))  # a file that a prompt asks for
        if wanted(x[0]) and (not written or x[0].lower() in gaps):
            yield i, (f"“{plain(line).lstrip('# ')}” stands in a fenced block, and prompt "
                      f"{x[0]} is missing outside: is the block above it closed?")  # fmt: skip


def in_fences(lines: list[str]) -> int | None:
    """No heading names a prompt, and two in a fenced block do: the line of the first."""
    some = [i for a, b in fences(lines) for i in range(a + 1, b)
            if (h := heading(lines[i])) and (x := by_word(plain(h[1]))) and x[2]]  # fmt: skip
    return some[0] if len(some) > 1 else None


def says_prompt(title: str) -> bool:
    """A heading that speaks of a prompt with a number, in whatever words."""
    return bool(re.search(rf"\bprompt[\s#:№_–-]{{0,3}}{NUMBER}", title, re.I))
