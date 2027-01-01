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

from . import blocks
from .markdown import CODE, ITEM, LINK, heading, plain, words
from .model import Named, Pack
from .outline import PARTS
from .registry import Repository

_OFFICE = r"docx?|odt|rtf|pptx?|xlsx?"  # as often what the software reads and answers with
_SUFFIX = rf"(?:md|mdx|markdown|rst|adoc|asciidoc|pdf|txt|{_OFFICE})"
FAR = 600  # so many characters before a name may say how it is used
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
    r"Blueprint|Roadmap|PRD|Document|Manual|Playbook|Standards?|Whitepaper|Constitution)"
)
# twice at most the words of a name are looked for, not every way to divide them
_NAME = rf"(?:[A-Z][\w&’'-]*\s+){{1,6}}?{_KIND}(?:\s+(?:{_KIND}))?"
_KINDS = set(re.findall(r"[a-z]+", _KIND.replace("s?", "").lower()))
_TITLE = re.compile(
    r"\b(?i:per|see|from|of|in|read|reads|follows?|against|inherits?|governed by|according to|"
    r"defined (?:in|by)|based on|(?:sources?|specs?|plan|contract):)\s+(?i:the\s+|its\s+)?"
    rf"[“\"'*_`]{{0,3}}(?P<name>{_NAME}(?:\s+v?\d+(?:\.\d+)*)?)(?![\w-])"
    r"(?!\s+(?:style|patterns?|principles?|format|diagrams?|reviews?|approach|layers?|files?)\b)"
)
# The Lumen Working Contract binds every prompt
_BINDING = re.compile(
    rf"(?:^|[.;:]\s+)[\W_]{{0,3}}(?:The|Our)\s+[“\"'*_`]{{0,3}}"
    rf"(?P<name>{_NAME}(?:\s+v?\d+(?:\.\d+)*)?)"
    r"[”\"'*_`]{0,3}\s+(?:binds?|governs?|applies|holds|says|defines|sets|wins|rules|prescribes|"
    r"demands|requires|is (?:the|our|binding|in force))\b"
)
# what a book on the shelf or a public norm is called, and a style of building
_NO_TITLE = re.compile(
    r"\b(?:(?:Problem|Swagger|Open ?API|JSON|HTML|XML|PDF|Word|Google|New|Each)\s+"
    r"(?:Document|Standard|Book)|(?:Address|Order|Log|Phone|Guest|Play|Note|Code)\s+Book|"
    r"(?:Clean|Hexagonal|Onion|Layered|Driven|Lambda|Kappa|Microservices?|Trust|Serverless|"
    r"Ports and Adapters|Medallion|Modular Monolith)\s+Architecture|"
    r"(?:OpenTelemetry|Conventional Commits|JSON Schema|Open ?API|GraphQL|CommonMark|Versioning|"
    r"OAuth|HTTP|HTML|SQL|MCP|Context Protocol|W3C|ECMAScript|CloudEvents|AsyncAPI|Markdown|YAML|"
    r"TOML|JSON|OCI|CNI|CSI|SPDX|CycloneDX|WebAuthn|WebSocket|Connect|Image|Runtime|Language|"
    r"Protobuf|gRPC|NATS|SLSA|in-toto|Keep a Changelog|Contributor Covenant)\s+"
    r"(?:Spec|Specs|Specification|Standards?|Charter|Document))$", re.I)  # fmt: skip

# verbs that make a document, wherever they stand in the sentence before its name
_MAKES = (r"creat\w*|writ(?:e|es|ing|ten)|add(?:s|ed|ing)?|generat\w*|produc(?:e|es|ed|ing)|"
          r"draft(?:s|ed|ing)?|author(?:s|ed|ing)?|emit\w*|scaffold\w*|deliver(?:s|ed|ing)?|"
          r"sav(?:e|es|ed|ing)|commit(?:s|ted)?|render\w*|export(?:s|ed|ing)?|new|"
          r"provid(?:e|es|ed|ing)|summari[sz]\w*|fill\w*|introduc(?:e|es|ed|ing)|publish\w*|"
          r"prepar(?:e|es|ed|ing)|(?:finish|end|close|conclude)\w*\s+with|lands?(?=\s+in)|"
          r"(?:comes?|ships?)\s+with")  # fmt: skip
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
    r"letter|spirit|wording|example|pattern|steps) of|like|as in|buil(?:d|ds|t|ding) (?:up)?on|"
    r"out of|modelled (?:on|after)|in line with|"
    r"inherits?(?: from)?|sources?(?: of truth)?(?: documents?| files?)?\s*:|contracts? is)"
    r"\s*(?:(?:the|our|its|both|file|document|page|chapter|all of)\s+){0,3}$", re.I)  # fmt: skip
# "The outcome is recorded in …", where a prompt says how it ends
_IS_SAID = re.compile(r"(?<!as )\b(?:is|are|be|gets?|was|were)\s+(?:\w+\s+)?(?:"
                      r"(recorded|logged|noted|written down)|documented|listed|described|explained)"
                      r"\b[^.]*$", re.I)  # fmt: skip
_AFTER = re.compile(
    r"^[`*_\s]*(?:\(new\b|(?:must|should|shall|will|has to|needs? to)\s+(?:also\s+|then\s+)?"
    r"(?:describe|explain|list|name|contain|say|cover|show|document|record|exist|tell|be\s+"
    r"(?:written|there|created|updated|complete|added))\b|(?:passes|lands)\b|"
    r"to\s+(?:record|log|note|keep|collect|write|hold|store|document|track|capture)\b|"
    r"for\s+(?:(?:the|your|a|an|all)\s+)?(?:log|notes?|record|journal|report|decisions?)\b|—\s*new\b|"
    r"(?:is|are|gets?) (?:created|written|added|updated|new|"
    r"committed)|exists?\b|(?:has|have|gains?|gets)\b"
    r"|\|\s*(?:new|creat|writ|add|updat|chang|edit|modif|extend)\w*\b)", re.I)  # fmt: skip
_AFTER_AT_THE_END = re.compile(r"^[`*_\s]*(?:lists?|names?|covers?|contains?|describes?|explains?|"
                               r"documents?|shows?|says?|records?|holds?)\b", re.I)  # fmt: skip
_SAYS = re.compile(
    r"^[`*_\s]*(?:says|promises|demands|requires|states|defines|specifies|asks|"
    r"prescribes|calls for|sets|allows|forbids|wins|governs|applies|holds)\b",
    re.I,
)
# "the way X describes it", "the tests which X lists": X has them already
_RELATIVE = re.compile(r"\b(?:that|which|what|whatever|who|because|since|where|wherever|as|how|"
                       r"(?:in )?the way)\s+(?:the\s+|our\s+)?$", re.I)  # fmt: skip
_HAS_IT = re.compile(r"^[`*_\s]*(?:has|have|had|describes?|says?|lists?|names?|defines?|shows?|"
                     r"demands?|asks?|puts?|gives?|sets?|wants?|requires?|states?|does|explains?|"
                     r"prescribes?|contains?|specif(?:y|ies)|lays|draws|calls|tells)\b",
                     re.I)  # fmt: skip
# "what was promised in", "the alarms that stand in"
_STANDS = re.compile(
    r"\b(?:that|which|what|whatever)\s+(?:[\w'-]+\s+){0,3}?(?:stands?|stood|appears?|lives?|"
    r"(?:was|were)\s+\w+)\s+(?:in|by|at|under|on)\s*(?:the\s+)?$",
    re.I,
)
# "chapter 3 of": what counts is the word before
_PART_OF = re.compile(
    r"\b(?:the\s+)?(?:(?:first|last|second|third)\s+)?(?:chapters?|sections?|parts?|tables?|"
    r"appendix|pages?|lines?|items?|steps?|headings?|paragraphs?)\s+(?:(?:\d[\w.–-]{0,9}|[A-Z]|[ivxIVX]{1,5})"
    r"(?:\s+(?:and|to)\s+\d[\w.–-]{0,9})?\s+(?:of|in|from))\s*(?:the\s*)?$|\b(?:the\s+)?(?:end|top|bottom|head|beginning|start)\s+"
    r"of\s*(?:the\s*)?$", re.I)  # fmt: skip
# "the tables of X" are there, "a draft of X" is not
_TURN = re.compile(r"\b(?:(?P<source>from|of|against|upon|on)|into|to|in|at|under|as|inside|within)"
                   r"\s+(?:[\w'-]+\s+){0,3}$", re.I)  # fmt: skip
_A_DRAFT = re.compile(r"\b(?:drafts?|versions?|skeletons?|contents?|outlines?|stubs?|bod(?:y|ies)|"
                      r"text|cut|copy|translation|start|rest)\s+of\s*"
                      r"(?:(?:the|a|an)\s*)?$", re.I)  # fmt: skip
# these take a document and make another: without "into", the name is the one they take
_TAKES = re.compile(r"(?:summari[sz]|translat|render|split|cop(?:y|ies)|convert|export|transcrib|"
                    r"condens|mov|renam|delet|remov|replac)\w*", re.I)  # fmt: skip
_BESIDE = re.compile(r"[(\[,:;—–-][\s\"'`*_“‘(\[]*$")  # a guide (docs/guide.md)
# the software does it, when it runs, and with a file of its user
_AT_RUN_TIME = re.compile(
    r"\b(?:commands?|parsers?|tools?|servers?|services?|functions?|programs?|scripts?|pages?|users?|"
    r"customers?|gardeners?|importers?|apps?|readers?|cli|tests?|endpoints?|api|somebody|someone|"
    r"clients?|workers?|jobs?)\s+(?:can\s+|may\s+|then\s+|also\s+|only\s+)?(?:reads?|opens?|loads?|"
    r"parses?|accepts?|takes?|returns?|gets?|sends?|uploads?|downloads?|writes?|answers?)\b[^.]*$|"
    r"\b(?:such as|for example|e\.g\.|for instance|(?:called|named) like)\W*$", re.I)  # fmt: skip
_AN_ENTRY = re.compile(
    r"\b(?:an?|one|the|new)\s+(?:\w+\s+)?(?:entry|line|note|row|paragraph)\s+(?:[\w'-]+\s+){0,5}?"
    r"(?:in|into|to|at|under)\s*(?:the\s+)?$", re.I)  # fmt: skip
_A_TREE = re.compile(r"\b(?:structure|layout|tree|new files?|look like|files? below)\b", re.I)
_MAKING_KEY = re.compile(r"^\W*(?:deliver|output|produc|creat|files?|paths?|writes?|artifacts?|"
                         r"new|touch)", re.I)  # fmt: skip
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


_NO_DOCUMENT = re.compile(r"(?:^|/)(?:requirements|robots|tests?|fixtures?|data|testdata)\b", re.I)


def _real(name: str) -> bool:
    """docs/adr/NNNN-<title>.md is a pattern, and requirements.txt no document."""
    if name.lower().endswith(".txt") and ("/" not in name or _NO_DOCUMENT.search(name)):
        return False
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
        if re.fullmatch(r"\s{0,3}[A-Z][A-Z &/'-]{2,40}:?\s*", line) and words(line) in PARTS:
            self._leads, self._indent, self.above = [], 0, ""
            self._named(line)
            return line
        if not self.above and (not self._leads or indent == 0):
            self._leads, self._indent = [], 0
            self._named(line)
        return line

    def _named(self, text: str) -> None:
        """A bold lead or a label that opens a paragraph names the part."""
        m = re.match(r"^\s*(?:(\*\*|__)(.{2,60}?)\1|([A-Z][\w &/'’-]{2,40})(?=:)|"
                     r"([A-Z][A-Z &/'-]{2,40})\s*$)", text)  # fmt: skip
        if m:
            self.part = words(re.sub(r"\([^()]*\)|[:.]\s*$", "", m[2] or m[3] or m[4]))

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


_JOINS = re.compile(r"(?:§|\([^()]{0,80}\)|[,;/&+\s]|\b(?:and|or|plus|then))$")


def _how(before: str, at_the_end: bool) -> str:
    """How the words before a name use it; "": they do not say."""
    text = _SENTENCE.split(before[-FAR:])[-1]
    beside = bool(_BESIDE.search(text))
    left = text
    while m := _JOINS.search(left):  # Read § and §, then
        left = left[: m.start()]
    if (at := text.find("§", len(left))) >= 0:
        text, beside = text[:at], False
    text = re.sub(r"[\"'`*_“‘(\[]+$", "", text)
    text = re.sub(r"[*_`]+", "", text).rstrip() + " "
    if _STANDS.search(text):
        return "leans"
    while m := _PART_OF.search(text):
        text = text[: m.start()]
    if _A_DRAFT.search(text) and _VERB.search(text):
        return "makes"
    if m := _LEANS.search(text.rstrip() + " "):
        said = _IS_SAID.search(text) if m["said"] else None
        return "makes" if said and (at_the_end or said[1]) else "leans"
    if _AN_ENTRY.search(text):
        return "changes"
    found = [m for m in _VERB.finditer(text)]
    if not found:
        return ""
    last = found[-1]
    if _NOT.search(text[: last.start()]):  # Do not edit docs/PLAN.md
        return NOT_SAID if last["makes"] or last["orders"] else "leans"
    if last["reads"]:
        return "leans"
    if last["changes"]:
        return "changes"
    turn = None if beside else _TURN.search(text, last.end())
    if turn and turn["source"]:
        return "leans"
    verb = last["makes"] or last["orders"] or ""
    return "leans" if _TAKES.fullmatch(verb) and not turn and not beside else "makes"


def mentions(pack: Pack) -> list[Mention]:
    """Each place where the pack names a document by its file, and how it uses it."""
    if (kept := pack.memory.get("mentions")) is None:
        kept = pack.memory["mentions"] = list(_mentions(pack))
    return kept


def _mentions(pack: Pack) -> Iterator[Mention]:
    context, skip = _Context(), blocks.code_of(pack)
    for i, raw in enumerate(pack.lines):
        if i in skip:  # a tree of files, a command: only the line above can say what it is for
            for _, _, name in _spelled(raw) if skip[i] in blocks.PASTED else ():
                how = _how(context.lead, False) if context.lead else ""
                tree = _A_TREE.search(context.lead)
                yield Mention(name, i + 1, "leans" if how == "leans" and not tree else NOT_SAID)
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
    alone = not here.strip("`*_ ")
    sentence = f"{context.above} {here}".strip()
    said = re.sub(r"[\s\"'`*_“‘]+$", "", sentence[-FAR:]) + " "
    if re.match(r"/?te?mp/", name):
        return NOT_SAID
    if _RELATIVE.search(said) and _HAS_IT.match(after):
        return "leans"
    if _AFTER.match(after) or at_the_end and alone and _AFTER_AT_THE_END.match(after):
        return "makes"
    if _SAYS.match(after):
        return "leans"
    if "/" not in name and _AT_RUN_TIME.search(_SENTENCE.split(said)[-1]):
        return NOT_SAID  # what somebody gives the software when it runs
    if how := _how(sentence, at_the_end):
        return how
    if context.lead and (how := _how(f"{context.lead} ", at_the_end)):
        return how
    if _READ.search(part):
        return "leans"
    if _WRITTEN.search(part):
        return "makes"
    if re.search(rf"\.(?:{_OFFICE}|pdf)$", name, re.I) and "/" not in name:
        return NOT_SAID  # an answer of the software, a file somebody uploads
    return "leans"


def writes(pack: Pack) -> list[Named]:
    """The documents the prompts of a pack write, as far as their words say so, each with the
    line that says it; 0: the header does."""
    if (kept := pack.memory.get("writes")) is not None:
        return kept
    found, leaned = [Named(n.name, 0) for n in pack.paths], set()
    for one in mentions(pack):
        name = short(one.name).lower()
        if one.how == "leans":
            leaned.add(name)
        elif one.how == "makes" or one.how == "changes" and name not in leaned:
            found.append(Named(one.name, one.line))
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
             if one.how == "leans" and one.line not in listed]  # fmt: skip
    title = words(pack.title)
    code = blocks.code_of(pack)
    for i, line in enumerate(pack.raw or pack.lines, 1):
        commented = i - 1 not in pack.header and not pack.lines[i - 1].strip()
        if i in listed or commented or i - 1 in code or heading(line):
            continue
        for m in (*_TITLE.finditer(said := plain(line)), *_BINDING.finditer(said)):
            name = " ".join(m["name"].split())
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
