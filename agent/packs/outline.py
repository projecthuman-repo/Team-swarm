"""The outline of a pack, and what a heading of it may be: the ways a prompt is numbered, the
parts it has, the phases it stands under (lane B, row B8)."""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, field

from .markdown import (
    FENCE,
    LABEL,
    LINK,
    Heading,
    _closes,
    _opens,
    fenced,
    fences,
    heading,
    headings,
    plain,
    words,
)

# 04-A, P04-A, X-04-A, L01, L9-00, A.1, P1.1, 9.1, 12b, 2 bis, 3; never a part of a longer word
NUMBER = (r"(?:[A-Za-z]{1,2}\d{1,2}[A-Za-z]{1,2}\d{1,2}(?!\w)|"  # W1D2
          r"(?:[A-Za-z]{1,10}\d{0,3}[-_.]){0,4}[A-Za-z]{0,4}\d{1,5}(?:[A-Za-z]|\s(?:bis|ter))?"
          r"(?:[-_.](?:[A-Za-z]\d{0,2}|\d{1,4}[A-Za-z]?|(?-i:[A-Z]{2,5})(?=\s*[—–:)|]|\s+-\s|\s*$))"
          r"|–[A-Z]){0,4}(?!\w))")  # fmt: skip
_NAMED_NUMBERS = (
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen "
    "fifteen sixteen seventeen eighteen nineteen twenty"
).split()
_ONE = rf"(?:{'|'.join(_NAMED_NUMBERS)}|[A-Z]|[IVX]{{1,5}})(?![\w°º])"
_GROUP = r"(?:phase|part|pack|stage|step|week|day|sprint|milestone|section|chapter|track|" \
         r"epic|wave|block|module|layer|lane|group|act|round|iteration|release|book|" \
         r"volume)"  # fmt: skip
# [S], (M), DONE — in front of a name
_MARKED = (r"(?i:(?:\[[^\[\]]{0,24}\]|\([^()]{1,16}\)|(?:done|wip|todo|new|open|optional|merged|"
           r"in progress)(?!\w))[\s·|:—–-]{1,5})?")  # fmt: skip
# an emoji, a box, the outline's number
_LEAD = rf"^[^\w\[(]{{0,12}}{_MARKED}(?:\d{{1,3}}(?:\.\d{{1,3}}){{0,3}}[.):]?\s+)?"
_OF = r"(?:\s*(?:/|of)\s*\d{1,4}(?!\w))?"  # 1/5, 1 of 5
# `Review: Prompt 1` speaks of one
_ABOUT = r"(?:review|appendix|annex|notes?|re|about|see|after|before|feedback|example|old|former)\b"
# [BE] Prompt 1, Backend · Prompt 1, Claude Code Prompt 1, Phase 2 / Prompt 3
_TAG = (rf"(?:\[[^\[\]]{{0,24}}\]\s*[·|:—–-]?\s*|(?:claude(?:\s+code)?|codex|cursor|agent|"
        rf"swarm|build|"
        rf"master|implementation|coding|dev)\s+|{_GROUP}\s+{NUMBER}\s*[/·|,:—–>-]+\s*|"
        rf"(?!prompt|{_ABOUT})[\w&]{{1,20}}(?:\s(?!prompt)[\w&]{{1,20}}){{0,2}}\s*[·|"
        rf"/:—–]\s*){{0,2}}")  # fmt: skip
_BY_WORD = re.compile(
    rf"{_LEAD}{_TAG}prompt(?![A-Za-z])(?:[\s#:№_–-]{{0,4}}|\s*\(?(?:(?:no|nr|id|number)\b|n[°º])\.?\s*|"
    r"\s*\((?=[\w.-]{1,12}\)))"
    rf"(?P<number>(?!packs?[-_ ])(?:{NUMBER}|{_ONE})){_OF}(?P<rest>.*)$",
    re.I)  # fmt: skip
# Session 1 prompt — …, L01 prompt: …
_BY_WORD_BEHIND = re.compile(
    rf"{_LEAD}(?:{_GROUP}|session|lane|task)?\s*(?P<number>{NUMBER})\s+prompt\b(?P<rest>\s*[—–:|-].*)$",
    re.I)  # fmt: skip
# Shelf schema (Prompt 1); Frontend (Next.js) — Prompt 2 — Page
_BY_WORD_LATE = re.compile(
    rf"(?:[—–:·|/(\[]|(?<=\s)-\s)\s?prompt[\s#:№_–-]{{0,4}}(?P<number>{NUMBER})"
    r"\s{0,3}[)\]]?(?P<rest>.*)$", re.I)  # fmt: skip
_BY_WORD_FOR = re.compile(
    rf"{_LEAD}prompt\s+for\s+(?P<number>(?=[A-Za-z]){NUMBER})(?P<rest>.*)$", re.I
)
# `Prompt 1–2 — Foundations` over the two
RANGE = re.compile(rf"{_LEAD}{_TAG}\[?prompts?(?:\s+(?:no|id|nr))?[\s#.]*(?P<first>{NUMBER})\s*"
                   rf"(?:–|—|-|to|\.\.+)\s*(?P<last>{NUMBER})(?=\s|$|[—–:.\]])", re.I)  # fmt: skip
_LINKED = re.compile(
    r"^(\W{0,12})\[((?:prompt\b|[A-Z]{0,4}-?\d)[^\[\]]{0,40})\]\s*[:—–-]?\s*(?=(\S)|$)", re.I
)
_BY_P = re.compile(_LEAD + r"(?P<number>P-?\d{1,4}[A-Za-z]?(?:[-_.](?:[A-Za-z]\d{0,2}|"
                   r"\d{1,4}[A-Za-z]?)|–[A-Z]){0,4}(?!\w))" + _OF + r"(?P<rest>.*)$")  # fmt: skip
_BY_PACK = re.compile(rf"{_LEAD}pack\s+(?P<number>{NUMBER})(?P<rest>.*)$", re.I)
_BY_ID = re.compile(
    rf"^[^\w\[(]{{0,12}}{_MARKED}(?:\d{{1,3}}[.)]\s+(?=\S*[A-Za-z]))?(?P<number>{NUMBER}){_OF}"
    r"(?P<rest>.*)$"
)
BY_TASK = re.compile(
    rf"{_LEAD}(?P<word>task|step|ticket|story|slice|work\s?(?:item|package|order)|issue|job|mission|"
    rf"session)[\s#:-]{{0,3}}(?P<number>{NUMBER}){_OF}(?P<rest>.*)$", re.I)  # fmt: skip
# Prompt: a title; Prompt — a title; Final prompt — a title
BY_TITLE = re.compile(
    rf"{_LEAD}(?:(?P<which>final|last|closing|bonus|extra|optional)\s+prompt\b\s*[—–:-]?\s*"
    r"|prompt\s*[—–:-]\s*(?=\S))(?P<rest>.*)$", re.I)  # fmt: skip
_PARTED = re.compile(r"^(?:\s*(?:[—–:.)|·•\]>,→\"“”-]|\(|\[)|\s*$)")  # what stands behind a number
_BEGINS = re.compile(r"^[\s—–:.)|·•\]>,→-]+")
GROUPED = re.compile(
    rf"^[^\w\[(]{{0,12}}{_MARKED}(?:\d[\d.]*\s+)?{_GROUP}\s*(?:{NUMBER}|{_ONE})", re.I
)
_PACKISH = re.compile(r"\bprompts?\b|\bpacks?\b|\bswarm\b|\bplaybook\b", re.I)
A_PACK = re.compile(rf"\b(?:swarm|prompt|build)\s+packs?\s+#?{NUMBER}", re.I)
PROMPTS = re.compile(
    r"\bprompt[\s-]*(?:packs?|series|set|chain|book|sequence)?s?\b|\bswarm\s+packs?\b", re.I
)
# the chapter that holds the prompts, whatever these are called
THE_PROMPTS = re.compile(r"^(?:the )?(?:claude code |swarm |agent |build |all )?prompts?"
                          r"(?: packs?| series| set| chain| sequence)?(?: for .*)?$")  # fmt: skip
RANK = re.compile(r"^\W*(?:blockers?|critical|high|medium|low|must(?: have)?|should(?: have)?|"
                   r"could(?: have)?|won[’']?t(?: have)?|nice[ -]to[ -]have|urgent|important|minor|"
                   r"major)(?:[\s-]+(?:priority|severity|impact|risks?|gaps?|items?|issues?))?\W*"
                   r"(?:\([^()]*\))?\W*$", re.I)  # fmt: skip
RANKED = re.compile(r"\b(?:gaps?|findings?|risks?|issues|problems|priorit\w+|backlog|"
                     r"triage|severity)\b|"
                     r"\baudit\b(?! (?:logs?|trails?|events?))|\breview found\b")  # fmt: skip
# numbers of what a pack speaks of: a story, a requirement, a decision, a question, a finding
THINGS = re.compile(r"^(?:US|UC|R|REQ|RQ|FR|NFR|AC|ADR|D|DEC|Q|OQ|F|INV|RISK|G|GAP|KR|EPIC|BUG|"
                     r"FAQ|N|A|S|SC|RFC)[-_.]?\d", re.I)  # fmt: skip
_VERSION = re.compile(r"v\d[\d.]*")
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
    "requirements", "specification", "details", "description", "summary", "report back", "check",
    "prompt",
}  # fmt: skip
# of these alone one is enough to tell a prompt from a chapter
TELLING = {
    "objective", "goal", "task", "your task", "the task", "what to build", "build", "implement",
    "implements", "steps", "implementation steps", "constraints", "constraints by id", "acceptance",
    "acceptance criteria", "acceptance tests", "definition of done", "done", "done when", "verify",
    "verification", "stop conditions", "stop and ask if", "scope lock", "guardrails",
    "deliverables",
    "context for claude code", "files you may create or modify", "you must not", "idempotency",
    "idempotency note", "out of scope", "tests", "verification before declaring complete",
    "files you may touch", "files that may be touched", "prompt",
}  # fmt: skip
# how a prompt in a fence begins that names no parts
_TOLD = re.compile(r"\s*(?:You are\b|You[’']re\b|Act as\b|Your (?:task|job)\b|We are\b)")
_CAPITALS = re.compile(r"^\s{0,3}([A-Z][A-Z /&-]{2,40}[A-Z])\s*(?::|$|\()")
_WORD_LABEL = re.compile(r"^\s{0,3}([A-Z][A-Za-z /'’-]{2,48}?)\s*(?:\([^()]{0,60}\)\s*)?:(?:\s|$)")
BOLD_LINE = re.compile(r"^\s{0,3}(?:>\s*)?(\*\*|__)(.{3,200}?)\1\s*:?\s*$")
NO_SPACE = re.compile(r"^\s{0,3}#{1,6}(?=[^\s#])(.*)$")  # ##Prompt 3 is no heading
MARKDOWN = re.compile(r"^\s*[`~]{3,}\s*(?:markdown|md|mdx)\b", re.I)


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
    return re.sub(r"(?<=\d[-_.])[A-Z]{1,5}$", "A", re.sub(r"\d+", "9", bare))


def grouped(title: str) -> bool:
    """`Phase 1 — …`, `# Pack 2 …`, `Part A`: what holds prompts and is none."""
    return bool(GROUPED.match(title))


def split(m: re.Match | None) -> Split | None:
    """(number, title, whether something parts them) of a heading's match."""
    if not m or _VERSION.fullmatch(number := m["number"]):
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


def _said(title: str) -> str:
    """A heading without its link or its brackets: [Prompt 1 — Shelf](p1.md), [Prompt 1] Shelf"""
    title = re.sub(r"<[/a-z][^<>]*>", "", LINK.sub(r"\1", title), flags=re.I)
    return _LINKED.sub(lambda m: f"{m[1]}{m[2]}" + (" — " if m[3] else ""), title)


def by_word(title: str) -> Split | None:
    title = _said(title)
    return split(_BY_WORD.match(title)) or split(_BY_WORD_BEHIND.match(title))


def by_word_late(title: str) -> Split | None:
    """The word stands behind the title: Shelf schema (Prompt 1), Shop (web) — Prompt 2 — Page"""
    title = _said(title)
    m = _BY_WORD_LATE.search(title)
    found = split(m)
    if not found or not found[2] or not m or not re.search(r"\w", title[: m.start()]):
        return None
    before = title[: m.start()].strip(" —–:·|/-")
    return found[0], " — ".join(t for t in (before, found[1].lstrip(")] —–:")) if t), True


def by_word_for(title: str) -> Split | None:
    """Prompt for L01 — …"""
    found = split(_BY_WORD_FOR.match(_said(title)))
    return found if found and found[2] else None


def by_p(title: str, loose: bool = False) -> Split | None:
    """`loose`: a number in two parts with no dash behind it as well: P1.1 Shelf"""
    found = split(_BY_P.match(_said(title)))
    return found if found and (found[2] or loose and re.search(r"\d[-.]", found[0])) else None


def by_pack(title: str) -> Split | None:
    found = split(_BY_PACK.match(_said(title)))
    return found if found and re.search(r"[A-Za-z]\d|\d[-.]", found[0]) else None


def by_id(title: str, loose: bool = False) -> Split | None:
    m = _BY_ID.match(_said(title))
    found = split(m)
    if not found or not m or not re.search(r"[A-Za-z]", found[0]):
        return None
    return found if loose or re.match(r"\s*[—–:.)|·•→\"“-]", m["rest"]) else None


def by_count(title: str) -> Split | None:
    found = split(_BY_ID.match(_said(title)))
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
    if found & TELLING:
        return True
    for a, b in fences(lines):
        first = next((x for x in lines[a + 1 : b] if x.strip()), "")
        if re.match(r"\s*(?:`{3,}|~{3,})\s*(?:text|txt|prompt)\b", lines[a]) or _TOLD.match(first):
            return True
    return False


# --- fences in fences ---------------------------------------------------------------------


def mended(lines: list[str]) -> tuple[list[str], list[tuple[int, int]]]:
    """(the lines, (first, last) of each block that was closed too early). A block that holds
    blocks with as many backticks is closed by the first of them, and what follows reads the
    wrong way round. Where the marks balance when the inner blocks are counted, the outer
    ones are made longer here: only for the search, the text of the prompts stays as it is."""
    out, mended_, i = list(lines), [], 0
    heads = [i for i, x in enumerate(lines) if (h := heading(x)) and by_word(plain(h[1]))]
    while i < len(lines):
        mark = _opens(lines[i])
        if not mark:
            i += 1
            continue
        plainly = next((n for n in range(i + 1, len(lines)) if _closes(lines[n], mark)), None)
        held, depth, end = False, [mark], None
        after = next((at for at in heads if at > (plainly or i)), len(lines))
        text = _TEXT_FENCE.match(lines[i])
        for n in range(i + 1, len(lines)):
            inner = _opens(lines[n])
            bare = FENCE.match(lines[n])
            if text and n < after and len(depth) == 1 and _closes(lines[n], mark) and (
                    _leads_to_a_block(lines, n, after, mark)):  # fmt: skip
                depth.append(mark)
                held = True
            elif _closes(lines[n], depth[-1]):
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


_TEXT_FENCE = re.compile(r"^\s*[`~]{3,}\s*(?:text|txt|prompt|markdown|md)\b", re.I)


def _leads_to_a_block(lines: list[str], n: int, end: int, mark: str) -> bool:
    """`Run:` and then a bare mark: a block in the block, where up to the next prompt the
    marks come out even only so."""
    above = next((x for x in reversed(lines[:n]) if x.strip()), "")
    left = sum(1 for x in lines[n + 1 : end] if _closes(x, mark))
    return above.rstrip().endswith(":") and left == 2


def underlined(lines: list[str]) -> list[str]:
    """`Prompt 3 — …` with a line of === or --- below it is a heading as well. So are the
    other short lines above one in a file that writes its prompts or its phases so."""
    out, inside, some, other = list(lines), fenced(lines), [], False
    for i, line in enumerate(lines[1:], 1):
        above = lines[i - 1].strip()
        mark = line.strip()
        if i in inside or not above or heading(above) or (i > 1 and lines[i - 2].strip()):
            continue
        if re.fullmatch(r"={3,}", mark):
            out[i - 1], out[i] = f"# {above}", ""
            other = True
        elif re.fullmatch(r"-{3,}", mark) and len(above) < 100 and not re.match(
                r"[|>*+-]\s|\d+[.)]\s*$|[`~]{3}", above):  # fmt: skip
            some.append((i, above))
    named = [by_word(plain(above)) or grouped(plain(above)) for _, above in some]
    for (i, above), sure in zip(some, named, strict=True):
        if sure or (other or any(named)) and not re.search(r"[.!?:;,]$", above):
            out[i - 1], out[i] = f"## {above}", ""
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
    if x or (BY_TITLE.match(first.title) and len(heads) > 1 and any(
            BY_TITLE.match(h.title) or by_word(h.title) for h in heads[1:])):  # fmt: skip
        return None
    beside = [h for h in heads[1:] if h.level == first.level]
    if grouped(first.title) and any(grouped(h.title) for h in beside):
        return None
    if A_PACK.search(first.title) and any(A_PACK.search(h.title) for h in beside):
        return None
    number = numbered(first.title)
    alike = [x for h in beside if (x := numbered(h.title))]
    if number and any(shape(x[0]) == shape(number[0]) for x in alike):
        return None
    return first


def _title_of_prompts(first: Heading, number: str, heads: list[Heading]) -> bool:
    """`# Prompt 2: the ledger` over the prompts 1, 2 and 3 is the name of the pack."""
    below = [
        x[0].lower() for h in heads if h.level > first.level and (x := by_word(h.title)) and x[2]
    ]
    return len(below) > 1 and number.lower() in below


def numbered(title: str) -> Split | None:
    return by_p(title) or by_pack(title) or by_id(title)


def pack_title(heads: list[Heading], extra: str = "") -> bool:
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
