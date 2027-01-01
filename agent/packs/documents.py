"""The documents a pack names: which it leans on, and which its prompts write (lane B, row B10).

`Read docs/MASTER.md` leans on it, `Write the runbook into docs/runbook.md` does not. What
decides is how the sentence uses the name, the line that opens the list it is in, and the
name of the part of the prompt. In doubt a pack leans on what it names.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from functools import lru_cache
from urllib.parse import unquote

from . import blocks, usage
from .markdown import CODE, LINK, heading, plain, words
from .model import Named, Pack
from .registry import Repository

_OFFICE = r"docx?|odt|rtf|pptx?|xlsx?"  # as often what the software reads and answers with
_SUFFIX = rf"(?:md|mdx|markdown|rst|adoc|asciidoc|pdf|txt|{_OFFICE})"
_DOCUMENT = re.compile(
    rf"(?<![\w/.@+-])(?:\.{{0,2}}/)?(?:[\w@.+-]{{1,120}}/){{0,12}}[\w@.+-]{{0,120}}"
    rf"(?<=\w)\.{_SUFFIX}\b(?![\w/(]|\.\w)",
    re.I,
)
_QUOTED = re.compile(
    rf"[“\"'‘*_]{{1,2}}([\w@+(][\w@.+() -]{{0,80}}\.{_SUFFIX})[”\"'’*_]{{1,2}}", re.I
)
_ADDRESS = re.compile(r"\b(?:https?|file|s3|gs|git|ssh)://\S+")
# "Lumen Master Plan v3", "the Working Contract": by its name, behind a word that leans on it
_KIND = (
    r"(?:Plan|Spec|Specs|Specification|Bible|Book|Handbook|Charter|Contracts?|Architecture|"
    r"Blueprint|Roadmap|PRD|Document|Manual|Playbook|Standards?|Whitepaper|Constitution|"
    r"Glossary|Style Guide|Design Doc|Threat Model|Policy|Requirements Document)"
)
# twice at most the words of a name are looked for, not every way to divide them
_NAME = rf"(?:[A-Z][\w&’'-]*\s+){{1,6}}?{_KIND}(?:\s+(?:{_KIND}))?"
# those that only a document has; a plan, a contract or a book is as often a thing in the product
_SURELY = re.compile(
    r"\b(?:Specs?|Specification|Bible|Handbook|Charter|Blueprint|Roadmap|PRD|Style Guide|"
    r"Design Doc|Threat Model|Glossary|Requirements Document|Master Document|"
    r"Playbook|Whitepaper|Constitution|Master Plan|"
    r"Working Contract)(?:\s+v?\d\S*)?$"
)
_KINDS = set(re.findall(r"[a-z]+", _KIND.replace("s?", "").lower()))
_TITLE = re.compile(
    r"\b(?i:per|see|from|of|in|read|reads|follows?|against|inherits?|governed by|according to|"
    r"defined (?:in|by)|based on|(?:sources?|specs?|plan|contract):)\s+(?i:the\s+|its\s+)?"
    rf"[“\"'*_`]{{0,3}}(?P<name>{_NAME}(?:\s+v?\d+(?:\.\d+)*)?)(?![\w-])"
    r"(?!\s+(?:style|patterns?|principles?|format|diagrams?|reviews?|approach|layers?|files?)\b)"
)
# "it rests on the Kelp Telemetry PRD v4", "Companion of: *Kelp Pricing Blueprint*", "- Kelp PRD"
_ANY_TITLE = re.compile(
    rf"(?:\b(?i:the|this|our|its)\s+[“\"'*_`]{{0,3}}|:\s*[“\"'*_`]{{0,3}}|^[\s>|"
    rf"*+-]*[“\"'*_`]{{0,3}}|\|\s*)"
    rf"(?P<name>{_NAME}(?:\s+v?\d+(?:\.\d+)*)?)(?![\w-])"
    r"(?!\s+(?:style|patterns?|principles?|format|diagrams?|reviews?|approach|layers?|files?)\b)"
)
# "you will write the Kelp PRD", "we do not need a Kelp PRD"
_NOT_YET = re.compile(r"\b(?:writ(?:e|es|ing)|draft|create|prepare|produce|need|want|no)\s+"
                      r"(?:(?:the|a|an|our|new)\s+)*[“\"'*_`]{0,3}$", re.I)  # fmt: skip
# The Lumen Working Contract binds every prompt
_BINDING = re.compile(
    rf"(?:(?:^|[.;:]\s+)[\W_]{{0,3}}(?:The|Our)|\bas\s+(?:the|our))\s+[“\"'*_`]{{0,3}}"
    rf"(?P<name>{_NAME}(?:\s+v?\d+(?:\.\d+)*)?)"
    r"[”\"'*_`]{0,3}\s+(?:binds?|governs?|applies|holds|says|defines|sets|wins|rules|prescribes|"
    r"demands|requires|is (?:the|our|binding|in force))\b"
)
# the Engineering Contract of the Kelp Master Plan: the plan is the document
_OF_ANOTHER = re.compile(r"[”\"'*_`]{0,3}\s+(?:of|in)\s+(?:the|our|its)\s+[“\"'*_`]{0,3}$")
# what a book on the shelf or a public norm is called, and a style of building
_NO_TITLE = re.compile(
    r"\b(?:(?:Problem|Swagger|Open ?API|JSON|HTML|XML|PDF|Word|Google|New|Each)\s+"
    r"(?:Document|Standard|Book)|(?:Google|Airbnb|Microsoft|Apple|Chicago|AP|Python|Go|"
    r"Ruby)(?:\s+\w+)?\s+Style Guide|(?:Privacy|Cookie|Refund|Access|Retention|Security|"
    r"Password|IAM|Network|Backup|Cancellation|Return|Shipping|Row Level Security)\s+Policy|"
    r"(?:Travel|Cook|Check|Text|Picture|Visitors?|Cash|Bank)\s+Book|(?:Address|Order|Log|Phone|Guest|Play|Note|Code|Price|"
    r"Recipe)\s+Book|"
    r"(?:Smart|Maintenance|Employment|Rental|Service|Sales)\s+Contract|"
    r"(?:Clean|Hexagonal|Onion|Layered|Driven|Lambda|Kappa|Microservices?|Trust|Serverless|"
    r"Ports and Adapters|Medallion|Modular Monolith)\s+Architecture|"
    r"(?:OpenTelemetry|Conventional Commits|JSON Schema|Open ?API|GraphQL|CommonMark|Versioning|"
    r"OAuth|HTTP|HTML|SQL|MCP|Context Protocol|W3C|ECMAScript|CloudEvents|AsyncAPI|Markdown|YAML|"
    r"TOML|JSON|OCI|CNI|CSI|SPDX|CycloneDX|WebAuthn|WebSocket|Connect|Image|Runtime|Language|"
    r"Protocol|Web Token|MQTT|AMQP|Kafka|Accessibility|Bluetooth|USB|PDF|EPUB|RSS|CSS|DOM|"
    r"Protobuf|gRPC|NATS|SLSA|in-toto|Keep a Changelog|Contributor Covenant)\s+"
    r"(?:Spec|Specs|Specification|Standards?|Charter|Document))$", re.I)  # fmt: skip

# a tree of files that is to be there at the end
_A_TREE = re.compile(r"\b(?:structure|layout|lay\s+(?:\w+\s+)?out|tree|new files?|look like|"
                     r"files? below|afterwards|when\s+(?:\w+\s+){0,2}done|at the end)\b",
                     re.I)  # fmt: skip
_THERE = re.compile(r"\b(?:existing|current|today|now|already)\b", re.I)
_MAKING_KEY = re.compile(r"^\W*(?:deliver|output|produc|creat|files?|paths?|writes?|artifacts?|"
                         r"new|touch)(?!.*(?:read|context|reference|source|input))",
                         re.I)  # fmt: skip
# **Read A.md**
_AN_ORDER = re.compile(r"^(?:Read|See|Open|Follow|Update|Write|Create|Use)\s+(?=\S+$)")
# `cat docs/PLAN.md`: what comes before the name is a command
NEAR = 200  # so many characters behind a name may say how it is used
MANY = 40  # titles in a line that are looked at
_A_COMMAND = re.compile(r"^(?:\$\s+)?[a-z][\w.-]*(?:\s+-{1,2}[\w=-]+)*\s+(?=\S+$)")


@dataclass
class Mention:
    name: str
    line: int  # from 1
    how: str  # of usage.py: MAKES, LEANS, READS or NOT_SAID


def short(name: str) -> str:
    return re.sub(r"^(?:\.{1,2}/)+", "", name.strip()).lstrip("/")


def _spelled(line: str) -> list[tuple[int, int, str]]:
    """(where it begins and ends, the document) for each a line names by its file."""
    line = _ADDRESS.sub(lambda m: " " * len(m[0]), line)
    found = {}
    for m in CODE.finditer(line):
        inner = m[2].strip()
        if command := _A_COMMAND.match(inner):  # `cat docs/PLAN.md`
            inner = "" if "/" in inner or _DOCUMENT.match(inner, command.end()) else inner
        if re.fullmatch(rf"[\w@.+()/ -]*\w\.{_SUFFIX}(?:#[\w-]+)?", inner, re.I) and (
                " " not in inner or not _DOCUMENT.search(inner.split(" ")[0])):  # fmt: skip
            found[m.start()] = (m.end(), inner.split("#")[0])
    for m in LINK.finditer(line):
        target = re.search(r"\]\(([^()\s]+)\)$", m[0])
        if target and re.search(rf"\.{_SUFFIX}(?:#|$)", target[1], re.I):
            found[m.start()] = (m.end(), target[1].split("#")[0])
    covered = [(a, b) for a, (b, _) in found.items()]
    for pattern, group in ((_QUOTED, 1), (_DOCUMENT, 0)):
        for m in pattern.finditer(line):
            if not any(a <= m.start() < b for a, b in covered):
                found[m.start()] = (m.end(), _AN_ORDER.sub("", m[group]))
                covered.append((m.start(), m.end()))
    return [(at, found[at][0], found[at][1].lstrip("@")) for at in sorted(found)
            if _real(found[at][1])]  # fmt: skip


def named_in(line: str) -> list[str]:
    return [name for _, _, name in _spelled(line)]


_NO_DOCUMENT = re.compile(r"(?:^|/)(?:requirements|robots|tests?|fixtures?|data|testdata)\b", re.I)


def _real(name: str) -> bool:
    """docs/adr/NNNN-<title>.md is a pattern, and requirements.txt no document."""
    if name.lower().endswith(".txt") and ("/" not in name or _NO_DOCUMENT.search(name)):
        return False
    return not re.search(r"[<>{}*…]|\bN{2,}|X{3,}|YYYY|\.\.\.", name)


def mentions(pack: Pack) -> list[Mention]:
    """Each place where the pack names a document by its file, and how it uses it."""
    if (kept := pack.memory.get("mentions")) is None:
        kept = pack.memory["mentions"] = list(_mentions(pack))
    return kept


def _mentions(pack: Pack) -> Iterator[Mention]:
    context, skip = usage.Context(), blocks.code_of(pack)
    for i, raw in enumerate(pack.lines):
        if i in skip:  # a tree of files, a command: only the line above can say what it is for
            lead = context.lead
            for _, _, name in _spelled(raw) if skip[i] in blocks.PASTED else ():
                how = usage.NOT_SAID
                if _A_TREE.search(lead):
                    how = usage.NOT_SAID if _THERE.search(lead) else usage.MAKES
                elif lead:
                    how = usage.how(context, "", "", name)
                yield Mention(name, i + 1, how)
            continue
        line = context.line(raw)
        spelled, pieces, at = _spelled(line), [], 0
        for begin, end, _ in spelled:
            pieces.append(line[at:begin])
            at = end
        marked, at = "§".join([*pieces, line[at:]]), 0
        for (_, _, name), piece in zip(spelled, pieces, strict=True):
            at += len(piece)
            before = marked[:at] if at < usage.FAR else marked[at - usage.FAR : at]
            at += 1
            yield Mention(name, i + 1, usage.how(context, before, marked[at : at + NEAR], name))
        context.after(marked)


def writes(pack: Pack) -> list[Named]:
    """The documents the prompts of a pack write, as far as their words say so, each with the
    line that says it; 0: the header does."""
    if (kept := pack.memory.get("writes")) is not None:
        return kept
    found = [Named(n.name, 0) for n in pack.paths]
    found += [Named(m.name, m.line) for m in mentions(pack) if m.how == usage.MAKES]
    pack.memory["writes"] = found
    return found


def written(pack: Pack) -> list[str]:
    return [n.name for n in writes(pack)]


def leaned_on(pack: Pack) -> list[Named]:
    """The documents a pack names and that none of its prompts has written by then, once, with
    their first lines."""
    if (kept := pack.memory.get("leaned on")) is not None:
        return kept
    found: list[Named] = []
    have, mine = Names(()), Names(())
    left = sorted(writes(pack), key=lambda n: n.line)
    ends = sorted(p.span.stop for p in pack.prompts)

    def add(name: str, line: int) -> None:
        # what the same prompt writes is its own; above the first one, what any of them does
        until = next((end for end in ends if line <= end), None) if (
            ends and line > min(p.span.start for p in pack.prompts)) else None  # fmt: skip
        if (name, line) in read and until is not None:
            until = line  # it is to be read, and written only after that
        while left and (until is None or left[0].line <= until):
            mine.add(left.pop(0).name)
        if not mine.has(name) and not have.has(name):
            have.add(name)
            found.append(Named(name, line))

    items = [item.line for item in pack.checklist]  # that it is there is what the list asks
    listed = set(range(min(items), max(items) + 1)) if items and not pack.places else set()
    listed |= {i for i, place in enumerate(pack.places, 1) if place == "checklist"}
    named = []
    making = False
    for i in sorted(pack.header):
        if key := re.match(r"^\s{0,2}([A-Za-z][\w -]*)\s*:", pack.raw[i]):
            making = bool(_MAKING_KEY.match(key[1]))
        named += [(name, i + 1, making) for name in named_in(pack.raw[i])]
    told = [(name, line) for name, line, makes in named if not makes]
    left += [Named(name, 0) for name, _, makes in named if makes]
    left.sort(key=lambda n: n.line)
    told += [(one.name, one.line) for one in mentions(pack)
             if one.how in (usage.LEANS, usage.READS) and one.line not in listed]  # fmt: skip
    read = {(one.name, one.line) for one in mentions(pack) if one.how == usage.READS}
    title = words(pack.title)
    code = blocks.code_of(pack)
    for i, line in enumerate(pack.raw or pack.lines, 1):
        commented = i - 1 not in pack.header and not pack.lines[i - 1].strip()
        if i in listed or commented or i - 1 in code or heading(line):
            continue
        titles = [*_TITLE.finditer(said := plain(line)), *_BINDING.finditer(said),
                  *_ANY_TITLE.finditer(said)]  # fmt: skip
        for m in titles[:MANY]:
            name = " ".join(m["name"].split())
            if any(_OF_ANOTHER.fullmatch(said, m.end("name"), o.start("name")) for o in titles[
                    :MANY] if o.start("name") > m.end("name")):  # fmt: skip
                continue
            if m.re is _ANY_TITLE and not _SURELY.search(name):
                continue
            if _NOT_YET.search(said[max(m.start("name") - 40, 0) : m.start("name")]):
                continue
            if words(name) != title and not _NO_TITLE.search(name):
                told.append((name, i))
    first = min((p.span.start for p in pack.prompts), default=0)
    within = [one for one in told if one[1] > first]
    for name, line in sorted(within, key=lambda one: one[1]):
        add(name, line)
    for name, line in sorted((one for one in told if one[1] <= first), key=lambda one: one[1]):
        add(name, line)
    pack.memory["leaned on"] = sorted(found, key=lambda n: n.line)
    return pack.memory["leaned on"]


# --- which is which -----------------------------------------------------------------------------


@lru_cache(maxsize=65536)
def _file(name: str) -> bool:
    return bool(re.search(rf"\.{_SUFFIX}$", name.strip(), re.I))


# a repository has many of these, and one is not the other
_EVERYWHERE = re.compile(r"(?:readme|index|change-?log|agents|claude|licen[cs]e|contributing)\.\w+")


def same(one: str, other: str) -> bool:
    """Whether two names are one document's: MASTER.md and ../docs/MASTER.md, or
    docs/TERN_MASTER_PLAN.md and the Tern Master Plan v3."""
    if _file(one) != _file(other):
        path, title = (one, other) if _file(one) else (other, one)
        return _titled(short(path), title)
    if not _file(one):
        return _alike(one, other)
    a, b = _path(one), _path(other)
    if a == b:
        return True
    if _EVERYWHERE.fullmatch(a.rsplit("/", 1)[-1]):
        return False
    return a.endswith(f"/{b}") or b.endswith(f"/{a}")


@lru_cache(maxsize=65536)
def _path(name: str) -> str:
    return unquote(short(name)).lower()


def _titled(path: str, title: str) -> bool:
    """Whether the file of a path is the document with this title. A `spec.md` is that of the
    directory it is in."""
    folder, _, name = path.rpartition("/")
    stem = name.rpartition(".")[0]
    if not _alike(stem, title):
        return False
    if len(_parts(stem)[0]) > 1:
        return True
    last = folder.rsplit("/", 1)[-1].lower()
    return last in ("", "docs", "doc", "documentation", "spec", "specs", "plan", "plans",
                    "planning", "design", "architecture") or bool(set(_parts(last)[0]) & set(
                        _parts(title)[0]))  # fmt: skip


class Names:
    """Names of documents, and whether one is among them, by any way to write it."""

    def __init__(self, names: Iterable[str]) -> None:
        self._files: dict[str, list[str]] = {}
        self._titles: list[str] = []
        for name in names:
            self.add(name)

    def add(self, name: str) -> None:
        if _file(name):
            there = self._files.setdefault(_path(name).rsplit("/", 1)[-1], [])
            if name not in there:
                there.append(name)
        elif name not in self._titles:
            self._titles.append(name)

    def has(self, name: str) -> bool:
        if not _file(name):
            return any(same(name, other) for other in self._titles) or any(
                same(name, one) for some in self._files.values() for one in some)  # fmt: skip
        return any(same(name, one) for one in self._files.get(
            _path(name).rsplit("/", 1)[-1], ())) or any(
            same(name, other) for other in self._titles)  # fmt: skip


@lru_cache(maxsize=65536)
def _parts(name: str) -> tuple[tuple[str, ...], str]:
    """(the words of a title, its version)"""
    said = words(name.replace("_", " ").replace("-", " ")).split()
    version = ""
    while said and re.fullmatch(r"v?\d+(?:\.\d+)*", said[-1]):
        version = said.pop().lstrip("v")
    return tuple(w for w in said if w not in ("the", "of", "and")), version


def _alike(one: str, other: str) -> bool:
    """MASTER_PLAN is the Tern Master Plan v3; `v2` and `tern` are not, nor is another
    version of it."""
    (a, first), (b, second) = _parts(one), _parts(other)
    if first and second and first != second or not a or not b:
        return False
    less, more = sorted((a, b), key=len)
    if not {w.rstrip("s") for w in less} & _KINDS_ALONE:
        return a == b and len(a) > 1
    if len(less) == 1 and len(more) > 2:  # a plan is not the master plan
        return False
    return any(more[i : i + len(less)] == less for i in range(len(more) - len(less) + 1))


_KINDS_ALONE = {k.rstrip("s") for k in _KINDS}


def holds(repository: Repository, name: str) -> bool:
    """Whether a document is in the repository, here or in another directory of it."""
    if _file(name):
        low = _path(name)
        there = repository.by_name.get(low.rsplit("/", 1)[-1], ())
        return any(path == low or path.endswith(f"/{low}") or "/" not in low for path in there)
    return any(_file(path) and same(path, name) for path in repository.paths) or any(
        _alike(title, name) for title in repository.titles)  # fmt: skip
