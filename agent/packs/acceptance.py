"""What a prompt's acceptance names: exact tests and gates, and the IDs that bind it.

Every entry of a list under `Tests:` or `CI gates:` is read or is a problem: a name that
gets lost here is a check nobody runs.
"""

from __future__ import annotations

import re
import shlex
from collections.abc import Iterable
from dataclasses import dataclass

from .markdown import CODE, Block, blocks, cells, plain, words
from .model import ID, Named, Pack

# a test file by its own name, never by the word somewhere in its path
_TEST_FILE = re.compile(
    r"(?:^|/)(?:"
    r"(?:test_[\w.-]+|[\w.-]+_test|tests)\.py"
    r"|[\w@$.\[\]-]+[._-](?:test|spec|e2e|cy)\.(?:[cm]?[jt]sx?|vue|svelte)"
    r"|(?:__tests__|tests?|e2e)/(?:[\w@$.\[\] -]+/)*[\w@$.\[\]-]+\.(?:[cm]?[jt]sx?)"
    r"|[\w-]+_test\.(?:go|rb|exs?|dart|cc|cpp)|[\w-]+_spec\.(?:rb|lua)"
    r"|(?:Test\w+|\w+(?:Tests?|TestCase|Spec|IT))\.(?:java|kt|kts|cs|php|swift|scala|groovy)"
    r"|tests?/(?:[\w-]+/)*[\w-]+\.(?:rs|sh)|[\w.-]+\.bats"
    r")$"
)
_PY_NAME = re.compile(r"[A-Za-z_]\w*(?:::[A-Za-z_]\w*)*(?:\[.*\])?$")
_IN_FILE = re.compile(r"^([^\s:>›][^:>›]*?\.\w+)(?:::| > | › )(\S.*)$")
_WORD = r"(?:test_\w+|\w+_test|Test[A-Z0-9_]\w*|\w+Tests?|test[A-Z]\w*)"
_BARE = re.compile(rf"^(?:\w+(?:::|\.))*{_WORD}(?:(?:::|\.|#)\w+)*(?:\[.+\])?$")
_SUBTEST = re.compile(r"^Test[A-Z0-9_]\w*(?:/[^\s/]+)+$")  # Go: TestPost/zero_amount
_RUST = re.compile(r"^(?:\w+::)*tests?::\w+$")  # ledger::tests::rejects_zero
_TESTISH = re.compile(r"(?:^|[^A-Za-z])(?:tests?|spec)(?![a-z])|(?:^|\W)Test[A-Z]")
_VAGUE = re.compile(r"\*|…|\.\.\.|<[^>]*>")
_NONE = {"none", "n a", "na", "nothing", "no new test", "no new tests", "no tests", "no gates",
         "none new", "no gate", "no test"}  # fmt: skip
_ALL = {"all", "all gates", "all of them", "all green", "every gate", "as in the header",
        "all gates of the header", "the header s", "all of the header s"}  # fmt: skip
RUNNERS = {"pytest", "py.test", "python", "python3", "uv", "uvx", "poetry", "npx", "npm", "pnpm",
           "yarn", "bunx", "bun", "vitest", "jest", "node", "go", "cargo", "make", "bash", "sh",
           "tox", "nox", "hatch", "deno", "playwright", "rspec", "bundle", "phpunit"}  # fmt: skip
_WHAT = (r"(?:(?:all|exact|named|new|required|the|its|unit|integration|regression|contract|e2e|"
         r"end-to-end|acceptance|smoke|property|functional|merge|quality)\s+){0,4}"
         r"(?P<what>tests?(?:\s+names?)?|(?:ci\s+)?gates?(?:\s+list)?|ci(?:\s+checks?)?|"
         r"(?<=required )checks?)"
         r"\s*(?:\([^)]*\))?")  # fmt: skip
# `Tests:`, `**Exact test names:**`, `CI gates (all green):` at the start or after a stop
_LABEL = re.compile(
    rf"(?:^|(?<=[.;]\s))\s*[*_]{{0,2}}{_WHAT}\s*[*_]{{0,2}}\s*:\s*[*_]{{0,2}}", re.I)  # fmt: skip
_BOLD_LABEL = re.compile(rf"^(\*\*|__){_WHAT}\s*\1\s*$", re.I)
_STOP = re.compile(r"\.(?=\s|$)")
_AND_MORE = re.compile(r"\b(?:also|plus|and|too|as well|gates?|checks?|stages?|jobs?)\b", re.I)
_COMMAS = re.compile(r"\s*[,;·\n]\s*(?:(?:and|or)\s+)?(?![^\[\n]{0,200}\])|\s+and\s+")
_NOT = re.compile(r"\b(?:not|but|except|without|excluding|apart from|no)\b", re.I)
_DASH = re.compile(r"\s+[—–]\s+|\s+-{1,2}\s+")
_SPAN = re.compile("\ue000(\\d+)\ue001")  # a code span, taken out while a text is divided
_PREFIX = r"(?:[A-Z][A-Z0-9]{0,15}-){1,4}(?:(?:19|20)\d\d-)?"  # as in model.ID
_TO = r"(?:\.\.+|…|\bto\b|\bthrough\b|\bbis\b)"
_AFTER = r"(?![\w%-])(?!\s*(?!(?:and|or)\b)[\w%])"  # INV-003 — 5 retries: no end of a range
# INV-001 to INV-004, INV-001 - INV-004, INV-001..004; INV-001–004 and INV-001-004 only with
# as many digits
_RANGE = re.compile(
    rf"\b({_PREFIX})(\d{{1,5}})(?:\s*(?:{_TO}|[–—-])\s*\1(\d{{1,5}})(?![\w-])"
    rf"|\s*{_TO}\s*(\d{{1,5}}){_AFTER}|(?:\s*[–—]\s*|-)(\d{{1,5}}){_AFTER})"
)
_MORE = re.compile(  # INV-001/002, ADR-0001, 0002 and 0005
    rf"\b({_PREFIX})(\d{{1,5}})((?:\s*(?:/|,|&|\band\b)\s*\d{{1,5}}(?![\w-])"
    r"(?=\s*(?:$|[,/;.)&]|and\b)))+)"
)
_ENDS = re.compile(rf"{ID.pattern}(?:\s*{_TO}\s*|[–—-]){ID.pattern}")
MAX_RANGE = 200


def is_test(name: str) -> bool:
    """An exact test name: a pytest id, a test file, `file::title`, a bare test name or
    a quoted title."""
    if len(name) > 2 and name[0] == name[-1] and name[0] in "\"'":
        return True
    if _VAGUE.search(re.sub(r"\[.*\]", "", name)):
        return False
    if m := _IN_FILE.match(name):
        path, inside = m[1], m[2]
        if " " in path and (path.split(" ")[0] in RUNNERS or path.endswith(".py")):
            return False
        if path.endswith(".py"):
            return bool(_PY_NAME.fullmatch(inside)) and (
                bool(_TEST_FILE.search(path)) or bool(_BARE.match(inside)))  # fmt: skip
        return bool(_TEST_FILE.search(path))
    if _SUBTEST.match(name) or _RUST.match(name):
        return True
    if "/" in name or re.search(r"\.[a-z]{1,5}$", name):
        return " " not in name and bool(_TEST_FILE.search(name))
    return bool(_BARE.match(name))


def _names_a_test(text: str) -> bool:
    """`tests/test_*.py`, `test_<name>`: a test, and not exactly which."""
    return bool(_TESTISH.search(text) and _VAGUE.search(text)) and " " not in text


def _in_command(text: str) -> list[str]:
    """The tests a command line runs: `pytest -q tests/test_a.py::test_one`."""
    try:
        argv = shlex.split(text)
    except ValueError:
        return []
    return [a for a in argv[1:] if is_test(a)] if argv and argv[0] in RUNNERS else []


def _named_part(text: str) -> str:
    """What stands before the dash that explains it."""
    return _DASH.split(re.sub(r"[ \t]+", " ", text))[0]


def _loose(text: str, line: int, pack: Pack) -> list[str]:
    """The tests a text names without quotes, wherever in it: by file, or a bare name at
    its start (`test_two passes`)."""
    found = []
    for i, word in enumerate(CODE.sub(" ", text).split()):
        word = plain(word).strip("()\"'").rstrip(".,;:")
        by_file = "::" in word or "/" in word or "." in word
        if is_test(word) and (by_file or i == 0):
            found.append(word)
        elif "::" in word and _TESTISH.search(word):
            pack.problem(line, f"not an exact test name: {_short(word)}")
    return found


def tests_of(text: str, line: int, pack: Pack) -> list[Named]:
    """The test names of one entry under `Tests:`."""
    if words(_named_part(text)) in _NONE:
        return []
    marked = [m[2].strip() for m in CODE.finditer(text)]
    found: list[str] = []
    if marked:
        vague = [name for name in marked if not is_test(name) and _names_a_test(name)]
        for name in vague:
            pack.problem(line, f"`{name}` is not an exact test name")
        for name in marked:
            found += [name] if is_test(name) else _in_command(name)
        # in a list of names each is one; a span in a sentence explains
        for piece in _COMMAS.split(_named_part(text)) if found else ():
            alone = CODE.fullmatch(piece.strip(" ."))
            if alone and (name := alone[2].strip()) not in vague and not (
                    is_test(name) or _in_command(name)):  # fmt: skip
                pack.problem(line, f"not an exact test name: `{name}`")
        for piece in _COMMAS.split(CODE.sub(" ", _named_part(text))):
            found += _loose(piece, line, pack)  # and those beside them without quotes
        if not found and not vague:
            pack.problem(line, f"names no exact test: {_short(text)}")
        return [Named(name, line) for name in found]
    whole = re.sub(r"[ \t]+", " ", plain(text)).rstrip(".;,")
    if is_test(whole):
        return [Named(whole, line)]
    whole, explained = _DASH.split(whole)[0], False
    for piece in _COMMAS.split(whole):
        piece = piece.strip().rstrip(".")
        if not piece:
            continue
        if is_test(piece):
            found.append(piece)
        elif inside := _in_command(piece) or _loose(piece, line, pack):
            found += inside  # tests/test_a.py::test_one passes, and what it proves
            explained = True
        elif not explained or _names_a_test(piece):
            pack.problem(line, f"not an exact test name: {_short(piece)}")
    return [Named(name, line) for name in found]


def gates_of(text: str, line: int, pack: Pack, item: bool = False) -> list[Named]:
    """The gate names of one entry under `CI gates:`. In a list (`item`) an entry is one
    gate, or several with commas between, and what follows a dash explains."""
    if words(_named_part(text)) in _NONE:
        return []
    if words(_named_part(text)) in _ALL:
        if not pack.gates:
            pack.problem(line, f"“{_short(text)}”: the header lists no gates")
        return [Named(g.name, line) for g in pack.gates]
    spans = [m[2].strip() for m in CODE.finditer(text)]
    counter = iter(range(len(spans)))
    text = CODE.sub(lambda m: f"\ue000{next(counter)}\ue001", text)
    text = re.sub(r"[ \t]+", " ", plain(re.sub(r"\([^)]*\)", "", text)))
    if item:
        text = _DASH.split(text)[0]
    known = {g.name.lower() for g in pack.gates}
    found: list[Named] = []

    def shown(name: str) -> str:
        return _short(_SPAN.sub(lambda m: f"`{spans[int(m[1])]}`", name))

    for piece in _COMMAS.split(text):
        name = re.split(r":(?=\s|$)", _DASH.split(piece)[0])[0].strip().rstrip(".")
        if not name or (found and words(name) == "all green"):
            continue
        inside = _SPAN.findall(name)
        if _NOT.search(name):
            pack.problem(line, f"“{shown(name)}”: name the gates, not those that are left out")
        elif inside:
            found += [Named(spans[int(i)], line) for i in inside]
        elif re.fullmatch(r"[A-Za-z0-9][\w./:+-]*", name) or name.lower() in known \
                or name.split(" ")[0] in RUNNERS:  # fmt: skip
            found.append(Named(name, line))
        else:
            pack.problem(line, f"not a gate's name: {shown(name)} (one of several words stands in "
                               "backticks)")  # fmt: skip
    return found


@dataclass
class _Open:
    """A label whose list may go on below it."""

    kind: str  # tests, gates
    indent: int
    in_list: bool  # the label is itself a list item: only what is nested belongs to it
    bare: bool  # nothing on its own line
    heading: bool = False

    def covers(self, block: Block) -> bool:
        if self.heading:
            return True
        if self.in_list:
            return block.indent > self.indent
        return self.bare or block.kind != "text" and (
            block.indent > self.indent or not block.apart)  # fmt: skip


class _Reader:
    def __init__(self, pack: Pack) -> None:
        self.pack = pack
        self.tests: list[Named] = []
        self.gates: list[Named] = []
        self.column: dict[str, int] = {}  # of the table being read

    def take(self, kind: str, text: str, line: int, item: bool = False) -> None:
        if not text.strip(" .;:\n"):
            return
        if kind == "tests":
            self.tests += tests_of(text, line, self.pack)
        elif kind == "gates":
            self.gates += gates_of(text, line, self.pack, item)
        else:
            for m in CODE.finditer(text):
                name = m[2].strip()
                if name[:1] in "\"'":
                    continue  # outside a list of tests a quoted word is a value
                if is_test(name):
                    self.tests.append(Named(name, line + text.count("\n", 0, m.start())))
                elif _names_a_test(name):
                    self.pack.problem(line, f"`{name}` is not an exact test name")
            self.tests += [Named(name, line) for name in _loose(text, line, self.pack)]

    def left_over(self, rest: str, line: int) -> None:
        """What stands after the full stop that ended a line of gates."""
        known = {g.name.lower() for g in self.pack.gates}
        for name in (m[2].strip() for m in CODE.finditer(rest)):
            if is_test(name) or " " in name:
                continue
            if name.lower() in known or _AND_MORE.search(CODE.sub(" ", rest)):
                self.pack.problem(line, f"is `{name}` a gate? It stands after the full stop that "
                                        "ends the list of gates")  # fmt: skip
            else:
                self.pack.note(line, f"`{name}` is not read as a gate: it stands after the full "
                                     "stop that ends their list")  # fmt: skip

    def head(self, row: str) -> None:
        """The head of a table: which column holds the gates or the tests."""
        self.column = {}
        for i, cell in enumerate(cells(row)):
            name = words(cell)
            if re.search(r"\bgates?\b|^ci$", name):
                self.column.setdefault("gates", i)
            elif re.search(r"\btests?\b", name):
                self.column.setdefault("tests", i)

    def row(self, kind: str, text: str, line: int) -> None:
        parts = cells(text)
        kinds: list[str] = [k for k in ("tests", "gates") if k in self.column] or [kind]
        for one in kinds:
            at = self.column.get(one, 0 if one == "gates" else -1)
            cell = parts[at] if 0 <= at < len(parts) else text
            if one != "gates" and at < 0:
                self.take(one, cell, line)
            elif cell.strip():
                self.take(one, cell, line, item=True)


def acceptance(lines: Iterable[tuple[int, str]], pack: Pack) -> tuple[list[Named], list[Named]]:
    """(tests, gates) of an acceptance section: what stands under `Tests:` and `CI
    gates:`, and beside them every code span that is an exact test name.

    A label with names on its own line has these and what is nested below; one without
    has the list under it. A sentence ends that list, unless it ends in a colon."""
    read = _Reader(pack)
    label: _Open | None = None
    ended = ""  # the sentence that ended a list of gates
    found = blocks(lines, starts=_LABEL.match)
    for i, block in enumerate(found):
        text, line = block.text, block.line()
        after = found[i + 1] if i + 1 < len(found) else None
        if block.kind != "row":
            read.column = read.column if block.kind == "ruler" else {}
        if block.kind == "ruler":
            continue
        if block.kind == "heading":
            name = words(text)
            kind = ("gates" if re.search(r"\bgates?\b|^ci$", name)
                    else "tests" if re.search(r"\btests?\b", name) else "")  # fmt: skip
            label, ended = _Open(kind, -1, False, True, heading=True) if kind else None, ""
            continue
        if block.kind == "row":
            if after and after.kind == "ruler":
                read.head(text)
            else:
                read.row(label.kind if label and label.covers(block) else "", text, line)
            continue
        if bold := _BOLD_LABEL.match(text):
            label = _Open(_kind(bold["what"]), block.indent, block.kind == "item", True)
            ended = ""
            continue
        labels = list(_LABEL.finditer(text))
        if labels:
            read.take("", text[: labels[0].start()], line)
            for n, m in enumerate(labels):
                kind = _kind(m["what"])
                piece = text[m.end() : labels[n + 1].start() if n + 1 < len(labels) else None]
                rest = ""
                if kind == "gates" and (stop := _STOP.search(piece)):  # gates: full. And so on
                    piece, rest = piece[: stop.start()], piece[stop.end() :]
                read.take(kind, piece, block.line(m.end()))
                read.take("", rest, line)
                read.left_over(rest, line)
                label = _Open(kind, block.indent, block.kind == "item", not piece.strip(" .;\n"))
            ended = ""
            continue
        if label and label.covers(block):
            named = block.kind != "text" or _only_names(label.kind, text)
            if named and not (text.endswith(":") and not CODE.search(text)):
                read.take(label.kind, text, line, item=block.kind == "item")
                continue
            if text.endswith(":"):
                continue  # what stands above more of the same list
            if not label.heading:
                ended = text if label.kind == "gates" else ""
                label = None
        elif label:
            label = None
        if ended and block.kind == "item" and _lone_name(text):
            pack.problem(line, f"is {_short(text)} a gate? It stands after “{_short(ended)}”, "
                               "which ends the list of gates")  # fmt: skip
        read.take("", text, line)
    return _once(read.tests), _once(read.gates)


def reads_label(line: str) -> bool:
    """`Tests: …` or `CI gates: …`, whatever part of a prompt it stands in."""
    return bool(_LABEL.match(line) or _BOLD_LABEL.match(line.strip()))


def _kind(what: str) -> str:
    return "tests" if what.lower().startswith("test") else "gates"


def _only_names(kind: str, text: str) -> bool:
    """A paragraph that is a list of names, not a sentence."""
    if kind == "tests":
        rest = CODE.sub(" ", text)
        if rest != text:
            return not re.search(r"\w{2,}", re.sub(r"\band\b", " ", rest))
        return all(is_test(p.strip()) for p in re.split(r"[,;\n]|\s+and\s+", plain(text)) if p)
    return all(_lone_name(p) for p in re.split(r"[,;\n]|\s+and\s+", text) if p.strip())


def _lone_name(text: str) -> bool:
    return bool(re.fullmatch(r"\s*(?:`[^`]+`|[A-Za-z][\w./:-]*)\s*", text))


def _unclear(m: re.Match) -> bool:
    """INV-9-12: a range, or a longer ID."""
    return bool(m[5]) and len(m[5]) != len(m[2]) and not re.search("[–—]", m[0])


def ids_in(text: str, say=lambda why: None) -> list[str]:
    """Every ID `text` names, `INV-001 to INV-004` and `INV-001/002` written out. `say`
    gets why one is not: a range that runs backwards or is no list any more."""
    found: list[str] = []
    for m in _RANGE.finditer(text):
        end = m[3] or m[4] or m[5]
        if _unclear(m):
            continue
        low, high = int(m[2]), int(end)
        if not low < high <= low + MAX_RANGE:
            say(f"{' '.join(m[0].split())}: "
                + ("runs backwards" if high <= low else f"more than {MAX_RANGE} IDs"))  # fmt: skip
        else:
            found += [f"{m[1]}{n:0{len(m[2])}d}" for n in range(low, high + 1)]
    for m in _MORE.finditer(text):
        found += [f"{m[1]}{n}" for n in (m[2], *re.findall(r"\d+", m[3]))]
    found += ID.findall(text)
    return list(dict.fromkeys(found))


def constraints(lines: Iterable[tuple[int, str]], pack: Pack) -> list[Named]:
    """The IDs of a constraints section. What names none is a problem: a rule in the
    pack's own words is in no registry, so nobody can keep it."""
    found: list[Named] = []
    read = blocks(lines)
    for block, after in zip(read, [*read[1:], None], strict=False):
        head = block.kind == "row" and after and after.kind == "ruler"
        if head or block.kind in ("heading", "ruler") or words(block.text) in _NONE:
            continue
        text, line = plain(block.text), block.line()
        ids = ids_in(text, lambda why, line=line: pack.problem(line, why))
        if not ids:
            if not text.endswith(":"):
                pack.problem(line, f"a constraint is named by its ID only: {_short(text)}")
            continue
        found += [Named(name, line) for name in ids]
        rest = _RANGE.sub(lambda m: m[0] if _unclear(m) else " ", _MORE.sub(" ", text))
        if _ENDS.search(rest):  # SEC-1.1 to SEC-1.4
            pack.problem(line, f"write every ID of this range out: {_short(text)}")
        rest = ID.sub(" ", rest)
        lead = re.split(r"\w*[A-Za-z]{2,}", re.sub(r"\band\b", " ", _named_part(rest)))[0]
        if re.search(r"\d", lead) or re.search(rf"\b{_PREFIX}\d", rest):
            pack.problem(line, f"write every ID out, a part of this is not read: {_short(text)}")
        if re.search(r"[A-Za-z]{2,}", re.sub(r"\band\b", " ", rest)):
            pack.note(line, f"the words beside {ids[0]} are not read: its text comes from the "
                            "repository's own registry")  # fmt: skip
    return _once(found)


def _once(names: list[Named]) -> list[Named]:
    return list({n.name: n for n in reversed(names)}.values())[::-1]


def _short(text: str) -> str:
    text = " ".join(text.split())
    return text if len(text) <= 80 else text[:77] + "…"
