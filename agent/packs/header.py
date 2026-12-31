"""The YAML header of a pack: every value with its line (conventions/packs.md)."""

from __future__ import annotations

import difflib
import re
from dataclasses import dataclass

import yaml

from .markdown import FENCE, fences, heading
from .model import ID, Named, Pack

# how the header's keys may be written -> what they are here
KEYS = {
    "form": "form",
    "pack": "name", "pack_id": "name", "id": "name", "name": "name",
    "program": "program", "programme": "program", "product": "program",
    "number": "number", "pack_number": "number", "order": "number", "sequence": "number",
    "title": "title",
    "repository": "repository", "repo": "repository", "target_repo": "repository",
    "engine": "engine", "tool": "engine", "surface": "engine", "target_tool": "engine",
    "target": "engine",
    "model": "model",
    "role": "role",
    "adrs": "adrs", "adr": "adrs", "adr_numbers": "adrs", "adr_assignments": "adrs",
    "invariants": "invariants", "new_invariants": "invariants",
    "gates": "gates", "ci_gates": "gates",
    "allow_missing_gates": "allow_missing_gates", "gates_allowed_missing": "allow_missing_gates",
    "migrations": "migrations",
    "depends_on": "depends_on", "depends": "depends_on", "requires": "depends_on",
    "previous": "depends_on",
    "prompts": "prompts", "prompt_count": "prompts",
}  # fmt: skip
SETS = ("engine", "model", "repository")  # what decides where a prompt runs
ONE = (*SETS, "form", "name", "program", "number", "title", "role")  # one value, no list
# a fenced yaml block is a pack's header when it has one of these, else somebody's example
PACK_KEYS = re.compile(
    r"^(?:form|pack|pack_id|program|programme|adrs?|adr_numbers|adr_assignments|"
    r"(?:new_)?invariants|(?:ci_)?gates|allow_missing_gates|gates_allowed_missing)[ \t]*:",
    re.M,
)


@dataclass(frozen=True)
class Value:
    """A scalar (as written), a list of values or a mapping of them, with its line."""

    value: str | list[Value] | dict[str, Value]
    line: int

    def text(self) -> str:
        return self.value if isinstance(self.value, str) else ""

    def names(self, pack: Pack) -> list[Named]:
        """A scalar with commas, a list, the keys of `name: command`, or a list of
        mappings with a `name` each, as names with their lines."""
        if isinstance(self.value, str):
            return [Named(p.strip(), self.line) for p in self.value.split(",") if p.strip()]
        if isinstance(self.value, list):
            return [name for item in self.value for name in item._entry(pack)]
        found = []
        for key, value in self.value.items():
            if isinstance(value.value, str):
                found.append(Named(key, value.line))
            else:
                pack.problem(value.line, f"`{key}` holds a list of its own: write the names "
                                         "in one list")  # fmt: skip
        return found

    def _entry(self, pack: Pack) -> list[Named]:
        if not isinstance(self.value, dict):
            return self.names(pack)
        low = {k.lower(): v for k, v in self.value.items()}
        name = low.get("name") or low.get("id")
        if name and name.text().strip():
            return [Named(name.text().strip(), self.line)]
        if len(self.value) == 1:
            return self.names(pack)
        pack.problem(self.line, "an entry without a `name`")
        return []


def _value(node: yaml.Node, first: int, pack: Pack) -> Value:
    line = first + node.start_mark.line
    if isinstance(node, yaml.MappingNode):
        found: dict[str, Value] = {}
        for k, v in node.value:
            key, value = str(k.value), _value(v, first, pack)
            at = first + k.start_mark.line
            if key in found:
                pack.problem(at, f"`{key}` is here twice, first in line {found[key].line}")
            else:
                found[key] = Value(value.value, at)
        return Value(found, line)
    if isinstance(node, yaml.SequenceNode):
        return Value([_value(v, first, pack) for v in node.value], line)
    return Value("" if node.tag.endswith(":null") else str(node.value), line)


def find(lines: list[str]) -> tuple[range, range] | None:
    """(the header's own lines, all lines it takes): between two `---` at the top, or a
    fenced yaml block with a pack's keys above the first second-level heading. None:
    there is none."""
    top = next((i for i, line in enumerate(lines) if line.strip()), None)
    if top is None:
        return None
    if lines[top].rstrip() == "---":
        for i in range(top + 1, len(lines)):
            if lines[i].rstrip() in ("---", "..."):
                return range(top + 1, i), range(top, i + 1)
        return range(top + 1, len(lines)), range(top, len(lines))
    start = top
    for first, last in fences(lines):
        if any((h := heading(line)) and h[0] > 1 for line in lines[start:first]):
            return None
        if is_yaml(lines[first]) and PACK_KEYS.search("\n".join(lines[first + 1 : last]).lower()):
            return range(first + 1, last), range(first, last + 1)
        start = last + 1
    return None


def is_yaml(line: str) -> bool:
    """```yaml, and ```yaml title="the header"."""
    mark = FENCE.match(line)
    return bool(mark and re.match(r"\s*ya?ml\b", mark[2], re.I))


def key_of(line: str) -> str:
    """What the key of a line `key: value` is here, by KEYS, or ""."""
    m = re.match(r"([A-Za-z][\w -]{0,30}?)\s*:(?:\s|$)", line)
    return KEYS.get(re.sub(r"[\s-]+", "_", m[1].lower()), "") if m else ""


def read(pack: Pack) -> dict[str, Value]:
    """The header by the names of KEYS. Its lines are blank in `pack.lines` afterwards:
    what stands above and below it is the pack's text."""
    found, span = _read(pack)
    pack.headed = bool(span)
    for i in span:
        pack.lines[i] = ""
    pack.header |= set(span)
    return found


def _read(pack: Pack) -> tuple[dict[str, Value], range]:
    span = find(pack.lines)
    if span is None:
        return {}, range(0)
    inner, whole = span
    if whole.stop == len(pack.lines) and pack.lines[whole.stop - 1].rstrip() not in ("---", "..."):
        pack.problem(whole.start + 1, "the header is never closed: its second --- is missing")
        return {}, whole
    try:
        node = yaml.compose("\n".join(pack.lines[inner.start : inner.stop]), yaml.SafeLoader)
    except yaml.YAMLError as err:
        mark = getattr(err, "problem_mark", None)
        line = inner.start + 1 + (mark.line if mark else 0)
        pack.problem(line, f"the header is not valid YAML: {getattr(err, 'problem', None) or err}")
        return {}, whole
    if node is None:
        return {}, whole
    if not isinstance(node, yaml.MappingNode):
        pack.problem(inner.start + 1, "the header is no list of `key: value`")
        return {}, whole
    found: dict[str, Value] = {}
    for key, value in node.value:
        line = inner.start + 1 + key.start_mark.line
        name = re.sub(r"[\s-]+", "_", str(key.value).strip().lower())
        known = KEYS.get(name)
        if known is None:
            near = difflib.get_close_matches(name, KEYS, n=1, cutoff=0.8)
            inside = [k.value for k, _ in value.value if KEYS.get(str(k.value).lower()) in SETS
                      ] if isinstance(value, yaml.MappingNode) else []  # fmt: skip
            if near:
                pack.problem(line, f"unknown header key `{key.value}`: did you mean `{near[0]}`?")
            elif inside:
                pack.problem(line, f"`{inside[0]}` stands inside `{key.value}`, where it is not "
                                   "read: write it at the left margin")  # fmt: skip
            else:
                pack.unused.append((line, str(key.value), str(value.value)))
            continue
        read = Value(_value(value, inner.start + 1, pack).value, line)
        if known in ONE and not isinstance(read.value, str):
            pack.problem(line, f"`{key.value}` is one value, no list and no keys of its own")
        elif known not in found:
            found[known] = read
        elif found[known].value != read.value:
            pack.problem(line, f"`{key.value}` says a second time what line {found[known].line} "
                               "says")  # fmt: skip
    return found, whole


def _title(value: Value) -> str:
    """The title beside an ID: a text, or `title:` of what the ID holds."""
    if not isinstance(value.value, dict):
        return value.text()
    low = {k.lower(): v for k, v in value.value.items()}
    return next((low[k].text() for k in ("title", "text", "name", "statement") if k in low), "")


def assigned(pack: Pack, value: Value, what: str) -> dict[str, tuple[str, int]]:
    """IDs a header assigns, with their titles: `ADR-0041: title`, a list of either
    `ADR-0041`, `ADR-0041: title` or `{id: …, title: …}`."""
    entries: list[tuple[str, str, int]] = []

    def take(item: Value) -> None:
        if isinstance(item.value, list):
            for one in item.value:
                take(one)
        elif isinstance(item.value, dict):
            low = {k.lower(): v for k, v in item.value.items()}
            if "id" in low:
                entries.append((low["id"].text(), _title(item), item.line))
            else:
                entries.extend((k, _title(v), v.line) for k, v in item.value.items())
        elif item.value.strip():
            parts = [p.strip() for p in item.value.split(",")]
            for part in parts if all(ID.fullmatch(p) for p in parts) else [item.value.strip()]:
                m = re.match(r"([A-Z][\w-]*-\d+)\s*(?:[:—–-]\s*(.*))?$", part)
                entries.append((m[1], m[2] or "", item.line) if m else (part, "", item.line))

    take(value)
    found: dict[str, tuple[str, int]] = {}
    for name, title, line in entries:
        if not ID.fullmatch(name):
            pack.problem(line, f"{what}: `{name}` is no ID (like ADR-0041)")
        elif name in found:
            pack.problem(line, f"{name} is assigned twice, first in line {found[name][1]}")
        else:
            found[name] = (title.strip(), line)
    return found
