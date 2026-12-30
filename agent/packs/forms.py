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
from .acceptance import acceptance, constraints
from .markdown import (
    HEADING,
    ITEM,
    LABEL,
    Heading,
    Section,
    fences,
    headings,
    plain,
    sections,
    words,
)
from .model import ID, Named, Pack, Prompt

ROLES = ("backend", "frontend", "review", "triage")

META = {
    "engine": "engine", "tool": "engine", "model": "model", "role": "role",
    "repository": "repository", "repo": "repository",
}  # fmt: skip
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
_STOP = re.compile(r"^\s*(?:>\s*)?[^\w\s]{0,4}\s*(?:\*\*|__)?\W{0,3}STOP"
                   r"(?:\s+(?:gate|here)\b|\s*(?:\*\*|__)|\s*[:.—–-]|\s*$)", re.I)  # fmt: skip
_ROW = re.compile(
    r"^\s*(?:[-*+]\s+)?\*\*([A-Z]{1,4})-?(\d{1,3}[a-z]?)\s*[·•:—–.-]\s*(.+?)\*\*\s*(.*)$"
)
_ROWLIKE = re.compile(r"^\s*(?:[-*+]\s+)?\*\*([A-Z]{1,4})-?(\d{1,3}[a-z]?)\b")
_ACCEPT = re.compile(r"(\*{1,2}|_{1,2})Accept(?:ance)?\b[^*_]{0,60}\1:?", re.I)
_DESIGN = r"(Claude Design|Figma(?: Make)?|Lovable)"
_DESIGN_TITLE = re.compile(
    rf"\b(?:for|in|into|with|via)\s+{_DESIGN}\b|^{_DESIGN}\b.*\b(?:pack|prompts?)\b|"
    rf"\b{_DESIGN}\s+(?:prompt\s+)?pack\b", re.I)  # fmt: skip
_DESIGN_USE = re.compile(
    rf"\b(?:paste|run|use|enter|send)\b[^.\n]{{0,80}}\b(?:in|into|with|to)\s+{_DESIGN}\b|"
    rf"\b(?:written|meant|made)\s+for\s+{_DESIGN}\b", re.I)  # fmt: skip


@dataclass(frozen=True)
class Form:
    name: str
    recognises: Callable[[Pack, dict, int], bool]
    reads: Callable[[Pack, dict, int], None]


# --- the file, whatever its form ----------------------------------------------------


def read(path: str, text: str) -> Pack:
    """The pack in `text`; what cannot be read is in its problems, with the line."""
    pack = Pack(path=path, form="", lines=text.removeprefix("\ufeff").splitlines())
    if not text.strip():
        pack.problem(0, "the file is empty")
        return pack
    head, body = yaml_header.read(pack)
    tool = _design_tool(pack, head, body)
    if tool:
        pack.form = "design tool"
        pack.problem(tool[1], f"written for a design tool ({tool[0]}): that is no code work, the "
                              "swarm does not run it")  # fmt: skip
        return pack
    asked = head["form"].text().strip().lower() if "form" in head else ""
    form = next((f for f in FORMS if f.name == asked), None)
    if asked and form is None:
        pack.problem(head["form"].line, f"no form `{asked}`: one of "
                     + ", ".join(f.name for f in FORMS))  # fmt: skip
        return pack
    form = form or next(f for f in FORMS if f.recognises(pack, head, body))
    pack.form = form.name
    _header(pack, head)
    form.reads(pack, head, body)
    _check_prompts(pack, head)
    return pack


def _design_tool(pack: Pack, head: dict, body: int) -> tuple[str, int] | None:
    """The design tool a pack is written for, and the line that says so. A mention
    alone says nothing: the header, the title or the instructions above the prompts do."""
    if "engine" in head:
        m = re.search(_DESIGN, head["engine"].text(), re.I)
        if m:
            return m[1], head["engine"].line
        if engine_named(head["engine"].text()):
            return None
    heads = [h for h in headings(pack.lines) if h.at >= body]
    title = next((h for h in heads if h.level == 1), None)
    if title and (m := _DESIGN_TITLE.search(title.title)):
        return next(g for g in m.groups() if g), title.at + 1
    first = next((h.at for h in heads if h.level > 1), len(pack.lines))
    for i in range(body, first):
        if m := _DESIGN_USE.search(pack.lines[i]):
            return next(g for g in m.groups() if g), i + 1
    return None


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9.]+", "-", text.lower()).strip("-.")[:64]


def _header(pack: Pack, head: dict) -> None:
    """What the header says about the whole pack."""
    text = {key: value.text().strip() for key, value in head.items()}
    number = text.get("number", "") or (text.get("name", "") if text.get("name", "").isdigit()
                                        else "")  # fmt: skip
    if number:
        if number.isdigit():
            pack.number = int(number)
        else:
            line = head["number"].line
            pack.problem(line, f"a pack's number is its place in the program, not `{number}`")
    pack.program, pack.title = _slug(text.get("program", "")), text.get("title", "")
    stem = re.sub(r"\.[^.]*$", "", pack.path.replace("\\", "/").rsplit("/", 1)[-1])
    name = text.get("name", "")
    if name.isdigit():
        name = f"{pack.program or _slug(stem)}-{name}"
    pack.name = _slug(name or stem)
    if "engine" in head:
        pack.engine = _engine(pack, text["engine"], head["engine"].line)
    pack.model, pack.role = text.get("model", ""), text.get("role", "").lower()
    if "repository" in head:
        pack.repository = _repository(pack, text["repository"], head["repository"].line)
    for key in ("adrs", "invariants"):
        if key in head:
            setattr(pack, key, yaml_header.assigned(pack, head[key], key))
    if "gates" in head:
        pack.gates = head["gates"].names()
    if "allow_missing_gates" in head:
        pack.allow_missing_gates = [n.name for n in head["allow_missing_gates"].names()]
    if "migrations" in head:
        pack.migrations = head["migrations"].names()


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
    if "prompts" in head and head["prompts"].text().strip().isdigit():
        said = int(head["prompts"].text())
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


def _meta(pack: Pack, prompt: Prompt, found: list[Section]) -> None:
    """`Engine: codex` and the like, between a prompt's heading and its first section."""
    for section in found:
        value = plain(section.lines[0][1]) if section.lines else ""
        line = section.at + 1
        if section.name == "engine":
            prompt.engine = _engine(pack, value, line)
        elif section.name == "repository":
            prompt.repository = _repository(pack, value, line)
        elif section.name == "model":
            prompt.model = value
        elif value.lower() in ROLES:
            prompt.role = value.lower()
        else:
            pack.problem(line, f"no role `{value}`: one of {', '.join(ROLES)}")


def _split(pack: Pack, span: range, names: dict[str, str]) -> tuple[list[Section], list[Section]]:
    """(the settings above the first section, the sections)"""
    found = sections(pack.lines, span, {**META, **names})
    first = next((i for i, s in enumerate(found) if s.name not in META.values()), len(found))
    named = [s for s in found[first:] if s.name not in META.values()]
    # a line like `Model: …` inside a section is that section's text
    for i, section in enumerate(found[first:], first):
        if section.name in META.values():
            owner = [s for s in found[first:i] if s.name not in META.values()][-1]
            owner.lines += [(section.at, pack.lines[section.at]), *section.lines[1:]]
    return found[:first], named


def _sections_of(pack: Pack, prompt: Prompt, span: range, names: dict[str, str],
                 required: bool = True) -> dict[str, Section]:  # fmt: skip
    """The named sections of one prompt. A prompt may stand in one fenced block (ready
    to be copied): then the block is read."""
    meta, found = _split(pack, span, names)
    if not found:
        blocks = [range(span.start + a + 1, span.start + b)
                  for a, b in fences(pack.lines[span.start : span.stop])]  # fmt: skip
        inner = [b for b in blocks if _split(pack, b, names)[1]]
        if len(inner) == 1:
            more, found = _split(pack, inner[0], names)
            meta += more
    _meta(pack, prompt, meta)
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
                pack.problem(prompt.line, f"prompt {prompt.number} has no section “{name}”")
    return by_name


def _text(pack: Pack, span: range) -> str:
    return "\n".join(pack.lines[span.start : span.stop]).strip()


def _above(pack: Pack, body: int, end: int) -> str:
    """The text above the first prompt, without the title."""
    lines = pack.lines[body:end]
    title = next((h for h in headings(lines) if h.level == 1), None)
    if title:
        pack.title = pack.title or title.title
        lines = lines[: title.at] + lines[title.at + 1 :]
    return "\n".join(lines).strip()


def _in_order(pack: Pack, gaps: bool) -> None:
    """Numbers rise by one; a number twice or a step back is always a problem."""
    seen: dict[str, int] = {}
    before: Prompt | None = None
    for prompt in pack.prompts:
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


def _chained_marks(pack: Pack, body: int) -> list[tuple[int, str, Heading | None]]:
    """(index, kind, heading) of what divides the file: prompts, the checklist, the
    STOP gate, and any other heading of a prompt's level or above."""
    heads = [h for h in headings(pack.lines) if h.at >= body]
    prompts = [h for h in heads if _PROMPT.match(h.title)]
    if not prompts:
        return []
    level = prompts[0].level
    marks: list[tuple[int, str, Heading | None]] = []
    for h in heads:
        name = words(h.title)
        if h in prompts and h.level == level:
            marks.append((h.at, "prompt", h))
        elif "completion checklist" in name or (h.level <= level and name == "checklist"):
            marks.append((h.at, "checklist", h))
        elif re.search(r"^stop\b|\bstop gate\b", name):
            marks.append((h.at, "stop", h))
        elif h.level <= level and name not in CHAINED:
            marks.append((h.at, "other", h))
    last = max(h.at for h in prompts)
    skip = {i for a, b in fences(pack.lines) for i in range(a, b + 1)}
    for i in range(last + 1, len(pack.lines)):
        line = pack.lines[i]
        if i in skip or HEADING.match(line) or ITEM.match(line):
            continue
        label = LABEL.match(line)
        if label and "completion checklist" in words(label[2]):
            marks.append((i, "checklist", None))
        elif _STOP.match(line) and "STOP" in line:
            marks.append((i, "stop", None))
    return sorted(marks, key=lambda mark: mark[0])


def _is_chained(pack: Pack, head: dict, body: int) -> bool:
    if any(mark[1] == "prompt" for mark in _chained_marks(pack, body)):
        return True
    found = {s.name for s in sections(pack.lines, range(body, len(pack.lines)), CHAINED)}
    return "name" in head and bool(found) or {"Objective", "Idempotency Note"} <= found


def _read_chained(pack: Pack, head: dict, body: int) -> None:
    if not head:
        if not pack.problems:
            pack.problem(1, "no YAML header: a chained pack begins with one (---, pack: …, ---)")
    elif "name" not in head:
        pack.problem(1, "the header does not name the pack (pack: …)")
    marks = _chained_marks(pack, body)
    if not marks:
        pack.problem(0, "no prompt found: each begins with a heading like `## Prompt 1 — title`")
        return
    _above(pack, body, marks[0][0])
    ends = [mark[0] for mark in marks[1:]] + [len(pack.lines)]
    done = ""  # the checklist or the STOP gate, once passed
    for (at, kind, heading), end in zip(marks, ends, strict=True):
        span = range(at + 1, end)
        if kind == "prompt" and heading:
            m = _PROMPT.match(heading.title)
            number, title = (m[1], (m[2] or "").strip()) if m else ("", "")
            if done:
                pack.problem(at + 1, f"prompt {number} comes after {done}")
            pack.prompts.append(_chained_prompt(pack, number, title, at, span))
        elif kind == "checklist":
            if pack.checklist:
                pack.problem(at + 1, "a second completion checklist")
            pack.checklist += _checklist(pack, span)
            done = done or "the completion checklist"
            if not pack.checklist:
                pack.problem(at + 1, "the completion checklist has no item")
        elif kind == "stop":
            if pack.stop is None:
                pack.stop = Named(plain(pack.lines[at].lstrip("#> ")) + "\n" + _text(pack, span),
                                  at + 1)  # fmt: skip
            done = "the STOP gate"
        elif heading and pack.prompts:
            say = pack.note if done else pack.problem
            say(at + 1, f"“{heading.title}” is no prompt, no checklist and no STOP gate"
                        + (": not read" if done else ""))  # fmt: skip
    _in_order(pack, gaps=True)
    if not pack.checklist:
        pack.problem(len(pack.lines), "no completion checklist (`## Pack Completion Checklist`)")
    if pack.stop is None:
        pack.problem(len(pack.lines), "no STOP gate (`## STOP gate`) at the end")


def _chained_prompt(pack: Pack, number: str, title: str, at: int, span: range) -> Prompt:
    prompt = Prompt(number=number, title=title, line=at + 1, text=_text(pack, span))
    found = _sections_of(pack, prompt, span, CHAINED)
    if not title and "Objective" in found:
        prompt.title = plain(found["Objective"].text().splitlines()[0])[:120]
    elif not title:
        pack.problem(at + 1, f"prompt {number} has no title")
    if "Constraints" in found:
        prompt.constraints = constraints(found["Constraints"].lines, pack)
    accept = found.get("Acceptance Criteria")
    if accept and accept.text():
        read_well = len(pack.problems)
        prompt.tests, prompt.gates = acceptance(accept.lines, pack)
        if len(pack.problems) == read_well:
            said = words(accept.text())
            if not prompt.tests and not re.search(r"\btests? (?:names? )?(none|n a)\b", said):
                pack.problem(accept.at + 1, f"prompt {number} names no test (`Tests: none` where "
                                            "there is none)")  # fmt: skip
            if not prompt.gates and not re.search(r"\bgates? (none|n a)\b", said):
                pack.problem(accept.at + 1, f"prompt {number} lists no CI gate (`CI gates: none` "
                                            "where there is none)")  # fmt: skip
    return prompt


def _checklist(pack: Pack, span: range) -> list[Named]:
    items: list[Named] = []
    for i in span:
        line = pack.lines[i]
        m = ITEM.match(line)
        if m:
            items.append(Named(m[1].strip(), i + 1))
        elif items and line.strip() and line[:1].isspace():
            items[-1] = Named(f"{items[-1].name} {line.strip()}", items[-1].line)
    return items


# --- the six-part task ------------------------------------------------------------------


def _is_six_part(pack: Pack, head: dict, body: int) -> bool:
    found = {s.name for s in sections(pack.lines, range(body, len(pack.lines)), SIX_PART)}
    return bool({"You will need", "If it fails"} & found) and len(found) >= 3


def _read_six_part(pack: Pack, head: dict, body: int) -> None:
    lines = pack.lines
    found = sections(lines, range(body, len(lines)), SIX_PART)
    heads = [h for h in headings(lines) if h.at >= body and words(h.title) not in SIX_PART]
    starts: list[tuple[int, str]] = []  # where each task begins, and its title
    for i, section in enumerate(found):
        before = found[i - 1].at if i else body - 1
        titles = [h for h in heads if before < h.at < section.at]
        own = HEADING.match(lines[section.at])
        if own:
            titles = [h for h in titles if h.level < len(own[1])]
        if i == 0 or titles:
            starts.append((titles[-1].at, titles[-1].title) if titles else (section.at, ""))
    if len(starts) > 1:
        above = [h for h in heads if h.level == 1 and h.at < starts[0][0]]
        pack.title = pack.title or (above[0].title if above else "")
    pack.title = pack.title or starts[0][1]
    ends = [at for at, _ in starts[1:]] + [len(lines)]
    for n, ((at, title), end) in enumerate(zip(starts, ends, strict=True), 1):
        m = _PROMPT.match(title) or re.match(
            r"^(?:task|step)\s*(\d+)\s*[—–:.)-]*\s*(.*)$", title, re.I
        )
        titled = HEADING.match(lines[at]) and words(plain(lines[at].lstrip("# "))) not in SIX_PART
        prompt = Prompt(number=str(n), title=(m[2] if m else title) or "", line=at + 1)
        span = range(at + 1 if titled else at, end)
        prompt.text = _text(pack, span)
        parts = _sections_of(pack, prompt, span, SIX_PART)
        if not prompt.title and "Goal" in parts:
            prompt.title = plain(parts["Goal"].text().splitlines()[0])[:120]
        if "Acceptance" in parts:
            prompt.tests, prompt.gates = acceptance(parts["Acceptance"].lines, pack)
        prompt.constraints = _bound(prompt, parts)
        pack.prompts.append(prompt)


def _bound(prompt: Prompt, parts: dict[str, Section]) -> list[Named]:
    """The IDs a prompt of a free form names anywhere: ADRs and invariants."""
    found: dict[str, Named] = {}
    for section in parts.values():
        for at, line in section.lines:
            for name in ID.findall(line):
                if name.startswith(("INV-", "ADR-")):
                    found.setdefault(name, Named(name, at + 1))
    return list(found.values())


# --- the loop charter -------------------------------------------------------------------


def _rows(pack: Pack, body: int) -> list[tuple[int, re.Match]]:
    skip = {i for a, b in fences(pack.lines) for i in range(a, b + 1)}
    found = ((i, _ROW.match(pack.lines[i])) for i in range(body, len(pack.lines)) if i not in skip)
    return [(i, m) for i, m in found if m]


def _is_charter(pack: Pack, head: dict, body: int) -> bool:
    rows = _rows(pack, body)
    accepts = any(_ACCEPT.search(line) for line in pack.lines[body:])
    return bool(rows) and (accepts or len({m[1] for _, m in rows}) == 1 and len(rows) > 1)


def _read_charter(pack: Pack, head: dict, body: int) -> None:
    lines, rows = pack.lines, _rows(pack, body)
    if not rows:
        pack.problem(0, "no row found: each begins like **P1 · title.**")
        return
    letters = [m[1] for _, m in rows]
    prefix = max(set(letters), key=letters.count)
    rows = [(i, m) for i, m in rows if m[1] == prefix]
    skip = {i for a, b in fences(lines) for i in range(a, b + 1)}
    known = {i for i, _ in rows}
    broken = set()
    for i in range(body, len(lines)):
        m = None if i in skip or i in known else _ROWLIKE.match(lines[i])
        if m and m[1] == prefix:
            broken.add(i)
            pack.problem(i + 1, f"looks like a row, but is not written **{prefix}{m[2]} · title.**")
    pack.context = _above(pack, body, rows[0][0])
    stops = sorted(
        known | broken | {h.at for h in headings(lines) if h.at > rows[0][0]} | {len(lines)}
    )
    for i, m in rows:
        end = next(stop for stop in stops if stop > i)
        number = f"{m[1]}{m[2]}"
        prompt = Prompt(number=number, title=plain(m[3]).rstrip("."), line=i + 1)
        body_lines = [(i, m[4]), *((n, lines[n]) for n in range(i + 1, end))]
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
        prompt.tests, prompt.gates = acceptance(accept, pack)
        prompt.constraints = _bound(prompt, {"": Section("", i, body_lines)})
        pack.prompts.append(prompt)
    _in_order(pack, gaps=False)


# --- plain Markdown -----------------------------------------------------------------------


def _read_plain(pack: Pack, head: dict, body: int) -> None:
    heads = [h for h in headings(pack.lines) if h.at >= body and h.level <= 2]
    starts = [h for h in heads if h.level == 2]
    if not starts:
        pack.problem(0, "no prompt found: in a plain pack each second-level heading (##) is one")
        return
    pack.context = _above(pack, body, starts[0].at)
    for n, h in enumerate(starts, 1):
        end = next((x.at for x in heads if x.at > h.at), len(pack.lines))
        prompt = Prompt(number=str(n), title=h.title, line=h.at + 1)
        span = range(h.at + 1, end)
        prompt.text = _text(pack, span)
        if not h.title:
            pack.problem(h.at + 1, f"prompt {n} has no title")
        if not prompt.text:
            pack.problem(h.at + 1, f"prompt {n} “{h.title}” has no text")
        names = {key: value for key, value in CHAINED.items()
                 if value in ("Constraints", "Acceptance Criteria")}  # fmt: skip
        parts = _sections_of(pack, prompt, span, names, required=False)
        if "Acceptance Criteria" in parts:
            prompt.tests, prompt.gates = acceptance(parts["Acceptance Criteria"].lines, pack)
        prompt.constraints = _bound(prompt, {"": Section("", h.at, [
            (i, pack.lines[i]) for i in span])})  # fmt: skip
        pack.prompts.append(prompt)


FORMS = (
    Form("chained", _is_chained, _read_chained),
    Form("charter", _is_charter, _read_charter),
    Form("six-part", _is_six_part, _read_six_part),
    Form("plain", lambda pack, head, body: True, _read_plain),
)
