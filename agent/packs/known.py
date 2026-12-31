"""What a pack leans on, and whether anybody holds it (lane B, row B10).

An ID is known when the repository defines it, when the header of its pack puts it in scope
or introduces it, or when an earlier pack of the same series does. One that is known nowhere
stops no pack that was written before there was a swarm: it is a note, and the task of each
prompt that has it in its text says that nothing defines it and that its meaning is not to be
made up. So it is with a document that the repository does not hold. STRICT=1 refuses both,
and what `make pack-write` drafts is always held to that.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field

from .acceptance import ids_in
from .markdown import CODE, LINK, heading, plain, words
from .model import ID, Named, Pack, Prompt, id_key
from .registry import Repository, own_of

WRITTEN = "written"  # layouts.FORM: a pack as somebody wrote it, in no form of the swarm
CHECKED = ("INV-", "ADR-")  # these are IDs wherever they stand
# the parts of a prompt, and the shared chapters, in which every ID is one
_BINDS = re.compile(r"\b(?:constraints?|invariants?|adrs?|decisions?|guardrails|requirements?|"
                    r"implements|in force|by id|ids)\b")  # fmt: skip
# a number behind one of these is a place in a plan, no rule
_PLACES = re.compile(
    r"^(?:PROMPT|PACK|PHASE|PART|STEP|TASK|STAGE|WEEK|DAY|SPRINT|WAVE|LANE|MILESTONE|EPIC|M|"
    r"FIG|FIGURE|TABLE|PAGE|SECTION|CHAPTER|APPENDIX|RFC|IEEE|NIST|FIPS|ANSI|ECMA|EN|EU|US|"
    r"OWASP|CWE|BCP|RS|ES|HS|PS|MD|CP|IPV|USB|HDMI|ARM|X|COVID|TOP|Q|H|GMT|UTC|S|T|P|V)-",
    re.I,
)
_SUFFIX = r"(?:md|mdx|markdown|rst|adoc|asciidoc|pdf|docx?|odt|rtf|pptx?|xlsx?)"
_DOCUMENT = re.compile(
    rf"(?<![\w/.@-])(?:\.{{0,2}}/)?(?:[\w@.+-]+/)*[\w@.+-]*\w\.{_SUFFIX}\b(?![\w/(]|\.\w)", re.I
)
_QUOTED = re.compile(
    rf"[“\"'‘*_]{{1,2}}([\w@+(][\w@.+() -]{{0,80}}\.{_SUFFIX})[”\"'’*_]{{1,2}}", re.I
)
_ADDRESS = re.compile(r"\b(?:https?|file|s3|gs|git|ssh)://\S+")
# "Lumen Master Plan v3", "the Working Contract": by its name, behind a word that leans on it
_KIND = (
    r"(?:Plan|Spec|Specs|Specification|Bible|Book|Handbook|Charter|Contracts?|Architecture|"
    r"Blueprint|Roadmap|PRD|Document|Manual|Playbook|Standards?|Whitepaper|Constitution)"
)
_TITLE = re.compile(
    r"\b(?:per|see|from|of|in|read|reads|follows?|against|inherits?|governed by|according to|"
    r"defined (?:in|by)|based on|source:|as)\s+(?:the\s+|its\s+)?[“\"'*_`]{0,3}"
    rf"(?P<name>(?:[A-Z][\w&’'-]*\s+){{1,6}}{_KIND}(?:\s+v?\d[\w.]*)?)(?![\w-])")  # fmt: skip
# what a prompt writes it does not lean on
_WRITES = re.compile(
    r"\b(?:creat\w*|writ\w*|add\w*|generat\w*|produc\w*|draft\w*|author\w*|emit\w*|updat\w*|"
    r"append\w*|edit\w*|extend\w*|record\w*|documents?|log|logs|fill\w*|scaffold\w*|deliver\w*|"
    r"output\w*|sav\w*|put|touch\w*|modif\w*|new|commit\w*|render\w*|export\w*|keep)\b",
    re.I,
)
_WRITTEN_AFTER = re.compile(r"^[`*_\s]*(?:\(new\)|(?:is|are|gets?) (?:created|written|added|updated"
                            r"|new)|exists\b|lists\b|describes\b|explains\b|documents\b)",
                            re.I)  # fmt: skip
_READS = re.compile(r"\b(?:read|see|per|follow\w*|against|from|according|reads|consult\w*|"
                    r"open|check|respect\w*|obey\w*|defined|source)\b", re.I)  # fmt: skip
_FILES = re.compile(r"\b(?:files?|paths?|scope lock|deliverables?|outputs?|touched)\b")


@dataclass
class Series:
    """What the packs up to one of them know: key -> (ID, title, the pack, line, how)."""

    ids: dict[str, tuple[str, str, Pack, int, str]] = field(default_factory=dict)
    writes: set[str] = field(default_factory=set)  # documents their prompts write

    def take(self, pack: Pack) -> None:
        for how, kind in (("introduced", pack.adrs), ("introduced", pack.invariants),
                          ("in scope", pack.scope)):  # fmt: skip
            for name, (title, line) in kind.items():
                there = self.ids.get(id_key(name))
                if there is None or (title and not there[1]):
                    self.ids[id_key(name)] = (name, title, pack, line, how)
        self.writes |= {name.lower() for name in _written(pack)}


def series(packs: Iterable[Pack], last: Pack) -> Series:
    """The packs of a program up to `last`, which is among them."""
    found = Series()
    for pack in packs:
        found.take(pack)
        if pack is last:
            break
    return found


# --- IDs ------------------------------------------------------------------------------------


def _family(pack: Pack, repository: Repository | None) -> set[str]:
    """What the IDs of this pack begin with: INV-, SEC-API-."""
    named = [*pack.scope, *pack.adrs, *pack.invariants]
    for prompt in pack.prompts:
        named += [name for name, _ in _in_binding(pack, prompt.span)]
    if repository:
        named += [rule.id for rule in repository.rules.values()]
    return {*CHECKED, *(n.rpartition("-")[0] + "-" for n in named if _is_id(n))}


def _is_id(name: str) -> bool:
    return not _PLACES.match(name)


def _in_binding(pack: Pack, span: Iterable[int]) -> Iterator[tuple[str, int]]:
    """(ID, line) in the parts of these lines that say what binds."""
    binds = False
    for i in span:
        line = pack.lines[i]
        name = _begins(line)
        if name:
            binds = bool(_BINDS.search(name))
        if binds:
            yield from ((n, i + 1) for n in ids_in(line) if _is_id(n))


def _begins(line: str) -> str:
    """The name of the part that begins in this line: a heading, a bold lead, a label."""
    if h := heading(line):
        return words(h[1])
    m = re.match(r"^\s*(?:[-*]\s+)?(\*\*|__)([^*_]{2,60}?)\1", line) or re.match(
        r"^\s{0,3}()([A-Z][\w &/'’-]{2,40})\s*(?:\([^()]{0,40}\)\s*)?(?::|$)", line)  # fmt: skip
    return words(m[2]) if m else ""


def _numbers(packs: Iterable[Pack]) -> set[str]:
    """L9-01 is a prompt, and LUMEN-04 a pack."""
    return {id_key(n) for pack in packs for n in (
        pack.name.upper(),
        *(p.number.upper() for p in pack.prompts)) if ID.fullmatch(n)}  # fmt: skip


def bind(pack: Pack, repository: Repository | None) -> None:
    """The IDs each prompt of a pack in no form of ours names are what binds it."""
    if pack.form != WRITTEN:
        return
    family, numbers = _family(pack, repository), _numbers([pack])
    for prompt in pack.prompts:
        found: dict[str, Named] = {}
        for i in prompt.span:
            for name in ids_in(pack.lines[i]):
                if _is_id(name) and id_key(name) not in numbers and name.startswith(tuple(family)):
                    found.setdefault(id_key(name), Named(name, i + 1))
        for name, line in _in_binding(pack, prompt.span):
            if id_key(name) not in numbers:
                found.setdefault(id_key(name), Named(name, line))
        prompt.constraints = sorted(found.values(), key=lambda n: n.line)


def everywhere(pack: Pack, repository: Repository | None) -> list[Named]:
    """Every ID the pack names, once, with its first line."""
    family, numbers = tuple(_family(pack, repository)), _numbers([pack])
    found: dict[str, Named] = {}
    for i, line in enumerate(pack.lines, 1):
        for name in ids_in(line):
            if name.startswith(family) and _is_id(name) and id_key(name) not in numbers:
                found.setdefault(id_key(name), Named(name, i))
    for prompt in pack.prompts:
        for named in prompt.constraints:
            found.setdefault(id_key(named.name), named)
    return sorted(found.values(), key=lambda n: n.line)


def unknown(text: str, pack: Pack, packs: list[Pack], repository: Repository) -> list[str]:
    """The IDs in the text of a task that nobody defines: not the repository, no header up to
    this one's. One that a header names without a word of what it says is among them."""
    up_to, family = series(packs, pack), tuple(_family(pack, repository))
    numbers = _numbers(packs)
    found = {}
    for name in ids_in(text):
        key = id_key(name)
        if not name.startswith(family) or not _is_id(name) or key in numbers:
            continue
        if repository.rule(name) is None and not (key in up_to.ids and up_to.ids[key][1]):
            found.setdefault(key, name)
    return list(found.values())


# --- documents ------------------------------------------------------------------------------


def _spelled(line: str) -> list[tuple[int, str]]:
    """(where it ends, the document) for each a line names by its file."""
    line = _ADDRESS.sub(lambda m: " " * len(m[0]), line)
    found = {}
    for m in CODE.finditer(line):
        inner = m[2].strip()
        if re.fullmatch(rf"[\w@.+()/ -]*\w\.{_SUFFIX}(?:#[\w-]+)?", inner, re.I) and (
                " " not in inner or not _DOCUMENT.search(inner.split(" ")[0])):  # fmt: skip
            found[m.start()] = (m.end(), inner.split("#")[0])
    for m in LINK.finditer(line):
        target = re.search(r"\]\(([^()\s]+)\)$", m[0])
        if target and re.search(rf"\.{_SUFFIX}(?:#|$)", target[1], re.I):
            found[m.start()] = (m.end(), target[1].split("#")[0])
    covered = [(a, b) for a, (b, _) in found.items()]
    for m in _QUOTED.finditer(line):
        if not any(a <= m.start() < b for a, b in covered):
            found[m.start()] = (m.end(), m[1])
            covered.append((m.start(), m.end()))
    for m in _DOCUMENT.finditer(line):
        if not any(a <= m.start() < b for a, b in covered):
            found[m.start()] = (m.end(), m[0])
    return [found[at] for at in sorted(found)]


def _real(name: str) -> bool:
    """docs/adr/NNNN-<title>.md is a pattern."""
    return not re.search(r"[<>{}*…]|\bN{2,}|X{3,}|YYYY|\.\.\.", name)


def _written(pack: Pack) -> list[str]:
    """The documents the prompts of a pack write, as far as their words say so."""
    found = [n.name for n in pack.paths]
    for prompt in pack.prompts:
        part = ""
        for i in prompt.span:
            line = pack.lines[i]
            part = _begins(line) or part
            at = 0
            for end, name in _spelled(line):
                before = line[at : max(line.find(name, at), at)]
                said = [m for m in re.finditer(rf"(?:{_WRITES.pattern})|(?:{_READS.pattern})",
                                               before, re.I)]  # fmt: skip
                if said and _WRITES.fullmatch(said[-1][0]) or _WRITTEN_AFTER.match(line[end:]) or (
                        not said and _FILES.search(part) and "read" not in part):  # fmt: skip
                    found.append(name)
                at = end
    return found


def leaned_on(pack: Pack) -> list[Named]:
    """The documents a pack names and does not write, once, with their first lines."""
    mine = {_short(n).lower() for n in _written(pack)}
    found: dict[str, Named] = {}
    shown = pack.raw or pack.lines
    title = words(pack.title)
    items = [item.line for item in pack.checklist]
    listed = range(min(items), max(items) + 1) if items and not pack.places else ()
    for i, line in enumerate(shown, 1):
        if i - 1 not in pack.header and i <= len(pack.lines) and not pack.lines[i - 1].strip():
            continue  # commented out
        if i in listed or pack.places and pack.places[i - 1] == "checklist":
            continue  # that it is there is what the list asks
        for _, name in _spelled(line):
            if _real(name) and _short(name).lower() not in mine and not _inside(name, pack.paths):
                found.setdefault(_short(name).lower(), Named(name, i))
        if not heading(line):
            for m in _TITLE.finditer(plain(line)):
                name = " ".join(m["name"].split())
                said = words(name)
                if said != title and not any(
                    said in words(n.name) or _alike(n.name, name) for n in found.values()
                ):
                    found.setdefault(words(name), Named(name, i))
    named = [n for n in found.values() if "." in n.name]
    return [
        n for n in found.values() if n in named or not any(_alike(d.name, n.name) for d in named)
    ]


def _alike(path: str, name: str) -> bool:
    """docs/MASTER_PLAN.md is the Master Plan."""
    stem = words(re.sub(r"\.\w+$", "", path.rsplit("/", 1)[-1]).replace("_", " "))
    said = words(name)
    return bool(stem) and (f" {stem} " in f" {said} " or f" {said} " in f" {stem} ")


def _short(name: str) -> str:
    return re.sub(r"^(?:\.{1,2}/)+", "", name.strip()).lstrip("/")


def _inside(name: str, paths: Iterable[Named]) -> bool:
    """In a directory where the pack's header lets its prompts work, and brings the file."""
    short = _short(name)
    return any(short == _short(p.name) for p in paths)


def holds(repository: Repository, name: str) -> bool:
    """Whether a document is in the repository, here or in another directory of it."""
    short = _short(name).lower()
    if not re.search(rf"\.{_SUFFIX}$", short, re.I):  # by its title
        return any(_alike(path, name) for path in repository.paths
                   if re.search(rf"\.{_SUFFIX}$", path, re.I))  # fmt: skip
    base = short.rsplit("/", 1)[-1]
    for path in repository.paths:
        low = path.lower()
        if low == short or low.endswith(f"/{short}") or (
                "/" not in short and low.rsplit("/", 1)[-1] == base):  # fmt: skip
            return True
    return False


def absent(pack: Pack, packs: list[Pack], repository: Repository) -> list[Named]:
    """The documents the pack leans on and that nobody has: not the repository, no prompt of
    this pack or an earlier one writes them, and none is a pack or the file of a decision
    that this series brings."""
    up_to = series(packs, pack)
    files = {p.path.replace("\\", "/").rsplit("/", 1)[-1].lower() for p in packs}
    brought = {_short(n).lower() for n in up_to.writes}
    found = []
    for document in leaned_on(pack):
        short = _short(document.name).lower()
        own = own_of(_short(document.name))[0]
        if short in brought or short.rsplit("/", 1)[-1] in files or (
                own and id_key(own) in up_to.ids) or holds(repository, document.name):  # fmt: skip
            continue
        found.append(document)
    return found


# --- what the check says, and what the model is told ----------------------------------------


def look(pack: Pack, packs: list[Pack], repository: Repository | None, said: set[str]) -> None:
    """The notes about one pack, or its problems with STRICT=1. `said`: the documents that
    were named already, for an earlier pack of the series."""
    if repository is None:
        return
    for document in absent(pack, packs, repository):
        key = _short(document.name).lower()
        if key in said:
            continue
        said.add(key)
        pack.doubt(document.line, f"the pack leans on {document.name}, and {repository.name} does "
                                  "not hold it")  # fmt: skip


def told(pack: Pack, prompt: Prompt, packs: list[Pack], repository: Repository) -> str:
    """For the task of a prompt: what its text names and nobody has. "": there is nothing."""
    text = "\n".join((prompt.title, prompt.text, prompt.shared, pack.context))
    out = []
    if names := unknown(text, pack, packs, repository):
        many = len(names) > 1
        out.append(
            f"The repository {repository.name} does not define {_listed(names)}, and no pack of "
            f"this series does. What the text above says of {'them' if many else 'it'} is all that "
            f"is known: do not make up what {'they mean' if many else 'it means'}, and write no "
            f"definition of {'them' if many else 'it'} into the repository.")  # fmt: skip
    here = {_short(name).lower() for line in text.splitlines() for _, name in _spelled(line)}
    gone = [d.name for d in absent(pack, packs, repository)
            if _short(d.name).lower() in here or words(d.name) in words(text)]  # fmt: skip
    if gone:
        many = len(gone) > 1
        out.append(
            f"The repository does not hold {_listed(gone)} either. " if out else
            f"The repository {repository.name} does not hold {_listed(gone)}. ")  # fmt: skip
        out[-1] += (f"Work from the text above, and do not make up what "
                    f"{'these documents say' if many else 'this document says'}.")  # fmt: skip
    return "\n\n".join(out)


def _listed(names: list[str]) -> str:
    shown = [f"`{n}`" for n in names]
    return shown[0] if len(shown) == 1 else f"{', '.join(shown[:-1])} and {shown[-1]}"
