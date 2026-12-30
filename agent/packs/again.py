"""The second look, at a pack and at the registries: it only adds (conventions/packs.md).

The forms read, and the last look (agent.packs.leftover) names what they left. This one comes
after both and changes nothing they found: no test, gate, engine or rule, no problem and no
note. It says what else may be lost, and puts a few words behind what the reader said. What a
list would give in other words it does not work out: it asks the reader itself.
"""

from __future__ import annotations

import re
from dataclasses import replace

from ingest.engine_route import LOCAL

from . import leftover
from .acceptance import _labels, acceptance, ids_in, reads_label, short
from .forms import _ROW
from .markdown import BRACKETS, CODE, FENCE, blocks, fences
from .model import ID, Named, Pack, Problem, Prompt, id_key
from .registry import _BUT, _INDEX, MAX_LINE, Repository, Rule, _ours, _says, _title, own_of, words

USUAL = ("lint", "unit", "types", "typecheck", "format", "contract", "e2e", "integration", "smoke",
         "fast", "full")  # fmt: skip
# a message of the reader about one name as a gate: is `x` a gate? …, x stands … and is not read …
_ABOUT = re.compile(
    r"(?:is )?(.+?) (?:a gate\?|(?:stands in the acceptance and )?is not read as a (?:gate|test):)"
    r"|not a gate's name: (.+) \(one of|“(.+)”: name the gates,", re.S)  # fmt: skip
_ENDS = ("name it behind `CI gates:`", "ends the list of gates")
_SPELLED = re.compile(r"`([^`\n]+)`|[\w-]+")
# where an entry of a list begins, the names it begins with, and what joins one more to them and
# is no comma: `lint`/`unit`, `lint` gate then the `unit` gate. In a text as _flat() leaves it
_BEGINS = re.compile(r"^|[,;·\n]|\band\b", re.I)
_FIRST = re.compile(r"\s*(?:the\s+)?(?:`+[x\n]+`+\s*)+", re.I)
_FILL = r"(?:\b(?:the|gates?|checks?|jobs?|stages?|and|or)\b|[^\w`,;.:=()/+&|\\—–→-])*"
_JOIN = re.compile(rf"{_FILL}(?P<by>[/+&|]{{1,2}}|(?:then|plus|with|as +well +as)\b){_FILL}"
                   r"(?P<name>`+[x\n]+`+)", re.I)  # fmt: skip
# what stands before the first word of a line: marks of lists, quotes and bold, a number, a box
_MARKS = re.compile(
    r"(?:\[!\w{1,20}\]|[^\w~]|\d{1,3}(?:\.\d{1,3}){0,3}[.)]?\s|[a-zA-Z][.)]\s|[xX]\]|_)*"
)
_PLAIN_MARKS = re.compile(r"(?:[^\w~]|\d{1,3}[.)]\s|[xX]\]|_)*")
# Engine: …, Note: Engine (required): …, Tool for this prompt — …; and behind a stop in the line
_SETS = re.compile(
    r"(?:^(?:(?:\w{1,20}\s){0,2}\w{1,20}(?:[*_]*:[*_]*\s*|[*_]{1,3}\s+))?|(?<=[.!;,·|*(\[—–]\s)|(?<=[(\[]))"
    rf"[*_`\"]{{0,3}}{leftover._KEY}[*_`\"]{{0,3}}"
    rf"(?:\s*{BRACKETS.pattern}|\s*\[[^\[\]]*\]|\s+for\s[^:：|—–]{{1,60}}?)?[*_`]{{0,3}}"
    r"(?:\s*(?:[:：=→|]|->|[—–])|\s-(?=\s))", re.I)  # fmt: skip
_WRAPS = re.compile(r"\s*[a-z`\"“(]")
_SPAN = re.compile(r"[^\w`]*(`+)[^`]+\1[^\w`]*")
_TWO = re.compile(r"\b(local|claude|codex)/(?=(?:local|claude|codex)\b)")
_ENGINE = re.compile(  # and not the name of a file or a directory
    r"(?<![\w.-])(?<!\w/)(?:this machine|local(?:ly)?|claude|codex)(?!\w|\.\w)"
)
FEW = 8  # words behind `Engine:` in which it is looked for
_BLANKS = re.compile(r"(?<=\S)[ \t]{50,}")  # one says as much, and is read faster

# a line of an acceptance -> the first of its paragraph or item: the messages have that line
Lines = dict[int, int]
Told = dict[int, set[str]]  # such a first line -> the names the messages with it are about


def look(pack: Pack) -> None:
    """What a pack says of engines and gates and nobody read."""
    _engines(pack)
    hints: dict[tuple[int, str], str] = {}
    lines: Lines = {}
    for asked in pack.prompts:
        prompt = replace(asked, accept=[(i, _BLANKS.sub(" ", line)) for i, line in asked.accept])
        first = {i + 1: block.marks[0][1] + 1
                 for block in blocks(prompt.accept) for _, i in block.marks}  # fmt: skip
        told = _told(pack, first)
        hints |= _if_no_gate(pack, prompt, first)
        hints |= _joined(pack, prompt, first, told)
        _beside(pack, prompt, first, told)
        lines |= first
    for found in (pack.problems, pack.notes):
        found[:] = dict.fromkeys(
            replace(one, message=one.message + (
                hints.get((lines.get(one.line, 0), _subject(one.message)), "")
                if one.message.endswith(_ENDS) else _if_no_setting(pack, one)))
            for one in found)  # fmt: skip


# --- gates ----------------------------------------------------------------------------------


def _subject(message: str) -> str:
    """The name a message about a gate is about, or ""."""
    m = _ABOUT.match(message)
    return (m[1] or m[2] or m[3]).strip("`") if m else ""


def _told(pack: Pack, first: Lines) -> Told:
    told: Told = {}
    for one in (*pack.problems, *pack.notes):
        if one.line in first and (name := _subject(one.message).lower()):
            told.setdefault(first[one.line], set()).update((name, *re.findall(r"[\w-]+", name)))
    return told


def _flat(text: str) -> str:
    """A text with x for what stands in backticks and a blank for a mark of emphasis: every
    letter stays in its place."""
    text = CODE.sub(lambda m: m[1] + re.sub(r"[^\n]", "x", m[2]) + m[1], text)
    return re.sub(r"\*|(?<![^\W_])_|_(?![^\W_])", " ", text)


def _joined(pack: Pack, prompt: Prompt, first: Lines, told: Told) -> dict[tuple[int, str], str]:
    """Gates that would be read with a comma before them: the reader is asked once more, with
    commas. -> more words for the messages about those that it has named"""
    lines, joined = dict(prompt.accept), []
    for block in blocks(prompt.accept, starts=reads_label):
        flat = BRACKETS.sub(lambda m: re.sub(r"[^\n]", " ", m[0]), _flat(block.text))
        if block.kind == "row":
            flat = flat.replace("\\|", " /").replace("|", ";")
        text, joins = list(block.text), {}
        for begins in (*_BEGINS.finditer(flat), *_labels(block.text)):
            m = _FIRST.match(flat, begins.end())
            while m and (m := _JOIN.match(flat, m.end())) and m.start("by") not in joins:
                joins[m.start("by")] = m
                text[slice(*m.span("by"))] = f"{',':{len(m['by'])}}"
        if joins and block.kind != "heading":
            joined += [(block, m) for _, m in sorted(joins.items())]
            for (_, i), old, new in zip(block.marks, block.text.split("\n"),
                                        "".join(text).split("\n"), strict=True):  # fmt: skip
                lines[i] = lines[i].rstrip().removesuffix(old) + new
    if not joined:
        return {}
    alone = Pack(pack.path, pack.form, gates=pack.gates)
    now = {gate.name: gate.line for gate in acceptance(lines.items(), alone)[1]}
    read = {one.name for one in (*prompt.gates, *prompt.tests)}
    hints: dict[tuple[int, str], str] = {}
    places: dict[tuple[int, str], list[str]] = {}
    for block, m in joined:
        name = block.text[slice(*m.span("name"))].strip("` \n")
        if name in read or not block.marks[0][1] < now.get(name, 0) <= block.marks[-1][1] + 1:
            continue
        line = block.line(m.start("name"))
        if name.lower() in told.get(first[line], ()):
            hints[first[line], name] = ", with a comma before it"
        else:
            places.setdefault((line, block.text[slice(*m.span("by"))]), []).append(f"`{name}`")
    for (line, by), names in places.items():
        pack.problem(line, f"{', '.join(dict.fromkeys(names))}: joined to a gate by “{by}” and "
                           "not read. Write a comma between the gates (what only explains one "
                           "stands in brackets behind it)")  # fmt: skip
    return hints


def _beside(pack: Pack, prompt: Prompt, first: Lines, told: Told) -> None:
    """Names of gates without backticks: right beside the word gate, or behind `gates` up to
    the full stop."""
    own = {gate.name.lower(): gate.name for gate in pack.gates}
    names = {*USUAL, *own}
    known = "|".join(map(re.escape, sorted(names, key=len, reverse=True)))
    tokens = re.compile(
        rf"(?P<name>(?<![\w-])(?:{known})(?!\w|-(?!gate)))|(?P<gate>\bgates?\b)"
        r"|(?P<stop>\.(?=\s|$))|\b(?!(?:and|or)\b)\w[\w-]*", re.I)  # fmt: skip
    read = {gate.name.lower() for gate in prompt.gates}
    for block in blocks(prompt.accept, starts=reads_label):
        before: list[re.Match] = []
        found: list[re.Match] = []
        beside = behind = False
        for m in tokens.finditer(_flat(block.text)):
            if m["name"]:
                (found if beside or behind else before).append(m)
                continue
            if m["gate"]:
                found += before
            beside, behind = bool(m["gate"]), not m["stop"] and (behind or m[0].lower() == "gates")
            before = []
        said = read | told.get(first[block.marks[0][1] + 1], set())
        lost = {m[0].lower(): m for m in reversed(found) if m[0].lower() not in said}
        if lost:
            start = min(m.start() for m in lost.values())
            spelled = ", ".join(own.get(name, name) for name in sorted(lost))
            pack.note(block.line(start), f"{spelled} beside the word gate, without backticks: not "
                      "read. A gate that has to pass stands in backticks behind "
                      "`CI gates:`")  # fmt: skip


def _if_no_gate(pack: Pack, prompt: Prompt, first: Lines) -> dict[tuple[int, str], str]:
    """(line, name) of a message -> how to write the name when it is no gate. The reader is
    asked whether it takes it for none then. One that the header lists is a gate."""
    sure = {gate.name.lower() for gate in pack.gates}
    asked = {(first[one.line], name) for one in (*pack.problems, *pack.notes)
             if one.line in first and one.message.endswith(_ENDS)
             and (name := _subject(one.message)).lower() not in sure}  # fmt: skip
    hints: dict[tuple[int, str], str] = {}
    for word, hint in (("", "say it in a sentence, without backticks"),
                       ("the word ", "without backticks, and as “the word {}”")):  # fmt: skip
        lines, tried = [], set()
        for i, line in prompt.accept:
            parts, end = [], 0
            for m in _SPELLED.finditer(line):
                one = (first.get(i + 1, 0), (m[1] or m[0]).strip())
                if one in asked and one not in hints and (m[1] or word):
                    parts += [line[end : m.start()], word, one[1]]
                    end = m.end()
                    tried.add(one)
            lines.append((i, "".join([*parts, line[end:]])))
        if tried:
            probe = replace(pack, problems=[], notes=[])
            tests, gates = acceptance(lines, probe)
            leftover._acceptance(probe, replace(prompt, accept=lines, tests=tests, gates=gates))
            still, read = _told(probe, first), {gate.name for gate in gates}
            hints |= {(at, name): f" (if it is no gate: {hint.format(name)})" for at, name in tried
                      if name not in read and name.lower() not in still.get(at, ())}  # fmt: skip
    return hints


# --- the engine -----------------------------------------------------------------------------


def _after(marks: re.Pattern, line: str) -> int:
    m = marks.match(line)
    return m.end() if m else 0


def _engines(pack: Pack) -> None:
    """A line that sets an engine in other words than are read, and not the one that holds."""
    skip = pack.settings | leftover._headers(replace(pack, problems=[], notes=[]))
    text, lines = leftover._text_lines(pack), pack.lines
    told = {one.line - 1 for one in (*pack.problems, *pack.notes)
            if one.message.startswith("the engine “")}  # fmt: skip
    opens: dict[int, int] = {}  # a line in a fence -> the first of the fence, also in a prompt's
    for span in (range(len(lines)), *(prompt.span for prompt in pack.prompts)):
        for start, last in fences(lines[span.start : span.stop]):
            at = range(span.start + start, span.start + last + 1)
            opens.update(dict.fromkeys(at, at.start))
            if any(re.match(r"\s*pack\s*:", line, re.I) for line in lines[at.start : at.stop]):
                told.add(at.start)  # the header of another pack
    owner = {i: p for p in pack.prompts for i in range(p.line - 1, p.span.stop)}
    for i, whole in enumerate(lines):
        fenced = bool(whole.strip()) and i not in text
        if i in skip or (opens.get(i) if fenced else i) in told:
            continue
        line = _BLANKS.sub(" ", m[4] if (m := _ROW.match(whole)) else whole)
        begin = _after(_MARKS, line)
        if re.search(r"[:：][\s*_]*$", line):  # Engine:, and what it is on the next line
            below = next((x.strip(" -*+") for x in lines[i + 1 :] if x.strip()), "")
        else:
            below = "".join(x for x in lines[i + 1 : i + 2] if _WRAPS.match(x))
        said = f"{line[begin:]} {below}"
        holds = leftover._in_force(pack, owner.get(i), "engine", None)
        for m in _SETS.finditer(said):
            if leftover._key(m["key"]) != "engine" or m.start("key") >= len(line) - begin:
                continue
            wish = " ".join(re.sub(r"[*_`]", "", said[m.end() : m.end() + 400]).split()[:FEW])
            named = [LOCAL if one[0] in "lt" else one
                     for one in _ENGINE.findall(_TWO.sub(r"\1 ", wish.lower()))]  # fmt: skip
            # Tool: Postgres, and `local port` on the next line: that may be no engine
            alone = re.sub(r"[*_`]", "", line[begin + m.end() :]).lower()
            # nor in `## 1.1 Target: local development`
            here = "engine" in m["key"].lower() or (
                _ENGINE.search(alone) and _after(_PLAIN_MARKS, line) == begin)  # fmt: skip
            begins = m.start() == 0 and here and not (
                fenced or whole.lstrip()[:1] == "|" or _SPAN.fullmatch(whole))  # fmt: skip
            if named and holds not in named and begins:
                wish = short(wish.strip(" “”"))
                pack.problem(i + 1, f"the engine “{wish}” stands where it is not read, and what "
                             f"holds is {holds}: write `Engine: …` with one name right under the "
                             "prompt's heading, or `engine: …` in the header")  # fmt: skip
            elif {*named} - {holds} or (named and re.search(
                    rf"(?:{leftover._NOT.pattern})[^.!?;,]*\b{holds}", wish, re.I)):  # fmt: skip
                names = " and ".join(dict.fromkeys(named))
                pack.note(i + 1, f"this line speaks of the engine {names} and sets nothing: what "
                                 f"holds is {holds}")  # fmt: skip


def _if_no_setting(pack: Pack, one: Problem) -> str:
    """How to write what is called a setting in the wrong place and is none."""
    said, line = one.message, pack.lines[one.line - 1] if 0 < one.line <= len(pack.lines) else ""
    if " stands where it is not read" in said and said.endswith(" in the header"):
        if FENCE.match(line):
            return " (if it is an example: a comment in the block says so, `# an example`)"
        if not line.strip():  # a key of the header
            return " (if it is no setting: give the key another name)"
        if not _ROW.match(line):
            return " (if it is no setting: put another word before it, as in `field engine`)"
    return ""


# --- the registries -------------------------------------------------------------------------

_FRONT = re.compile(r"(?:readme|index)\.", re.I)
_RANGES = re.compile(r"\d\s{0,9}(?:[/,&–—…-]|\.\.+|\b(?:to|and|through)\b)\s{0,9}"
                     r"(?:[A-Z][A-Z0-9-]*-)?\d")  # fmt: skip
_BETWEEN = "[-_ \u2010\u2011]?0*"  # also a hyphen where no line may break
Several = dict[str, dict[str, int]]  # a text -> the IDs of its ranges: read once for all of a pack
OWN, MANY, INDEX, OTHERS = range(4)  # the ID's own file, one of many rules, of another ID


def registries(pack: Pack, repository: Repository, every: bool) -> None:
    """The text that binds an ID, when a registry that comes before it holds the ID too, in
    whatever kind of line or as the name of a file. Where that line says the same, or stands in
    the file of another decision, only with `every`: the commands ask for it."""
    bound: dict[str, tuple[Named, Rule]] = {}
    for constraint in (c for prompt in pack.prompts for c in prompt.constraints):
        if rule := repository.rule(constraint.name):
            bound.setdefault(id_key(constraint.name), (constraint, rule))
    files = [one for one in repository._texts() if one[0] < 2] if bound else []
    several: Several = {}
    for key, (constraint, rule) in bound.items():
        # the ID however it is written: INV-001, INV_001, inv001, D7
        spelled = _BETWEEN.join(map(re.escape, key.split("-")))
        loose = re.compile(rf"(?<![A-Za-z0-9]){spelled}(?![A-Za-z0-9]|[.-]\d)", re.I)
        mine, name = _order(key, loose, repository._place(rule.path), rule.path), constraint.name
        better = [(order, at, text) for place, path, text in files
                  if (order := _order(key, loose, place, path)) < mine and order[0] < 2
                  # of two that rank the same the other one has to begin a line with the ID
                  and (at := (_held(key, loose, order[1] == OWN, text, several)
                              if order[:2] < mine[:2] or order[1] == OWN
                              else _leads(loose, text)))]  # fmt: skip
        if not better:
            continue
        (rank, kind, path), at, text = min(better)
        line = (text.splitlines() or [""])[at - 1]
        if (every or (kind != OTHERS and not _same(line, rule))) and not any(
                re.search(rf" {re.escape(path)}[: ]", said.message)
                and key in map(id_key, ID.findall(said.message))
                for said in (*pack.problems, *pack.notes)):  # fmt: skip
            why = (f"comes first and holds the ID too. Is the rule there? Then write it as a whole "
                   f"sentence, `- {name}: …`" if (rank, kind) < mine[:2] else
                   "holds the ID too. Which of them has the rule?")  # fmt: skip
            pack.note(constraint.line, f"{name}: {rule.path}:{rule.line} binds, not {path}:{at}, "
                      f"a registry that {why}")  # fmt: skip


def _order(key: str, loose: re.Pattern, place: int, path: str) -> tuple[int, int, str]:
    """Where a file comes among the registries of an ID."""
    place, own = 2 if place == 1 and not _ours(key, path) else place, own_of(path)[0]
    folder, _, name = path.rpartition("/")
    if (own and id_key(own) == key) or loose.search(
            folder.rpartition("/")[2] if _FRONT.match(name) else name):  # fmt: skip
        return place, OWN, path
    return place, OTHERS if own else INDEX if _INDEX.search(path) else MANY, path


def _line(text: str, m: re.Match) -> int:
    return text.count("\n", 0, m.start()) + 1


def _held(key: str, loose: re.Pattern, own: bool, text: str, several: Several) -> int:
    """The first line that holds the ID, also as one of INV-001 to INV-003 or INV-001/002; of
    the file named after it at least 1; or 0."""
    if m := loose.search(text):
        return _line(text, m)
    if text not in several:
        several[text] = _several(text)
    return several[text].get(key, int(own))


def _leads(loose: re.Pattern, text: str) -> int:
    """The first line that begins with the ID, or 0."""
    for m in loose.finditer(text):
        start = text.rfind("\n", 0, m.start()) + 1
        if m.start() - start < 100 and _MARKS.fullmatch(text, start, m.start()):
            return _line(text, m)
    return 0


def _several(text: str) -> dict[str, int]:
    """The IDs of ranges and of numbers behind one ID, each with its first line."""
    found: dict[str, int] = {}
    for at, line in enumerate(text.splitlines(), 1):
        if len(line) <= MAX_LINE and _RANGES.search(line := _BLANKS.sub(" ", line)):
            for name in ids_in(line.replace(":", " ,")):
                found.setdefault(id_key(name), at)
    return found


def _same(line: str, rule: Rule) -> bool:
    """Whether the text that binds holds what a line says, and takes nothing of it back."""
    held = _says(line) > 1 and words(_title(line.lstrip("\t #>*+-"))) in words(rule.text)
    return held and not (_BUT.search(rule.text) and not _BUT.search(line))
