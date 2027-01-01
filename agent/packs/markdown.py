"""The little of Markdown the pack forms stand on: headings, fences, labels, lists."""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field

# at any depth of a list, and on the line of its item too: 1. ```sh
FENCE = re.compile(r"^\s*(?:(?:[-*+]|\d{1,3}[.)])\s+)?(`{3,}|~{3,})(.*)$")
HEADING = re.compile(r"^ {0,3}(#{1,6})[ \t]+(\S.*)$")
ITEM = re.compile(r"^\s*(?:[-*+]|\d{1,3}[.)])\s+(?:\[[ xX]\]\s+)?(.*)$")
# **Steps**, **Steps:** text, __Steps.__ text
LABEL = re.compile(r"^\s*(?:(?:[-*+]|\d{1,3}[.)])\s+)?(\*\*|__)(.{1,60}?)\1\s*[:.—–-]?\s*(.*)$")
PLAIN_LABEL = re.compile(r"^([A-Za-z][A-Za-z '/()-]{2,40}):(?:\s+(.*))?$")
BRACKETS = re.compile(r"\([^()]*(?:\([^()]*\)[^()]*)*\)")  # (a word), (one (and one in it))
# a run of backticks is closed by one of the same length, no part of a longer one
CODE = re.compile(r"(?<!`)(`+)(?!`)(.+?)(?<!`)\1(?!`)", re.S)
_NUMBER = re.compile(r"^\W*(?:\d{1,3}|[A-Za-z])[.)]\s+")  # ### 3. Steps
RULER = re.compile(r"^\|?[\s:|-]*-[\s:|-]*$")  # the line below a table's head
LINK = re.compile(r"\[([^\[\]]{0,300})\]\([^()\s]{1,300}\)")


@dataclass(frozen=True)
class Heading:
    at: int  # index of its line, from 0
    level: int
    title: str


def heading(line: str) -> tuple[int, str] | None:
    """(level, title as written) of a heading's line."""
    m = HEADING.match(line)
    if not m:
        return None
    title = m[2].rstrip()
    bare = title.rstrip("#")
    return len(m[1]), title if bare and not bare[-1:].isspace() else bare.rstrip()


def _opens(line: str) -> str:
    """The mark of the fence that opens here, or ""."""
    m = FENCE.match(line)
    return m[1] if m and not (m[1][0] == "`" and "`" in m[2]) else ""


def _closes(line: str, mark: str) -> bool:
    bare = line.strip()
    return len(bare) >= len(mark) and not bare.strip(mark[0])


def _fences(lines: list[str]) -> tuple[list[tuple[int, int]], int | None]:
    found: list[tuple[int, int]] = []
    start, mark = None, ""
    for i, line in enumerate(lines):
        if start is None:
            if mark := _opens(line):
                start = i
        elif _closes(line, mark):
            found.append((start, i))
            start = None
    return found, start


def uncommented(lines: list[str]) -> tuple[list[str], list[int], int | None]:
    """(the lines without what stands in <!-- -->, the lines where one begins, the line of
    one that nothing closes). In a fence or a code span it is text."""
    out: list[str] = []
    begins: list[int] = []
    mark, inside = "", False
    for i, line in enumerate(lines):
        if mark:
            mark = "" if _closes(line, mark) else mark
        elif not inside and (mark := _opens(line)):
            pass
        elif inside or "<!--" in line:
            kept, at = "", 0
            hidden = CODE.sub(lambda m: " " * len(m[0]), line)
            while at < len(line):
                if inside:
                    end = line.find("-->", at)
                    at, inside = (end + 3, False) if end >= 0 else (len(line), True)
                    continue
                start = hidden.find("<!--", at)
                kept += line[at : start if start >= 0 else None]
                if start < 0:
                    break
                begins.append(i)
                at, inside = start + 2, True  # <!--> is one, whole
            line = kept if kept.strip() else ""
        out.append(line)
    return out, begins, begins[-1] if inside else None


def fences(lines: list[str]) -> list[tuple[int, int]]:
    """(first, last) line of every fenced block, its marks included; an open one ends
    with the text."""
    found, start = _fences(lines)
    return found if start is None else [*found, (start, len(lines) - 1)]


def open_fence(lines: list[str]) -> int | None:
    """The line of a fence that nothing closes."""
    return _fences(lines)[1]


def fenced(lines: list[str]) -> set[int]:
    """The index of every line in a fenced block."""
    return {i for first, last in fences(lines) for i in range(first, last + 1)}


def headings(lines: list[str]) -> list[Heading]:
    skip = fenced(lines)
    found = []
    for i, line in enumerate(lines):
        h = None if i in skip else heading(line)
        if h:
            found.append(Heading(i, h[0], _SINGLE.sub(r"\2", plain(_written(h[1])))))
    return found


# *Prompt 1* — …, _Prompt 1_ — …
_SINGLE = re.compile(r"(?<![\w*_])([*_])(?=[^\s*_])([^*_]*?[^\s*_])\1(?![\w*_])")


def _written(title: str) -> str:
    """With the blanks and hyphens of a keyboard: a word processor puts others."""
    return re.sub("[\u2010\u2011]", "-", re.sub("[\u00a0\u2007\u202f]", " ", title))


def plain(text: str) -> str:
    """Without emphasis marks and backticks. `__` marks emphasis around words, not in
    a name like __init__.py or test_post__twice."""
    text = re.sub(r"^\s*__([^_].*?)__(\s*[:.]?)\s*$", r"\1\2", text)
    text = re.sub(r"(?<!\w)__(?=\S)([^_`]*?\s[^_`]*?)(?<=\S)__(?!\w)", r"\1", text)
    return re.sub(r"\*\*|`", "", text).strip()


def words(text: str) -> str:
    """For comparing a section's name: lower case, no punctuation, no bracketed remark."""
    text = BRACKETS.sub(" ", plain(text)).lower()
    return " ".join(re.sub(r"[^a-z0-9]+", " ", text).split())


def named(text: str, names: dict[str, str]) -> str:
    """The section `text` names, with or without a number before it, or ""."""
    return names.get(words(text)) or names.get(words(_NUMBER.sub("", plain(text)))) or ""


# labels that begin another part of a prompt, whatever its form. Only these: a label nobody
# knows (Note: …) may stand above more of the same part, and names lost there are checks lost
OTHERS = {
    "rollback", "roll back", "out of scope", "non goals", "not in scope", "context", "background",
    "objective", "steps", "implementation steps", "constraints", "you will need", "if it fails",
    "idempotency", "idempotency note",
}  # fmt: skip


@dataclass
class Section:
    name: str
    at: int  # the line that names it
    lines: list[tuple[int, str]]  # (index, text), what follows on that line included

    def text(self) -> str:
        return "\n".join(line for _, line in self.lines).strip()


def sections(lines: list[str], span: range, names: dict[str, str]) -> list[Section]:
    """The named sections of `span`, in order. A name stands in a heading, in bold at
    the start of a line, or alone before a colon. Another heading of the section's own
    level or above ends it, and so does the label of another part (Rollback: …); what is
    below that belongs to no section. A label in a list is text of the section the list is
    in, unless the sections are such a list themselves."""
    skip = fenced(lines[span.start : span.stop])
    found: list[Section] = []
    level = 6
    in_one = by_heading = in_list = False
    for i in span:
        line, name, rest, h, other = lines[i], "", "", None, False
        if i - span.start not in skip:
            if h := heading(line):
                name = named(h[1], names)
            elif (m := LABEL.match(line)) and not (in_one and not in_list and ITEM.match(line)):
                name, rest = named(m[2], names), m[3]
                other = words(m[2]) in OTHERS
            elif m := PLAIN_LABEL.match(line):
                name, rest = named(m[1], names), m[2] or ""
                other = words(m[1]) in OTHERS
        if name and not h and in_one and by_heading and name == found[-1].name:
            name = ""  # ### Context, and **Background:** below it
            other = False
        if name:
            found.append(Section(name, i, [(i, rest)] if rest.strip() else []))
            level, in_one, by_heading = (h[0] if h else 6), True, bool(h)
            in_list = not h and bool(ITEM.match(line))
        elif other or (h and h[0] <= level):
            in_one = False
        elif in_one:
            found[-1].lines.append((i, line))
    return found


@dataclass
class Block:
    """A paragraph or a list item with its wrapped lines, a table's row, a heading, or one
    line of a fenced block."""

    kind: str  # text, item, row, ruler, heading, code
    indent: int
    text: str  # wrapped lines joined by a line break
    marks: list[tuple[int, int]] = field(default_factory=list)  # (offset, index of its line)
    apart: bool = True  # a blank line, or nothing, above it

    def line(self, offset: int = 0) -> int:
        """The line, counted from 1, of what stands at `offset`."""
        return next(at for start, at in reversed(self.marks) if start <= offset) + 1


def blocks(lines: Iterable[tuple[int, str]],
           starts: Callable[[str], object] = lambda line: None) -> list[Block]:  # fmt: skip
    """`lines` (index, text) as blocks. A line `starts` recognises never continues the
    one above it."""
    out: list[Block] = []
    blank, fence = True, ""
    for at, raw in lines:
        text, indent = raw.strip(), len(raw) - len(raw.lstrip())
        if fence:
            if _closes(raw, fence):
                fence, blank = "", True
            elif text:
                item = ITEM.match(raw)
                out.append(Block("code", indent, item[1] if item else text, [(0, at)], blank))
            continue
        if fence := _opens(raw):
            continue
        if not text:
            blank = True
            continue
        kind = "text"
        if h := heading(raw):
            kind, text = "heading", h[1]
        elif text.startswith("|"):
            kind = "ruler" if RULER.match(text) else "row"
        elif item := ITEM.match(raw):
            kind, text = "item", item[1].strip()
        last = out[-1] if out else None
        if kind == "text" and last and not blank and last.kind in ("text", "item") \
                and not starts(text):  # fmt: skip
            last.marks.append((len(last.text) + 1, at))
            last.text += "\n" + text
        else:
            out.append(Block(kind, indent, text, [(0, at)], blank))
        blank = False
    return out


def cells(row: str) -> list[str]:
    """The cells of a table's row; a | in a code span or after a \\ divides nothing."""
    text = CODE.sub(lambda m: m[0].replace("|", "\0"), row.strip()).replace("\\|", "\0")
    return [c.strip().replace("\0", "|") for c in text.strip("|").split("|")]
