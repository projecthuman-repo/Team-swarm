"""The completion checklist of a pack, item by item (lane B, row B2).

An item is looked at where it names tests, gates or files. The tests and gates run on the
tip of `integration`, by the local check (agent.acceptance.ask); files are looked up there.

    met      everything the item says was looked at, and is so
    unmet    a test or gate it names is red, or a file is missing
    unknown  a test or gate it names could not be looked at: no gate passes on that
    person   the rest: what it says beyond the names, or that something is gone
"""

from __future__ import annotations

import re

from agent import acceptance

from .acceptance import is_test
from .markdown import CODE, plain
from .model import Pack

MET, UNMET, UNKNOWN, PERSON = "met", "unmet", "unknown", "person"
# a path: with a directory, or a name that only a file has. `Ledger.post`, `v1.2.0`,
# `example.com` and `feature/x` are none
_IN_DIRECTORY = re.compile(r"^\.?(?:[\w@.\[\]-]+/)+(?:[\w@.\[\]-]*\.[A-Za-z][A-Za-z0-9]{0,8})?$")
_AT_THE_TOP = re.compile(
    r"^\.?[\w@-][\w@.-]*\.(?:md|markdown|rst|txt|adoc|toml|ya?ml|json5?|lock|cfg|ini|conf|env"
    r"|py|pyi|ipynb|[cm]?[jt]sx?|vue|svelte|html?|s?css|sql|sh|go|rs|java|kts?|gradle|rb|php|cs"
    r"|swift|proto|graphql|tf|xml|csv|tsv|svg|png|pdf|mk|mod|sum)$"
    r"|^(?:Makefile|Dockerfile|Containerfile|LICENSE|NOTICE|CODEOWNERS|Procfile)$")  # fmt: skip
_GONE = re.compile(
    r"\b(?:no|not|never|without|none|nothing|gone|absent|missing|un\w+ed"
    r"|(?:delet|remov|dropp|retir|renam|mov|replac)ed)\b|n[’']t\b", re.I)  # fmt: skip
# "all CI gates", "every named test": what the item says of all of them is looked at
_ALL_GATES = re.compile(
    r"\b(?:all|every)\s+(?:(?:of|the|its|named|ci|pack[’']s)\s+)*gates?\b", re.I
)
_ALL_TESTS = re.compile(r"\b(?:all|every)\s+(?:(?:of|the|its)\s+)*named\s+tests?\b", re.I)
# the words of an item that says of its names no more than what is looked at: that they are
# there, and of tests and gates that they are green. "All tests", "the suite", "on main",
# "every commit" and any number say more
# fmt: off
_THERE = re.compile(
    r"(?:a|an|and|are|as|at|be|both|branch|exists?|files?|has|have|here|in|integration|is|it|now"
    r"|of|on|present|still|that|the|there|these|they|this|tip|well|with|written)", re.I)
_GREEN = re.compile(
    r"(?:checks?|ci|collected|gates?|green|named|pass|passed|passes|passing|run|runs|tests?)", re.I)
# fmt: on


def names_of(text: str, pack: Pack) -> tuple[list[str], list[str], list[str]]:
    """(tests, gates, files) an item names."""
    gates = {g.name.lower(): g.name for g in pack.all_gates()}
    gates |= {g.name.lower(): g.name for p in pack.prompts for g in p.gates}
    tests: list[str] = []
    named: list[str] = []
    files: list[str] = []
    for span in (m[2].strip() for m in CODE.finditer(text)):
        if span.lower() in gates:
            named.append(gates[span.lower()])
        elif is_test(span):
            tests.append(span)
        elif _IN_DIRECTORY.match(span) or _AT_THE_TOP.match(span):
            files.append(span)
    if _ALL_GATES.search(text):
        named += [g.name for g in pack.all_gates()]
    if _ALL_TESTS.search(text):
        tests += [t.name for p in pack.prompts for t in p.tests]
    return tuple(list(dict.fromkeys(x)) for x in (tests, named, files))  # type: ignore[return-value]


def says_more(text: str, tests: list[str], gates: list[str]) -> bool:
    """Whether an item says more than that its names are there and green."""
    left = _ALL_TESTS.sub(" ", _ALL_GATES.sub(" ", CODE.sub(" ", text)))
    for word in re.findall(r"\w+", left):
        if _GREEN.fullmatch(word):
            if not (tests or gates) or (word.lower() in ("test", "tests") and not tests):
                return True
        elif not _THERE.fullmatch(word):
            return True
    return False


def evaluate(pack: Pack, since: str | None, forge, ask=None) -> list[dict]:
    """[{"text", "line", "state": met|unmet|unknown|person, "said"}] for every item."""
    items = [(item, *names_of(item.name, pack)) for item in pack.checklist]
    tests = list(dict.fromkeys(t for _, ts, _, _ in items for t in ts))
    gates = list(dict.fromkeys(g for _, _, gs, _ in items for g in gs))
    results: dict[tuple[str, str], tuple[bool, str]] = {}
    down = ""
    if tests or gates:
        try:
            answer = (ask or acceptance.ask)({"tests": tests, "gates": gates,
                                              "allow_missing_gates": pack.allow_missing_gates},
                                             since)  # fmt: skip
        except acceptance.Unavailable as err:
            down = str(err)
        else:
            results = {(r["kind"], r["name"]): (bool(r["ok"]), str(r.get("said") or ""))
                       for r in answer.get("acceptance") or []}  # fmt: skip
            if not answer.get("green") and not results:
                down = f"the checks of `integration` are red in {answer.get('stage') or 'setup'}"
                results = {(kind, name): (False, down) for kind, names in
                           (("test", tests), ("gate", gates)) for name in names}  # fmt: skip
                down = ""
    out = []
    for item, own_tests, own_gates, files in items:
        said, bad, unknown, gone = [], False, False, bool(_GONE.search(CODE.sub(" ", item.name)))
        for kind, names in (("test", own_tests), ("gate", own_gates)):
            for name in names:
                ok, why = results.get((kind, name), (False, ""))
                if down or (kind, name) not in results:
                    unknown = True
                    said.append(f"{name}: not looked at ({down or 'no result'})")
                else:
                    bad = bad or not ok
                    said.append(f"{name}: {why or ('green' if ok else 'red')}")
        for path in files:
            there = forge.there(path)
            bad = bad or not (there or gone)
            said.append(f"{path}: {'is there' if there else 'is not there'}")
        more = gone or says_more(item.name, own_tests, own_gates)
        state = UNMET if bad else UNKNOWN if unknown else PERSON if more or not said else MET
        if state == PERSON and said:
            said.append("the rest is for a person")
        why = "; ".join(said) or "names no test, gate or file: for a person"
        out.append({"text": plain(item.name), "line": item.line, "state": state, "said": why})
    return out
