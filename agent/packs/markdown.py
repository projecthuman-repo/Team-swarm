"""The little of Markdown the pack forms stand on: headings, fences, labels, lists."""

from __future__ import annotations

import re
from dataclasses import dataclass

FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
HEADING = re.compile(r"^ {0,3}(#{1,6})[ \t]+(.*?)[ \t]*#*[ \t]*$")
ITEM = re.compile(r"^\s*(?:[-*+]|\d{1,3}[.)])\s+(?:\[[ xX]\]\s+)?(.*)$")
# **Steps**, **Steps:** text, __Steps.__ text
LABEL = re.compile(r"^\s*(?:[-*+]\s+)?(\*\*|__)(.{1,60}?)\1\s*[:.—–-]?\s*(.*)$")
PLAIN_LABEL = re.compile(r"^([A-Za-z][A-Za-z '/()-]{2,40}):(?:\s+(.*))?$")
CODE = re.compile(r"(`+)(.+?)\1")


@dataclass(frozen=True)
class Heading:
    at: int  # index of its line, from 0
    level: int
    title: str


def fences(lines: list[str]) -> list[tuple[int, int]]:
    """(first, last) line of every fenced block, its marks included; an open one ends
    with the text."""
    found, start, mark = [], None, ""
    for i, line in enumerate(lines):
        m = FENCE.match(line)
        if start is None:
            if m and not (m[1][0] == "`" and "`" in m[2]):
                start, mark = i, m[1]
        elif m and m[1][0] == mark[0] and len(m[1]) >= len(mark) and not m[2].strip():
            found.append((start, i))
            start = None
    if start is not None:
        found.append((start, len(lines) - 1))
    return found


def fenced(lines: list[str]) -> set[int]:
    """The index of every line in a fenced block."""
    return {i for first, last in fences(lines) for i in range(first, last + 1)}


def headings(lines: list[str]) -> list[Heading]:
    skip = fenced(lines)
    found = []
    for i, line in enumerate(lines):
        m = None if i in skip else HEADING.match(line)
        if m:
            found.append(Heading(i, len(m[1]), plain(m[2])))
    return found


def plain(text: str) -> str:
    """Without emphasis marks and what surrounds the words (a pictogram, a number sign)."""
    return re.sub(r"\*\*|__|`", "", text).strip()


def words(text: str) -> str:
    """For comparing a section's name: lower case, no punctuation, no bracketed remark."""
    text = re.sub(r"\([^)]*\)", " ", plain(text)).lower()
    return " ".join(re.sub(r"[^a-z0-9]+", " ", text).split())


@dataclass
class Section:
    name: str
    at: int  # the line that names it
    lines: list[tuple[int, str]]  # (index, text), what follows on that line included

    def text(self) -> str:
        return "\n".join(line for _, line in self.lines).strip()


def sections(lines: list[str], span: range, names: dict[str, str]) -> list[Section]:
    """The named sections of `span`, in order. A name stands in a heading, in bold at
    the start of a line, or alone before a colon; anything else belongs to the
    section it is in."""
    skip = fenced(lines[span.start : span.stop])
    found: list[Section] = []
    for i in span:
        line, name, rest = lines[i], "", ""
        if i - span.start not in skip:
            if m := HEADING.match(line):
                name = names.get(words(m[2]), "")
            elif m := LABEL.match(line):
                name, rest = names.get(words(m[2]), ""), m[3]
            elif m := PLAIN_LABEL.match(line):
                name, rest = names.get(words(m[1]), ""), m[2] or ""
        if name:
            found.append(Section(name, i, [(i, rest)] if rest.strip() else []))
        elif found:
            found[-1].lines.append((i, line))
    return found
