"""What the IDs in a pack are, and whether anybody defines them (lane B, row B10).

An ID is known when the repository defines it, when the header of its pack puts it in scope
or introduces it, or when an earlier pack of the same series does. One that is known nowhere
stops no pack that was written before there was a swarm: it is a note, and the task of each
prompt that has it in its text says that nothing defines it and that its meaning is not to be
made up. So it is with a document that the repository does not hold (documents.py). STRICT=1
refuses both, and what `make pack-write` drafts is always held to that.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any

from . import blocks, documents
from .acceptance import ids_in
from .entries import is_state
from .markdown import heading, plain, words
from .model import ID, Named, Pack, Prompt, id_key
from .outline import PARTS
from .registry import Repository, Rule, defined_in, own_of

WRITTEN = "written"  # layouts.FORM: a pack as somebody wrote it, in no form of the swarm
CHECKED = ("INV-", "ADR-")  # these are IDs wherever they stand
# the parts of a prompt, and the shared chapters, in which every ID is one
_BINDS = re.compile(r"\b(?:constraints?|invariants?|adrs?|decisions?|guardrails|requirements?|"
                    r"implements|in force|by id|ids|rules)\b|^(?:satisfies|traces? to|traceability|"
                    r"covers|enforces|upholds|respects|honou?rs|obeys|governed by|complies with|"
                    r"fulfils|refs?|must hold)$")  # fmt: skip
# a name with a zero in front is a rule of the house, whatever the letters mean elsewhere
_PADDED = re.compile(r"-0\d+[a-z]?$")
# a number behind one of these is a norm, a public catalogue or a date, wherever it stands
_NORM = re.compile(
    r"^(?:RFC|IEEE|NIST(?:-SP)?|FIPS|ANSI|ECMA|ETSI|ITU|DIN|ASTM|OWASP|CWE|CVE|GHSA|BCP|PEP|JEP|"
    r"JSR|WGS|EPSG|ICD|PSD|MT|CAMT|PACS|EURO|MQTT|VHF|UHF|PDF|BCRYPT|SCRYPT|ARGON\w*|IFRS|IAS|"
    r"SAE|SMPTE|VDE|VDI|LOINC|"
    r"WCAG|ISO(?:-\w+)?|IEC|SOC|PCI(?:-DSS)?|PTES|MIL(?:-\w+)?|GAMP|EIP|ERC|BIP|CAIP|NMEA|HIPAA|"
    r"GDPR|"
    r"DSGVO|CFR|ISBN|ISSN|EAN|UPC|GTIN|GS\d|ESP|STM|NRF|RTX|GTX|IMU|IMO|ITF|NFC|MAX|COM|CM|COVID|"
    r"GMT|UTC|UUID|ULID|OAUTH|"
    r"IPV|UTF|UCS|WINDOWS|RHEL|CUDA|GSM|LTE|GPRS|HMAC(?:-\w+)?|Q\d|FY)-", re.I)  # fmt: skip
# and of these nobody has a list of their own, be there a zero in front
_PUBLISHED = re.compile(r"^(?:CVE|CWE|GHSA|IEEE|NIST(?:-SP)?|FIPS|ANSI|ECMA|ETSI|ITU|DIN|ASTM|PEP|"
                        r"JEP|JSR|ISO(?:-\w+)?|IEC|ISBN|ISSN|EAN|UPC|GTIN|EIP|ERC|BIP|CAMT|PACS|ESP|STM)-",
                        re.I)  # fmt: skip
# a number behind one of these is a place in a plan, a ticket, a product or a cipher: no rule,
# unless it is an entry among the constraints or others of its kind are defined
_NEVER = re.compile(
    r"^(?:PROMPT|PACK|PHASE|PART|STEP|TASK|STAGE|WEEK|DAY|SPRINT|WAVE|LANE|MILESTONE|EPIC|"
    r"FIG|FIGURE|TABLE|PAGE|SECTION|CHAPTER|APPENDIX|VERSION|RELEASE|REV|"
    r"ISSUE|TICKET|JIRA|GH|PR|MR|BUG|EN|DO|SQL|GS|CODE|TOP|TLS|SSL|HTTPS?|M)-", re.I)  # fmt: skip
# nor behind one of these, if it has no zero in front: ES-256 and MIT-0 are none, ES-011 is one
_NEVER_PLAIN = re.compile(
    r"^(?:(?:\w+-)?SHA\d?|MD|CRC|AES(?:-\w+)?|RSA(?:-\w+)?|ED|ECDSA(?:-P)?|ECDHE?|CHACHA\d*|"
    r"BLAKE\d?\w?|RS|ES|HS|PS|PKCS|BASE|CP|KOI\d?|LATIN|ASCII|QR|"
    r"CC(?:-\w+)*|APACHE|MIT|BSD|[AL]?GPL|MPL|EPL|EUPL|CDDL|BSL|SSPL|"
    r"USB|HDMI|ARM|AARCH|AMD|INT|UINT|FLOAT|MPEG|MP|RJ|IP|CAT|SEV|PT|DB|DDR|PCIE|WIFI|NVME|"
    r"PYTHON|NODE|JAVA|JDK|POSTGRES\w*|MYSQL|REDIS|OPENAPI|DEBIAN|UBUNTU|ALPINE|IOS|ANDROID|"
    r"LLAMA|QWEN|GEMMA|MISTRAL|MIXTRAL|PHI|GPT|GLM|CLAUDE|GEMINI|OPUS|SONNET|HAIKU|BERT|WHISPER|"
    r"DEEPSEEK|KIMI|COMMAND|YOLO|SDXL|FLUX)-"
    r"|^(?:P-(?:256|384|521)|H-26\d|X-509|S-3|E-164)$", re.I)  # fmt: skip
# and one behind these is a rule only where the text says so
_SELDOM = re.compile(r"^(?:[A-CE-QS-Z]|US|EU|UK)-")  # D-12 and R-4: a decision and a rule
_LETTERED = re.compile(r"\b(?:(?:[A-Z][A-Z0-9]{0,15}-){1,4}\d{1,5}[a-z]|"
                       r"(?:[A-Z][A-Z0-9]{2,15}-){1,4}\d{1,5}[A-Z])\b")  # fmt: skip
_APART = re.compile(r"\b(ADR|INV)s?(?:[\u2010\u2011\u2013 \u00a0]?#|[ \u00a0\u2010\u2011\u2013_])?"
                    r"(?=\d{1,5}[a-z]?\b)")  # fmt: skip
# the hyphens of a word processor: SEC‑API‑9
_HYPHENS = re.compile(r"(?<=[A-Z0-9])[\u2010\u2011](?=[A-Z0-9])")
# INV-010–015, INV-010-015
_RANGE = re.compile(r"(?<![\w-])((?:[A-Z][A-Z0-9]{0,15}-){1,4})(\d{1,5})"
                    r"(?:\s?[\u2013\u2014\u2192]\s?|(?<=\d\d)-(?=\d\d)|\.\.\.?)"
                    r"(\d{1,5})(?![\w-]|\.\d)")  # fmt: skip
_ONE = r"(?:[A-Z][A-Z0-9]{0,15}-){1,5}\d[\dA-Za-z.]{0,9}(?![\w-])"
_MARKS = r"(?:[\s,;/&\"'`*_()\[\]]|\b(?:and|or|to)\b)"
_AN_ID = re.compile(rf"(?<![\w-]){_ONE}")
# the other IDs and the marks beside one: what comes before them, or after, is what tells
_ONLY_MARKS = re.compile(rf"{_MARKS}*")
_BETWEEN = re.compile(rf"{_MARKS}*(?:\([^()]{{1,200}}\){_MARKS}*)?")
_MARKS_LEFT = re.compile(rf"{_MARKS}+$")
_BEFORE = re.compile(
    r"\b(?:decisions?|rules?|invariants?|constraints?|requirements?|principles?|polic(?:y|ies)|"
    r"guardrails?|controls?|implement\w*|satisf(?:y|ies)|enforc\w*|honou?rs?|violat\w*|uph[eo]lds?|"
    r"obeys?|respects?|per|keep(?:s|ing)?(?: to)?|observ(?:e|es|ing)|under|fulfil\w*|see|"
    r"follow\w*|compl(?:y|ies|ying) with|break\w*|meets?|mind|(?:rules?|invariants?|decisions?|"
    r"adrs?|requirements?|constraints?|polic(?:y|ies))\s*(?:is|are|:)|"
    r"traces? to|according to)(?:\s+(?:the|by|of))?$", re.I)  # fmt: skip
_AFTER = re.compile(
    r"^(?:holds?|binds?|appl(?:y|ies)|says?|requires?|"
    r"forbids?|demands?|allows?|stands?|must hold|(?:is|are|stays?) (?:kept|binding|in force|"
    r"violated|enforced|respected|honou?red|satisfied)|settle[sd]?|decide[sd]?|puts? it|"
    r"(?:is|are) the (?:\w+\s+){0,2}(?:ones?|rules?|points?|threats?))\b", re.I)  # fmt: skip


def meaning(title: str) -> str:
    """What the header says of an ID; "" when that is its state: `introduced here`, `TBD`."""
    said = plain(title).strip(" .;,()[]—–-?…")
    return "" if not re.search(r"[^\W\d_]", said) or is_state(said) else title


@dataclass
class Series:
    """What the packs up to one of them know: key -> (ID, meaning, the pack, line, how)."""

    ids: dict[str, tuple[str, str, Pack, int, str]] = field(default_factory=dict)
    names: set[str] = field(default_factory=set)  # as they are written
    earlier: list[str] = field(default_factory=list)  # documents the packs before it write
    # what the text above the prompts, or beside them, says of an ID: a plan's own list of rules
    said: dict[str, tuple[str, str, Pack, int]] = field(default_factory=dict)
    # an ID that an earlier header explains otherwise: (ID, line, its words, whose, other words)
    otherwise: list[tuple[str, int, str, Pack, str]] = field(default_factory=list)

    def take(self, pack: Pack, last: bool = True) -> None:
        """`last`: the pack itself. What a later header says of an ID goes before the words of
        an earlier one."""
        for how, kind in (("introduced", pack.adrs), ("introduced", pack.invariants),
                          ("in scope", pack.scope)):  # fmt: skip
            for name, (title, line) in kind.items():
                self.names.add(name)
                there, said = self.ids.get(id_key(name)), meaning(title)
                own = there is not None and there[2] is pack
                if there and last and said and there[1] and not own:
                    if not _agree(said, there[1]):
                        self.otherwise.append((name, line, said, there[2], there[1]))
                    how = there[4] if there[4] == "introduced" else how
                if there is None or said and (not there[1] or not own):
                    self.ids[id_key(name)] = (name, said, pack, line, how)
        for name, (title, line) in _said(pack).items():
            if last or id_key(name) not in self.said:
                self.said[id_key(name)] = (name, title, pack, line)
        if not last:
            self.earlier += documents.written(pack)


_POINTS = re.compile(r"^\W*(?:see|as in|as per|per|from|in|cf\.?|must hold|holds?|applies|kept|"
                     r"checked|covered|done|tested|green)\b", re.I)  # fmt: skip


def _said(pack: Pack) -> dict[str, tuple[str, int]]:
    """ID -> (its words, the line) for each that the text outside of the prompts explains, in a
    form in which a document of the repository would."""
    if pack.form != WRITTEN:
        return {}
    if (kept := pack.memory.get("said")) is None:
        kept = pack.memory["said"] = {}
        inside = {i for p in pack.prompts for i in p.span} | set(pack.header)
        lines = ["" if i in inside else line for i, line in enumerate(pack.lines)]
        for rule, title in defined_in("\n".join(lines)) if any(map(ID.search, lines)) else ():
            title = plain(title).strip(" .|")
            if rule.id not in kept and len(re.findall(r"[^\W\d_]{2,}", title)) > 1 and not (
                    is_state(title) or _POINTS.match(title)):  # fmt: skip
                kept[rule.id] = (title, rule.line)
    return kept


def _agree(one: str, other: str) -> bool:
    """Whether two headers say the same of an ID, one of them perhaps in fewer words."""
    a, b = ({w.rstrip("s") for w in words(x).split() if len(w) > 2} for x in (one, other))
    less, more = sorted((a, b), key=len)
    return len(less & more) * 2 >= len(less)


def _kept(pack: Pack, what: str, on: tuple, make: Callable[[], Any]) -> Any:
    """What was worked out for a pack, as long as what it rests on is the same."""
    there = pack.memory.get(what)
    if there and len(there[0]) == len(on) and all(
            a is b or type(a) is frozenset and a == b
            for a, b in zip(there[0], on, strict=True)):  # fmt: skip
        return there[1]
    made = make()
    pack.memory[what] = (on, made)
    return made


def series(packs: Iterable[Pack], last: Pack) -> Series:
    """The packs of the series up to `last`, which is among them. One without a program is a
    series of its own."""
    before = []
    for pack in packs:
        if pack is last:
            break
        if pack.program and pack.program == last.program:
            before.append(pack)

    def make() -> Series:
        found = Series()
        for pack in before:
            found.take(pack, False)
        found.take(last)
        return found

    return _kept(last, "series", tuple(before), make)


# --- which of the names in a text are IDs ------------------------------------------------------


_MARKED = re.compile(r"(?<![A-Za-z0-9])_{1,2}(?=[A-Z])|(?<=[0-9a-z])_{1,2}(?![A-Za-z0-9])")
# INV-050, 051 and 052 hold
_SHORT = re.compile(r"\b((?:INV|ADR|[A-Z][A-Z0-9]{1,15})-)(\d{2,5})((?:\s*(?:/|,|&|,?\s*\band\b)\s*"
                    r"\d{2,5}(?![\w%.-]|\s*(?:%|ms|s|MB|GB|kB)\b)){1,40})")  # fmt: skip
# LOY-3, 4 and 5 hold; LOY-3, 4 seats and 5 piers are something else
_SHORTER = re.compile(r"\b([A-Z][A-Z0-9]{1,15}-)([1-9])"
                      r"((?:\s*(?:/|,|&|,?\s*\band\b)\s*[1-9](?!\d)){1,8})"
                      r"(?=\s*(?:[.;:)\]]|,(?!\s*\d)|$|(?:hold|apply|bind|are|must|say|stand|forbid|"
                      r"demand|require|stay|remain|as|from|for|in)\b))")  # fmt: skip
_LOWER = re.compile(r"(?<![\w/.`#:-])(?:inv|adr)-\d{1,5}(?![\w/-]|\.\w)")  # as somebody types it
_UNDER = re.compile(r"\b(?i:see|per|by|under|mind|rules?|decisions?|invariants?|constraints?|"
                    r"requirements?)\s+([A-Z][A-Z0-9]{1,15})_(\d{1,5})(?!\w)")  # fmt: skip


def _plainly(line: str) -> str:
    return _MARKED.sub(" ", _APART.sub(r"\1-", _HYPHENS.sub("-", line)))


@lru_cache(maxsize=65536)
def spelled(line: str) -> tuple[str, ...]:
    """Every name in a line that may be an ID; ADR 0042 and INV-050a are such too."""
    line = _plainly(line)
    line = re.sub(r"\b[A-Z]{2,5}/[A-Z]-\d+\b", " ", line)  # PDF/A-3
    line = _LOWER.sub(lambda m: m[0].upper(), line)
    more = [f"{m[1]}{n}" for m in _SHORT.finditer(line) for n in re.findall(r"\d+", m[3])
            if len(n) == len(m[2])]  # fmt: skip
    more += [f"{m[1]}{n}" for m in _SHORTER.finditer(line) for n in re.findall(r"\d", m[3])]
    more += [f"{m[1]}-{m[2]}" for m in _UNDER.finditer(line)]
    for m in _RANGE.finditer(line):
        low, high = int(m[2]), int(m[3])
        if (len(m[2]) == len(m[3]) or m[2][0] != "0") and low < high < low + 200:
            more += [f"{m[1]}{n:0{len(m[2])}d}" for n in range(low, high + 1)]
    more += [n for n in ID.findall(line) if _PADDED.search(n)]  # TLS-002, which TLS-1 is not
    return tuple(dict.fromkeys([*ids_in(line), *more, *_LETTERED.findall(line)]))


def _begins(line: str) -> tuple[str, bool]:
    """(the name of the part that begins in this line, whether it surely is one): a heading,
    a bold lead, a label. An ID in bold is an entry of the part."""
    if h := heading(line):
        return words(h[1]), True
    m = re.match(r"^(\s*(?:[-*+]|\d{1,3}[.)])\s+)?(\*\*|__)([^*_]{2,60}?)\2", line)
    if m and not ID.match(m[3].strip()):
        name = words(re.sub(r"\([^()]*\)|[:.]\s*$", "", m[3]))
        return words(m[3]), not m[1] or name in PARTS
    m = m or re.match(r"^\s{0,3}([A-Z][\w &/'’-]{2,40})\s*(?:\([^()]{0,40}\)\s*)?(?::|$)", line)
    if m and m.re.groups == 1:
        return words(m[1]), words(m[1]) in PARTS
    return "", False


def _binding(pack: Pack) -> set[int]:
    """The lines, from 0, in the parts that say what binds."""
    binds, found, code = False, set(), blocks.code_of(pack)
    for i, line in enumerate(pack.lines):
        if i in code:
            continue
        name, sure = _begins(line)
        if name and _BINDS.search(name) and (sure or len(name.split()) < 4):
            binds = True
        elif sure:
            binds = False
        if binds:
            found.add(i)
    return found


def _places(pack: Pack, packs: Iterable[Pack]) -> Callable[..., bool]:
    """Whether a name is that of a pack or a prompt, of these or of others in their series:
    LUMEN-04 beside the pack lumen-03, L8-02 beside the prompt L9-01. LUM-004 is neither, nor
    is LUMEN-12 in a list of constraints, where there are four packs."""
    exact, shapes = set(), []
    for one in {id(p): p for p in (*packs, pack)}.values():
        exact |= {one.name.upper(), *(p.number.upper() for p in one.prompts)}
    for name in [*(p.number.upper() for p in pack.prompts), pack.name.upper()]:
        prefix, _, number = name.rpartition("-")
        if prefix and re.fullmatch(r"\d{1,3}", number):
            shape = re.sub(r"\d+", r"\\d+", re.escape(prefix))
            shapes.append(rf"{shape}-\d{{1,{len(number)}}}")
    shaped = re.compile("|".join(shapes) or r"(?!)")
    own = re.compile(f"{re.escape(pack.program.upper())}-" if pack.program else r"(?!)")

    def is_place(name: str, binds: bool = False) -> bool:
        return name in exact or bool(shaped.fullmatch(name)) and not (binds and own.match(name))

    return is_place


@dataclass(frozen=True)
class _Spot:
    """An ID in a line, with the text on both sides of it and of the IDs it stands among."""

    before: str
    after: str
    opens: str  # the marks between those words and the ID
    closes: str


@lru_cache(maxsize=65536)
def _spots(line: str) -> dict[str, tuple[_Spot, ...]]:
    line = _plainly(line)
    found = [(m.start(), m.start() + len(m[0].rstrip("."))) for m in _AN_ID.finditer(line)]
    groups: list[list[tuple[int, int]]] = []
    for start, end in found:
        if groups and _BETWEEN.fullmatch(line, groups[-1][-1][1], start):
            groups[-1].append((start, end))
        else:
            groups.append([(start, end)])
    out: dict[str, list[_Spot]] = {}
    for group in groups:
        first, last = group[0][0], group[-1][1]
        head = line[max(first - 200, 0) : first]
        begins = first - len(head) + len(_MARKS_LEFT.sub("", head))
        ends = _ONLY_MARKS.match(line, last).end()
        before, after = line[max(begins - 200, 0) : begins], line[ends : ends + 200]
        for start, end in group:
            out.setdefault(line[start:end], []).append(_Spot(
                before, after, line[max(begins, start - 200) : start],
                line[end : min(ends, end + 200)]))  # fmt: skip
    return {name: tuple(spots) for name, spots in out.items()}


def _sounds(line: str, name: str) -> bool:
    """Whether a sentence treats a name as a rule: `as decision D-107 says`, `(LUM-004)`."""
    for spot in _spots(line).get(name, ()):
        if _BEFORE.search(spot.before) or _AFTER.match(spot.after):
            return True
        # in brackets, with other IDs at most: in those, and at the end of a sentence
        inside = re.search(r"[(\[]", spot.opens) and re.search(r"[)\]]", spot.closes)
        if inside and not name.startswith("T-") and re.fullmatch(
                r"\W*|[.;:!?,](?:\s.*)?", spot.after, re.S):  # fmt: skip
            return True
    return False


def _prefix(name: str) -> str:
    return name.rpartition("-")[0] + "-"


class Ids:
    """The IDs of one pack: which of the names in its text are some, by all that is known of
    them where the pack stands."""

    def __init__(self, pack: Pack, repository: Repository | None,
                 packs: Iterable[Pack] = ()) -> None:  # fmt: skip
        self.pack, self.repository = pack, repository
        self.up_to = series(packs or [pack], pack)
        self._place = _places(pack, packs)
        rules = repository.rules if repository else {}
        # with those that were defined when the pack was given: one that has gone is missed
        self._defined = {rule.id for rule in rules.values()} | (pack.defined or set())
        self._known = {*self.up_to.ids, *map(id_key, self._defined)}
        self._family = {_prefix(n) for n in (*self.up_to.names, *self._defined)
                        if n in self.up_to.names or not _NORM.match(n)} | set(CHECKED)  # fmt: skip
        self.first: dict[str, Named] = {}  # key -> the ID and its first line
        binding, self._code = _binding(pack), blocks.code_of(pack)
        family = set()
        for i in sorted(binding):
            line = pack.lines[i]
            family |= {_prefix(n) for n in spelled(line) if self._may(n, _begins_with(line, n))
                       and (_begins_with(line, n) or not _a_sample(line, n))}  # fmt: skip
        self._family |= {f for f in family if not _SELDOM.match(f)}
        # what the header says to every prompt, under a key that no reader knows
        says = {line.strip() for text in pack.says for line in text.splitlines()} - {""}
        head = [i for i in sorted(pack.header) if pack.raw[i].strip() in says]
        self.bound: dict[str, set[int]] = {}  # key -> the lines that treat it as a rule
        for i, line in [*((i, pack.raw[i]) for i in head), *enumerate(pack.lines)]:
            binds = i in binding or i in head
            for name in spelled(line):
                if i in self._code and not self._sure_in_code(name):
                    continue
                if not binds and _A_LABEL.match(name) and _begins_with(line, name):
                    continue
                entry = binds and _begins_with(line, name)
                rule = binds and self._may(name, entry) and (entry or self._kin(name) or not (
                    _SELDOM.match(name) or _a_sample(line, name))) or (
                    self._may(name) and _sounds(line, name))  # fmt: skip
                if rule:
                    self.bound.setdefault(id_key(name), set()).add(i)
                if id_key(name) not in self.first and (rule or self.surely(name) and (
                        self._kin(name) or not _a_sample(line, name))):  # fmt: skip
                    self.first[id_key(name)] = Named(name, i + 1)

    def _may(self, name: str, binds: bool = False) -> bool:
        """`binds`: it is an entry of a part that says what binds."""
        if self._place(name, binds) and not self._exact(name):
            return False
        return not _PUBLISHED.match(name) if binds else not _never(name)

    def _exact(self, name: str) -> bool:
        return name in self.up_to.names or name in self._defined

    def _sure_in_code(self, name: str) -> bool:
        """In a tree, a sample of data or a program only what is known is an ID."""
        return not self.place(name) and (id_key(name) in self._known or name.startswith(CHECKED))

    def place(self, name: str) -> bool:
        return not self._exact(name) and self._place(name)

    def surely(self, name: str) -> bool:
        """Whether it is one wherever it stands: a name in this shape is, unless it is known to
        be something else. A note too many costs a look, one too few a rule that is made up."""
        if self.place(name):
            return False
        if self._kin(name):
            return True
        return not _SELDOM.match(name) and not _never(name)

    def _kin(self, name: str) -> bool:
        """Whether it is known, or others of its kind are."""
        return id_key(name) in self._known or _prefix(name) in self._family

    def within(self, lines: Iterable[str]) -> list[str]:
        """The IDs these lines name, once each."""
        found: dict[str, str] = {}
        for line in lines:
            for name in spelled(line):
                if id_key(name) in self.first:
                    found.setdefault(id_key(name), name)
        return list(found.values())


# "the sample ticket is KFT-000123", "errors are ERR-001 and ERR-002", "flight LH-454"
_SAMPLE = re.compile(
    r"(?:(?<=[\w,(] )like|\b(?:samples?|examples?|e\.g\.?|for instance|such as|flights?|trains?|"
    r"seats?|tickets?|plates?|bookings?|boats?|vouchers?|coupons?|parcels?|shipments?|rooms?|"
    r"invoices?|orders?|accounts?|cars?|"
    r"(?:order|booking|invoice|serial|part|ticket|article|customer|member|item|"
    r"run)\s+(?:numbers?|no|"
    r"ids?)|numbers?|skus?|errors?|codes?|status|model|sensor|chip|board|engine|port|class|"
    r"signs?|hash(?:es)?|hardware:|"
    r"layers?|tiers?|priority|print|paper|valves?|machines?|"
    r"type))\b[\s.:]{0,3}(?:(?:is|are|no|nos|of|called|named|was|were)\b[\s.:]{0,3}){0,2}$",
    re.I)  # fmt: skip


def _a_sample(line: str, name: str) -> bool:
    """Whether a sentence shows a name as data of the software, or as a thing of the world."""
    return _prefix(name) in _samples(line) and not any(
        _BEFORE.search(s.before) for s in _spots(line).get(name, ()))  # fmt: skip


@lru_cache(maxsize=65536)
def _samples(line: str) -> set[str]:
    """The kinds of names that a line shows as data."""
    return {_prefix(name) for name, spots in _spots(line).items()
            if any(_SAMPLE.search(s.before) for s in spots)}  # fmt: skip


# - AC-01: an empty list answers 200. The prompt numbers its own criteria and cases
_A_LABEL = re.compile(r"(?:AC|TC|UC|DOD|DEL)-")


def _begins_with(line: str, name: str) -> bool:
    """`- LUM-12: …`, `**Constraints.** LUM-12 (…)`, `INV-001; SQL-004`: an entry, and no
    mention of a pack."""
    for spot in _spots(line).get(name, ()):
        # the ID behind another is one if only marks are between them
        before = spot.before + ("" if _AN_ID.search(spot.opens) else spot.opens)
        if _AN_ENTRY.fullmatch(before) and (
                re.match(r"[\s\"'`*_]*(?:[:(.;,—–]|-\s|$)", spot.closes + spot.after)):  # fmt: skip
            return True
    return False


_AN_ENTRY = re.compile(r"[\s>*+-]*(?:\d{1,3}[.)]\s+)?(?:(?:\*\*|__)?[A-Z][^.:]{2,40}[.:](?:\*\*|"
                       r"__)?\s*)?"
                       r"[\s\"'`*_(\[|]*")  # fmt: skip


def _never(name: str) -> bool:
    house = _PADDED.search(name) and not _PUBLISHED.match(name)  # GDPR-001: of our own list
    return bool(_NEVER.match(name) or not house and (
        _NORM.match(name) or _NEVER_PLAIN.match(name)))  # fmt: skip


def ids_of(pack: Pack, repository: Repository | None, packs: Iterable[Pack] = ()) -> Ids:
    packs = tuple(packs)
    on = (repository, *packs, frozenset(pack.defined or ()))
    return _kept(pack, "ids", on, lambda: Ids(pack, repository, packs))


def bind(pack: Pack, repository: Repository | None, packs: Iterable[Pack] = ()) -> None:
    """The IDs each prompt of a pack in no form of ours names are what binds it, and those that
    bind in the text that goes to every prompt, or to those of its phase."""
    if pack.form != WRITTEN:
        return
    ids = ids_of(pack, repository, packs)
    shared = [(i, line.strip(), ids.within([line])) for i, line in enumerate(pack.raw)
              if (i in pack.header or pack.places[i : i + 1] == ["shared"])]  # fmt: skip
    shared = [(i, line, names) for i, line, names in shared if names]
    for prompt in pack.prompts:
        found: dict[str, Named] = {}
        for i in prompt.span:
            for name in ids.within([pack.lines[i]]):
                found.setdefault(id_key(name), Named(name, i + 1))
        told = {x.strip() for text in (pack.context, prompt.shared) for x in text.splitlines()}
        for i, line, names in shared if told else ():
            for name in names:
                if i in ids.bound.get(id_key(name), ()) and line in told:
                    found.setdefault(id_key(name), Named(name, i + 1))
        prompt.constraints = list(found.values())


def everywhere(pack: Pack, repository: Repository | None,
               packs: Iterable[Pack] = ()) -> list[Named]:  # fmt: skip
    """Every ID the pack names, once, with its first line."""
    found = dict(ids_of(pack, repository, packs).first)
    for prompt in pack.prompts:
        for named in prompt.constraints:
            found.setdefault(id_key(named.name), named)
    return sorted(found.values(), key=lambda n: n.line)


# --- who defines one ----------------------------------------------------------------------------


def stands(name: str, repository: Repository) -> list[str]:
    """Where the repository has an ID that it does not define in a form that is read."""
    return list(dict.fromkeys([*(repository.holding(name) if ID.fullmatch(name) else ()),
                               *repository.standing(name)]))  # fmt: skip


def near(pack: Pack, prompt: Prompt | None = None) -> list[str]:
    """The documents a prompt names, or the text for all of them: where several define an ID,
    each for itself, one that is named here is meant."""
    span = prompt.span if prompt else range(0)
    named = [documents.short(one.name) for one in documents.mentions(pack)
             if (one.line - 1 in span) is bool(prompt) and "/" in one.name]  # fmt: skip
    return list(dict.fromkeys(named))


def rule_of(name: str, repository: Repository, pack: Pack, prompt: Prompt | None) -> Rule | None:
    rule = repository.rule(name)
    for some in (near(pack, prompt) if prompt else (), near(pack)) if rule and rule.also else ():
        if not (rule := repository.rule(name, some)) or not rule.also:
            break
    return rule


def where(name: str, pack: Pack, packs: Iterable[Pack], repository: Repository | None) -> str:
    """Who defines an ID, for `make pack-check`."""
    if repository and (rule := repository.rule(name)):
        return f"{rule.path}:{rule.line}"
    if own := series(packs, pack).ids.get(id_key(name)):
        _, said, holder, line, how = own
        whose = "the pack’s header" if holder is pack else f"the header of {holder.path}"
        if said or id_key(name) not in series(packs, pack).said:
            return f"{whose}, line {line}: {how}{'' if said else ', not a word of what it says'}"
    if own := series(packs, pack).said.get(id_key(name)):
        _, _, holder, line = own
        whose = "the pack’s own text" if holder is pack else f"the text of {holder.path}"
        return f"{whose}, line {line}"
    return "nowhere"


@dataclass
class Unknown:
    """Of the IDs in the text of a task those that the repository does not define."""

    nowhere: list[str] = field(default_factory=list)
    elsewhere: dict[str, list[str]] = field(default_factory=dict)  # and where it names them
    bare: list[str] = field(default_factory=list)  # a header only names them


def _unknown(prompt: Prompt, pack: Pack, packs: list[Pack], repository: Repository) -> Unknown:
    ids, found = ids_of(pack, repository, packs), Unknown()
    text = "\n".join((prompt.title, prompt.text, prompt.shared, pack.context))
    for name in ids.within(text.splitlines()):
        own = ids.up_to.ids.get(id_key(name))
        if repository.rule(name) or own and own[1] or id_key(name) in ids.up_to.said:
            continue
        if places := stands(name, repository):
            found.elsewhere[name] = places[:3]
        elif own:
            found.bare.append(name)
        else:
            found.nowhere.append(name)
    return found


# --- documents ------------------------------------------------------------------------------


def absent(pack: Pack, packs: list[Pack], repository: Repository) -> list[Named]:
    """The documents the pack leans on and that nobody has: not the repository, no prompt
    writes them before, in this pack or an earlier one, and none is a pack or the file of a
    decision that this series brings."""

    def make() -> list[Named]:
        up_to = series(packs, pack)
        files = [p.path.replace("\\", "/").rsplit("/", 1)[-1] for p in packs]
        brought, found = documents.Names([*up_to.earlier, *files]), []
        for document in documents.leaned_on(pack):
            own = own_of(documents.short(document.name))[0]
            if not (own and id_key(own) in up_to.ids or brought.has(document.name)
                    or documents.holds(repository, document.name)):  # fmt: skip
                found.append(document)
        return found

    return _kept(pack, "absent", (repository, *packs), make)


def look(pack: Pack, packs: list[Pack], repository: Repository | None,
         said: documents.Names) -> None:  # fmt: skip
    """The notes about one pack, or its problems with STRICT=1. `said`: the documents that
    were named already, for an earlier pack of the series."""
    for name, line, ours, whose, theirs in series(packs, pack).otherwise:
        pack.note(line, f"{name} is “{ours}” here and “{theirs}” in the header of {whose.path}: "
                        "this pack goes by its own words")  # fmt: skip
    if repository is None:
        return
    later = documents.Names(documents.written(pack))
    for document in absent(pack, packs, repository):
        if said.has(document.name):
            continue
        said.add(document.name)
        pack.doubt(document.line, f"the pack leans on {document.name}, and {repository.name} does "
                   "not hold it" + (": a later prompt of the pack writes it"
                                    if later.has(document.name) else ""))  # fmt: skip


# --- what the model is told ---------------------------------------------------------------------


def told(pack: Pack, prompt: Prompt, packs: list[Pack], repository: Repository) -> str:
    """For the task of a prompt: what its text names and nobody has. "": there is nothing."""
    found, out = _unknown(prompt, pack, packs, repository), []
    if found.nowhere:
        it, means = ("them", "they mean") if len(found.nowhere) > 1 else ("it", "it means")
        out.append(
            f"The repository {repository.name} does not define {_listed(found.nowhere)}, and no "
            f"header up to this pack’s does. What the text above says of {it} is all that is "
            f"known: do not make up what {means}.")  # fmt: skip
    if found.bare:
        it, means = ("them", "they mean") if len(found.bare) > 1 else ("it", "it means")
        out.append(
            f"A header of this series names {_listed(found.bare)} without a word of what {means}, "
            f"and {repository.name} has no text of {it}. Take what the text above says of {it}, "
            f"and do not make up what {means}.")  # fmt: skip
    if out:  # which of them a prompt decides, and which it only keeps, no reader tells surely
        one = "one of them" if len(found.nowhere) + len(found.bare) > 1 else "it"
        out[-1] += f" Only where that text asks you to decide {one} or to write {one} down, do so."
    for name, places in found.elsewhere.items():
        out.append(
            f"{repository.name} names `{name}` at {' and '.join(places)}, in no form that was "
            "understood as its definition. Read it there, and do not make up what it means."
        )
    gone = [d.name for d in _gone(pack, prompt, packs, repository)]
    if gone:
        many = len(gone) > 1
        out.append(
            f"The repository {repository.name} does not hold {_listed(gone)}. Work from the text "
            f"above, and do not make up what {'these documents say' if many else 'this says'}. "
            f"Where the text asks you to write {'one of them' if many else 'it'}, do that."
        )
    return "\n\n".join(out)


def _gone(pack: Pack, prompt: Prompt, packs: list[Pack], repository: Repository) -> list[Named]:
    """Of the documents nobody has those that are in the text of this prompt's task."""
    text = "\n".join((prompt.title, prompt.text, prompt.shared, pack.context))
    here = documents.Names(n for line in text.splitlines() for n in documents.named_in(line))
    said = f" {words(text)} "
    wrote = documents.Names(n.name for n in documents.writes(pack) if n.line <= prompt.span.stop)
    return [d for d in absent(pack, packs, repository) if (
        d.line - 1 in prompt.span or not wrote.has(d.name)) and (
        here.has(d.name) or f" {words(d.name)} " in said)]  # fmt: skip


def _listed(names: list[str]) -> str:
    shown = [f"`{n}`" for n in names]
    return shown[0] if len(shown) == 1 else f"{', '.join(shown[:-1])} and {shown[-1]}"
