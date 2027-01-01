"""The fenced blocks of a pack: which of them is a prompt that is to be pasted, and is read
like any other text, and which is code, a tree of files or an answer (lane B, rows B10, B11)."""

from __future__ import annotations

import re
from dataclasses import dataclass

from .markdown import fences, heading, plain, words
from .model import Pack
from .outline import PARTS, mended

PASTED = {"", "text", "txt", "prompt", "markdown", "md", "plaintext", "claude"}
_NAME = re.compile(r"^\s*(?:[-*+]\s+)?(?:\*\*|__)?"
                   r"([A-Za-z][\w &/'’-]{1,40}?)(?<=\w)(?:\s*\([^()]{0,60}\))?"
                   r"\s*(?:[:.]?(?:\*\*|__)|:|$)")  # fmt: skip
# "Write this into docs/night.md:": what the block below holds is a file
_A_FILE = re.compile(r"\.\w{1,5}[`*_\"”)]{0,3}(?:\s[^:.]{0,60})?:[*_\s]*$|"
                     r"\b(?:this|the|a|new|"
                     r"following)\s+file\b[^:.]{0,60}:[*_\s]*$", re.I)  # fmt: skip
# lines that somebody types, and no sentence
_TYPED = re.compile(r"\s*(?:#.*|(?:\$\s+|\./)?[a-z][\w./-]*(?:\s.*[^.\s]\s*)?)$")
_OPTION = re.compile(r"\s--?[a-z]|\s[\w.-]+/|^\s*(?:\$|\./)")


@dataclass
class Line:
    at: int  # from 1
    text: str
    code: str | None = None  # the language of the block it stands in; None: it stands in none


def language(mark: str) -> str:
    said = re.sub(r"^[\s>*+-]*[`~]{3,}\s*", "", mark).split(" ")[0]
    return said.strip("{}. ").lower()


def part_named(line: str) -> bool:
    """Whether a part of a prompt begins in this line: `CONTEXT`, `Task:`, `## Goal`."""
    if h := heading(line):
        return words(plain(h[1])) in PARTS
    m = _NAME.match(line)
    return bool(m) and words(m[1]) in PARTS


def speaks(inner: list[str], whole: list[str], above: str = "") -> bool:
    """Whether a block is the prompt itself: it has parts of one, or most of the text."""
    said = [line for line in inner if line.strip()]
    if _A_FILE.search(above):
        return False
    if said and all(map(_TYPED.match, said)) and sum(
            bool(_OPTION.search(line)) for line in said) * 2 >= len(said):  # fmt: skip
        return False
    count = [len(line.split()) for line in said]
    return sum(map(part_named, said)) > 1 or bool(said) and part_named(said[0]) or (
        len(said) * 2 >= sum(1 for line in whole if line.strip()) - 2 and
        sum(n for n in count if n > 4) * 2 >= sum(count)
    )  # fmt: skip


def said_by(lines: list[str], first: int) -> list[Line]:
    """The lines of a prompt as they speak: a block that is to be pasted is opened, any other
    is code. `first`: the number of the first line."""
    shown = mended(lines)[0]
    blocks = dict(fences(shown))
    found: list[Line] = []
    i = 0
    while i < len(lines):
        if i not in blocks:
            found.append(Line(first + i, lines[i]))
            i += 1
            continue
        end, lang = blocks[i], language(lines[i])
        closed = end > i and re.match(r"[\s>]*(?:`{3,}|~{3,})\s*$", lines[end])
        stop = end if closed else end + 1  # one that never closes goes to the last line
        above = next((x for x in reversed(lines[:i]) if x.strip()), "")
        if lang in PASTED and speaks(shown[i + 1 : end], lines, above):
            found.append(Line(first + i, ""))
            found += said_by(lines[i + 1 : stop], first + i + 1)
        else:
            found += [Line(first + n, lines[n], lang) for n in range(i + 1, stop)]
        if end > i and stop == end:
            found.append(Line(first + end, ""))
        i = end + 1
    return sorted(found, key=lambda line: line.at)


def code_of(pack: Pack) -> dict[int, str]:
    """The lines of a pack, from 0, that are in a block and no text, each with the language;
    "" for the marks around a block."""
    if (kept := pack.memory.get("code")) is not None:
        return kept
    found: dict[int, str] = {}
    inside: set[int] = set()
    for prompt in pack.prompts:
        inside |= set(prompt.span)
        lines = pack.lines[prompt.span.start : prompt.span.stop]
        for line in said_by(lines, prompt.span.start):
            if line.code is not None:
                found[line.at] = line.code
            elif not line.text and pack.lines[line.at].strip():
                found[line.at] = ""
    for i in [i - 1 for i in found if i - 1 in inside and i - 1 not in found]:
        if re.match(r"\s*(?:```|~~~)", pack.lines[i]):  # the mark that opens it
            found[i] = ""
    rest = ["" if i in inside else line for i, line in enumerate(pack.lines)]
    for a, b in fences(rest):
        found |= dict.fromkeys(range(a, b + 1), language(rest[a]))
    pack.memory["code"] = found
    return found
