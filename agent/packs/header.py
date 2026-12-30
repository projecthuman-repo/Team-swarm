"""The YAML header of a pack: every value with its line (conventions/packs.md)."""

from __future__ import annotations

import difflib
import re
from dataclasses import dataclass

import yaml

from .markdown import FENCE, HEADING, fences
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


@dataclass(frozen=True)
class Value:
    """A scalar (as written), a list of values or a mapping of them, with its line."""

    value: str | list[Value] | dict[str, Value]
    line: int

    def text(self) -> str:
        return self.value if isinstance(self.value, str) else ""

    def names(self) -> list[Named]:
        """A scalar with commas, a list or a mapping's keys, as names with their lines."""
        if isinstance(self.value, str):
            return [Named(p.strip(), self.line) for p in self.value.split(",") if p.strip()]
        if isinstance(self.value, dict):
            return [Named(key, v.line) for key, v in self.value.items()]
        return [name for item in self.value for name in item.names()]


def _value(node: yaml.Node, first: int) -> Value:
    line = first + node.start_mark.line
    if isinstance(node, yaml.MappingNode):
        return Value({str(k.value): _value(v, first) for k, v in node.value}, line)
    if isinstance(node, yaml.SequenceNode):
        return Value([_value(v, first) for v in node.value], line)
    return Value("" if node.tag.endswith(":null") else str(node.value), line)


def find(lines: list[str]) -> tuple[range, range] | None:
    """(the header's own lines, all lines it takes): between two `---` at the top, or a
    fenced yaml block above the first second-level heading. None: there is none."""
    top = next((i for i, line in enumerate(lines) if line.strip()), None)
    if top is None:
        return None
    if lines[top].rstrip() == "---":
        for i in range(top + 1, len(lines)):
            if lines[i].rstrip() in ("---", "..."):
                return range(top + 1, i), range(top, i + 1)
        return range(top + 1, len(lines)), range(top, len(lines))
    for first, last in fences(lines):
        above = [HEADING.match(line) for line in lines[top:first]]
        if any(m and len(m[1]) > 1 for m in above):
            return None
        mark = FENCE.match(lines[first])
        if mark and mark[2].strip().lower() in ("yaml", "yml"):
            return range(first + 1, last), range(first, last + 1)
    return None


def read(pack: Pack) -> tuple[dict[str, Value], int]:
    """The header by the names of KEYS, and the index of the first line after it."""
    span = find(pack.lines)
    if span is None:
        return {}, 0
    inner, whole = span
    if whole.stop == len(pack.lines) and pack.lines[whole.stop - 1].rstrip() not in ("---", "..."):
        pack.problem(whole.start + 1, "the header is never closed: its second --- is missing")
        return {}, whole.stop
    try:
        node = yaml.compose("\n".join(pack.lines[inner.start : inner.stop]), yaml.SafeLoader)
    except yaml.YAMLError as err:
        mark = getattr(err, "problem_mark", None)
        line = inner.start + 1 + (mark.line if mark else 0)
        pack.problem(line, f"the header is not valid YAML: {getattr(err, 'problem', None) or err}")
        return {}, whole.stop
    if node is None:
        return {}, whole.stop
    if not isinstance(node, yaml.MappingNode):
        pack.problem(inner.start + 1, "the header is no list of `key: value`")
        return {}, whole.stop
    found: dict[str, Value] = {}
    for key, value in node.value:
        line = inner.start + 1 + key.start_mark.line
        name = re.sub(r"[\s-]+", "_", str(key.value).strip().lower())
        known = KEYS.get(name)
        if known is None:
            near = difflib.get_close_matches(name, KEYS, n=1, cutoff=0.8)
            if near:
                pack.problem(line, f"unknown header key `{key.value}`: did you mean `{near[0]}`?")
            else:
                pack.note(line, f"header key `{key.value}` is not used here")
        elif known in found:
            pack.problem(line, f"`{key.value}` says a second time what line {found[known].line} "
                               "says")  # fmt: skip
        else:
            found[known] = Value(_value(value, inner.start + 1).value, line)
    return found, whole.stop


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
                title = low.get("title") or low.get("text") or low.get("name")
                entries.append((low["id"].text(), title.text() if title else "", item.line))
            else:
                entries.extend((k, v.text(), v.line) for k, v in item.value.items())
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
