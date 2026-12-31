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
from .headings import Found, Mark, for_people, governs, grouped, is_checklist, parts_in
from .markdown import ITEM, Heading, fenced, fences, heading, headings, plain, words
from .model import Named, Pack, Prompt

PLACES = ("header", "shared", "prompt", "checklist", "people")
FORM = "written"
# STOP on a line of its own, about what comes next: no part of a prompt
_STOP = re.compile(
    r"^\s*(?:#{1,6}\s+)?(?:>\s*)?(?:[-*+]\s+)?(?:[^\w\s]{1,4}\s*)?(?:\*\*|__)?"
    r"\W{0,3}STOP\b(?!\s+(?:conditions?|and\s+ask|if|when|criteria|the)\b)"
)
_NEXT = re.compile(
    r"\b(?:pack|phase|part|stage|next|confirm\w*|approv\w*|review\w*|person|"
    r"human|owner|operator|before|gate|sign[- ]?off|continue|proceed|go on)\b",
    re.I,
)
_BLOCK = re.compile(r"(?m)^\s{0,3}(?:`{3,}|~{3,})\s*(?:text|txt|prompt|markdown|md)?\s*$")
_CHAPTERS = 3  # so many chapters beside the one with the prompts make a plan of the file


@dataclass
class Scope:
    """What the prompts below a heading have in common; the first is the whole file."""

    level: int
    title: str = ""
    number: str = ""
    ranges: list[range] = field(default_factory=list)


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
    marks = found.marks
    if found.kind == "bold":  # lines in bold are the prompts' headings
        heads = sorted([*heads, *(Heading(m.at, 6, m.title) for m in marks)], key=lambda h: h.at)
    parts = _parts_of(heads, marks, len(lines))
    out = Taken([""] * len(lines))
    skip = fenced(lines)
    stack = [out.whole]
    title = search.title_of(heads, marks)
    plan = _plan(heads, marks, title)
    begin = 0
    for n, mark in enumerate([*marks, None]):
        stop = mark.at if mark else len(lines)
        zone = [h for h in heads if begin <= h.at < stop]
        chain = _chain(zone, mark, parts) if mark else set()
        _between(lines, out, stack, zone, range(begin, stop), chain, title, plan, n, skip)
        if mark is None:
            break
        while len(stack) > 1 and stack[-1].level >= mark.level:
            stack.pop()
        after = marks[n + 1].at if n + 1 < len(marks) else len(lines)
        end = _end(lines, heads, mark, after, parts, skip)
        out.prompts.append((mark, range(mark.at + 1, end), list(stack)))
        _put(out, range(mark.at, end), "prompt")
        begin = end
    _put(out, sorted(header), "header")
    return out


def _put(out: Taken, where: range | list[int], place: str) -> None:
    for i in where:
        out.places[i] = place


# --- where a prompt ends --------------------------------------------------------------------


def _parts_of(heads: list[Heading], marks: list[Mark], end: int) -> dict[int, set[int]]:
    """mark -> the headings of its level or above that are parts of it all the same: those
    with a part's name where a prompt has two of them or other prompts have the same, and
    those that half of the prompts have."""
    at = {m.at for m in marks}
    regions = {
        m.at: [h for h in heads if m.at < h.at < after and h.level <= m.level and h.at not in at]
        for m, after in zip(marks, [*[x.at for x in marks[1:]], end], strict=True)
    }
    often: Counter[str] = Counter()
    for region in regions.values():
        often.update({words(h.title) for h in region if not grouped(h.title)})
    found: dict[int, set[int]] = {}
    for at_, region in regions.items():
        named = [h for h in region if words(h.title) in search.PARTS and not grouped(h.title)]
        own = {h.at for h in named if len({words(g.title) for g in named}) > 1
               or often[words(h.title)] > 1}  # fmt: skip
        own |= {h.at for h in region if often[words(h.title)] * 2 >= max(len(marks), 3)
                and not (grouped(h.title) or for_people(h.title)
                         or is_checklist(h.title))}  # fmt: skip
        found[at_] = own
    return found


def _end(lines: list[str], heads: list[Heading], mark: Mark, after: int,
         parts: dict[int, set[int]], skip: set[int]) -> int:  # fmt: skip
    """The line after the last one of a prompt."""
    own = parts[mark.at]
    inside = [h for h in heads if mark.at < h.at < after]
    last = max(own, default=-1)  # what stands between two parts is one as well
    end = after
    for h in inside:
        if h.at <= last:
            continue
        if h.level <= mark.level or is_checklist(h.title) and _of_the_pack(h, inside, own):
            end = h.at
            break
        if own and h.level <= min(g.level for g in inside if g.at in own):
            end = h.at
            break
    return _before_a_stop(lines, mark, end, skip)


def _of_the_pack(h: Heading, inside: list[Heading], own: set[int]) -> bool:
    """A checklist below a prompt's level is the prompt's own, unless it says otherwise."""
    return bool(re.search(r"\b(?:pack|phase|part|completion)\b", words(h.title)))


def _before_a_stop(lines: list[str], mark: Mark, end: int, skip: set[int]) -> int:
    """A prompt whose last paragraph is the STOP before the next pack ends above it."""
    at = end - 1
    while at > mark.at and (not lines[at].strip() or re.fullmatch(r"\s*(?:-{3,}|\*{3,}|_{3,})\s*",
                                                                  lines[at])):  # fmt: skip
        at -= 1
    while at > mark.at and at not in skip and lines[at].strip():
        if _is_stop(lines[at]):
            return at
        at -= 1
    return end


def _is_stop(line: str) -> bool:
    m = _STOP.match(line)
    return bool(m and (_NEXT.search(line[m.end() :]) or not re.search(r"\w", line[m.end() :])))


# --- what stands between two prompts --------------------------------------------------------


def _chain(zone: list[Heading], mark: Mark, parts: dict[int, set[int]]) -> set[int]:
    """The headings of a zone the prompt behind it stands under."""
    found, level = set(), mark.level
    for h in reversed(zone):
        if h.level < level:
            found.add(h.at)
            level = h.level
    return found


def _plan(heads: list[Heading], marks: list[Mark], title: Heading | None) -> int:
    """The level of the chapters when the prompts are one chapter of a longer plan, else 0."""
    first = marks[0]
    chain = [h for h in heads if h.at in _chain([h for h in heads if h.at < first.at], first, {})
             and h != title]  # fmt: skip
    if not chain:
        return 0
    chapter = chain[0]
    before = [h for h in heads if h.at < chapter.at and h.level == chapter.level]
    counted = re.match(r"^\W*(\d{1,2})[.):]?\s", chapter.title)
    about = search._PROMPTS.search(chapter.title) or re.search(r"\bprompts?\b", chapter.title, re.I)
    whole = title and search._PROMPTS.search(title.title)
    if about and not grouped(chapter.title) and not whole and (
            len(before) >= _CHAPTERS or counted and int(counted[1]) > _CHAPTERS):  # fmt: skip
        return chapter.level
    return 0


def _between(lines: list[str], out: Taken, stack: list[Scope], zone: list[Heading], span: range,
             chain: set[int], title: Heading | None, plan: int, prompts: int,
             skip: set[int]) -> None:  # fmt: skip
    """The lines between two prompts, above the first or below the last, each to its place."""
    first = min((h.at for h in zone), default=span.stop)
    entered = prompts == 0  # above the first prompt, or below the heading of a new phase
    if any(line.strip() for line in lines[span.start : first]):
        if prompts == 0:
            _share(out, stack[0], range(span.start, first))
        elif _is_stop(next((x for x in lines[span.start : first] if x.strip()), "")):
            _put(out, range(span.start, first), "checklist")
            out.stops.append((prompts, range(span.start, first)))
        else:
            _put(out, range(span.start, first), "people")
    held: tuple[int, str] | None = None  # (level, place) of the heading the ones below belong to
    scope = stack[0]
    ends = [*[g.at for g in zone[1:]], span.stop] if zone else []
    for h, after in zip(zone, ends, strict=True):
        whole = range(h.at, after)
        if h.at in chain:
            held = None
            if title and h.at == title.at:
                _put(out, range(h.at, h.at + 1), "header")
                _share(out, stack[0], range(h.at + 1, after))
                continue
            while len(stack) > 1 and stack[-1].level >= h.level:
                stack.pop()
            stack.append(Scope(h.level, h.title, _number(h.title)))
            entered, scope = True, stack[-1]
            if for_people(h.title):
                _tell(out, h, whole)
            else:
                _share(out, scope, whole)
            continue
        if held and h.level > held[0]:
            if held[1] == "shared":
                _share(out, scope, whole)
            else:
                _put(out, whole, held[1])
                if held[1] == "checklist":
                    _gate(lines, out, whole, prompts, skip, out.checklists)
            continue
        while len(stack) > 1 and stack[-1].level >= h.level:
            stack.pop()
        scope = stack[-1]
        if is_checklist(h.title) and prompts:
            place = "checklist"
        elif _is_stop(f"# {h.title}") and prompts:
            place = "stop"
        elif governs(h.title) and not (plan and h.level == plan):
            place = "shared"
        elif not entered or for_people(h.title) or (plan and h.level <= plan):
            place = "people"
        else:
            place = "shared"
        held = (h.level, "checklist" if place == "stop" else place)
        if place == "shared":
            _share(out, scope, whole)
        elif place == "people":
            _tell(out, h, whole)
        else:
            _put(out, whole, "checklist")
            if place == "stop":
                out.stops.append((prompts, whole))
            else:
                _gate(lines, out, whole, prompts, skip, out.checklists)


def _number(title: str) -> str:
    """The number of a phase, for prompts that are counted anew in each."""
    m = search._GROUPED.match(title)
    return re.split(r"\s", m[0].strip())[-1] if m else ""


def _share(out: Taken, scope: Scope, where: range) -> None:
    _put(out, where, "shared")
    scope.ranges.append(where)


def _tell(out: Taken, h: Heading, where: range) -> None:
    _put(out, where, "people")
    out.people.append((h.at, h.title))


def _gate(lines: list[str], out: Taken, whole: range, prompts: int, skip: set[int],
          lists: list[range]) -> None:  # fmt: skip
    """A checklist, and the STOP that stands below it on a line of its own."""
    for i in whole[1:]:
        if i not in skip and not ITEM.match(lines[i]) and _is_stop(lines[i]):
            out.stops.append((prompts, range(i, whole.stop)))
            lists.append(range(whole.start, i))
            return
    lists.append(whole)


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
    pack.context = _joined(raw, taken.whole.ranges)
    pack.shared += [r for r in taken.whole.ranges]
    for mark, span, scopes in taken.prompts:
        if not heading(text[mark.at]) and re.fullmatch(r"\s*[-=]{3,}\s*", _at(text, mark.at + 1)):
            span = range(span.start + 1, span.stop)  # the line below an underlined heading
        prompt = Prompt(number=mark.number, title=mark.title, line=mark.at + 1, span=span)
        prompt.text = "\n".join(raw[span.start : span.stop]).strip("\n").rstrip()
        prompt.shared = "\n\n".join(t for s in scopes[1:] if (t := _joined(raw, s.ranges, True)))
        prompt.phase = " · ".join(s.title for s in scopes[1:])
        if not prompt.text.strip():
            pack.problem(mark.at + 1, f"prompt {mark.number} has no text")
        if not prompt.title:
            prompt.title = _first_words(prompt.text) or f"Prompt {mark.number}"
            pack.note(mark.at + 1, f"prompt {mark.number} has no title: “{prompt.title}”")
        pack.prompts.append(prompt)
    _numbers(pack, taken)
    _end_of(pack, taken)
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


def _numbers(pack: Pack, taken: Taken) -> None:
    """Prompts run in the order of the file. Counted anew in each part, a number gets the
    part's in front of it: 2/1."""
    numbers = [p.number.lower() for p in pack.prompts]
    twice = {n for n, count in Counter(numbers).items() if count > 1}
    if twice:
        named = [next((s.number for s in reversed(scopes[1:]) if s.number), "")
                 for _, _, scopes in taken.prompts]  # fmt: skip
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
        if search.earlier(prompt.number, before.number):
            pack.note(prompt.line, f"prompt {prompt.number} stands below {before.number} and runs "
                                   "after it: the order of the file counts")  # fmt: skip
    for a, b, gone in search.missing([p.number for p in pack.prompts]):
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
    inside = {i for a, b in fences(search.mended(lines)[0]) for i in range(a, b + 1)}
    return len(inside) * 2 >= sum(1 for line in lines if line.strip())
