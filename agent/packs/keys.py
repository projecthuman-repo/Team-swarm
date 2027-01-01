"""The keys and values of a header somebody wrote, as a tree (lane B, row B9): line by line, valid
YAML or not, JSON, TOML or a list of labels alike. What they mean for a pack: written.py."""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field

# how the keys are written -> the fact they hold
FACTS = {
    "pack": "pack", "pack_id": "pack", "id": "pack", "pack_name": "name", "name": "name",
    "slug": "name", "number": "number", "pack_number": "number", "pack_no": "number",
    "no": "number", "order": "order", "sequence": "order", "title": "title",
    "pack_title": "title",
    "program": "program", "programme": "program", "product": "program", "series": "program",
    "project": "program",
    "repo": "repository", "repository": "repository", "target_repo": "repository",
    "target_repository": "repository",
    "depends_on": "depends", "depends_on_packs": "depends", "depends": "depends",
    "dependencies": "depends", "dependency": "depends", "requires": "depends",
    "previous": "depends",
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
# two keys that say the same: the one that says it best
PREFER = {
    "pack": ("pack", "pack_id"),
    "number": ("pack_number", "pack_no", "number"), "name": ("pack_name", "slug"),
    "program": ("program", "programme", "series", "product"),
    "repository": ("target_repository", "target_repo", "repository", "repo"),
    "gates": ("gate_stack_at_close", "gates_at_close", "cumulative_gates", "gate_stack"),
    "depends": ("depends_on", "depends_on_packs", "depends", "prerequisites"),
}  # fmt: skip
# these other files have as well: a compose file, a package, an ADR. Alone they make no header
_COMMON = {
    "id", "name", "slug", "number", "no", "order", "sequence", "title", "program", "programme",
    "product", "series", "project", "repo", "repository", "depends_on", "depends", "dependencies",
    "dependency", "requires", "previous", "prerequisites", "after", "paths", "touches",
    "invariants",
    "constraints", "decisions", "adr", "adrs", "gates", "engine", "model", "role", "form",
    "migrations", "prompts",
}  # fmt: skip
# the keys an entry of a list has; `ADR-0007: Lending` has none
_FIELDS = {
    "id", "name", "number", "title", "text", "statement", "pack", "path", "file", "gate", "command",
    "cmd", "status", "reason", "description", "supersedes", "superseded_by", "replaces", "depends",
    "depends_on", "why", "note", "notes", "slug", "code", "summary", "owner", "key", "rule", "run",
    "dir", "directory", "blocking", "required", "introduced", "introduced_by", "relates_to",
    "invariants", "adr", "invariant", "severity", "scope", "mode", "access", "state",
}  # fmt: skip
# keys that say it in other words: gate-stack-after-this-pack, inScopeInvariants, adrs-authored
_WAYS = tuple((re.compile(way), fact) for way, fact in (
    (r"\bgates?\b.*\b(?:satisfy|pass|hold|green)\b", "gates"),
    # what it says to whoever writes the code goes to every prompt as it stands
    (r"\b(?:rules?|guard ?rails?|non goals?|out of scope|not in scope|do not|principles|standards|"
     r"never|always|must|forbidden|stop (?:if|and ask|conditions?)|off limits)\b", "rules"),
    (r"\b(?:retired?|superseded|not|outside|removed|excluded|deferred|later|"
     r"future|dropped|max|maximum|limit|budget|next)\b|"
     r"\w (?:on|at|date|by|count|status|owner|notes?)$", ""),
    (r"\bgates?\b.*\b(?:open|opening|before|start|today)\b|\bbefore\b.*\bgates?\b", "old_gates"),
    (r"\bgates?\b.*\b(?:introduced|new|added)\b|\b(?:new|introduced|added)\b.*\bgates?\b",
     "new_gates"),
    (r"\bgates?\b.*\b(?:stack|close|required|active|apply)\b|"
     r"\b(?:stack|required|active)\b.*\bgates?\b", "gates"),
    (r"\b(?:adrs?|decisions?)\b.*\b(?:scope|referenced|honou?red|existing|respected|inherited)\b",
     "scope"),
    (r"\b(?:adrs?|decisions?)\b.*\b(?:introduced|new|delivered|assigned|authored|written|write|"
     r"created|accepted|added)\b|\b(?:new|introduced|assigned)\b.*\b(?:adrs?|decisions?)\b",
     "decisions"),
    (r"\binvariants?\b.*\b(?:scope|introduced|new|active|activated|enforced|added|inherit\w*|kept|carried)\b|"
     r"\b(?:scope|introduced|new|active|inherit\w*|carries)\b.*\binvariants?\b", "scope"),
    (r"\b(?:files|paths)\b.*\b(?:touched|allowed|scope)\b|"
     r"\b(?:touched|allowed)\b.*\b(?:files|paths)\b", "paths"),
))  # fmt: skip
_DEEP = 40  # boxes in boxes
MAX_VALUE = 4000  # characters of one text over several lines


@dataclass
class Node:
    """A key or an item of a list, what stands behind it, and what stands below it."""

    line: int  # from 1
    indent: int = 0
    key: str = ""  # as it is written
    text: str = ""  # its value, without the quotes around it
    said: str = ""  # its comment, or the words behind a list in brackets
    raw: str = ""  # the value as it is written, without the comment
    count: str = ""  # gate-stack-at-close (6)
    item: bool = False
    listed: bool = False  # - Pack: 04, a list of keys
    over: bool = False  # longer than MAX_VALUE
    block: bool = False  # title: > and |
    last: int = 0  # the last line, from 1, that says something of it
    below: list[Node] = field(default_factory=list)

    def keyed(self) -> list[Node]:
        return [n for n in self.below if n.key and not n.item]

    def until(self) -> int:
        """Its last line, from 1, with what stands below it."""
        return max(self.line, self.last, *(n.until() for n in self.below), 0)


@dataclass
class Value:
    """One value of a fact: an entry of a list, or the text behind the key."""

    text: str
    line: int
    said: str = ""
    fields: dict[str, str] = field(default_factory=dict)
    entry: bool = True  # of a list; else the whole text behind the key
    last: int = 0  # its last line


def _name(key: str) -> str:
    key = re.sub(r"(?<=[a-z])(?=[A-Z][a-z])", "_", key.strip())  # dependsOn
    return re.sub(r"[\s./&-]+", "_", key.lower()).strip("_")


def fact_of(key: str) -> tuple[str, bool]:
    """(the fact a key holds or ``, whether only a pack's header has such a key)"""
    name = _name(key)
    if name in FACTS:
        return FACTS[name], name not in _COMMON
    said = name.replace("_", " ")
    fact = next((fact for way, fact in _WAYS if way.search(said)), "")
    return fact, bool(fact) and fact != "rules"


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9.]+", "-", text.lower()).strip("-.")[:64]


# --- a line ------------------------------------------------------------------------------------

_KEY = re.compile(
    r"^(?:[*_]{2})?([\"'`]?)(?P<key>[A-Za-z][\w ./&-]{0,60})\1[ \t]*"
    r"(?:\((?P<count>[^()]{0,80})\)|\[(?P<many>\d{1,3})\]|,\s*(?P<more>\d{1,3}))?[ \t]*"
    r"(?:[*_]{2})?(?P<by>:|=)(?:[*_]{2})?(?:\s+(?P<rest>.*)|(?P<close>[^\s/:=].*)|)$")  # fmt: skip


def _pair(text: str) -> tuple[str, str, str] | None:
    """(key, count, value) of `key (6): value`, `**Key:** value`, `key = value`."""
    if ":" not in text and "=" not in text:
        return None
    lead = re.match(r"[^:=]{0,160}[:=]", text)  # the key alone: its spaces are read once
    if not lead:
        return None
    m = _KEY.match(re.sub(r"[ \t]{2,}", " ", lead[0]) + text[lead.end() :])
    if not m or m["close"] and not (m["close"][0] in "[{\"'0123456789" or fact_of(m["key"])[0]):
        return None
    count = m["count"] or m["many"] or m["more"] or ""
    return m["key"].strip(), count.strip(), (m["rest"] or m["close"] or "").strip()


_QUOTES = "\"'“"


def _closing(text: str, at: int) -> int:
    """Where the quote that opens at `at` is closed; -1: it is an apostrophe, or never."""
    quote = text[at]
    if quote == "“":
        return text.find("”", at + 1)
    if at and (text[at - 1].isalnum() or text[at - 1] in "\"'"):
        return -1
    i = at + 1
    while i < len(text):
        if text[i] == "\\" and quote == '"':
            i += 2
            continue
        if text[i] == quote:
            if quote == "'" and text[i + 1 : i + 2] == "'":
                i += 2
                continue
            if not text[i + 1 : i + 2].isalnum():
                return i
        i += 1
    return -1


def _marks(text: str) -> Iterator[tuple[int, str]]:
    """(index, character) of what stands outside quotes."""
    i = 0
    while i < len(text):
        if text[i] in _QUOTES and (end := _closing(text, i)) > 0:
            i = end + 1
            continue
        yield i, text[i]
        i += 1


def _without_comment(text: str) -> tuple[str, str]:
    """(the text, its comment); a # in quotes or in a word begins none."""
    for i, c in _marks(text):
        if c == "#" and (i == 0 or text[i - 1].isspace()) and not re.match(r"#\d", text[i:]):
            return text[:i].rstrip(), text[i + 1 :].strip()
    return text.rstrip(), ""


def _bare(text: str) -> str:
    """Without the quotes around the whole of it; with a comma behind them, as JSON has it."""
    text = text.strip()
    cut = text[:-1].rstrip() if text.endswith(",") else text
    if cut[:1] in ("'", '"', "“") and _closing(cut, 0) == len(cut) - 1 and len(cut) > 1:
        inner = cut[1:-1]
        if cut[0] == "“":
            return inner.strip()
        return (inner.replace("''", "'") if cut[0] == "'" else inner.replace('\\"', '"')).strip()
    if text[:1] in ("'", '"') and _closing(text, 0) < 0 and text.count(text[0]) == 1 and (
            text[0] == '"'):  # fmt: skip
        return text[1:].strip()  # opened and never closed
    return text


def _depth(text: str) -> int:
    return sum((c in "[{") - (c in "]}") for _, c in _marks(text))


# --- the lines into a tree -----------------------------------------------------------------------


def _split_at(text: str, by: str) -> list[str]:
    """At what matches `by`, but not in brackets or quotes."""
    way = re.compile(by, re.I)
    parts, depth, last = [], 0, 0
    for i, c in _marks(text):
        if i < last:
            continue
        depth += (c in "([{") - (c in ")]}")
        if depth <= 0 and (m := way.match(text, i)):
            parts.append(text[last:i])
            last = max(m.end(), i + 1)
    return [p.strip() for p in [*parts, text[last:]] if p.strip()]


def _on_one_line(text: str, indent: str = "") -> list[str]:
    """`{"pack": {"number": "04"}}`, a line for each key."""
    if not (text.startswith("{") and text.endswith("}")) or len(indent) > 2 * _DEEP:
        return []
    out = []
    for part in _split_at(text[1:-1], ","):
        m = re.match(r"^([\"']?[\w -]+[\"']?\s*:)\s*(\{.*\})$", part)
        below = _on_one_line(m[2], indent + "  ") if m else []
        out += [f"{indent}{m[1]}", *below] if m and below else [indent + part]
    return out


def _moved(node: Node, line: int) -> Node:
    node.line = line
    for x in node.below:
        _moved(x, line)
    return node


def parse(lines: list[str], span: Iterable[int], say: Callable[[int, str], None]) -> list[Node]:
    root = Node(0, -1)
    path = [root]  # the nodes that are open, each below the one before
    span = list(span)
    said = [i for i in span if lines[i].strip()]
    if len(said) == 1 and (flat := _on_one_line(lines[said[0]].strip())):
        return [_moved(x, said[0] + 1) for x in parse(flat, range(len(flat)), lambda line, why: say(
            said[0] + 1, why))]  # fmt: skip
    n = 0
    while n < len(span):
        i = span[n]
        n += 1
        line = lines[i].expandtabs(4).replace("\u00a0", " ")
        text = line.strip()
        if not text or text.startswith("#") or re.fullmatch(r"[\]\[{}(),;]+|---|\.\.\.", text):
            continue
        if re.fullmatch(r"\[[\w. -]+\]", text) and root.below and len(line) == len(text) and not (
                path[-1].block or not path[-1].text and path[-1].key):  # fmt: skip
            continue  # [pack] of TOML
        if re.fullmatch(r"\[[A-Za-z][\w. -]*\]", text) and not root.below:
            continue
        indent = len(line) - len(line.lstrip())
        marked = re.match(r"^(?:[-*•+]|\d{1,2}[.)])\s+(?=\S)(.*)$", text)
        while len(path) > 1 and path[-1].block and indent <= path[-1].indent:
            path.pop()
        if path[-1].block:
            path[-1].last = i + 1
            path[-1].below.append(Node(i + 1, indent, text=text, raw=text, item=True))
            continue
        last = path[-1]
        if last.key and indent > last.indent and fact_of(last.key)[0] == "title" and (
                len(last.raw) < MAX_VALUE):  # fmt: skip
            last.last = i + 1
            last.raw = f"{last.raw} {text}".strip()  # a title over two lines, a colon in it or not
            last.text = _bare(last.raw)
            continue
        said = marked[1] if marked else text
        pair = _pair(said)
        under = next((x for x in reversed(path[1:]) if x.indent < indent or (
            x.indent == indent and x.key and not (x.item or x.listed or x.text))),
            None)  # fmt: skip
        if marked and pair and under is None and fact_of(pair[0])[0]:  # a list of keys
            marked = None
        elif marked and pair and _name(pair[0]) not in _FIELDS:
            pair = None
        listed = said is not text and marked is None
        if not marked and not pair and last.key and not last.raw and text[0] in "[{" and (
                indent > last.indent):  # fmt: skip
            value, comment, n = _whole(lines, span, n, *_without_comment(text), indent)
            last.last = span[n - 1] + 1
            last.raw, last.said = value, comment  # a list in brackets below its key
            _flow(last, value)
            continue
        if not marked and not pair:
            _goes_on(path, i, indent, text, say)
            continue
        while len(path) > 1 and (path[-1].indent > indent or path[-1].indent == indent and not (
                marked and path[-1].key and not path[-1].item)):  # fmt: skip
            path.pop()
        key, count, value = pair or ("", "", said)
        if pair:  # depends-on: &deps [02, 03]
            value = re.sub(r"^(?:&[\w-]+|!!?[\w:]+)(?:\s+|$)", "", value)
        if fact_of(key)[0] == "title" and value[:1] not in ("'", '"'):
            value, comment = re.split(r"\s{2,}#|\s#\s+(?!\d)|^#", value)[0].rstrip(), ""
        else:
            value, comment = _without_comment(value)
        value, comment, n = _whole(lines, span, n, value, comment, indent)
        del path[_DEEP:]
        node = Node(i + 1, indent, key, count=count, said=comment, raw=value, item=bool(marked),
                    listed=listed, last=span[n - 1] + 1)  # fmt: skip
        if marked and pair:  # - id: ADR-0007, and its title in the line below
            node.key = ""
            node.below.append(Node(i + 1, indent + 2, key, _bare(value), comment, value, count))
        elif value in (">", "|") or re.fullmatch(r"[>|][+-]?\d?[+-]?", value):
            node.block, node.raw = True, ""
        elif value[:1] in ("[", "{") and value != "{" and not re.match(
                r"\[[^\]]*\]\(|\[[ xX]\]\s", value):  # fmt: skip
            _flow(node, value)
        elif value != "{":
            node.text = _bare(value).rstrip(",")
        path[-1].below.append(node)
        path.append(node)
    return root.below


def _whole(lines: list[str], span: list[int], n: int, value: str, comment: str,
           indent: int) -> tuple[str, str, int]:  # fmt: skip
    """A list in brackets that goes on over some lines. -> (it, its comment, the next line)"""
    if value[:1] not in ("[", "{") or value == "{":
        return value, comment, n
    parts, depth = [value], _depth(value)
    while depth > 0 and n < len(span) and _more(lines[span[n]], indent):
        further, _ = _without_comment(lines[span[n]].strip())
        parts.append(further)
        depth, n = depth + _depth(further), n + 1
    return " ".join(parts), comment, n


def _more(line: str, indent: int) -> bool:
    """Whether a list in brackets goes on in this line: no new key at the margin."""
    pair = _pair(line.strip())
    at = len(line) - len(line.lstrip())
    return not (pair and at <= indent and fact_of(pair[0])[0])


def _goes_on(path: list[Node], i: int, indent: int, text: str,
             say: Callable[[int, str], None]) -> None:  # fmt: skip
    """A line that is no key and no item: more of the value above, or not understood."""
    node = path[-1]
    if len(path) > 1 and node.raw.endswith((",", "→", "+", "|", "&")) and node.indent == indent:
        indent += 1  # a list whose second line stands at the margin
    while len(path) > 1 and path[-1].indent >= indent:
        path.pop()
    node = path[-1]
    node.last = i + 1
    if len(path) == 1:
        say(i + 1, f"this line of the header is not understood: “{text[:80]}”")
    elif len(node.raw) > MAX_VALUE:
        if not node.over:
            say(i + 1, f"`{node.key}` goes on for too long: from this line on it is not read")
        node.over = True
    elif node.text and not node.below:
        more, comment = _without_comment(text)
        node.raw = f"{node.raw} {more}".strip()
        node.text, node.said = _bare(node.raw), node.said or comment
    else:
        more, comment = _without_comment(text)
        node.below.append(Node(i + 1, indent, text=_bare(more), raw=more, said=comment, item=True))


def _flow(node: Node, text: str) -> None:
    """`[a, "b", {id: ADR-0007, title: Lending}]`, `{a: 1}`, and what stands behind it."""
    end = _filled(node, text, 0)
    rest = text[end:].strip().lstrip(",;. ").strip()
    node.said = node.said or rest


def _filled(node: Node, text: str, at: int, deep: int = 0) -> int:
    """Reads the bracket at `at` into what is below `node`. -> the index behind it"""
    is_map = text[at] == "{"
    begin, round_ = at + 1, 0
    inside: Node | None = None  # an entry that is a bracket itself
    i = at + 1

    def put(piece: str) -> None:
        nonlocal inside
        piece = piece.strip()
        if inside is not None:
            node.below.append(inside)
            inside = None
            return
        if not piece:
            return
        pair = _pair(piece)
        if pair and (is_map or _name(pair[0]) in _FIELDS):
            node.below.append(Node(node.line, node.indent + 2, pair[0], _bare(pair[2]),
                                   raw=pair[2], item=not is_map))  # fmt: skip
        else:
            node.below.append(Node(node.line, node.indent + 2, text=_bare(piece), raw=piece,
                                   item=True))  # fmt: skip

    while i < len(text):
        c = text[i]
        if c in _QUOTES and (end := _closing(text, i)) > 0:
            i = end + 1
            continue
        if c in "[{":
            lead = text[begin:i].strip()
            before = _pair(lead + " x") if lead else None
            if not round_ and (before or not lead) and deep < _DEEP:
                inside = Node(node.line, node.indent + 2, before[0] if before else "",
                              item=not before)  # fmt: skip
                i = _filled(inside, text, i, deep + 1)
                continue
            round_ += 1  # services/{reading,lending}/, app/[id]/page.tsx
        elif c == "(":
            round_ += 1
        elif c in ")]}" and round_:
            round_ -= 1
        elif c in ",;" and not round_:
            put(text[begin:i])
            begin = i + 1
        elif c in "]}":
            put(text[begin:i])
            return i + 1
        i += 1
    if (cut := text.rfind("]", begin)) > 0:  # a bracket ( that nobody closed
        put(text[begin:cut])
        return cut + 1
    put(text[begin:].rstrip("]} "))
    return len(text)
