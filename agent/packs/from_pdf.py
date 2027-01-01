"""A PDF back to Markdown (lane B, row B13): `make pack-import`.

A PDF holds letters and places, no headings and no lists. What they were is read from how they
look: the size of a heading, the font of code, the dot before an item, and from the tags that
some programs leave. Each place where that may have gone wrong gets a comment in the text, for a
person to compare with the page.
"""

from __future__ import annotations

import os
import re
import sys
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field, replace

from .keys import fact_of
from .pdf_file import MAX_FILE, NoPdf
from .pdf_page import UNREAD, Box, Letter, Seen, pages

BULLETS = "•◦▪▫‣⁃●○■□∙·\uf0b7\uf0a7\uf0a8\uf076\uf0d8"
_CHECKS = {"☐": "[ ] ", "❏": "[ ] ", "❑": "[ ] ", "☑": "[x] ", "☒": "[x] ", "✅": "[x] "}
_A_COMMAND = re.compile(
    r"(?:\$\s+)?(?:[A-Z_]+=\S+\s+)*(?:make|npm|npx|pnpm|yarn|node|uv|uvx|pip|python3?|pytest|"
    r"ruff|mypy|git|gh|cd|ls|cat|cp|mv|rm|mkdir|curl|docker|kubectl|helm|terraform|cargo|go|bash|sh|\./\S+|"
    r"psql|alembic|grep|test|echo|export|source)\s+[\w./$~\"'-]|\s*#\s")  # fmt: skip
_NUMBERED = re.compile(r"(\d{1,3}|[a-z])[.)](?=\s)")
_PAGE_NUMBER = re.compile(
    r"[-–—\s]*(?:page|p\.|seite)?\s*\d{1,4}(?:\s*(?:/|of|von)\s*\d{1,4})?[-–—\s]*",
    re.I)  # fmt: skip


@dataclass
class Bit:
    """Letters that look alike."""

    text: str
    mono: bool = False
    bold: bool = False
    italic: bool = False

    def like(self, other: Bit) -> bool:
        return (self.mono, self.bold, self.italic) == (other.mono, other.bold, other.italic)


@dataclass
class Cell:
    x0: float
    x1: float
    bits: list[Bit]


@dataclass
class Line:
    page: int
    y: float
    size: float
    cells: list[Cell]
    tags: tuple[tuple[str, int], ...] = ()
    step: float = 0  # the width of a letter, where all have one
    mark: str = ""  # "- ", "1. "
    mark_x: float = 0
    boxed: Box | None = None  # what is drawn behind it, as wide as the text
    edge: float = 0  # where the paper ends, less the margin that is left of the text

    @property
    def x0(self) -> float:
        return self.cells[0].x0

    @property
    def x1(self) -> float:
        return self.cells[-1].x1

    @property
    def bits(self) -> list[Bit]:
        return [bit for cell in self.cells for bit in cell.bits]

    @property
    def text(self) -> str:
        return "".join(bit.text for bit in self.bits)

    def all(self, look: str) -> bool:
        return all(getattr(bit, look) for bit in self.bits if bit.text.strip())


@dataclass
class Block:
    """A heading, a paragraph, an item, a table or code."""

    kind: str
    lines: list[Line] = field(default_factory=list)
    level: int = 0
    mark: str = ""
    notes: list[str] = field(default_factory=list)


@dataclass
class Imported:
    text: str
    pages: int
    notes: list[tuple[int, str]]  # (the line in the text, what to compare)
    dropped: list[str]  # what stood at the edge of the pages


# --- letters to lines ---------------------------------------------------------------------------


def _rows(letters: list[Letter]) -> Iterable[list[Letter]]:
    """The letters that stand on one line, the lines from the top, each from the left."""
    row: list[Letter] = []
    for one in sorted(letters, key=lambda a: (a.y, a.x0)):
        if row and one.y - row[0].y > 0.35 * max(one.size, row[0].size):
            yield sorted(row, key=lambda a: a.x0)
            row = []
        row.append(one)
    if row:
        yield sorted(row, key=lambda a: a.x0)


def _broad(row: list[Letter], seen: Seen, right: float) -> float:
    """From which gap on two letters are in two cells. In a line that is stretched to `right`,
    the edge of the text, all gaps are wide, and alike."""
    size, y = max(a.size for a in row), row[0].y
    if row[-1].x1 > right - 1.5 and not any(name == "TR" for name, _ in seen.tags.get(
            row[0].mark, ())):  # fmt: skip
        rule = any(b.y0 <= y - 0.4 * size and b.y1 >= y and (
            row[0].x1 < b.x0 < row[-1].x0 or row[0].x1 < b.x1 < row[-1].x0) and not b.filled
                   or b.x1 - b.x0 < 2 and b.y0 < y - 0.4 * size and b.y1 > y - 1
                   and row[0].x1 < b.x0 < row[-1].x0 for b in seen.boxes)  # fmt: skip
        if not rule:
            return 1e9
    gaps, last = [], None
    for a in row:
        if a.text.strip():
            if last and a.x0 - last.x1 > 0.15 * size:
                gaps.append((a.x0 - last.x1) / size)
            last = a
    usual = sorted(gaps)[len(gaps) // 2] if len(gaps) > 2 else 0
    return max(1.5, 2.2 * usual) * size


def _right(rows: list[list[Letter]]) -> float:
    """Where the lines of a page end that are stretched to one edge; else far away."""
    ends = Counter(round(max(a.x1 for a in row if a.text.strip()))
                   for row in rows if any(a.text.strip() for a in row))  # fmt: skip
    last = max(ends, default=0)
    at_edge = ends[last] + ends[last - 1]
    return last - 1 if at_edge >= 3 and at_edge > 0.2 * len(rows) else 1e9


def _line(row: list[Letter], page: int, seen: Seen, right: float) -> Line | None:
    row = [a for a in row if a.text]
    while row and not row[0].text.strip():
        row.pop(0)
    if not any(a.text.strip() for a in row):
        return None
    sizes = Counter[float]()
    words = [a for a in row if not a.font.mono and a.text.isalnum()]  # code is set smaller in them
    for a in words or row:
        sizes[round(a.size, 1)] += len(a.text.strip())
    size = sizes.most_common(1)[0][0]
    cells: list[Cell] = []
    last: Letter | None = None
    broad = _broad(row, seen, right)
    for a in row:
        if last and a.text == last.text and abs(a.x0 - last.x0) < 0.12 * a.size and a.text.strip():
            cells[-1].bits[-1].bold = True  # printed twice, a little beside it
            continue
        look = Bit("", a.font.mono, a.font.bold, a.font.italic or a.slant)
        gap = a.x0 - last.x1 if last else 0
        # code in a sentence has room around it, which is no space before a full stop
        tight = last and a.font.mono != last.font.mono and (
            a.text in ".,;:!?)]}’”" or last.text in "([{“‘")  # fmt: skip
        room = 0.7 if tight else 0.17
        if last is None or gap > broad and not (a.font.mono and last.font.mono):
            cells.append(Cell(a.x0, a.x1, [look]))
        elif gap > room * a.size:
            wide = a.x1 - a.x0
            many = max(1, round(gap / wide)) if a.font.mono and last.font.mono and wide > 0 else 1
            if many > 1 or last.text[-1:] != " " != a.text[:1]:
                cells[-1].bits[-1].text += " " * many
        cell = cells[-1]
        if not cell.bits[-1].like(look):
            if not a.text.strip():  # a space looks like what is around it
                look = Bit("", cell.bits[-1].mono, cell.bits[-1].bold, cell.bits[-1].italic)
            if not cell.bits[-1].like(look):
                cell.bits.append(look)
        cell.bits[-1].text += a.text
        cell.x1 = max(cell.x1, a.x1) if a.text.strip() else cell.x1
        last = a
    mono = [a.x1 - a.x0 for a in row if a.font.mono and a.text.strip()]
    tags = Counter(seen.tags.get(a.mark, ()) for a in row if a.text.strip()).most_common(1)[0][0]
    line = Line(page, row[0].y, size, cells, tags, sorted(mono)[len(mono) // 2] if mono else 0)
    return line


def _marked(line: Line, seen: Seen, drawn: bool = False) -> None:
    """Finds the dot, the number or the box to tick before an item, and takes it off. `drawn`:
    only one that is no letter."""
    first, y = line.cells[0], line.y
    for box in seen.boxes:  # drawn, and no letter
        wide, high = box.x1 - box.x0, box.y1 - box.y0
        if (y - 1.1 * line.size < box.y0 and box.y1 < y + 0.25 * line.size
                and 0 < first.x0 - box.x1 < 2.5 * line.size
                and 0.7 < wide / (high or 1) < 1.4):  # fmt: skip
            if 0.15 * line.size < wide < 0.6 * line.size:
                line.mark, line.mark_x = "- ", box.x0
            elif 0.6 * line.size <= wide < 1.5 * line.size and not line.text.startswith("[ ]"):
                line.mark = line.mark or "- "
                line.mark_x = line.mark_x or box.x0
                first.bits.insert(0, Bit("[ ] "))
    text = first.bits[0].text
    if drawn:
        return
    begin = text.lstrip()[:1]
    if begin and (begin in BULLETS or begin in "–-*o" and re.match(r"\s*\S\s", text)
                  or begin in "–-*" and len(text.strip()) == 1
                  and len(line.cells) > 1):  # fmt: skip
        if begin == "o" and not (len(line.cells) > 1 and text.strip() == "o"):
            return
        _take(line, len(text) - len(text.lstrip()) + 1, "- ")
    elif (m := _NUMBERED.match(text + (" " if len(line.cells) > 1 else ""))) and not line.mark:
        _take(line, m.end(), f"{m[1]}. ")
    text = line.cells[0].bits[0].text
    if text[:1] in _CHECKS:
        line.cells[0].bits[0].text = _CHECKS[text[0]] + text[1:].lstrip("\ufe0f ")
        line.mark = line.mark or "- "
        line.mark_x = line.mark_x or line.x0


def _take(line: Line, many: int, mark: str) -> None:
    """Takes the first letters of a line for its mark."""
    first = line.cells[0]
    line.mark, line.mark_x = mark, first.x0
    whole = sum(len(b.text) for b in first.bits)
    rest = first.bits[0].text[many:]
    spaces = len(rest) - len(rest.lstrip())
    first.bits[0].text = rest.lstrip()
    if not first.bits[0].text and len(first.bits) > 1:
        first.bits.pop(0)
        first.bits[0].text = first.bits[0].text.lstrip()
    if not "".join(b.text for b in first.bits).strip() and len(line.cells) > 1:
        line.cells.pop(0)
    else:  # about where the text begins
        first.x0 += (first.x1 - first.x0) * (many + spaces) / max(1, whole)


def _grown(boxes: list[Box]) -> list[Box]:
    """Boxes that touch below one another as one: some programs paint one behind each line, and
    behind an empty line too."""
    found: list[Box] = []
    for box in sorted(boxes, key=lambda b: (round(b.x0), round(b.x1), b.y0)):
        last = found[-1] if found else None
        if last and abs(last.x0 - box.x0) < 1 and abs(last.x1 - box.x1) < 1 and (
                last.y0 < box.y0 - 1 and -1 < box.y0 - last.y1 < 1):  # fmt: skip
            found[-1] = replace(last, y1=box.y1)
        else:
            found.append(box)
    return found


def _of_code(box: Box, page: Seen) -> bool:
    """Whether what stands on a box is code; behind a page, a table or a note it is not."""
    on_it = [a.font.mono for a in page.letters if a.text.strip()
             and box.y0 <= a.y <= box.y1 and box.x0 <= a.x0 <= box.x1]  # fmt: skip
    return sum(on_it) > 0.9 * len(on_it)


def _hugs(box: Box, line: Line) -> bool:
    near = 0.8 * line.size
    return line.x0 - box.x0 < near and box.x1 - line.x1 < near and box.y1 - box.y0 < 2 * line.size


def lines_of(seen: list[Seen]) -> list[Line]:
    found = []
    for n, page in enumerate(seen, 1):
        broad = [b for b in page.boxes if b.filled and b.x1 - b.x0 > 0.35 * page.wide
                 and b.y1 - b.y0 < 0.98 * page.high]  # fmt: skip
        broad = [b for b in (*broad, *_grown(broad)) if _of_code(b, page)]
        rows = list(_rows(page.letters))
        right = _right(rows)
        for row in rows:
            if (line := _line(row, n, page, right)) is None:
                continue
            around = [b for b in broad if b.y0 <= line.y - 0.5 * line.size and b.y1 >= line.y
                      and b.x0 <= line.x0 + 1 and b.x1 >= line.x1 - 1
                      and b.y1 - b.y0 > 1.1 * line.size]  # fmt: skip
            # a browser paints each line of code once more: the block is the larger one
            line.boxed = max(around, key=lambda b: b.y1 - b.y0, default=None)
            if line.boxed and _hugs(line.boxed, line):  # `code` in a sentence, or all of an item
                _marked(line, page, True)
                line.boxed = None if line.mark else line.boxed
            elif not line.boxed:  # a dot and the number of an item are in no font of code
                _marked(line, page, line.all("mono"))
            found.append(line)
        left = min((line.x0 for line in found if line.page == n), default=0)
        for line in found:
            if line.page == n:
                line.edge = page.wide - (line.boxed.x0 if line.boxed else left)
    return found


# --- what is not the text -------------------------------------------------------------------


def _edges(lines: list[Line], seen: list[Seen]) -> tuple[list[Line], list[str]]:
    """Without the head and the foot of the pages: what comes again at one height, and the
    numbers of the pages."""
    many = Counter[tuple[str, int]]()
    at_edge = []
    sizes = Counter[float]()
    beside: dict[int, float] = {}  # a line -> how far the next one is, towards the text
    for a, b in zip([None, *lines], [*lines, None], strict=True):
        if a and b and a.page == b.page:
            beside[id(a)] = beside[id(b)] = b.y - a.y
        sizes[b.size if b else 0] += len(b.text) if b else 0
    usual = sizes.most_common(1)[0][0]
    for line in lines:
        high = seen[line.page - 1].high
        if line.y < 0.09 * high or line.y > 0.91 * high:
            key = (re.sub(r"\d+", "#", line.text.strip()), round(line.y / 3))
            many[key] += 1
            at_edge.append((line, key))
    dropped: dict[str, None] = {}
    gone = set()
    for line, key in at_edge:
        number = _PAGE_NUMBER.fullmatch(line.text.strip())
        # a heading at the top of two pages is none, nor is the first line of the text
        apart = line.size < 0.95 * usual or beside.get(id(line), 99) > 2.4 * usual
        again = many[key] > 1 and many[key] >= 0.4 * len(seen) and apart and (
            line.size < 1.08 * usual and not _heading(line))  # fmt: skip
        if number and len(line.cells) == 1 or again:
            gone.add(id(line))
            dropped.setdefault(
                key[0].replace("#", "…") if again and number is None else "the number of the page"
            )
    return [line for line in lines if id(line) not in gone], list(dropped)


# --- lines to blocks --------------------------------------------------------------------------


@dataclass
class Shape:
    """What is usual in this file."""

    size: float  # of the text
    pitch: float  # from line to line, in sizes
    right: float  # where a line of the text ends at the latest
    spaces: bool  # whether a line that goes on ends with a space
    levels: dict[float, int]  # the size of a heading -> its level


def _shape(lines: list[Line]) -> Shape:
    sizes = Counter[float]()
    for line in lines:
        if not line.all("mono"):
            sizes[line.size] += len(line.text)
    if not sizes:
        for line in lines:
            sizes[line.size] += len(line.text)
    size = sizes.most_common(1)[0][0] if sizes else 10
    if sum(sizes.values()) < 400:  # on a page with a title and a few words the title may win
        size = min(one for one, many in sizes.items() if many * 2 >= sizes[size])
    steps = Counter[float]()
    right, ends = 0.0, []
    for a, b in zip(lines, lines[1:], strict=False):
        if a.page == b.page and a.size == b.size == size and not b.mark and not a.boxed and (
                len(a.cells) == len(b.cells) == 1 and abs(a.x0 - b.x0) < 2):  # fmt: skip
            steps[round((b.y - a.y) / size, 1)] += 1
    usual = [s for s in steps if 0.9 <= s <= 2.2]
    pitch = min((s for s in usual if steps[s] * 4 >= max(steps[u] for u in usual)), default=1.35)
    for a, b in zip(lines, lines[1:], strict=False):
        one = len(a.cells) == 1 and not a.boxed and not b.mark
        if a.page == b.page and a.size == size and one and (
                (b.y - a.y) / size < pitch + 0.15 and abs(a.x0 - b.x0) < 2):  # fmt: skip
            right = max(right, a.x1)
            ends.append(a.text.endswith(" "))
    tagged = any(_heading(line) for line in lines)
    big = sorted(
        {line.size for line in lines if line.size >= 1.08 * size and not line.all("mono")},
        reverse=True,
    )
    levels: dict[float, int] = {}
    level = 0
    if tagged:  # a program that marks headings leaves the title out at times
        most = max(line.size for line in lines if _heading(line))
        levels = {one: 1 for one in big if one > most}
    for i, one in enumerate(big if not tagged else ()):
        level += i == 0 or big[i - 1] - one > 0.35
        levels[one] = min(level, 6)
    return Shape(size, pitch, right or max((a.x1 for a in lines), default=0),
                 sum(ends) * 2 > len(ends), levels)  # fmt: skip


def _heading(line: Line) -> int:
    """The level that a tag gives a line, or 0."""
    for name, _ in line.tags:
        if m := re.fullmatch(r"H([1-6])", name):
            return int(m[1])
        if name == "Title":
            return 1
    return 0


def _row_of(line: Line) -> tuple[int, int] | None:
    """(the table, the row) a tag puts a line in."""
    table = next((n for name, n in line.tags if name == "Table"), None)
    row = next((n for name, n in line.tags if name == "TR"), None)
    return (table, row) if table is not None and row is not None else None


def blocks_of(lines: list[Line], shape: Shape) -> list[Block]:
    found: list[Block] = []
    for i, line in enumerate(lines):
        before = lines[i - 1] if i else None
        now = found[-1] if found else None
        gap = (line.y - before.y) / max(line.size, 1) if before and before.page == line.page else 99
        # code in a sentence makes its line higher, and a word that had no room went to the next
        near = gap <= shape.pitch * 1.28 or bool(
            before and gap < 1.6 * shape.pitch and not line.mark and _open(before, ".!?")
            and not _fits(before, line, shape))  # fmt: skip
        level = _heading(line) or (shape.levels.get(line.size, 0) if not line.all("mono") else 0)
        if level and not line.boxed:
            if now and now.kind == "heading" and now.level == level and before and gap < 1.9 and (
                    line.size == before.size) and not _fits(before, line, shape):  # fmt: skip
                now.lines.append(line)
            else:
                found.append(Block("heading", [line], level, line.mark))
        elif _is_code(line, now, before, lines[i + 1] if i + 1 < len(lines) else None, near):
            over = now and before and now.kind == "code" and before.page + 1 == line.page
            if now and now.kind == "code" and before and (over or _one_box(before, line) or (
                    not line.boxed and not before.boxed and gap < 2.6)):  # fmt: skip
                if over:
                    now.notes.append("this code goes over the end of a page")
                now.lines.append(line)
            else:
                found.append(Block("code", [line]))
        elif (table := _row_of(line)) or _cells(lines, i) or now and now.kind == "table" and (
                _in_table(line, now, near)):  # fmt: skip
            if now and now.kind == "table" and (not table or not _row_of(now.lines[-1])
                                                or _row_of(now.lines[-1])[0] == table[0]):  # type: ignore[index]  # fmt: skip
                now.lines.append(line)
            else:
                found.append(Block("table", [line]))
        elif line.mark and (not now or now.kind != "text" or not near or line.mark == "- "
                            or line.mark == "1. "
                            or abs(line.mark_x - now.lines[0].x0) > 3):  # fmt: skip
            found.append(Block("item", [line], mark=line.mark))
        else:
            if line.mark:  # a sentence that ends with a number: in\n2026. The
                line.cells[0].bits.insert(0, Bit(line.mark))
                line.mark = ""
            over = before and before.page + 1 == line.page and now and now.lines[-1] is before and (
                not _fits(before, line, shape) and _open(before))  # fmt: skip
            if now and now.kind in ("text", "item") and (near or over) and (
                    _under(line, now.lines[0]) if now.kind == "item" else
                    abs(line.x0 - now.lines[0].x0) < 3 or len(now.lines) == 1):  # fmt: skip
                now.lines.append(line)
            else:
                found.append(Block("text", [line]))
    return found


def _cells(lines: list[Line], i: int) -> bool:
    """Whether a line with a wide gap in it is a row: the next one or the one before it has a
    gap at the same place. Else it is a sentence that was stretched, and becomes one again."""
    line = lines[i]
    if len(line.cells) < 2:
        return False
    for other in lines[max(0, i - 1) : i] + lines[i + 1 : i + 3]:
        if other.page == line.page and len(other.cells) > 1 and any(
                abs(a.x0 - b.x0) < 2 for a in line.cells[1:] for b in other.cells[1:]):  # fmt: skip
            return True
    bits: list[Bit] = []
    for cell in line.cells:
        if bits and not bits[-1].text.endswith(" "):
            bits[-1].text += " "
        bits += cell.bits
    line.cells = [Cell(line.x0, line.x1, bits)]
    return False


def _one_box(before: Line, line: Line) -> bool:
    """Whether two lines of code stand on one box, or on two that touch: some programs paint
    one behind each line."""
    one, other = before.boxed, line.boxed
    return one is other or bool(one and other and other.y0 - one.y1 < 0.3 * line.size)


def _under(line: Line, item: Line) -> bool:
    """Whether a line stands under the text of an item; justified, the text begins later."""
    return line.x0 > min(item.x0 - 3, max(item.mark_x + 4, item.x0 - 0.8 * item.size))


def _open(line: Line, ends: str = ".:;!?") -> bool:
    """Whether a sentence is not at its end."""
    return line.text.rstrip('*_"”) ')[-1:] not in tuple(ends)


def _fits(line: Line, after: Line, shape: Shape) -> bool:
    """Whether the first word of the next line had room at the end of this one: then somebody
    began a new line there."""
    text = after.text.split(" ")[0]
    word = len(text) / max(1, len(after.text)) * (after.x1 - after.x0)
    return line.x1 + word + 0.3 * line.size < shape.right - 0.3 * line.size


def _is_code(
    line: Line, now: Block | None, before: Line | None, after: Line | None, near: bool
) -> bool:
    if not line.all("mono") or line.mark or _row_of(line):
        return False
    if line.boxed:
        return True
    if now and now.kind == "code" and near:
        return True
    goes_on = now and near and now.kind in ("text", "item") and before and before.bits[-1].mono
    alike = after and after.all("mono") and not after.mark and (
        (after.y - line.y) / line.size < 2.5 if after.page == line.page else
        after.page == line.page + 1 and abs(after.x0 - line.x0) < 1)  # fmt: skip
    return not goes_on and bool(alike)


def _in_table(line: Line, table: Block, near: bool) -> bool:
    """Whether a line with one cell goes on with a cell of the row above it."""
    starts = [cell.x0 for one in table.lines for cell in one.cells]
    return near and not line.mark and any(abs(line.x0 - x) < 2 for x in starts) and (
        line.x0 > min(starts) + 5 or line.x1 < max(starts) - 5)  # fmt: skip


# --- blocks to Markdown -------------------------------------------------------------------------


def _styled(bits: list[Bit], plain: bool = False) -> str:
    """The bits of a paragraph with their marks; `plain`: a heading, which is bold anyway."""
    joined: list[Bit] = []
    for bit in bits:
        if plain:
            bit = Bit(bit.text, bit.mono)
        if joined and (joined[-1].like(bit) or not bit.text.strip()):
            joined[-1].text += bit.text
        else:
            joined.append(Bit(bit.text, bit.mono, bit.bold, bit.italic))
    found = ""
    for bit in joined:
        text = bit.text.strip()
        lead = bit.text[: len(bit.text) - len(bit.text.lstrip())]
        tail = bit.text[len(bit.text.rstrip()) :] if text else ""
        if text and bit.mono:
            ticks = "``" if "`" in text else "`"
            text = f"{ticks}{text}{ticks}"
        elif text:
            marks = "*" * (2 * bit.bold + bit.italic)
            if re.search(r"\w", text):
                text = f"{marks}{text}{marks}"
        found += lead + text + tail
    return found.strip()


def _run_on(lines: list[Line], shape: Shape, notes: list[str], known: set[str]) -> list[list[Bit]]:
    """The lines of a paragraph as one, but where somebody began a new one."""
    found: list[list[Bit]] = [[]]
    for i, line in enumerate(lines):
        bits = [Bit(b.text, b.mono, b.bold, b.italic) for b in line.bits]
        if not i:
            found[-1] += bits
            continue
        before, last = lines[i - 1], found[-1][-1]
        if before.page == line.page and _fits(before, line, shape):
            found.append(bits)
            continue
        text = last.text.rstrip()
        space = last.text != text
        last.text = text
        if text.endswith("\u00ad"):
            last.text = text[:-1]
        elif text.endswith("\u2010") and not space:  # a browser puts it where it divides a word
            last.text = text[:-1]
        elif re.search(r"\w-$", text) and not space:
            end, begin = re.split(r"\s", text)[-1][:-1], re.split(r"\s", bits[0].text)[0]
            if re.sub(r"\W+$", "", (end + begin).lower()) in known:
                last.text = text[:-1]
        elif (
            space
            or not shape.spaces
            and not (last.mono and bits[0].mono and re.search(r"[/_=.:-]$", text))
        ):
            last.text += " "
        elif not space and not shape.spaces:
            notes.append("a name goes over the end of a line")
        found[-1] += bits
    return found


def _code(block: Block, shape: Shape) -> str:
    lines = block.lines
    step = max((line.step for line in lines), default=0) or 0.6 * lines[0].size
    begin = min(line.x0 for line in lines)
    gaps = sorted((b.y - a.y) for a, b in zip(lines, lines[1:], strict=False) if a.page == b.page)
    usual = gaps[len(gaps) // 4] if gaps else 0
    found: list[str] = []
    joined = False
    for i, line in enumerate(lines):
        text = " " * round((line.x0 - begin) / step) + line.text.rstrip()
        before = lines[i - 1] if i else None
        if before and before.page == line.page and usual:
            blank = max(0, round((line.y - before.y) / usual) - 1)
            found += [""] * min(blank, 3)
            box = before.boxed
            word = len(re.split(r"(?<=[ -])", text)[0].rstrip()) * step
            right = box.x1 - max(0.0, begin - box.x0) if box else max(shape.right, line.edge)
            whole = right - begin > 30 * step  # else nothing says where a line is full
            fresh = re.match(r"[-*#]|[\w.-]+:(?:\s|$)", text)  # an item, a comment, a key
            if whole and not blank and line.x0 - begin < step / 2 and not fresh and (
                    before.x1 + step + word > right + 0.1):  # fmt: skip
                if found[-1].endswith("\u2010"):
                    found[-1] = found[-1][:-1] + text
                else:
                    between = "" if found[-1][-1:] in "-/" or word >= right - begin else " "
                    found[-1] += between + text
                joined = True
                continue
        found.append(text)
    if any(line.boxed and line.x1 > min(line.boxed.x1, line.edge) - 0.6 * step for line in lines):
        block.notes.append("a line of this code reaches the edge: the rest of it may be cut off")
    if joined:
        block.notes.append(
            "lines of this code were too long for the page and are put together again"
        )
    inside = max((len(m[0]) for t in found if (m := re.match(r"\s*`{3,}", t))), default=2)
    ticks = "`" * max(3, inside + 1)
    filled = [t for t in found if t.strip()]
    keys = all(
        re.match(r"\s*(?:-\s|#|[\w .&/-]+(?:\([^()]*\))?:(?:\s|$)|[\]}]|---$)", t) for t in filled
    )
    shell = all(_A_COMMAND.match(t) for t in filled)
    lang = "yaml" if keys and re.match(r"[a-z][\w-]*:", filled[0]) else "bash" if shell else ""
    return "\n".join([ticks + lang, *found, ticks])


def _table(block: Block, shape: Shape, notes: list[str], known: set[str]) -> str:
    notes.append("a table")
    starts: list[float] = []
    for x in sorted(cell.x0 for line in block.lines for cell in line.cells):
        if not starts or x - starts[-1] > 1.2 * shape.size:
            starts.append(x)
    rows: list[list[list[Bit]]] = []
    last: Line | None = None
    for line in block.lines:
        both = _row_of(line), last and _row_of(last)
        new = last is None or (both[0] != both[1] if all(both) else
                               abs(line.cells[0].x0 - starts[0]) < 0.6 * shape.size
                               and (len(line.cells) > 1
                                    or line.y - last.y > 1.5 * shape.pitch * shape.size)
                               )  # fmt: skip
        if new:
            rows.append([[] for _ in starts])
        for cell in line.cells:
            n = max(i for i, x in enumerate(starts) if x <= cell.x0 + 1)
            there = rows[-1][n]
            if there:
                there[-1].text = there[-1].text.rstrip() + " "
            there += [Bit(b.text, b.mono, b.bold, b.italic) for b in cell.bits]
        last = line
    if all(bit.bold for cell in rows[0] for bit in cell if bit.text.strip()):
        rows[0] = [[Bit(b.text, b.mono) for b in cell] for cell in rows[0]]
    shown = ["| " + " | ".join(_styled(c).replace("|", "\\|") for c in row) + " |" for row in rows]
    return "\n".join([shown[0], "|" + "---|" * len(starts), *shown[1:]])


_KEY = re.compile(r"(?:^|(?<=\s))[A-Za-z][\w-]*:(?=\s)")


def _keys_apart(said: str, block: Block, first: bool) -> str:
    """`Engine: codex Model: gpt` were two lines, which a printer runs together; so is a whole
    header between two lines of `---`."""
    if re.match(r"(?:Tests|(?:CI )?[Gg]ates):", said) and "\n" not in said:
        return re.sub(r"(?<=\S) (?=(?:Tests|(?:CI )?[Gg]ates):)", "\n", said)
    bare = re.sub(r"^\*\*([^*]+)\*\*$", r"\1", said)
    at = [m for m in _KEY.finditer(bare) if fact_of(m[0][:-1])[0]]
    if len(at) < 2 or at[0].start() or "`" in bare[: at[1].end()]:
        return said
    if not first and len(said) > 200:
        return said
    said = bare
    block.notes.append("lines that a printer has run together")
    begins = [m.start() for m in at]
    lines = [said[a:b].strip() for a, b in zip(begins, [*begins[1:], len(said)], strict=True)]
    if not first or len(at) < 3 and not re.match("pack:", said):
        return "\n".join(lines)
    block.kind = "header"
    lines = [re.sub(r" - (?=\S)", "\n  - ", x) for x in lines]
    lines = [re.sub(r"(?<=[\w:]) (?=[A-Z][A-Z0-9-]*-\d+: )", "\n  ", x) for x in lines]
    return "\n".join(["---", *lines, "---"])


def text_of(
    blocks: list[Block], shape: Shape, lines: list[Line]
) -> tuple[str, list[tuple[int, str]]]:
    words = Counter(re.findall(r"[a-zäöüß]{4,}", " ".join(line.text.lower() for line in lines)))
    known = set(words)
    out: list[str] = []
    notes: list[tuple[int, str]] = []
    nested: list[tuple[float, int]] = []  # (where the mark of an item stands, how deep its text is)
    last: Block | None = None
    for block in blocks:
        first = block.lines[0]
        if block.kind == "code":
            said = _code(block, shape)
        elif block.kind == "table":
            said = _table(block, shape, block.notes, known)
        else:
            parts = _run_on(block.lines, shape, block.notes, known)
            said = "\n".join(filter(None, (_styled(p, block.kind == "heading") for p in parts)))
            if block.kind == "text":  # **Goal:** … **Depends on:** …, once on lines of their own
                said = re.sub(r"(?<=[.;)])[ ]+(?=\*\*[A-Z][^*\n]{1,60}[:.]\*\*)", "\n", said)
            said = _keys_apart(said, block, not out)
        if UNREAD in said:
            block.notes.append("letters that the file does not explain (" + UNREAD + ")")
        deep = 0
        if block.kind == "header":
            deep, nested = 0, []
        elif block.kind == "heading":
            said = "#" * block.level + " " + block.mark + " ".join(said.split("\n"))
            nested = []
        elif block.kind == "item":
            while nested and first.mark_x < nested[-1][0] - 3:
                nested.pop()
            if nested and abs(first.mark_x - nested[-1][0]) <= 3:
                nested.pop()
            deep = nested[-1][1] if nested else 0
            nested.append((first.mark_x, deep + len(block.mark)))
            inner = "\n" + " " * len(block.mark)
            said = block.mark + said.replace("\n", inner)
        else:
            while nested and first.x0 < nested[-1][0] + 0.9 * shape.size:
                nested.pop()
            deep = nested[-1][1] if nested else 0
            if block.kind == "text":
                said = re.sub(r"(?m)^(#{1,6}\s|>|[-+*]\s)", r"\\\1", said)
        tight = last and last.kind == block.kind == "item" and (
            last.lines[-1].page != first.page
            or first.y - last.lines[-1].y < 1.28 * shape.pitch * shape.size)  # fmt: skip
        if out and not tight:
            out.append("")
        where = " " * deep
        if block.kind == "header":  # nothing may stand before it, a note neither
            out += said.split("\n")
            notes += [(1, f"page {first.page}: {note}") for note in block.notes]
            last = block
            continue
        for note in dict.fromkeys(block.notes):
            page = f"page {first.page}" + (
                f" to {block.lines[-1].page}" if block.lines[-1].page != first.page else ""
            )
            out.append(f"{where}<!-- compare with {page}: {note} -->")
            notes.append((len(out), f"{page}: {note}"))
        out += [where + t if t else "" for t in said.split("\n")]
        last = block
    return "\n".join(out) + "\n", notes


def read(data: bytes) -> Imported:
    """The Markdown of a PDF. `NoPdf` says why there is none."""
    seen = pages(data)
    if not seen:
        raise NoPdf("no page can be found in it: it is damaged or not whole")
    letters = sum(1 for page in seen for a in page.letters if a.text.strip())
    if letters < 20 * len(seen) and letters < 200:
        raise NoPdf("its pages hold pictures and no text (a scan?): ask for the text itself")
    unread = sum(a.text == UNREAD for page in seen for a in page.letters)
    if unread * 2 > letters:
        raise NoPdf("its fonts do not say which letters they show: print it again from where it "
                    "was written")  # fmt: skip
    lines, dropped = _edges(lines_of(seen), seen)
    shape = _shape(lines)
    blocks = blocks_of(lines, shape)
    for n, page in enumerate(seen, 1):
        for many, what in ((page.images, "a picture that is not in the text"),
                           (page.turned,
                            "text that does not stand upright and is left out")):  # fmt: skip
            block = next((b for b in blocks if b.lines[0].page == n), None)
            if many and block:
                block.notes.append(what)
    text, notes = text_of(blocks, shape, lines)
    return Imported(text, len(seen), notes, dropped)


def is_pdf(data: bytes) -> bool:
    return b"%PDF-" in data[:1024]


def marked(name: str, found: Imported) -> str:
    """The text with a first line that says where it is from; below a header that has to come
    first."""
    said = (f"<!-- read from {re.sub('--+', '-', name)} by `make pack-import`. Compare it with the "
            "pages before it runs, above all where a comment says so. -->")  # fmt: skip
    if m := re.match(r"---\n.*?\n---\n", found.text, re.S):
        return f"{m[0]}\n{said}\n{found.text[m.end() :]}"
    return f"{said}\n\n{found.text}"


def main(argv: list[str]) -> int:
    """A PDF on standard input, named in PACK_FILES; its Markdown on standard output."""
    from . import forms  # which reads Markdown, and needs nothing of this

    name = os.environ.get("PACK_FILES", "").strip() or "the PDF"
    data = sys.stdin.buffer.read(MAX_FILE + 1)
    try:
        if not is_pdf(data):
            raise NoPdf("it is no PDF")
        found = read(data)
    except NoPdf as err:
        print(f"pack-import: {name}: {err}", file=sys.stderr)
        return 2
    text = marked(name.rsplit("/", 1)[-1], found)
    print(text, end="")
    pack = forms.read(name, text, strict=False)
    many = len(pack.prompts)
    said = f"{found.pages} page{'s' if found.pages != 1 else ''}"
    said += f", {many} prompt{'s' if many != 1 else ''}"
    if many:
        said += f" ({', '.join(p.number for p in pack.prompts[:12])}{', …' if many > 12 else ''})"
    print(f"pack-import: {name}: {said}", file=sys.stderr)
    for note in found.dropped:
        print(f"  left out at the edge of the pages: {note}", file=sys.stderr)
    for _, note in found.notes[:40]:
        print(f"  compare {note}", file=sys.stderr)
    if len(found.notes) > 40:
        print(f"  and {len(found.notes) - 40} more places: see the comments", file=sys.stderr)
    return 0 if many else 1
