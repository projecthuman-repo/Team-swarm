"""Which tests a name from a prompt means (the forms: conventions/packs.md, "Exact names").

Copied beside the reporters that run inside the repository's own Python, so it stands
alone: the standard library only, and Python 3.8's.
"""

from __future__ import annotations

import re

SEP = "\x1f"  # between a test's suites, whatever sign its runner or the prompt puts there
_SIGNS = re.compile(r"::| > | › ")
_FILE = re.compile(
    r"^([\w@./ -]*[\w-]\.(?:py|tsx?|jsx?|mjs|cjs|mts|cts|go|rs|java|kt|rb|php|cs|swift|scala|"
    r"exs?|dart|sql|sh|bats))(?:(?:::| > | › )(\S.*))?$", re.S)  # fmt: skip
_WORDS = re.compile(r"^\w+(?:(?:::|\.)\w+)+(?=\[|$)")  # TestA.test_b, tests.test_a.TestA
_GO = re.compile(r"^(?:Test|Example|Fuzz)\w*/")
_PARAMS = re.compile(r"^(\w+)\[.*\]$", re.S)


def split(name: str) -> tuple[str, str]:
    """(the file, what is named in it); "" for the file of a bare name or a title."""
    m = None if title(name) else _FILE.match(name)
    if not m:
        return "", name
    return m[1][2:] if m[1].startswith("./") else m[1], m[2] or ""


def title(name: str) -> str:
    """The text of a quoted title, or ""."""
    quoted = len(name) > 2 and name[0] == name[-1] and name[0] in "\"'"
    return name[1:-1] if quoted else ""


def _parts(names: list) -> list:
    return [part for name in names for part in _SIGNS.sub(SEP, name).split(SEP)]


def begins(path: list, rest: str) -> bool:
    """Whether `path` is a suite around what `rest` names: go reports TestA beside TestA/b."""
    if title(rest):
        return title(rest).startswith(" ".join(path) + " ")
    text = rest.replace(" ", "_").replace("/", SEP) if _GO.match(rest) else rest
    wanted, there = _parts([text]), _parts(path)
    return len(there) < len(wanted) and wanted[: len(there)] == there


def means(rest: str, path: list, file: str = "", whole: bool = False) -> bool:
    """Whether `rest` — what split() left — means the test `path`: its suites, then its
    own name, as the runner reports them. A suite's name means every test in it, a name
    without parameters every one of its cases, no name at all every test of the file.
    `file` is as the repository names it: a dotted name may begin at any directory above
    it, for `python -m unittest` begins at the one it works in.
    `whole`: the name begins with the outermost suite, as a pytest id does."""
    if not rest:
        return True
    if not path:
        return False
    text = title(rest) or rest
    if text == " ".join(path):  # vitest's and jest's full name
        return True
    module: list = []
    if not title(rest):
        if _GO.match(rest):  # go: TestA/a case, reported as TestA/a_case
            text = text.replace(" ", "_").replace("/", SEP)
        dotted = _WORDS.match(rest)
        if dotted:
            text = _SIGNS.sub(SEP, dotted[0]).replace(".", SEP) + rest[dotted.end() :]
            module = file[:-3].split("/") if file.endswith(".py") and not whole else []
    wanted = _parts([text])
    cases = _PARAMS.match(path[-1])
    for names in [path, [*path[:-1], cases[1]]] if cases else [path]:
        full = module + _parts(names)
        for start in range(1 if whole else len(full) - len(wanted) + 1):
            end = start + len(wanted)
            if full[start:end] == wanted and end >= len(module):
                return True
    return False
