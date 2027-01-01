"""What a prompt says of itself, in whatever words it was written (lane B, row B11).

A prompt of an older pack has headings, bold leads (`**Your task.** …`), labels, or parts in
capitals, often in one fenced block that is to be pasted. Here it is divided at these, and of
its parts five things are taken where they are there:

    files     that may be touched (places.py)
    stops     the conditions on which the work ends and a person is asked
    tests     and gates its acceptance names, as in every other pack (named.py, acceptance.py)
    commands  that verify it, to be compared with the repository's own checks (runs.py)
    done      the lines where it says when it is done

A part that is not there is no problem, and what a part says that nobody can check by a
machine stays in the task's text: the reviewer reads it.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, field

from . import named, places, runs
from .acceptance import acceptance, in_command, is_test, short
from .blocks import Line, said_by
from .markdown import ITEM, heading, plain, words
from .model import Named, Pack, Prompt
from .outline import PARTS

# --- what the name of a part says it holds ------------------------------------------------------

# words that only join the others: `Acceptance & verification commands that must pass`
_FILL = frozenset(
    "the a an all of for in by to on and or is are be must should will have has that this these "
    "those your you we it its every each list lists name names exact exactly named new added add "
    "write written required criteria criterion conditions condition definition means looks like "
    "when if green pass passes passing plan checklist commands command section final minimum how "
    "know before declaring complete completion merge merging finish finishing step steps quality "
    "unit integration e2e regression contract local locally self with prompt ship still stay stays "
    "what counts as only these following run running exist exists work first".split()
)
_ACCEPTS = frozenset(
    "acceptance accept accepted done dod gate gates test tests testing success exit "
    "ci checks".split()
)
_VERIFIES = frozenset(
    "verify verifies verified verifying verification validate validation prove proof check "
    "self-check".split()
)
_FILES = frozenset("file files path paths touch touches touched modify modified".split())
_FILL_FILES = frozenset(
    "the a only you we it may can will should could or and be to in of for that this these prompt "
    "allowed change changes changed create creates created creating edit edits edited write writes "
    "written update updated add added new modify modified touch touched expected scope lock repo "
    "repository list affected involved yours code main relevant here".split()
)
# what stands there is not touched, whatever part it is in
_CLOSED = re.compile(
    r"^(?:do not|don t|never|must not|you must not|may not|not to be)\b|\b(?:forbidden|off limits|"
    r"hands off|out of scope|not in scope|read only|leave alone|untouched|(?:must|may|do|should|"
    r"can) not|never|"
    r"non goals?)\b")  # fmt: skip
_ONLY_READ = re.compile(r"\b(?:existing|unchanged|reference|read)\b")
# "Do not edit anything outside": and then what may be edited
_OUTSIDE = re.compile(r"^(?:do not|don t|never|touch|change|edit|no)\b.*\b(?:outside|outside of|"
                      r"except|"
                      r"beyond|nothing but)$")  # fmt: skip
_STOPS = re.compile(
    r"^(?:hard |the )?(?:stop|stops|stopping|halt|pause|abort)(?: (?:work|here|the work|"
    r"conditions?|"
    r"criteria|rules?|points?|signs?|immediately|at once))*(?: and (?:ask|report|escalate|tell|"
    r"wait|"
    r"raise|say|confirm|check|come)\b.*| (?:if|when|whenever|before|as soon as|unless|on|"
    r"only)\b.*)?$|"
    r"^(?:ask|escalate|report|tell|confirm|check|come back|check back)\b.*\b(?:if|when|whenever|"
    r"unless)\b|^escalations?$|^(?:ask|escalate)(?: (?:me|us|first|a person|a human|the owner|"
    r"to))*$|"
    r"^(?:when|if) (?:to (?:stop|ask|escalate|halt|pause)|in doubt|(?:you (?:are|get) )?(?:blocked|"
    r"stuck)|(?:something|anything) is (?:unclear|missing))\b")  # fmt: skip
# the end of the work, and no reason to leave it: "stop when the pull request is open"
_ENDS = re.compile(
    r"\b(?:after|once|when|until|as soon as)\b.{0,60}\b(?:pr|pull request|merged?|checklist|prompt|"
    r"work|task|you|all tests|everything|acceptance|branch)\b.{0,30}\b(?:open(?:ed)?|merged|done|"
    r"finished|complete[ds]?|green|ready|up|pushed|reviewed|approved|met|"
    r"pass(?:es)?)\b", re.I)  # fmt: skip
# with one of these beside it a list of tests is no list of tests alone
_WIDER = {"acceptance", "done", "verification", "criteria", "commands", "run", "dod", "verify"}
_WHOLE = re.compile(r"\b(?:packs?|phases?|whole|overall|series|epic|milestone|release)\b")


def _only(said: list[str], keys: frozenset[str], fill: frozenset[str]) -> bool:
    return any(w in keys for w in said) and all(w in keys or w in fill for w in said)


def kinds_of(name: str) -> frozenset[str]:
    """What a part with this name holds: files, stops, accepts, verifies."""
    found, said = set(), name.split()
    if _OUTSIDE.search(name):
        return frozenset({"files"})
    if _STOPS.search(name) and not _ENDS.search(name):
        return frozenset({"stops"})
    if _CLOSED.search(name) or len(said) > 12:
        return frozenset()
    if re.match(
        r"^(?:you |we |it |this prompt )?(?:may|can) (?:only )?(?:touch|change|edit|"
        r"create|modify|"
        r"write)\b(?: (?:or|and|only|touch|change|edit|create|modify|write|these|"
        r"files?))*$",
        name,
    ):
        found.add("files")
    if name in ("in scope", "files in scope"):
        found.add("files")
    if _only(said, _FILES, _FILL_FILES) and (len(said) > 1 or name in ("files", "paths")) and (
            not _ONLY_READ.search(name)):  # fmt: skip
        found.add("files")
    if name == "scope lock":
        found.add("files")
    if _only(said, _VERIFIES, _FILL | _ACCEPTS) or name in _RUN or _BY_RUNNING.search(name):
        found |= {"accepts", "verifies"}
    elif _only(said, _ACCEPTS, _FILL) or re.match(r"^(?:ship|done|accepted|merge)\b.*\b(?:when|"
                                                  r"if)\b|"
                                                  r"^how .*\bjudged?\b|"
                                                  r"^judged by\b", name):  # fmt: skip
        found.add("accepts")
    return frozenset(found)


_RUN = {"run", "commands", "commands to run", "run these", "run these commands", "run and pass",
        "check your work", "run before you finish", "before you finish", "must pass"}  # fmt: skip
_BY_RUNNING = re.compile(r"^(?:verif\w+|check|validate|test|prove)\b.*\b(?:by running|with)$")


# --- where a part begins ------------------------------------------------------------------------


@dataclass
class Part:
    name: str  # in plain words: acceptance criteria
    at: int = 0
    kinds: frozenset[str] = frozenset()
    known: bool = False
    by: str = ""  # heading, capitals, lead, label
    rank: float = 9.0
    item: int = -1  # its indentation, where it is an item of a list
    lines: list[Line] = field(default_factory=list)


_LEADS_ON = re.compile(r" (?:if|when|only|by running|with)$")
_QUOTE = r"^(?P<lead>\s*(?:>\s?)*(?:(?:[-*+]|\d{1,2}[.)])\s+(?:\[[ xX]\]\s+)?)?)"
_LEAD = re.compile(_QUOTE + r"(?P<m>\*\*|__)(?P<name>[^*_\s](?:(?!(?P=m)).){0,118}?)(?P=m)\s*"
                   r"(?:\([^()]{0,80}\)\s*)?(?P<mark>[:.—–-]*)\s*(?P<rest>.*)$")  # fmt: skip
_SLANTED = re.compile(_QUOTE + r"(?P<m>[*_])(?P<name>[A-Z][\w &/'’-]{2,50})(?:(?P=m)\s*(?P<mark>:)|"
                      r"(?P<inner>[:.])(?P=m))\s*(?P<rest>.*)$")  # fmt: skip
_CAPITALS = re.compile(r"^\s{0,3}(?:>\s?)*(?P<name>[A-Z][A-Z0-9 /&'’-]{2,48}[A-Z0-9])\s*"
                       r"(?:\([^()]*\)\s*)?(?P<mark>[:—–-]?)(?:\s+(?P<rest>.*)|\s*)$")  # fmt: skip
_LABEL = re.compile(_QUOTE + r"(?P<name>[A-Z][\w /'’,&-]{2,72}?)\s*(?:\([^()]{0,60}\)\s*)?"
                    r":(?:\s+(?P<rest>\S.*))?$")  # fmt: skip
_BARE = re.compile(_QUOTE + r"(?P<name>(?:Done|Stop|STOP|Ship|Accepted|Ask|Escalate|"
                            r"Halt)(?: and \w+)? "
                   r"(?:when|if)|Only (?:touch|change|edit|modify)|(?:Touch|Change|Edit|"
                   r"Modify) only)"
                   r"\s+(?P<rest>\S.*)$")  # fmt: skip
# in the middle of a paragraph, as the one paragraph of a compact prompt has them
_WITHIN = re.compile(r"(?<=[.;:!?)”\"`])\s+(?=(?:\*\*|__)[A-Z][^*_]{1,60}(?:\*\*|__))|"
                     r"(?<=[.;!?)`])\s+(?=(?:Done "
                     r"when|Stop if|STOP if|Acceptance|Definition of done|Verify(?: with)?|Files)\b"
                     r"(?: [a-z`]|:))")  # fmt: skip


def _named(name: str) -> tuple[str, frozenset[str], bool]:
    """(the name in plain words, what it holds, whether it is the name of a part)."""
    said = words(re.sub(r"^\W*\d{1,3}(?:\.\d+)*[.)]?\s+|\([^()]*\)", " ", plain(name)))
    kinds = kinds_of(said)
    return said, kinds, bool(kinds) or said in PARTS or bool(_CLOSED.search(said))


def _begins(line: str) -> tuple[Part, str] | None:
    """(the part that begins in this line, what else stands in it)."""
    if h := heading(line):
        name, kinds, known = _named(h[1])
        return Part(name, 0, kinds, known, "heading", h[0] / 10), ""
    for pattern, by, rank in ((_LEAD, "lead", 3.0), (_SLANTED, "lead", 3.2),
                              (_CAPITALS, "capitals", 1.0),
                              (_BARE, "label", 4.0), (_LABEL, "label", 4.0)):  # fmt: skip
        if not (m := pattern.match(line)):
            continue
        name, kinds, known = _named(m["name"])
        rest = m["rest"] or ""
        mark = (m.groupdict().get("mark") or m.groupdict().get("inner") or "").strip("—–-")
        ended = bool(mark) or m["name"].rstrip()[-1:] in ".:?!" or not rest
        if pattern is _LEAD:
            good = ended or known and (m["mark"] or "files" in kinds or _LEADS_ON.search(name))
        elif pattern is _CAPITALS:
            size = len(name.split())
            good = known or not rest and size < 5 or bool(mark) and size < 4
            good = good and (bool(m["mark"]) or not rest)
            rank = 1.5 if m["mark"] else rank
        else:
            good = known or not rest and pattern is _LABEL
        if not name or not good:
            continue
        deep = -1
        if (lead := m.groupdict().get("lead") or "").strip(" >\t"):
            deep = len(lead) - len(lead.lstrip())
            if not known:
                return None  # 1. **Berths.** Write the list: an item of the part it is in
        if "stops" in kinds and re.search(r"\b(?:if|when|whenever|before|unless)\b \w", name):
            # **STOP if the quay is flooded.**
            rest = f"{plain(m['name']).rstrip(' .:')}{'' if not rest else ': '}{rest}"
        return Part(name, 0, kinds, known, by, rank + (deep >= 0) / 2, deep), rest
    return None


def _split(lines: Iterable[Line]) -> Iterable[Line]:
    """**Build.** … **Done when:** … in one line: a line for each part."""
    for line in lines:
        cuts, text = [0], line.text
        for m in _WITHIN.finditer(text) if line.code is None and len(text) <= 20_000 else ():
            in_ticks = text.count("`", 0, m.start()) % 2
            if not in_ticks and (begun := _begins(text[m.end() :])) and begun[0].known:
                cuts.append(m.end())
        for start, stop in zip(cuts, [*cuts[1:], len(line.text)], strict=True):
            yield Line(line.at, line.text[start:stop], line.code) if len(cuts) > 1 else line


def parts_of(pack: Pack, prompt: Prompt) -> list[Part]:
    """A prompt divided at its headings, leads and labels; the first part has no name."""
    return divided(pack.lines[prompt.span.start : prompt.span.stop], prompt.span.start + 1)


def _unquoted(text: list[str]) -> list[str]:
    """A quote that holds a code block is read like the text around it."""
    found, n = list(text), 0
    while n < len(text):
        end = n
        while end < len(text) and re.match(r" {0,3}>", text[end]):
            end += 1
        if end > n:
            plain_ = [re.sub(r"^ {0,3}> ?", "", line) for line in text[n:end]]
            if any(re.match(r" {0,3}(?:```|~~~)", line) for line in plain_):
                found[n:end] = plain_
        n = max(end, n + 1)
    return found


def divided(text: list[str], first: int) -> list[Part]:
    found = [Part("", first)]
    above: list[Part] = []  # the parts it is in
    gap = False
    for line in _split(said_by(_unquoted(text), first)):
        speaks = line.code is None and bool(line.text.strip())
        begun = _begins(line.text) if speaks else None
        now = found[-1]
        if begun is None:
            if speaks and now.item >= 0 and _leaves(now, line.text, gap):
                while above and above[-1].item >= 0:
                    above.pop()
                outer = above[-1] if above else Part("")  # - Tests: `a`, and then the next item
                found.append(
                    Part(outer.name, line.at, outer.kinds, outer.known, outer.by, outer.rank)
                )
            found[-1].lines.append(line)
            gap = line.code is None and not speaks
            continue
        gap = False
        part, rest = begun
        if part.by == "label" and part.kinds == {"accepts"} and "accepts" in now.kinds:
            now.lines.append(line)  # Tests: … in an acceptance is read there (named.py)
            continue
        part.at = line.at
        while above and above[-1].rank >= part.rank:
            above.pop()
        if not part.known and above:  # **Unit.** below ### Acceptance criteria
            part.kinds = above[-1].kinds
        above.append(part)
        if rest.strip():
            part.lines.append(Line(line.at, rest))
        found.append(part)
    return found


def _leaves(part: Part, text: str, gap: bool) -> bool:
    """Whether a line is no more of the item that a part is."""
    if not any(line.text.strip() for line in part.lines):
        part.item = -1  # - **Files:** and then the list, as deep as the label
        return False
    deep = len(text) - len(text.lstrip(" >"))
    return deep <= part.item and (bool(ITEM.match(text)) or gap)


# --- what is taken from them --------------------------------------------------------------------


def read(pack: Pack, prompt: Prompt) -> None:
    """The parts of an older pack's prompt, into the prompt. What is unclear is a doubt."""
    parts = parts_of(pack, prompt)
    prompt.files = _once(n for p in parts if "files" in p.kinds
                         for n in places.files(p.lines, p.by == "heading"))  # fmt: skip
    prompt.repository = prompt.repository or _repository(parts)
    accepts = [p for p in parts if "accepts" in p.kinds]
    shared = [p for p in _shared(pack, prompt) if not _WHOLE.search(p.name)]
    for_all = [p for p in shared if "accepts" in p.kinds]
    prompt.stops = _stops([*parts, *shared])
    done = [p for p in [*accepts, *for_all] if "verifies" not in p.kinds]
    prompt.done = list(dict.fromkeys(p.at for p in done))
    prompt.commands, prompt.left = [], {}
    for part in [*accepts, *(p for p in for_all if "verifies" in p.kinds)]:
        for command, why in runs.commands(part, "verifies" in part.kinds):
            prompt.commands.append(command)
            if why:
                prompt.left[command.name] = why
    prompt.commands = _once(prompt.commands)
    shadow = Pack(path=pack.path, form=pack.form, gates=pack.gates)
    tests: list[Named] = []
    gates: list[Named] = []
    for part in accepts:
        lines = [(line.at - 1, line.text) for line in part.lines if line.code is None]
        said = set(part.name.split())
        what = "tests" if said & {"test", "tests"} and not said & _WIDER else ""
        of_gates = said & {"gate", "gates", "ci"} or said >= {"required", "checks"}
        if of_gates and not said & (_WIDER | {"exit", "test", "tests"}):
            what = "gates"
        found = named.take(lines, what, [g.name for g in pack.gates])
        t, g = acceptance(found.rest, shadow)
        tests += found.tests + t
        gates += found.gates + g
        for one in found.unclear:
            pack.doubt(one.line, f"prompt {prompt.number}: is `{one.name}` a test or a gate? It is "
                                 "not looked for")  # fmt: skip
    prompt.tests = _once(tests)
    prompt.gates = _once(gates)
    known = {g.name for g in prompt.gates}  # CI gates: `go vet`
    prompt.commands = [c for c in prompt.commands if c.name not in known]
    for problem in shadow.problems:
        pack.doubt(problem.line, f"prompt {prompt.number}: {problem.message}")
    pack.notes += shadow.notes
    there = {t.name for t in prompt.tests}
    for command in prompt.commands:
        if command.name not in prompt.left:
            prompt.tests += [Named(name, command.line) for name in in_command(command.name)
                             if is_test(name) and name not in there]  # fmt: skip
            there = {t.name for t in prompt.tests}


def _shared(pack: Pack, prompt: Prompt) -> list[Part]:
    """The parts of the text that goes to this prompt and to others."""
    told = {line.strip() for text in (pack.context, prompt.shared) for line in text.splitlines()}
    found: list[Part] = []
    for span in pack.shared:
        lines = pack.lines[span.start : span.stop]
        if any(line.strip() and line.strip() in told for line in lines):
            found += divided(lines, span.start + 1)
    return found


def _once(names: Iterable[Named]) -> list[Named]:
    return list({n.name: n for n in reversed(list(names))}.values())[::-1]


def _repository(parts: list[Part]) -> str:
    """`REPO: tern` in capitals or as a label."""
    for part in parts:
        if part.name in ("repo", "repository", "target repo", "target repository") and part.lines:
            text = plain(part.lines[0].text).split(" (")[0].strip().rstrip(".")
            m = re.fullmatch(r"(?:https?://[^/\s]+/|git@[^:\s]+:)?([\w.-]+(?:/[\w.-]+)?)", text)
            if m and not re.match(
                r"(?i)(?:this|the|our|same|n/a|none|tbd|existing|current|"
                r"single|new|"
                r"mono-?repo(?:sitory)?)\b",
                m[1],
            ):
                return re.sub(r"\.git$", "", m[1])
    return ""


# --- when to stop -------------------------------------------------------------------------------

_PERSON = (r"(?:me|us|a (?:person|human|maintainer|reviewer)|the (?:owner|author|team|lead|"
           r"operator|"
           r"user|maintainers?)|somebody|someone|[A-Z]\w+)")  # fmt: skip
# a sentence that says so in a part with another name
_SAYS_STOP = re.compile(
    rf"\bSTOP\b|\b(?:[Ss]top|[Hh]alt|[Pp]ause)\b(?:\s+(?:work|here|at once|immediately))?\s*(?:,|"
    rf"and|—|–|-|then)"
    rf"\s*(?:ask|report|tell|confirm|escalate|wait|say|raise)\b|\b(?:[Aa]sk|[Ee]scalate to|"
    rf"[Cc]heck with|"
    rf"[Cc]onfirm with|[Rr]eport to|[Tt]ell)\s+{_PERSON}\b")  # fmt: skip
_WHEN = re.compile(
    r"\b(?:if|when|whenever|unless|as soon as|in case|should)\b|"
    r"\bSTOP before\b",
    re.I,
)
_SENTENCE = re.compile(r"(?<=[.!?])[*_\"”)]*\s+(?=[\"“(*_`A-Z])")


def _stops(parts: list[Part]) -> list[Named]:
    found: list[Named] = []
    for part in parts:
        if "stops" in part.kinds:
            found += _conditions(part)
        elif part.kinds - {"files"} or not _CLOSED.match(part.name):
            found += _said_to_stop(part)
    kept: dict[str, Named] = {}
    for one in found:
        key = words(one.name)
        says = re.search(r"\w", one.name) and key not in ("none", "n a", "")
        if says and not _ENDS.search(one.name):
            kept.setdefault(key, one)
    return list(kept.values())


def _conditions(part: Part) -> list[Named]:
    """The items of a list with what stands below each, the rows of a table, or the paragraphs
    of a text. Below a label or a lead only its list, or its first paragraph."""
    found: list[Named] = []
    fresh, listed, rows = True, False, 0
    for line in part.lines:
        text = re.sub(r"^\s*>\s?", "", line.text)
        if line.code is not None or not text.strip() or re.fullmatch(r"\s*[-*_=]{3,}\s*", text):
            fresh = True
            continue
        item = ITEM.match(text)
        deep = len(text) - len(text.lstrip())
        if text.lstrip()[0] == "|":
            cells = [c.strip() for c in text.strip().strip("|").split("|")]
            rows += 1
            if rows > 2 and any(cells):
                found.append(Named(" — ".join(c for c in cells if c), line.at))
            fresh = True
            continue
        if part.by != "heading" and fresh and found and not item and deep < 2:
            break
        if item and deep < 2:
            listed = True
            found.append(Named(item[1].strip(), line.at))
        elif fresh and not (listed and deep >= 2) or not found:
            if listed and part.by != "heading":
                break
            found.append(Named(item[1].strip() if item else text.strip(), line.at))
        else:
            joined = "; " if item and not re.search(r"[:,;—–]$", found[-1].name) else " "
            more = item[1].strip() if item else text.strip()
            found[-1] = Named(f"{found[-1].name}{joined}{more}", found[-1].line)
        fresh = False
    lead = [f for f in found if re.search(r":[*_]*$", f.name)]  # "Any of these:" opens the list
    return [f for f in found if f not in lead or len(found) == len(lead)]


def _said_to_stop(part: Part) -> Iterable[Named]:
    text, at = "", 0
    units: list[tuple[str, int]] = []
    for line in part.lines:
        if line.code is not None or not line.text.strip() or ITEM.match(line.text):
            units.append((text, at))
            text, at = "", 0
            if line.code is not None or not line.text.strip():
                continue
        m = ITEM.match(line.text)
        text = f"{text} {m[1] if m else line.text.strip()}".strip()
        at = at or line.at
    for said, where in [*units, (text, at)]:
        for one in _SENTENCE.split(said):
            if _SAYS_STOP.search(one) and _WHEN.search(one) and not re.search(
                    r"\b(?:not|never|no need to|without)\s+(?:to\s+)?(?:stop|STOP|ask|halt|"
                    r"pause)", one):  # fmt: skip
                yield Named(one.strip(" *_"), where)


__all__ = ["Line", "Part", "kinds_of", "parts_of", "read", "short"]
