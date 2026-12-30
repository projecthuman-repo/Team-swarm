"""What a prompt's acceptance names: exact tests and gates, and the IDs that bind it.

Every entry of a list under `Tests:` or `CI gates:` is read or is a problem: a name that
gets lost here is a check nobody runs. What stands outside such a list and was not read is
found by the last look (agent.packs.leftover).
"""

from __future__ import annotations

import re
import shlex
from collections.abc import Iterable
from dataclasses import dataclass
from functools import lru_cache

from .markdown import BRACKETS, CODE, LINK, Block, blocks, cells, plain, words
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
_CASE = r"(?:\[(?:(?!\], ).)*\])?$"  # [one two], and not the first of `test_a[1], test_a[2]`
_PY_NAME = re.compile(rf"[A-Za-z_]\w*(?:::[A-Za-z_]\w*)*{_CASE}")
_IN_FILE = re.compile(r"^([^\s:>›][^:>›]*?\.\w+)(?:::| > | › )(\S.*)$")
_WORD = r"(?:test_\w+|\w+_test|Test[A-Z0-9_]\w*|\w+Tests?|test[A-Z]\w*)"
_BARE = re.compile(rf"^(?:\w+(?:::|\.))*{_WORD}(?:(?:::|\.|#)\w+)*{_CASE}")
_SUBTEST = re.compile(r"^Test[A-Z0-9_]\w*(?:/[^\s/]+)+$")  # Go: TestPost/zero_amount
_RUST = re.compile(r"^(?:\w+::)*tests?::\w+$")  # ledger::tests::rejects_zero
_TESTISH = re.compile(r"(?:^|[^A-Za-z])(?:tests?|spec)(?![a-z])|(?:^|\W)Test[A-Z]")
_VAGUE = re.compile(r"\*|…|\.\.\.|<[^>]*>")
_NONE = {"none", "n a", "na", "nothing", "no new test", "no new tests", "no tests", "no gates",
         "none new", "no gate", "no test", "no constraints", "no new constraints"}  # fmt: skip
_ALL = {"all", "all gates", "all of them", "all green", "every gate", "as in the header",
        "all gates of the header", "the header s", "all of the header s"}  # fmt: skip
RUNNERS = {"pytest", "py.test", "python", "python3", "uv", "uvx", "poetry", "npx", "npm", "pnpm",
           "yarn", "bunx", "bun", "vitest", "jest", "node", "go", "cargo", "make", "bash", "sh",
           "tox", "nox", "hatch", "deno", "playwright", "rspec", "bundle", "phpunit", "gradle",
           "gradlew", "mvn", "mvnw", "dotnet", "swift", "mix", "bats", "ctest", "php", "ruby",
           "flutter", "dart", "sbt", "bazel"}  # fmt: skip
# these read a test's file and run nothing in it
READERS = {"ruff", "mypy", "black", "isort", "eslint", "prettier", "tsc", "biome", "fmt",
           "clippy", "shellcheck", "git", "grep", "rg", "cat", "ls", "wc", "diff"}  # fmt: skip
_BRANCHES = {"integration", "main", "master", "develop", "staging", "production", "true", "false"}
_LEFT_OUT = re.compile(r"--(?:deselect|ignore|skip|exclude)\b|-k\s+[\"']?not\b")
_WHAT = (r"(?:(?:all|exact|named|new|required|the|its|unit|integration|regression|contract|e2e|"
         r"end-to-end|acceptance|smoke|property|functional|merge|quality|green|blocking|existing)"
         r"\s+){0,4}(?P<what>tests?(?:\s+names?)?|(?:ci[\s-]+)?gates?(?:\s+list)?|"
         r"ci(?:\s+checks?)?|(?<=required )checks?)"
         r"(?:\s+(?:that\s+)?(?:must|have\s+to|to)\s+\w+(?:\s+green)?)?"
         r"\s*(?:\((?P<remark>[^)]*)\))?")  # fmt: skip
# `Tests:`, `**Exact test names:**`, `CI gates (all green):`, `**Tests** — `, "the gate `x`": at
# the start or after a stop, gates after a comma too
_LABEL = re.compile(
    rf"(?:^|(?<=[.;]\s)|(?<=,\s)(?=(?:the\s+)?(?:ci[\s-]+)?gates?\b))\s*[*_]{{0,2}}{_WHAT}"
    r"(?:\s*[*_]{0,2}\s*:(?!:)\s*[*_]{0,2}|(?:\*\*|__)?\s+[—–-]\s+|(?:\*\*|__)\s+(?=[`\w])|\s*(?=`))",
    re.I)  # fmt: skip
_BOLD_LABEL = re.compile(rf"^(\*\*|__){_WHAT}\s*\1\s*$", re.I)
_STOP = re.compile(r"\.(?=\s|$)")
_AND_MORE = re.compile(r"\b(?:also|plus|and|too|as well|gates?|checks?|stages?|jobs?)\b", re.I)
_COMMAS = re.compile(r"\s*[,;·\n]\s*(?:(?:and|or)\s+)?(?![^\[\n]{0,200}\])|\s+and\s+")
_GLOB = re.compile(r"(?<![\w*])(?=\w*test)\w+\*(?![\w*]|\.\w)", re.I)  # test_ledger_*
_NOT = re.compile(r"~~|\b(?:not|but|except|without|excluding|apart from|no)\b", re.I)
_DASH = re.compile(r"\s+[—–]\s+|\s+-{1,2}\s+")
_HELD = re.compile("\ue000(\\d+)\ue001")  # a name, taken out while a text is divided
HELD = _HELD.pattern.replace("(", "").replace(")", "")  # its place, in another pattern
_WRITTEN = re.compile(r"(?:[^\s,;()`\[\]|&+\ue000\ue001]|\[[^\[\]\n]{0,200}\])+")
_QUOTED = re.compile(r"(?<![\w=])([\"'])(?=\S)([^\"'\n]{1,200})(?<=\S)\1(?!\w)")
_JOINT = re.compile(r"(/|–|—|\.\.+|…|→|->|-{1,2}|~)")  # test_a/test_b, test_a–test_c
_NEXT_FILE = re.compile(r"\s*(?:[,;]|\band\b)\s*(?:and\s+)?(?=[^\s,;]+\.\w+(?:::| > | › )\S)")
# `lint`/`unit`, `lint` then `unit`; and `lint` runs `ruff`, `lint` = `ruff`: it is explained
_JOINS = re.compile(r"\s*(?:-+>|[^\w\s.=\ue000\ue001-]+"
                    r"|\b(?:or|then|plus|also|as well as|followed by)\b)\s*", re.I)  # fmt: skip
_EXPLAINS = re.compile(
    r"\s*=|\W*(?:(?:is|means)|(?:runs?|uses?|calls?|checks?|executes?|wraps?|covers?)"
    rf"(?:\s+(?!before|after|with)\w+){{0,2}})\s+{HELD}", re.I)  # fmt: skip
# behind “the gate `x`” when it has to pass: nothing, a few little words, “is green”; when it
# has not, or not yet; and where the next one begins
_SPANS = re.compile(r"(?:(?:[^\w`]|\b(?:and|or|then)\b)*`[^`\n]+`)+")
_HAS_TO = re.compile(
    r"(?:\W*\b(?:is|are|must|has|have|needs?|should|to|be|stays?|remains?|still|again|both|all|also"
    r"|too|as|well|now|always)\b)*(?:\W*$|\s*[,(]|\W*(?:and|or|on|in|for|at|with|before|after|when"
    r"|as|green|pass(?:es|ed)?|holds?|runs?|required|blocking)\b)", re.I)  # fmt: skip
_LATER = re.compile(r"\b(?:not|no|never|will|may|might|until|unless|once|later|comes?|missing"
                    r"|optional|off|closed)\b", re.I)  # fmt: skip
_NEXT = re.compile(r"[.;](?=\s|$)|(?:,|\band\b)(?=[^,.;]{0,30}\bgates?\b)", re.I)
# test_a to test_c, test_a … test_c; a dash only between two names without a file
_FROM_TO = re.compile(
    rf"({HELD})\s*(?:\b(?:to|through|thru|until|till|bis)\b|\.\.+|…|→|->|~|([—–-]{{1,2}}))\s*"
    rf"({HELD})"
)
_OLD = r"(?:(?:the|its|old|former|tests?|file)\s+)*"
_GOES = re.compile(  # not `x`, all but `x`, replaces `x`; `x` is removed; ~~`x`~~
    rf"\b(?:not|except(?:\s+for)?|without|excluding|instead\s+of|rather\s+than|all\s+but"
    rf"|(?:replac|remov|delet)(?:es?|ing)|drops)\s+{_OLD}{HELD}(?:\s+(?:and|or)\s+{HELD})*"
    rf"|{HELD}\W{{0,3}}(?:(?:is|are|was|were|gets?|be|has\s+been)\s+)?(?:now\s+)?(?:removed"
    r"|deleted|dropped|gone|retired|replaced|renamed|not\s+needed"
    r"|no\s+longer\s+(?:exists?|needed|there|required|runs?))\b"
    r"|~~[^~]*~~", re.I)  # fmt: skip
# what stands before a bare test name that is meant, and after one
_MEANT = re.compile(
    r"(?:^|[(:,;/+&|\n\ue001]|\b(?:and|or|also|plus|tests?|by|see))[\s*_\"'\[\]xX]*$", re.I
)
_PASSES = re.compile(
    rf"^[\s*_\"'),]*(?:(?:{HELD}|still|now|again|must|both|all|and|is|are|be|stays?)[\s,]+)*"
    r"(?:pass(?:es)?|green|holds?|proves?|covers?|checks?|shows?)\b", re.I)  # fmt: skip
_PREFIX = r"(?:[A-Z][A-Z0-9]{0,15}-){1,4}(?:(?:19|20)\d\d-)?"  # as in model.ID
_TO = (r"(?:\.\.+|…|~|\b(?:up\s+)?to\b(?:\s+and\s+including\b)?|\bthrough\b|\bthru\b|\buntil\b"
       r"|\bbis\b)")  # fmt: skip
_AFTER = r"(?![\w%-])(?!\s*(?!(?:and|or)\b)[\w%])"  # INV-003 — 5 retries: no end of a range
# INV-001 to INV-004, INV-001 - INV-004, INV-001..004; INV-001–004, INV-001 - 004 and
# INV-001-004 only with as many digits
_RANGE = re.compile(
    rf"\b({_PREFIX})(\d{{1,5}})(?:\s*(?:{_TO}|[–—]|-{{1,2}})\s*\1(\d{{1,5}})(?![\w-])"
    rf"|\s*{_TO}\s*(\d{{1,5}}){_AFTER}|(?:\s*[–—]\s*|-|\s+-{{1,2}}\s+)(\d{{1,5}}){_AFTER})"
)
_MORE = re.compile(  # INV-001/002, ADR-0001, 0002 and 0005
    rf"\b({_PREFIX})(\d{{1,5}})((?:\s*(?:/|,|&|\band\b)\s*\d{{1,5}}(?![\w-])"
    r"(?=\s*(?:$|[,/;.)&]|and\b)))+)"
)
# what else is a range, and nobody can write it out: SEC-1.1 to SEC-1.4, INV-001 → INV-004,
# INV-001 ff., INV-001+, INV-00x, INV-{1..4}
_ENDS = re.compile(
    rf"(?:\bbetween\s+{ID.pattern}\s+and\s+|{ID.pattern}(?:\s*{_TO}\s*|[–—-]|\s*(?:→|->)\s*))"
    rf"{ID.pattern}|{ID.pattern}(?:\s*\+(?!\s*[A-Z\d])|\s*ff\b|\s+f\.|\s*,?\s*(?:…|\.\.\.|etc\b)"
    r"|\s+(?:onwards?|upwards?|and\s+(?:up|above|following|later|higher))\b)"
    rf"|\b{_PREFIX}(?:\d*[xX*]+(?!\w)|[{{\[(]\d)"
)
# INV-001 to INV-004 except INV-003; INV-003 does not apply here
_BUT = re.compile(
    rf"\b(?:not|except(?:\s+for)?|excluding|without|but)\s+(?:for\s+)?(?={ID.pattern})"
    rf"|~~\W*(?={ID.pattern})|{ID.pattern}\W+(?:(?:does|do|is|are)\s+not|(?:does|is)n['’]t)\b",
    re.I,
)
# no ID, though it looks like one: a norm, a licence, a model
_NORM = re.compile(r"(?:UTF|SHA|ISO|IEC|DIN|BSD|[AL]?GPL|MPL|CVE|GPT|PEP|HTTP|TLS|AES|WCAG)-\d")
# the label or the heading of a list of what binds, by its words
_BINDS = re.compile(
    r"(?:(?:all|the|hard|additional|further|other|global|common|general|relevant|architectur\w+"
    r"|binding|its|our)\s)*(?:constraints?|invariants?|adrs?|decisions)(?:\s(?:ids?|and|by|only"
    r"|adrs?|invariants?|constraints?|decisions|to (?:keep|hold|respect|follow)"
    r"|that (?:must )?(?:bind|apply|hold)|(?:for|of|in) (?:all|every|each|the|this)(?: \w+)?))*"
)
_LIST = re.compile(
    r"(?:^|(?<=[.;]\s))\s*[*_]{0,2}([A-Za-z][\w'’ -]{2,60}?)\s*(?:\([^)]*\)\s*)?"
    r"[*_]{0,2}\s*:[*_]{0,2}(?=\s|$)")  # fmt: skip
_ALSO = re.compile(r"^(?:and|also|plus)\s+|\s+(?:too|as well)\.?$", re.I)
MAX_RANGE = 200


def is_test(name: str) -> bool:
    """An exact test name: a pytest id, a test file, `file::title`, a bare test name or
    a quoted title."""
    if len(name) > 2 and name[0] == name[-1] and name[0] in "\"'" and name[0] not in name[1:-1]:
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


def by_file(name: str) -> bool:
    return "::" in name or "/" in name or "." in name


def in_command(text: str) -> list[str]:
    """The tests a command line runs: `cd api && DB=x pytest -q tests/test_a.py::test_one`."""
    try:
        argv = shlex.split(text)
    except ValueError:
        return []
    found, runs = [], False
    for word in argv:
        name = word.rsplit("/", 1)[-1]
        if word in ("&&", "||", ";", "|") or name in READERS:
            runs = False
        elif runs:  # -Dtest=LedgerTest, FullyQualifiedName~LedgerTests
            found += [w for w in (word, re.split("[=~]", word)[-1]) if is_test(w)][:1]
        else:
            runs = name in RUNNERS
    return found


def _named_part(text: str) -> str:
    """What stands before the dash that explains it."""
    return _DASH.split(re.sub(r"[ \t]+", " ", text))[0]


class Held:
    """A text with the names in it taken out, so that it can be divided: code spans, and
    without quotes exact test names (and in a list of tests the titles in quotation marks)."""

    def __init__(self, text: str, titles: bool = False, tests: bool = True) -> None:
        self.names: list[str] = []
        self.marked: list[bool] = []
        text = CODE.sub(lambda m: self._take(m[2].strip(), True), text)
        if titles and not self.names:
            text = _QUOTED.sub(lambda m: self._take(m[0], False), text)
        self.text = _WRITTEN.sub(self._bare, text) if tests else text

    def _take(self, name: str, marked: bool) -> str:
        self.names.append(name)
        self.marked.append(marked)
        return f"\ue000{len(self.names) - 1}\ue001"

    def _bare(self, m: re.Match) -> str:
        word = m[0].lstrip("*\"'").rstrip("*\"'.:")
        parts = [word] if is_test(word) else _JOINT.split(word)
        names = [p for p in parts[::2] if p]
        called = m.string[m.end() : m.end() + 1] == "(" and not by_file(word)  # test_client()
        if called or not names or not all(map(is_test, names)):
            return m[0]
        held = "".join(self._take(p, False) if p in names else p for p in parts)
        return m[0].replace(word, held, 1)

    def of(self, text: str) -> list[int]:
        return [int(i) for i in _HELD.findall(text)]

    def written(self, text: str) -> str:
        """`text` as it was written."""
        return _HELD.sub(lambda m: f"`{self.names[int(m[1])]}`" if self.marked[int(m[1])]
                         else self.names[int(m[1])], text)  # fmt: skip

    def shown(self, text: str) -> str:
        return short(self.written(text))

    def left_out(self) -> dict[int, str]:
        """The tests a text names because they go, or do not count -> the words for it."""
        return {i: self.shown(m[0]) for m in _GOES.finditer(self.text) for i in self.of(m[0])
                if is_test(self.names[i])}  # fmt: skip

    def ranges(self, line: int, pack: Pack) -> None:
        """`test_a` to `test_c`: nobody can tell what is between them."""
        for m in _FROM_TO.finditer(self.text):
            ends = [self.names[i] for i in self.of(m[0])]
            if all(map(is_test, ends)) and not (m[2] and any(map(by_file, ends))):
                pack.problem(line, f"write every test of this range out: {self.shown(m[0])}")


def _vague(text: str, line: int, pack: Pack) -> None:
    """What is not in quotes, speaks of a test and does not say which."""
    for word in text.split():
        word = word.strip("()*\"'.,;:")
        if ("::" in word and _TESTISH.search(word)) or _names_a_test(word):
            pack.problem(line, f"not an exact test name: {short(word)}")


def tests_of(text: str, line: int, pack: Pack) -> list[Named]:
    """The test names of one entry under `Tests:`."""
    if words(_named_part(text)) in _NONE:
        return []
    marked = bool(CODE.search(text))
    whole = "" if marked else re.sub(r"[ \t]+", " ", plain(text)).rstrip(".;,")
    if whole and all(map(is_test, titled := _NEXT_FILE.split(whole))):
        return [Named(name, line) for name in titled]
    held = Held(text if marked else whole, titles=True)
    parts = _DASH.split(held.text)  # what follows a dash explains, unless it begins with a name
    listed = [p for i, p in enumerate(parts) if held.of(p) and (
        i == 0 or (_HELD.match(p.strip(" *(")) and is_test(held.names[held.of(p)[0]])))
    ] or parts[:1]  # fmt: skip
    told, goes = len(pack.problems), held.left_out()
    for said in dict.fromkeys(goes.values()):
        pack.problem(line, f"“{said}”: name the tests that have to pass, not those that are left "
                           "out or removed")  # fmt: skip
    held.ranges(line, pack)
    _vague(held.text, line, pack)
    found: list[str] = []
    inside = {i for part in listed for i in held.of(part)}
    for m in _HELD.finditer(held.text):
        i, before = int(m[1]), held.text[max(m.start() - 40, 0) : m.start()]
        name = held.names[i]
        if i in goes:
            continue
        if held.marked[i] and not is_test(name):
            if _names_a_test(name):
                pack.problem(line, f"`{name}` is not an exact test name")
            elif _LEFT_OUT.search(name):
                pack.problem(line, f"`{name}` leaves tests out: name those that have to pass")
            found += in_command(name)
        elif held.marked[i] or (i in inside and (_snake(name) or _MEANT.search(before))):
            found.append(name)
    explained = False
    for piece in (p.strip().rstrip(".") for part in listed for p in _COMMAS.split(part)):
        names = held.of(piece)
        if marked:  # in a list of names each is one; a span in a sentence explains
            if found and _HELD.fullmatch(piece) and not (
                    is_test(name := held.names[names[0]]) or _names_a_test(name)
                    or in_command(name)):  # fmt: skip
                pack.problem(line, f"not an exact test name: `{name}`")
        elif names:
            explained = explained or bool(words(_HELD.sub(" ", piece)))
        elif piece and not explained:  # tests/test_a.py::test_one passes, and what it proves
            pack.problem(line, f"not an exact test name: {short(piece)}")
    if marked and not found and len(pack.problems) == told:
        pack.problem(line, f"names no exact test: {short(text)}")
    return [Named(name, line) for name in found]


def _snake(name: str) -> bool:
    """A name that is surely no other word: `TestClient` may be one."""
    return "_" in name or by_file(name) or name[0] in "\"'"


def in_prose(text: str, line: int, pack: Pack) -> list[Named]:
    """The exact tests a sentence of the acceptance names: in backticks, with its file, or
    a bare name where one stands (`test_two passes`)."""
    held = Held(text)
    goes, found = held.left_out(), []
    held.ranges(line, pack)
    _vague(held.text, line, pack)
    dash = _DASH.search(held.text)
    for m in _HELD.finditer(held.text):
        i, start = int(m[1]), m.start()
        name, before = held.names[i], held.text[max(start - 40, 0) : start]
        after, at = held.text[m.end() : m.end() + 80], line + held.text.count("\n", 0, start)
        if i in goes:
            pack.note(at, f"{name} is not looked for: “{goes[i]}”")
        elif held.marked[i]:
            if name[:1] in "\"'":
                continue  # outside a list of tests a quoted word is a value
            if is_test(name):
                found.append(Named(name, at))
            elif _names_a_test(name):
                pack.problem(at, f"`{name}` is not an exact test name")
            else:
                found += [Named(test, at) for test in in_command(name)]
        elif by_file(name) or _PASSES.search(after) or (
                _MEANT.search(before) if _snake(name) else not words(before + after)):  # fmt: skip
            found.append(Named(name, at))
        elif _snake(name) and not (dash and dash.start() < start):
            pack.problem(at, f"is {name} a test that has to pass? Name it behind `Tests:` or in "
                             "backticks (a function: with its brackets)")  # fmt: skip
    return found


def is_gate(name: str) -> bool:
    """A word in backticks that may be a gate: no path, no command, no test, no branch."""
    return bool(re.fullmatch(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*", name)) and name not in _BRANCHES


def passes(rest: str) -> bool | None:
    """What stands behind “the gate `x`”: True where it has to pass, False where it has not,
    or not yet, None where nothing is said of that."""
    rest = _NEXT.split(rest[:400], maxsplit=1)[0]
    return False if _LATER.search(rest) else True if _HAS_TO.match(rest) else None


def gates_of(text: str, line: int, pack: Pack, item: bool = False) -> list[Named]:
    """The gate names of one entry under `CI gates:`. In a list (`item`) an entry is one
    gate, or several with commas between, and what follows a dash explains."""
    if words(_named_part(text)) in _NONE:
        return []
    if words(_named_part(text)) in _ALL:
        if not pack.gates:
            pack.problem(line, f"“{short(text)}”: the header lists no gates")
        return [Named(g.name, line) for g in pack.gates]
    held = Held(text, tests=False)
    known = {g.name.lower() for g in pack.gates}
    remarks = [m[0][1:-1] for m in BRACKETS.finditer(held.text)]
    text = re.sub(r"[ \t]+", " ", plain(BRACKETS.sub("", held.text)))
    if item:
        text = _DASH.split(text)[0]
    found: list[Named] = []
    for piece in _COMMAS.split(text):
        name = re.split(r":(?=\s|$)", _DASH.split(piece)[0])[0].strip().rstrip(".")
        if not name or (found and words(name) in ("all green", "too", "as well")):
            continue
        if _NOT.search(name):
            pack.problem(line, f"“{held.shown(name)}”: name the gates, not those that are left out")
            continue
        for one in filter(None, _JOINS.split(name)) if held.of(name) else [name]:
            first = re.match(rf"(?:the\s+)?{HELD}(?:[^\w=]*{HELD})*", one)
            rest = one[first.end() :] if first else ""
            if inside := held.of(first[0] if first else one):
                found += [Named(held.names[i], line) for i in inside]
                for name in map(held.names.__getitem__, held.of(rest)):
                    if is_gate(name) and not _EXPLAINS.match(rest):
                        pack.problem(line, f"is `{name}` a gate in “{held.shown(one)}”? Divide the "
                                           "gates with commas")  # fmt: skip
            elif re.fullmatch(r"[A-Za-z0-9][\w./:+-]*", one) or one.lower() in known \
                    or one.split(" ")[0] in RUNNERS:  # fmt: skip
                found.append(Named(one, line))
            else:
                pack.problem(line, f"not a gate's name: {held.shown(one)} (one of several words "
                                   "stands in backticks)")  # fmt: skip
    taken = {g.name.lower() for g in found}
    for remark in remarks:
        named = [held.names[i] for i in held.of(remark)] + re.findall(r"[\w-]+", remark)
        also = re.match(r"\s*(?:(?:and|or|also|plus|with|as well as)\s+)+", remark)
        alone = words(held.shown(remark[also.end() if also else 0 :]))
        for name in (n for n in named if n.lower() not in taken):
            # (and contract), but (with ruff)
            meant = also and "with" not in also[0] and words(name) == alone
            if not (name.lower() in known or meant):
                continue
            say = pack.problem if also or words(name) == alone else pack.note
            say(line, f"{name} is not read as a gate: it stands in brackets")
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
            self.tests += in_prose(text, line, self.pack)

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
    found = blocks(lines, starts=reads_label)
    for i, block in enumerate(found):
        text, line = block.text, block.line()
        after = found[i + 1] if i + 1 < len(found) else None
        if block.kind != "row":
            read.column = read.column if block.kind == "ruler" else {}
        if block.kind == "ruler":
            continue
        labels = _labels(text)
        bare = CODE.sub("", text) if block.kind != "code" else ""
        if "`" in bare and (labels or _TESTISH.search(text)):
            pack.problem(line, f"a backtick is missing: {short(text)}")
        if bare.count("*") % 2 and (m := _GLOB.search(bare)):
            pack.problem(line, f"not an exact test name: {m[0]}")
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
        if labels:
            read.take("", text[: labels[0].start()], line)
            for n, m in enumerate(labels):
                kind = _kind(m["what"])
                if kind == "tests" and m["remark"]:  # Tests (in `tests/test_a.py`): …
                    read.take("", m["remark"], line)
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
                ended = f"“{text}”" if label.kind == "gates" else ""
                label = None
        elif label:
            ended = "" if block.kind == "text" or label.kind != "gates" else "the line of gates"
            label = None
        name = _ALSO.sub("", text)
        if ended and block.kind == "item" and _lone_name(name) and not is_test(name.strip("` ")):
            pack.problem(line, f"is {short(name)} a gate? It stands after {short(ended)}, "
                               "which ends the list of gates")  # fmt: skip
        read.take("", text, line)
    return _once(read.tests), _once(read.gates)


@lru_cache(64)  # each line is asked for in several places
def _labels(text: str) -> tuple[re.Match, ...]:
    """The labels in a text. Without a colon a word is one in bold, before a dash or, of
    gates, before names in backticks that have to pass: “CI — green on every push”, “test
    `x`” and “the gate `x` comes later” are none."""
    found = []
    for m in _LABEL.finditer(text):
        gates, dash = "gate" in m["what"].lower(), re.search(r"\s[—–-]\s+$", m[0])
        if gates and not dash and ":" not in m[0]:
            gates = bool(passes(_SPANS.sub("", text[m.end() : m.end() + 400], count=1)))
        if ":" in m[0] or re.search(r"(?:\*\*|__)\s+(?:[—–-]\s+)?$", m[0]) or (
                gates or (dash and _kind(m["what"]) == "tests")):  # fmt: skip
            found.append(m)
    return tuple(found)


def reads_label(line: str) -> bool:
    """`Tests: …` or `CI gates: …`, whatever part of a prompt it stands in."""
    found = _labels(line)
    return bool(found and not found[0].start()) or bool(_BOLD_LABEL.match(line.strip()))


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
    text = LINK.sub(r"\1", text)
    for m in _RANGE.finditer(text):
        low, high = int(m[2]), int(m[3] or m[4] or m[5])
        if ID.fullmatch(m[0]):  # ADR-2024-004
            continue
        if _unclear(m):
            say(f"{' '.join(m[0].split())}: a range? Write every ID of it out")
        elif not low < high < low + MAX_RANGE:
            say(f"{' '.join(m[0].split())}: "
                + ("runs backwards" if high <= low else f"more than {MAX_RANGE} IDs"))  # fmt: skip
        else:
            found += [f"{m[1]}{n:0{len(m[2])}d}" for n in range(low, high + 1)]
    for m in _MORE.finditer(text):
        found += [f"{m[1]}{n}" for n in (m[2], *re.findall(r"\d+", m[3]))]
    for m in _ENDS.finditer(_RANGE.sub(lambda m: m[0] if _unclear(m) else " ", text)):
        say(f"write every ID of this range out: {short(m[0])}")
    found += ID.findall(text)
    return [name for name in dict.fromkeys(found) if not _NORM.match(name)]


def listed(lines: Iterable[tuple[int, str]], pack: Pack) -> list[Named]:
    """The IDs of every list that calls itself one of constraints or invariants, by its
    heading or its label, whatever form the pack has and wherever the list stands."""
    found: list[Named] = []
    by_heading, label = False, None
    for block in blocks(lines, lambda line: (m := _LIST.match(line)) and binds(m[1])):
        text, line = block.text.lstrip("> "), block.line()
        if block.kind in ("heading", "code", "ruler"):
            by_heading = binds(text) if block.kind == "heading" else by_heading
            label = None if block.kind == "heading" else label
            continue
        labels = [m for m in _LIST.finditer(text) if binds(m[1])]
        if labels:  # up to the end of the sentence
            text = re.split(rf"\.\s+(?!{ID.pattern})", text[labels[0].end() :])[0]
            label = _Open("", block.indent, block.kind == "item", not text.strip())
        elif not by_heading and not (label and label.covers(block)):
            label = None
            continue
        found += _list_of(text, line, pack)
    return _once(found)


def _list_of(text: str, line: int, pack: Pack) -> list[Named]:
    if _BUT.search(LINK.sub(r"\1", text)):
        pack.problem(line, f"name the IDs that bind, not those that do not: {short(text)}")
    return [Named(name, line) for name in ids_in(text, lambda why: pack.problem(line, why))]


def binds(title: str) -> bool:
    return bool(_BINDS.fullmatch(words(title)))


def constraints(lines: Iterable[tuple[int, str]], pack: Pack) -> list[Named]:
    """The IDs of a constraints section. What names none is a problem: a rule in the
    pack's own words is in no registry, so nobody can keep it."""
    found: list[Named] = []
    read = blocks(lines)
    for block, after in zip(read, [*read[1:], None], strict=False):
        head = block.kind == "row" and after and after.kind == "ruler"
        if head or block.kind in ("heading", "ruler") or words(block.text) in _NONE \
                or not re.search(r"\w", block.text):  # fmt: skip
            continue
        text, line, told = plain(LINK.sub(r"\1", block.text)), block.line(), len(pack.problems)
        ids = _list_of(text, line, pack)
        clear = len(pack.problems) == told
        if not ids:
            if clear and not text.endswith(":"):
                pack.problem(line, f"a constraint is named by its ID only: {short(text)}")
            continue
        found += ids
        rest = ID.sub(" ", _RANGE.sub(" ", _MORE.sub(" ", text)))
        lead = re.split(r"\w*[A-Za-z]{2,}", re.sub(r"\b(?:and|or)\b", ",", _named_part(rest)))[0]
        if clear and (re.search(r"\d{3}|\d(?=\s*(?:[^\w\s]|$))", lead)
                      or re.search(rf"\b{_PREFIX}\d", rest)):  # fmt: skip
            pack.problem(line, f"write every ID out, a part of this is not read: {short(text)}")
        if re.search(r"[A-Za-z]{2,}", re.sub(r"\band\b", " ", rest)):
            pack.note(line, f"the words beside {ids[0].name} are not read: its text comes from the "
                            "repository's own registry")  # fmt: skip
    return _once(found)


def _once(names: list[Named]) -> list[Named]:
    return list({n.name: n for n in reversed(names)}.values())[::-1]


def short(text: str) -> str:
    text = " ".join(text.split())
    return text if len(text) <= 80 else text[:77] + "…"
