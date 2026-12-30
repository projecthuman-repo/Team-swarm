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
from agent.pull_requests import base_branch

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
# of a test or a gate only what is said of its own name counts, "`a` and `b` are deleted", "no
# `c` is left": "`full` is green and nothing is skipped" asks for a green one
_SPAN = "`[^`]+`"
_NAME_GONE = re.compile(
    rf"\bno (?:\w+ )?{_SPAN}(?: or {_SPAN})*"
    r"(?:(?: is| are)? (?:left|there|exists?|any ?more)\b|\W*$)"
    rf"|{_SPAN}(?:(?:,? and |, )(?:the )?(?:\w+ )?{_SPAN})*"
    r"(?: (?:tests?|files?|gates?|checks?|is|are|was|were|has|have|been|do|does|now|both|all))*"
    r" (?:gone|(?:delet|remov|dropp|retir|renam|mov|replac)ed|(?:not|no longer) (?:there|exists?))"
    r"\b", re.I)  # fmt: skip
# "all CI gates", "every named test": what the item says of all of them is looked at
_ALL_GATES = re.compile(
    r"\b(?:all|every)\s+(?:(?:of|the|its|named|ci|pack[’']s)\s+)*gates?\b", re.I
)
_ALL_TESTS = re.compile(r"\b(?:all|every)\s+(?:(?:of|the|its)\s+)*named\s+tests?\b", re.I)
# What an item may say and be met, when a test or gate it names is GREEN, a file is THERE and
# BASE is the branch it was looked at on: "The gate <green> and <green> are green on <base>,
# and <there> exists". Any other word is for a person
GREEN, THERE, BASE = "\ue000", "\ue001", "\ue002"
_ON = f"(?: (?:in|on) (?:the )?(?:tip of (?:the )?)?(?:(?:branch )?{BASE}|{BASE} branch))"


def _says(name: str, nouns: str, what: str) -> str:
    listed = f"{name}(?:(?:,? and |, ){name})*"
    one = f"(?:the )?(?:(?:named )?(?:{nouns}) )?{name}(?: \\({listed}\\))?(?: (?:{nouns}))?"
    is_ = f"(?:(?:is|are) )?(?:(?:now|still|both|all) )?(?:{what})"
    return (f"(?:both )?{one}(?:(?:,? and |, ){one})* "
            f"(?:{is_}(?: and {is_})*{_ON}?|(?:is|are){_ON})")  # fmt: skip


_LOOKED_AT = "|".join((
    _says(GREEN, "tests?|(?:ci )?gates?|checks?", "there|green|exists?|pass(?:es|ed)?|passing"),
    _says(THERE, "files?", "there|here|present|exists?")))  # fmt: skip
_MET = re.compile(
    f"(?:{_LOOKED_AT})(?:(?:,? and |[,;] )(?:{_LOOKED_AT}))*"
    f"|[{GREEN}{THERE}](?:(?:,? and |, )[{GREEN}{THERE}])*", re.I)  # fmt: skip


def _known_gates(pack: Pack) -> dict[str, str]:
    return {g.name.lower(): g.name
            for g in (*pack.all_gates(), *(g for p in pack.prompts for g in p.gates))}  # fmt: skip


def _kind(span: str, gates: dict[str, str]) -> str:
    """What a code span of an item is a name of; "": of nothing that is looked at."""
    if span.lower() in gates:
        return "gate"
    if is_test(span):
        return "test"
    return "file" if _IN_DIRECTORY.match(span) or _AT_THE_TOP.match(span) else ""


def names_of(text: str, pack: Pack) -> tuple[list[str], list[str], list[str]]:
    """(tests, gates, files) an item names."""
    gates = _known_gates(pack)
    spans = [m[2].strip() for m in CODE.finditer(text)]
    tests, named, files = ([s for s in spans if _kind(s, gates) == kind]
                           for kind in ("test", "gate", "file"))  # fmt: skip
    named = [gates[s.lower()] for s in named]
    if _ALL_GATES.search(text):
        named += [g.name for g in pack.all_gates()]
    if _ALL_TESTS.search(text):
        tests += [t.name for p in pack.prompts for t in p.tests]
    return tuple(list(dict.fromkeys(x)) for x in (tests, named, files))  # type: ignore[return-value]


def _gone(text: str) -> set[str]:
    """The names, in lower case, of which an item says that they are gone."""
    text = " ".join(text.replace("**", "").lower().split())
    return {m[2].strip() for said in _NAME_GONE.finditer(text) for m in CODE.finditer(said[0])}


def beyond(text: str, pack: Pack) -> tuple[bool, list[str]]:
    """(whether an item says more than is looked at, what it has in backticks and is not
    looked at)."""
    gates, base, unknown = _known_gates(pack), base_branch(), []

    def mark(m) -> str:
        span = m[2].strip()
        if span == base:
            return BASE
        if kind := _kind(span, gates):
            return THERE if kind == "file" else GREEN
        unknown.append(span)
        return m[0]

    text = CODE.sub(mark, text)
    text = _ALL_GATES.sub(GREEN, text) if pack.all_gates() else text
    text = _ALL_TESTS.sub(GREEN, text) if any(p.tests for p in pack.prompts) else text
    text = re.sub(rf"(?<![\w/.-]){re.escape(base)}(?![\w/-])", BASE, text)
    said = " ".join(text.replace("**", "").split()).rstrip(".; ")
    return not _MET.fullmatch(said), unknown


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
        said, bad, unknown, gone = [], False, False, _gone(item.name)
        for kind, names in (("test", own_tests), ("gate", own_gates)):
            for name in names:
                ok, why = results.get((kind, name), (False, ""))
                if down or (kind, name) not in results:
                    unknown = True
                    said.append(f"{name}: not looked at ({down or 'no result'})")
                else:
                    bad = bad or not (ok or name.lower() in gone)
                    said.append(f"{name}: {why or ('green' if ok else 'red')}")
        for path in files:
            there = forge.there(path)
            bad = bad or not (there or _GONE.search(CODE.sub(" ", item.name)))
            said.append(f"{path}: {'is there' if there else 'is not there'}")
        more, unknown_spans = beyond(item.name, pack)
        said += [f"{span}: not looked at" for span in unknown_spans if said]
        state = UNMET if bad else UNKNOWN if unknown else PERSON if more or not said else MET
        if state == PERSON and said:
            said.append("the rest is for a person")
        why = "; ".join(said) or "names no test, gate or file: for a person"
        out.append({"text": plain(item.name), "line": item.line, "state": state, "said": why})
    return out
