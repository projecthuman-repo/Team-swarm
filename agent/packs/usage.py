"""How a sentence uses a document that it names: it is written here, or leaned on (row B10).

Only words that surely make a document count as such. What is changed, kept to or read has to
be there before, and in doubt it is leaned on: a note too many costs a look, one too few hides
that a document is missing.
"""

from __future__ import annotations

import re

from .markdown import ITEM, heading, words
from .outline import PARTS

MAKES = "makes"
LEANS = "leans"
READS = "reads"  # leans, and the text says to read it
NOT_SAID = "none"  # neither: what the software reads, what is not to be made
FAR = 600  # so many characters before a name are looked at
NEAR = 240  # and in so many of them stands the verb that makes it

# what a document is called before its name comes
_PAPER = (r"(?:files?|pages?|documents?|docs?|guides?|runbooks?|chapters?|sections?|paragraphs?|"
          r"read ?me|adrs?|notes?|reports?|plans?|specs?|glossary|change ?log|summary|overview|"
          r"manual|handbook|tutorial|checklist|records?|explanation|description|how-?to|faq|"
          r"cheat ?sheet|journal|log|entry|entries|memo|brief|walkthrough)")  # fmt: skip
# and what one puts in writing
_SAID = (r"(?:it|this|that|them|these|all|everything|(?:the|your|our|every|each|any|all|its)\s+"
         r"(?:\w+\s+){0,2}?(?:outcome|results?|choices?|decisions?|reasons?|findings?|steps?|"
         r"conclusions?|answers?|lessons?|notes?|explanation|summary|numbers)|"
         r"what\s+(?:you|was|is|it|has|we|this)\b[^,;:]{0,80}?|why\b[^,;:]{0,80}?|"
         r"how\b[^,;:]{0,80}?)")  # fmt: skip
_SMALL = (r"(?:a|an|the|your|our|one|two|three|four|its|both|another|new|short|first|small|brief|"
          r"separate|single|own|final|full|whole|following|markdown|little|plain|up|also|then|"
          r"these|missing|last|second|next|half|§|,|and|plus)")  # fmt: skip
_MAKERS = (r"(?:(?:re)?writ(?:e|es|ing)|creat(?:e|es|ing)|add(?:s|ing)?|draft(?:s|ing)?|"
           r"author(?:s|ing)?|generat(?:e|es|ing)|produc(?:e|es|ing)|provid(?:e|es|ing)|"
           r"deliver(?:s|ing)?|prepar(?:e|es|ing)|scaffold(?:s|ing)?|emit(?:s|ting)?|"
           r"introduc(?:e|es|ing)|publish(?:es|ing)?|commit(?:s|ting)?|attach(?:es|ing)?|"
           r"hand(?:s|ing)?\s+in|mak(?:e|es|ing)|set(?:s|ting)?\s+up)")  # fmt: skip
# nouns as often: an order only where an order begins
_ORDER = r"(?:^|[.,;:—–(!]\s*|\b(?:and|to|then|also|must|should|will|please|now|you|we|§)\s+)"
_ORDERS = r"(?:start|begin|open|leave|outline|sketch|put|place|document|plan|output)"
_NAMED = r"(?:\s*(?:,|:|\(|—|–|-|=|called|named|at|in|into|to|as|under|is|are))*\s*(?:the\s+)?"
_KIND_OF = rf"(?:(?:[\w'’-]+\s+){{0,3}}?{_PAPER}\b)"
_ABOUT = r"(?:\s*(?:for|on|about|of|that|which)\s+[^;:]{1,90}?)?"
# "Write X", "Create the file X", "Write a guide for the night shift in X"
_DIRECT = re.compile(
    rf"(?:\b{_MAKERS}|{_ORDER}{_ORDERS})\b[\s:—–-]*(?:{_SMALL}\s*)*"
    rf"(?:(?:down\s+)?{_SAID}|{_KIND_OF}(?P<about>{_ABOUT}))?{_NAMED}"
    rf"(?:(?:{_SMALL}\s+)*{_PAPER}\s*[:(,]?\s*)?$|"
    rf"{_ORDER}(?:build|ship)\b[\s:—–-]*(?:{_SMALL}\s*)*$", re.I)  # fmt: skip
_DRAFT_OF = re.compile(
    rf"\b{_MAKERS}\s+(?:[\w-]+\s+){{0,3}}?(?:drafts?|versions?|skeletons?|outlines?|stubs?|"
    r"contents?|start|rest|body)\s+of\s+(?:the\s+|a\s+)?$", re.I)  # fmt: skip
# "Describe the tables in X": what is said goes there, whatever it is about
_SAY_IN = re.compile(
    rf"(?:\b(?:describ(?:e|es|ing)|explain(?:s|ing)?|summari[sz](?:e|es|ing)|sum(?:s|ming)?\s+up|"
    rf"mention(?:s|ing)?|writ(?:e|es|ing)\s+(?:down|up)|jot\s+down)|{_ORDER}(?:document|record|log|"
    r"outline|sketch))\b(?!\s+each\b.*\bwords\b)(?P<about>[^;:]{1,120}?)\s(?:in|into|to|at|under)\s+"
    rf"(?:{_SMALL}\s+)*(?:{_PAPER}\s*[,:(]?\s*)?$", re.I)  # fmt: skip
# "Collect the steps in X", "Leave a note for the crew in X", "Merge what you found into X"
_PUT_IN = re.compile(
    rf"{_ORDER}(?:note|list|collect|captur|keep|store|sav|put|plac|leav|report|track|add|writ|"
    r"finish|end|clos|conclud)(?:e|es|s|ing)?\s+(?:down\s+|with\s+)?"
    rf"(?:{_SAID}|(?:{_SMALL}\s+)*{_KIND_OF}(?P<about>{_ABOUT}))\s+(?:in|into|to|at|under)\s+"
    rf"(?:{_SMALL}\s+)*$", re.I)  # fmt: skip
_INTO = re.compile(
    rf"{_ORDER}(?:put|plac|add|writ|sav|merg|turn|convert|cop(?:y|ies)|export|render|mov|renam|split|"
    r"collect|translat|pour|gather)(?:e|es|s|ing)?\b[^;:]{1,120}?\s(?P<to>into|to)\s+(?:the\s+)?"
    r"(?:file\s+)?$", re.I)  # fmt: skip
_TAKE = re.compile(r"(?:merg|turn|convert|cop(?:y|ies)|export|render|mov|renam|split|translat|"
                   r"sav)\w*\b", re.I)  # fmt: skip
_WITH = re.compile(
    rf"\b(?:ship|deliver|finish|end|close|conclude|comes?|begin|start)s?\b[^;:]{{0,60}}?\bwith\s+"
    rf"(?:{_SMALL}\s+)*(?:{_KIND_OF}\s+(?:in|at|as|called|named)\s+)?$", re.I)  # fmt: skip
# no order, and yet it comes out of this prompt
_COMES = re.compile(
    r"\b(?:deliverables?|results?|outputs?|outcome|product)\s*(?:is|are|:)\s*"
    rf"(?:{_SMALL}\s+)*(?:{_PAPER}\s*)?[:,(]?\s*$|"
    r"\b(?:goes|go|belongs?|ends? up|lands?|moves?)\s+(?:into|in|to|under)\s+(?:the\s+)?$|"
    r"\b(?:is|are|be|gets?)\s+(?:then\s+|also\s+)?(?:recorded|logged|noted|written(?: down| up)?)"
    r"\s+(?:in|into|to|at|under)\s+(?:the\s+)?$|"
    r"\b(?:we|you|it|there)\s+(?:also\s+)?needs?\s+(?:an?|one)\s+(?:new\s+|short\s+)?"
    rf"(?:{_PAPER}\s+)?$|"
    rf"\bnew\s+{_PAPER}\s*[,:(]?\s*$|\bone\s+(?:page|file)\s*,?\s*$|"
    r"(?:^|[.;]\s+)\W*(?:files?|path|where|output|target)(?:\s+(?:you|to)\s+(?!read|open|see)\w+)?"
    r"\s*:\s*$|"
    r"\b(?:when\s+(?:you\s+are|this\s+is|it\s+is|all\s+is)\s+(?:done|finished)|at\s+the\s+end"
    r"(?:\s+(?:stands|comes|there\s+is))?)\s*,?\s*(?:an?\s+)?$|"
    r"^\W*(?:(?:and|plus|then)\s+)?(?:also\s+)?(?:an?|one)\s+(?:new|short|small|brief|one-page)?\s*$|"
    r"\b(?:an?|one|the|new)\s+(?:\w+\s+)?(?:entry|note)\s+(?:[\w'-]+\s+){0,5}?"
    r"(?:in|into|to|at|under)\s*(?:the\s+)?$", re.I)  # fmt: skip
_AS = re.compile(r"\bas\s+(?:\w+\s+){0,2}(?:is|are|was|were)\s+\w+\s+\w+\s+$", re.I)
# a source is named between the verb and the name: "Write the guide from X"
_SOURCE = re.compile(
    r"\b(?:from|against|per|like|by|using|following|follows|according|see|than|under|as|"
    r"(?:describ|defin|specif|list|nam|promis|demand|requir|giv|found|stat|set|laid|fix|agre)\w*\s+"
    r"(?:\w+\s+){0,2}(?:in|by|at|under|on)|(?:that|which|who|whom|what)\s+(?:the\s+)?$|(?:words|tone|"
    r"form|style|shape|format|spirit|letter|order|names|rules|limits|values|terms)\s+(?:of|in))\b",
    re.I)  # fmt: skip

# --- behind the name ----------------------------------------------------------------------------

_MADE_AFTER = re.compile(
    r"^(?:\(new\b|(?:must|should|shall|will|has to|needs? to)\s+(?:also\s+|then\s+)?"
    r"(?:describe|explain|list|name|contain|say|cover|show|document|record|exist|tell|be\s+"
    r"(?:written|there|created|complete|added))\b|(?:passes|lands)\b|"
    r"to\s+(?:record|log|note|keep|collect|write|hold|store|document|track|capture)\b|"
    r"for\s+(?:(?:the|your|a|an|all)\s+)?(?:log|notes?|record|journal|report|decisions?)\b|"
    r"—\s*new\b|,\s+one\s+page\b|,?\s*(?:which|that)\s+(?:you|this\s+prompt)\s+(?:will\s+)?"
    r"(?:writes?|creates?)\b|(?:is|are|gets?)\s+(?:created|written|added|new|committed)\b|exists?\b|"
    r"\W{0,3}\((?:create|write|make|you write|to be written)\b|\|\s*(?:new|creat|writ)\w*\b|"
    r"(?:has|with)\s+(?:an?|one|two|three|\d)\s+(?:\w+\s+)?(?:sections?|chapters?|pages?|entr(?:y|ies)|"
    r"headings?|paragraphs?)\b)", re.I)  # fmt: skip
# what an acceptance says of a document is what the prompt has to bring about
_MADE_AT_THE_END = re.compile(
    r"^(?:has|have|lists?|names?|covers?|contains?|describes?|explains?|documents?|shows?|says?|"
    r"records?|holds?|tells?|is(?!\s+(?:the|our|a|an|binding|frozen|fixed|followed|respected|kept|"
    r"unchanged|untouched|not\s+(?:touched|changed|edited)))|work(?:s|ed)?\b)\b", re.I)  # fmt: skip
_SHOWN_IN = re.compile(r"\b(?:is|are|gets?)\s+(?:\w+\s+)?(?:shown|documented|listed|described|"
                       r"explained|written)\s+(?:in|at|under)\s+(?:the\s+)?$", re.I)  # fmt: skip
_STEPS_IN = re.compile(r"\b(?:steps|commands|examples|instructions)\s+(?:in|of)\s+(?:the\s+)?$",
                       re.I)  # fmt: skip
_A_PLACE_IN = re.compile(r"^[”\"]*\s*[,(]?\s*(?:§|(?:sections?|chapters?|parts?|pages?|tables?|"
                         r"appendix|lines?|rows?)\s+(?:\d|[A-Z]\b|[IVX]+\b|[“\"]))",
                         re.I)  # fmt: skip
# "add X terms as tooltips", "leave X alone", "should list them already", "add the alarms in X to Y"
_LEANED_AFTER = re.compile(
    r"^(?:(?:terms?|entries|rules?|values?|names?|fields?|words|limits?|states?|columns?|cases)\b|"
    r"(?:alone|untouched|unchanged|as\s+(?:it|they)\s+(?:is|are|stands?))\b|[^.]{0,60}\balready\b|"
    r"(?:to|into)\s+§|(?:says|promises|demands|requires|states|defines|specifies|asks|prescribes|"
    r"calls for|sets|allows|forbids|wins|governs|applies|binds)\b)", re.I)  # fmt: skip

# --- what is no use of a document ---------------------------------------------------------------

# the software does it, when it runs, and with a file of its user
_AT_RUN_TIME = re.compile(
    r"\b(?:commands?|parsers?|tools?|servers?|services?|functions?|programs?|scripts?|pages?|"
    r"users?|customers?|gardeners?|importers?|exporters?|apps?|readers?|cli|tests?|endpoints?|api|"
    r"somebody|someone|clients?|workers?|jobs?)\s+(?:can\s+|may\s+|then\s+|also\s+|only\s+)?"
    r"(?:reads?|opens?|loads?|parses?|accepts?|takes?|returns?|gets?|sends?|uploads?|downloads?|"
    r"writes?|answers?|refuses?|rejects?|skips?|ignores?|shows?|prints?|makes?)\b[^.]*$|"
    r"\b(?:such as|for example|e\.g\.|for instance|(?:called|named) like)\W*$", re.I)  # fmt: skip
_NOT = re.compile(r"\b(?:not|never|don['’]t|without|no|nor)\s+"
                  r"(?:(?:to|yet|ever|a|an|any|another)\s+)*$", re.I)  # fmt: skip
_NONE_THERE = re.compile(r"\b(?:there\s+(?:is|are)|have|has|need|needs)\s+no\s+$", re.I)
_MADE_IN_A_TEST = re.compile(r"^/?te?mp/")
_READS_IT = re.compile(r"\b(?:read|open|consult|study|load|parse|see|from|follow|according to|"
                       r"cat|less|more|head|tail)\s+(?:(?:the|our|all of|§|and|,)\s*){0,4}$",
                       re.I)  # fmt: skip

# --- the parts of a prompt ----------------------------------------------------------------------

_WRITTEN = re.compile(r"\b(?:files?|paths?|scope lock|deliverables?|outputs?|touched|touch)\b")
_READ = re.compile(r"\b(?:read|sources?|references?|inputs?|existing|background|context files)\b")
_FORBIDS = re.compile(r"\b(?:not|never|forbidden|off limits|out of scope)\b")
_END = re.compile(r"\b(?:acceptance|definition of done|done|exit criteria|verif\w*|checklist|"
                  r"deliverables?|outputs?|evidence|documentation)\b")  # fmt: skip
# of a compact prompt the last words of its one paragraph: **Done when:** …
_ENDS_HERE = re.compile(r"(?:\*\*|__)(?:done when|done|acceptance|accept|verify|"
                        r"definition of done)\b[^*_]{0,30}(?:\*\*|__)[^*]*$|"
                        r"(?:^|[.;]\s)done when\b[^.]*$", re.I)  # fmt: skip
_SENTENCE = re.compile(r"(?<!e\.g)(?<!i\.e)(?<!\bvs)(?<!\betc)[.!?][\"'”’)*_`]*\s+"
                       r"(?=[A-Z§`*_\"“'(\[]|$)|;\s+")  # fmt: skip
_JOINS = re.compile(r"(?:§|\([^()]{0,80}\)|[,/&+\s]|\b(?:and|or|plus))+$")


class Context:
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


_FILE = re.compile(r"`[^`]{1,100}`|(?<![\w/.-])(?:[\w.-]+/)*[\w-][\w.-]*\."
                   r"(?:py|[jt]sx?|sql|ya?ml|json|toml|sh|go|rs|java|rb|html|css|csv|env)"
                   r"\b")  # fmt: skip


def _clause(text: str) -> str:
    """The last sentence of a text, with § for each file, without marks of emphasis and the
    quotes that open."""
    last = _SENTENCE.split(_FILE.sub("§", text[-FAR:]))[-1]
    return re.sub(r"[*_`]+", "", re.sub(r"[\"'`*_“‘(\[]+$", lambda m: "(" if "(" in m[0] else "",
                                       last)).strip("\"“ ") + " "  # fmt: skip


def makes(text: str) -> bool | None:
    """Whether the words before a name make what it names; None: they say not to."""
    clause = _clause(text)
    if _NONE_THERE.search(clause):
        return None
    joined = _JOINS.sub("", clause.rstrip("( ")).rstrip() + " "
    for said in dict.fromkeys((clause, joined) if "§" in clause else (clause,)):
        if len(said) > NEAR:  # what is said that far before it is about something else
            said = f"… {said[-NEAR:].partition(' ')[2]}"
        for way in (_DRAFT_OF, _DIRECT, _SAY_IN, _PUT_IN, _INTO, _WITH, _COMES):
            m = way.search(said)
            if not m:
                continue
            gap = m[0]
            if way is _INTO and m["to"].lower() == "to" and not _TAKE.search(gap):
                continue
            if way is not _DRAFT_OF and _SOURCE.search(gap if way is _DIRECT else (
                    m.groupdict().get("about") or "")):  # fmt: skip
                continue
            if _NOT.search(said[: m.start()] + re.match(r"[^\w]*", gap)[0]):
                return False if re.search(r"\b(?:to|into)\s+$", gap) else None
            return True
    return False


def how(context: Context, before: str, after: str, name: str) -> str:
    """How a line uses a document: `before` and `after` are the parts of it beside the name,
    with § for each name that came before."""
    at_the_end = bool(
        _END.search(context.part) or _ENDS_HERE.search(f"{context.above} {before}"))  # fmt: skip
    after = re.sub(r"^[`*_”\"')\]]*(?=\s|[|,(])\s*", "", after)
    item = ITEM.match(before)
    here = item[1] if item else before
    alone = not here.strip("`*_ |[")
    sentence = f"{context.above} {here}".lstrip()
    clause = _clause(sentence)
    if _MADE_IN_A_TEST.match(name):
        return NOT_SAID
    if "/" not in name and _AT_RUN_TIME.search(clause):
        return NOT_SAID  # what somebody gives the software when it runs
    reads = READS if _READS_IT.search(clause) or _READ.search(context.part) else LEANS
    if _A_PLACE_IN.match(after) or _LEANED_AFTER.match(after):
        return reads
    if re.search(r"\btest\s+-[a-z]\s+$", clause):
        return MAKES
    opens = alone or re.search(r"(?:^|[:,]|,? and|there is an?|a reader of)\s*$", clause, re.I)
    if _MADE_AFTER.match(after):
        return MAKES
    if at_the_end and (
            opens and (_MADE_AT_THE_END.match(after) or re.search(
                r"(?:there is an?|a reader of)\s*$", clause, re.I))
            or _SHOWN_IN.search(clause) or _STEPS_IN.search(clause)):  # fmt: skip
        return MAKES
    made = makes(sentence)
    if not made and made is not None and context.lead and (alone or not clause.strip()):
        made = makes(f"{context.lead} ")
        if not made and _READS_IT.search(re.sub(r"[:\s]+$", " ", _clause(context.lead))):
            return READS
    if _FORBIDS.search(context.part):
        return NOT_SAID if made else LEANS
    if made is None:
        return NOT_SAID
    if made:
        return MAKES
    if reads == LEANS and alone and (_WRITTEN.search(context.part) or at_the_end) or (
            reads == LEANS and _WRITTEN.search(context.part) and re.fullmatch(
                r"[\W§]*(?:[^:]*:)?[\W§]*", clause)):  # fmt: skip
        return MAKES
    return reads
