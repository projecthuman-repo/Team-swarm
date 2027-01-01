"""The documents a pack names: which it leans on, and which its prompts write (lane B, row B10).

`Read docs/MASTER.md` leans on it, `Write the runbook into docs/runbook.md` does not. What
decides is how the sentence uses the name, the line that opens the list it is in, and the
name of the part of the prompt. In doubt a pack leans on what it names.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass

from .markdown import CODE, ITEM, LINK, fenced, heading, plain, words
from .model import Named, Pack
from .registry import Repository

_OFFICE = r"docx?|odt|rtf|pptx?|xlsx?"  # as often what the software reads and answers with
_SUFFIX = rf"(?:md|mdx|markdown|rst|adoc|asciidoc|pdf|{_OFFICE})"
FAR = 600  # so many characters before a name may say how it is used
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
_KINDS = set(re.findall(r"[a-z]+", _KIND.replace("s?", "").lower()))
_TITLE = re.compile(
    r"\b(?:per|see|from|of|in|read|reads|follows?|against|inherits?|governed by|according to|"
    r"defined (?:in|by)|based on|source:)\s+(?:the\s+|its\s+)?[“\"'*_`]{0,3}"
    rf"(?P<name>(?:[A-Z][\w&’'-]*\s+){{1,6}}{_KIND}(?:\s+v?\d+(?:\.\d+)*)?)(?![\w-])"
    r"(?!\s+(?:style|patterns?|principles?|format|diagrams?|reviews?|approach|layers?|files?)\b)"
)
_NO_TITLE = re.compile(r"\b(?:Problem|Swagger|Open ?API|JSON|HTML|XML|PDF|Word|Google|New|Each)\s+"
                       r"(?:Document|Standard|Book)$", re.I)  # fmt: skip

# verbs that make a document, wherever they stand in the sentence before its name
_MAKES = (r"creat\w*|writ(?:e|es|ing|ten)|add(?:s|ed|ing)?|generat\w*|produc(?:e|es|ed|ing)|"
          r"draft(?:s|ed|ing)?|author(?:s|ed|ing)?|emit\w*|scaffold\w*|deliver(?:s|ed|ing)?|"
          r"sav(?:e|es|ed|ing)|commit(?:s|ted)?|render\w*|export(?:s|ed|ing)?|new|"
          r"provid(?:e|es|ed|ing)|summari[sz]\w*|fill\w*|introduc(?:e|es|ed|ing)|publish\w*|"
          r"prepar(?:e|es|ed|ing)")  # fmt: skip
# and those that are nouns as often: at the beginning of what is to be done
_ORDERS = (r"document|log|record|list|note|place|put|build|ship|keep|leave|store|report|copy|"
           r"output|describe|explain|include|set|collect|maintain|compile|move|rename|split|"
           r"replace|delete|remove|make|name|call|translate|sketch|outline|define|capture|"
           r"track")  # fmt: skip
_CHANGES = (r"updat(?:e|es|ed|ing)|append(?:s|ed|ing)?|edit(?:s|ed|ing)?|extend(?:s|ed|ing)?|"
            r"touch(?:es|ed|ing)?|modif\w*|amend\w*|revis(?:e|es|ed|ing)|refresh\w*|tick\w*|"
            r"correct(?:s|ed)?|bring")  # fmt: skip
_READS = (r"read(?:s|ing)?|see|consult\w*|open|check(?:s|ed)?(?! in)|respect\w*|obey\w*|"
          r"follow\w*|source|according|against|per|refer\w*|study|review|use[sd]?|us(?:e|ing)|load|parse|"
          r"match(?:es|ing)?|compare|verify|quote|cite|inherit\w*|govern\w*|"
          r"implements?")  # fmt: skip
_ORDERED = r"(?:^|[.,;:—–(]\s*|\b(?:and|to|then|also|must|should|will|or|please|now|it|§)\s+)"
_VERB = re.compile(rf"(?:\b(?P<makes>{_MAKES})|{_ORDERED}(?P<orders>{_ORDERS})(?:s|es)?"
                   rf"|\b(?P<changes>{_CHANGES})|\b(?P<reads>{_READS}))\b", re.I)  # fmt: skip
# the words right before the name decide whatever verb came before them
_LEANS = re.compile(
    r"\b(?:(?P<said>described|defined|specified|documented|explained|outlined|detailed|found|"
    r"stated|agreed|fixed|laid (?:out|down)|set (?:out|down|forth)|written down|given|listed|"
    r"recorded|shown|contained|governed|required|demanded)(?:\s[\w-]+){0,3}?\s(?:in|by|at|under|on)|"
    r"see(?: also)?|read|from|follow(?:s|ing)?|against|according to|conform(?:s|ing)? to|"
    r"compl(?:y|ies|ying) with|per|(?:keep|stick|hold|adhere)(?:s|ing)? to|based on|consult|obey|"
    r"respect|honou?rs?|match(?:es|ing)?|satisf(?:y|ies)|refers? to|governed by|"
    r"(?:form|style|shape|format|words|order|sense|names|terms|rules|headings|structure|layout|"
    r"steps) of|like|as in|modelled (?:on|after)|in line with|"
    r"inherits?(?: from)?|sources?(?: of truth)?(?: documents?| files?)?\s*:|contracts? is)"
    r"\s*(?:(?:the|our|its|both|file|document|page|chapter|all of)\s+){0,3}$", re.I)  # fmt: skip
# "The outcome is recorded in …", where a prompt says how it ends
_IS_SAID = re.compile(r"(?<!as )\b(?:is|are|be|gets?|was|were)\s+(?:\w+\s+)?(?:"
                      r"(recorded|logged|noted|written down)|documented|listed|described|explained)"
                      r"\b[^.]*$", re.I)  # fmt: skip
_AFTER = re.compile(
    r"^[`*_\s]*(?:\(new\b|—\s*new\b|(?:is|are|gets?) (?:created|written|added|updated|new|"
    r"committed)|exists?\b|(?:has|have|gains?|gets)\b"
    r"|\|\s*(?:new|creat|writ|add|updat|chang|edit|modif|extend)\w*\b)", re.I)  # fmt: skip
_AFTER_AT_THE_END = re.compile(r"^[`*_\s]*(?:lists?|names?|covers?|contains?|describes?|explains?|"
                               r"documents?|shows?|says?|records?|holds?)\b", re.I)  # fmt: skip
_SAYS = re.compile(r"^[`*_\s]*(?:says|promises|demands|requires|states|defines|specifies|asks|"
                   r"prescribes|calls for|sets|allows|forbids|wins|governs|applies|holds)\b", re.I)
_NOT = re.compile(r"\b(?:not|never|don['’]t|without|no)\s+(?:\w+\s+)?$", re.I)
_WRITTEN = re.compile(r"\b(?:files?|paths?|scope lock|deliverables?|outputs?|touched|touch)\b")
_READ = re.compile(r"\b(?:read|sources?|references?|inputs?|existing|background|context files)\b")
_END = re.compile(r"\b(?:acceptance|definition of done|done|exit criteria|verif\w*|checklist|"
                  r"deliverables?|outputs?|evidence|documentation)\b")  # fmt: skip
_SENTENCE = re.compile(r"(?<!e\.g)(?<!i\.e)(?<!\bvs)(?<!\betc)[.!?][\"'”’)*_`]*\s+"
                       r"(?=[A-Z`*_\"“'(§\[])")  # fmt: skip


@dataclass
class Mention:
    name: str
    line: int  # from 1
    how: str  # leans, makes, changes, or none of them


NOT_SAID = "none"


def short(name: str) -> str:
    return re.sub(r"^(?:\.{1,2}/)+", "", name.strip()).lstrip("/")


def _spelled(line: str) -> list[tuple[int, int, str]]:
    """(where it begins and ends, the document) for each a line names by its file."""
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
    for pattern, group in ((_QUOTED, 1), (_DOCUMENT, 0)):
        for m in pattern.finditer(line):
            if not any(a <= m.start() < b for a, b in covered):
                found[m.start()] = (m.end(), m[group])
                covered.append((m.start(), m.end()))
    return [(at, *found[at]) for at in sorted(found) if _real(found[at][1])]


def named_in(line: str) -> list[str]:
    return [name for _, _, name in _spelled(line)]


def _real(name: str) -> bool:
    """docs/adr/NNNN-<title>.md is a pattern."""
    return not re.search(r"[<>{}*…]|\bN{2,}|X{3,}|YYYY|\.\.\.", name)


class _Context:
    """What stands before a place in the text: the lines of its paragraph, the lines that
    open the lists it is in, the name of the part."""

    def __init__(self) -> None:
        self.part = ""
        self._leads: list[tuple[int, str]] = []  # (indent, the text that ends with a colon)
        self.above = ""  # of the paragraph or the item, the lines before this one
        self._indent = 0

    def line(self, line: str) -> str:
        """Takes the next line. -> what of it is text"""
        if h := heading(line):
            self.part, self._leads, self.above = words(h[1]), [], ""
            return line
        indent = len(line) - len(line.lstrip())
        if item := ITEM.match(line):
            self._close()
            self._leads = [(at, text) for at, text in self._leads if at < max(indent, 1)]
            self.above, self._indent = "", max(indent, 1)
            self._named(item[1])
            return line
        if not line.strip():
            self._close()
            self.above = ""
            return line
        if not self.above and (not self._leads or indent == 0):
            self._leads, self._indent = [], 0
            self._named(line)
        return line

    def _named(self, text: str) -> None:
        """A bold lead or a label that opens a paragraph names the part."""
        m = re.match(r"^\s*(?:(\*\*|__)(.{2,60}?)\1|([A-Z][\w &/'’-]{2,40})(?=:))", text)
        if m:
            self.part = words(re.sub(r"\([^()]*\)|[:.]\s*$", "", m[2] or m[3]))

    def _close(self) -> None:
        if re.search(r":[*_`\s]*$", self.above):
            self._leads.append((self._indent, self.above))

    def after(self, line: str) -> None:
        if line.strip() and not heading(line):
            self.above = f"{self.above} {line.strip()}".strip()[-FAR:]

    @property
    def lead(self) -> str:
        if re.search(r":[*_`\s]*$", self.above):
            return self.above
        return self._leads[-1][1] if self._leads else ""


def _how(before: str, at_the_end: bool) -> str:
    """How the words before a name use it; "": they do not say."""
    text = _SENTENCE.split(before[-FAR:])[-1]
    text = re.sub(r"(?:§\s*(?:\([^()]*\))?\s*(?:,|;|/|&|\+|and|or|plus|then)*\s*)+$", "", text)
    text = re.sub(r"[\"'`*_“‘(\[]+$", "", text)
    text = re.sub(r"[*_`]+", "", text)
    if m := _LEANS.search(text.rstrip() + " "):
        said = _IS_SAID.search(text) if m["said"] else None
        return "makes" if said and (at_the_end or said[1]) else "leans"
    found = [m for m in _VERB.finditer(text)]
    if not found:
        return ""
    last = found[-1]
    if _NOT.search(text[: last.start()]):  # Do not edit docs/PLAN.md
        return NOT_SAID if last["makes"] or last["orders"] else "leans"
    return "leans" if last["reads"] else "changes" if last["changes"] else "makes"


def mentions(pack: Pack) -> Iterator[Mention]:
    """Each place where the pack names a document by its file, and how it uses it."""
    context, skip = _Context(), fenced(pack.lines)
    for i, raw in enumerate(pack.lines):
        if i in skip:  # a tree of files, a command: only the line above can say what it is for
            for _, _, name in _spelled(raw):
                how = _how(context.lead, False) if context.lead else ""
                yield Mention(name, i + 1, "leans" if how == "leans" else NOT_SAID)
            continue
        line = context.line(raw)
        marked, at = "", 0
        for begin, end, name in _spelled(line):
            marked += line[at:begin]
            at = end
            yield Mention(name, i + 1, _used(context, marked, line[end:], name))
            marked += "§"
        context.after(marked + line[at:])


def _used(context: _Context, before: str, after: str, name: str) -> str:
    part, at_the_end = context.part, bool(_END.search(context.part))
    item = ITEM.match(before)
    here = item[1] if item else before
    if _AFTER.match(after) or at_the_end and not here.strip("`*_ ") and _AFTER_AT_THE_END.match(
            after):  # fmt: skip
        return "makes"
    if _SAYS.match(after):
        return "leans"
    if how := _how(f"{context.above} {here}".strip(), at_the_end):
        return how
    if context.lead and (how := _how(f"{context.lead} ", at_the_end)):
        return how
    if _READ.search(part):
        return "leans"
    if _WRITTEN.search(part):
        return "makes"
    if re.search(rf"\.(?:{_OFFICE})$", name, re.I) and "/" not in name:
        return NOT_SAID  # an answer of the software, a file somebody uploads
    return "leans"


def written(pack: Pack) -> list[str]:
    """The documents the prompts of a pack write, as far as their words say so."""
    found, leaned = [n.name for n in pack.paths], set()
    for one in mentions(pack):
        name = short(one.name).lower()
        if one.how == "leans":
            leaned.add(name)
        elif one.how == "makes" or one.how == "changes" and name not in leaned:
            found.append(one.name)
    return found


def leaned_on(pack: Pack) -> list[Named]:
    """The documents a pack names and does not write, once, with their first lines."""
    mine = written(pack)
    found: list[Named] = []

    def add(name: str, line: int) -> None:
        if not any(same(name, other) for other in (*mine, *(n.name for n in found))):
            found.append(Named(name, line))

    items = [item.line for item in pack.checklist]  # that it is there is what the list asks
    listed = set(range(min(items), max(items) + 1)) if items and not pack.places else set()
    listed |= {i for i, place in enumerate(pack.places, 1) if place == "checklist"}
    for i in sorted(pack.header):
        for name in named_in(pack.raw[i]):
            add(name, i + 1)
    for one in mentions(pack):
        if one.how == "leans" and one.line not in listed:
            add(one.name, one.line)
    title = words(pack.title)
    for i, line in enumerate(pack.raw or pack.lines, 1):
        commented = i - 1 not in pack.header and not pack.lines[i - 1].strip()
        if i in listed or commented or heading(line):
            continue
        for m in _TITLE.finditer(plain(line)):
            name = " ".join(m["name"].split())
            if words(name) != title and not _NO_TITLE.search(name):
                add(name, i)
    return sorted(found, key=lambda n: n.line)


# --- which is which -----------------------------------------------------------------------------


def _file(name: str) -> bool:
    return bool(re.search(rf"\.{_SUFFIX}$", name.strip(), re.I))


def same(one: str, other: str) -> bool:
    """Whether two names are one document's: MASTER.md and ../docs/MASTER.md, or
    docs/TERN_MASTER_PLAN.md and the Tern Master Plan v3."""
    if _file(one) != _file(other):
        path, title = (one, other) if _file(one) else (other, one)
        return _alike(path.rsplit("/", 1)[-1].rpartition(".")[0], title)
    if not _file(one):
        return _alike(one, other)
    a, b = short(one).lower(), short(other).lower()
    return a == b or a.endswith(f"/{b}") or b.endswith(f"/{a}")


def _parts(name: str) -> tuple[list[str], str]:
    """(the words of a title, its version)"""
    said = words(name.replace("_", " ").replace("-", " ")).split()
    version = ""
    while said and re.fullmatch(r"v?\d+(?:\.\d+)*", said[-1]):
        version = said.pop().lstrip("v")
    return [w for w in said if w not in ("the", "of", "and")], version


def _alike(one: str, other: str) -> bool:
    """MASTER_PLAN is the Tern Master Plan v3; `v2` and `tern` are not, nor is another
    version of it."""
    (a, first), (b, second) = _parts(one), _parts(other)
    if first and second and first != second or not a or not b:
        return False
    less, more = sorted((a, b), key=len)
    if not {w.rstrip("s") for w in less} & {k.rstrip("s") for k in _KINDS}:
        return a == b and len(a) > 1
    if len(less) == 1 and len(more) > 2:  # a plan is not the master plan
        return False
    return any(more[i : i + len(less)] == less for i in range(len(more) - len(less) + 1))


def holds(repository: Repository, name: str) -> bool:
    """Whether a document is in the repository, here or in another directory of it."""
    if _file(name):
        low = short(name).lower()
        return any(path.lower() == low or path.lower().endswith(f"/{low}")
                   or path.lower().rsplit("/", 1)[-1] == low.rsplit("/", 1)[-1]
                   and "/" not in low for path in repository.paths)  # fmt: skip
    return any(_file(path) and same(path, name) for path in repository.paths) or any(
        _alike(title, name) for title in repository.titles)  # fmt: skip
