"""What a prompt's acceptance names: exact tests and gates, and the IDs that bind it."""

from __future__ import annotations

import re
from collections.abc import Iterable

from .markdown import CODE, HEADING, ITEM, plain, words
from .model import ID, Named, Pack

_FILE = (r"[\w@./ -]*[\w-]\.(?:py|tsx?|jsx?|mjs|cjs|mts|cts|go|rs|java|kt|rb|php|cs|swift|scala|"
         r"exs?|dart|sql|sh|bats)")  # fmt: skip
_WORD = r"(?:test_\w+|\w+_test|Test\w*|test[A-Z]\w*)"
_AFTER_FILE = rf"^({_FILE})(?:(?:::| > | › )(\S.*))?$"
_BARE = rf"^(?:\w+(?:::|\.))*{_WORD}(?:(?:::|/|\.)\w+)*(?:\[.+\])?$"
_TESTISH = re.compile(r"test|spec", re.I)
_VAGUE = re.compile(r"\*|…|\.\.\.|<[^>]*>")
_NONE = {"none", "n a", "na", "nothing", "no new test", "no new tests"}
# `Tests:`, `**Exact test names:**`, `CI gates (all green):` at the start or after a stop
_LABEL = re.compile(
    r"(?:^|(?<=[.;]\s))\s*[*_]{0,2}(?:(?:all|exact|named|new|required|the)\s+)*"
    r"(?P<what>tests?(?:\s+names?)?|(?:ci\s+)?gates?(?:\s+list)?|ci)"
    r"\s*(?:\([^)]*\))?\s*[*_]{0,2}\s*:\s*[*_]{0,2}", re.I)  # fmt: skip
_RANGE = re.compile(
    r"\b((?:[A-Z][A-Z0-9]*-)+)(\d+)\s*(?:\.\.+|…|–|\bto\b|\bthrough\b)\s*(?:\1)?(\d+)\b"
)


def is_test(name: str) -> bool:
    """An exact test name: a pytest id, a test file, `file::title`, a bare test name or
    a quoted title."""
    if len(name) > 2 and name[0] == name[-1] and name[0] in "\"'":
        return True
    if _VAGUE.search(re.sub(r"\[.*\]", "", name)):
        return False
    m = re.match(_AFTER_FILE, name)
    if m:
        return bool(m[2]) or bool(_TESTISH.search(m[1]))
    return bool(re.match(_BARE, name))


def _names_a_test(text: str) -> bool:
    return bool(_TESTISH.search(text) and _VAGUE.search(text))


def tests_of(text: str, line: int, pack: Pack) -> list[Named]:
    """The test names of one item under `Tests:`."""
    if words(text) in _NONE:
        return []
    marked = [m[2].strip() for m in CODE.finditer(text)]
    if marked:
        for name in marked:
            if not is_test(name) and _names_a_test(name):
                pack.problem(line, f"`{name}` is not an exact test name")
        found = [name for name in marked if is_test(name)]
        if not found and not any(_names_a_test(name) for name in marked):
            pack.problem(line, f"names no exact test: {_short(text)}")
        return [Named(name, line) for name in found]
    bare = plain(text).rstrip(".;,")
    names = [bare] if is_test(bare) else re.split(r"\s*[,;]\s*|\s+and\s+", bare)
    if names and all(is_test(name) for name in names):
        return [Named(name, line) for name in names]
    pack.problem(line, f"not an exact test name: {_short(bare)}")
    return []


def gates_of(text: str, line: int, pack: Pack) -> list[Named]:
    """The gate names of one item under `CI gates:`."""
    if words(text) in _NONE:
        return []
    marked = [m[2].strip() for m in CODE.finditer(text)]
    if marked:
        return [Named(name, line) for name in marked]
    found = []
    for piece in re.split(r"\s*[,;·|]\s*|\s+and\s+", plain(re.sub(r"\([^)]*\)", "", text))):
        name = re.split(r"\s+[—–-]\s+|:\s", piece)[0].strip().rstrip(".:")
        if not name:
            continue
        if re.match(r"^[A-Za-z0-9][\w./:+-]*(?: [\w./:+-]+){0,2}$", name):
            found.append(Named(name, line))
        else:
            pack.problem(line, f"not a gate's name: {_short(name)}")
    return found


def acceptance(lines: Iterable[tuple[int, str]], pack: Pack) -> tuple[list[Named], list[Named]]:
    """(tests, gates) of an acceptance section: what stands under `Tests:` and `CI
    gates:`; without such a label every code span that is an exact test name."""
    tests: list[Named] = []
    gates: list[Named] = []
    mode = ""
    for at, raw in lines:
        line, text = at + 1, raw.strip()
        if not text:
            continue
        heading, item = HEADING.match(raw), ITEM.match(raw)
        if heading:
            name = words(heading[2])
            mode = ("gates" if re.search(r"\bgates?\b|^ci$", name)
                    else "tests" if re.search(r"\btests?\b", name) else "")  # fmt: skip
            continue
        text = item[1].strip() if item else text
        labels = list(_LABEL.finditer(text))
        if not labels and not item and mode and not CODE.search(text):
            mode = ""  # a sentence after the list
        pieces = [(mode, text[: labels[0].start()] if labels else text)]
        for i, label in enumerate(labels):
            what = label["what"].lower()
            mode = "tests" if what.startswith("test") else "gates"
            end = labels[i + 1].start() if i + 1 < len(labels) else len(text)
            pieces.append((mode, text[label.end() : end]))
        for kind, piece in pieces:
            if not piece.strip(" .;"):
                continue
            if kind == "tests":
                tests += tests_of(piece, line, pack)
            elif kind == "gates":
                gates += gates_of(piece, line, pack)
            else:
                for m in CODE.finditer(piece):
                    name = m[2].strip()
                    if is_test(name):
                        tests.append(Named(name, line))
                    elif _names_a_test(name) and not re.search(r"\s", name):
                        pack.problem(line, f"`{name}` is not an exact test name")
    return _once(tests), _once(gates)


def constraints(lines: Iterable[tuple[int, str]], pack: Pack, strict: bool = True) -> list[Named]:
    """The IDs of a constraints section. `strict`: a constraint without one is a problem."""
    found: list[Named] = []
    for at, raw in lines:
        line, item = at + 1, ITEM.match(raw)
        text = plain(item[1] if item else raw)
        if not text or words(text) in _NONE:
            continue
        ids = []
        for m in _RANGE.finditer(text):
            low, high = int(m[2]), int(m[3])
            if low < high <= low + 50:
                ids += [f"{m[1]}{n:0{len(m[2])}d}" for n in range(low, high + 1)]
        ids += [name for name in ID.findall(text) if name not in ids]
        if not ids:
            if strict and (item or not found):
                pack.problem(line, f"a constraint is named by its ID only: {_short(text)}")
            continue
        found += [Named(name, line) for name in ids]
        rest = ID.sub(" ", _RANGE.sub(" ", text))
        if strict and re.search(r"[A-Za-z]{2,}", re.sub(r"\band\b", " ", rest)):
            pack.note(line, f"the words beside {ids[0]} are not read: its text comes from the "
                            "repository's own registry")  # fmt: skip
    return _once(found)


def _once(names: list[Named]) -> list[Named]:
    return list({n.name: n for n in reversed(names)}.values())[::-1]


def _short(text: str) -> str:
    text = " ".join(text.split())
    return text if len(text) <= 80 else text[:77] + "…"
