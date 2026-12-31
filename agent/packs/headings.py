"""Which headings of a file name prompts, on whatever level they stand (lane B, row B8).

A prompt is named by the word (`## Prompt 04-A — …`, `### PROMPT-L01 — …`) or by a number of
the forms packs are written with (`## P1.1 — …`, `### Pack L9-00 — …` in a chapter of prompts,
`### L01 — …` under a pack's title). The number is kept whole, with its letters and its prefix.
A phase, a part, an audit, a how-to or a closing note is none; neither is a heading in a fence.
What looks like a prompt and was not taken for one is told, so that none is lost in silence.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field

from .markdown import (
    FENCE,
    LABEL,
    Heading,
    _closes,
    _opens,
    fenced,
    heading,
    headings,
    open_fence,
    plain,
    words,
)

# 04-A, P04-A, X-04-A, L01, L9-00, A.1, P1.1, 9.1, 12b, 3; never a part of a longer word
NUMBER = (r"(?:[A-Za-z]{1,10}\d{0,3}[-_.]){0,4}[A-Za-z]{0,3}\d{1,5}[A-Za-z]?"
          r"(?:[-_.](?:[A-Za-z]\d{0,2}|\d{1,4}[A-Za-z]?)|–[A-Z]){0,4}(?!\w)")  # fmt: skip
_NAMED_NUMBERS = (
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen "
    "fifteen sixteen seventeen eighteen nineteen twenty"
).split()
_ONE = rf"(?:{'|'.join(_NAMED_NUMBERS)}|[A-Z]|[IVX]{{1,5}})(?!\w)"
_GROUP = r"(?:phase|part|pack|stage|step|week|day|sprint|milestone|section|chapter|track|" \
         r"epic|wave|block|module|layer|lane|group|act|round|iteration|release|book|" \
         r"volume)"  # fmt: skip
# an emoji, a box, the outline's number
_LEAD = r"^[^\w]{0,12}(?:\d{1,3}(?:\.\d{1,3}){0,3}[.):]?\s+)?"
_BY_WORD = re.compile(
    rf"{_LEAD}(?:{_GROUP}\s+{NUMBER}\s*[/·|,:—–>-]+\s*)?prompt(?:[\s#:№_–-]{{0,4}}|\s*\(?no\.?\s*)"
    rf"(?P<number>{NUMBER}|{_ONE})(?:\s*(?:/|of)\s*\d{{1,4}}(?!\w))?(?P<rest>.*)$", re.I,
)  # fmt: skip
_BY_P = re.compile(r"^[^\w]{0,12}(?P<number>P-?\d{1,4}[A-Za-z]?(?:[-_.](?:[A-Za-z]\d{0,2}|"
                   r"\d{1,4}[A-Za-z]?)|–[A-Z]){0,4}(?!\w))(?P<rest>.*)$")  # fmt: skip
_BY_PACK = re.compile(rf"{_LEAD}pack\s+(?P<number>{NUMBER})(?P<rest>.*)$", re.I)
_BY_ID = re.compile(rf"^[^\w]{{0,12}}(?P<number>{NUMBER})(?P<rest>.*)$")
_BY_TASK = re.compile(
    rf"{_LEAD}(?:task|step|ticket|story|slice|work\s?(?:item|package|order)|issue|job|mission|session)"
    rf"[\s#:-]{{0,3}}(?P<number>{NUMBER})(?P<rest>.*)$", re.I)  # fmt: skip
_BY_TITLE = re.compile(r"^[^\w]{0,12}prompt\s*[—–:-]\s*(?P<rest>\S.*)$", re.I)  # Prompt: a title
_PARTED = re.compile(r"^(?:\s*(?:[—–:.)|·•\]>,-]|\(|\[)|\s*$)")  # what stands behind a number
_BEGINS = re.compile(r"^[\s—–:.)|·•\]>,-]+")
_GROUPED = re.compile(rf"^[^\w]{{0,12}}(?:\d[\d.]*\s+)?{_GROUP}\s*(?:{NUMBER}|{_ONE})", re.I)
_PACKISH = re.compile(r"\bprompts?\b|\bpacks?\b|\bswarm\b|\bplaybook\b", re.I)
_PROMPTS = re.compile(
    r"\bprompt[\s-]*(?:packs?|series|set|chain|book)?s?\b|\bswarm\s+packs?\b", re.I
)
_RANKS = re.compile(r"\b(?:must|should|could|won[’']?t|critical|blockers?|high|medium|low|urgent|"
                    r"nice to have|priority|severity|important)\b", re.I)  # fmt: skip
_VERSION = re.compile(r"^v\d", re.I)
# the parts a prompt has, by their headings, bold leads, labels or capitals
PARTS = {
    "context", "context for claude code", "background", "objective", "objectives", "goal", "goals",
    "purpose", "why", "task", "tasks", "your task", "the task", "what to build", "build", "do",
    "implement", "implements", "implementation", "implementation steps", "steps", "plan", "role",
    "preconditions", "prerequisites", "depends on", "dependencies", "you will need", "inputs",
    "input", "read first", "read before you start", "invariants", "invariants in force",
    "invariants in scope", "constraints", "constraints by id", "hard constraints", "guardrails",
    "rules", "scope", "scope lock", "in scope", "out of scope", "non goals", "not in scope",
    "files", "files touched", "files to touch", "files to create", "files you may create or modify",
    "files you may touch", "files that may be touched", "allowed files", "allowed paths", "paths",
    "repo", "branch", "you must not", "do not", "must not", "never", "deliverable", "deliverables",
    "output", "outputs", "expected", "expected output", "expected result", "acceptance",
    "acceptance criteria", "acceptance tests", "tests", "test plan", "testing", "verification",
    "verify", "verification commands", "verification before declaring complete", "ci gates",
    "gates", "definition of done", "done", "done when", "exit criteria", "stop conditions",
    "stop and ask if", "stop if", "ask if", "escalate if", "if it fails", "rollback", "risks",
    "idempotency",
    "idempotency note", "commit", "commit message", "finish", "pr", "pull request", "handoff",
    "hand off", "notes", "hints", "references", "pre flight", "preflight", "evidence", "security",
    "observability", "documentation", "docs", "migrations", "data model", "interfaces",
    "requirements", "specification", "details", "description", "summary", "report back",
}  # fmt: skip
# of these alone one is enough to tell a prompt from a chapter
_TELLING = {
    "objective", "goal", "task", "your task", "the task", "what to build", "build", "implement",
    "implements", "steps", "implementation steps", "constraints", "constraints by id", "acceptance",
    "acceptance criteria", "acceptance tests", "definition of done", "done", "done when", "verify",
    "verification", "stop conditions", "stop and ask if", "scope lock", "guardrails",
    "deliverables",
    "context for claude code", "files you may create or modify", "you must not", "idempotency",
    "idempotency note", "out of scope", "tests",
}  # fmt: skip
_CAPITALS = re.compile(r"^\s{0,3}([A-Z][A-Z /&-]{2,40}[A-Z])\s*(?::|$|\()")
_WORD_LABEL = re.compile(r"^\s{0,3}([A-Z][A-Za-z /'’-]{2,48}?)\s*(?:\([^()]{0,60}\)\s*)?:(?:\s|$)")
_BOLD_LINE = re.compile(r"^\s{0,3}(?:>\s*)?(\*\*|__)(.{3,200}?)\1\s*:?\s*$")
# a line that is no heading and begins like a prompt's: **Prompt 3 — …**, ##Prompt 3
_LIKE_ONE = re.compile(
    rf"^\s{{0,3}}(?:#{{1,6}}|\*\*|__)\s*[^\w#]{{0,6}}prompt[\s#:-]{{0,3}}(?P<number>{NUMBER})(?P<rest>.*)$",
    re.I)  # fmt: skip


@dataclass(frozen=True)
class Mark:
    """A heading that names a prompt."""

    at: int  # index of its line
    level: int
    number: str
    title: str
    kind: str  # by the word, by its number, …


@dataclass
class Found:
    marks: list[Mark] = field(default_factory=list)
    kind: str = ""
    doubts: list[tuple[int, str]] = field(default_factory=list)  # (index, what is wrong)
    notes: list[tuple[int, str]] = field(default_factory=list)


def shape(number: str) -> str:
    """P04-A and P11-C are written alike, 04-A and L01 are not."""
    return re.sub(r"[A-Z]+", "A", re.sub(r"\d+", "9", number.upper()))


def grouped(title: str) -> bool:
    """`Phase 1 — …`, `# Pack 2 …`, `Part A`: what holds prompts and is none."""
    return bool(_GROUPED.match(title))


def _split(m: re.Match | None) -> tuple[str, str, bool] | None:
    """(number, title, whether something parts them) of a heading's match."""
    if not m or _VERSION.match(number := m["number"]):
        return None
    rest = m["rest"]
    parted = bool(_PARTED.match(rest))
    if re.fullmatch(r"[A-Za-z]+", number):  # Prompt A — …, Prompt IV: …, Prompt Two — …
        if not parted or not (number.isupper() or number.lower() in _NAMED_NUMBERS):
            return None
        if number.lower() in _NAMED_NUMBERS:
            number = str(_NAMED_NUMBERS.index(number.lower()))
    if not parted and rest and not rest[0].isspace():
        return None
    return number.replace("–", "-"), _BEGINS.sub("", rest).strip(), parted


def by_word(title: str) -> tuple[str, str, bool] | None:
    return _split(_BY_WORD.match(title))


def _by_p(title: str) -> tuple[str, str, bool] | None:
    found = _split(_BY_P.match(title))
    return found if found and found[2] else None


def _by_pack(title: str) -> tuple[str, str, bool] | None:
    found = _split(_BY_PACK.match(title))
    return found if found and found[2] and re.search(r"[A-Za-z]|\d[-.]", found[0]) else None


def _by_id(title: str) -> tuple[str, str, bool] | None:
    found = _split(_BY_ID.match(title))
    lettered = found and re.search(r"[A-Za-z]", found[0]) and re.match(r"\s*[—–:.)|·•-]", title[
        title.find(found[0]) + len(found[0]):])  # fmt: skip
    return found if lettered else None


def _by_task(title: str) -> tuple[str, str, bool] | None:
    found = _split(_BY_TASK.match(title))
    return found if found and found[2] else None


def _by_count(title: str) -> tuple[str, str, bool] | None:
    found = _split(_BY_ID.match(title))
    return found if found and found[2] and re.fullmatch(r"[\d.]+", found[0]) else None


def parts_in(lines: list[str]) -> set[str]:
    """The parts of a prompt a text has, in a fence too: ### Context, **Your task.** …, TASK:"""
    found = set()
    for line in lines:
        name = ""
        if h := heading(line):
            name = h[1]
        elif m := LABEL.match(line):
            name = m[2]
        elif m := _CAPITALS.match(line) or _WORD_LABEL.match(line):
            name = m[1]
        if name and (said := words(re.sub(r"^\W*\d{1,3}[.)]\s*", "", plain(name)))) in PARTS:
            found.add(said)
    return found


def like_a_prompt(lines: list[str]) -> bool:
    """Whether a text has what a prompt has, and a chapter has not."""
    found = parts_in(lines)
    return bool(found & _TELLING) or any(re.match(r"\s*(`{3,}|~{3,})\s*(?:text|txt|prompt)\b", line)
                                         for line in lines)  # fmt: skip


# --- fences in fences ---------------------------------------------------------------------


def mended(lines: list[str]) -> tuple[list[str], list[tuple[int, int]]]:
    """(the lines, (first, last) of each block that was closed too early). A block that holds
    blocks with as many backticks is closed by the first of them, and what follows reads the
    wrong way round. Where the marks balance when the inner blocks are counted, the outer
    ones are made longer here: only for the search, the text of the prompts stays as it is."""
    out, mended_, i = list(lines), [], 0
    while i < len(lines):
        mark = _opens(lines[i])
        if not mark:
            i += 1
            continue
        plainly = next((n for n in range(i + 1, len(lines)) if _closes(lines[n], mark)), None)
        held, depth, end = False, [mark], None
        for n in range(i + 1, len(lines)):
            inner = _opens(lines[n])
            bare = FENCE.match(lines[n])
            if _closes(lines[n], depth[-1]):
                depth.pop()
                if not depth:
                    end = n
                    break
            elif inner and bare and bare[2].strip() and inner[0] == mark[0] and (
                    len(inner) >= len(mark)):  # fmt: skip
                depth.append(inner)
                held = True
        if held and end is not None and end != plainly:
            longer = mark[0] * 40
            out[i] = lines[i].replace(mark, longer, 1)
            out[end] = longer
            mended_.append((i, end))
            i = end + 1
        else:
            i = (plainly if plainly is not None else len(lines)) + 1
    return out, mended_


def underlined(lines: list[str]) -> list[str]:
    """`Prompt 3 — …` with a line of === or --- below it is a heading as well."""
    out, inside = list(lines), fenced(lines)
    for i, line in enumerate(lines[1:], 1):
        above = lines[i - 1].strip()
        mark = line.strip()
        if i in inside or not above or heading(above) or (i > 1 and lines[i - 2].strip()):
            continue
        if re.fullmatch(r"={3,}", mark) or re.fullmatch(r"-{3,}", mark) and by_word(plain(above)):
            out[i - 1], out[i] = f"{'#' if mark[0] == '=' else '##'} {above}", ""
    return out


# --- the search ---------------------------------------------------------------------------


def _above(heads: list[Heading], at: int) -> list[Heading]:
    """The headings a line stands under, the nearest first."""
    found: list[Heading] = []
    level = next((h.level for h in heads if h.at == at), 7)
    for h in reversed([h for h in heads if h.at < at]):
        if h.level < level:
            found.append(h)
            level = h.level
    return found


def title_of(heads: list[Heading], marks: Iterable[Mark] = ()) -> Heading | None:
    """The title of the file: its first heading, above the first prompt and below no other
    level. `# Part A` with a `# Part B` after it is none."""
    known = {m.at for m in marks}
    first = next((h for h in heads if h.at not in known), None)
    if first is None or first.at > min(known, default=first.at + 1):
        return None
    if first.level > min(h.level for h in heads):
        return None
    beside = [h for h in heads if h.at > first.at and h.level == first.level and h.at not in known]
    return None if grouped(first.title) and any(grouped(h.title) for h in beside) else first


def _pack_title(heads: list[Heading], extra: str = "") -> bool:
    first = [h.title for h in heads if h.level == 1][:1] or [h.title for h in heads[:1]]
    return any(_PACKISH.search(t) for t in [*first, extra] if t)


def find(lines: list[str], title: str = "") -> Found:
    """The headings of `lines` that name prompts. `title`: that of the header."""
    heads = headings(lines)
    worded = [(h, x) for h in heads if (x := by_word(h.title))]
    if worded:
        return _worded(lines, heads, worded)
    ps = [(h, x) for h in heads if (x := _by_p(h.title)) and not _priority(heads, h, x)]
    if ps:
        return _sifted(lines, heads, Found([_mark(h, x, "number") for h, x in ps], "number"))
    chapter = next((h.at for h in heads if _PROMPTS.search(h.title)), len(lines))
    packs = [(h, x) for h in heads if h.at > chapter and (x := _by_pack(h.title))]
    if packs and like_most(lines, [h.at for h, _ in packs]):
        return _sifted(lines, heads, Found([_mark(h, x, "pack") for h, x in packs], "pack"))
    if bold := _bold(lines):
        return bold
    if not _pack_title(heads, title):
        return Found()
    ids = [(h, x) for h in heads if (x := _by_id(h.title)) and not grouped(h.title)]
    for one, _ in Counter((shape(x[0]), h.level) for h, x in ids).most_common(4):
        same = [(h, x) for h, x in ids if (shape(x[0]), h.level) == one]
        if like_most(lines, [h.at for h, _ in same]):
            return Found([_mark(h, x, "id") for h, x in same], "id")
    titled = [(h, m) for h in heads if (m := _BY_TITLE.match(h.title))]
    if titled:
        return Found([Mark(h.at, h.level, str(n), m["rest"].strip(), "title")
                      for n, (h, m) in enumerate(titled, 1)], "title")  # fmt: skip
    for by, kind in ((_by_task, "task"), (_by_count, "count")):
        some = [(h, x) for h in heads if (x := by(h.title))]
        for level in sorted({h.level for h, _ in some}, reverse=True):
            same = [(h, x) for h, x in some if h.level == level]
            taken = [h for h, _ in same]
            others = [h for h in heads if 1 < h.level <= max(level, 2) and h not in taken]
            if others and len(same) > 1 and like_most(lines, [h.at for h, _ in same]):
                return Found([_mark(h, x, kind) for h, x in same], kind)
    return Found()


def like_most(lines: list[str], at: list[int]) -> bool:
    """Whether at least half of the texts that begin at `at` have what a prompt has."""
    bodies = [lines[a + 1 : b] for a, b in zip(at, [*at[1:], len(lines)], strict=True)]
    return bool(bodies) and sum(map(like_a_prompt, bodies)) * 2 >= len(bodies)


def _mark(h: Heading, x: tuple[str, str, bool], kind: str) -> Mark:
    return Mark(h.at, h.level, x[0], x[1], kind)


def _priority(heads: list[Heading], h: Heading, x: tuple[str, str, bool]) -> bool:
    """`### P0 — Blockers` in an audit: a rank, no prompt."""
    if not re.fullmatch(r"P[0-4]", x[0]):
        return False
    return bool(_RANKS.search(x[1]) or any(for_people(up.title) for up in _above(heads, h.at)))


def _worded(lines: list[str], heads: list[Heading],
            worded: list[tuple[Heading, tuple[str, str, bool]]]) -> Found:  # fmt: skip
    """The word names them. Beside these a number of the same or another form names one too,
    unless it stands in a prompt."""
    found = Found(kind="word")
    parted = {x[0].lower() for _, x in worded if x[2]}
    taken: list[tuple[Heading, tuple[str, str, bool], str]] = []
    for h, x in worded:
        if not x[2] and x[0].lower() in parted:  # Prompt 3 acceptance notes, beside Prompt 3 — …
            found.notes.append((h.at, f"“{h.title}” speaks of prompt {x[0]} and begins none"))
        else:
            taken.append((h, x, "word"))
    shapes = {shape(re.sub(r"^P-?(?=\d)", "", x[0], flags=re.I)) for _, x, _ in taken}
    at = sorted(h.at for h, _, _ in taken)
    for h in heads:
        x = None if h.at in at or by_word(h.title) else _by_p(h.title) or _by_id(h.title)
        if not x or _priority(heads, h, x) or grouped(h.title):
            continue
        before = [t for t, _, _ in taken if t.at < h.at]
        inside = bool(before) and h.level > max(before, key=lambda t: t.at).level
        end = next((g.at for g in heads if g.at > h.at and g.level <= h.level), len(lines))
        like = like_a_prompt(lines[h.at + 1 : end])
        alike = shape(re.sub(r"^P-?(?=\d)", "", x[0], flags=re.I)) in shapes
        by_p = bool(_by_p(h.title))
        if inside or not (by_p or alike):
            continue
        if alike or like:
            taken.append((h, x, "number"))
        elif by_p:
            found.doubts.append((h.at, f"“{h.title}” is numbered like a prompt and has nothing a "
                                       "prompt has: is it one? (## Prompt "
                                       f"{x[0]} — … if it is)"))  # fmt: skip
    found.marks = [_mark(h, x, kind) for h, x, kind in sorted(taken, key=lambda t: t[0].at)]
    return _sifted(lines, heads, found)


def _sifted(lines: list[str], heads: list[Heading], found: Found) -> Found:
    """Without the headings that repeat a prompt's number and begin none: a phase that is
    numbered P1 over its P1.1 and P1.2, a part of prompt 3, a line of an index."""
    marks, drop = found.marks, {}
    twice = Counter(m.number.lower() for m in marks)

    def named(m: Mark) -> str:
        return "“" + next(h.title for h in heads if h.at == m.at) + "”"

    for n, m in enumerate(marks):
        stop = next((x.at for x in marks[n + 1 :] if x.level <= m.level), len(lines))
        under = [x for x in marks[n + 1 :] if x.at < stop]
        parts = [x for x in under if re.match(rf"{re.escape(m.number)}[-_.]\w", x.number, re.I)]
        if parts and not like_a_prompt(lines[m.at + 1 : parts[0].at]):
            drop[m.at] = (
                f"{named(m)} holds the prompts {parts[0].number} to "
                f"{parts[-1].number}: it is none itself"
            )
        elif parts and all(like_a_prompt(lines[x.at + 1 : _next(marks, x, stop)]) for x in parts):
            found.doubts.append(
                (m.at, f"prompt {m.number} holds prompts of its own ({parts[0].number}, …): "
                       "is it one, or their phase?")
            )  # fmt: skip
        elif parts:
            drop |= {x.at: f"{named(x)} is a part of prompt {m.number}" for x in parts}
        for x in under:
            if x.number.lower() == m.number.lower():
                drop[x.at] = f"{named(x)} is a part of prompt {m.number}"
    for m in marks:
        listed = twice[m.number.lower()] > 1 and m.at not in drop and any(
            for_people(up.title) for up in _above(heads, m.at))  # fmt: skip
        if listed:
            drop[m.at] = f"{named(m)} stands in an index: it begins no prompt"
    found.marks = [m for m in marks if m.at not in drop]
    found.notes += sorted(drop.items())
    return found


def _next(marks: list[Mark], m: Mark, stop: int) -> int:
    return next((x.at for x in marks if m.at < x.at < stop), stop)


def _bold(lines: list[str]) -> Found | None:
    """No heading names a prompt, and lines in bold do: **Prompt 3 — …** alone on its line."""
    skip = fenced(lines)
    marks = []
    for i, line in enumerate(lines):
        m = None if i in skip else _BOLD_LINE.match(line)
        x = by_word(plain(m[2])) if m else None
        if x and x[2]:
            marks.append(Mark(i, 6, x[0], x[1], "bold"))
    return Found(marks, "bold") if marks else None


# --- what else looks like one -------------------------------------------------------------


def _digits(number: str) -> tuple[str, int, str] | None:
    """(what stands before the last count, the count, the letters behind it)."""
    m = re.match(r"^(.*?)(\d+|(?<=[-_.\d])[A-Za-z])$", number)
    if not m:
        return None
    last = m[2]
    return m[1].lower(), int(last) if last.isdigit() else ord(last.upper()) - 64, (
        "9" if last.isdigit() else "A")  # fmt: skip


def missing(numbers: list[str]) -> list[tuple[str, str, str]]:
    """(the one before, the one after, the first number that is not there) of each gap."""
    found = []
    for a, b in zip(numbers, numbers[1:], strict=False):
        x, y = _digits(a), _digits(b)
        if x and y and x[0] == y[0] and x[2] == y[2] and y[1] > x[1] + 1:
            n = x[1] + 1
            width = len(re.search(r"(\d+|[A-Za-z])$", a)[1])  # type: ignore[index]
            last = str(n).zfill(width) if x[2] == "9" else chr(64 + n)
            found.append((a, b, a[: len(a) - width] + last))
    return found


def earlier(number: str, other: str) -> bool:
    """Whether 02-A or P1.2 counts before the other, written alike."""
    a, b = _digits(number), _digits(other)
    return bool(a and b and (a[0], a[2]) == (b[0], b[2]) and a[1] < b[1])


def _next_after(last: tuple[str, int, str], number: str) -> bool:
    d = _digits(number)
    return bool(d and d[0] == last[0] and d[1] == last[1] + 1)


def overlooked(lines: list[str], found: Found) -> Iterable[tuple[int, str]]:
    """(index, what is wrong) of the lines that name a prompt which is not among the found."""
    have = {m.number.lower() for m in found.marks}
    at = {m.at for m in found.marks} | {i for i, _ in (*found.notes, *found.doubts)}
    inside = fenced(lines)
    seqs = {shape(m.number) for m in found.marks}
    gaps = {gap.lower() for *_, gap in missing([m.number for m in found.marks])}
    last = [d for m in found.marks[-1:] if (d := _digits(m.number))]
    for i, line in enumerate(lines):
        if i in at:
            continue
        m = _LIKE_ONE.match(line)
        x = _split(m)
        if not x or x[0].lower() in have:
            continue
        if i not in inside:
            yield i, (f"“{plain(line).lstrip('# ')}” begins like prompt {x[0]} and is no heading "
                      "(## Prompt …)")  # fmt: skip
        elif heading(line) and shape(x[0]) in seqs and (
                x[0].lower() in gaps or last and _next_after(last[0], x[0])):  # fmt: skip
            yield i, (f"“{plain(line).lstrip('# ')}” stands in a fenced block, and prompt "
                      f"{x[0]} is missing outside: is the block above it closed?")  # fmt: skip
    if (broken := open_fence(lines)) is not None:
        for h in (heading(line) for line in lines[broken + 1 :]):
            if h and by_word(plain(h[1])):
                yield broken, "this fence is never closed, and prompts stand below it"
                break


def for_people(title: str) -> bool:
    """A heading over what a person reads: an audit, how to run the pack, an index."""
    said = words(title)
    return bool(_PEOPLE.search(said)) and not (governs(title) or grouped(title))


def governs(title: str) -> bool:
    """A heading over what holds for every prompt."""
    return bool(_GOVERNS.search(words(title) + " " + re.sub(r"[^a-z0-9]+", " ", title.lower())))


_PEOPLE = re.compile(
    r"\b(?:audit|gap analysis|gaps|how to|howto|usage|running|run order|using (?:this|the|these)|"
    r"instructions for (?:the )?(?:operator|human|person|owner|user|you)|"
    r"for the (?:operator|human|person|owner|reader|reviewer|maintainer)|for (?:humans|people)|"
    r"table of contents|contents|toc|index|(?:prompt|pack) (?:index|map|list|overview|"
    r"sequence|order|inventory|summary|table|schedule|graph)|sequence|sequencing|execution order|"
    r"order of execution|"
    r"order of work|schedule|timeline|calendar|effort|estimates?|budget|costs?|change ?log|"
    r"(?:revision|version|document) history|history|status|progress|sign off|approvals?|"
    r"about this (?:pack|document|file|plan)|what this (?:pack|document|file) (?:is|does|covers)|"
    r"who this|legend|before you (?:start|begin|paste|run)|after (?:the|each|all|this|you)|"
    r"troubleshooting|faq|appendix|what (?:comes )?next|next steps|closing notes?|epilogue|"
    r"retrospective|reviewer notes?|operator notes?|notes for|operating (?:manual|notes)|"
    r"parallel(?:ism|ization| lanes)?|critical path|dependency graph|milestones|risk register)\b"
)
_GOVERNS = re.compile(
    r"\b(?:govern\w*|every prompt|all prompts|each prompt|any prompt|every session|paste once|"
    r"standing|global|constitution|conventions?|ground rules|house rules|rules|constraints|"
    r"invariants|guardrails|contracts?|read first|inherit\w*|non negotiables?|preamble)\b"
)
_CHECKLIST = re.compile(
    r"\bcompletion checklist\b|^(?:pack |phase |part )?(?:\w+ )?checklist$|\bexit checklist\b|"
    r"\bclosing checklist\b|\bpack checklist\b|"
    r"\bchecklist (?:for|of) (?:the )?(?:pack|phase|part)\b"
)


def is_checklist(title: str) -> bool:
    """The list a person goes through when the prompts are done."""
    said = words(title)
    return bool(_CHECKLIST.search(said)) and not re.search(r"\bpre ?flight\b", said)
