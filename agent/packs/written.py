"""The header of a pack as people have written it (lane B, row B9).

It stands below the title or at the top, in a fenced block, between two `---`, or under a
heading of its own; its keys are flat or under `pack:`. Much of it is no valid YAML: a colon
in a title, words behind a list's items, a count in a key. So it is read line by line, valid
or not, and both ways of writing give the same facts. A line that says nothing the reader
understands is a note with its line, and never a refusal.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from ingest.engine_route import engine_named

from .acceptance import ids_in
from .headings import grouped, title_of
from .markdown import BRACKETS, fences, heading, headings, plain, words
from .model import Named, Pack, id_key

# how the keys are written -> the fact they hold
FACTS = {
    "pack": "pack", "pack_id": "pack", "id": "pack", "pack_name": "name", "name": "name",
    "slug": "name", "number": "number", "pack_number": "number", "pack_no": "number",
    "no": "number", "order": "number", "sequence": "number", "title": "title",
    "pack_title": "title",
    "program": "program", "programme": "program", "product": "program", "series": "program",
    "project": "program",
    "repo": "repository", "repository": "repository", "target_repo": "repository",
    "target_repository": "repository",
    "depends_on": "depends", "depends_on_packs": "depends", "depends": "depends",
    "dependencies": "depends", "requires": "depends", "previous": "depends",
    "prerequisites": "depends", "after": "depends", "previous_pack": "depends",
    "repo_paths_touched": "paths", "repo_paths": "paths", "paths_touched": "paths",
    "paths": "paths", "files_touched": "paths", "touches": "paths", "path_scope": "paths",
    "allowed_paths": "paths",
    "invariants_in_scope": "scope", "invariants": "scope", "invariants_introduced": "scope",
    "new_invariants": "scope", "invariants_activated": "scope", "invariants_active": "scope",
    "invariants_enforced": "scope", "constraints": "scope", "constraints_in_scope": "scope",
    "ids_in_scope": "scope", "adrs_in_scope": "scope", "adrs_referenced": "scope",
    "requirements_in_scope": "scope",
    "adrs_introduced": "decisions", "adrs_delivered": "decisions", "adrs": "decisions",
    "adr": "decisions", "adr_numbers": "decisions", "adr_assignments": "decisions",
    "new_adrs": "decisions", "decisions_introduced": "decisions", "decisions": "decisions",
    "gates_introduced": "new_gates", "new_gates": "new_gates", "gates_added": "new_gates",
    "gate_stack_at_close": "gates", "gate_stack": "gates", "gates_at_close": "gates",
    "gates": "gates", "ci_gates": "gates", "cumulative_gates": "gates", "gates_active": "gates",
    "allow_missing_gates": "missing_gates", "gates_allowed_missing": "missing_gates",
    "prompts": "prompts", "prompt_count": "prompts", "number_of_prompts": "prompts",
    "engine": "engine", "model": "model", "role": "role", "form": "form",
    "migrations": "migrations",
}  # fmt: skip
_BOXES = {"pack", "metadata", "pack_metadata", "header", "pack_header", "meta", "fixed_metadata"}
# a block is a header when it has two keys of these, or one that nothing else has
_SURE = {"pack", "scope", "decisions", "new_gates", "gates", "paths", "depends", "prompts"}
_KEY = re.compile(r"^(\s*)(?:[*_]{2})?[\"']?([A-Za-z][\w ./-]{0,48}?)[\"']?\s*"
                  r"(?:\(([^()]{0,80})\))?\s*(?:[*_]{2})?:(?:[*_]{2})?(?:\s+(.*))?$")  # fmt: skip
_ITEM = re.compile(r"^(\s*)[-*•]\s+(.*)$")
_ABOVE = re.compile(r"\b(?:header|metadata|front ?matter|manifest)\b")
_NOTHING = {"", "none", "n a", "na", "nothing", "null", "tbd", "no", "empty"}
_COMMENT = re.compile(r"(?:^|\s)#(?:\s+(.*))?$")
_DIGITS = re.compile(r"(?<![\w.])(?:pack|p|no\.?|#)?[\s_-]{0,2}0*(\d{1,4})(?![\w.])", re.I)
_TITLED = re.compile(
    r"^\W*(?P<of>.{0,60}?)\s*(?:[—–:|·-]\s*)?\b(?:swarm\s+|prompt\s+|claude\s+code\s+|build\s+|"
    r"dev\s+)?pack\s*(?:#|no\.?\s*)?(?P<number>\d{1,4})\b\s*(?:[—–:.|·-]+\s*(?P<title>.*))?$", re.I,
)  # fmt: skip


@dataclass
class Item:
    text: str
    line: int  # from 1
    said: str = ""  # its comment


@dataclass
class Entry:
    key: str
    line: int
    count: str = ""  # gate-stack-at-close (6)
    items: list[Item] = field(default_factory=list)

    def text(self) -> str:
        return " ".join(i.text for i in self.items).strip()


def find(lines: list[str], end: int) -> tuple[range, range] | None:
    """(the header's own lines, all lines it takes) above the line `end`: of the blocks that
    have a pack's keys the one with the most."""
    blocks = [(a, b) for a, b in fences(lines) if b < end]
    top = next((i for i, line in enumerate(lines) if line.strip()), 0)
    inside = {i for a, b in blocks for i in range(a, b + 1)}
    rules = [i for i in range(end) if lines[i].rstrip() == "---" and i not in inside]
    blocks += [(a, b) for a, b in zip(rules, rules[1:], strict=False)]
    best: tuple[int, int, int] | None = None
    for a, b in sorted(blocks):
        keys = [f for f in map(_fact, lines[a + 1 : b]) if f]
        sure = [k for k in keys if k in _SURE]
        if not sure or (len(set(keys)) < 2 and not (a == top or keys == ["pack"])):
            continue
        if best is None or len(set(keys)) > best[0]:
            best = (len(set(keys)), a, b)
    if best is None:
        return None
    _, a, b = best
    above = next((i for i in range(a - 1, -1, -1) if lines[i].strip()), None)
    first = a
    if above is not None and (h := heading(lines[above])) and _ABOVE.search(words(h[1])):
        first = above
    return range(a + 1, b), range(first, b + 1)


def _fact(line: str) -> str:
    m = _KEY.match(line)
    return FACTS.get(_name(m[2]), "") if m else ""


def _name(key: str) -> str:
    return re.sub(r"[\s./-]+", "_", key.strip().lower())


def read(pack: Pack, end: int) -> None:
    """The header above the line `end`, into the pack; its lines are blank afterwards."""
    span = find(pack.lines, end)
    if span is None:
        _from_title(pack, end)
        return
    inner, whole = span
    entries = _entries(pack, inner)
    for i in whole:
        pack.lines[i] = ""
    pack.header |= set(whole)
    pack.headed = True
    facts: dict[str, Entry] = {}
    other = []
    for entry in entries:
        fact = FACTS.get(_name(entry.key))
        if fact is None:
            other.append(entry.key)
        elif fact in facts and fact in ("scope", "decisions", "new_gates", "paths"):
            facts[fact].items += entry.items
        elif fact in facts and facts[fact].text() and entry.text() != facts[fact].text():
            pack.note(entry.line, f"header key `{entry.key}` says once more what line "
                                  f"{facts[fact].line} says: that one counts")  # fmt: skip
        else:
            facts[fact] = entry
    if other:
        pack.note(whole.start + 1, "header keys that are not used here: " + ", ".join(
            dict.fromkeys(other)))  # fmt: skip
    _take(pack, facts, end)


# --- lines into entries ----------------------------------------------------------------------


def _entries(pack: Pack, inner: range) -> list[Entry]:
    found: list[Entry] = []
    indent = -1  # that of the key the lines below belong to
    box = False  # its keys stand one step in
    open_ = 0  # brackets that are not closed yet
    for i in inner:
        line = pack.lines[i]
        if not line.strip() or line.lstrip().startswith("#") or line.strip() in ("---", "..."):
            continue
        at, last = len(line) - len(line.lstrip()), found[-1] if found else None
        if open_ > 0 and last:  # [a,
            text, said = _without_comment(line.strip())
            last.items[-1].text += f" {text}"
            open_ += _depth(text)
            continue
        item, key = _ITEM.match(line), _KEY.match(line)
        if item and last:
            text, said = _parted(item[2])
            last.items.append(Item(text, i + 1, said))
            open_ = _depth(text)
        elif key and (last is None or at <= indent or box):
            text, said = _parted(key[4] or "")
            entry = Entry(key[2].strip(), i + 1, (key[3] or "").strip())
            if not text and _name(entry.key) in _BOXES and last is None:
                box, indent = True, at
                found.append(entry)
                continue
            if text or said:
                entry.items.append(Item(text, i + 1, said))
            open_ = _depth(text)
            found.append(entry)
            box, indent = False, at
        elif key and last:  # ADR-0007: Lending, or title: … of an item above
            text, said = _parted(key[4] or "")
            if last.items and _name(key[2]) in ("title", "text", "name", "statement", "status") \
                    and last.items[-1].text:  # fmt: skip
                if _name(key[2]) != "status":
                    last.items[-1].said = last.items[-1].said or _bare(text)
            else:
                last.items.append(Item(f"{key[2].strip()}: {text}", i + 1, said))
        elif last and last.items and at > indent:  # the line above goes on
            text, said = _parted(line.strip())
            last.items[-1].text = f"{last.items[-1].text} {text}".strip(" |>")
            last.items[-1].said = last.items[-1].said or said
        elif last and not last.items and at > indent:
            text, said = _parted(line.strip())
            last.items.append(Item(text, i + 1, said))
        else:
            pack.note(i + 1, f"this line of the header is not understood: “{line.strip()[:80]}”")
    if found and _name(found[0].key) in _BOXES and not found[0].items:
        found = found[1:]
    return found


def _parted(text: str) -> tuple[str, str]:
    """(the value, its comment); the quotes around the whole value are taken off."""
    text = text.strip()
    if m := re.match(r"^([\"'])(.*?)\1\s*(?:#\s*(.*)|,)?$", text):
        return m[2].strip(), (m[3] or "").strip()
    kept, said = _without_comment(text)
    if said or kept != text:
        return _parted(kept)[0], said
    return ("" if text in (">", "|", ">-", "|-") else text), ""


def _without_comment(text: str) -> tuple[str, str]:
    """(the text, its comment); a # in quotes begins none."""
    if not re.search(r"[\"'][^\"']*#[^\"']*[\"']", text) and (m := _COMMENT.search(text)):
        return text[: m.start()].rstrip(), (m[1] or "").strip()
    return text, ""


def _depth(text: str) -> int:
    return len(re.findall(r"[\[{]", text)) - len(re.findall(r"[\]}]", text))


def _bare(text: str) -> str:
    return text.strip().strip("\"'").strip()


def _each(entry: Entry | None) -> list[Item]:
    """Every value of an entry: a list's items, `[a, b]`, `a, b`."""
    found: list[Item] = []
    for item in entry.items if entry else ():
        text = item.text.strip()
        if text[:1] == "[" and text[-1:] == "]":
            text = text[1:-1]
        elif text[:1] == "{" and text[-1:] == "}":  # {id: ADR-0007, title: Lending}
            pairs = dict(p.split(":", 1) for p in text[1:-1].split(",") if ":" in p)
            low = {k.strip().lower().strip("\"'"): _bare(v) for k, v in pairs.items()}
            if "id" in low or "name" in low:
                found.append(Item(low.get("id") or low["name"], item.line, low.get("title", "")))
                continue
            text = text[1:-1]
        elif len(entry.items if entry else ()) > 1 or not re.search(r",\s", BRACKETS.sub("", text)):
            found.append(Item(_bare(text), item.line, item.said))
            continue
        found += [Item(_bare(t), item.line, item.said) for t in _commas(text) if _bare(t)]
    return [i for i in found if words(i.text) not in _NOTHING]


def _commas(text: str) -> list[str]:
    """At its commas, not at those in brackets or quotes."""
    parts, depth, quote, last = [], 0, "", 0
    for i, c in enumerate(text):
        if quote:
            quote = "" if c == quote else quote
        elif c in "\"'" and (i == 0 or not text[i - 1].isalnum()):
            quote = c
        elif c in "([{":
            depth += 1
        elif c in ")]}":
            depth -= 1
        elif c in ",;" and depth <= 0:
            parts.append(text[last:i])
            last = i + 1
    return [*parts, text[last:]]


# --- entries into facts -------------------------------------------------------------------------


def _from_title(pack: Pack, end: int, facts: dict[str, Entry] | None = None) -> str:
    """Number, title and series as `# LUMEN — Swarm Pack 04: Reading room` gives them. -> the
    number as it is written"""
    title = title_of(headings(pack.lines))
    m = _TITLED.match(title.title) if title and title.at < end else None
    if not m:
        pack.name = pack.name or slug(_stem(pack))
        return ""
    if pack.number is None:
        pack.number = int(m["number"])
    pack.title = pack.title or (m["title"] or "").strip()
    if not pack.program and m["of"] and not grouped(m["of"]):
        pack.program = slug(re.sub(r"\W+$", "", m["of"]))
    pack.name = pack.name or slug(f"{pack.program}-{m['number']}" if pack.program else _stem(pack))
    return m["number"]


def _stem(pack: Pack) -> str:
    return re.sub(r"\.[^.]*$", "", pack.path.replace("\\", "/").rsplit("/", 1)[-1])


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9.]+", "-", text.lower()).strip("-.")[:64]


def _take(pack: Pack, facts: dict[str, Entry], end: int) -> None:
    text = {key: _bare(entry.text()) for key, entry in facts.items()}
    pack.title = text.get("title", "")
    pack.program = slug(text.get("program", ""))
    shown = ""  # the pack's number as it is written: 04
    for key in ("number", "pack"):
        value = text.get(key, "")
        m = _DIGITS.match(value) or (_DIGITS.search(value) if key == "number" else None)
        if m and pack.number is None:
            pack.number, shown = int(m[1]), re.search(r"\d+", m[0])[0]  # type: ignore[index]
        elif value and key == "pack" and not m:
            pack.name = slug(value)
            tail = re.search(r"[-_ ](\d{1,4})$", value)
            if tail and pack.number is None and "number" not in text:
                pack.number, shown = int(tail[1]), tail[1]
        elif value and key == "number" and not m:
            pack.note(facts[key].line, f"the pack's number is not understood: “{value}”")
    pack.name = slug(text["name"]) if text.get("name") else pack.name
    if text.get("repository"):
        _repository(pack, facts["repository"])
    named = bool(pack.name)
    told = _from_title(pack, end)
    shown = shown or told
    if not pack.program and pack.repository:
        pack.program = slug(pack.repository.rsplit("/", 1)[-1])
    if not named and shown and pack.program:
        pack.name = slug(f"{pack.program}-{shown}")
    pack.name = pack.name or slug(_stem(pack))
    _depends(pack, facts.get("depends"), shown)
    pack.paths = [Named(p, i.line) for i in _each(facts.get("paths")) if (p := _path(i.text))]
    for item in _each(facts.get("scope")):
        _id(pack, item, pack.scope, "")
    for item in _each(facts.get("decisions")):
        _id(pack, item, pack.adrs, "ADR-")
    stack = facts.get("gates")
    pack.gates = _gates(stack)
    pack.new_gates = _gates(facts.get("new_gates"))
    pack.allow_missing_gates = [g.name for g in _gates(facts.get("missing_gates"))]
    if stack and stack.count.isdigit() and pack.gates and int(stack.count) != len(pack.gates):
        pack.note(stack.line, f"`{stack.key}` says {stack.count} gates and names {len(pack.gates)}")
    if entry := facts.get("prompts"):
        if m := re.match(r"\D{0,12}?(\d{1,4})\b", entry.items[0].text if entry.items else ""):
            pack.told = Named(m[1], entry.line)
        elif len(entry.items) > 1:
            pack.told = Named(str(len(entry.items)), entry.line)
    if entry := facts.get("migrations"):
        pack.migrations = [Named(i.text, i.line) for i in _each(entry) if re.search(r"\d", i.text)]
    if entry := facts.get("engine"):
        engine = engine_named(entry.text())
        if engine:
            pack.engine = engine
        else:
            pack.note(entry.line, f"no engine `{entry.text()}`: the swarm's own runs it")
    if entry := facts.get("model"):
        if pack.engine:
            pack.model = entry.text()
        else:
            pack.note(entry.line, f"the model `{entry.text()}` goes with an engine, and the header "
                                  "names none: the swarm's own runs it")  # fmt: skip


def _repository(pack: Pack, entry: Entry) -> None:
    text = plain(entry.text()).split(" (")[0].strip()
    m = re.match(r"(?:https?://[^/\s]+/|git@[^:\s]+:)?([\w.-]+(?:/[\w.-]+)??)(?:\.git)?/?(?=$|[\s,;])",
                 text)  # fmt: skip
    if m and " " not in text:
        pack.repository = m[1]
    elif m:
        pack.repository = m[1]
        pack.note(entry.line, f"of “{text}” the repository {m[1]} is taken")
    else:
        pack.note(entry.line, f"no repository is understood in “{text}”")


def _depends(pack: Pack, entry: Entry | None, shown: str) -> None:
    """`03`, `Pack 03`, `lumen-03 (shelves)`: by the names their packs have here."""
    if not entry:
        return
    pack.depends_at = entry.line
    for item in _each(entry):
        text = item.text.split(" (")[0].split(" — ")[0].strip()
        spread = re.fullmatch(r"\D{0,8}(\d{1,3})\s*(?:-|–|\.\.+|…|to)\s*\D{0,8}?(\d{1,3})", text)
        numbers = ([str(n).zfill(len(spread[1])) for n in range(int(spread[1]), int(spread[2]) + 1)]
                   if spread else [])  # fmt: skip
        if not numbers and (m := re.fullmatch(r"(?:packs?|p|#)?[\s_-]{0,2}(\d{1,4})", text, re.I)):
            numbers = [m[1]]
        for number in numbers:
            number = number.zfill(len(shown)) if shown else number
            pack.depends_on.append(slug(f"{pack.program}-{number}") if pack.program else number)
        if not numbers and text:
            pack.depends_on.append(slug(text))
    pack.depends_on = list(dict.fromkeys(pack.depends_on))


def _path(text: str) -> str:
    """The path of an entry: `services/reading/ (new)`, `docs/adr/0007-….md`."""
    text = plain(text).split(" (")[0].split(" — ")[0].strip()
    return text if text and " " not in text else ""


def _id(pack: Pack, item: Item, into: dict[str, tuple[str, int]], prefix: str) -> None:
    names = ids_in(item.text)
    if not names and prefix:  # adrs-introduced: "0007"
        names = [f"{prefix}{n}" for n in re.findall(r"(?<![\w-])(?:adr[\s_-]?)?(\d{1,5})(?![\w.])",
                                                    item.text.split(" (")[0], re.I)]  # fmt: skip
    if not names:
        pack.note(item.line, f"no ID is understood in “{item.text[:80]}”")
        return
    title = ""
    if len(names) == 1:
        m = re.search(r"\(([^()]{3,200})\)", item.text) or re.search(r"\d\s*[:—–-]\s*(\S.{2,200})$",
                                                                     item.text)  # fmt: skip
        title = plain(m[1]).strip(" .") if m else item.said
    there = {id_key(n) for n in into}
    for name in names:
        if id_key(name) not in there:
            into[name] = (title, item.line)


def _gates(entry: Entry | None) -> list[Named]:
    found: dict[str, Named] = {}
    for item in _each(entry):
        name = plain(item.text).split(" (")[0].split(" — ")[0].split(": ")[0].strip()
        if name and len(name.split()) < 5:
            found.setdefault(name, Named(name, item.line))
    return list(found.values())
