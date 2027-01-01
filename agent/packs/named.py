"""The tests and gates an older prompt's acceptance names, in its own words (lane B, row B11).

    - Test `shelf_is_lent_once` passes in CI (two readers, one copy).
    - CI gates: `lint`, `unit`.

    Tests in `tests/pack04/test_shelf.py`: `test_a`, `test_b`. CI gates green: `lint`, `unit`.

A name of a test need not begin with test_: what stands right behind the word, or in the list
it opens, is one. What is taken here is taken out of the text, and the rest is read as in any
other pack (acceptance.py).
"""

from __future__ import annotations

import re
import shlex
from collections.abc import Iterator
from dataclasses import dataclass, field

from .acceptance import RUNNERS, is_test
from .markdown import CODE, ITEM, heading
from .model import Named

_T = "\ue000\\d+\ue001"  # a name, taken out while the text is read
_SEP = r"\s*(?:,\s*(?:and\s|or\s|plus\s)?|;|/|&|\+|·|\band\b|\bplus\b)\s*"
_REMARK = r"(?:\s*\([^()]*\))?"
_RUN = rf"{_T}{_REMARK}(?:{_SEP}{_T}{_REMARK})*"
_OF = (r"(?:(?:all|of|the|these|exact|named|new|required|following|unit|integration|regression|"
       r"contract|e2e|end-to-end|acceptance|smoke|property|functional|existing|ci|merge|quality|"
       r"blocking|cumulative|full|other)[\s-]+){0,6}")  # fmt: skip
_FILES = rf"(?:the\s+)?(?:files?\s+|modules?\s+)?(?P<files>{_T}(?:{_SEP}{_T})*)"
_ARE = (r"(?:\s*(?:,|—|–|-)?\s*(?:(?:must|have\s+to|has\s+to|to|all|both|still|that|are|is|be|"
        r"stays?|remains?)\s+)*")  # fmt: skip
_PASSES = rf"{_ARE}(?:green|pass(?:es|ing|ed)?|succeeds?)(?:\s+in\s+ci)?)"
_GREEN = rf"{_ARE}(?:green|pass(?:es|ing|ed)?|succeeds?|exists?)(?:\s+in\s+ci)?)"
_COLON = r"[*_]*\s*(?::|—|–|\s-\s|\()\s*[*_]*\s*"
_LISTED = (rf"(?P<run>{_RUN})(?:\s*[,(—–-]?\s*(?:both|all|each|tests?)?\s*(?:in|from)\s+"
           rf"(?P<at>{_T})\)?)?")  # fmt: skip
# "Test `a` passes", "Tests in `tests/test_a.py`: `b`, `c`", "Named tests (exact): `a`"
_TESTS = re.compile(
    rf"(?<![\w-]){_OF}tests?(?:,?\s+(?:names?|named|called|cases?|functions?|ids?)"
    rf"(?:\s+exactly)?)?{_REMARK}"
    rf"(?:\s+(?:in|from|of|under|at)\s+{_FILES})?{_GREEN}?{_REMARK}(?:{_COLON}|\s+[*_]*)"
    rf"{_LISTED}",
    re.I)  # fmt: skip
# "`b` and `c` in `tests/test_a.py`"
_TESTS_IN = re.compile(
    rf"(?P<run>{_RUN})\s*,?\s*(?:\(\s*)?(?:tests?\s+)?(?:(?:must\s+|all\s+|both\s+)*(?:exists?|lives?|"
    rf"pass(?:es)?|are|is)\s+)?(?:in|from)\s+{_FILES}\s*\)?",
    re.I,
)
# "`x` passes", and not "`x` passes validation"
_PASS = re.compile(
    rf"(?P<run>{_RUN}){_PASSES}\b(?=\s*(?:$|[.,;:()|—–*\n]|and\b|again\b|too\b|"
    rf"locally\b|"
    r"without\b|(?:in|on|by)\s+(?:ci|main|a\s+clean|the\s+(?:pipeline|"
    r"branch))\b))",
    re.I,
)
_CLEAN = re.compile(rf"(?P<run>{_RUN}){_ARE}(?:clean|quiet|silent))\b", re.I)  # `ruff` is clean
# "the old test `x` is deleted", "do not change the test `x`"
_GONE = re.compile(r"\s*(?:is|are|was|were|gets?)\s+(?:\w+\s+)?(?:deleted|removed|dropped|gone|"
                   r"retired|"
                   r"not\s+(?:touched|changed|edited))\b", re.I)  # fmt: skip
_LEFT_ALONE = re.compile(
    r"\b(?:not|never|don[’']t)\s+(?:change|touch|edit|modify|delete|remove|"
    r"rename|"
    r"skip|weaken)\b[^.;:]*$|\b(?:delete|remove|drop|"
    r"retire)s?\b[^.;:]*$",
    re.I,
)
_HELPER = re.compile(r"\b(?:helpers?|fixtures?|factory|function|import|use|uses|using|call|calls)\b"
                     r"[^.;:]*$", re.I)  # fmt: skip
# "the function `test_mode_enabled` returns false": its name begins with test_ and it is none
_NO_TEST = re.compile(
    r"(?<!test )(?<!tests )\b(?:functions?|methods?|helpers?|flags?|settings?|variables?|fixtures?|"
    rf"columns?|parameters?|options?|keys?)\s+{_T}(?:\s+(?:in|from|of)\s+{_T})?", re.I)  # fmt: skip
_GATE = r"(?:ci[\s-]+)?(?:gates?|checks?|stages?|jobs?|pipeline|ci)"
_GATES = re.compile(
    rf"(?<![\w-])(?:{_OF}{_GATE}(?:\s+(?:list|stack|names?))?{_REMARK}{_GREEN}?"
    r"|(?:(?<=^)|(?<=\n)|(?<=^[-*+] )|(?<=\n[-*+] )|(?<=\ball ))green(?:\s+in\s+ci)?)"
    rf"{_REMARK}[*_]*\s*(?::|—|–)\s*[*_]*\s*", re.I)  # fmt: skip
_A_GATE = re.compile(
    r"\bci\b|\bgates?\b|\bpipeline\b|\bgreen\b|\bpass|\brequired\b|"
    r"\bquality\b",
    re.I,
)
# "lint and unit gates are green", without back ticks: only names that gates have
_PLAIN_GATES = re.compile(
    rf"(?:^|(?<=[.;:,]\s)|(?<=\n)|(?<=[-*+]\s)|(?<=\]\s))(?:(?:the|all|both)\s+)*(?P<run>[a-z][\w-]*(?:"
    rf"(?:\s*,\s*(?:and\s+)?|\s+and\s+|\s*/\s*)[a-z][\w-]*){{0,8}})\s+(?:ci\s+)?gates?{_GREEN}",
    re.I)  # fmt: skip
_USUAL = {"lint", "format", "fmt", "typecheck", "types", "type-check", "unit", "integration",
          "contract", "e2e", "build", "security", "license", "license-gate", "licence", "secrets",
          "coverage", "smoke", "schema-lint", "docs", "fast", "full"}  # fmt: skip
_GATES_BEFORE = re.compile(rf"(?<![\w-]){_OF}(?:ci[\s-]+)?gates?\s+(?P<run>{_RUN}){_GREEN}?", re.I)
_GATES_AFTER = re.compile(
    rf"(?P<run>{_RUN})\s+(?:(?:becomes?|is\s+now|is|are)\s+(?:an?\s+)?)?(?:\w+\s+)?{_GATE}\b"
    rf"{_GREEN}?", re.I)  # fmt: skip
_ENDS = re.compile(r"\.(?=\s|$)|;\s+(?=[A-Z])|\n\s*\n")
_ALL = re.compile(r"^(?:all|every one|all of (?:them|the header)|as in the header|the header’?s|"
                  r"all green|green)(?:\s+(?:green|gates?|of them))*$", re.I)  # fmt: skip
# names that no pack has to explain
_COMMON = re.compile(
    r"lint|format|fmt|build|tests?|units?|unit-tests?|integration|e2e|smoke|coverage|security|sast|"
    r"type-?check|types|contracts?|docs|[\w-]+-(?:gate|check|lint|scan|tests?)|ruff|mypy|pytest|"
    r"eslint|prettier|tsc|vitest|jest|black|isort|flake8|clippy|semgrep|bandit|gitleaks|trivy|"
    r"playwright|typecheck", re.I)  # fmt: skip
_NO_NAME = re.compile(r"none|n/?a|nothing|no|all|tbd|unchanged", re.I)
_COLUMN = re.compile(r"[*_]*(?:(?P<tests>(?:exact\s+|named\s+)?tests?(?:\s+names?)?)|"
                     r"(?:ci\s+)?(?:gate|check)s?)[*_]*", re.I)  # fmt: skip
_SLUG = re.compile(r"[A-Za-z][\w/-]*")
# a line that is a label and no more opens a list: `**Tests (exact names):**`
_LABEL = re.compile(
    rf"^\s*(?:[-*+]\s+)?[*_]*(?:(?:add|write|with|keep|"
    rf"run)\s+)?{_OF}(?:(?P<tests>tests?(?:\s+(?:names?|cases?|functions?))?"
    rf"(?:\s+in\s+{_FILES})?)|(?P<gates>{_GATE}(?:\s+(?:list|stack|names?))?))"
    rf"{_GREEN}?{_REMARK}\s*[*_]*\s*:?\s*[*_]*\s*$", re.I)  # fmt: skip
_SNAKE = re.compile(r"(?<![\w`/.:-])[a-z][a-z0-9]*(?:_[a-z0-9]+)+(?![\w/(]|\.\w|::)")
_FILE = re.compile(r"(?:^|/)[\w.@$\[\]-]*\.[A-Za-z]{1,5}$|/$")


@dataclass
class Found:
    tests: list[Named] = field(default_factory=list)
    gates: list[Named] = field(default_factory=list)
    rest: list[tuple[int, str]] = field(default_factory=list)  # the lines without them
    unclear: list[Named] = field(default_factory=list)  # a test or a gate: nobody can tell


@dataclass
class _Unit:
    """A paragraph, or an item of a list, with the lines that go on below it."""

    numbers: list[int]
    text: str
    indent: int = -1  # of an item


def _units(lines: list[tuple[int, str]]) -> Iterator[_Unit]:
    unit: _Unit | None = None
    last = 0
    for number, line in lines:
        if not line.strip() or heading(line):
            if unit:
                yield unit
            unit = None
            yield _Unit([number], line)
        elif ITEM.match(line) or unit is None or line.lstrip()[0] == "|" or number > last + 1:
            if unit:
                yield unit
            at = len(line) - len(line.lstrip()) if ITEM.match(line) else -1
            unit = _Unit([number], line, at)
        else:
            unit.numbers.append(number)
            unit.text += f"\n{line}"
        last = number
    if unit:
        yield unit


class _Held:
    """A text with its names taken out: code spans, and bare words that are exact tests."""

    def __init__(self, text: str, snake: bool) -> None:
        self.names: list[tuple[str, str]] = []  # (the name, as it is written)
        text = re.sub("[\ue000\ue001]", " ", text)
        text = CODE.sub(lambda m: self._take(m[2].strip(), m[0]), text)
        text = re.sub(r"[^\s,;()`\ue000\ue001]+", self._bare, text)
        self.text = _SNAKE.sub(lambda m: self._take(m[0], m[0]), text) if snake else text

    def _take(self, name: str, written: str) -> str:
        self.names.append((name, written))
        return f"\ue000{len(self.names) - 1}\ue001"

    def _bare(self, m: re.Match) -> str:
        word = m[0].strip("*\"'.:")
        sure = is_test(word) and ("_" in word or "::" in word)
        return m[0].replace(word, self._take(word, word), 1) if sure else m[0]

    def of(self, text: str) -> list[str]:
        return [self.names[int(i)][0] for i in re.findall("\ue000(\\d+)\ue001", text)]

    def of_all(self, text: str) -> str:
        """A text with its names in it, without their marks."""
        return re.sub("\ue000(\\d+)\ue001", lambda m: self.names[int(m[1])][0], text)

    def written(self, text: str) -> str:
        return re.sub("\ue000(\\d+)\ue001", lambda m: self.names[int(m[1])][1], text)


def _command(name: str) -> bool:
    try:
        argv = shlex.split(name)
    except ValueError:
        return True
    return bool(argv) and (argv[0].rsplit("/", 1)[-1] in RUNNERS or argv[0].startswith("./")) and (
        len(argv) > 1)  # fmt: skip


def _as_test(name: str, file: str, sure: bool) -> str:
    """The exact name of a test, or "". `sure`: it stands where nothing but a test can."""
    if is_test(name):
        return f"{file}::{name}" if file and not re.search(r"::|/|\.\w+$|^[\"']", name) else name
    if _command(name) or _FILE.search(name) or re.search(r"\*|…|<|\.\.\.", name):
        return ""
    if re.fullmatch(r"\w+(?:(?:::|\.|#)\w+)*", name) and ("_" in name or sure):
        return f"{file}::{name}" if file else name
    if sure and " " in name and not re.search(r"[`=;|]", name):  # it("lends a book once")
        quote = "'" if '"' in name else '"'
        name = f"{quote}{name}{quote}"
        return f"{file}::{name}" if file else name
    return ""


def _as_gate(name: str) -> str:
    if _NO_NAME.fullmatch(name):
        return ""
    if is_test(name) or _command(name) or _FILE.search(name) or not re.fullmatch(
            r"[A-Za-z][\w.:/-]*(?: [\w:-]+){0,3}", name):  # fmt: skip
        return ""
    return name


_TEST_FILE = re.compile(r"[\w./-]+\.\w{1,4}")
# - Test: a boat cannot moor twice
_PROSE = re.compile(
    r"(\s*(?:[-*+]\s+)?[*_]*)tests?\s*:[*_]*\s+(?=(?:an?|the|no|every|each|"
    r"it)\s)",
    re.I,
)


def take(lines: list[tuple[int, str]], mode: str, gates: list[str]) -> Found:
    """What an acceptance names. `mode`: "tests" or "gates", when the whole part is a list of
    them. `gates`: those of the pack's header."""
    found = Found()
    known = {g.lower() for g in gates}
    column = 0  # of a table: where its tests or gates stand
    under, file, deep = mode, "", -2  # the list a label has opened, and how deep the label stands
    over: tuple[int, str, Named] | None = None  # - tests/test_a.py, and below it, deeper: - test_b
    for unit in _units(lines):
        text = unit.text
        if not text.strip():
            found.rest += zip(unit.numbers, [text], strict=True)
            continue
        row = text.lstrip()[0] == "|"
        item = unit.indent >= 0 or row
        cells = [c.strip() for c in text.strip().strip("|").split("|")] if row else []
        heads = ((i, m) for i, c in enumerate(cells) if (m := _COLUMN.fullmatch(c)))
        if row and not (column and under) and (head := next(heads, None)):
            column, under, file, deep = head[0], "tests" if head[1]["tests"] else "gates", "", -1
            found.rest.append((unit.numbers[0], ""))
            continue
        if row and under and 0 < column < len(cells):  # | moors once | `boat_moors_once` |
            text = unit.text = f"| {cells[column]} |"
        if under and not mode and (not item or unit.indent < deep):
            under = ""
        if _PROSE.match(text) and "`" not in text and not re.search(r"\w_\w|::", text):
            found.rest += zip(unit.numbers, _PROSE.sub(r"\1", text).split("\n"), strict=True)
            continue
        held = _Held(text, snake=bool(under == "tests" or re.search(r"\btests?\b", text, re.I)))
        if label := _LABEL.match(held.text):
            under = "tests" if label["tests"] else "gates"
            deep = unit.indent + 1 if item else 0
            named = held.of(label["files"] or "")
            file = named[0] if len(named) == 1 and is_test(named[0]) else ""
            found.rest += [(n, "") for n in unit.numbers]
            continue
        if over and not over[0] < unit.indent:
            over = None
        before = len(found.tests)
        left = _read(held, unit, found, under if item or mode else "", over[1] if over else file,
                     known, gates)  # fmt: skip
        new = found.tests[before:]
        if over and new and over[2] in found.tests:  # the file was only the head of its list
            found.tests.remove(over[2])
        if under == "tests" and item and len(new) == 1 and _TEST_FILE.fullmatch(new[0].name):
            over = (unit.indent, new[0].name, new[0])
        parts = held.written(left).split("\n")
        found.rest += zip(unit.numbers, parts, strict=True)
    return found


def _read(held: _Held, unit: _Unit, found: Found, under: str, file: str, known: set[str],
          header: list[str]) -> str:  # fmt: skip
    """Takes the names of one unit. -> its text without them"""
    text = held.text

    def line(at: int) -> int:
        return unit.numbers[held.text.count("\n", 0, at)] + 1

    def blank(m: re.Match) -> None:
        nonlocal text
        gone = re.sub(r"[^\n]", " ", m[0])
        text = text[: m.start()] + gone + text[m.end() :]

    def tests(names: list[str], of: str, sure: bool, at: int) -> bool:
        good = [n for name in names if (n := _as_test(name, of, sure))]
        found.tests += [Named(n, line(at)) for n in good]
        return bool(good)

    def one_file(m: re.Match) -> str:
        named = held.of(m["files"] or m.groupdict().get("at") or "")
        return named[0] if len(named) == 1 and is_test(named[0]) else ""

    if under:
        start = re.match(r"^\s*(?:\||[-*+]|\d{1,3}[.)])?\s*(?:\[[ xX]\]\s+)?[*_]*", text)
        m = re.compile(_LISTED).match(text, start.end() if start else 0)
        of = held.of(m["at"])[0] if m and m["at"] else file
        one = _ONE_FILE.match(text, start.end() if start else 0)  # `tests/test_a.py`: `b`, `c`
        if under == "tests" and one and is_test(held.of(one["files"])[0]) and tests(
                held.of(one["run"]), held.of(one["files"])[0], True, one.start()):  # fmt: skip
            blank(one)
        elif under == "tests" and m and tests(held.of(m["run"]), of, True, m.start()):
            blank(m)
        elif under == "gates":
            whole = re.compile(r"[^\n]*(?:\n[^\n]*)*").match(text, start.end() if start else 0)
            if whole and _gates(whole[0], whole.start(), held, found, known, header, line):
                blank(whole)
    for m in list(_NO_TEST.finditer(text)):
        if not _GREEN_NOW.match(text[m.end() : m.end() + 60]):
            blank(m)
    for m in list(_TESTS.finditer(text)):
        behind, before = text[m.end() : m.end() + 60], text[m.start() : m.start("run")]
        if re.fullmatch(r"(?:\W*\n?)*test\s+[*_]*", before, re.I) and re.match(
                r"\s+(?:with|against|using|on)\b", behind):  # fmt: skip
            continue  # Test `berth_number` with null and 99: a verb
        if _GONE.match(behind) or _LEFT_ALONE.search(text[max(m.start() - 120, 0) : m.end("run")]):
            blank(m)
            continue
        sure = bool(one_file(m) or _GREEN_NOW.match(behind)
                    or re.search(r"[:—–(]\s*[*_]*\s*$", before))  # fmt: skip
        if tests(held.of(m["run"]), one_file(m), sure, m.start("run")):
            blank(m)
    for m in list(_TESTS_IN.finditer(text)):
        if _HELPER.search(text[max(m.start() - 120, 0) : m.start()]) and not _GREEN_NOW.match(
                text[m.end() : m.end() + 60]):  # fmt: skip
            blank(m)
            continue
        if one_file(m) and tests(held.of(m["run"]), one_file(m), True, m.start()):
            blank(m)
    for m in list(_PLAIN_GATES.finditer(text)):
        names = re.split(r"\s*,\s*(?:and\s+)?|\s+and\s+|\s*/\s*", m["run"])
        if all(name.lower() in known | _USUAL for name in names):
            found.gates += [Named(name, line(m.start("run"))) for name in names]
            blank(m)
    pos = 0
    while m := _GATES.search(text, pos):
        pos, names = m.end(), _ENDS.split(text[m.end() : m.end() + LONGEST])[0]
        sure = bool(_A_GATE.search(m[0]))
        if _gates(names, m.end(), held, found, known, header, line, sure):
            end = pos = m.end() + len(names)
            text = text[: m.start()] + re.sub(r"[^\n]", " ", text[m.start() : end]) + text[end:]
    for pattern in (_GATES_BEFORE, _GATES_AFTER):
        for m in list(pattern.finditer(text)):
            if _GONE.match(text[m.end() : m.end() + 60]):
                blank(m)
                continue
            good = [n for name in held.of(m["run"]) if (n := _as_gate(name))]
            if good:
                found.gates += [Named(n, line(m.start("run"))) for n in good]
                blank(m)
    for m in _CLEAN.finditer(text):
        found.gates += [Named(name, line(m.start())) for name in held.of(m["run"])
                        if name.lower() in known or _COMMON.fullmatch(name)]  # fmt: skip
    for m in list(_PASS.finditer(text)):
        for name in held.of(m["run"]):
            if name.lower() in known or _COMMON.fullmatch(name):
                found.gates.append(Named(name, line(m.start())))
            elif not is_test(name) and re.fullmatch(r"\w+", name) and "_" in name:
                many = len(name.strip("_").split("_")) > 2
                (found.tests if many else found.unclear).append(Named(name, line(m.start())))
    return text


LONGEST = 2000  # characters that a list of gates may have
_ONE_FILE = re.compile(rf"(?P<files>{_T})\s*(?::|—|–|\s-\s|\()\s*(?P<run>{_RUN})", re.I)
_GREEN_NOW = re.compile(rf"{_REMARK}{_GREEN}\b|\s+(?:covers?|proves?|shows?|in\s+ci)\b", re.I)


def _pieces(text: str) -> list[str]:
    """What a list without marks names: `ruff, mypy / pytest and unit`."""
    plain = re.sub(r"\([^()]*\)|[*_](?!\w)|(?<!\w)[*_]", " ", text).strip(" .\n")
    found = [p.strip() for p in re.split(r"\s*[,;+&·\n]\s*(?:and\s+)?|\s+and\s+|\s+/\s+", plain)]
    return [re.sub(r"\s+(?:(?:are|is|all|stay)\s+)*(?:green|pass(?:es)?)$", "", p)
            for p in found if p]  # fmt: skip


def _gates(text: str, at: int, held: _Held, found: Found, known: set[str], header: list[str],
           line, sure: bool = True) -> bool:  # fmt: skip
    """The gates of a list: in backticks, else word by word. -> whether it is one. `sure`: the
    word before it is no "checks" or "stages" alone, which a product has, too."""
    spans = list(re.finditer(_T, text))
    if spans and len(pieces := _pieces(held.of_all(text))) > len(spans) and all(
            p.lower() in known or _SLUG.fullmatch(p) for p in pieces):  # fmt: skip
        text, spans = held.of_all(text), []  # ruff, pytest and `berth-check`
    if spans:
        good = [(n, m.start()) for m in spans if (n := _as_gate(held.of(m[0])[0]))
                and (sure or n.lower() in known or _COMMON.fullmatch(n))]  # fmt: skip
        found.gates += [Named(n, line(at + where)) for n, where in good]
        return bool(good)
    plain = re.sub(r"\([^()]*\)|[*_]", " ", text).strip(" .\n")
    if _ALL.match(plain) and header:
        found.gates += [Named(n, line(at)) for n in header]
        return True
    pieces = _pieces(text)
    if not sure and not all(p.lower() in known or _COMMON.fullmatch(p) for p in pieces):
        return False
    if _NO_NAME.fullmatch(plain):
        return False
    good = [p for p in pieces if p.lower() in known or _SLUG.fullmatch(p)
            or len(pieces) > 1 and re.fullmatch(r"[A-Za-z][\w/-]* [\w/-]+", p)]  # fmt: skip
    if not pieces or len(good) < len(pieces) or (
            len(pieces) == 1 and not (pieces[0].lower() in known or re.search(r"[-_]", pieces[0])
                                      or pieces[0].islower())):  # fmt: skip
        return False
    found.gates += [Named(p, line(at)) for p in good]
    return True
