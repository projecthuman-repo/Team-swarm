"""The last look at a pack: nothing that looks like something the reader knows is passed
over without a word (conventions/packs.md).

The forms read what they know. Then each function here compares, for one matter, what stands
in the text with what was taken from it. What was not taken and would change what a prompt
does is a problem with its line; what somebody may have meant is a note.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator

from ingest.engine_route import LOCAL, engine_named

from .acceptance import (
    READERS,
    RUNNERS,
    Held,
    by_file,
    gates_of,
    ids_in,
    is_test,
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
Say = Callable[[int, str], None]
_KEY = (r"(?:(?:target|coding|agent|hosted|default|preferred|prompt|pack|its|this|the|ai)[\s_-]+)"
        r"{0,2}(?P<key>engine|tool|surface|agent|target|runs?\s+(?:with|on|in)|model|llm"
        r"|repositor(?:y|ies)|repos?|role)")  # fmt: skip
# Engine: codex; > Engine — codex; | Engine | codex |; **R1 · Title.** Engine: codex
_SAYS = re.compile(
    rf"(?:^[\s>|*_`+(\[-]*|(?<=[.;,·|*]\s)[*_`]{{0,3}}){_KEY}[*_`]{{0,3}}"
    r"(?P<sep>\s*(?:[:：=→]|->|[—–|])|\s-(?=\s)|\s(?:is\s)?)[\s*_`:|]*(?P<value>\S[^\n]*)",
    re.I)  # fmt: skip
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
_GATES = re.compile(
    r"\bgates?\b|\bCI\b|^\W*(?:\w+\s+){0,2}(?:checks?|jobs?|stages?|pipeline)\s*[:—–]", re.I
)
_LISTED = re.compile(r"\bgates?\b\s*[(:—–-]?\s*(\w[\w-]*)((?:,\s*\w[\w-]*)+\))?", re.I)
_STAGES = {"fast", "types", "full"}  # of every repository's profile
_BRANCHES = {"integration", "main", "master", "develop", "staging", "production", "true", "false"}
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


def _names_one(key: str, value: str) -> str:
    """The engine, the model, the repository or the role a value names, or ""."""
    value = re.sub(r"[*`]", "", value).strip(" |_.)]")
    first = re.split(r"\s+\(|\s+[—–|·-]\s+|[;,]\s|\.\s|\s*\|", value)[0].strip()
    word = (first.split() or [""])[0]
    if key == "engine":
        return engine_named(first) or (engine_named(word) if word.lower() != LOCAL else "") or ""
    if key == "model":
        return m[0] if (m := _MODEL.match(first)) and not _SOURCE.search(word) else ""
    if key == "role":
        return first.lower() if first.lower() in ROLES else ""
    one = word if "/" in word else first
    return one if _REPO.match(first) and not _SOURCE.search(word) else ""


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
    if key == "repository":
        said, holds = (re.sub(r"(?:\.git)?/?$", "", x).rsplit("/", 1)[-1] for x in (said, holds))
    return said.lower() == holds.lower()


def _settings(pack: Pack, repository: Repository | None, skip: set[int]) -> None:
    """A line that sets an engine, a model, a repository or a role and was not read there:
    only what holds anyway may be said again."""
    lines = pack.lines
    columns: dict[int, str] = {}
    text = _text_lines(pack) - skip - pack.settings
    owner = {i: p for p in pack.prompts for i in range(p.line - 1, p.span.stop)}
    for i in sorted(text):
        line, h = lines[i], heading(lines[i])
        if h:  # ## One (engine: codex)
            line = re.sub(r"[(\[]|\s[—–-]\s", ". ", h[1])
        elif re.search(r"[:：][\s*_]*$", line):  # Engine:, and codex on the next line
            line += " " + next((x.strip(" -*+") for x in lines[i + 1 :] if x.strip()), "")
        row = line.lstrip().startswith("|")
        if not row:
            columns = {}
        elif i + 1 < len(lines) and RULER.match(lines[i + 1]):
            columns = {n: _key(m["key"]) for n, cell in enumerate(cells(line))
                       if (m := _COLUMN.fullmatch(plain(cell)))}  # fmt: skip
        elif columns and not RULER.match(line):
            _row(pack, repository, i, columns)
            continue
        for m in _SAYS.finditer(line):
            key, value = _key(m["key"]), m["value"]
            one = _names_one(key, value)
            if m["sep"].strip() in ("", "is") and (
                    m.start() or plain(value).strip(" .)]").lower() != one.lower()):  # fmt: skip
                one = ""  # engine codex
            if one and not _same(key, one, _in_force(pack, owner.get(i), key, repository)):
                # Agent: Claude writes the first draft
                rest = re.split(r"[.;,(|]\s", value)[0].split()[len(one.split()) :]
                prose = len(rest) > 3 and m["key"].lower() != "engine"
                _too_low(pack, i + 1, key, one, pack.note if prose else pack.problem)
    for at, name, value in pack.unused:
        m = _COLUMN.fullmatch(re.sub(r"[_-]", " ", name.lower()).removesuffix(" id"))
        one = _names_one(key := _key(m["key"]), value) if m else ""
        if one and not _same(key, one, _in_force(pack, None, key, repository)):
            _too_low(pack, at, key, one)
        else:
            pack.note(at, f"header key `{name}` is not used here")
    for prompt in pack.prompts:  # a fenced block that holds settings and nothing else
        for first, last in fences(lines[prompt.span.start : prompt.span.stop]):
            inner = [x for x in lines[prompt.span.start + first + 1 : prompt.span.start + last]
                     if x.strip()]  # fmt: skip
            sets = [(key_of(x), x.partition(":")[2]) for x in inner]
            if inner and all(k in (*SETS, "role") and _names_one(k, v) for k, v in sets):
                _too_low(pack, prompt.span.start + first + 1, sets[0][0], sets[0][1].strip())


def _row(pack: Pack, repository: Repository | None, at: int, columns: dict[int, str]) -> None:
    """A row of a table with a column of engines: what it says of its prompt, or of any."""
    row = [plain(cell) for cell in cells(pack.lines[at])]
    first = row[0].lower()
    called = (first, re.sub(r"^(?:prompt|p)?\s*#?", "", first))
    mine = [p for p in pack.prompts if p.number.lower() in called or p.title.lower() in called]
    if not mine and set(columns.values()) <= {"model"}:
        return  # a table about models
    for n, key in columns.items():
        one = _names_one(key, row[n]) if n < len(row) else ""
        if one and not any(_same(key, one, _in_force(pack, p, key, repository))
                           for p in mine or pack.prompts):  # fmt: skip
            _too_low(pack, at + 1, key, one)


def _too_low(pack: Pack, line: int, key: str, value: str, say: Say | None = None) -> None:
    write = value if len(value.split()) == 1 else "…"
    (say or pack.problem)(line, f"the {key} “{short(value)}” stands where it is not read: write "
                                f"`{key.capitalize()}: {write}` right under the prompt's heading, "
                                f"or `{key}: {write}` in the header")  # fmt: skip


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


def _gate_names(text: str, held: Held, known: set[str]) -> list[str]:
    """The names in a text that are gates by all that can be told."""
    spans = [name for name, marked in zip(held.names, held.marked, strict=True) if marked]
    found = [name for name in spans if name.lower() in known and not is_test(name)]
    bare, about = CODE.sub(" ", text), _GATES.search(CODE.sub(" ", text))
    for piece in re.split(r"(?<=[:=→.;—–])\s*|\n|\s(?:are|is)\s", bare):  # lint, unit and types
        names = [w for w in re.findall(r"[\w-]+", piece) if w not in ("All", "all", "and", "of")]
        if (about or piece == text or len(names) > 1) and not re.search(r"\(|:$", piece):
            found += names if all(name.lower() in known for name in names) else []
    if about:
        found += [name for name in spans if re.fullmatch(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*", name)
                  and name not in _BRANCHES and name not in found]  # fmt: skip
        for m in _LISTED.finditer(CODE.sub("`", text)):
            if m[1].lower() in known | _STAGES or m[2]:
                found += [m[1], *re.findall(r"\w[\w-]*", m[2] or "")]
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
        named = _gate_names(block.text, held, known)
        if any(name.lower() in gates for name in named):
            named = [name for name in named if name.lower() in known]
        for name in dict.fromkeys(named):
            if name.lower() not in gates and name not in said:
                say = pack.note if _NOT.search(block.text) else pack.problem
                say(block.line(), f"{name} stands in the acceptance and is not read as a gate: "
                                  "name it behind `CI gates:`")  # fmt: skip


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
        about = "gate" in said or said.startswith("ci")
        names += [n for n in _gate_names(f"gates {text}" if about else text, held, known)
                  if n.lower() not in gates]  # fmt: skip
        if about and not names:
            alone = Pack(pack.path, pack.form)
            read = [g.name for _, x in below for g in gates_of(x.strip(" -*+"), 1, alone, True)]
            names = [n for n in read if n.lower() not in gates and re.fullmatch(r"[\w-]+", n)
                     and n != "CI"]  # fmt: skip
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
