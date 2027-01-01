"""The forms a pack may have, and how each is read (conventions/packs.md).

Another form is one more entry of FORMS: how it is recognised and how it is read. The
order matters: the first form that recognises a file reads it.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass

from ingest.engine_route import ENGINES, engine_named, model_fits

from . import header as yaml_header
from . import headings as search
from . import keys, layouts, outline, parts, written
from .acceptance import acceptance, constraints, ids_in, listed, reads_label
from .chapters import for_people, holds_the_prompts
from .markdown import (
    ITEM,
    PLAIN_LABEL,
    Heading,
    Section,
    blocks,
    fenced,
    fences,
    heading,
    headings,
    named,
    open_fence,
    plain,
    sections,
    uncommented,
    words,
)
from .model import Named, Pack, Prompt

MAX_LINE = 10_000  # characters; a longer one is no prose
ROLES = ("backend", "frontend", "review", "triage")

SETTINGS = {
    "engine": "engine", "tool": "engine", "model": "model", "role": "role",
    "repository": "repository", "repo": "repository",
}  # fmt: skip
_SETTING = re.compile(
    rf"^\s*(?:[-*+]\s+)?[*_]{{0,2}}({'|'.join(SETTINGS)})\s*[*_]{{0,2}}\s*:\s*[*_]{{0,2}}\s*(\S.*)$",
    re.I,
)
CHAINED = {
    "context": "Context", "background": "Context",
    "objective": "Objective",
    "constraints": "Constraints", "constraint ids": "Constraints",
    "constraints by id": "Constraints", "constraints by id only": "Constraints",
    "steps": "Steps", "implementation steps": "Steps",
    "acceptance criteria": "Acceptance Criteria", "acceptance": "Acceptance Criteria",
    "out of scope": "Out-of-scope", "non goals": "Out-of-scope",
    "idempotency note": "Idempotency Note", "idempotency": "Idempotency Note",
}  # fmt: skip
SIX_PART = {
    "goal": "Goal",
    "you will need": "You will need", "what you will need": "You will need",
    "steps": "Steps",
    "expected": "Expected", "expected result": "Expected",
    "if it fails": "If it fails",
    "acceptance": "Acceptance", "acceptance criteria": "Acceptance",
}  # fmt: skip
_PROMPT = re.compile(
    r"^(?:prompt|p)[\s#]*(\d+(?:\.\d+)*[a-z]?)(?:\s*(?:/|of)\s*\d+)?\b\s*(?:[—–:.)|·-]+\s*(.*))?$",
    re.I,
)
# STOP, 🛑 STOP gate, **STOP** — …, STOP here
_STOP = re.compile(r"^\s*(?:#{1,6}\s+)?(?:>\s*)?(?:[^\w\s]{1,4}\s*)?(?:\*\*|__)?\W{0,3}"
                   r"(?:STOP(?:\s+(?:gate|here)\b|\s*(?:\*\*|__)|\s*[:.—–-]|\s*$)|"
                   r"stop\s+gate\b)", re.I)  # fmt: skip
_LEAD = r"^\s*(?:(?:[-*+]|\d{1,3}[.)])\s+(?:\[[ xX]\]\s+)?)?"
_ROW = re.compile(_LEAD + r"\*\*([A-Z]{1,4})-?(\d{1,3}[a-z]?)\s*[·•:—–.-]\s*(.+?)\*\*\s*(.*)$")
_ROWLIKE = re.compile(_LEAD + r"\*\*([A-Z]{1,4})-?(\d{1,3}[a-z]?)\b")
_ACCEPT = re.compile(r"(\*{1,2}|_{1,2})Accept(?:ance)?\b[^*_]{0,60}\1:?", re.I)
_TOOL = r"(Claude[ _-]?Design|Figma(?:[ _-]?Make)?|Lovable)"
# the title of a pack for such a tool, not of work that has to do with one
_DESIGN_TITLE = re.compile(
    rf"\b(?:prompts?|prompt\s+pack|pack)\b.{{0,40}}\b(?:for|in|into|with|via)\s+{_TOOL}\b|"
    rf"^\W*{_TOOL}\s+(?:prompts?|pack)\b|^\W*{_TOOL}\s*(?:$|[:—–|]|-\s)", re.I)  # fmt: skip
_DESIGN_USE = re.compile(
    rf"\b(?:paste|copy|enter|send|run|use|give)\b[^.;:(\n]{{0,60}}"
    rf"\b(?:prompts?|pack|each|them|these)\b[^.;:(\n]{{0,60}}"
    rf"(?<!\bis )(?<!\bare )\b(?:in|into|to|with)\s+{_TOOL}\b|"
    rf"\bprompts?\b[^.\n]{{0,40}}\b(?:written|meant|made)\s+for\s+{_TOOL}\b|"
    rf"^\W*(?:tool|target|surface|engine)\W*:\W*{_TOOL}\b", re.I)  # fmt: skip
_NOT = re.compile(r"\b(?:not|never|no longer|without)\b|n[’']t\b", re.I)
_HOW_TO = re.compile(r"\bhow to\b|\busage\b|\binstructions?\b|\bbefore you\b")


@dataclass(frozen=True)
class Form:
    name: str
    recognises: Callable[[Pack, dict], bool]
    reads: Callable[[Pack, dict], None]


_PHASE = re.compile(
    r"^\W{0,6}(?:phase|part|pack|stage|sprint|milestone|epic|wave|chapter|"
    r"track)\s+(?:\d[\w.]*|[A-Z]|[IVX]+|one|two|three|four|five|six)(?!\w)",
    re.I,
)
_FOR_PEOPLE = re.compile(
    r"^(?:gap audit|(?:table of )?contents|closing notes?|change ?log|usage|"
    r"how to (?:run|use)\b.*|(?:running|using|about) (?:this|the) .*)$"
)


# --- the file, whatever its form ----------------------------------------------------


def read(path: str, text: str, strict: bool = True) -> Pack:
    """The pack in `text`; what cannot be read is in its problems, with the line. `strict` is
    STRICT=1, the switch of the commands: what an older pack may lack is refused."""
    pack = _read(path, text, strict, own=True)
    # this program's form in another house's words: a section is missing, and nothing is wrong
    if pack.form == "chained" and not strict and pack.problems and pack.absent >= {
            p.message for p in pack.problems}:  # fmt: skip
        other = _read(path, text, strict, own=False)
        return pack if other.problems else other
    return pack


def _read(path: str, text: str, strict: bool, own: bool) -> Pack:
    """`own`: this program's own chained form is read as that, and not like an older pack."""
    pack = Pack(path=path, form="", lines=text.removeprefix("\ufeff").splitlines(), strict=strict)
    pack.raw = list(pack.lines)
    if not text.strip():
        pack.problem(0, "the file is empty")
        return pack
    for i, line in enumerate(pack.lines):
        if len(line) > MAX_LINE:
            pack.problem(i + 1, f"a line of {len(line)} characters: more than {MAX_LINE}, not read")
            pack.lines[i] = ""
    pack.lines, comments, unclosed = uncommented(pack.lines)
    for i in dict.fromkeys(comments):
        pack.note(i + 1, "commented out: not read")
    if unclosed is not None:
        pack.problem(unclosed + 1, "this comment (<!--) is never closed: everything below it "
                                   "would be left out")  # fmt: skip
    if found := _as_written(pack, own):
        return _read_written(pack, found)
    named_ = search.find(pack.lines).marks
    head = yaml_header.read(pack)
    tool = _design_tool(pack, head)
    if tool:
        pack.form = "design tool"
        pack.problem(tool[1], f"written for a design tool ({tool[0]}): that is no code work, the "
                              "swarm does not run it (if it is code work, say `engine: local`, "
                              "`claude` or `codex` in the header)")  # fmt: skip
        return pack
    asked = head["form"].text().strip().lower() if "form" in head else ""
    form = next((f for f in FORMS if f.name == asked), None)
    if asked and form is None:
        pack.problem(head["form"].line, f"no form `{asked}`: one of "
                     + ", ".join(f.name for f in FORMS))  # fmt: skip
        return pack
    form = form or next(f for f in FORMS if f.recognises(pack, head))
    pack.form = form.name
    _header(pack, head)
    broken = open_fence(pack.lines)
    if broken is not None:
        pack.problem(
            broken + 1,
            "this fence is never closed: everything below it counts as code (a block that "
            "holds fences needs four backticks)",
        )
    form.reads(pack, head)
    _check_prompts(pack, head)
    if form.name == "plain":
        _no_phases(pack)
        _none_unread(pack, bool(named_))
    if len(named_) != len(pack.prompts) and named_ and not pack.problems:
        shown = ", ".join(m.number for m in named_[:5]) + (", …" if len(named_) > 5 else "")
        pack.problem(named_[0].at + 1, f"{len(named_)} headings name a prompt ({shown}) and "
                     f"{len(pack.prompts)} prompts were read: which are they? (without `form:` "
                     "these headings are the prompts)")  # fmt: skip
    return pack


def _no_phases(pack: Pack) -> None:
    """In a plain pack every `##` is a prompt. A phase is none, nor is a note for people: such
    a file has its prompts elsewhere."""
    for prompt in pack.prompts:
        what = ("a phase or a part" if _PHASE.match(prompt.title) else
                "a note for people" if _FOR_PEOPLE.search(words(prompt.title))
                or not pack.strict and for_people(prompt.title)
                else "the chapter of the prompts" if holds_the_prompts(prompt.title)
                else "")  # fmt: skip
        if what:
            pack.problem(prompt.line, f"“{prompt.title}” reads like {what}, and that is no prompt: "
                                      "name the prompts by headings (## Prompt 1 — …)")  # fmt: skip


def _none_unread(pack: Pack, named_: bool) -> None:
    """No heading names a prompt in a way that is understood, but something speaks of one."""
    if (at := search.in_fences(pack.lines)) is not None:
        pack.problem(at + 1, "the headings of the prompts stand in a fenced block: take them out "
                             "of it, or no prompt is found")  # fmt: skip
    for h in headings(pack.lines) if not named_ else ():
        if search.says_prompt(h.title):
            pack.problem(h.at + 1, f"“{h.title}” speaks of a prompt and it is not clear which one "
                                   "begins here (## Prompt 3 — …)")  # fmt: skip


# --- packs as they were written before this program -----------------------------------------


def _as_written(pack: Pack, own_form: bool) -> outline.Found | None:
    """The prompts that headings name, when the pack is not in this program's own chained form
    (a header at the very top, prompts counted 1, 2, 3 on one level), and its header does not
    say its `form:`."""
    lines = list(pack.lines)
    span = yaml_header.find(lines)
    own = "\n".join(lines[span[0].start : span[0].stop]) if span else ""
    for i in span[1] if span else ():
        lines[i] = ""
    if re.search(r"(?m)^form[ \t]*:", own):
        return None
    found = search.find(outline.underlined(outline.mended(lines)[0]), own)
    found.title = own
    if not pack.strict and _older_header(own):
        own_form = False
    if not found.marks or (own_form and span and _is_own(pack, span[1], own, found)):
        return None
    return found


def _older_header(own: str) -> bool:
    """Whether a header has a key that only a pack of before has: `invariants-in-scope`."""
    for m in re.finditer(r"(?m)^[ \t]*(?:-[ \t]+)?([A-Za-z][\w ./&-]*?)[ \t]*(?:\([^()\n]*\))?:",
                         own):  # fmt: skip
        name = re.sub(r"[\s-]+", "_", m[1].lower())
        if name not in yaml_header.KEYS and keys.fact_of(m[1])[1]:
            return True
    return False


def _is_own(pack: Pack, span: range, own: str, found: outline.Found) -> bool:
    """This program's own chained form: its header at the very top, its prompts counted 1, 2, 3
    on one level, with the sections it asks for."""
    top = next(i for i, line in enumerate(pack.lines) if line.strip())
    name = re.search(r"(?m)^pack[ \t]*:[ \t]*[\"']?(.*?)[\"']?[ \t]*(?:#.*)?$", own)
    if not re.search(r"(?m)^(?:pack|program|number|engine|adrs|invariants|gates)[ \t]*:", own):
        return False  # author, date: whatever else stands at the top of a file
    if span.start != top or (name and (not name[1] or re.fullmatch(r"[\d.]+", name[1]))):
        return False
    heads = headings(pack.lines)
    title = outline.title_of(heads)
    said = [(h, m) for h in heads if h is not title and (m := _PROMPT.match(h.title))]
    if len({h.level for h, _ in said}) != 1 or [(h.at, m[1]) for h, m in said] != [
        (m.at, re.sub(r"^P(?=\d)", "", m.number, flags=re.I)) for m in found.marks
    ]:
        return False
    first = found.marks[0]
    below = pack.lines[first.at + 1 :]
    if any((h := heading(line)) and h[0] > first.level and named(h[1], CHAINED) for line in below):
        return True  # in a fence too: a prompt may stand in one
    return bool(re.search(r"(?m)^program[ \t]*:", own)) and not outline.like_a_prompt(below)


def _read_written(pack: Pack, found: outline.Found) -> Pack:
    text = list(pack.lines)
    pack.lines, mended = outline.mended(pack.lines)
    pack.lines = outline.underlined(pack.lines)
    for first, last in mended:
        pack.note(first + 1, "this block holds blocks with as many backticks: it is read as one, "
                             f"up to line {last + 1}")  # fmt: skip
    tool = _design_tool(pack, {})
    if tool:
        pack.form = "design tool"
        pack.problem(tool[1], f"written for a design tool ({tool[0]}): that is no code work, the "
                              "swarm does not run it (if it is code work, say `engine: local`, "
                              "`claude` or `codex` in the header)")  # fmt: skip
        return pack
    written.read(pack, found.marks[0].at)
    at = {m.at for m in found.marks}
    if found.kind != "bold" and len([h for h in headings(pack.lines) if h.at in at]) < len(at):
        found = search.find(pack.lines, found.title)  # half a fence in the header hides them
    if not found.marks:
        at = open_fence(pack.lines)
        pack.form = layouts.FORM
        pack.problem((at or 0) + 1, "this fence is never closed, and prompts stand below it")
        return pack
    layouts.read(pack, text, found)
    for prompt in pack.prompts:
        _set_above(pack, prompt)
        parts.read(pack, prompt)
    return pack


_MODEL_ID = re.compile(r"[\w.:/-]*\d[\w.:/-]*")


def _set_above(pack: Pack, prompt: Prompt) -> None:
    """`Engine: codex` right under the heading of a prompt: only what surely names one, for an
    older pack can have an engine of its own (`Engine: V8`)."""
    for i in range(prompt.line, prompt.span.stop):
        line = " ".join(pack.lines[i].split())
        if not line:
            continue
        found = [m for m in map(_SETTING.match, re.split(r" [|·] ", line)) if m]
        if not found:
            return
        for m in found:
            key, value = SETTINGS[m[1].lower()], _value_of(m)
            if key == "engine" and not prompt.engine and engine_named(value):
                prompt.engine = engine_named(value) or ""
            elif key == "role" and not prompt.role and value.lower() in ROLES:
                prompt.role = value.lower()
            elif key == "model" and not prompt.model and _MODEL_ID.fullmatch(value):
                prompt.model = value
            else:
                continue
            pack.settings.add(i)
    if prompt.model and not model_fits(pack.engine_of(prompt), pack.model_of(prompt)):
        pack.problem(prompt.line, f"prompt {prompt.number}: engine {pack.engine_of(prompt)} does "
                                  f"not run `{pack.model_of(prompt)}`")  # fmt: skip


def _design_tool(pack: Pack, head: dict) -> tuple[str, int] | None:
    """The design tool a pack is written for, and the line that says so. A mention
    alone says nothing: the header, the title or the instructions for its use do."""

    def named(m: re.Match) -> str:
        return next(g for g in m.groups() if g)

    if "engine" in head:
        if m := re.search(_TOOL, head["engine"].text(), re.I):
            return m[1], head["engine"].line
        if engine_named(head["engine"].text()):
            return None
    heads = headings(pack.lines)
    title = next((h for h in heads if h.level == 1), None)
    titles = [(title.title, title.at + 1)] if title else []
    if "title" in head:
        titles.append((head["title"].text(), head["title"].line))
    for text, line in titles:
        if m := _DESIGN_TITLE.search(text):
            return named(m), line
    below = [h for h in heads if h.level > 1]
    spans = [range(0, below[0].at if below else len(pack.lines))]
    for h, after in zip(below, [*below[1:], None], strict=False):
        if _HOW_TO.search(words(h.title)):
            spans.append(range(h.at, after.at if after else len(pack.lines)))
    for i in (i for span in spans for i in span):
        m = _DESIGN_USE.search(pack.lines[i])
        if m and not _NOT.search(pack.lines[i]):
            return named(m), i + 1
    return None


def _first(section: Section) -> str:
    """The first line of a section, for a title; an empty section has none."""
    return plain((section.text().splitlines() or [""])[0])[:120]


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9.]+", "-", text.lower()).strip("-.")[:64]


def _header(pack: Pack, head: dict) -> None:
    """What the header says about the whole pack."""
    text = {key: value.text().strip() for key, value in head.items()}
    number = text.get("number", "") or (text.get("name", "") if text.get("name", "").isdecimal()
                                        else "")  # fmt: skip
    if number:
        if number.isdecimal():
            pack.number = int(number)
        else:
            line = head["number"].line
            pack.problem(line, f"a pack's number is its place in the program, not `{number}`")
    pack.program, pack.title = slug(text.get("program", "")), text.get("title", "")
    stem = re.sub(r"\.[^.]*$", "", pack.path.replace("\\", "/").rsplit("/", 1)[-1])
    name = text.get("name", "")
    if name.isdecimal():
        name = f"{pack.program or slug(stem)}-{name}"
    pack.name = slug(name or stem)
    if "engine" in head:
        pack.engine = _engine(pack, text["engine"], head["engine"].line)
    pack.model, pack.role = text.get("model", ""), text.get("role", "").lower()
    if "repository" in head:
        pack.repository = _repository(pack, text["repository"], head["repository"].line)
    for key in ("adrs", "invariants"):
        if key in head:
            setattr(pack, key, yaml_header.assigned(pack, head[key], key))
    pack.gates = _gate_list(pack, head, "gates")
    pack.allow_missing_gates = [n.name for n in _gate_list(pack, head, "allow_missing_gates")]
    if "depends_on" in head:
        pack.depends_on = [n.name for n in head["depends_on"].names(pack)]
        pack.depends_at = head["depends_on"].line
    if "migrations" in head:
        pack.migrations = head["migrations"].names(pack)


def _gate_list(pack: Pack, head: dict, key: str) -> list[Named]:
    found = head[key].names(pack) if key in head else []
    for gate in found if key in head and head[key].text() else ():
        if re.search(r"[\s;|&+]", gate.name):  # lint and unit
            pack.problem(gate.line, f"is `{gate.name}` one gate? Write the names in a list: "
                                    "[lint, unit]")  # fmt: skip
    return found


def _engine(pack: Pack, text: str, line: int) -> str:
    engine = engine_named(plain(text))
    if engine is None:
        pack.problem(line, f"no engine `{plain(text)}`: one of {', '.join(ENGINES)}")
    return engine or ""


def _repository(pack: Pack, text: str, line: int) -> str:
    """`name`, `owner/name` or an address of one -> without the address."""
    text = plain(text)
    m = re.fullmatch(
        r"(?:https?://[^/\s]+/|git@[^:\s]+:)?([\w.-]+(?:/[\w.-]+)??)(?:\.git)?/?", text
    )
    if not m:
        pack.problem(line, f"no repository: `{text}` (a name, owner/name or its address)")
    return m[1] if m else ""


def _check_prompts(pack: Pack, head: dict) -> None:
    if not pack.prompts and not pack.problems:
        pack.problem(0, "no prompt found")
    count = head["prompts"].value if "prompts" in head else ""
    if not isinstance(count, str) or count.strip().isdecimal():
        said = int(count) if isinstance(count, str) else len(count)
        if said != len(pack.prompts):
            pack.problem(head["prompts"].line, f"the header says {said} prompts, "
                                               f"{len(pack.prompts)} are here")  # fmt: skip
    if pack.role and pack.role not in ROLES:
        pack.problem(head["role"].line, f"no role `{pack.role}`: one of {', '.join(ROLES)}")
    if pack.model and not model_fits(pack.engine, pack.model):
        pack.problem(head["model"].line, f"engine {pack.engine} does not run `{pack.model}`")
    for prompt in pack.prompts:
        engine, model = pack.engine_of(prompt), pack.model_of(prompt)
        if (prompt.engine or prompt.model) and not model_fits(engine, model):
            pack.problem(
                prompt.line, f"prompt {prompt.number}: engine {engine} does not run `{model}`"
            )


# --- what the forms share -----------------------------------------------------------


def _settings(pack: Pack, prompt: Prompt, span: range) -> range:
    """`Engine: codex` and the like, on the lines right under a prompt's heading, into
    the prompt. -> the lines below the last of them. A sentence that begins with such a
    word is text; a short value that is none is a problem."""
    seen = span.start
    first: dict[str, str] = {}
    for i in span:
        line = " ".join(pack.lines[i].split())
        if not line:
            continue
        parts = re.split(r" [|·] ", line)
        settings = [m for m in map(_SETTING.match, parts) if m]
        if len(settings) < len(parts):
            label = PLAIN_LABEL.match(line)
            if label and label[2] and not (
                    named(label[1], {**CHAINED, **SIX_PART}) or reads_label(line)):  # fmt: skip
                continue  # Size: S between two settings
            break
        if any(len(_value_of(m).split()) > 4 for m in settings):
            break
        for m in settings:
            key, value = SETTINGS[m[1].lower()], _value_of(m)
            if first.setdefault(key, value) != value:
                pack.problem(i + 1, f"prompt {prompt.number}: `{m[1]}` is here a second time, and "
                                    "otherwise")  # fmt: skip
            _setting(pack, prompt, key, value, i + 1)
        seen = i + 1
        pack.settings.add(i)
    return range(seen, span.stop)


def _value_of(m: re.Match) -> str:
    """Without what explains it: `codex (the ledger is hard)`, `claude — needs care`."""
    value = re.sub(r" \([^()]*\)$", "", plain(m[2]))
    return re.split(r" [—–-]{1,2} ", value)[0].strip("*_ ")


def _setting(pack: Pack, prompt: Prompt, key: str, value: str, line: int) -> None:
    if key == "engine":
        prompt.engine = _engine(pack, value, line)
    elif key == "repository":
        prompt.repository = _repository(pack, value, line)
    elif key == "model" and " " in value:
        pack.problem(line, f"no model's name: `{value}` (its ID, like claude-opus-5)")
    elif key == "model":
        prompt.model = value
    elif value.lower() in ROLES:
        prompt.role = value.lower()
    else:
        pack.problem(line, f"no role `{value}`: one of {', '.join(ROLES)}")


def _sections_of(pack: Pack, prompt: Prompt, span: range, names: dict[str, str],
                 required: bool = True) -> dict[str, Section]:  # fmt: skip
    """The settings and the named sections of one prompt. A prompt may stand in one
    fenced block (ready to be copied): then the block is read."""
    span = _settings(pack, prompt, span)
    found = sections(pack.lines, span, names)
    if not found:
        fenced_in = [range(span.start + a + 1, span.start + b)
                     for a, b in fences(pack.lines[span.start : span.stop])]  # fmt: skip
        inner = [b for b in fenced_in if sections(pack.lines, b, names)]
        if len(inner) == 1:
            span = _settings(pack, prompt, inner[0])
            found = sections(pack.lines, span, names)
    by_name: dict[str, Section] = {}
    for section in found:
        if section.name in by_name:
            first = by_name[section.name].at + 1
            pack.problem(section.at + 1, f"prompt {prompt.number} has a second section "
                                         f"“{section.name}”, first in line {first}")  # fmt: skip
            continue
        by_name[section.name] = section
        if required and not section.text():
            pack.problem(section.at + 1, f"prompt {prompt.number}: “{section.name}” is empty")
    if required:
        for name in dict.fromkeys(names.values()):
            if name not in by_name:
                pack.lacks(prompt.line, f"prompt {prompt.number} has no section “{name}”")
    prompt.span = span
    return by_name


def _bind(prompts: list[Prompt], names: list[Named]) -> None:
    for prompt in prompts:
        there = {c.name for c in prompt.constraints}
        prompt.constraints += [name for name in names if name.name not in there]


def _listed(pack: Pack, prompt: Prompt, but: Section | None = None) -> None:
    """The lists of constraints a prompt has beside its section of that name."""
    skip = {i for i, _ in but.lines} if but else set()
    _bind([prompt], listed([(i, pack.lines[i]) for i in prompt.span if i not in skip], pack))


def _shared(pack: Pack, spans: list[range], prompts: list[Prompt]) -> None:
    """Text that goes to several prompts: a list of constraints in it binds them all."""
    pack.shared += spans
    _bind(prompts, listed([(i, pack.lines[i]) for span in spans for i in span], pack))


def _text(pack: Pack, span: range) -> str:
    return "\n".join(pack.lines[span.start : span.stop]).strip()


def _above(pack: Pack, end: int) -> str:
    """The text above the first prompt, without the title: every prompt gets it."""
    lines = pack.lines[:end]
    title = next((h for h in headings(lines) if h.level == 1), None)
    if title:
        pack.title = pack.title or title.title
        lines = lines[: title.at] + lines[title.at + 1 :]
    return "\n".join(lines).strip()


def _in_order(pack: Pack, gaps: bool, prompts: list[Prompt] | None = None) -> None:
    """Numbers rise by one; a number twice or a step back is always a problem."""
    seen: dict[str, int] = {}
    before: Prompt | None = None
    for prompt in pack.prompts if prompts is None else prompts:
        if prompt.number in seen:
            pack.problem(prompt.line, f"prompt {prompt.number} is here a second time, first in "
                                      f"line {seen[prompt.number]}")  # fmt: skip
        elif before and _rank(prompt.number) < _rank(before.number):
            pack.problem(prompt.line, f"prompt {prompt.number} comes after {before.number}")
        elif before and gaps and not _next(before.number, prompt.number):
            pack.problem(prompt.line, f"prompt {prompt.number} follows {before.number}: one is "
                                      "missing")  # fmt: skip
        seen.setdefault(prompt.number, prompt.line)
        before = prompt


def _rank(number: str) -> list[tuple[int, str]]:
    parts = re.findall(r"([A-Z]*)(\d+)([a-z]?)", number)
    return [(int(digits), letter) for _, digits, letter in parts]


def _next(a: str, b: str) -> bool:
    x, y = _rank(a), _rank(b)
    if len(x) != len(y):
        return True  # 2 -> 2.1, 2.3 -> 3
    i = next((i for i in range(len(x)) if x[i] != y[i]), len(x) - 1)
    (n, p), (m, q) = x[i], y[i]
    return m == n + 1 or (m == n and ord(q or "`") == ord(p or "`") + 1)


# --- PHC's chained pack ---------------------------------------------------------------


def _chained_marks(pack: Pack) -> list[tuple[int, str, Heading | None]]:
    """(index, kind, heading) of what divides the file from the first prompt on: prompts,
    the checklist, the STOP gate, and any other heading of a prompt's level or above."""
    heads = headings(pack.lines)
    prompts = [h for h in heads if _PROMPT.match(h.title)]
    if not prompts:
        return []
    level = prompts[0].level
    # a deeper heading is the pack's checklist only when there is one: each prompt may
    # have its own
    deep = [h for h in heads if h.level > level and "completion checklist" in words(h.title)]
    marks: list[tuple[int, str, Heading | None]] = []
    for h in heads:
        name = words(h.title)
        if h.at < prompts[0].at:
            continue
        if h in prompts and h.level == level:
            marks.append((h.at, "prompt", h))
        elif h.level <= level and (name == "checklist" or "completion checklist" in name):
            marks.append((h.at, "checklist", h))
        elif h in deep and ("pack" in name.split() or len(deep) == 1):
            marks.append((h.at, "checklist", h))
        elif h.level <= level and _STOP.match(h.title):
            marks.append((h.at, "stop", h))
        elif h.level <= level and not named(h.title, CHAINED):
            marks.append((h.at, "other", h))
    if not any(kind == "stop" for _, kind, _ in marks):  # a line of its own, then
        checklist = max((at for at, kind, _ in marks if kind == "checklist"), default=None)
        skip = fenced(pack.lines)
        if checklist is not None:
            for i in range(checklist + 1, len(pack.lines)):
                line = pack.lines[i]
                if i not in skip and "STOP" in line and not ITEM.match(line) and _STOP.match(line):
                    marks.append((i, "stop", None))
                    break
    return sorted(marks, key=lambda mark: mark[0])


def _is_chained(pack: Pack, head: dict) -> bool:
    if _chained_marks(pack):
        return True
    found = {s.name for s in sections(pack.lines, range(len(pack.lines)), CHAINED)}
    return len({"Objective", "Idempotency Note", "Out-of-scope"} & found) > 1


def _read_chained(pack: Pack, head: dict) -> None:
    if not head:
        if not pack.problems:
            pack.problem(1, "no YAML header: a chained pack begins with one (---, pack: …, ---)")
    elif "name" not in head:
        pack.problem(1, "the header does not name the pack (pack: …)")
    marks = _chained_marks(pack)
    if not marks:
        pack.problem(
            0,
            "no prompt found: each begins with a heading like `## Prompt 1 — title` "
            "(a pack of another form says so in its header: `form: plain`)",
        )
        return
    ends = [mark[0] for mark in marks[1:]] + [len(pack.lines)]
    done = ""  # the checklist or the STOP gate, once passed
    for (at, kind, h), end in zip(marks, ends, strict=True):
        span = range(at + 1, end)
        if kind == "prompt" and h:
            m = _PROMPT.match(h.title)
            number, title = (m[1], (m[2] or "").strip()) if m else ("", "")
            if done:
                pack.problem(at + 1, f"prompt {number} comes after {done}")
            pack.prompts.append(_chained_prompt(pack, number, title, at, span))
        elif kind == "checklist":
            if pack.checklist:
                pack.problem(at + 1, "a second completion checklist")
            if pack.stop:
                pack.problem(at + 1, "the completion checklist comes after the STOP gate")
            pack.checklist += _checklist(pack, span)
            done = done or "the completion checklist"
            if not pack.checklist:
                pack.problem(at + 1, "the completion checklist has no item")
        elif kind == "stop":
            if pack.stop:
                pack.problem(at + 1, f"a second STOP gate, the first in line {pack.stop.line}")
            else:
                pack.stop = Named(plain(pack.lines[at].lstrip("#> ")) + "\n" + _text(pack, span),
                                  at + 1)  # fmt: skip
            done = "the STOP gate"
        elif h:
            say = pack.note if done else pack.problem
            say(at + 1, f"“{h.title}” is no prompt, no checklist and no STOP gate"
                        + (": not read" if done else ""))  # fmt: skip
    pack.context = _above(pack, marks[0][0])
    _shared(pack, [range(marks[0][0])], pack.prompts)
    _in_order(pack, gaps=True)
    if not any(kind == "checklist" for _, kind, _ in marks):
        pack.lacks(len(pack.lines), "no completion checklist (`## Pack Completion Checklist`)")
    if pack.stop is None:
        pack.lacks(len(pack.lines), "no STOP gate (`## STOP gate`) at the end")


def _chained_prompt(pack: Pack, number: str, title: str, at: int, span: range) -> Prompt:
    prompt = Prompt(number=number, title=title, line=at + 1, text=_text(pack, span))
    found = _sections_of(pack, prompt, span, CHAINED)
    if not title and "Objective" in found:
        prompt.title = _first(found["Objective"])
    elif not title:
        pack.problem(at + 1, f"prompt {number} has no title")
    if "Constraints" in found:
        prompt.constraints = constraints(found["Constraints"].lines, pack)
    _listed(pack, prompt, found.get("Constraints"))
    accept = found.get("Acceptance Criteria")
    if accept and accept.text():
        read_well = len(pack.problems)
        _accept(pack, prompt, accept.lines)
        if len(pack.problems) == read_well:
            said = words(accept.text())
            if not prompt.tests and not re.search(r"\btests? (?:names? )?(none|n a)\b", said):
                pack.lacks(accept.at + 1, f"prompt {number} names no test (`Tests: none` where "
                                          "there is none)")  # fmt: skip
            if not prompt.gates and not re.search(r"\bgates? (none|n a)\b", said):
                pack.lacks(accept.at + 1, f"prompt {number} lists no CI gate (`CI gates: none` "
                                            "where there is none)")  # fmt: skip
    return prompt


def _accept(pack: Pack, prompt: Prompt, lines: list[tuple[int, str]]) -> None:
    prompt.accept = lines
    prompt.tests, prompt.gates = acceptance(lines, pack)


def _checklist(pack: Pack, span: range) -> list[Named]:
    items: list[Named] = []
    apart = True
    for i in span:
        line = pack.lines[i]
        if m := ITEM.match(line):
            items.append(Named(m[1].strip(), i + 1))
        elif items and line.strip() and (line[:1].isspace() or not apart):
            items[-1] = Named(f"{items[-1].name} {line.strip()}", items[-1].line)
        elif line.strip() and not heading(line) and not re.fullmatch(r"\W+", line):
            pack.note(i + 1, "no item of the checklist: a person reads it, nothing checks it")
        apart = not line.strip() or bool(heading(line))
    return items


# --- the six-part task ------------------------------------------------------------------


def _is_six_part(pack: Pack, head: dict) -> bool:
    found = {s.name for s in sections(pack.lines, range(len(pack.lines)), SIX_PART)}
    return bool({"You will need", "If it fails"} & found) and len(found) >= 3


def _read_six_part(pack: Pack, head: dict) -> None:
    lines = pack.lines
    found = sections(lines, range(len(lines)), SIX_PART)
    if not found:
        pack.problem(0, "no task found: none of " + ", ".join(dict.fromkeys(SIX_PART.values())))
        return
    heads = [h for h in headings(lines) if not named(h.title, SIX_PART)]
    starts: list[tuple[int, str]] = []  # where each task begins, and its title
    parts_at: dict[int, Heading] = {}  # task -> the heading above its own: ## Part 2
    for i, section in enumerate(found):
        before = found[i - 1].at if i else -1
        titles = [h for h in heads if before < h.at < section.at]
        own = heading(lines[section.at])
        if own:
            titles = [h for h in titles if h.level < own[0]]
        if i == 0 or titles:
            if starts and titles[0].level < titles[-1].level:
                parts_at[len(starts)] = titles[0]
            starts.append((titles[-1].at, titles[-1].title) if titles else (section.at, ""))
    pack.context = _above(pack, starts[0][0])
    pack.title = pack.title or starts[0][1]
    parts: list[tuple[range, list[Prompt]]] = [(range(starts[0][0]), pack.prompts)]
    ends = [parts_at[n].at if n in parts_at else at for n, (at, _) in enumerate(starts) if n]
    part = ""  # what such a heading says to the tasks below it
    for n, ((at, title), end) in enumerate(zip(starts, [*ends, len(lines)], strict=True), 1):
        if above := parts_at.get(n - 1):
            text = _text(pack, range(above.at + 1, at))
            part = f"# {above.title}\n\n{text}" if text else ""
            parts.append((range(above.at + 1, at), []))
        m = _PROMPT.match(title) or re.match(
            r"^(?:task|step)\s*(\d+)\s*[—–:.)-]*\s*(.*)$", title, re.I
        )
        titled = (h := heading(lines[at])) and not named(h[1], SIX_PART)
        prompt = Prompt(number=str(n), title=(m[2] if m else title) or "", line=at + 1)
        span = range(at + 1 if titled else at, end)
        prompt.text = "\n\n".join(t for t in (part, _text(pack, span)) if t)
        six = _sections_of(pack, prompt, span, SIX_PART)
        if not prompt.title and "Goal" in six:
            prompt.title = _first(six["Goal"])
        if "Acceptance" in six:
            _accept(pack, prompt, six["Acceptance"].lines)
        prompt.constraints = _bound(pack, [(i, lines[i]) for i in span])
        _listed(pack, prompt)
        pack.prompts.append(prompt)
        if len(parts) > 1:
            parts[-1][1].append(prompt)
    for shared, prompts in parts:
        _shared(pack, [shared], prompts)


def _bound(pack: Pack, lines: list[tuple[int, str]]) -> list[Named]:
    """The IDs a prompt of a free form names anywhere: ADRs and invariants."""
    found: dict[str, Named] = {}
    for block in blocks(lines):
        for name in ids_in(block.text, lambda why, block=block: pack.problem(block.line(), why)):
            if name.startswith(("INV-", "ADR-")):
                at = block.text.find(name)
                found.setdefault(name, Named(name, block.line(max(at, 0))))
    return list(found.values())


# --- the loop charter -------------------------------------------------------------------


def _rows(pack: Pack) -> list[tuple[int, re.Match]]:
    skip = fenced(pack.lines)
    found = ((i, _ROW.match(line)) for i, line in enumerate(pack.lines) if i not in skip)
    return [(i, m) for i, m in found if m]


def _is_charter(pack: Pack, head: dict) -> bool:
    """Rows with *Accept:*; or two rows and more, no list items and no prompts of a
    plain pack below them."""
    rows = _rows(pack)
    if not rows:  # rows that are written otherwise: each a problem, not a plain pack's text
        skip = fenced(pack.lines)
        like = [i for i, line in enumerate(pack.lines) if i not in skip and _ROWLIKE.match(line)]
        return any(_ACCEPT.search(line) for i in like for line in _paragraph(pack.lines, i))
    if any(_ACCEPT.search(line) for line in pack.lines[rows[0][0] :]):
        return True
    below = any(h.level == 2 and h.at > rows[0][0] for h in headings(pack.lines))
    return len(rows) > 1 and not below and not any(ITEM.match(pack.lines[i]) for i, _ in rows)


def _paragraph(lines: list[str], at: int) -> list[str]:
    end = next((i for i in range(at, len(lines)) if not lines[i].strip()), len(lines))
    return lines[at:end]


def _read_charter(pack: Pack, head: dict) -> None:
    lines, rows = pack.lines, _rows(pack)
    letters = {m[1] for _, m in rows}
    numbers = {m[1] + m[2] for _, m in rows}
    skip = fenced(lines)
    known = {i for i, _ in rows}
    broken: set[int] = set()
    for i, line in enumerate(lines):
        m = None if i in skip or i in known else _ROWLIKE.match(line)
        if not m or m[1] + m[2] in numbers:  # it speaks of that row
            continue
        paragraph = _paragraph(lines, i)
        if m[1] in letters or any(_ACCEPT.search(one) for one in paragraph):
            broken.update(range(i, i + len(paragraph)))
            pack.problem(i + 1, f"looks like a row, but is not written **{m[1]}{m[2]} · title.**")
    if not rows:
        if not broken:
            pack.problem(0, "no row found: each begins like **P1 · title.**")
        return
    stops = sorted(
        known | broken | {h.at for h in headings(lines) if h.at > rows[0][0]} | {len(lines)}
    )
    common, shared = [_above(pack, rows[0][0])], [range(rows[0][0])]
    ends = []
    for i, m in rows:
        end = next(stop for stop in stops if stop > i)
        ends.append(end)
        number = f"{m[1]}{m[2]}"
        prompt = Prompt(number=number, title=plain(m[3]).rstrip("."), line=i + 1)
        body_lines = [(i, m[4]), *((n, lines[n]) for n in range(i + 1, end))]
        _settings(pack, prompt, range(i + 1, end))
        prompt.text = "\n".join(line for _, line in body_lines).strip()
        if not prompt.text:
            pack.problem(i + 1, f"row {number} says nothing but its title")
        accept: list[tuple[int, str]] = []
        for at, line in body_lines:
            if accept:
                accept.append((at, line))
            elif a := _ACCEPT.search(line):
                accept.append((at, line[a.end() :]))
        if not accept:
            pack.note(i + 1, f"row {number} has no *Accept:*: only the repository's own checks "
                             "judge it")  # fmt: skip
        elif not any(line.strip() for _, line in accept):
            pack.problem(accept[0][0] + 1, f"row {number}: *Accept:* is empty")
        _accept(pack, prompt, accept)
        prompt.span = range(i, end)
        prompt.constraints = _bound(pack, body_lines)
        _bind([prompt], listed(body_lines, pack))
        pack.prompts.append(prompt)
    # what stands between and after the rows, under a heading, is for all of them too
    for end, after in zip(ends, [i for i, _ in rows[1:]] + [len(lines)], strict=True):
        between = [lines[n] for n in range(end, after) if n not in broken]
        for n in range(end, after):
            if n not in skip and n not in broken and _ACCEPT.search(lines[n]):
                pack.problem(
                    n + 1, "this *Accept:* belongs to no row: a row ends at the next heading"
                )
        if any(line.strip() and not heading(line) for line in between):
            common.append("\n".join(between).strip())
            shared.append(range(end, after))
    pack.context = "\n\n".join(part for part in common if part)
    _shared(pack, shared, pack.prompts)
    for letter in sorted(letters):
        _in_order(pack, False, [p for p in pack.prompts if re.match(rf"{letter}\d", p.number)])


# --- plain Markdown -----------------------------------------------------------------------


def _no_work(title: str) -> bool:
    """A part of a prompt, the checklist or the STOP gate, by its heading."""
    return bool(named(title, {**CHAINED, **SIX_PART}) or _STOP.match(f"## {title}")
                or re.search(r"\bcompletion checklist$|^checklist$|^(?:ci )?gates$",
                             words(title)))  # fmt: skip


def _read_plain(pack: Pack, head: dict) -> None:
    heads = [h for h in headings(pack.lines) if h.level <= 2]
    starts = [h for h in heads if h.level == 2]
    if not starts:
        pack.problem(0, "no prompt found: in a plain pack each second-level heading (##) is one")
        return
    pack.context = _above(pack, starts[0].at)
    parts: list[tuple[range, list[Prompt]]] = [(range(starts[0].at), pack.prompts)]
    part = ""  # what a later first-level heading says to the prompts below it
    n = 0
    for h, after in zip(heads, [*heads[1:], None], strict=True):
        if h.at < starts[0].at:
            continue
        end = after.at if after else len(pack.lines)
        span = range(h.at + 1, end)
        if h.level == 1:
            text = _text(pack, span)
            part = f"# {h.title}\n\n{text}" if text else ""
            parts.append((span, []))
            continue
        if _no_work(h.title):
            pack.problem(h.at + 1, f"“{h.title}” is no task, and in a plain pack each ## heading "
                         "is one: write it with ### in the task it belongs to, or as text above "
                         "the first task")  # fmt: skip
            continue
        n += 1
        prompt = Prompt(number=str(n), title=h.title, line=h.at + 1)
        prompt.text = _text(pack, span)
        if not h.title:
            pack.problem(h.at + 1, f"prompt {n} has no title")
        if not prompt.text:
            pack.problem(h.at + 1, f"prompt {n} “{h.title}” has no text")
        elif part:
            prompt.text = f"{part}\n\n{prompt.text}"
        names = {key: value for key, value in CHAINED.items()
                 if value in ("Constraints", "Acceptance Criteria")}  # fmt: skip
        found = _sections_of(pack, prompt, span, names, required=False)
        if "Acceptance Criteria" in found:
            _accept(pack, prompt, found["Acceptance Criteria"].lines)
        own = found.get("Constraints")
        within = {i for i, _ in own.lines} if own else set()
        rest = _bound(pack, [(i, pack.lines[i]) for i in span if i not in within])
        bound = constraints(own.lines, pack) if own else []
        prompt.constraints = list({n.name: n for n in [*rest, *bound]}.values())
        _listed(pack, prompt, own)
        pack.prompts.append(prompt)
        if len(parts) > 1:
            parts[-1][1].append(prompt)
    for shared, prompts in parts:
        _shared(pack, [shared], prompts)


FORMS = (
    Form("chained", _is_chained, _read_chained),
    Form("charter", _is_charter, _read_charter),
    Form("six-part", _is_six_part, _read_six_part),
    Form("plain", lambda pack, head: True, _read_plain),
)
