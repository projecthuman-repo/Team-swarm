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

from . import documents
from .acceptance import ids_in
from .markdown import heading, plain, words
from .model import ID, Named, Pack, Prompt, id_key
from .outline import PARTS
from .registry import Repository, own_of

WRITTEN = "written"  # layouts.FORM: a pack as somebody wrote it, in no form of the swarm
CHECKED = ("INV-", "ADR-")  # these are IDs wherever they stand
# the parts of a prompt, and the shared chapters, in which every ID is one
_BINDS = re.compile(r"\b(?:constraints?|invariants?|adrs?|decisions?|guardrails|requirements?|"
                    r"implements|in force|by id|ids|rules)\b")  # fmt: skip
# a number behind one of these is a place in a plan, a norm, a product or a ticket: no rule,
# unless a header says so
_NEVER = re.compile(
    r"^(?:PROMPT|PACK|PHASE|PART|STEP|TASK|STAGE|WEEK|DAY|SPRINT|WAVE|LANE|MILESTONE|EPIC|"
    r"FIG|FIGURE|TABLE|PAGE|SECTION|CHAPTER|APPENDIX|VERSION|RELEASE|REV|"
    r"ISSUE|TICKET|JIRA|GH|PR|MR|BUG|"
    r"RFC|IEEE|NIST(?:-SP)?|FIPS|ANSI|ECMA|ETSI|ITU|DIN|EN|OWASP|CWE|CVE|BCP|PEP|JEP|JSR|WCAG|"
    r"ISO(?:-\w+)?|IEC|SOC|PCI(?:-DSS)?|PTES|"
    r"(?:\w+-)?SHA\d?|MD|CRC|AES(?:-\w+)?|RSA(?:-\w+)?|ED|ECDSA(?:-P)?|ECDHE?|CHACHA\d*|"
    r"BLAKE\d?\w?|RS|ES|HS|PS|PKCS|BASE|UUID|ULID|TLS|SSL|HTTPS?|OAUTH|IPV|UTF|UCS|WINDOWS|"
    r"CP|KOI\d?|LATIN|ASCII|"
    r"CC(?:-\w+)*|APACHE|MIT|BSD|[AL]?GPL|MPL|EPL|EUPL|CDDL|BSL|SSPL|"
    r"USB|HDMI|ARM|AARCH|AMD|INT|UINT|FLOAT|MPEG|RJ|COVID|TOP|GMT|UTC|"
    r"PYTHON|NODE|JAVA|JDK|POSTGRES\w*|MYSQL|REDIS|OPENAPI|"
    r"LLAMA|QWEN|GEMMA|MISTRAL|PHI|GPT|CLAUDE|GEMINI|OPUS|SONNET|HAIKU|BERT|WHISPER|"
    r"Q\d|M|FY)-|^(?:P-(?:256|384|521)|H-26\d|X-509|S-3)$", re.I)  # fmt: skip
# and one behind these is a rule only where the text says so
_SELDOM = re.compile(r"^(?:[A-Z]|US|EU|UK)-")
_LETTERED = re.compile(r"\b(?:[A-Z][A-Z0-9]{0,15}-){1,4}\d{1,5}[a-z]\b")
_APART = re.compile(r"\b(ADR|INV)s?(?:[\u2010\u2011\u2013 \u00a0]?#|[ \u00a0\u2010\u2011\u2013])?"
                    r"(?=\d{1,5}[a-z]?\b)")  # fmt: skip
_ONE = r"(?:[A-Z][A-Z0-9]*-)+\d[\dA-Za-z.]*"
_MARKS = r"(?:[\s,/&\"'`*_()\[\]]|and|or|to)"
_NAMES = rf"(?:{_ONE}(?:{_MARKS}+{_ONE})*{_MARKS}*)?"
_BEFORE = re.compile(
    r"\b(?:decisions?|rules?|invariants?|constraints?|requirements?|principles?|polic(?:y|ies)|"
    r"guardrails?|controls?|implement\w*|satisf(?:y|ies)|enforc\w*|honou?rs?|violat\w*|uph[eo]lds?|"
    r"obeys?|respects?|per|fulfil\w*|traces? to|according to)\s+(?:the\s+|by\s+|of\s+)?"
    rf"[\"'`*_(\[]*{_NAMES}$", re.I)  # fmt: skip
_AFTER = re.compile(
    rf"^{_MARKS}*{_NAMES}(?:holds?|binds?|appl(?:y|ies)|says?|requires?|"
    r"forbids?|demands?|allows?|stands?|must hold|(?:is|are|stays?) (?:kept|binding|in force|"
    r"violated|enforced|respected|honou?red|satisfied))\b", re.I)  # fmt: skip
_IN_BRACKETS = (re.compile(rf"[(\[]{_MARKS}*{_NAMES}$"),
                re.compile(rf"^(?=[^(\[]*[)\]]){_MARKS}*{_NAMES}[.;:!?]?\W*$"))  # fmt: skip
# what a header says of an ID's state is no word of its meaning
_STATE = re.compile(
    r"(?:(?:was|is|are|as|already|still|now|here|all|the|in|from|by|of|this|and|with|see|first|"
    r"newly|packs?|prompts?|repo(?:sitory)?|phase|series|[a-z]*-?\d+[a-z]?|introduced|defined|"
    r"carried|inherited|forward|over|active|new|existing|unchanged|extended|amended|updated|"
    r"enforced|kept|binding|binds?|bound|appl(?:y|ies)|force|scope|accepted|proposed|draft|"
    r"pending|tb[ad]|todo|to be|written|assigned|n/?a|none|unknown|placeholder|reserved|above|"
    r"below|mandatory|critical|required|global|registry|header|earlier|previous|later|since|"
    r"invariants?|adrs?|decisions?|ids?|rules?|title|text|missing|open)\b\W*)+", re.I)  # fmt: skip


def meaning(title: str) -> str:
    """What the header says of an ID; "" when that is its state: `introduced here`, `TBD`."""
    said = plain(title).strip(" .;,()[]—–-?…")
    return "" if not re.search(r"[^\W\d_]", said) or _STATE.fullmatch(said) else title


@dataclass
class Series:
    """What the packs up to one of them know: key -> (ID, meaning, the pack, line, how)."""

    ids: dict[str, tuple[str, str, Pack, int, str]] = field(default_factory=dict)
    names: set[str] = field(default_factory=set)  # as they are written
    writes: list[str] = field(default_factory=list)  # documents their prompts write

    def take(self, pack: Pack) -> None:
        for how, kind in (("introduced", pack.adrs), ("introduced", pack.invariants),
                          ("in scope", pack.scope)):  # fmt: skip
            for name, (title, line) in kind.items():
                self.names.add(name)
                there = self.ids.get(id_key(name))
                if there is None or (meaning(title) and not there[1]):
                    self.ids[id_key(name)] = (name, meaning(title), pack, line, how)
        self.writes += documents.written(pack)


def series(packs: Iterable[Pack], last: Pack) -> Series:
    """The packs of the series up to `last`, which is among them. One without a program is a
    series of its own."""
    found = Series()
    for pack in packs:
        if pack is last or pack.program and pack.program == last.program:
            found.take(pack)
        if pack is last:
            break
    return found


# --- which of the names in a text are IDs ------------------------------------------------------


def spelled(line: str) -> list[str]:
    """Every name in a line that may be an ID; ADR 0042 and INV-050a are such too."""
    line = _APART.sub(r"\1-", line)
    return list(dict.fromkeys([*ids_in(line), *_LETTERED.findall(line)]))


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


def _binding(lines: list[str]) -> set[int]:
    """The lines, from 0, in the parts that say what binds."""
    binds, found = False, set()
    for i, line in enumerate(lines):
        name, sure = _begins(line)
        if name and _BINDS.search(name):
            binds = True
        elif sure:
            binds = False
        if binds:
            found.add(i)
    return found


def _places(pack: Pack, packs: Iterable[Pack]) -> Callable[[str], bool]:
    """Whether a name is that of a pack or a prompt, of these or of others in their series:
    LUMEN-04 beside the pack lumen-03, L8-02 beside the prompt L9-01. LUM-004 is neither."""
    exact, shapes = set(), []
    for one in {id(p): p for p in (*packs, pack)}.values():
        exact |= {one.name.upper(), *(p.number.upper() for p in one.prompts)}
    for name in {pack.name.upper(), *(p.number.upper() for p in pack.prompts)}:
        prefix, _, number = name.rpartition("-")
        if prefix and re.fullmatch(r"\d{1,3}", number):
            shape = re.sub(r"\d+", r"\\d+", re.escape(prefix))
            shapes.append(rf"{shape}-\d{{1,{len(number)}}}")
    shaped = re.compile("|".join(shapes) or r"(?!)")
    return lambda name: name in exact or bool(shaped.fullmatch(name))


def _sounds(line: str, name: str) -> bool:
    """Whether a sentence treats a name as a rule: `as decision D-107 says`, `(LUM-004)`."""
    line = _APART.sub(r"\1-", line)
    for m in re.finditer(rf"(?<![\w-]){re.escape(name)}(?![\w-])", line):
        before, after = line[: m.start()], line[m.end() :]
        if _BEFORE.search(before[-200:]) or _AFTER.match(after[:200]):
            return True
        if _IN_BRACKETS[0].search(before[-200:]) and _IN_BRACKETS[1].match(after):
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
        self._defined = {rule.id for rule in rules.values()}
        self._known = {*self.up_to.ids, *rules}
        self._family = {_prefix(n) for n in (*self.up_to.names, *self._defined)
                        if n in self.up_to.names or not _NEVER.match(n)} | set(CHECKED)  # fmt: skip
        self.first: dict[str, Named] = {}  # key -> the ID and its first line
        binding = _binding(pack.lines)
        family = set()
        for i in sorted(binding):
            family |= {_prefix(n) for n in spelled(pack.lines[i]) if self._may(n)}
        self._family |= {f for f in family if not _SELDOM.match(f)}
        for i, line in enumerate(pack.lines):
            for name in spelled(line):
                if id_key(name) in self.first:
                    continue
                if self.surely(name) or self._may(name) and (i in binding or _sounds(line, name)):
                    self.first[id_key(name)] = Named(name, i + 1)

    def _may(self, name: str) -> bool:
        return not self.place(name) and not _NEVER.match(name)

    def place(self, name: str) -> bool:
        exact = name in self.up_to.names or name in self._defined
        return not exact and self._place(name)

    def surely(self, name: str) -> bool:
        """Whether it is one wherever it stands."""
        if self.place(name):
            return False
        if id_key(name) in self._known or _prefix(name) in self._family:
            return True
        padded = re.search(r"-0\d+[a-z]?$", name)
        return bool(padded) and self._may(name) and not _SELDOM.match(name)

    def within(self, lines: Iterable[str]) -> list[str]:
        """The IDs these lines name, once each."""
        found: dict[str, str] = {}
        for line in lines:
            for name in spelled(line):
                key = id_key(name)
                if (key in self.first and not self.place(name)) or self.surely(name):
                    found.setdefault(key, name)
        return list(found.values())


def bind(pack: Pack, repository: Repository | None, packs: Iterable[Pack] = ()) -> None:
    """The IDs each prompt of a pack in no form of ours names are what binds it."""
    if pack.form != WRITTEN:
        return
    ids = Ids(pack, repository, packs)
    for prompt in pack.prompts:
        found: dict[str, Named] = {}
        for i in prompt.span:
            for name in ids.within([pack.lines[i]]):
                found.setdefault(id_key(name), Named(name, i + 1))
        prompt.constraints = list(found.values())


def everywhere(pack: Pack, repository: Repository | None,
               packs: Iterable[Pack] = ()) -> list[Named]:  # fmt: skip
    """Every ID the pack names, once, with its first line."""
    found = dict(Ids(pack, repository, packs).first)
    for prompt in pack.prompts:
        for named in prompt.constraints:
            found.setdefault(id_key(named.name), named)
    return sorted(found.values(), key=lambda n: n.line)


# --- who defines one ----------------------------------------------------------------------------


def stands(name: str, repository: Repository) -> list[str]:
    """Where the repository has an ID that it does not define in a form that is read."""
    if ID.fullmatch(name):
        return repository.holding(name)
    return repository.lines_with(name)


def where(name: str, pack: Pack, packs: Iterable[Pack], repository: Repository | None) -> str:
    """Who defines an ID, for `make pack-check`."""
    if repository and (rule := repository.rule(name)):
        return f"{rule.path}:{rule.line}"
    if own := series(packs, pack).ids.get(id_key(name)):
        _, said, holder, line, how = own
        whose = "the pack’s header" if holder is pack else f"the header of {holder.path}"
        return f"{whose}, line {line}: {how}{'' if said else ', not a word of what it says'}"
    return "nowhere"


def _absent(text: str, pack: Pack, packs: list[Pack], repository: Repository
            ) -> tuple[list[str], dict[str, list[str]], list[str]]:  # fmt: skip
    """Of the IDs in the text of a task that the repository does not define: (those that
    nobody does, those that it names elsewhere and where, those a header only names)."""
    ids = Ids(pack, repository, packs)
    nowhere, elsewhere, bare = [], {}, []
    for name in ids.within(text.splitlines()):
        own = ids.up_to.ids.get(id_key(name))
        if repository.rule(name) or own and own[1]:
            continue
        if places := stands(name, repository):
            elsewhere[name] = places[:3]
        elif own:
            bare.append(name)
        else:
            nowhere.append(name)
    return nowhere, elsewhere, bare


# --- documents ------------------------------------------------------------------------------


def absent(pack: Pack, packs: list[Pack], repository: Repository) -> list[Named]:
    """The documents the pack leans on and that nobody has: not the repository, no prompt of
    this pack or an earlier one writes them, and none is a pack or the file of a decision
    that this series brings."""
    up_to = series(packs, pack)
    files = [p.path.replace("\\", "/").rsplit("/", 1)[-1] for p in packs]
    found = []
    for document in documents.leaned_on(pack):
        own = own_of(documents.short(document.name))[0]
        brought = any(documents.same(document.name, there) for there in (*up_to.writes, *files))
        if not (brought or own and id_key(own) in up_to.ids
                or documents.holds(repository, document.name)):  # fmt: skip
            found.append(document)
    return found


def look(pack: Pack, packs: list[Pack], repository: Repository | None, said: list[str]) -> None:
    """The notes about one pack, or its problems with STRICT=1. `said`: the documents that
    were named already, for an earlier pack of the series."""
    if repository is None:
        return
    for document in absent(pack, packs, repository):
        if any(documents.same(document.name, other) for other in said):
            continue
        said.append(document.name)
        pack.doubt(document.line, f"the pack leans on {document.name}, and {repository.name} does "
                                  "not hold it")  # fmt: skip


# --- what the model is told ---------------------------------------------------------------------


def told(pack: Pack, prompt: Prompt, packs: list[Pack], repository: Repository) -> str:
    """For the task of a prompt: what its text names and nobody has. "": there is nothing."""
    text = "\n".join((prompt.title, prompt.text, prompt.shared, pack.context))
    nowhere, elsewhere, bare = _absent(text, pack, packs, repository)
    out = []
    if nowhere:
        it, means = ("them", "they mean") if len(nowhere) > 1 else ("it", "it means")
        out.append(
            f"The repository {repository.name} does not define {_listed(nowhere)}, and no header "
            f"up to this pack’s does. What the text above says of {it} is all that is known: "
            f"do not make up what {means}. If this prompt asks you to write {it} down, write what "
            "the text above says and no more.")  # fmt: skip
    if bare:
        it, means = ("them", "they mean") if len(bare) > 1 else ("it", "it means")
        out.append(
            f"A header of this series names {_listed(bare)} without a word of what {means}, and "
            f"{repository.name} has no text of {it}. Take what the text above says of {it}, and "
            f"do not make up what {means}.")  # fmt: skip
    for name, places in elsewhere.items():
        out.append(
            f"{repository.name} names `{name}` at {' and '.join(places)}, in no form that was "
            "understood as its definition. Read it there, and do not make up what it means."
        )
    here = [name for line in text.splitlines() for name in documents.named_in(line)]
    gone = [d.name for d in absent(pack, packs, repository)
            if any(documents.same(d.name, name) for name in here)
            or f" {words(d.name)} " in f" {words(text)} "]  # fmt: skip
    if gone:
        out.append(
            f"The repository {repository.name} does not hold {_listed(gone)}. Work from the text "
            "above, and do not make up what "
            f"{'these documents say' if len(gone) > 1 else 'this document says'}.")  # fmt: skip
    return "\n\n".join(out)


def _listed(names: list[str]) -> str:
    shown = [f"`{n}`" for n in names]
    return shown[0] if len(shown) == 1 else f"{', '.join(shown[:-1])} and {shown[-1]}"
