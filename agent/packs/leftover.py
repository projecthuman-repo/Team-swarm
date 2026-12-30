"""The last look at a pack: nothing that looks like something the reader knows is passed
over without a word (conventions/packs.md).

The forms read what they know. Then each function here compares, for one matter, what stands
in the text with what was taken from it. What was not taken and would change what a prompt
does is a problem with its line; what somebody may have meant is a note.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from itertools import takewhile

from ingest.engine_route import LOCAL, engine_named

from .acceptance import (
    HELD,
    READERS,
    RUNNERS,
    Held,
    by_file,
    ids_in,
    is_gate,
    is_test,
    passes,
    reads_label,
    short,
)
from .forms import ROLES
from .header import PACK_KEYS, SETS, key_of
from .markdown import (
    CODE,
    LABEL,
    PLAIN_LABEL,
    RULER,
    blocks,
    cells,
    fenced,
    fences,
    heading,
    plain,
    words,
)
from .model import Pack, Prompt, id_key
from .registry import Repository

DEFAULT_ROLE = "backend"
_KEY = (r"(?:(?:target|coding|agent|hosted|default|preferred|prompt|pack|its|this|the|ai)[\s_-]+)"
        r"{0,2}(?P<key>engine|tool|surface|agent|target|runs?\s+(?:with|on|in)|model|llm"
        r"|repositor(?:y|ies)|repos?|role)")  # fmt: skip
# Engine: codex; > Engine — codex; | Engine | codex |; **R1 · Title.** Engine: codex; Engine
# (required): codex; The engine must be codex
_SAYS = re.compile(
    rf"(?:^[\s>|*_`+(\[-]*|(?:(?<=[.;:,·|*]\s)|(?<=\s\())[*_`]{{0,3}}){_KEY}[*_`]{{0,3}}"
    r"(?:\s*\([^()]{0,40}\)|\s+for\s+(?:this|the|every|each|all)\s+\w+)?"
    r"(?P<sep>\s*(?:[:：=→]|->|[—–|])|\s-(?=\s)|\s(?:(?:is(?: always| only)?"
    r"|(?:must|should|has to) be|stays)\s)?)"
    r"[\s*_`:|]*(?P<value>\S[^\n]*)", re.I)  # fmt: skip
# the engine in the first words of a value, but not a local Postgres; and the words before it
# that say nothing else
_ENGINE = re.compile(
    r"(?P<here>(?<![\w-])(?:local(?:ly)?|self-hosted)(?=-only\b|(?!-)(?:[\W_]*$|\s*[^\w\s]"
    r"|\s+(?:only|always|preferred|engine|model|one|agent|machine|inference|because|since|as|for"
    r"|on|and|or|if)\b))"
    r"|\bthis\s+(?:machine|computer)\b"
    r"|\b(?:no|not|none|never)\s+(?:(?:an?|the|of)\s+)*(?:hosted|cloud|external)\b)"
    r"|(?<![\w/.-])(?:claude|codex|aider|ornith)(?![\w/]|\.\w)", re.I)  # fmt: skip
_BARRED = re.compile(r"\s+(?:(?:is|must|may|should|can|does|will)\s+)?"
                     r"(?:not|never|cannot|forbidden)\b", re.I)  # fmt: skip
_FILL = re.compile(
    r"(?:\W*\b(?:use|not|never|only|must|has|to|be|the|an?|runs?|with|always|on|in|by|is|stays?"
    r"|our|openai|anthropic)\b)*\W*", re.I)  # fmt: skip
_CALL = re.compile(r"`[^`]*[(\"'][^`]*`")  # `run(engine="codex")`
# `claude` or `codex`; not: `local`, `claude` is not allowed
_CHOICE = re.compile(r"[\s:=]*`[^`]+`(?:\s*(?:[,/|]|\bor\b)\s*)+`(?![^.;]*\b(?:not|never|no)\b)",
                     re.I)  # fmt: skip
_ONLY = re.compile(
    r"^(?:(?:use|only|always|must be|has to be|stays)\s+)+|\s+(?:only|always)$", re.I
)
# the first directory of a part of this repository
_PART = re.compile(r"(?:packages|apps?|libs?|services|src|modules|crates|pkg|internal|components"
                   r"|docs|tests?)/", re.I)  # fmt: skip
# the head of a column that names prompts; a sentence that says how one runs, and one about files
_OF_PROMPTS = re.compile(r"\b(?:prompts?|tasks?|titles?|pr)\b|^\W*(?:no|nr)?\W*$", re.I)
_RUNS = re.compile(r"\b(?:prompts?|packs?|tasks?|runs?|settings|needs?|here)\b"
                   r"|^\W*(?:engine|model|use)\b", re.I)  # fmt: skip
_FILES = re.compile(r"\.\w+`|\b(?:files?|config\w*|defaults?|examples?|becomes?|returns?|prints?"
                    r"|answers?|looks?)\b", re.I)  # fmt: skip
_COLUMN = re.compile(_KEY, re.I)
_MODEL = re.compile(
    r"(?:claude|gpt|codex|o\d|opus|sonnet|haiku|fable|gemini|gemma|llama|mistral|mixtral|devstral"
    r"|deepseek|qwen|kimi|glm|grok|phi|ornith)(?![A-Za-z_/])[\w.:-]*", re.I)  # fmt: skip
_SOURCE = re.compile(r"\.(?:py|[cm]?[jt]sx?|go|rs|java|rb|php|cs|kt|sql|md)$", re.I)
_WORDS = r"(?:accept(?:ance|ed)?|done|verif\w+|definition of done)(?: (?:criteria|when|if|on ci))?"
# Write it. Accept: `test_a`; it is *done when* `test_a` passes
_INLINE = re.compile(rf"(?:^|(?<=[.;]\s))\W*({_WORDS})\s*(?::[*_]*|[*_]+:?)\s*(.*)$", re.I)
_QUOTED = re.compile(
    r"\s*(?:>|~~)[\s>~]*(?:\*\*(?=[A-Z]{1,4}-?\d+\W)|#{1,4}\s+(?=Prompt\b))(.{1,60})"
)
_REPO = re.compile(
    r"(?:(?:https?://|git@)\S+|[\w.-]+/[\w.-]+(?=$|[\s,;])|[a-z][a-z0-9.-]*$"
    r"|.*\brepo(?:sitory)?\b(?!\s+(?:layer|class|pattern|interface|method|object|module)))"
)
# the words of a part that says what has to be green, however it is called
_ACCEPTS = re.compile(r"\b(?:accept\w*|tests?|gates?|verif\w+|definition of done|done when|ci)\b")
_ABOUT_IDS = re.compile(r"\b(?:constraint|invariant)s?\b")
_ORDERS = re.compile(r"\b(?:respect|obey|honou?r|observe|bound by|binding|must hold|keep in mind"
                     r"|stick to|comply with)\b", re.I)  # fmt: skip
# a sentence that lists what has to be green, and the words of one that does nothing else
_SPEAKS = re.compile(r"(?<!feature )(?<!feature-)\bgates?\b|\bCI\b|\brequired (?:check|job)s?\b"
                     r"|^\W*(?:\w+\s+){0,2}"
                     r"(?:checks|jobs|stages|pipeline)\s*[:—–]", re.I)  # fmt: skip
_TALK = set(
    "the a ci gate gates check checks job jobs stage stages pipeline required blocking our all both"
    " and or also too then plus as well is are be must have has to stay stays still again remain"
    " remains green pass passes passing in of this prompt none".split()
)
_JOBS = {"job", "jobs", "check", "checks", "stage", "stages", "pipeline"}
_USUAL = {"lint", "unit", "types", "typecheck", "format", "contract", "e2e", "integration", "smoke"}
_STAGES = {"fast", "types", "full"}  # of every repository's profile
_ONE = rf"(?:{HELD}|[A-Za-z][\w-]*)"
_AND = r"(?:\s*(?:[,/+&|→]|->)\s*(?:(?:and|or|then)\s+)?|\s+(?:and|or|then|plus)\s+)"
_CALLED = (r"(?<!feature )(?<!feature-)\b(?P<gate>gates?|(?:CI|required)\s+(?:jobs?|checks?"
           r"|stages?))\b")  # fmt: skip
_SOME = rf"(?P<names>\b{_ONE}(?:{_AND}{_ONE}){{0,20}})".replace(r"\b", r"(?<![\w-])", 1)
_REST = r"(?=(?P<rest>.{0,200}))"
_BEHIND = re.compile(rf"{_CALLED}(?:\s+are\b)?\s*[:(=→—–-]*\s*{_SOME}{_REST}", re.I)
_BEFORE = re.compile(rf"{_SOME}\s+{_CALLED}{_REST}", re.I)
_EACH = re.compile(rf"{HELD}|(?<![\w-])(?!(?:and|or|then|plus)\b)[A-Za-z][\w-]*", re.I)
_NOT = re.compile(r"\b(?:no|not|never|without|except)\b|n[’']t\b", re.I)
_VAGUE = re.compile(r"\btests?\s+`((?:\w+_\w*|[^`/.]+ [^`/.]+))`", re.I)  # the test `adds up`


def look(pack: Pack, repository: Repository | None) -> None:
    """Everything that stands in a pack and was not read."""
    spans = _headers(pack)
    _settings(pack, repository, spans)
    for i in sorted(_text_lines(pack)):
        if m := _QUOTED.match(pack.lines[i]):
            pack.note(i + 1, f"“{short(plain(m[1]).strip('~'))}” is quoted or struck out: not read")
    for prompt in pack.prompts:
        _acceptance(pack, prompt)
        _elsewhere(pack, prompt)
        _bound(pack, prompt, repository)
    _above(pack, repository)


# --- where a prompt runs ------------------------------------------------------------------


def _engine_in(value: str, prose: bool) -> str:
    """The engine the first words of a value name (`local only`, `the local model`), or “not
    codex”. `prose`: these words may say something else than which engine it is."""
    value = " ".join(value.split())[:200]
    near, at = len(" ".join(value.split()[:4])) + 1, 0
    no: list[str] = []
    for m in _ENGINE.finditer(value):
        between, at = value[at : m.start()], m.end()
        if m.start() > near or not (prose or no or _FILL.fullmatch(between)):
            break
        name = LOCAL if m["here"] else engine_named(m[0]) or ""
        if not (_NOT.search(between) or between.endswith(" but ") or _BARRED.match(value, at)
                or no and re.fullmatch(r"\W*(?:or|nor|and)?\W*", between)):  # fmt: skip
            return name
        no.append(name)
    return f"not {' or '.join(no)}" if no else ""


def _names_one(key: str, value: str, prose: bool = False) -> str:
    """The engine, the model, the repository or the role a value names, or ""."""
    value = re.sub(r"[*`]", "", value).strip(" |_.)]")
    if key == "engine":
        return _engine_in(value, prose)
    first = re.split(r"\s+\(|\s+[—–|·-]\s+|[;,]\s|\.\s|\s*\|", value)[0].strip()
    first = _ONLY.sub("", first)
    word = (first.split() or [""])[0]
    if key == "model":
        return m[0] if (m := _MODEL.match(first)) and not _SOURCE.search(word) else ""
    if key == "role":
        return first.lower() if first.lower() in ROLES else ""
    one = word if "/" in word else first
    named = _REPO.match(first) and not _SOURCE.search(word) and not _PART.match(word)
    return one if named else ""


def _key(text: str) -> str:
    text = text.lower()
    return ("model" if text in ("model", "llm") else "role" if text == "role"
            else "repository" if text.startswith("repo") else "engine")  # fmt: skip


def _in_force(pack: Pack, prompt: Prompt | None, key: str, repository: Repository | None) -> str:
    """What holds for a prompt, or for the pack."""
    if key == "engine":
        return (pack.engine_of(prompt) if prompt else pack.engine) or LOCAL
    if key == "model":
        return pack.model_of(prompt) if prompt else pack.model
    own = getattr(prompt, key, "") or getattr(pack, key)
    return own or (repository.name if key == "repository" and repository else
                   DEFAULT_ROLE if key == "role" else "")  # fmt: skip


def _same(key: str, said: str, holds: str) -> bool:
    if said.startswith("not "):
        return holds not in said[4:].split(" or ")
    if key == "repository":
        said, holds = (re.sub(r"(?:\.git)?/?$", "", x).rsplit("/", 1)[-1] for x in (said, holds))
    return said.lower() == holds.lower()


def _settings(pack: Pack, repository: Repository | None, skip: set[int]) -> None:
    """A line that sets an engine, a model, a repository or a role and was not read there:
    only what holds anyway may be said again."""
    lines = pack.lines
    text = _text_lines(pack) - skip - pack.settings
    table = 0  # the line below the last table that was read as one
    owner = {i: p for p in pack.prompts for i in range(p.line - 1, p.span.stop)}
    for i in sorted(text):
        line, h = lines[i], heading(lines[i])
        if h:  # ## One (engine: codex)
            line = re.sub(r"[(\[]|\s[—–-]\s", ". ", h[1])
        elif re.search(r"[:：][\s*_]*$", line):  # Engine:, and codex on the next line
            line += " " + next((x.strip(" -*+") for x in lines[i + 1 :] if x.strip()), "")
        if i < table:
            continue
        if line.lstrip().startswith("|") and i + 1 < len(lines) and RULER.match(lines[i + 1]):
            table = _table(pack, repository, i)
        line = _CALL.sub(" ", line)
        for m in _SAYS.finditer(line):
            key, value = _key(m["key"]), m["value"]
            one = _names_one(key, value, prose=m["key"].lower() == "engine")
            if m["sep"].strip() in ("", "is") and (
                    m.start() or plain(value).strip(" .)]").lower() != one.lower()):  # fmt: skip
                one = ""  # engine codex
            if _CHOICE.match(line, m.end("sep")):
                one = ""
            if one and not _same(key, one, _in_force(pack, owner.get(i), key, repository)):
                # Agent: Claude writes the first draft
                rest = re.split(r"[.;,(|]\s", value)[0].split()[len(one.split()) :]
                prose = len(rest) > 3 and m["key"].lower() != "engine"
                a_word = key == "repository" and re.fullmatch(r"[\w.-]+", one)  # `orders`
                # `engine: codex` in the file is refused; it prints the row (engine: codex)
                before = line[: m.end("sep")]
                quoted = before.count("`") % 2 and re.search(
                    r"`\W*\b(?!(?:only|always|for|because|since|as|please)\b)", value)  # fmt: skip
                aside = line[: m.start()].endswith("(")
                _too_low(pack, i + 1, key, one, sure=not (prose or a_word or quoted or aside))
    for at, name, value in pack.unused:
        known = _COLUMN.fullmatch(re.sub(r"[_-]", " ", name.lower()).removesuffix(" id"))
        one = _names_one(key := _key(known["key"]), value) if known else ""
        if one and not _same(key, one, _in_force(pack, None, key, repository)):
            _too_low(pack, at, key, one)
        else:
            pack.note(at, f"header key `{name}` is not used here")
    for prompt in pack.prompts:  # a fenced block that holds settings and nothing else
        for first, last in fences(lines[prompt.span.start : prompt.span.stop]):
            inner = [x for x in lines[prompt.span.start + first + 1 : prompt.span.start + last]
                     if x.strip()]  # fmt: skip
            sets = [(key_of(x), x.partition(":")[2]) for x in inner]
            above = lines[prompt.span.start : prompt.span.start + first]
            said = next((x for x in reversed(above) if x.strip()), "")
            other = re.search(r"\w\W.*:\W*$", said) and not _RUNS.search(CODE.sub(" ", said))
            if other and _FILES.search(said):  # The default of the config file becomes:
                continue
            if inner and all(k in (*SETS, "role") and _names_one(k, v) for k, v in sets):
                _too_low(pack, prompt.span.start + first + 1, sets[0][0], sets[0][1].strip(),
                         sure=not other)  # fmt: skip


def _table(pack: Pack, repository: Repository | None, at: int) -> int:
    """A table with a column of engines: what each row says of its prompt, or of any. Without
    a column of prompts one with several engines, or that begins with roles or models, is
    about these. -> the line below it, or 0: it has no such column"""
    head = [plain(cell) for cell in cells(pack.lines[at])]
    columns = {n: _key(m["key"]) for n, x in enumerate(head) if (m := _COLUMN.fullmatch(x))
               and not _names_one(_key(m["key"]), "".join(head[n + 1 : n + 2]))}  # fmt: skip
    if not columns:
        return 0
    lines = takewhile(lambda line: line.lstrip().startswith("|"), pack.lines[at + 2 :])
    rows = [[plain(cell) for cell in cells(line)] for line in lines]
    called = [{row[0].lower(), re.sub(r"^(?:prompt|p)?\s*#?", "", row[0].lower())} for row in rows]
    own = [[p for p in pack.prompts if names & {p.number.lower(), p.title.lower()}]
           for names in called]  # fmt: skip
    of_prompts = any(map(_OF_PROMPTS.search, head))
    for n, key in columns.items():
        named = [_names_one(key, row[n]) if n < len(row) else "" for row in rows]
        about = key == "model" or not of_prompts and (
            len({*named} - {""}) > 1 or (key == "role" and n == 0))  # fmt: skip
        for i, one in enumerate(named if any(own) or not about else ()):
            if one and not any(_same(key, one, _in_force(pack, p, key, repository))
                               for p in own[i] or pack.prompts):  # fmt: skip
                _too_low(pack, at + 3 + i, key, one)
    return at + 2 + len(rows)


def _too_low(pack: Pack, line: int, key: str, value: str, sure: bool = True) -> None:
    write = value if len(value.split()) == 1 else "…"
    say, when = (pack.problem, "") if sure else (pack.note, "if this prompt is meant, ")
    say(line, f"the {key} “{short(value)}” stands where it is not read: {when}write "
              f"`{key.capitalize()}: {write}` right under the prompt's heading, or "
              f"`{key}: {write}` in the header")  # fmt: skip


def _text_lines(pack: Pack) -> set[int]:
    """The lines outside a fence. A prompt that stands in one whole is no example."""
    skip = fenced(pack.lines)
    for prompt in pack.prompts:
        inner = fenced(pack.lines[prompt.span.start : prompt.span.stop])
        skip -= {i for i in prompt.span if i - prompt.span.start not in inner}
    return {i for i, line in enumerate(pack.lines) if line.strip() and i not in skip}


def _headers(pack: Pack) -> set[int]:
    """What stands above the first prompt, looks like a header and was not read as one. ->
    its lines"""
    end = pack.prompts[0].line - 1 if pack.prompts else len(pack.lines)
    lines = pack.lines[:end]
    found: list[int] = []
    skip = fenced(lines)
    marks = [i for i, line in enumerate(lines) if line.rstrip() in ("---", "+++") and i not in skip]
    top = next((i for i, line in enumerate(lines) if line.strip()), 0)
    for a, b in [*fences(lines), *zip([top - 1, *marks], marks, strict=False)]:
        inner = [x for x in lines[a + 1 : b] if x.strip()]
        if other := re.search(r"json|toml|\+{3}", lines[max(a, 0)]):  # "engine": "claude"
            text = re.sub(r"[{,]\s*(?=\")", "\n", "\n".join(inner))
            inner = re.sub(r"(?m)^\s*\"?([\w-]+)\"?\s*[:=]\s*\"?([^\"\n]*).*$", r"\1: \2",
                           text).split("\n")  # fmt: skip
        keyed = [x for x in inner if x.strip(" {}") and not x.startswith((" ", "\t", "-", "#"))]
        if not all(re.match(r"[\"']?[\w -]+[\"']?\s*:(?:\s|$)", x) for x in keyed):
            continue
        keys = [key_of(x) for x in keyed]
        sets = [k for k, x in zip(keys, keyed, strict=True)
                if k in SETS and _names_one(k, x.partition(":")[2])]  # fmt: skip
        names = PACK_KEYS.search("\n".join(keyed).lower()) and not pack.headed
        if sets or names or (len(keys) > 1 and all(keys) and not pack.headed and not other):
            pack.problem(max(a, 0) + 1, "these keys look like a header and are not read as one: a "
                         "header stands at the very top between two `---`, or in a fenced `yaml` "
                         "block with `pack:`")  # fmt: skip
            found += range(max(a, 0), b + 1)
    return set(found)


# --- what has to be green -------------------------------------------------------------------


def _said(pack: Pack, prompt: Prompt) -> str:
    """What was said about a prompt already: no name in it is told twice."""
    lines = range(prompt.line, max(prompt.span.stop, prompt.line) + 1)
    return "\n".join(p.message for p in (*pack.problems, *pack.notes) if p.line in lines)


def _tests(held: Held) -> list[str]:
    """The exact tests in a text: what is no quoted word, and no word after the dash that
    explains."""
    dash = re.search(r"\s[—–-]{1,2}\s", held.text)
    names = []
    for m in re.finditer("\ue000(\\d+)\ue001", held.text):
        name, marked = held.names[int(m[1])], held.marked[int(m[1])]
        explains = not marked and dash and dash.end() < m.start()
        if is_test(name) and name[0] not in "\"'" and not explains and (
                marked or by_file(name) or "_" in name):  # fmt: skip
            names.append(name)
        elif marked and not {w.rsplit("/", 1)[-1] for w in name.split()} & READERS:
            names += [w for x in name.split() if is_test(w := x.strip(",;"))
                      and (by_file(w) or ", " in name)]  # fmt: skip
    return names


def _gate_names(text: str, held: Held, known: set[str], read: bool = True) -> dict[str, bool]:
    """The names in a text that are gates by all that can be told -> whether they have to pass:
    “the gate `x` comes later” only names one. `read`: what a label begins was read there."""
    marked = {name for name, code in zip(held.names, held.marked, strict=True) if code}
    found = {n: True for n in held.names if n in marked and n.lower() in known and not is_test(n)}
    bare = CODE.sub(" ", text)
    about = bool(_SPEAKS.search(bare))
    for piece in re.split(r"(?<=[:=→.;—–])\s*|\n|\s(?:are|is)\s", bare):  # lint, unit and types
        names = [w for w in re.findall(r"[\w-]+", piece) if w not in ("All", "all", "and", "of")]
        if (about or piece == text or len(names) > 1) and not re.search(
                r"\(|:$", piece) and all(name.lower() in known for name in names):  # fmt: skip
            found |= dict.fromkeys(names, True)
    usual = known | _USUAL
    for part in re.split(r"(?<=[.;])\s|\n", held.text):
        if read and reads_label(held.written(part)):
            continue
        speaks = bool(_SPEAKS.search(part))
        for m in (*_BEHIND.finditer(part), *_BEFORE.finditer(part)) if speaks else ():
            clear = passes(m["rest"])
            some = [held.names[int(x[1:-1])] if x[0] == "\ue000" else x
                    for x in _EACH.findall(m["names"])]  # fmt: skip
            behind = m.start("gate") < m.start("names")  # gates lint, unit; and the lint gate
            a_list = behind and ("," in m["names"] or any(x.lower() in usual for x in some))
            told, many = usual | _STAGES if behind else usual, m["gate"][-1] in "sS"
            for name in some:
                if name in marked and is_gate(name):
                    found[name] = bool(clear or (clear is None and many))
                elif clear and name not in marked and name.lower() not in _TALK:
                    sure = a_list or name.lower() in told
                    if sure or (behind and many and len(some) > 1):  # gates drift and schema.
                        found[name] = sure or found.get(name, False)
        rest = re.findall(r"\w+", re.sub(HELD, " ", part))
        spans = [n for i in held.of(part) if (n := held.names[i]) in marked and is_gate(n)]
        said, some = {x.lower() for x in rest}, [x for x in rest if x.lower() in usual]
        # `contract` is green in CI; lint and unit are green; the job unit is green
        if said <= _TALK | usual and (speaks or "green" in said and (
                len(some) + len(usual.intersection(spans)) > 1 or said & _JOBS)):  # fmt: skip
            found |= dict.fromkeys([*spans, *some], True)
    return found


def _acceptance(pack: Pack, prompt: Prompt) -> None:
    """A test or a gate in the acceptance that is in neither list."""
    said = _said(pack, prompt)
    known = {g.name.lower() for p in pack.prompts for g in (*pack.gates, *p.gates)}
    tests, gates = [t.name for t in prompt.tests], {g.name.lower() for g in prompt.gates}
    for block in blocks(prompt.accept):
        if block.kind == "ruler":
            continue
        held = Held(block.text)
        for name in _tests(held):
            if name not in said and not any(name in test for test in tests):
                pack.problem(block.line(), f"{name} stands in the acceptance and is not read as a "
                                           "test: name it behind `Tests:`")  # fmt: skip
        for m in _VAGUE.finditer(block.text):
            if not is_test(m[1]) and m[1].split()[0] not in RUNNERS and m[1] not in said:
                pack.problem(block.line(), f"`{m[1]}` is not an exact test name: name its file, "
                                           "or call it test_…")  # fmt: skip
        for name, green in _gate_names(block.text, held, known).items():
            if name.lower() not in gates and name not in said:
                sure = green and not _NOT.search(block.text)
                say, when = (pack.problem, "") if sure else (pack.note, "if it has to pass, ")
                say(block.line(), f"{name} stands in the acceptance and is not read as a gate: "
                                  f"{when}name it behind `CI gates:`")  # fmt: skip


def _parts(pack: Pack, prompt: Prompt) -> Iterator[tuple[int, str, list[tuple[int, str]]]]:
    """(line, title, what is below) for each heading and label of a prompt outside its
    acceptance."""
    skip = fenced(pack.lines) | {i for i, _ in prompt.accept}
    lines = [(i, "" if i in skip else pack.lines[i]) for i in prompt.span]
    for n, (i, line) in enumerate(lines):
        h, label = heading(line), LABEL.match(line)
        name, rest = (label[2], label[3]) if label else ("", "")
        if not h and (m := _INLINE.search(line) or (
                None if label else PLAIN_LABEL.match(line.strip(" -*+>")))):  # fmt: skip
            name, rest = m[1], m[2] or ""
        elif not h and not label and reads_label(line):
            name, rest = line, line
        if h or name:
            stop = n + 1  # at a heading, and what a label begins at an empty line below its text
            while stop < len(lines):
                g, begun = heading(lines[stop][1]), rest or stop > n + 1
                if g[0] <= h[0] if g and h else g or not (h or lines[stop][1].strip()) and begun:
                    break
                stop += 1
            yield i, h[1] if h else name, [(i, rest), *lines[n + 1 : stop]]


def _elsewhere(pack: Pack, prompt: Prompt) -> None:
    """Tests and gates a prompt names outside what is read as its acceptance."""
    known = {g.name.lower() for g in pack.gates}
    gates, done = {g.name.lower() for g in prompt.gates}, -1
    tests, told = "\n".join(t.name for t in prompt.tests), {p.line for p in pack.problems}
    for at, title, below in _parts(pack, prompt):
        said = words(title)
        if at <= done or at + 1 in told or not _ACCEPTS.search(said):
            continue
        text = "\n".join(line for _, line in below)
        held = Held(text)
        names = [name for name in _tests(held) if name not in tests]
        about = bool(re.search(r"(?<!feature )\bgates?\b|^ci\b", said))
        if about:
            text = "\n".join(f"gates: {x}" for _, line in below if (x := line.strip(" -*+")))
        found = _gate_names(text, Held(text), known, read=False)
        lone = re.findall(r"^gates: ([\w-]+)$", text, re.M) if about else []
        names += [n for n in dict.fromkeys([*(n for n in found if found[n]), *lone])
                  if n.lower() not in gates | _TALK]  # fmt: skip
        if names:
            done = below[-1][0]
            say = pack.note if prompt.tests and not about else pack.problem
            say(at + 1, f"“{short(plain(title))}” is not read as acceptance, and it names "
                        f"{short(', '.join(dict.fromkeys(names)))}: put that into the prompt's "
                        "acceptance, behind `Tests:` or `CI gates:`")  # fmt: skip
    if prompt.tests or done >= 0:
        return
    inner = {i for i, _ in prompt.accept}
    named = next(((i, name) for i in prompt.span if i not in inner
                  for name in _tests(Held(pack.lines[i]))), None)  # fmt: skip
    what = f"; its text names {named[1]} (line {named[0] + 1})" if named else ""
    if not prompt.accept and pack.form == "plain":
        pack.note(prompt.line, f"prompt {prompt.number} has no `### Acceptance`: only the "
                               f"repository's own checks judge it{what}")  # fmt: skip
    elif what and not re.search(r"\btests? (?:names? )?(?:none|n a)\b",
                                words(" ".join(line for _, line in prompt.accept))):  # fmt: skip
        pack.note(prompt.line, f"prompt {prompt.number} names no test that has to pass{what}")


# --- what binds --------------------------------------------------------------------------------


def _left(pack: Pack, line: str, repository: Repository | None, bound: set[str]) -> list[str]:
    """The IDs of a line that bind nobody: of those that exist, or have to."""
    own = {id_key(n) for n in (*pack.adrs, *pack.invariants)}
    return [name for name in ids_in(line) if id_key(name) not in bound | own and (
        name.startswith(("INV-", "ADR-")) or (repository and repository.rule(name)))]  # fmt: skip


def _bound(pack: Pack, prompt: Prompt, repository: Repository | None) -> None:
    """IDs under a heading that speaks of constraints without being a list of them."""
    bound = {id_key(c.name) for c in prompt.constraints}
    for _, title, below in _parts(pack, prompt):
        if _ABOUT_IDS.search(words(title)):
            for i, line in below:
                if names := _left(pack, line, repository, bound):
                    pack.note(i + 1, f"{', '.join(names)} under “{short(plain(title))}” binds "
                                     "nobody: name it under `### Constraints`")  # fmt: skip
                    bound |= set(map(id_key, names))
    for i in prompt.span:
        if _ORDERS.search(line := pack.lines[i]) and (
                names := _left(pack, line, repository, bound)):  # fmt: skip
            pack.note(i + 1, f"{', '.join(names)} is named here and binds nobody: name it under "
                             "`### Constraints`")  # fmt: skip


def _above(pack: Pack, repository: Repository | None) -> None:
    """IDs in the text that goes to every prompt, in no list of constraints there."""
    bound = {id_key(c.name) for p in pack.prompts for c in p.constraints}
    skip = fenced(pack.lines) | {p.line - 1 for p in pack.problems}
    for i in (i for span in pack.shared for i in span if i not in skip):
        if names := _left(pack, pack.lines[i], repository, bound):
            bound |= set(map(id_key, names))
            pack.note(i + 1, f"{short(', '.join(names))} stands above the prompts and binds none "
                             f"of them: write `Constraints: {names[0]}` there, or name it in the "
                             "prompts it is for")  # fmt: skip
