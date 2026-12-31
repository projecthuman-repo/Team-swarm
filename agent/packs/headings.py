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
from dataclasses import dataclass, field

from .markdown import (
    FENCE,
    LABEL,
    Heading,
    _closes,
    _opens,
    fenced,
    fences,
    heading,
    headings,
    open_fence,
    plain,
    words,
)

# 04-A, P04-A, X-04-A, L01, L9-00, A.1, P1.1, 9.1, 12b, 2 bis, 3; never a part of a longer word
NUMBER = (r"(?:[A-Za-z]{1,10}\d{0,3}[-_.]){0,4}[A-Za-z]{0,4}\d{1,5}(?:[A-Za-z]|\s(?:bis|ter))?"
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
_LEAD = r"^[^\w\[]{0,12}(?:\d{1,3}(?:\.\d{1,3}){0,3}[.):]?\s+)?"
# [BE] Prompt 1, Backend · Prompt 1, Claude Code Prompt 1, Phase 2 / Prompt 3
_TAG = (rf"(?:\[[^\[\]]{{0,24}}\]\s*[·|:—–-]?\s*|(?:claude(?:\s+code)?|codex|cursor|agent|"
        rf"swarm|build|"
        rf"master|implementation|coding|dev)\s+|{_GROUP}\s+{NUMBER}\s*[/·|,:—–>-]+\s*|"
        rf"(?!prompt)[\w&]{{1,20}}(?:\s(?!prompt)[\w&]{{1,20}}){{0,2}}\s*[·|"
        rf"/:—–]\s*){{0,2}}")  # fmt: skip
_BY_WORD = re.compile(
    rf"{_LEAD}{_TAG}prompt(?![A-Za-z])(?:[\s#:№_–-]{{0,4}}|\s*\(?no\.?\s*)"
    rf"(?P<number>(?!packs?[-_ ])(?:{NUMBER}|{_ONE}))(?:\s*(?:/|"
    rf"of)\s*\d{{1,4}}(?!\w))?(?P<rest>.*)$",
    re.I)  # fmt: skip
_BY_P = re.compile(_LEAD + r"(?P<number>P-?\d{1,4}[A-Za-z]?(?:[-_.](?:[A-Za-z]\d{0,2}|"
                   r"\d{1,4}[A-Za-z]?)|–[A-Z]){0,4}(?!\w))(?P<rest>.*)$")  # fmt: skip
_BY_PACK = re.compile(rf"{_LEAD}pack\s+(?P<number>{NUMBER})(?P<rest>.*)$", re.I)
_BY_ID = re.compile(
    rf"^[^\w]{{0,12}}(?:\d{{1,3}}[.)]\s+(?=\S*[A-Za-z]))?(?P<number>{NUMBER})(?P<rest>.*)$"
)
_BY_TASK = re.compile(
    rf"{_LEAD}(?P<word>task|step|ticket|story|slice|work\s?(?:item|package|order)|issue|job|mission|"
    rf"session)[\s#:-]{{0,3}}(?P<number>{NUMBER})(?P<rest>.*)$", re.I)  # fmt: skip
# Prompt: a title; Prompt — a title; Final prompt — a title
_BY_TITLE = re.compile(
    rf"{_LEAD}(?:(?P<which>final|last|closing|bonus|extra|optional)\s+prompt\b\s*[—–:-]?\s*"
    r"|prompt\s*[—–:-]\s*(?=\S))(?P<rest>.*)$", re.I)  # fmt: skip
_PARTED = re.compile(r"^(?:\s*(?:[—–:.)|·•\]>,-]|\(|\[)|\s*$)")  # what stands behind a number
_BEGINS = re.compile(r"^[\s—–:.)|·•\]>,-]+")
_GROUPED = re.compile(rf"^[^\w]{{0,12}}(?:\d[\d.]*\s+)?{_GROUP}\s*(?:{NUMBER}|{_ONE})", re.I)
_PACKISH = re.compile(r"\bprompts?\b|\bpacks?\b|\bswarm\b|\bplaybook\b", re.I)
_A_PACK = re.compile(rf"\b(?:swarm|prompt|build)\s+packs?\s+#?{NUMBER}", re.I)
_PROMPTS = re.compile(
    r"\bprompt[\s-]*(?:packs?|series|set|chain|book|sequence)?s?\b|\bswarm\s+packs?\b", re.I
)
# the chapter that holds the prompts, whatever these are called
_THE_PROMPTS = re.compile(r"^(?:the )?(?:claude code |swarm |agent |build |all )?prompts?"
                          r"(?: packs?| series| set| chain| sequence)?(?: for .*)?$")  # fmt: skip
_RANK = re.compile(r"^\W*(?:blockers?|critical|high|medium|low|must(?: have)?|should(?: have)?|"
                   r"could(?: have)?|won[’']?t(?: have)?|nice[ -]to[ -]have|urgent|important|minor|"
                   r"major)(?:[\s-]+(?:priority|severity|impact|risks?|gaps?|items?|issues?))?\W*"
                   r"(?:\([^()]*\))?\W*$", re.I)  # fmt: skip
_RANKED = re.compile(r"\b(?:gaps?|findings?|risks?|issues|problems|priorit\w+|backlog|"
                     r"triage|severity)\b|"
                     r"\baudit\b(?! (?:logs?|trails?|events?))|\breview found\b")  # fmt: skip
# numbers of what a pack speaks of: a story, a requirement, a decision, a question, a finding
_THINGS = re.compile(r"^(?:US|UC|R|REQ|RQ|FR|NFR|AC|ADR|D|DEC|Q|OQ|F|INV|RISK|G|GAP|KR|EPIC|BUG|"
                     r"FAQ|N|A|S|SC|RFC)[-_.]?\d", re.I)  # fmt: skip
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
_NO_SPACE = re.compile(r"^\s{0,3}#{1,6}(?=[^\s#])(.*)$")  # ##Prompt 3 is no heading
_MARKDOWN = re.compile(r"^\s*[`~]{3,}\s*(?:markdown|md|mdx)\b", re.I)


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
    title: str = ""  # what the header says, for a file that has no title of its own
    doubts: list[tuple[int, str]] = field(default_factory=list)  # (index, what is wrong)
    notes: list[tuple[int, str]] = field(default_factory=list)


Split = tuple[str, str, bool]  # (number, title, whether something parts them)


def shape(number: str) -> str:
    """What two numbers of one series have in common: L01 and L02b, 04-A and 04-B; not D1 and
    L01. P04-A and 04-A are one."""
    bare = re.sub(r"^P-?(?=\d)", "", number.upper())
    bare = re.sub(r"(?:(?<=\d)[A-Z]| (?:BIS|TER))$", "", bare)
    return re.sub(r"(?<=[-_.])[A-Z]$", "A", re.sub(r"\d+", "9", bare))


def grouped(title: str) -> bool:
    """`Phase 1 — …`, `# Pack 2 …`, `Part A`: what holds prompts and is none."""
    return bool(_GROUPED.match(title))


def _split(m: re.Match | None) -> Split | None:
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
    number = re.sub(r"\s+", "-", number.replace("–", "-"))
    return number, _BEGINS.sub("", rest).strip(), parted


def by_word(title: str) -> Split | None:
    return _split(_BY_WORD.match(title))


def _by_p(title: str) -> Split | None:
    found = _split(_BY_P.match(title))
    return found if found and found[2] else None


def _by_pack(title: str) -> Split | None:
    found = _split(_BY_PACK.match(title))
    return found if found and found[2] and re.search(r"[A-Za-z]|\d[-.]", found[0]) else None


def _by_id(title: str) -> Split | None:
    m = _BY_ID.match(title)
    found = _split(m)
    lettered = found and re.search(r"[A-Za-z]", found[0]) and re.match(
        r"\s*[—–:.)|·•-]", m["rest"])  # type: ignore[index] # fmt: skip
    return found if lettered else None


def _by_count(title: str) -> Split | None:
    found = _split(_BY_ID.match(title))
    if not found or not re.fullmatch(r"\d{1,3}(?:\.\d{1,3}){0,3}", found[0]):
        return None
    return found if found[2] or "." in found[0] else None  # 3. Shelf, 2.1 Shelf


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


# --- the outline --------------------------------------------------------------------------------


def title_of(heads: list[Heading]) -> Heading | None:
    """The title of the file: its first heading, below no other level. A prompt by the word is
    none, nor is `# Part A` with a `# Part B` after it, or the first of several P1, P2, …"""
    if not heads:
        return None
    first = heads[0]
    if any(h.level < first.level for h in heads):
        return None
    if (x := by_word(first.title)) and _title_of_prompts(first, x[0], heads):
        return first
    if x or (_BY_TITLE.match(first.title) and len(heads) > 1 and any(
            _BY_TITLE.match(h.title) or by_word(h.title) for h in heads[1:])):  # fmt: skip
        return None
    beside = [h for h in heads[1:] if h.level == first.level]
    if grouped(first.title) and any(grouped(h.title) for h in beside):
        return None
    if _A_PACK.search(first.title) and any(_A_PACK.search(h.title) for h in beside):
        return None
    number = _numbered(first.title)
    alike = [x for h in beside if (x := _numbered(h.title))]
    if number and any(shape(x[0]) == shape(number[0]) for x in alike):
        return None
    return first


def _title_of_prompts(first: Heading, number: str, heads: list[Heading]) -> bool:
    """`# Prompt 2: the ledger` over the prompts 1, 2 and 3 is the name of the pack."""
    below = [
        x[0].lower() for h in heads if h.level > first.level and (x := by_word(h.title)) and x[2]
    ]
    return len(below) > 1 and number.lower() in below


def _numbered(title: str) -> Split | None:
    return _by_p(title) or _by_pack(title) or _by_id(title)


def _pack_title(heads: list[Heading], extra: str = "") -> bool:
    first = [h.title for h in heads if h.level == 1][:1] or [h.title for h in heads[:1]]
    return any(_PACKISH.search(t) for t in [*first, extra] if t)


class Outline:
    """The headings of a file, and what stands below each."""

    def __init__(self, lines: list[str], heads: list[Heading] | None = None) -> None:
        self.lines = lines
        self.heads = headings(lines) if heads is None else heads
        self.title = title_of(self.heads)
        self.rest = [h for h in self.heads if h is not self.title]
        self.over: dict[int, list[Heading]] = {}  # the headings one stands under, nearest first
        self._ends: dict[int, int] = {}
        stack: list[Heading] = []
        for h in self.heads:
            while stack and stack[-1].level >= h.level:
                self._ends[stack.pop().at] = h.at
            self.over[h.at] = stack[::-1]
            stack.append(h)
        for h in stack:
            self._ends[h.at] = len(lines)
        self.index = {h.at: n for n, h in enumerate(self.heads)}

    def end(self, h: Heading) -> int:
        """Where the next heading of its level or above stands."""
        return self._ends[h.at]

    def body(self, h: Heading) -> list[str]:
        return self.lines[h.at + 1 : self.end(h)]

    def own(self, h: Heading) -> list[str]:
        """What stands below it, above the first heading."""
        n = self.index[h.at] + 1
        after = self.heads[n].at if n < len(self.heads) else len(self.lines)
        return self.lines[h.at + 1 : after]

    def below(self, h: Heading, some: Iterable[Heading]) -> list[Heading]:
        end = self.end(h)
        return [x for x in some if h.at < x.at < end]


# --- the search ---------------------------------------------------------------------------------


def find(lines: list[str], title: str = "") -> Found:
    """The headings of `lines` that name prompts. `title`: that of the header."""
    out = Outline(lines)
    found = _by_the_word(out)
    if not found.marks:
        found = _by_a_number(out, title) or _bold(lines) or _by_place(out, title) or Found()
    if found.marks:
        found.notes += _others(out, found)
        found.marks, again = _no_index(out, found.marks)
        found.notes += again
    return found


Named_ = tuple[Heading, Split]


def _mark(h: Heading, x: Split, kind: str) -> Mark:
    return Mark(h.at, h.level, x[0], x[1], kind)


def _by_the_word(out: Outline) -> Found:
    """The word names them. A number alone names one beside them when it is of their series."""
    named = [(h, x) for h in out.rest if (x := by_word(h.title))]
    free = [(h, m) for h in out.rest if not by_word(h.title) and (m := _BY_TITLE.match(h.title))]
    found = Found(kind="word")
    if not named:
        free = [(h, m) for h, m in free if not out.below(h, [g for g, _ in free])]
        found.marks = [Mark(h.at, h.level, str(n), m["rest"].strip(), "title")
                       for n, (h, m) in enumerate(free, 1)]  # fmt: skip
        return found
    parted = {x[0].lower() for _, x in named if x[2]}
    taken: list[Named_] = []
    for h, x in named:
        above = _inside(out, h, taken)
        if not x[2] and x[0].lower() in parted:  # Prompt 3 acceptance notes, beside Prompt 3 — …
            found.notes.append((h.at, f"“{h.title}” speaks of prompt {x[0]} and begins none"))
        elif above is None or _in_its_place(out, h, x, named, above, found):
            taken.append((h, x))
    taken = _without_holders(out, taken, found)
    taken += _of_their_series(out, taken, found)
    taken.sort(key=lambda t: t[0].at)
    found.marks = [_mark(h, x, "word") for h, x in taken]
    for h, m in free:  # Prompt — Clean up, Final prompt: it gets the next number
        if any(t.level == h.level for t, _ in taken) and _inside(out, h, taken) is None:
            found.marks.append(Mark(h.at, h.level, "", m["rest"].strip(), "title"))
    found.marks.sort(key=lambda m: m.at)
    _counted_on(found)
    return found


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
    levels = {h.level for h, _ in taken}
    have = {re.sub(r"^p-?(?=\d)", "", x[0].lower()) for _, x in taken}
    marks = [h for h, _ in taken]
    parents = {out.over[h.at][0].at if out.over[h.at] else -1 for h in marks}
    more: list[Named_] = []
    for h in out.rest:
        x = None if by_word(h.title) else _by_p(h.title) or _by_id(h.title)
        if not x or h in marks or grouped(h.title) or out.below(h, marks) or _ranked(out, h, x):
            continue
        if _inside(out, h, taken) or re.sub(r"^p-?(?=\d)", "", x[0].lower()) in have:
            continue
        like = like_a_prompt(out.body(h))
        beside = (out.over[h.at][0].at if out.over[h.at] else -1) in parents and h.level in levels
        if shape(x[0]) in shapes and (like or beside):
            more.append((h, x))
        elif beside and like and not _THINGS.match(x[0]):
            found.doubts.append((h.at, f"“{h.title}” stands among the prompts and is not called "
                                       f"one: is it one? (## Prompt {x[0]} — … if it "
                                       f"is)"))  # fmt: skip
    return more


def _ranked(out: Outline, h: Heading, x: Split) -> bool:
    """`### P0 — Blockers`, or any P1 in an audit: a rank, no prompt."""
    if not re.fullmatch(r"P[0-5]", x[0]):
        return False
    return bool(_RANK.match(x[1])) or any(_RANKED.search(words(up.title)) for up in out.over[h.at]
                                          if up is not out.title)  # fmt: skip


def _by_a_number(out: Outline, title: str) -> Found | None:
    """No heading says `prompt`: the numbers do, P1.1, Pack L9-00, 04-A, L01."""
    chapter = next((h for h in out.rest if _PROMPTS.search(h.title)), None)
    pack = _pack_title(out.heads, title)
    series: dict[str, list[tuple[Heading, Split, str]]] = {}
    for h in out.rest:
        if x := _by_p(h.title):
            kind = "number"
        elif (x := _by_pack(h.title)) and chapter and h.at > chapter.at:
            kind = "pack"
        elif not grouped(h.title) and (x := _by_id(h.title)):
            kind = "id"
        else:
            continue
        if not _ranked(out, h, x):
            by_p = "P" if kind == "number" else ""
            series.setdefault(by_p + shape(x[0]), []).append((h, x, kind))
    everyone = [h for some in series.values() for h, _, _ in some]
    fit = []
    for some in series.values():
        heads = [h for h, _, _ in some]
        kind = some[0][2]
        over = [h for h in heads if _holds(out, h, [g for g in everyone if g not in heads])]
        if len(over) * 2 >= len(heads):
            continue  # the phases
        some = [one for one in some if one[0] not in over]
        like = sum(like_a_prompt(out.body(h)) for h, _, _ in some) * 2 >= len(some)
        in_it = chapter is not None and all(h.at > chapter.at for h in heads)
        things = bool(_THINGS.match(some[0][1][0]))
        parts = sum(len(parts_in(out.body(h))) for h, _, _ in some) / len(some)
        alone = len(some) > 1 and _alone(out, [h for h, _, _ in some])
        if things and not like or not (like or in_it or pack or alone):
            continue
        if kind == "id" and not (pack or in_it or alone) and (parts < 2 or len(some) < 2):
            continue
        fit.append((not things, like, in_it, parts, len(some), some))
    if not fit:
        return None
    best = max(fit, key=lambda f: f[:5])[5]
    levels = {h.level for h, _, _ in best}
    found = Found(kind=best[0][2])
    for *_, like, _, _, _, some in ((*f[:1], *f[1:]) for f in fit):
        if some is best or not like:
            continue  # DB1, API1, AUTH1: series of their own on the level of the others
        for h, x, kind in some:
            if h.level in levels and not _THINGS.match(x[0]) and not any(
                    h in out.below(b, [h]) for b, _, _ in best):  # fmt: skip
                best = [*best, (h, x, kind)]
    found.marks = [_mark(h, x, kind) for h, x, kind in sorted(best, key=lambda t: t[0].at)]
    return _nested(out, found)


def _alone(out: Outline, heads: list[Heading]) -> bool:
    """Whether no other heading stands on the level of these, or above, but the title."""
    level = max(h.level for h in heads)
    return all(h in heads for h in out.rest if h.level <= level)


def _holds(out: Outline, h: Heading, others: list[Heading]) -> bool:
    """Whether a numbered heading is the phase over other numbered ones: it is, unless it says
    itself what a prompt says and they do not."""
    below = out.below(h, others)
    if not below:
        return False
    own = parts_in(out.own(h)) - {"goal", "goals", "context", "why", "purpose", "depends on",
                                  "dependencies", "exit criteria", "scope", "constraints", "rules",
                                  "out of scope", "deliverables", "summary", "gates"}  # fmt: skip
    return not (own & _TELLING) or all(like_a_prompt(out.body(g)) for g in below)


def _nested(out: Outline, found: Found) -> Found:
    """Of one series: a number in a prompt that goes on with the prompt's own is a part of it."""
    marks, drop = found.marks, set()
    heads = {h.at: h for h in out.heads}
    for m in marks:
        below = [x for x in marks if x.at in {h.at for h in out.below(heads[m.at], out.heads)}]
        parts = [x for x in below if re.match(rf"{re.escape(m.number)}[-_.]\w", x.number, re.I)
                 or x.number.lower() == m.number.lower()]  # fmt: skip
        for x in parts:
            drop.add(x.at)
            found.notes.append((x.at, f"“{heads[x.at].title}” is a part of prompt {m.number}"))
    found.marks = [m for m in marks if m.at not in drop]
    return found


def _by_place(out: Outline, title: str) -> Found | None:
    """The headings in the chapter `Prompts`; tasks and counted headings under a pack's title."""
    for h in out.rest:
        if _THE_PROMPTS.match(re.sub(r"^\d[\d ]*", "", words(h.title))):
            below = [g for g in out.below(h, out.rest) if out.over[g.at][0] is h]
            counted = [(g, x) for g in below if (x := _by_count(g.title))]
            if counted and len(counted) == len(below):
                return Found([_mark(g, x, "count") for g, x in counted], "count")
            if below and not counted and not any(for_people(g.title) or governs(g.title)
                                                 for g in below):  # fmt: skip
                return Found([Mark(g.at, g.level, str(n), g.title, "place")
                              for n, g in enumerate(below, 1)], "place")  # fmt: skip
    if not _pack_title(out.heads, title):
        return None
    tasks: dict[tuple[bool, str], list[Named_]] = {}
    for h in out.rest:
        m = _BY_TASK.match(h.title)
        if m and (x := _split(m)) and x[2]:
            word = m["word"].lower()
            tasks.setdefault((word in ("step", "session"), word), []).append((h, x))
    for key in sorted(tasks):
        some = tasks[key]
        level = min(h.level for h, _ in some)
        if found := _of_level(out, [t for t in some if t[0].level == level], level, "task"):
            return found
    some = [(h, x) for h in out.rest if (x := _by_count(h.title))]
    for level in sorted({h.level for h, _ in some}):
        if found := _of_level(out, [t for t in some if t[0].level == level], level, "count"):
            return found
    return None


def _of_level(out: Outline, some: list[Named_], level: int, kind: str) -> Found | None:
    """The counted headings of one level. Of the chapters 1 to 9 the prompts are those that have
    what a prompt has."""
    taken = [h for h, _ in some]
    like = [n for n, h in enumerate(taken) if like_a_prompt(out.body(h))]
    if len(like) < 2 or kind == "task" and len(like) * 2 < len(some):
        return None
    if kind == "task":
        return Found([_mark(h, x, kind) for h, x in some], kind)
    run = some[like[0] : like[-1] + 1]
    found = Found([_mark(h, x, kind) for h, x in run], kind)
    if len(run) < len(some) * 0.4 and len(like) < 3 or len(like) * 2 < len(run):
        return None
    for n, (h, _) in enumerate(run, like[0]):
        if n not in like:
            found.doubts.append((h.at, f"“{h.title}” stands between two prompts and has nothing a "
                                       "prompt has: is it one? (## Prompt 1 — … names "
                                       "one)"))  # fmt: skip
    return found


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
    heads = {h.at: h.title for h in out.heads}
    drop: dict[int, str] = {}
    for at, some in areas.items():
        others = {(m.number.lower(), m.title.lower()): m for a, more in areas.items() if a != at
                  for m in more if m.at not in drop}  # fmt: skip
        twins = [others.get((m.number.lower(), m.title.lower())) for m in some]
        called = at in heads and for_people(heads[at])
        if all(twins) and (called or all(said[m.at] < said[t.at] and said[m.at] < 4  # type: ignore[union-attr]
                                         for m, t in zip(some, twins, strict=True))):  # fmt: skip
            drop |= {m.at: f"“{heads.get(m.at, m.title)}” stands in an overview: it begins "
                           f"no prompt"
                     for m in some}  # fmt: skip
    return [m for m in marks if m.at not in drop], sorted(drop.items())


def _others(out: Outline, found: Found) -> list[tuple[int, str]]:
    """What is numbered as well and was not taken: one note for all of them."""
    at = {m.at for m in found.marks} | {i for i, _ in (*found.notes, *found.doubts)}
    marks = [h for h in out.heads if h.at in at]
    left = [h for h in out.rest if h.at not in at and _numbered(h.title) and not grouped(h.title)
            and not out.below(h, marks) and not any(h in out.below(m,
            [h]) for m in marks)]  # fmt: skip
    if not left:
        return []
    shown = ", ".join(f"“{h.title}”" for h in left[:5]) + (f" and {len(left) - 5} more"
                                                           if len(left) > 5 else "")  # fmt: skip
    return [(left[0].at, f"numbered, and no prompt: {shown}")]


# --- what else looks like one -------------------------------------------------------------


def digits_of(number: str) -> tuple[str, int, str] | None:
    """(what stands before the last count, the count, the letters behind it)."""
    m = re.match(r"^(.*?)(\d+|(?<=[-_.\d])[A-Za-z]|^[A-Z])$", number)
    if not m:
        return None
    last = m[2]
    return m[1].lower(), int(last) if last.isdigit() else ord(last.upper()) - 64, (
        "9" if last.isdigit() else "A")  # fmt: skip


def missing(numbers: list[str]) -> list[tuple[str, str, str]]:
    """(the one before, the one after, the first number that is not there) of each gap."""
    found = []
    for a, b in zip(numbers, numbers[1:], strict=False):
        x, y = digits_of(a), digits_of(b)
        if x and y and x[0] == y[0] and x[2] == y[2] and y[1] > x[1] + 1:
            n = x[1] + 1
            width = len(re.search(r"(\d+|[A-Za-z])$", a)[1])  # type: ignore[index]
            last = str(n).zfill(width) if x[2] == "9" else chr(64 + n)
            found.append((a, b, a[: len(a) - width] + last))
    return found


def earlier(number: str, other: str) -> bool:
    """Whether 02-A or P1.2 counts before the other, written alike."""
    a, b = digits_of(number), digits_of(other)
    return bool(a and b and (a[0], a[2]) == (b[0], b[2]) and a[1] < b[1])


def _next_after(last: tuple[str, int, str], number: str) -> bool:
    d = digits_of(number)
    return bool(d and d[0] == last[0] and d[1] == last[1] + 1)


def _name_in(line: str, kind: str) -> Split | None:
    """The prompt that a line would begin were it a heading: ##Prompt 3 — …, **Prompt 3 — …**"""
    m = _NO_SPACE.match(line) or _BOLD_LINE.match(line)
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
            if x and x[0].lower() not in have and (_NO_SPACE.match(line) or wanted(x[0])):
                yield i, (f"“{plain(line).lstrip('# ')}” begins like prompt {x[0]} and is no "
                          "heading (## Prompt …)")  # fmt: skip
            continue
        h = heading(line)
        x = (by_word(plain(h[1])) or found.kind != "word" and _numbered(plain(h[1]))) if h else None
        if not x or x[0].lower() in have or not (h[0] in levels or by_word(plain(h[1]))):  # type: ignore[index]
            continue
        if broken is not None and i >= broken:
            yield broken, "this fence is never closed, and prompts stand below it"
            return
        written = bool(_MARKDOWN.match(lines[inside[i][0]]))  # a file that a prompt asks for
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


# --- what a heading is over -----------------------------------------------------------------


def bare(title: str) -> str:
    """The words of a heading without the outline's number."""
    return re.sub(r"^\d{1,3}(?: \d{1,3}){0,2} (?=[a-z])", "", words(title))


_CLOSING = re.compile(
    r"^(?:appendix|appendices|closing|glossary|change ?log|(?:revision|version|document) history|"
    r"epilogue|how to (?:run|use)|running|using|gap audit|gap analysis|what (?:comes )?next|"
    r"next steps|references|notes for (?:me|you|the)|for (?:me|you|the)|end of (?:the "
    r")?(?:pack|file))\b"
)
_CONTENTS = re.compile(r"^(?:table of )?contents$|^toc$|^index$")


def closes(title: str) -> bool:
    """A heading that stands at the end of a file, on whatever level: an appendix, a glossary."""
    return bool(_CLOSING.search(bare(title)))


def is_contents(title: str) -> bool:
    return bool(_CONTENTS.search(bare(title)))


def for_people(title: str) -> bool:
    """A heading over what a person reads: an audit, how to run the pack, an index."""
    return bool(_PEOPLE.search(bare(title))) and not (governs(title) or grouped(title))


def governs(title: str) -> bool:
    """A heading over what holds for every prompt."""
    return bool(_GOVERNS.search(words(title) + " " + re.sub(r"[^a-z0-9]+", " ", title.lower())))


def for_every(title: str) -> bool:
    """One that says so itself, wherever it stands."""
    return bool(_EVERY.search(re.sub(r"[^a-z0-9]+", " ", title.lower())))


_THIS = r"(?:this|the|these|your|each|all)"
_PEOPLE = re.compile(
    r"\baudit\b(?! (?:logs?|trails?|events?|records?|tables?|services?|entr|apis?|schemas?|"
    r"ledger))|"
    r"\bgap analysis\b|^(?:the |open |known )?gaps\b|"
    rf"\bhow (?:to|i|we|you) (?:run|use|paste|work|read|apply)\b|\bhowto\b|\busage\b|"
    rf"\bhow {_THIS} (?:packs?|documents?|files?|plans?|prompts?) (?:works?|is used|are "
    rf"used|runs?|is run)|"
    rf"^(?:running|using|pasting|working through)\b|\brun(?:ning)? order\b|"
    r"\binstructions for (?:the )?(?:operator|human|person|owner|user|you)\b|"
    r"\bfor (?:the )?(?:operator|human|humans|people|person|owner|reader|reviewer|maintainer)s?$|"
    r"\bfor (?:me|you|humans|people)$|"
    r"^(?:table of )?contents$|^toc$|^index$|\bat a glance$|"
    r"\b(?:prompt|pack|prompts|packs) (?:index|map|list|overview|sequence|order|inventory|summary|"
    r"table|schedule|graph)\b|^(?:execution |run |work )?(?:order|sequence|sequencing)$|"
    r"\border of (?:execution|work)\b|"
    r"^(?:the )?(?:schedule|timeline|calendar|budget|costs?|estimates?|efforts?|status|progress|"
    r"history|legend|approvals?|sign offs?|milestones|risk register|critical path|epilogue|"
    r"dependency graph|troubleshooting|faq|retrospective)$|"
    r"\b(?:effort|time|cost) estimates?\b|^(?:current|project) status$|^change ?log\b|"
    r"^(?:revision|version|document) history$|"
    rf"^about {_THIS} (?:pack|document|file|plan)\b|"
    r"^what this (?:pack|document|file) (?:is|does|covers)\b|^who this\b|"
    r"^before you (?:start|begin|paste|run)\b|^after (?:the|each|all|this|you)\b|"
    r"^appendix\b|^what (?:comes )?next\b|^next steps\b|^closing (?:notes?|words?|remarks?)$|"
    r"\bretrospective$|\b(?:reviewer|operator|personal|private) notes?$|^notes for (?:me|"
    r"you|the)\b|"
    r"\boperating (?:manual|notes)\b|^parallel(?:ism|ization| lanes)?$|"
    r"^open questions?\b|^questions (?:for|to)\b"
)
_GOVERNS = re.compile(
    r"\b(?:govern\w*|every prompt|all prompts|each prompt|any prompt|every session|paste once|"
    r"standing|global|constitution|conventions?|ground rules|house rules|rules|constraints|"
    r"invariants|guardrails|contracts?|read first|inherit\w*|non negotiables?|preamble)\b"
)
_EVERY = re.compile(r"\b(?:every|all|each|any) (?:of the )?(?:prompts?|packs?|sessions?|tasks?)\b|"
                    r"\bstanding\b|\bpaste once\b|\bgoverns?\b")  # fmt: skip
_CHECKLIST = re.compile(
    r"\bcompletion checklist\b|^(?:pack |phase |part )?(?:\w+ )?checklist$|\bexit checklist\b|"
    r"\bclosing checklist\b|\bpack checklist\b|"
    r"\bchecklist (?:for|of) (?:the )?(?:pack|phase|part)\b"
)


def is_checklist(title: str) -> bool:
    """The list a person goes through when the prompts are done."""
    said = words(title)
    return bool(_CHECKLIST.search(said)) and not re.search(r"\bpre ?flight\b", said)
